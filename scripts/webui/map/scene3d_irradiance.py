"""Publish a level's baked irradiance volume as one dense probe grid.

After endfield-noclip (0BSD) ``packages/viewer/src/render/lighting/
irradiance-volume.ts`` and ``frame.wgsl ambient_irradiance``: the game fills
one camera-centred clipmap per IV level; this preview publishes only the
coarsest level (``LEVEL``, 8 m probes), which covers the whole map, as a
static dense grid, and the finer levels 0 and 1 (0.5 m / 2 m probes) as one
dense block per stored cell (``FINE_LEVELS``), which the viewer copies into
camera-centred clipmap textures. Evidence is conditional: the cell and probe
reading is noclip's (see ``scripts/game_data/irradiance_cells.py``) and the
base bake and complete alternate bakes are published separately. Sparse
state patches need a cell selection rule and are not mixed into the base.

Output ``<level>/irradiance.bin.gz`` (gzip), Unity world frame, x fastest,
then y, then z:

* A: ``nx*ny*nz`` u32 words, the probes' L0 as packed R11G11B10F (the GL
  ``R11F_G11F_B10F`` / ``UNSIGNED_INT_10F_11F_11F_REV`` layout);
* B: per z slice, three slabs (R, G, B) of ``ny`` rows of ``nx`` rgba8
  words: L1 direction ``xyz*4-2`` relative to that channel's L0, alpha =
  validity (only the R slab's alpha is read, as noclip does).

Missing probes are stored as zero light with full validity, which is what
noclip's coarsest level falls back to.

Fine cells: ``<level>/iv/<ivLevel>_<x>_<y>_<z>.bin.gz``: A as above over
the cell's ``n^3`` probes (``n = 64 / 2^ivLevel``), then B channel-major
(all R words, all G, all B, each x,y,z-major, so the viewer uploads one
slab per channel); x/y/z are the
cell's key coordinates in 32 m units minus the key origin. A missing probe
is zero light with the G slab's alpha 0, so the viewer falls back to the
next coarser level there, as noclip does; stored probes keep G alpha 255
(only the R slab's alpha carries validity).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import gzip
from pathlib import Path
from typing import Any

from scripts.game_data.irradiance_cells import (
    iter_cell_probes,
    parse_index,
    probe_spacing,
    read_cell,
)

LEVEL = 2
FINE_LEVELS = (1, 0)
MISSING_B = b"\x80\x80\x80\xff"


def build_irradiance(export_root: Path, level: str, level_out: Path) -> dict[str, Any] | None:
    folder = Path(export_root) / "raw" / "IrradianceVolume" / "PC" / level / "v3"
    index_path = folder / "index.bytes"
    if not index_path.is_file():
        return None
    index = parse_index(index_path.read_bytes())
    # The same cell key can occur in several state groups. Never let order
    # or concurrent writes decide which group's light reaches the viewer.
    groups = {}
    for rec in index.records:
        cells = groups.setdefault(index.file_states[rec.file], {})
        if rec.key in cells:
            raise ValueError(f"{level}: duplicate irradiance cell {rec.key} within one bake")
        cells[rec.key] = rec
    base = groups.pop((), {})
    if not any(r.level == LEVEL for r in base.values()):
        return None
    result = _publish_bake(folder, replace(index, records=list(base.values())), level_out, "")
    variants = []
    for states, cells in groups.items():
        if cells.keys() != base.keys():
            continue
        prefix = f"iv-state-{len(variants)}/"
        variant = _publish_bake(folder, replace(index, records=list(cells.values())), level_out, prefix)
        variants.append(dict(variant, states=list(states)))
    if variants:
        result["variants"] = variants
    return result


def _publish_bake(folder: Path, index, level_out: Path, prefix: str) -> dict[str, Any]:
    records = [r for r in index.records if r.level == LEVEL]
    if not records:
        raise ValueError(f"{folder}: missing coarse irradiance cells")
    spacing = probe_spacing(LEVEL)
    cache: dict = {}
    probes: list[tuple[int, int, int, bytes]] = []
    lo = [10**9] * 3
    hi = [-(10**9)] * 3
    try:
        for rec in records:
            cell = read_cell(folder, index, rec, cache)
            origin = rec.origin(index.key_origin)
            base = [round(origin[i] / spacing) for i in range(3)]
            for ijk, at in iter_cell_probes(cell, spacing):
                g = (base[0] + ijk[0], base[1] + ijk[1], base[2] + ijk[2])
                probes.append((*g, cell[at : at + 16]))
                for i in range(3):
                    lo[i] = min(lo[i], g[i])
                    hi[i] = max(hi[i], g[i])
    finally:
        for fh in cache.values():
            fh.close()
    nx, ny, nz = (hi[i] - lo[i] + 1 for i in range(3))
    a = bytearray(4 * nx * ny * nz)
    b = bytearray(MISSING_B * (3 * nx * ny * nz))
    slab = nx * ny
    for gx, gy, gz, raw in probes:
        x, y, z = gx - lo[0], gy - lo[1], gz - lo[2]
        i = (z * ny + y) * nx + x
        a[4 * i : 4 * i + 4] = raw[0:4]
        for c in range(3):
            j = (z * 3 + c) * slab + y * nx + x
            b[4 * j : 4 * j + 4] = raw[4 + 4 * c : 8 + 4 * c]
    dest = level_out / prefix
    dest.mkdir(parents=True, exist_ok=True)
    fine = _publish_fine(folder, index, dest / "iv")
    for row in fine:
        row["dir"] = prefix + row["dir"]
    (dest / "irradiance.bin.gz").write_bytes(gzip.compress(bytes(a) + bytes(b), 1, mtime=0))
    return {
        "frame": "Unity world (viewer negates X like the OBJ frame)",
        "file": prefix + "irradiance.bin.gz",
        "ivLevel": LEVEL,
        "spacing": spacing,
        "min": [lo[i] * spacing for i in range(3)],
        "dims": [nx, ny, nz],
        "probes": len(probes),
        "layout": "gzip(A u32 R11G11B10F L0 x,y,z-major; B rgba8 per z: R,G,B slabs of ny rows)",
        "stateBake": "variant" if prefix else "base",
        "fine": fine,
    }


def _write_gzip_cell(item: tuple[Path, bytes]) -> None:
    target, payload = item
    target.write_bytes(gzip.compress(payload, 1, mtime=0))


def _publish_fine(folder: Path, index, out: Path) -> list[dict[str, Any]]:
    """Write one dense probe block per fine-level cell; return the level rows."""
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.bin.gz"):
        old.unlink()
    rows = []
    cache: dict = {}
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for lvl in FINE_LEVELS:
                n = 64 >> lvl
                cells = []
                batch: list[tuple[Path, bytes]] = []
                spacing = probe_spacing(lvl)
                vol = n ** 3
                empty_b = b"\x80\x80\x80\x00" * (3 * vol)
                for rec in index.records:
                    if rec.level != lvl:
                        continue
                    cell = read_cell(folder, index, rec, cache)
                    a = bytearray(4 * vol)
                    b = bytearray(empty_b)
                    stored = 0
                    for (x, y, z), at in iter_cell_probes(cell, spacing):
                        if x >= n or y >= n or z >= n:
                            continue
                        i = (z * n + y) * n + x
                        a[4 * i : 4 * i + 4] = cell[at : at + 4]
                        for c in range(3):
                            j = c * vol + i
                            b[4 * j : 4 * j + 4] = cell[at + 4 + 4 * c : at + 8 + 4 * c]
                        b[4 * (vol + i) + 3] = 255
                        stored += 1
                    if not stored:
                        continue
                    key = [((rec.key >> s) & 255) - index.key_origin for s in (0, 8, 16)]
                    name = f"{lvl}_{key[0]}_{key[1]}_{key[2]}.bin.gz"
                    batch.append((out / name, bytes(a) + bytes(b)))
                    cells.append(key)
                    if len(batch) >= 128:
                        list(pool.map(_write_gzip_cell, batch))
                        batch.clear()
                if batch:
                    list(pool.map(_write_gzip_cell, batch))
                if cells:
                    rows.append({
                        "ivLevel": lvl,
                        "spacing": spacing,
                        "cellSize": 32.0 * (1 << lvl),
                        "probesPerCell": n,
                        "dir": "iv",
                        "cells": sorted(cells),
                    })
    finally:
        for fh in cache.values():
            fh.close()
    return rows
