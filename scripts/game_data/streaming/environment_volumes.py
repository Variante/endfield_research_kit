"""Chunk-streamed ``HGEnvironmentVolume`` reader for ``InitChunkData`` + ``StreamingChunkData``.

Reimplements ``tools/endfield-kitchensink/packages/formats/src/endfield/mono-objects.ts``
and ``environment-volume.ts`` (0BSD) on top of this repository's exact block-15
FlatBuffer primitives:

* Tag-1 (``Mono``) rows of ``InitChunkData`` carry a ``u64`` ``StreamingComponentType``
  mask in slot 3 (``0x1`` ``Transform``, ``0x4000`` ``HGEnvironmentVolume``) and a
  component table vector in slot 4;
* Paired ``StreamingChunkData`` rows at the same index supply Asset-coded
  ``StringPathHash`` references (such as ``envPhase`` at field 6 of ``0x4000``);
* PolyArea (``volumeType == 3``) volumes carry a length-prefixed polyline prism
  blob in field 7 of ``0x4000`` (``u32 byteLen, f32x3 pos, f32x3 rot, u32 count,
  count * f32x2 localXZ, f32 height, f32 baseHeightOffset``).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
import struct
from typing import Iterator

from scripts.game_data.streaming.chunk_properties import ChunkRow, iter_chunk_rows
from scripts.game_data.streaming.init_chunk_draws import (
    InitChunkDrawError,
    _element,
    _field,
    _target,
    _u32,
    _vector,
    decode_init_chunk,
)

MONO_KIND = 1
COMP_TRANSFORM = 0x1
COMP_ENV_VOLUME = 0x4000

VOL_GLOBAL = 0
VOL_BOX = 1
VOL_SPHERE = 2
VOL_POLY_AREA = 3
VOL_CYLINDER = 4

INIT_CHUNK_RE = re.compile(r"^InitChunkData_(.+)_(\d+)_(\d+)\.bytes$")


@dataclass(frozen=True)
class PolyLinePrism:
    position: tuple[float, float, float]
    rotation: tuple[float, float, float]
    points: tuple[tuple[float, float], ...]
    height: float
    base_height_offset: float


@dataclass(frozen=True)
class ChunkEnvironmentVolume:
    entity_id: int
    name: str
    position: tuple[float, float, float]
    rotation: tuple[float, float, float]
    scale: tuple[float, float, float]
    volume_type: int
    blend_mode: int
    priority: float
    blend_distance: float
    fade_in_duration: float
    fade_out_duration: float
    env_phase_hash: int | None
    prism: PolyLinePrism | None
    scene_states: tuple[int, ...]


def _fb_str(buf: bytes, table: int, slot: int) -> str:
    f = _field(buf, table, slot)
    if f is None:
        return ""
    at = _target(buf, f)
    ln = _u32(buf, at)
    if at + 4 + ln > len(buf):
        raise InitChunkDrawError(f"MonoObject string out of bounds at {at}+{ln}")
    return buf[at + 4 : at + 4 + ln].decode("utf-8", errors="replace")


def _u64_field(buf: bytes, table: int, slot: int) -> int:
    f = _field(buf, table, slot)
    if f is None:
        return 0
    if f + 8 > len(buf):
        raise InitChunkDrawError(f"u64 field out of bounds at {f}")
    return struct.unpack_from("<Q", buf, f)[0]


def has_environment_volumes(init_data: bytes) -> bool:
    """Fast component-mask scan before decompressing paired ``StreamingChunkData``."""
    for row in iter_chunk_rows(init_data):
        if row.kind == MONO_KIND and (_u64_field(init_data, row.table, 3) & COMP_ENV_VOLUME) != 0:
            return True
    return False


def _read_prop_value(buf: bytes, code: int, at: int) -> object:
    if code == 1:
        return buf[at] != 0
    if code == 2:
        return struct.unpack_from("<i", buf, at)[0]
    if code == 3:
        return struct.unpack_from("<I", buf, at)[0]
    if code == 4:
        return struct.unpack_from("<f", buf, at)[0]
    if code == 6:
        return struct.unpack_from("<Q", buf, at)[0]
    if code == 9:
        return struct.unpack_from("<3f", buf, at)
    if code == 10:
        return struct.unpack_from("<4f", buf, at)
    if code == 15:
        h, k = struct.unpack_from("<QI", buf, at)
        return ("asset", h, k)
    if code == 16:
        return _fb_str(buf, at, 0)
    if code == 17:
        f0 = _field(buf, at, 0)
        if f0 is None:
            return b""
        inner = _target(buf, f0)
        bf = _field(buf, inner, 0)
        if bf is None:
            return b""
        bat = _target(buf, bf)
        bln = _u32(buf, bat)
        if bat + 4 + bln > len(buf):
            raise InitChunkDrawError(f"blob out of bounds at {bat}+{bln}")
        return buf[bat + 4 : bat + 4 + bln]
    return None


def _read_mono_components(buf: bytes, row_table: int, wanted_mask: int) -> dict[int, dict[int, object]]:
    out: dict[int, dict[int, object]] = {}
    if _field(buf, row_table, 4) is None:
        return out
    vec, cnt = _vector(buf, row_table, 4)
    for i in range(cnt):
        ctab = _element(buf, vec, i)
        tf = _field(buf, ctab, 0)
        ctype = _u32(buf, tf) if tf is not None else 0
        if (ctype & wanted_mask) == 0:
            continue
        fields = out.setdefault(ctype, {})
        if _field(buf, ctab, 3) is None:
            continue
        keys, kcnt = _vector(buf, ctab, 3)
        codes, ccnt = _vector(buf, ctab, 4)
        vals, vcnt = _vector(buf, ctab, 5)
        if not (kcnt == ccnt == vcnt):
            raise InitChunkDrawError(f"MonoComponent property length mismatch {kcnt}/{ccnt}/{vcnt}")
        for j in range(kcnt):
            k = _u32(buf, keys + 4 * j)
            c = buf[codes + j]
            vat = _target(buf, vals + 4 * j)
            fields[(k >> 16) & 0xFF] = _read_prop_value(buf, c, vat)
    return out


def parse_polyline_prism(blob: bytes) -> PolyLinePrism | None:
    if len(blob) < 40:
        return None
    decl_len = struct.unpack_from("<I", blob, 0)[0]
    if decl_len != len(blob):
        raise InitChunkDrawError(f"polyline shape length {len(blob)} != declared {decl_len}")
    px, py, pz, rx, ry, rz, count = struct.unpack_from("<6fI", blob, 4)
    if 32 + count * 8 + 8 > len(blob):
        raise InitChunkDrawError(f"polyline shape of {len(blob)} bytes cannot hold {count} points")
    if count < 3:
        return None
    theta = math.radians(ry)
    cos_y = math.cos(theta)
    sin_y = math.sin(theta)
    pts: list[tuple[float, float]] = []
    for i in range(count):
        lx, lz = struct.unpack_from("<2f", blob, 32 + i * 8)
        wx = px + lx * cos_y + lz * sin_y
        wz = pz - lx * sin_y + lz * cos_y
        pts.append((wx, wz))
    height, base_offset = struct.unpack_from("<2f", blob, len(blob) - 8)
    return PolyLinePrism(
        position=(px, py, pz),
        rotation=(rx, ry, rz),
        points=tuple(pts),
        height=height,
        base_height_offset=base_offset,
    )


def _num(val: object, default: float = 0.0) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return default


def _vec3(val: object, default: tuple[float, float, float]) -> tuple[float, float, float]:
    if isinstance(val, tuple) and len(val) == 3:
        return (float(val[0]), float(val[1]), float(val[2]))
    return default


def iter_chunk_environment_volumes(
    init_data: bytes,
    streaming_data: bytes | None,
) -> Iterator[ChunkEnvironmentVolume]:
    """Yield ``HGEnvironmentVolume`` MonoObjects from one chunk pair."""
    init_rows: list[ChunkRow] = list(iter_chunk_rows(init_data))
    stream_rows: list[ChunkRow] | None = (
        list(iter_chunk_rows(streaming_data)) if streaming_data is not None else None
    )
    if stream_rows is not None and len(stream_rows) != len(init_rows):
        raise InitChunkDrawError(
            f"InitChunkData ({len(init_rows)}) / StreamingChunkData ({len(stream_rows)}) row mismatch"
        )
    wanted = COMP_TRANSFORM | COMP_ENV_VOLUME
    for idx, row in enumerate(init_rows):
        if row.kind != MONO_KIND:
            continue
        if (_u64_field(init_data, row.table, 3) & COMP_ENV_VOLUME) == 0:
            continue
        comps = _read_mono_components(init_data, row.table, wanted)
        if COMP_ENV_VOLUME not in comps:
            continue
        if streaming_data is not None and stream_rows is not None:
            pair = stream_rows[idx]
            if pair.id != row.id or pair.kind != row.kind:
                raise InitChunkDrawError(f"row {idx}: init {row.id} != streaming {pair.id}")
            s_comps = _read_mono_components(streaming_data, pair.table, wanted)
            for ctype, cfields in s_comps.items():
                comps.setdefault(ctype, {}).update(cfields)
        tr = comps.get(COMP_TRANSFORM) or {}
        ev = comps.get(COMP_ENV_VOLUME) or {}
        pos = _vec3(tr.get(0), (0.0, 0.0, 0.0))
        rot = _vec3(tr.get(1), (0.0, 0.0, 0.0))
        scl = _vec3(tr.get(2), (1.0, 1.0, 1.0))
        vtype = int(round(_num(ev.get(0), 0.0)))
        bmode = int(round(_num(ev.get(1), 0.0)))
        prio = _num(ev.get(2), 0.0)
        bdist = _num(ev.get(3), 0.0)
        fin = _num(ev.get(4), 0.0)
        fout = _num(ev.get(5), 0.0)
        raw_asset = ev.get(6)
        phase_hash: int | None = None
        if isinstance(raw_asset, tuple) and len(raw_asset) >= 2 and raw_asset[0] == "asset":
            h = int(raw_asset[1])
            phase_hash = h if h != 0 else None
        raw_blob = ev.get(7)
        prism = (
            parse_polyline_prism(raw_blob)
            if isinstance(raw_blob, (bytes, bytearray)) and len(raw_blob) >= 40
            else None
        )
        yield ChunkEnvironmentVolume(
            entity_id=row.id,
            name=_fb_str(init_data, row.table, 0),
            position=pos,
            rotation=rot,
            scale=scl,
            volume_type=vtype,
            blend_mode=bmode,
            priority=prio,
            blend_distance=bdist,
            fade_in_duration=fin,
            fade_out_duration=fout,
            env_phase_hash=phase_hash,
            prism=prism,
            scene_states=(),
        )


def read_level_environment_volumes(streaming_dir: Path) -> list[ChunkEnvironmentVolume]:
    """Read and deduplicate all area-0 ``HGEnvironmentVolume``s in ``streaming_dir``."""
    if not streaming_dir.is_dir():
        return []
    seen_order: list[ChunkEnvironmentVolume] = []
    states_by_id: dict[int, set[int]] = {}
    for init_path in sorted(streaming_dir.glob("InitChunkData_*.bytes")):
        m = INIT_CHUNK_RE.match(init_path.name)
        if not m:
            continue
        _coord, file_state_str, area_str = m.groups()
        if area_str != "0":
            continue
        file_state = int(file_state_str)
        try:
            init_buf = decode_init_chunk(init_path.read_bytes())
            if not has_environment_volumes(init_buf):
                continue
            stream_path = streaming_dir / init_path.name.replace("InitChunkData_", "StreamingChunkData_", 1)
            stream_buf = decode_init_chunk(stream_path.read_bytes()) if stream_path.is_file() else None
            vols = list(iter_chunk_environment_volumes(init_buf, stream_buf))
        except (OSError, ValueError, InitChunkDrawError):
            continue
        for vol in vols:
            if vol.entity_id in states_by_id:
                states_by_id[vol.entity_id].add(file_state)
            else:
                states_by_id[vol.entity_id] = {file_state}
                seen_order.append(vol)

    out: list[ChunkEnvironmentVolume] = []
    for vol in seen_order:
        fstates = states_by_id.get(vol.entity_id) or {0}
        # File state 0 is always loaded; states >= 1 map to MapConfig sceneStates[s - 1].
        s_indices = () if 0 in fstates else tuple(sorted(s - 1 for s in fstates if s >= 1))
        out.append(
            ChunkEnvironmentVolume(
                entity_id=vol.entity_id,
                name=vol.name,
                position=vol.position,
                rotation=vol.rotation,
                scale=vol.scale,
                volume_type=vol.volume_type,
                blend_mode=vol.blend_mode,
                priority=vol.priority,
                blend_distance=vol.blend_distance,
                fade_in_duration=vol.fade_in_duration,
                fade_out_duration=vol.fade_out_duration,
                env_phase_hash=vol.env_phase_hash,
                prism=vol.prism,
                scene_states=s_indices,
            )
        )
    return out
