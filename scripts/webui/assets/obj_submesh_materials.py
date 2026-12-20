"""Exported Mesh OBJ submeshes shaded by the Materials their FBX Geometry connects.

A Mesh OBJ carries no ``usemtl``: AnimeStudio writes one group per submesh
(``<mesh>`` holds only vertices, ``<mesh>_<i>`` the faces of submesh ``i``).
The Assets name join (``M_x`` <-> ``S_x_lod0``) misses every mesh whose
renderer uses a shared trim or building Material, so most Mesh OBJs render
without any. The stored Animator FBX of a prefab exports the same Unity Mesh
as a ``Geometry`` of the same name, connected to its renderer's Materials in
slot order (:func:`scripts.game_data.fbx_binary.extract_fbx_geometry_materials`).

A Mesh OBJ takes those Materials only when the evidence is exact:

* the Geometry name equals the OBJ's mesh name and every stored FBX that
  exports it connects the same Material objects in the same order;
* each Material name resolves to one stored Material, first within the FBX's
  prefab preload cohort (:mod:`scripts.game_data.bundle_preload_materials`),
  else by a store-unique name;
* the OBJ's non-empty submesh face counts equal the FBX per-slot polygon
  counts (a single-slot Geometry needs a single non-empty submesh), so a
  slot cannot shift onto another submesh.

Evidence tier: ``direct`` for each FBX's Geometry -> Model -> Material
connections; ``conditional`` for the OBJ join, which holds under the same
mesh name plus the face-count match above. Meshes exported under several
names, Materials that disagree across prefabs, and LOD or HLOD meshes no
FBX exports keep no submesh Materials.

Parsing every stored Animator FBX is cached per content digest and reader
code in ``webui/data/_build/assets/obj_submesh_materials.sqlite``.
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import struct

from scripts.game_data import fbx_binary
from scripts.game_data.bundle_preload_materials import animator_preload_materials
from scripts.game_data.unity_store import UnityObjectStore, open_store_if_present

MESH_PREFIX = "Unity/Mesh/"
MATERIAL_PREFIX = "Unity/Material/"
_PATH_ID = re.compile(r"_p[0-9A-F]{16}$")
_CACHE_TABLE = "geometry_materials"


def _code_digest() -> str:
    digest = hashlib.sha256(b"endfield.obj-submesh-materials.v1\0")
    for source in (Path(__file__), Path(fbx_binary.__file__)):
        raw = source.read_bytes()
        digest.update(len(raw).to_bytes(8, "little"))
        digest.update(raw)
    return digest.hexdigest()


_WORKER_STORE: UnityObjectStore | None = None


#: Store types whose rows are FBX models: Animator roots and prefab-root GameObjects.
_MODEL_TYPES = ("Animator", "GameObject")


def _read_animator(task: tuple[str, str, str]) -> tuple[str, str | None]:
    global _WORKER_STORE
    export_root, type_name, name = task
    if _WORKER_STORE is None:
        _WORKER_STORE = UnityObjectStore.for_export(Path(export_root))
    try:
        records = fbx_binary.extract_fbx_geometry_materials(_WORKER_STORE.read_bytes(type_name, name))
    except (KeyError, ValueError, IndexError, struct.error):
        return name, None
    return name, json.dumps([[r["name"], r["materials"], r["polygons"]] for r in records if r["materials"]],
                            separators=(",", ":"))


def animator_geometry_materials(export_root: Path, store: UnityObjectStore, *, cache_path: Path,
                                jobs: int | None = None) -> dict[str, list]:
    """Stored model FBX name -> ``[[geometry, materials, polygons], ...]``.

    Names are unique across the model types because each carries its PathID.
    """
    algorithm = _code_digest()
    rows = [row for type_name in _MODEL_TYPES for row in store.rows(type_name, "*.fbx")]
    result: dict[str, list] = {}
    connection = None
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(cache_path, timeout=0.2, isolation_level=None)
        connection.execute(f"CREATE TABLE IF NOT EXISTS {_CACHE_TABLE} (algorithm TEXT, content TEXT, "
                           "records TEXT, PRIMARY KEY(algorithm, content)) WITHOUT ROWID")
        cached = dict(connection.execute(f"SELECT content, records FROM {_CACHE_TABLE} WHERE algorithm=?",
                                         (algorithm,)))
    except (OSError, sqlite3.Error):
        connection, cached = None, {}
    missing = []
    for row in rows:
        records = cached.get(row.sha256)
        if records is None:
            missing.append(row)
        else:
            result[row.name] = json.loads(records)
    if missing:
        jobs = max(1, min(jobs or os.cpu_count() or 1, 12))
        print(f"  Reading Geometry Materials of {len(missing)} model FBX ({jobs} workers)...", flush=True)
        tasks = [(str(export_root), row.type, row.name) for row in missing]
        sha = {row.name: row.sha256 for row in missing}
        if jobs == 1:
            outputs = map(_read_animator, tasks)
            pool = None
        else:
            pool = ProcessPoolExecutor(max_workers=jobs)
            outputs = pool.map(_read_animator, tasks, chunksize=64)
        try:
            fresh = []
            for name, records in outputs:
                if records is None:
                    continue
                result[name] = json.loads(records)
                fresh.append((algorithm, sha[name], records))
        finally:
            if pool is not None:
                pool.shutdown()
        if connection is not None:
            try:
                connection.execute(f"DELETE FROM {_CACHE_TABLE} WHERE algorithm<>?", (algorithm,))
                connection.executemany(f"INSERT OR REPLACE INTO {_CACHE_TABLE} VALUES (?,?,?)", fresh)
            except sqlite3.Error:
                pass
    if connection is not None:
        connection.close()
    return result


_GROUP_LINE = re.compile(rb"^g (.*?)\r?$", re.M)


def obj_submesh_face_counts(data: bytes) -> list[int] | None:
    """Faces per submesh group ``<mesh>_<i>``; ``None`` when the layout differs."""
    if b"\nusemtl " in data:
        return None
    groups = [(match.group(1).strip().decode("utf-8", "replace"), match.start()) for match in _GROUP_LINE.finditer(data)]
    if not groups:
        return None
    base = groups[0][0]
    counts: dict[int, int] = defaultdict(int)
    bounds = [offset for _, offset in groups[1:]] + [len(data)]
    for (name, offset), end in zip(groups, bounds):
        if name == base:
            submesh = 0
        elif name.startswith(base + "_") and name[len(base) + 1:].isdigit():
            submesh = int(name[len(base) + 1:])
        else:
            return None
        faces = data.count(b"\nf ", offset, end)
        if faces:
            counts[submesh] += faces
    return [counts.get(i, 0) for i in range(max(counts) + 1)] if counts else []


def _material_key(name: str) -> str:
    stem = name[:-5] if name.endswith(".json") else name
    return _PATH_ID.sub("", stem).lower()


def apply_obj_submesh_materials(relations: dict, *, export_root: Path, jobs: int | None = None,
                                cohorts: dict[str, list[str]] | None = None) -> dict[str, int]:
    """Attach ``submeshMaterials`` (Material rels by submesh) to Mesh OBJ relations.

    Recomputes every OBJ's value; an OBJ the evidence no longer covers loses it.
    ``cohorts`` reuses an :func:`animator_preload_materials` result.
    """
    stats: dict[str, int] = defaultdict(int)
    store = open_store_if_present(export_root)
    mesh_dir = Path(export_root) / "game" / "Unity" / "Mesh"
    for relation in relations.values():
        relation.pop("submeshMaterials", None)
    if store is None or not mesh_dir.is_dir():
        print("  OBJ submesh Materials: no Unity store or Mesh folder; publishing none")
        return dict(stats)
    from scripts.repo_paths import REPO_ROOT
    by_animator = animator_geometry_materials(
        export_root, store, cache_path=REPO_ROOT / "webui/data/_build/assets/obj_submesh_materials.sqlite", jobs=jobs)
    if cohorts is None:
        cohorts = animator_preload_materials(export_root, store)
    by_key: dict[str, list[str]] = defaultdict(list)
    for name in store.names("Material", "*.json"):
        by_key[_material_key(name)].append(name)

    cohort_keys: dict[str, dict[str, list[str]]] = {}

    def resolve(animator: str, material: str) -> str | None:
        keys = cohort_keys.get(animator)
        if keys is None:
            keys = cohort_keys[animator] = defaultdict(list)
            for name in cohorts.get(animator, ()):
                keys[_material_key(name)].append(name)
        key = material.lower()
        cohort = keys.get(key)
        if cohort:
            return cohort[0] if len(cohort) == 1 else None
        candidates = by_key.get(key) or []
        return candidates[0] if len(candidates) == 1 else None

    by_geometry: dict[str, list[tuple[tuple[str | None, ...], list[int] | None]]] = defaultdict(list)
    for animator, records in by_animator.items():
        for geometry, materials, polygons in records:
            by_geometry[geometry].append((tuple(resolve(animator, m) for m in materials), polygons))

    meshes: dict[str, list[str]] = defaultdict(list)
    for path in mesh_dir.iterdir():
        if path.suffix.lower() == ".obj":
            meshes[_PATH_ID.sub("", path.stem)].append(path.name)
    for base, names in meshes.items():
        entries = by_geometry.get(base)
        if not entries:
            continue
        if len(names) != 1:
            stats["meshNameShared"] += 1
            continue
        resolved = {materials for materials, _ in entries}
        if len(resolved) != 1:
            stats["materialsDisagree"] += 1
            continue
        materials = next(iter(resolved))
        if not all(materials):
            stats["materialUnresolved"] += 1
            continue
        faces = obj_submesh_face_counts((mesh_dir / names[0]).read_bytes())
        polygon_sets = {tuple(p) for _, p in entries if p is not None}
        if faces is None:
            stats["objLayoutUnknown"] += 1
            continue
        nonempty = [count for count in faces if count]
        if len(materials) == 1:
            matches = len(nonempty) == 1 and all(list(p) == [nonempty[0]] for p in polygon_sets)
        else:
            matches = bool(polygon_sets) and all(list(p) == faces for p in polygon_sets)
        if not matches:
            stats["faceCountsDiffer"] += 1
            continue
        rels = [MATERIAL_PREFIX + material for material in materials]
        if len(materials) == 1:
            rels = [rels[0] if count else None for count in faces]
        relations.setdefault(MESH_PREFIX + names[0], {})["submeshMaterials"] = rels
        stats["bound"] += 1
    print(f"  OBJ submesh Materials: {dict(sorted(stats.items()))}", flush=True)
    return dict(stats)
