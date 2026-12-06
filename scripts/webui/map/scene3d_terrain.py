"""Terrain heightfield tiles for the Map 3D scene viewer.

Projects one level's terrain pages (read by
``scripts/game_data/terrain/pages.py`` after endfield-noclip's
docs/game-data/terrain.md) into ``<level>/terrain/``: per tile a canonical
JSON with the 65 x 65 raw height samples (base64 ``u16`` LE, hole bit kept),
a 128 x 128 PNG of the baked linear albedo core (``_A``) and one of the baked
normal / roughness / occlusion core (``_N``). Placement comes from the
level's ``HGTerrainSurfacesData`` MonoBehaviour, found by its asset-map
container ``assets/beyond/dynamicassets/scenes/pc/<level>/terrain/
hgterrainsurfacesdata.asset`` (exact PathID) and read from the Unity store.

Evidence: ``conditional``. The channel meanings, the height formula and the
quadtree placement follow noclip, not a native consumer proved in this repo;
``tret.py`` only proves the framing. Two quadtree levels are published: the
128 m ``base`` tier drawn everywhere and the 64 m leaf tier (1 m height
spacing, noclip: map02 leaf = level 6) that the viewer swaps in near the
camera.

Close-up material layers (noclip terrain.md "close-up layers", blend after
packages/viewer/src/render/terrain/terrain.wgsl ``detail_surface``): each leaf
tile also gets its ``_S`` control core (``<key>_s.png``: rgb weights of cell
slots 0-2, a puddle level), its ``_T`` sRGB tint core (``<key>_t.png``) and
``cells``: 64 u32 per tile (8 m cells, row-major from minimum x/z), each
packing the four layer ordinals of ``terrain/splatindexmap.tga`` (container
PathID exact; channel value = ordinal x 4). The exported PNG of that map is
vertically flipped (row 0 = maximum z): checked against the S weights and
``sectorSplatInfo`` (z-major 64 m sector bitmasks), 244 of 256 dung02 leaf
tiles agree with flipped rows and no other orientation comes close. The layer
textures ``Layers/LAYER_D_<t>`` (BC7 sRGB albedo + height alpha) and
``LAYER_N_<t>`` (BC7 normal xy, roughness, occlusion) are published as their
raw BC7 mip chains from 512 down (the 1024 top mip is dropped to keep the
download small) in ``terrain/layers/{D,N}_<t>.bin.gz`` for a WebGL
``EXT_texture_compression_bptc`` upload; ``layerData`` is repacked as noclip's
extractor does (tiling = splatST.x / terrainSize per metre, height / occlusion
/ roughness remaps from maskMapRemap z / y / w). The ``_C`` cliff-index core
(tile JSON ``cliff``: base64 of 32 x 32 layer ordinals over 2 m texels,
rows along +Z; see pages.py)
is published for the viewer's steep-face layer pick; its native weighting is
not proven, so that use is ``conditional``. Deformation and weather wetness
are absent.
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import mmap
import re
from pathlib import Path
from typing import Any

from scripts.common import write_canonical_json
from scripts.game_data.sprite_crops import encode_png_rgba
from scripts.game_data.terrain.pages import (
    HEIGHT_SIZE,
    list_tiles,
    read_albedo_core,
    read_cliff_core,
    read_control_core,
    read_heights,
    read_layer_mips,
    read_normal_core,
    read_tint_core,
)
from scripts.game_data.sprite_crops import decode_png_rgba
from scripts.game_data.unity_store import UnityObjectStore
from scripts.source_paths import ExportLayout

TERRAIN_TILE_METRES = 128.0
LEAF_TILE_METRES = 64.0
_CONTAINER = "assets/beyond/dynamicassets/scenes/pc/{level}/terrain/hgterrainsurfacesdata.asset"
_SPLAT_CONTAINER = "assets/beyond/dynamicassets/scenes/pc/{level}/terrain/splatindexmap.tga"
_PATH_ID = re.compile(rb'"PathID":\s*(-?\d+)')
SPLAT_CELL_METRES = 8
LAYER_SKIP_MIPS = 1  # drop the 1024 top mip: 512 texels over 2-9 m repeats is still < 2 cm


_TERRAIN_CONTAINER_ROW = re.compile(
    rb'"Container":\s*"(assets/beyond/dynamicassets/scenes/pc/[^"]+/terrain/'
    rb'(?:hgterrainsurfacesdata\.asset|splatindexmap\.tga))"[^{}]{0,1024}?"PathID":\s*(-?\d+)'
)


def scan_terrain_containers(layout: ExportLayout,
                            asset_maps: tuple[tuple[str, str], ...]) -> dict[str, int]:
    """Index every scene's terrain surfaces/splat PathID in one asset-map pass."""
    out: dict[str, int] = {}
    for layer, name in asset_maps:
        path = layout.asset_map_dir(layer) / name
        if not path.is_file():
            continue
        with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
            for match in _TERRAIN_CONTAINER_ROW.finditer(data):
                out.setdefault(match.group(1).decode("ascii").casefold(), int(match.group(2)))
    return out


def _surfaces_path_id(layout: ExportLayout, level: str, asset_maps: tuple[tuple[str, str], ...],
                      container_index: dict[str, int] | None = None) -> int | None:
    return _container_path_id(layout, _CONTAINER.format(level=level), asset_maps, container_index)


def _container_path_id(layout: ExportLayout, container: str,
                       asset_maps: tuple[tuple[str, str], ...],
                       container_index: dict[str, int] | None = None) -> int | None:
    if container_index is not None:
        return container_index.get(container.casefold())
    needle = ('"Container": "' + container + '"').encode()
    for layer, name in asset_maps:
        path = layout.asset_map_dir(layer) / name
        if not path.is_file():
            continue
        with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
            at = data.find(needle)
            if at < 0:
                continue
            match = _PATH_ID.search(data, at, at + 2048)
            if match:
                return int(match.group(1))
    return None


def _surfaces(store: UnityObjectStore, path_id: int) -> dict[str, Any] | None:
    for row in store.rows_by_object_name("MonoBehaviour", "HGTerrainSurfacesData"):
        if row.path_id == path_id:
            return store.read_json("MonoBehaviour", row.name)
    return None


def _splat_index(layout: ExportLayout, level: str, asset_maps: tuple[tuple[str, str], ...],
                 terrain_size: float, layer_count: int,
                 container_index: dict[str, int] | None = None) -> tuple[int, bytearray] | None:
    """Return (side, RGBA ordinals x 4) with row 0 at minimum z, or None."""
    path_id = _container_path_id(layout, _SPLAT_CONTAINER.format(level=level), asset_maps, container_index)
    if path_id is None:
        return None
    path = layout.unity_type_dir("Texture2D") / f"SplatIndexMap_p{path_id & 0xFFFFFFFFFFFFFFFF:016X}.png"
    if not path.is_file():
        return None
    width, height, pixels = decode_png_rgba(path.read_bytes())
    side = int(terrain_size) // SPLAT_CELL_METRES
    if width != side or height != side:
        raise ValueError(f"{path.name}: {width}x{height}, expected {side}^2")
    stride = side * 4
    rows = bytearray()
    for row in range(side - 1, -1, -1):  # exported PNG is vertically flipped
        rows += pixels[row * stride:(row + 1) * stride]
    for at, value in enumerate(rows):
        if value % 4 or value // 4 >= layer_count:
            raise ValueError(f"{path.name}: value {value} at {at} names no layer of {layer_count}")
    return side, rows


def _layers(folder: Path, out: Path, surfaces: dict[str, Any], terrain_size: float) -> dict[str, Any] | None:
    import gzip

    layer_dir = folder / "Layers"
    data = surfaces.get("layerData") or []
    if not layer_dir.is_dir() or not data:
        return None
    params = []
    textures: dict[int, dict[str, Any]] = {}
    for row in data:
        st, info = row["splatST"], row["packedSplatInfo"]
        remap, scale, offset = row["diffuseRemapScale"], row["maskMapRemapScale"], row["maskMapRemapOffset"]
        texture = int(st["y"])
        params.append({
            "tiling": st["x"] / terrain_size,
            "offset": [st["z"], st["w"]],
            "normalScale": info["w"],
            "diffuseScale": [remap["x"], remap["y"], remap["z"]],
            "blendBorder": remap["w"],
            "mean": [info["x"], info["y"], info["z"]],
            "texture": texture,
            "height": [scale["z"], offset["z"]],
            "occlusion": [scale["y"], offset["y"]],
            "roughness": [scale["w"], offset["w"]],
        })
        textures.setdefault(texture, {})
    layers_out = out / "layers"
    layers_out.mkdir(parents=True, exist_ok=True)
    size = mips = None
    for texture in sorted(textures):
        for kind in ("D", "N"):
            path = layer_dir / f"LAYER_{kind}_{texture}.bytes"
            if not path.is_file():
                return None
            side, fmt, chain = read_layer_mips(path)
            if fmt not in (108, 109):
                raise ValueError(f"{path.name}: GraphicsFormat {fmt}, expected BC7")
            chain = chain[LAYER_SKIP_MIPS:]
            side >>= LAYER_SKIP_MIPS
            if size is None:
                size, mips = side, len(chain)
            elif (side, len(chain)) != (size, mips):
                raise ValueError(f"{path.name}: {side}/{len(chain)} differs from {size}/{mips}")
            (layers_out / f"{kind}_{texture}.bin.gz").write_bytes(gzip.compress(b"".join(chain), 9, mtime=0))
    return {
        "dir": "layers",
        "size": size,
        "mips": mips,
        "format": "BC7 raw mip chain, largest first; D sRGB albedo + height alpha, N normal xy / roughness / occlusion",
        "textures": sorted(textures),
        "params": params,
        "cellMetres": SPLAT_CELL_METRES,
        "detailFade": [96.0, 144.0],
        "puddle": {"full": 0.46, "bakedGround": 0.5},
    }


def build_terrain(layout: ExportLayout, store: UnityObjectStore, level: str, level_out: Path,
                  asset_maps: tuple[tuple[str, str], ...],
                  container_index: dict[str, int] | None = None) -> dict[str, Any] | None:
    """Write ``level_out/terrain/`` and return the index block, or None."""
    folder = layout.terrain_dir / "PC" / level
    if not folder.is_dir():
        return None
    path_id = _surfaces_path_id(layout, level, asset_maps, container_index)
    surfaces = _surfaces(store, path_id) if path_id is not None else None
    if not surfaces:
        return None
    position = surfaces.get("terrainPosition") or {}
    origin = [float(position.get(axis, 0.0)) for axis in ("x", "y", "z")]
    height_scale = float(surfaces["heightScale"])
    terrain_size = float(surfaces["terrainSize"])
    def tier_for(metres: float) -> int:
        tier = 0
        while terrain_size / (1 << tier) > metres:
            tier += 1
        return tier

    layer_count = len(surfaces.get("layerData") or [])
    splat = (
        _splat_index(layout, level, asset_maps, terrain_size, layer_count, container_index)
        if layer_count
        else None
    )
    layers = None
    if splat is not None:
        layers = _layers(folder, level_out / "terrain", surfaces, terrain_size)

    def tile_cells(x0: float, z0: float, tile_size: float) -> list[int] | None:
        side, ordinals = splat
        cells = int(tile_size) // SPLAT_CELL_METRES
        cx0 = int(round((x0 - origin[0]) / SPLAT_CELL_METRES))
        cz0 = int(round((z0 - origin[2]) / SPLAT_CELL_METRES))
        packed = []
        for cz in range(cz0, cz0 + cells):
            for cx in range(cx0, cx0 + cells):
                at = (cz * side + cx) * 4
                o = ordinals[at:at + 4]
                packed.append((o[0] // 4) | (o[1] // 4) << 8 | (o[2] // 4) << 16 | (o[3] // 4) << 24)
        return packed

    def publish(tier: int, detail: bool = False) -> dict[str, Any] | None:
        tile_size = terrain_size / (1 << tier)
        tiles = list_tiles(folder, tier)
        if not tiles:
            return None
        out = level_out / "terrain"
        out.mkdir(parents=True, exist_ok=True)

        def _encode_one(tile):
            key = f"{tier}_{tile.x}_{tile.z}"
            core, albedo = read_albedo_core(tile)
            (out / f"{key}.png").write_bytes(encode_png_rgba(core, core, albedo))
            has_normal = tile.page("N").is_file()
            if has_normal:
                core, normal = read_normal_core(tile)
                (out / f"{key}_n.png").write_bytes(encode_png_rgba(core, core, normal))
            tile_doc = {
                "key": key,
                "heights": base64.b64encode(read_heights(tile)).decode("ascii"),
            }
            x0 = origin[0] + tile.x * tile_size
            z0 = origin[2] + tile.z * tile_size
            row = {"key": key, "x": tile.x, "z": tile.z, "min": [round(x0, 3), round(z0, 3)]}
            if has_normal:
                row["normal"] = True
            if detail and tile.page("S").is_file() and tile.page("T").is_file():
                core, control = read_control_core(tile)
                (out / f"{key}_s.png").write_bytes(encode_png_rgba(core, core, control))
                core, tint = read_tint_core(tile)
                (out / f"{key}_t.png").write_bytes(encode_png_rgba(core, core, tint))
                row["detail"] = True
                row["cells"] = tile_cells(x0, z0, tile_size)
                if tile.page("C").is_file():
                    _side, cliff = read_cliff_core(tile)
                    tile_doc["cliff"] = base64.b64encode(bytes(v // 4 for v in cliff)).decode("ascii")
                    row["cliff"] = True
            write_canonical_json(out / f"{key}.json", tile_doc)
            return row

        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(_encode_one, tiles))
        if not rows:
            return None
        return {"level": tier, "tileSize": tile_size, "tiles": rows}

    base_tier = tier_for(TERRAIN_TILE_METRES)
    base = publish(base_tier)
    if not base:
        return None
    leaf_tier = tier_for(LEAF_TILE_METRES)
    leaf = publish(leaf_tier, detail=layers is not None) if leaf_tier > base_tier else None
    return {
        "frame": "Unity world (viewer negates X like the OBJ frame)",
        "level": base["level"],
        "tileSize": base["tileSize"],
        "samples": HEIGHT_SIZE,
        "baseHeight": origin[1],
        "heightScale": height_scale,
        "holeBit": 0x8000,
        "albedo": "linear",
        "normalPage": "r/g world normal x/z *2-1, b perceptual roughness, a occlusion (Unity frame)",
        "surfacesPathId": path_id,
        "tiles": base["tiles"],
        **({"leaf": leaf} if leaf else {}),
        **({"layers": layers} if layers and leaf else {}),
    }
