"""Chunk rows, StreamingChunkData properties and InitChunkData water surfaces.

Read after endfield-noclip (0BSD) ``packages/formats/src/endfield/mono-objects.ts``
(``readChunkRows``, ``forEachProperty``), ``streaming-chunk-data.ts``
(``assetProperty``) and ``docs/game-data/water.md``.

Proves (``exact`` framing, both files decoded with ``decode_init_chunk``):

- the chunk-row table: root vectors 3 (u32 entity id), 4 (u8 row kind) and
  5 (row tables), equal lengths;
- the property table of a non-Mono row (kind != 1): row table field 3 holds
  vectors 3 (u32 key), 4 (u8 value code) and 5 (offsets to each value);
- value code 15 (Asset) stores a u64 StringPathHash and a u32 kind.

Water surfaces (``conditional``: field meanings follow noclip's water.md and
are not re-derived from native code here) are InitChunkData component 30
(104 bytes per entity): u32 render-type mask, i32 mesh id, f32x16
object-to-world matrix (column-major) at +8, param0 (f32x4) at +72, param1 at
+88. The mesh and the WaterConfig asset come from the same entity's
StreamingChunkData property keys 0xff000000 and 0xff010000. Components 0-5
are the entity AABB centre and half extents, 21 its 64-byte name.

Not proved: the WaterConfig/material contents or how the runtime shades
water; the render-type mask bits; Mono (kind 1) component properties.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterator

from scripts.game_data.streaming.init_chunk_draws import (
    InitChunkDrawError,
    _element,
    _field,
    _target,
    _u32,
    _vector,
)

VALUE_ASSET = 15
WATER_COMPONENT = 30
WATER_STRIDE = 104
WATER_MESH_KEY = 0xFF000000
WATER_CONFIG_KEY = 0xFF010000


@dataclass(frozen=True)
class ChunkRow:
    id: int
    kind: int
    table: int


@dataclass(frozen=True)
class WaterSurface:
    id: int
    name: str
    type_mask: int
    matrix: tuple[float, ...]  # 16 floats, column-major, Unity world
    bounds: tuple[float, ...] | None  # centre xyz + half extents xyz
    param0: tuple[float, float, float, float]
    param1: tuple[float, float, float, float]


def iter_chunk_rows(data: bytes) -> Iterator[ChunkRow]:
    root = _u32(data, 0)
    ids, count = _vector(data, root, 3)
    kinds, kind_count = _vector(data, root, 4)
    tables, table_count = _vector(data, root, 5)
    if not (count == kind_count == table_count):
        raise InitChunkDrawError(f"chunk rows: {count} ids, {kind_count} kinds, {table_count} tables")
    for index in range(count):
        yield ChunkRow(_u32(data, ids + 4 * index), data[kinds + index], _element(data, tables, index))


def row_properties(data: bytes, row: ChunkRow) -> Iterator[tuple[int, int, int]]:
    """(key, value code, value address) of a non-Mono row's property table."""
    if row.kind == 1:
        return
    field = _field(data, row.table, 3)
    if field is None:
        return
    table = _target(data, field)
    keys, count = _vector(data, table, 3)
    codes, code_count = _vector(data, table, 4)
    values, value_count = _vector(data, table, 5)
    if not (count == code_count == value_count):
        raise InitChunkDrawError(f"row {row.id}: {count} keys, {code_count} codes, {value_count} values")
    for index in range(count):
        yield _u32(data, keys + 4 * index), data[codes + index], _target(data, values + 4 * index)


def asset_properties(data: bytes, keys: set[int]) -> dict[int, dict[int, int]]:
    """entity id -> {key: StringPathHash} for Asset-coded properties among ``keys``."""
    out: dict[int, dict[int, int]] = {}
    for row in iter_chunk_rows(data):
        for key, code, at in row_properties(data, row):
            if key in keys and code == VALUE_ASSET:
                bound = out.setdefault(row.id, {})
                if key in bound:
                    raise InitChunkDrawError(f"row {row.id}: asset key {key:08X} bound twice")
                bound[key] = struct.unpack_from("<Q", data, at)[0]
    return out


VALUE_INT4 = 13
HLOD_LINK_KEY = 0xFF000000


@dataclass(frozen=True)
class HlodLink:
    parent: int | None  # entity id of the parent cluster, None at the top
    child_count: int  # entities naming this one as parent (0: not a cluster)
    index: int  # index among the parent's children, -1 without a parent


def hlod_links(data: bytes) -> dict[int, HlodLink]:
    """entity id -> HLODInfo link (after noclip ``StreamingChunk.hlodLink``).

    Key 0xff000000 coded Int4 (value code 13) holds i32x4 (entity id,
    parent cluster id, child count, index in parent). The same key is an
    Asset (mesh) on other archetypes, so only Int4 values count. A zeroed
    record means "unlinked" and is skipped; a record naming another entity
    is an error.
    """
    out: dict[int, HlodLink] = {}
    for row in iter_chunk_rows(data):
        for key, code, at in row_properties(data, row):
            if key != HLOD_LINK_KEY or code != VALUE_INT4:
                continue
            own, parent, child_count, index = struct.unpack_from("<4i", data, at)
            if own == 0:
                break
            if own & 0xFFFFFFFF != row.id:
                raise InitChunkDrawError(f"row {row.id}: HLOD link names entity {own & 0xFFFFFFFF}")
            out[row.id] = HlodLink(None if parent == 0 else parent & 0xFFFFFFFF, child_count, index)
            break
    return out


def iter_water_surfaces(data: bytes) -> Iterator[WaterSurface]:
    """Component-30 rows of a decoded InitChunkData (normally the Global chunk)."""
    root = _u32(data, 0)
    id_groups, group_count = _vector(data, root, 6)
    data_groups, data_count = _vector(data, root, 7)
    if group_count != data_count:
        raise InitChunkDrawError(f"{group_count} id groups, {data_count} data groups")
    for group_index in range(group_count):
        ids, count = _vector(data, _element(data, id_groups, group_index), 0)
        group = _element(data, data_groups, group_index)
        descriptors, descriptor_count = _vector(data, group, 3)
        blob_field = _field(data, group, 4)
        if blob_field is None:
            continue
        blob, _ = _vector(data, _target(data, blob_field), 0)
        columns: dict[int, tuple[int, int]] = {}
        cursor = 0
        for index in range(descriptor_count):
            type_id, stride, _reserved = struct.unpack_from("<HHI", data, descriptors + index * 8)
            columns[type_id] = (blob + cursor, stride)
            cursor += count * stride
        if WATER_COMPONENT not in columns:
            continue
        at, stride = columns[WATER_COMPONENT]
        if stride != WATER_STRIDE:
            raise InitChunkDrawError(f"water component stride {stride}, expected {WATER_STRIDE}")
        has_bounds = all(column in columns and columns[column][1] == 4 for column in range(6))
        name_column = columns.get(21)
        for entity in range(count):
            row = at + entity * stride
            mask, _mesh_id = struct.unpack_from("<Ii", data, row)
            bounds = None
            if has_bounds:
                bounds = tuple(struct.unpack_from("<f", data, columns[c][0] + 4 * entity)[0] for c in range(6))
            name = ""
            if name_column:
                start = name_column[0] + entity * name_column[1]
                name = data[start:start + name_column[1]].split(b"\0", 1)[0].decode("utf-8", "replace")
            yield WaterSurface(
                id=_u32(data, ids + 4 * entity),
                name=name,
                type_mask=mask,
                matrix=struct.unpack_from("<16f", data, row + 8),
                bounds=bounds,
                param0=struct.unpack_from("<4f", data, row + 72),
                param1=struct.unpack_from("<4f", data, row + 88),
            )
