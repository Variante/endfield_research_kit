"""Terrain tile pages read with endfield-noclip's channel interpretation.

``tret.py`` proves the TRET framing and keeps every value anonymous. This
module adds the channel reading that endfield-noclip (0BSD) documents in
docs/game-data/terrain.md and uses in packages/formats/src/hg/terrain.ts; it
is ``conditional`` on that reading, not on a native consumer proved here:

* ``Terrain_<level>_<x>_<z>_H``: 65 x 65 little-endian ``u16`` samples, rows
  along +Z, ``x`` along +X; ``worldY = terrainPosition.y + (h & 0x7fff) *
  heightScale / 32768`` and bit 15 marks a hole. Outer samples are shared
  with neighbouring tiles.
* ``_A``: 132 x 132 DXT5 with a 2-texel border around a 128 x 128 core
  covering the tile edge to edge; ``rgb`` is *linear* albedo despite the
  UNorm format, ``a`` a subsurface input.
* ``_N``: same layout; ``r``/``g`` world normal x/z (``value * 2 - 1``, y
  rebuilt as ``sqrt(1 - x^2 - z^2)``), ``b`` perceptual roughness, ``a``
  occlusion.
* Level ``l`` splits the ``terrainSize`` square at ``terrainPosition`` (its
  minimum corner, from ``HGTerrainSurfacesData``) into ``2^l x 2^l`` tiles.

* ``_S``: 132 x 132 raw RGBA8 control page, same border; ``rgb`` weights of
  the first three of the cell's four layers (the fourth is ``1 - r - g - b``),
  ``a`` puddle depth.
* ``_T``: 132 x 132 sRGB DXT5 tint page; noclip adds ``(tint - mean) * a^4``.
* ``Layers/LAYER_D_<n>`` / ``LAYER_N_<n>``: square BC7 sRGB albedo (alpha =
  height) and BC7 UNorm packed normal/roughness/occlusion with a full mip
  chain; ``read_layer_mips`` returns the compressed mips for a GPU upload.

* ``_C``: noclip's ``_CliffIndexAtlas`` (terrain.ts, ``cliffIndexPageSize``
  34): 34 x 34 raw R8G8 with a 1-texel border around a 32 x 32 core (2 m
  texels), R == G everywhere. Checked here, not in noclip (which leaves it
  unpacked): the value is a layer ordinal x 4 like ``splatindexmap``, and in
  99.7 % of dung02 leaf texels (261284 / 262144) it is one of the 8 m cell's
  four splat ordinals, the one the ``_S`` weights favour. ``read_cliff_core``
  returns the core; how the native shader weighs it on steep faces is not
  proven.

Not covered: deformation subdivision, decoding BC7 on the CPU.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from scripts.game_data.terrain.tret import FIXED_BODY_PREFIX_SIZE, decode_terrain_envelope

HEIGHT_SIZE = 65
PAGE_SIZE = 132
PAGE_BORDER = 2
CLIFF_PAGE_SIZE = 34
CLIFF_BORDER = 1
HOLE_BIT = 0x8000


@dataclass(frozen=True)
class TerrainTile:
    level: int
    x: int
    z: int
    folder: Path

    def page(self, channel: str) -> Path:
        return self.folder / f"Terrain_{self.level}_{self.x}_{self.z}_{channel}.bytes"


def tret_payload(path: Path) -> bytes:
    """The TRET body after its 20-byte header."""
    body, _mode, _size = decode_terrain_envelope(path.read_bytes())
    return body[FIXED_BODY_PREFIX_SIZE:]


def list_tiles(folder: Path, level: int) -> list[TerrainTile]:
    tiles = []
    for path in sorted(folder.glob(f"Terrain_{level}_*_*_H.bytes")):
        parts = path.stem.split("_")
        tiles.append(TerrainTile(level, int(parts[2]), int(parts[3]), folder))
    return tiles


def read_heights(tile: TerrainTile) -> bytes:
    """65 x 65 raw ``u16`` LE samples (hole bit kept)."""
    payload = tret_payload(tile.page("H"))
    size = HEIGHT_SIZE * HEIGHT_SIZE * 2
    if len(payload) < size:
        raise ValueError(f"{tile.page('H')}: height page has {len(payload)} bytes, expected {size}")
    return payload[:size]


def _dxt5_alpha(block: bytes) -> list[int]:
    a0, a1 = block[0], block[1]
    if a0 > a1:
        table = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    else:
        table = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
    bits = int.from_bytes(block[2:8], "little")
    return [table[(bits >> (3 * i)) & 7] for i in range(16)]


def _rgb565(value: int) -> tuple[int, int, int]:
    r, g, b = (value >> 11) & 31, (value >> 5) & 63, value & 31
    return (r * 255 + 15) // 31, (g * 255 + 31) // 63, (b * 255 + 15) // 31


def decode_dxt5(data: bytes, width: int, height: int) -> bytearray:
    """Stdlib DXT5 (BC3) decode to RGBA8, rows top to bottom as stored."""
    out = bytearray(width * height * 4)
    blocks_x = (width + 3) // 4
    for by in range((height + 3) // 4):
        for bx in range(blocks_x):
            offset = (by * blocks_x + bx) * 16
            block = data[offset:offset + 16]
            alpha = _dxt5_alpha(block)
            c0 = int.from_bytes(block[8:10], "little")
            c1 = int.from_bytes(block[10:12], "little")
            p0, p1 = _rgb565(c0), _rgb565(c1)
            palette = [p0, p1,
                       tuple((2 * a + b) // 3 for a, b in zip(p0, p1)),
                       tuple((a + 2 * b) // 3 for a, b in zip(p0, p1))]
            indices = int.from_bytes(block[12:16], "little")
            for i in range(16):
                px, py = bx * 4 + (i & 3), by * 4 + (i >> 2)
                if px >= width or py >= height:
                    continue
                r, g, b = palette[(indices >> (2 * i)) & 3]
                at = (py * width + px) * 4
                out[at:at + 4] = bytes((r, g, b, alpha[i]))
    return out


def read_page_core(tile: TerrainTile, channel: str) -> tuple[int, bytearray]:
    """The 128 x 128 core of a DXT5 132 x 132 page (``A``, ``N`` or ``T``) as RGBA8."""
    payload = tret_payload(tile.page(channel))
    full = decode_dxt5(payload, PAGE_SIZE, PAGE_SIZE)
    core = PAGE_SIZE - 2 * PAGE_BORDER
    out = bytearray(core * core * 4)
    for row in range(core):
        src = ((row + PAGE_BORDER) * PAGE_SIZE + PAGE_BORDER) * 4
        out[row * core * 4:(row + 1) * core * 4] = full[src:src + core * 4]
    return core, out


def read_albedo_core(tile: TerrainTile) -> tuple[int, bytearray]:
    """The 128 x 128 linear-albedo core of the ``A`` page as RGBA8."""
    return read_page_core(tile, "A")


def read_normal_core(tile: TerrainTile) -> tuple[int, bytearray]:
    """The 128 x 128 core of the ``N`` page: ``r``/``g`` world normal x/z as
    ``value * 2 - 1``, ``b`` perceptual roughness, ``a`` occlusion (noclip
    terrain.md)."""
    return read_page_core(tile, "N")


def read_control_core(tile: TerrainTile) -> tuple[int, bytearray]:
    """The 128 x 128 core of the raw RGBA8 ``S`` control page."""
    payload = tret_payload(tile.page("S"))
    if len(payload) < PAGE_SIZE * PAGE_SIZE * 4:
        raise ValueError(f"{tile.page('S')}: control page has {len(payload)} bytes")
    core = PAGE_SIZE - 2 * PAGE_BORDER
    out = bytearray(core * core * 4)
    for row in range(core):
        src = ((row + PAGE_BORDER) * PAGE_SIZE + PAGE_BORDER) * 4
        out[row * core * 4:(row + 1) * core * 4] = payload[src:src + core * 4]
    return core, out


def read_tint_core(tile: TerrainTile) -> tuple[int, bytearray]:
    """The 128 x 128 core of the sRGB DXT5 ``T`` tint page as RGBA8 (sRGB)."""
    return read_page_core(tile, "T")


def read_layer_mips(path: Path) -> tuple[int, int, list[bytes]]:
    """A ``LAYER_*`` file as (size, graphics format, compressed mips).

    The TRET words at body offsets 8..14 are width, height, mip count and
    GraphicsFormat (108 BC7 sRGB, 109 BC7 UNorm, 5 R8); mips are stored
    largest first with whole 4 x 4 blocks for block formats.
    """
    from scripts.game_data.terrain.tret import parse_tret_record

    record = parse_tret_record(path.read_bytes(), source=str(path))
    width, height, mips, fmt = record.body_u16le_offsets_8_18[:4]
    if width != height:
        raise ValueError(f"{path}: layer is not square ({width} x {height})")
    block = fmt in (108, 109)
    payload = record.opaque_payload
    out, offset, size = [], 0, width
    for _ in range(mips):
        if block:
            n = max(1, (size + 3) // 4)
            length = n * n * 16
        else:
            length = size * size
        out.append(payload[offset:offset + length])
        offset += length
        size = max(1, size // 2)
    if offset != len(payload):
        raise ValueError(f"{path}: mip chain covers {offset} of {len(payload)} bytes")
    return width, fmt, out


def read_cliff_core(tile: TerrainTile) -> tuple[int, bytes]:
    """The 32 x 32 core of the raw R8G8 ``C`` cliff-index page as its R bytes
    (layer ordinal x 4), rows along +Z like the other cores."""
    payload = tret_payload(tile.page("C"))
    if len(payload) < CLIFF_PAGE_SIZE * CLIFF_PAGE_SIZE * 2:
        raise ValueError(f"{tile.page('C')}: cliff page has {len(payload)} bytes")
    core = CLIFF_PAGE_SIZE - 2 * CLIFF_BORDER
    out = bytearray(core * core)
    for row in range(core):
        for col in range(core):
            out[row * core + col] = payload[((row + CLIFF_BORDER) * CLIFF_PAGE_SIZE + col + CLIFF_BORDER) * 2]
    return core, bytes(out)
