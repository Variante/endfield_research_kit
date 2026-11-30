"""Strict MemoryPack binary reader for ``LevelGenForRuntime/FactoryChapterSimpleData/*.json``."""
from __future__ import annotations

import math
import struct
from pathlib import Path, PurePosixPath
from typing import Any

from scripts.game_data.factory_chapter_simple_data_native import (
    validate_factory_chapter_simple_data_native_contract,
)
from scripts.game_data.string_pool import StringPool, StringPoolDecodeError

NULL_COUNT = 0xFFFFFFFF


class FactoryChapterSimpleDataDecodeError(ValueError):
    """Raised when a FactoryChapterSimpleData payload violates the authenticated wire schema."""


def is_factory_chapter_simple_data_path(relative_path: str) -> bool:
    norm = relative_path.replace("\\", "/").lstrip("/")
    if norm.startswith("Data/Json/"):
        norm = norm.removeprefix("Data/Json/")
    elif norm.startswith("Json/"):
        norm = norm.removeprefix("Json/")
    p = PurePosixPath(norm)
    return (
        len(p.parts) == 3
        and p.parts[:2] == ("LevelGenForRuntime", "FactoryChapterSimpleData")
        and p.name.startswith("FactoryChapterSimpleData_")
        and p.suffix.casefold() == ".json"
    )


def _need(data: bytes, offset: int, size: int, field: str) -> None:
    if offset + size > len(data):
        raise FactoryChapterSimpleDataDecodeError(f"{field}: truncated")


def _u8(data: bytes, offset: int, field: str) -> tuple[int, int]:
    _need(data, offset, 1, field)
    return data[offset], offset + 1


def _bool(data: bytes, offset: int, field: str) -> tuple[bool, int]:
    val, offset = _u8(data, offset, field)
    if val not in (0, 1):
        raise FactoryChapterSimpleDataDecodeError(f"{field}: invalid bool {val}")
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
        raise FactoryChapterSimpleDataDecodeError(f"{field}: non-finite float")
    return val, offset + 4


def _vec2i(data: bytes, offset: int, field: str) -> tuple[list[int], int]:
    x, offset = _i32(data, offset, f"{field}.x")
    y, offset = _i32(data, offset, f"{field}.y")
    return [x, y], offset


def _vec3i(data: bytes, offset: int, field: str) -> tuple[list[int], int]:
    x, offset = _i32(data, offset, f"{field}.x")
    y, offset = _i32(data, offset, f"{field}.y")
    z, offset = _i32(data, offset, f"{field}.z")
    return [x, y, z], offset


def _count(data: bytes, offset: int, field: str, limit: int = 100_000) -> tuple[int | None, int]:
    _need(data, offset, 4, field)
    raw = struct.unpack_from("<I", data, offset)[0]
    if raw == NULL_COUNT:
        return None, offset + 4
    if raw > limit:
        raise FactoryChapterSimpleDataDecodeError(f"{field}: invalid count {raw}")
    return raw, offset + 4


def _pool_string(
    data: bytes, offset: int, field: str, strings: StringPool | None
) -> tuple[str | None, int]:
    if strings is None:
        raise FactoryChapterSimpleDataDecodeError(f"{field}: StringPool required")
    idx, offset = _i32(data, offset, f"{field}.poolIndex")
    try:
        return strings.resolve(idx), offset
    except (StringPoolDecodeError, ValueError) as exc:
        raise FactoryChapterSimpleDataDecodeError(f"{field}: {exc}") from exc


def _read_area_list(
    data: bytes, offset: int, field: str
) -> tuple[list[dict[str, Any] | None] | None, int, int]:
    cnt, offset = _count(data, offset, f"{field}.count", 100_000)
    if cnt is None:
        return None, offset, 0
    areas: list[dict[str, Any] | None] = []
    bound_total = 0
    for a_idx in range(cnt):
        a_label = f"{field}[{a_idx}]"
        hdr, offset = _u8(data, offset, f"{a_label}.memberCount")
        if hdr == 0xFF:
            areas.append(None)
            continue
        if hdr != 6:
            raise FactoryChapterSimpleDataDecodeError(f"{a_label}.memberCount={hdr}; expected 6")
        core_height, offset = _f32(data, offset, f"{a_label}.coreRegionHeight")
        index, offset = _i32(data, offset, f"{a_label}.index")
        is_main, offset = _bool(data, offset, f"{a_label}.isMain")
        level_cnt, offset = _i32(data, offset, f"{a_label}.levelCnt")
        lvl_list_cnt, offset = _count(data, offset, f"{a_label}.levelData.count", 100_000)
        levels: list[dict[str, Any] | None] | None
        if lvl_list_cnt is None:
            levels = None
        else:
            levels = []
            for l_idx in range(lvl_list_cnt):
                l_label = f"{a_label}.levelData[{l_idx}]"
                l_hdr, offset = _u8(data, offset, f"{l_label}.memberCount")
                if l_hdr == 0xFF:
                    levels.append(None)
                    continue
                if l_hdr != 2:
                    raise FactoryChapterSimpleDataDecodeError(f"{l_label}.memberCount={l_hdr}; expected 2")
                level_num, offset = _i32(data, offset, f"{l_label}.level")
                bnd_cnt, offset = _count(data, offset, f"{l_label}.levelBounds.count", 100_000)
                bounds: list[dict[str, Any] | None] | None
                if bnd_cnt is None:
                    bounds = None
                else:
                    bounds = []
                    for b_idx in range(bnd_cnt):
                        b_label = f"{l_label}.levelBounds[{b_idx}]"
                        b_hdr, offset = _u8(data, offset, f"{b_label}.memberCount")
                        if b_hdr == 0xFF:
                            bounds.append(None)
                            continue
                        if b_hdr != 2:
                            raise FactoryChapterSimpleDataDecodeError(f"{b_label}.memberCount={b_hdr}; expected 2")
                        size, offset = _vec3i(data, offset, f"{b_label}.size")
                        start, offset = _vec3i(data, offset, f"{b_label}.start")
                        bounds.append({"size": size, "start": start})
                        bound_total += 1
                levels.append({"level": level_num, "levelBounds": bounds})
        max_cnt, offset = _i32(data, offset, f"{a_label}.maxCnt")
        areas.append(
            {
                "coreRegionHeight": core_height,
                "index": index,
                "isMain": is_main,
                "levelCnt": level_cnt,
                "levelData": levels,
                "maxCnt": max_cnt,
            }
        )
    return areas, offset, bound_total


def decode_factory_chapter_simple_data(
    data: bytes,
    *,
    strings: StringPool | None,
    game_root: Path | None = None,
) -> dict[str, Any]:
    native = validate_factory_chapter_simple_data_native_contract(game_root=game_root)
    if native.get("status") != "validated":
        raise FactoryChapterSimpleDataDecodeError(
            f"factoryChapterSimpleDataNative:{native.get('status')}:{native.get('detail')}"
        )
    if not data:
        raise FactoryChapterSimpleDataDecodeError("empty payload")
    root_hdr, offset = _u8(data, 0, "root.memberCount")
    if root_hdr != 1:
        raise FactoryChapterSimpleDataDecodeError(f"root.memberCount={root_hdr}; expected 1")
    scene_count, offset = _count(data, offset, "subScenes.count", 100_000)
    if scene_count is None:
        raise FactoryChapterSimpleDataDecodeError("subScenes dictionary is null")

    sub_scenes: dict[str, dict[str, Any] | None] = {}
    seen_keys: set[int] = set()
    mine_total = 0
    region_total = 0
    area_total = 0
    crop_total = 0
    bound_total = 0

    for s_idx in range(scene_count):
        key, offset = _u64(data, offset, f"subScenes[{s_idx}].key")
        if key in seen_keys:
            raise FactoryChapterSimpleDataDecodeError(f"duplicate subScenes key {key}")
        seen_keys.add(key)
        s_label = f"subScenes[{key}]"
        s_hdr, offset = _u8(data, offset, f"{s_label}.memberCount")
        if s_hdr == 0xFF:
            sub_scenes[str(key)] = None
            continue
        if s_hdr != 3:
            raise FactoryChapterSimpleDataDecodeError(f"{s_label}.memberCount={s_hdr}; expected 3")
        level_id, offset = _pool_string(data, offset, f"{s_label}.levelId", strings)

        mines_cnt, offset = _count(data, offset, f"{s_label}.mines.count", 100_000)
        mines: list[dict[str, Any] | None] | None
        if mines_cnt is None:
            mines = None
        else:
            mines = []
            for m_idx in range(mines_cnt):
                m_label = f"{s_label}.mines[{m_idx}]"
                m_hdr, offset = _u8(data, offset, f"{m_label}.memberCount")
                if m_hdr == 0xFF:
                    mines.append(None)
                    continue
                if m_hdr != 7:
                    raise FactoryChapterSimpleDataDecodeError(f"{m_label}.memberCount={m_hdr}; expected 7")
                dens_cnt, offset = _count(data, offset, f"{m_label}.densityLevel.count", 100_000)
                density: list[int] | None
                if dens_cnt is None:
                    density = None
                else:
                    density = []
                    for d_idx in range(dens_cnt):
                        dv, offset = _i32(data, offset, f"{m_label}.densityLevel[{d_idx}]")
                        density.append(dv)
                item_id, offset = _pool_string(data, offset, f"{m_label}.itemId", strings)
                logic_mine_id, offset = _u64(data, offset, f"{m_label}.logicMineDataId")
                mine_height, offset = _f32(data, offset, f"{m_label}.mineHeight")
                mine_offset, offset = _f32(data, offset, f"{m_label}.offset")
                proto_id, offset = _pool_string(data, offset, f"{m_label}.protoId", strings)
                t_hdr, offset = _u8(data, offset, f"{m_label}.trans.memberCount")
                trans: dict[str, Any] | None
                if t_hdr == 0xFF:
                    trans = None
                else:
                    if t_hdr != 3:
                        raise FactoryChapterSimpleDataDecodeError(f"{m_label}.trans.memberCount={t_hdr}; expected 3")
                    face, offset = _i32(data, offset, f"{m_label}.trans.face")
                    pos2, offset = _vec2i(data, offset, f"{m_label}.trans.position")
                    vox3, offset = _vec3i(data, offset, f"{m_label}.trans.voxelPosition")
                    trans = {"face": face, "position": pos2, "voxelPosition": vox3}
                mines.append(
                    {
                        "densityLevel": density,
                        "itemId": item_id,
                        "logicMineDataId": logic_mine_id,
                        "mineHeight": mine_height,
                        "offset": mine_offset,
                        "protoId": proto_id,
                        "trans": trans,
                    }
                )
                mine_total += 1

        reg_cnt, offset = _count(data, offset, f"{s_label}.regions.count", 100_000)
        regions: list[dict[str, Any] | None] | None
        if reg_cnt is None:
            regions = None
        else:
            regions = []
            for r_idx in range(reg_cnt):
                r_label = f"{s_label}.regions[{r_idx}]"
                r_hdr, offset = _u8(data, offset, f"{r_label}.memberCount")
                if r_hdr == 0xFF:
                    regions.append(None)
                    continue
                if r_hdr != 4:
                    raise FactoryChapterSimpleDataDecodeError(f"{r_label}.memberCount={r_hdr}; expected 4")
                areas, offset, b1 = _read_area_list(data, offset, f"{r_label}.areas")
                crops, offset, b2 = _read_area_list(data, offset, f"{r_label}.cropPanels")
                dyn_entity_id, offset = _u64(data, offset, f"{r_label}.dynamicEntityId")
                region_id, offset = _pool_string(data, offset, f"{r_label}.regionId", strings)
                if areas is not None:
                    area_total += sum(1 for a in areas if a is not None)
                if crops is not None:
                    crop_total += sum(1 for c in crops if c is not None)
                bound_total += b1 + b2
                regions.append(
                    {
                        "areas": areas,
                        "cropPanels": crops,
                        "dynamicEntityId": dyn_entity_id,
                        "regionId": region_id,
                    }
                )
                region_total += 1

        sub_scenes[str(key)] = {
            "levelId": level_id,
            "mines": mines,
            "regions": regions,
        }

    if offset != len(data):
        raise FactoryChapterSimpleDataDecodeError(f"trailing bytes: {len(data) - offset}")
    return {
        "status": "exact",
        "schemaStatus": "named_exact",
        "wholeSchemaExact": True,
        "physicalEOF": True,
        "serializedMemberCount": 1,
        "bytesConsumed": offset,
        "entryCount": len(sub_scenes),
        "mineCount": mine_total,
        "regionCount": region_total,
        "areaCount": area_total,
        "cropPanelCount": crop_total,
        "boundCount": bound_total,
        "values": sub_scenes,
    }


def frame_factory_chapter_simple_data(
    data: bytes,
    *,
    strings: StringPool | None,
    game_root: Path | None = None,
) -> dict[str, Any]:
    decoded = decode_factory_chapter_simple_data(data, strings=strings, game_root=game_root)
    return {k: v for k, v in decoded.items() if k != "values"}


__all__ = [
    "FactoryChapterSimpleDataDecodeError",
    "decode_factory_chapter_simple_data",
    "frame_factory_chapter_simple_data",
    "is_factory_chapter_simple_data_path",
]
