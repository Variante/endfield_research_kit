"""Scattered foliage grids (`GrassGrid_*` and `TreeGrid_*`) in `InitChunkData` + `StreamingChunkData`.

Reimplemented from ``tools/endfield-kitchensink/packages/formats/src/endfield/foliage-grids.ts``
and ``docs/game-data/world.md#foliage-grids``:

* Proxy rows (chunk object kind ``3``) carry ``ProxyEntityType`` in u8 field 2:
  ``7`` = ``GrassGrid``, ``9`` = ``TreeGrid``.
* ``StreamingChunkData`` holds the batch table in the proxy's property table:
  ``0xFF050000`` (i32 count), and per batch ``i``: ``0xFF060000|i`` (u32 key),
  ``0xFF070000|i`` (Asset u64 material StringPathHash), ``0xFF080000|i``
  (Asset u64 mesh StringPathHash), ``0xFF090000|i`` (i32 submesh).
* ``InitChunkData`` holds the ECS archetypes in the proxy's property table:
  ``0xFF000000`` (i32 archetype count), and per archetype ``a``:
  ``0xFF020000|a`` (i32 entity count), ``0xFF030000|a`` (Blob: 8-byte column
  descriptors ``<HHI``), ``0xFF040000|a`` (Blob: column-major archetype bytes).
* Grass clusters store ``u32 instance_count`` + ``4 * 2^k`` 96-byte instance
  records in column ``37 + k`` (``k in 0..3``); tree entities store one 96-byte
  instance record in column ``80``. Each 96-byte record starts with a 64-byte
  column-major 4x4 object-to-world matrix followed by two vec4 shader params.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Sequence

from scripts.game_data.streaming.chunk_properties import ChunkRow, iter_chunk_rows, row_properties
from scripts.game_data.streaming.init_chunk_draws import (
    InitChunkDrawError,
    _field,
    _target,
    _u32,
    _vector,
)

PROXY_KIND = 3
FOLIAGE_GRASS = 7
FOLIAGE_TREE = 9

ARCHETYPE_COUNT_KEY = 0xFF000000
ENTITY_COUNT_KEY = 0xFF020000
DESCRIPTORS_KEY = 0xFF030000
BLOB_KEY = 0xFF040000
BATCH_COUNT_KEY = 0xFF050000
BATCH_KEY_KEY = 0xFF060000
BATCH_MATERIAL_KEY = 0xFF070000
BATCH_MESH_KEY = 0xFF080000
BATCH_SUBMESH_KEY = 0xFF090000

VALUE_INT = 2
VALUE_UINT = 3
VALUE_ASSET = 15
VALUE_BLOB = 17

LOD_INFO_COMPONENT = 6
LOD_INFO_SIZE = 20
DRAW_INFO_FIRST = 8
DRAW_INFO_LAST = 14
DRAW_INFO_SIZE = 24
GRASS_CLUSTER_FIRST = 37
GRASS_CLUSTER_LAST = 40
TREE_INSTANCE_COMPONENT = 80
INSTANCE_STRIDE = 96


@dataclass(frozen=True)
class FoliageBatch:
    key: int
    material_hash: int
    mesh_hash: int
    submesh: int


@dataclass(frozen=True)
class FoliageDraw:
    mesh_hash: int
    material_hash: int
    submesh: int
    flags: int
    lod_max_sq: float
    lod_min_sq: float
    lod: int
    sparsity: float


@dataclass(frozen=True)
class FoliageCluster:
    bounds: tuple[float, float, float, float, float, float]  # cx, cy, cz, ex, ey, ez (Unity world)
    renderer_half_size: float
    draws: tuple[FoliageDraw, ...]
    instance_count: int
    matrices_le_f32: bytes  # instance_count * 64 raw little-endian f32 matrix bytes (Unity world)


@dataclass(frozen=True)
class FoliageGrid:
    grid_type: int  # 7 = Grass, 9 = Tree
    entity_id: int
    level_tag: int
    name: str
    clusters: tuple[FoliageCluster, ...]


def _proxy_foliage_type(data: bytes, row: ChunkRow) -> int | None:
    if row.kind != PROXY_KIND:
        return None
    f2 = _field(data, row.table, 2)
    if f2 is None:
        return None
    ptype = data[f2]
    if ptype in (FOLIAGE_GRASS, FOLIAGE_TREE):
        return ptype
    return None


def has_foliage_grids(init_data: bytes) -> bool:
    """Fast check whether a decoded ``InitChunkData`` buffer contains any GrassGrid or TreeGrid proxy."""
    for row in iter_chunk_rows(init_data):
        if _proxy_foliage_type(init_data, row) is not None:
            return True
    return False


def _read_blob_value(data: bytes, at: int) -> bytes:
    inner_field = _field(data, at, 0)
    if inner_field is None:
        return b""
    inner = _target(data, inner_field)
    vec_field = _field(data, inner, 0)
    if vec_field is None:
        return b""
    vec_start, vec_len = _vector(data, inner, 0)
    return data[vec_start : vec_start + vec_len]


def _int_prop(props: dict[int, tuple[int, int]], data: bytes, key: int, grid_id: int) -> int:
    entry = props.get(key)
    if entry is None or entry[0] != VALUE_INT:
        raise InitChunkDrawError(f"foliage grid {grid_id}: missing int property 0x{key:08X}")
    return struct.unpack_from("<i", data, entry[1])[0]


def _uint_prop(props: dict[int, tuple[int, int]], data: bytes, key: int, grid_id: int) -> int:
    entry = props.get(key)
    if entry is None or entry[0] != VALUE_UINT:
        raise InitChunkDrawError(f"foliage grid {grid_id}: missing uint property 0x{key:08X}")
    return struct.unpack_from("<I", data, entry[1])[0]


def _asset_prop(props: dict[int, tuple[int, int]], data: bytes, key: int, grid_id: int) -> int:
    entry = props.get(key)
    if entry is None or entry[0] != VALUE_ASSET:
        raise InitChunkDrawError(f"foliage grid {grid_id}: missing asset property 0x{key:08X}")
    return struct.unpack_from("<Q", data, entry[1])[0]


def _blob_prop(props: dict[int, tuple[int, int]], data: bytes, key: int, grid_id: int) -> bytes:
    entry = props.get(key)
    if entry is None or entry[0] != VALUE_BLOB:
        raise InitChunkDrawError(f"foliage grid {grid_id}: missing blob property 0x{key:08X}")
    return _read_blob_value(data, entry[1])


def _read_batches(stream_data: bytes, stream_row: ChunkRow, grid_id: int) -> list[FoliageBatch]:
    props = {k: (code, at) for k, code, at in row_properties(stream_data, stream_row)}
    count = _int_prop(props, stream_data, BATCH_COUNT_KEY, grid_id)
    batches: list[FoliageBatch] = []
    for i in range(count):
        batches.append(
            FoliageBatch(
                key=_uint_prop(props, stream_data, BATCH_KEY_KEY | i, grid_id),
                material_hash=_asset_prop(props, stream_data, BATCH_MATERIAL_KEY | i, grid_id),
                mesh_hash=_asset_prop(props, stream_data, BATCH_MESH_KEY | i, grid_id),
                submesh=_int_prop(props, stream_data, BATCH_SUBMESH_KEY | i, grid_id),
            )
        )
    return batches


def _read_cluster_draws(
    blob: bytes,
    at: int,
    capacity: int,
    grid_type: int,
    batches: Sequence[FoliageBatch],
    by_key: dict[int, FoliageBatch],
    grid_id: int,
) -> tuple[FoliageDraw, ...]:
    count = struct.unpack_from("<I", blob, at)[0]
    if count > capacity:
        raise InitChunkDrawError(f"foliage grid {grid_id}: {count} draws exceed capacity {capacity}")
    raw_draws: list[tuple[FoliageBatch, int, float, float, float]] = []
    for d in range(count):
        info = at + 4 + d * DRAW_INFO_SIZE
        lod_at = at + 4 + capacity * DRAW_INFO_SIZE + d * 8
        lod_max_sq, lod_min_sq = struct.unpack_from("<ff", blob, lod_at)
        if grid_type == FOLIAGE_GRASS:
            bkey = struct.unpack_from("<I", blob, info + 4)[0]
            sparsity = struct.unpack_from("<f", blob, info + 8)[0]
            flags = struct.unpack_from("<I", blob, info + 12)[0]
            batch = by_key.get(bkey)
        else:
            bidx = struct.unpack_from("<I", blob, info + 12)[0]
            sparsity = 1.0
            flags = struct.unpack_from("<I", blob, info + 16)[0]
            batch = batches[bidx] if bidx < len(batches) else None
        if batch is None:
            raise InitChunkDrawError(f"foliage grid {grid_id}: draw {d} names missing batch")
        raw_draws.append((batch, flags, lod_max_sq, lod_min_sq, sparsity))

    uppers = sorted({item[2] for item in raw_draws}, reverse=True)
    rank_of = {u: idx for idx, u in enumerate(uppers)}
    return tuple(
        FoliageDraw(
            mesh_hash=batch.mesh_hash,
            material_hash=batch.material_hash,
            submesh=batch.submesh,
            flags=flags,
            lod_max_sq=lod_max_sq,
            lod_min_sq=lod_min_sq,
            lod=rank_of[lod_max_sq],
            sparsity=sparsity,
        )
        for batch, flags, lod_max_sq, lod_min_sq, sparsity in raw_draws
    )


def _read_archetypes(
    init_data: bytes,
    init_row: ChunkRow,
    batches: Sequence[FoliageBatch],
    grid_type: int,
    grid_id: int,
) -> tuple[FoliageCluster, ...]:
    props = {k: (code, at) for k, code, at in row_properties(init_data, init_row)}
    by_key = {b.key: b for b in batches}
    arch_count = _int_prop(props, init_data, ARCHETYPE_COUNT_KEY, grid_id)
    clusters: list[FoliageCluster] = []

    for a in range(arch_count):
        count = _int_prop(props, init_data, ENTITY_COUNT_KEY | a, grid_id)
        desc = _blob_prop(props, init_data, DESCRIPTORS_KEY | a, grid_id)
        blob = _blob_prop(props, init_data, BLOB_KEY | a, grid_id)
        if len(desc) % 8 != 0:
            raise InitChunkDrawError(f"foliage grid {grid_id} archetype {a}: descriptor size {len(desc)}")

        columns: dict[int, tuple[int, int]] = {}
        cursor = 0
        for idx in range(len(desc) // 8):
            col_id, stride, _reserved = struct.unpack_from("<HHI", desc, idx * 8)
            columns[col_id] = (cursor, stride)
            cursor += count * stride
        if cursor != len(blob):
            raise InitChunkDrawError(
                f"foliage grid {grid_id} archetype {a}: column bytes {cursor} != blob {len(blob)}"
            )

        if not all(c in columns and columns[c][1] == 4 for c in range(6)):
            raise InitChunkDrawError(f"foliage grid {grid_id} archetype {a}: missing AABB columns")
        lod_col = columns.get(LOD_INFO_COMPONENT)
        has_lod_info = lod_col is not None and lod_col[1] == LOD_INFO_SIZE

        draw_col: tuple[int, int, int] | None = None
        inst_col: tuple[int, int, int] | None = None
        for col_id, (off, stride) in columns.items():
            if DRAW_INFO_FIRST <= col_id <= DRAW_INFO_LAST:
                draw_col = (col_id, off, stride)
            if grid_type == FOLIAGE_GRASS and GRASS_CLUSTER_FIRST <= col_id <= GRASS_CLUSTER_LAST:
                inst_col = (col_id, off, stride)
            elif grid_type == FOLIAGE_TREE and col_id == TREE_INSTANCE_COMPONENT:
                inst_col = (col_id, off, stride)

        if draw_col is None or inst_col is None:
            raise InitChunkDrawError(f"foliage grid {grid_id} archetype {a}: missing draw or instance column")

        draw_cap = 1 << (draw_col[0] - DRAW_INFO_FIRST)
        if draw_col[2] != 4 + 32 * draw_cap:
            raise InitChunkDrawError(f"foliage grid {grid_id} archetype {a}: unexpected draw stride {draw_col[2]}")

        grass_cap = 0
        expected_inst_stride = INSTANCE_STRIDE
        if grid_type == FOLIAGE_GRASS:
            grass_cap = 4 << (inst_col[0] - GRASS_CLUSTER_FIRST)
            expected_inst_stride = 4 + INSTANCE_STRIDE * grass_cap
        if inst_col[2] != expected_inst_stride:
            raise InitChunkDrawError(
                f"foliage grid {grid_id} archetype {a}: unexpected instance stride {inst_col[2]}"
            )

        b_offs = [columns[c][0] for c in range(6)]
        for e in range(count):
            bounds = tuple(struct.unpack_from("<f", blob, b_offs[c] + e * 4)[0] for c in range(6))
            if has_lod_info and lod_col is not None:
                half_sq = struct.unpack_from("<f", blob, lod_col[0] + e * LOD_INFO_SIZE + 12)[0]
                half_size = math.sqrt(max(0.0, half_sq))
            else:
                half_size = max(bounds[3], bounds[4], bounds[5])

            draws = _read_cluster_draws(
                blob,
                draw_col[1] + e * draw_col[2],
                draw_cap,
                grid_type,
                batches,
                by_key,
                grid_id,
            )
            base = inst_col[1] + e * inst_col[2]
            if grid_type == FOLIAGE_GRASS:
                inst_count = struct.unpack_from("<I", blob, base)[0]
                first = base + 4
                if inst_count > grass_cap:
                    raise InitChunkDrawError(
                        f"foliage grid {grid_id}: cluster count {inst_count} exceeds {grass_cap}"
                    )
            else:
                inst_count = 1
                first = base

            if inst_count == 0 or not draws:
                continue

            mat_buf = bytearray(inst_count * 64)
            for k in range(inst_count):
                src = first + k * INSTANCE_STRIDE
                mat_buf[k * 64 : (k + 1) * 64] = blob[src : src + 64]

            clusters.append(
                FoliageCluster(
                    bounds=bounds,  # type: ignore[arg-type]
                    renderer_half_size=half_size,
                    draws=draws,
                    instance_count=inst_count,
                    matrices_le_f32=bytes(mat_buf),
                )
            )

    return tuple(clusters)


def read_foliage_grids(init_data: bytes, stream_data: bytes) -> list[FoliageGrid]:
    """Decode all GrassGrid and TreeGrid proxies in a paired ``(InitChunkData, StreamingChunkData)``."""
    init_rows = list(iter_chunk_rows(init_data))
    stream_rows = list(iter_chunk_rows(stream_data))
    if len(init_rows) != len(stream_rows):
        raise InitChunkDrawError(
            f"foliage chunk row count mismatch: init={len(init_rows)}, streaming={len(stream_rows)}"
        )
    grids: list[FoliageGrid] = []
    for idx, irow in enumerate(init_rows):
        gtype = _proxy_foliage_type(init_data, irow)
        if gtype is None:
            continue
        srow = stream_rows[idx]
        if srow.id != irow.id:
            raise InitChunkDrawError(f"foliage row {idx}: init id {irow.id} != streaming id {srow.id}")
        name_field = _field(init_data, irow.table, 0)
        if name_field is not None:
            str_at = _target(init_data, name_field)
            str_len = _u32(init_data, str_at)
            name = init_data[str_at + 4 : str_at + 4 + str_len].decode("utf-8", errors="replace")
        else:
            name = ""
        batches = _read_batches(stream_data, srow, irow.id)
        clusters = _read_archetypes(init_data, irow, batches, gtype, irow.id)
        grids.append(
            FoliageGrid(
                grid_type=gtype,
                entity_id=irow.id,
                level_tag=(irow.id >> 27) & 0x1F,
                name=name,
                clusters=clusters,
            )
        )
    return grids
