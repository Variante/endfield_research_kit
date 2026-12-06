"""Local point, spot, and tube lights in InitChunkData and DynamicStreaming ECS chunks.

Follows ``tools/endfield-kitchensink`` (0BSD):
* ``packages/formats/src/endfield/chunk-lights.ts`` (``readChunkLights``):
  ECS groups carrying descriptor columns ``42`` and ``63`` identify light entities;
  each entity's root row (kind != 1) stores two Blob properties in table field 3:
  key ``0xff000000`` (236-byte core block) and key ``0xff010000`` (448-byte settings block).
* ``apps/noclip/packer/src/pipeline/tables/lights.ts`` (``LightCollector``, ``lightEntry``, ``inverseBox``):
  deduplicates lights across overlapping cell chunks by 32-bit entity id, filters directional,
  shadow-only, character-only, and zero-range lights, and packs OBB culling matrices.

Evidence boundary:
* Container framing, column presence (42 + 63), and Blob sizes (236 / 448) are ``exact``.
* Field offsets and renderer light semantics follow ``tools/endfield-kitchensink`` (``conditional``).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Any

from scripts.game_data.streaming.chunk_properties import iter_chunk_rows, row_properties
from scripts.game_data.streaming.init_chunk_draws import (
    InitChunkDrawError,
    _element,
    _field,
    _target,
    _u32,
    _vector,
)

LIGHT_COLUMNS = (42, 63)
VALUE_BLOB = 17
CORE_KEY = 0xFF000000
SETTINGS_KEY = 0xFF010000
CORE_SIZE = 236
SETTINGS_SIZE = 448

LIGHT_SPOT = 0
LIGHT_DIRECTIONAL = 1
LIGHT_POINT = 2


@dataclass(frozen=True)
class CullingBox:
    offset: tuple[float, float, float]
    half_extents: tuple[float, float, float]
    rotation: tuple[float, float, float]
    falloff_threshold: float


@dataclass(frozen=True)
class ChunkLight:
    id: int
    level_tag: int
    type: int
    position: tuple[float, float, float]
    direction: tuple[float, float, float]
    color: tuple[float, float, float]
    intensity: float
    range: float
    spot_angle: float
    inner_spot_angle: float
    bake_type: int
    specular_intensity: float
    shadow_only: bool
    character_only: bool
    tube_length: float
    soft_source_radius: float
    falloff_exponent: float
    volumetric_scattering: float
    priority: int
    distance_fade: tuple[float, float] | None  # (falloff, culling)
    culling_box: CullingBox | None


def _read_blob(data: bytes, at: int) -> bytes:
    inner_field = _field(data, at, 0)
    if inner_field is None:
        return b""
    inner = _target(data, inner_field)
    vec_start, vec_len = _vector(data, inner, 0)
    if vec_len <= 0:
        return b""
    return data[vec_start : vec_start + vec_len]


def _decode_light(entity_id: int, core: bytes, settings: bytes) -> ChunkLight:
    ltype = struct.unpack_from("<I", core, 88)[0]
    stype = struct.unpack_from("<I", settings, 12)[0]
    if ltype != stype:
        raise InitChunkDrawError(f"light {entity_id}: core type {ltype} != settings type {stype}")
    pos = struct.unpack_from("<3f", core, 28)
    direction = struct.unpack_from("<3f", core, 44)
    color = struct.unpack_from("<3f", core, 60)
    intensity = struct.unpack_from("<f", core, 16)[0]
    lrange = struct.unpack_from("<f", core, 76)[0]
    spot_angle, inner_spot = struct.unpack_from("<2f", settings, 36)
    bake_type = struct.unpack_from("<I", settings, 80)[0]
    spec = struct.unpack_from("<f", settings, 20)[0]
    shadow_only = settings[91] != 0
    has_box = settings[92] != 0
    has_fade = settings[94] != 0
    character_only = settings[436] != 0
    priority = struct.unpack_from("<i", settings, 140)[0]
    tube_len = max(0.0, struct.unpack_from("<f", settings, 144)[0])
    soft_radius = struct.unpack_from("<f", settings, 148)[0]
    vol_scatter, falloff_exp = struct.unpack_from("<2f", settings, 440)
    fade = None
    if has_fade:
        culling, falloff = struct.unpack_from("<2f", settings, 152)
        fade = (falloff, culling)
    box = None
    if has_box:
        off = struct.unpack_from("<3f", settings, 100)
        ext = struct.unpack_from("<3f", settings, 112)
        rot = struct.unpack_from("<3f", settings, 124)
        thresh = struct.unpack_from("<f", settings, 136)[0]
        box = CullingBox(off, ext, rot, thresh)
    return ChunkLight(
        id=entity_id,
        level_tag=(entity_id >> 27) & 0x1F,
        type=ltype,
        position=pos,
        direction=direction,
        color=color,
        intensity=intensity,
        range=lrange,
        spot_angle=spot_angle,
        inner_spot_angle=inner_spot,
        bake_type=bake_type,
        specular_intensity=spec,
        shadow_only=shadow_only,
        character_only=character_only,
        tube_length=tube_len,
        soft_source_radius=soft_radius,
        falloff_exponent=falloff_exp,
        volumetric_scattering=vol_scatter,
        priority=priority,
        distance_fade=fade,
        culling_box=box,
    )


def read_chunk_lights(data: bytes) -> list[ChunkLight]:
    """Decode all local lights stored in a decompressed InitChunkData FlatBuffer."""
    root = _u32(data, 0)
    id_groups, group_count = _vector(data, root, 6)
    data_groups, data_count = _vector(data, root, 7)
    if group_count != data_count:
        raise InitChunkDrawError(f"light scan: {group_count} id groups != {data_count} data groups")

    light_ids: set[int] = set()
    for group_index in range(group_count):
        group = _element(data, data_groups, group_index)
        descriptors, descriptor_count = _vector(data, group, 3)
        col_ids = {
            struct.unpack_from("<H", data, descriptors + idx * 8)[0]
            for idx in range(descriptor_count)
        }
        if all(col in col_ids for col in LIGHT_COLUMNS):
            ids_vec, count = _vector(data, _element(data, id_groups, group_index), 0)
            for entity_idx in range(count):
                light_ids.add(_u32(data, ids_vec + 4 * entity_idx))

    if not light_ids:
        return []

    out: list[ChunkLight] = []
    for row in iter_chunk_rows(data):
        if row.id not in light_ids:
            continue
        core: bytes | None = None
        settings: bytes | None = None
        for key, code, at in row_properties(data, row):
            if code != VALUE_BLOB or key not in (CORE_KEY, SETTINGS_KEY):
                continue
            blob = _read_blob(data, at)
            if key == CORE_KEY:
                core = blob
            else:
                settings = blob
        if core is None or settings is None or len(core) != CORE_SIZE or len(settings) != SETTINGS_SIZE:
            continue
        out.append(_decode_light(row.id, core, settings))
    return out


def _unity_euler_quat(rx_deg: float, ry_deg: float, rz_deg: float) -> tuple[float, float, float, float]:
    """Unity ZXY intrinsic Euler degrees -> quaternion (x, y, z, w)."""
    hx = math.radians(rx_deg) * 0.5
    hy = math.radians(ry_deg) * 0.5
    hz = math.radians(rz_deg) * 0.5
    cx, sx = math.cos(hx), math.sin(hx)
    cy, sy = math.cos(hy), math.sin(hy)
    cz, sz = math.cos(hz), math.sin(hz)
    return (
        cy * sx * cz + sy * cx * sz,
        sy * cx * cz - cy * sx * sz,
        cy * cx * sz - sy * sx * cz,
        cy * cx * cz + sy * sx * sz,
    )


def _inverse_box_viewer_rows(box: CullingBox) -> list[float]:
    """Pack S^-1 R^T (v_unity - offset) into 3x4 rows accepting viewer-frame (vx = -ux, vy, vz, 1)."""
    x, y, z, w = _unity_euler_quat(*box.rotation)
    axes = (
        (1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y + z * w), 2.0 * (x * z - y * w)),
        (2.0 * (x * y - z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z + x * w)),
        (2.0 * (x * z + y * w), 2.0 * (y * z - x * w), 1.0 - 2.0 * (x * x + y * y)),
    )
    rows: list[float] = []
    ox, oy, oz = box.offset
    for axis, half in zip(axes, box.half_extents):
        inv = (1.0 / half) if half > 1e-6 else 1e6
        dot_off = axis[0] * ox + axis[1] * oy + axis[2] * oz
        # Viewer world has vx = -ux -> negate X coefficient so dot(row, vec4(vWorld, 1)) == Unity local coord!
        rows.extend([
            round(-axis[0] * inv, 5),
            round(axis[1] * inv, 5),
            round(axis[2] * inv, 5),
            round(-dot_off * inv, 5),
        ])
    return rows


def pack_viewer_light(
    light: ChunkLight,
    *,
    dc: int | None = None,
    states: list[int] | None = None,
) -> dict[str, Any] | None:
    """Convert a ChunkLight into compact viewer-frame JSON, or None if non-contributing."""
    if light.type not in (LIGHT_SPOT, LIGHT_POINT):
        return None
    if light.shadow_only or light.character_only or not (light.range > 0.05):
        return None
    cr, cg, cb = light.color
    if not (cr > 1e-5 or cg > 1e-5 or cb > 1e-5):
        return None
    if not all(math.isfinite(v) for v in (*light.position, *light.direction, cr, cg, cb, light.range)):
        return None

    spot = light.type == LIGHT_SPOT
    dx, dy, dz = -light.direction[0], light.direction[1], light.direction[2]
    dlen = math.hypot(dx, dy, dz)
    if dlen > 1e-6:
        dx, dy, dz = dx / dlen, dy / dlen, dz / dlen
    else:
        dx, dy, dz = 0.0, -1.0, 0.0

    entry: dict[str, Any] = {
        "id": light.id,
        "k": 0 if spot else 1,  # 0 = spot, 1 = point/tube
        "p": [round(-light.position[0], 3), round(light.position[1], 3), round(light.position[2], 3)],
        "d": [round(dx, 5), round(dy, 5), round(dz, 5)],
        "c": [round(cr, 4), round(cg, 4), round(cb, 4)],
        "r": round(light.range, 3),
        "e": round(light.falloff_exponent, 4),
    }
    if spot:
        entry["ang"] = [round(light.spot_angle, 2), round(min(light.inner_spot_angle, light.spot_angle), 2)]
    elif light.tube_length > 1e-3:
        entry["tl"] = round(light.tube_length, 3)
    if light.soft_source_radius > 1e-3:
        entry["sr"] = round(light.soft_source_radius, 3)
    if abs(light.specular_intensity - 1.0) > 1e-3:
        entry["sp"] = round(light.specular_intensity, 3)
    if abs(light.volumetric_scattering - 1.0) > 1e-3:
        entry["vs"] = round(light.volumetric_scattering, 3)
    if light.priority != 0:
        entry["pr"] = int(light.priority)
    if light.distance_fade is not None:
        falloff, culling = light.distance_fade
        if culling > 0.0:
            entry["df"] = [round(falloff, 2), round(culling, 2)]
    if light.culling_box is not None:
        entry["bx"] = {
            "m": _inverse_box_viewer_rows(light.culling_box),
            "t": round(light.culling_box.falloff_threshold, 4),
        }
    if dc is not None:
        entry["dc"] = int(dc)
    if states:
        entry["st"] = sorted(set(states))
    return entry
