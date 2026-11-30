"""Strict MemoryPack binary reader for ``GameplayConfig/MultiTriggerTable.json``."""
from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any

from scripts.game_data.multi_trigger_native import (
    TRIGGER_SHAPES,
    validate_multi_trigger_native_contract,
)

NULL_COUNT = 0xFFFFFFFF


class MultiTriggerDecodeError(ValueError):
    """Raised when MultiTriggerTable binary bytes violate the authenticated schema."""


def is_multi_trigger_table_path(relative_path: str) -> bool:
    return relative_path.replace("\\", "/").lstrip("/") == "GameplayConfig/MultiTriggerTable.json"


def _need(data: bytes, offset: int, size: int, field: str) -> None:
    if offset + size > len(data):
        raise MultiTriggerDecodeError(f"{field}: truncated")


def _u8(data: bytes, offset: int, field: str) -> tuple[int, int]:
    _need(data, offset, 1, field)
    return data[offset], offset + 1


def _bool(data: bytes, offset: int, field: str) -> tuple[bool, int]:
    val, offset = _u8(data, offset, field)
    if val not in (0, 1):
        raise MultiTriggerDecodeError(f"{field}: invalid bool {val}")
    return bool(val), offset


def _i32(data: bytes, offset: int, field: str) -> tuple[int, int]:
    _need(data, offset, 4, field)
    return struct.unpack_from("<i", data, offset)[0], offset + 4


def _u64(data: bytes, offset: int, field: str) -> tuple[int, int]:
    _need(data, offset, 8, field)
    return struct.unpack_from("<Q", data, offset)[0], offset + 8


def _f32(data: bytes, offset: int, field: str) -> tuple[float, int]:
    _need(data, offset, 4, field)
    val = struct.unpack_from("<f", data, offset)[0]
    if not math.isfinite(val):
        raise MultiTriggerDecodeError(f"{field}: non-finite float")
    return val, offset + 4


def _vec3(data: bytes, offset: int, field: str) -> tuple[list[float], int]:
    x, offset = _f32(data, offset, f"{field}.x")
    y, offset = _f32(data, offset, f"{field}.y")
    z, offset = _f32(data, offset, f"{field}.z")
    return [x, y, z], offset


def _count(data: bytes, offset: int, field: str, limit: int = 100_000) -> tuple[int | None, int]:
    _need(data, offset, 4, field)
    raw = struct.unpack_from("<I", data, offset)[0]
    if raw == NULL_COUNT:
        return None, offset + 4
    if raw > limit:
        raise MultiTriggerDecodeError(f"{field}: invalid count {raw}")
    return raw, offset + 4


def decode_multi_trigger_table(
    data: bytes, *, game_root: Path | None = None
) -> dict[str, Any]:
    native = validate_multi_trigger_native_contract(game_root=game_root)
    if native.get("status") != "validated":
        raise MultiTriggerDecodeError(
            f"multiTriggerNative:{native.get('status')}:{native.get('detail')}"
        )
    if not data:
        raise MultiTriggerDecodeError("empty payload")
    root_hdr, offset = _u8(data, 0, "root.memberCount")
    if root_hdr != 1:
        raise MultiTriggerDecodeError(f"root.memberCount={root_hdr}; expected 1")
    dict_count, offset = _count(data, offset, "data.count", 100_000)
    if dict_count is None:
        raise MultiTriggerDecodeError("data dictionary is null")

    table: dict[str, list[dict[str, Any]]] = {}
    multi_count = 0
    trigger_count = 0
    point_count = 0
    seen_keys: set[int] = set()
    for d_idx in range(dict_count):
        key, offset = _u64(data, offset, f"data[{d_idx}].key")
        if key in seen_keys:
            raise MultiTriggerDecodeError(f"duplicate MultiTriggerData key {key}")
        seen_keys.add(key)
        list_count, offset = _count(data, offset, f"data[{key}].count", 100_000)
        if list_count is None:
            raise MultiTriggerDecodeError(f"data[{key}] list is null")
        rows: list[dict[str, Any]] = []
        for r_idx in range(list_count):
            r_label = f"data[{key}][{r_idx}]"
            r_hdr, offset = _u8(data, offset, f"{r_label}.memberCount")
            if r_hdr != 2:
                raise MultiTriggerDecodeError(f"{r_label}.memberCount={r_hdr}; expected 2")
            server_id, offset = _u64(data, offset, f"{r_label}.serverId")
            trig_count, offset = _count(data, offset, f"{r_label}.triggers.count", 100_000)
            if trig_count is None:
                raise MultiTriggerDecodeError(f"{r_label}.triggers is null")
            triggers: list[dict[str, Any]] = []
            for t_idx in range(trig_count):
                t_label = f"{r_label}.triggers[{t_idx}]"
                t_hdr, offset = _u8(data, offset, f"{t_label}.memberCount")
                if t_hdr != 15:
                    raise MultiTriggerDecodeError(f"{t_label}.memberCount={t_hdr}; expected 15")
                center, offset = _vec3(data, offset, f"{t_label}.center")
                check_angle, offset = _f32(data, offset, f"{t_label}.checkAngle")
                check_height, offset = _f32(data, offset, f"{t_label}.checkHeight")
                check_offset, offset = _vec3(data, offset, f"{t_label}.checkOffset")
                check_radius, offset = _f32(data, offset, f"{t_label}.checkRadius")
                interactive_dir, offset = _bool(data, offset, f"{t_label}.interactiveDirectionCheck")
                in_vol_perf, offset = _bool(data, offset, f"{t_label}.inTriggerVolumePerformance")
                is_important, offset = _bool(data, offset, f"{t_label}.isImportant")
                player_dir, offset = _bool(data, offset, f"{t_label}.playerDirectionCheck")
                poly_height, offset = _f32(data, offset, f"{t_label}.polyLineHeight")
                pts_count, offset = _count(data, offset, f"{t_label}.polyLinePoints.count", 100_000)
                points: list[list[float]] | None
                if pts_count is None:
                    points = None
                else:
                    points = []
                    for p_idx in range(pts_count):
                        pt, offset = _vec3(data, offset, f"{t_label}.polyLinePoints[{p_idx}]")
                        points.append(pt)
                    point_count += pts_count
                radius, offset = _f32(data, offset, f"{t_label}.radius")
                shape, offset = _i32(data, offset, f"{t_label}.shape")
                if shape not in TRIGGER_SHAPES:
                    raise MultiTriggerDecodeError(f"{t_label}.shape: unknown enum {shape}")
                size, offset = _vec3(data, offset, f"{t_label}.size")
                trigger_id, offset = _i32(data, offset, f"{t_label}.triggerId")
                triggers.append(
                    {
                        "triggerId": trigger_id,
                        "shape": shape,
                        "shapeName": TRIGGER_SHAPES[shape],
                        "center": center,
                        "radius": radius,
                        "size": size,
                        "polyLinePoints": points,
                        "polyLineHeight": poly_height,
                        "isImportant": is_important,
                        "interactiveDirectionCheck": interactive_dir,
                        "checkOffset": check_offset,
                        "checkRadius": check_radius,
                        "checkHeight": check_height,
                        "checkAngle": check_angle,
                        "playerDirectionCheck": player_dir,
                        "inTriggerVolumePerformance": in_vol_perf,
                    }
                )
                trigger_count += 1
            rows.append({"serverId": server_id, "triggers": triggers})
            multi_count += 1
        table[str(key)] = rows

    if offset != len(data):
        raise MultiTriggerDecodeError(f"trailing bytes: {len(data) - offset}")
    return {
        "status": "exact",
        "schemaStatus": "named_exact",
        "wholeSchemaExact": True,
        "physicalEOF": True,
        "serializedMemberCount": 1,
        "bytesConsumed": offset,
        "entryCount": trigger_count,
        "parentCount": len(table),
        "multiTriggerCount": multi_count,
        "polyLinePointCount": point_count,
        "values": table,
    }


def frame_multi_trigger_table(
    data: bytes, *, game_root: Path | None = None
) -> dict[str, Any]:
    decoded = decode_multi_trigger_table(data, game_root=game_root)
    return {k: v for k, v in decoded.items() if k != "values"}


__all__ = [
    "MultiTriggerDecodeError",
    "decode_multi_trigger_table",
    "frame_multi_trigger_table",
    "is_multi_trigger_table_path",
]
