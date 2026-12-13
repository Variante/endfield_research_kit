"""Resting ModelView effects attached to Dijiang interactives."""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

from scripts.game_data.model_view_state_controller_binary import ModelViewFramingError, model_view_operation
from scripts.game_data.string_pool import export_string_pool
from scripts.game_data.unity_prefab_acl import col_mat4_mul, resolve_dynamic_prefab_bundles
from scripts.game_data.unity_store import UnityObjectStore
from scripts.source_paths import ExportLayout
from scripts.webui.map.scene3d_common import pid_hex


def resting_effects(graph: dict, model: str) -> list[tuple[str, str]]:
    """Use only unambiguous starting states and their immediate, attached effects."""
    effects = []
    if graph.get("modelId") != model:
        return effects
    for animator in graph.get("modelAnimatorDatas") or ():
        if animator.get("modelName") != "$$ROOT$$":
            continue
        for layer in animator.get("layerFsmDatas") or ():
            starts = [s for s in layer.get("stateDatas") or () if s.get("isStartingNode")]
            if len(starts) != 1:
                continue
            for behavior in starts[0].get("behaviors") or ():
                name = behavior.get("effectId")
                if not name or name not in (graph.get("effectIds") or ()) or not re.fullmatch(r"\w+", name):
                    continue
                if behavior.get("fireAndForget") or behavior.get("time") or not behavior.get("followRot"):
                    continue
                # active is the on/off switch for persistent effects. A
                # nonpersistent effect belongs to the current state itself.
                if behavior.get("isPersistence") and not behavior.get("active"):
                    continue
                socket = behavior.get("effectNodeName") or ""
                if socket in ("", "Effect"):
                    effects.append((f"Assets/Beyond/DynamicAssets/Gameplay/Effects/Prefabs/{name}.prefab", socket))
    return effects


def meeting_models(layout: ExportLayout, trs) -> list[tuple[str, list]]:
    """The meeting-room ModelTable entries own their renderers directly."""
    root = layout.json_dir / "GameplayConfig"
    registry, table = root / "WorldEntityRegistry.json", root / "ModelTable.json"
    if not registry.is_file() or not table.is_file():
        return []
    models = json.loads(table.read_bytes())["data"]
    # Both ship variants list these templates. Only use an unambiguous pose.
    result = []
    entities = json.loads(registry.read_bytes())["worldEntityBriefInfos"].values()
    for model in ("int_system_spaceship_credit_shop", "int_system_spaceship_visit_portal"):
        path = models.get(model, {}).get("path")
        poses = {tuple(e[key][axis] for key in ("position", "rotation") for axis in "xyz")
                 for e in entities if e.get("detailId") == model}
        if path and len(poses) == 1:
            result.append((path, trs(*next(iter(poses)), 1, 1, 1)))
    return result


def clue_plane(layout: ExportLayout, cache: Path, resolver, mesh_path: str, materials: set[str]) -> dict | None:
    """Recover the flattened card plane only when sibling prefabs agree.

    The ECS path names Plane001, which is not unique in the export.
    Match the material references on the original board renderers, then
    require their shared mesh PathID to resolve to a single exported OBJ.
    """
    paths = {f"assets/beyond/arts/effects/map/prefab/decorate/base01/p_fxmap_base01_lv001_clue_wall_{i}.prefab"
             for i in (2501, 2506, 2507, 2508)}
    return _shared_plane(layout, cache, resolver, mesh_path, dict.fromkeys(paths, materials), "clue-wall")


def monitor_plane(layout: ExportLayout, cache: Path, resolver, mesh_path: str, materials: set[str]) -> dict | None:
    """Join the flattened monitor material to its prefab and check a second screen.

    The unsuffixed gonggaoban and the _801 card mesh both export as Plane001.
    Only the former carries monitor_1101 in the ship's paired ECS draws.
    """
    prefix = "M_fx_base01_lv001_ship_monitor_"
    if prefix + "1101" not in materials:
        return None
    root = "assets/beyond/arts/effects/map/prefab/decorate/base01/p_fxmap_base01_lv001_ship_monitor_"
    required = {root + "01.prefab": {prefix + "1101"},
                root + "03.prefab": {prefix + "1106", prefix + "1107"}}
    return _shared_plane(layout, cache, resolver, mesh_path, required, "ship-monitor")


def _shared_plane(layout, cache, resolver, mesh_path, expected, source):
    paths = set(expected)
    bundles = resolve_dynamic_prefab_bundles(layout, paths, cache, ordered_effects=paths)
    pids = set()
    for path in paths:
        found = False
        for node in bundles.get(path, {}).get("nodes", ()):
            for ref in node.get("materials", ()):
                rows = [r for r in resolver.store.rows_by_path_id(ref["pid"]) if r.type == "Material"]
                if len(rows) != 1 or rows[0].object_name not in expected[path] or node.get("name") == "smoke":
                    continue
                found = True
                pids.add(node.get("meshPid"))
        if not found:
            return None
    if len(pids) != 1 or not all(pids):
        return None
    pid = next(iter(pids))
    files = resolver.mesh_by_pid.get(pid_hex(pid), [])
    if len(files) != 1 or not files[0].lower().startswith("plane001_p"):
        return None
    return {"path": mesh_path, "rel": "Unity/Mesh/" + files[0], "tier": "conditional",
            "source": f"shared {source} renderer mesh, matched by material"}


def ship_effects(layout: ExportLayout, cache: Path, consoles: list, trs) -> list[tuple[str, list]]:
    """Join the entity pose or mounted console to a native-gated ModelView graph."""
    registry = layout.json_dir / "GameplayConfig/WorldEntityRegistry.json"
    states = layout.json_dir / "Interactive/ModelViewStateControllerData"
    if not registry.is_file() or not states.is_dir():
        return []
    # InteractiveModelComponentData.modelId for each of these two templates.
    sources = {"int_room_console": consoles, "int_system_week_raid_entry_postmodel": []}
    for entity in json.loads(registry.read_bytes())["worldEntityBriefInfos"].values():
        if entity.get("detailId") == "int_system_week_raid_entry":
            pose = [entity[key][axis] for key in ("position", "rotation") for axis in "xyz"]
            sources["int_system_week_raid_entry_postmodel"].append(trs(*pose, 1, 1, 1))
    effects = {}
    try:
        with model_view_operation(export_string_pool(layout.json_dir)) as decode:
            for model, poses in sources.items():
                path = states / (model + ".json")
                if poses and path.is_file():
                    effects[model] = resting_effects(decode(path.read_bytes())["storedGraph"], model)
    except ModelViewFramingError as error:
        if error.diagnostics.get("gate") != "native-enter":
            raise
        print(f"Skipping Dijiang ModelView effects: {error}", file=sys.stderr)
        return []

    result = []
    for model, rows in effects.items():
        for effect, socket in rows:
            poses = sources[model]
            if socket:
                path = json.loads((layout.json_dir / "GameplayConfig/ModelTable.json").read_bytes())["data"][model]["path"]
                bundles = resolve_dynamic_prefab_bundles(layout, {path}, cache, require_effect_sockets=True)
                sockets = bundles.get(path.casefold(), {}).get("effectSockets") or []
                if len(sockets) != 1:
                    continue
                poses = [col_mat4_mul(pose, sockets[0]) for pose in poses]
            result.extend((effect, pose) for pose in poses)
    return result


def camera_billboards(store: UnityObjectStore, nodes: list[dict]) -> dict[tuple[str, int], list[float]]:
    """Join enabled mode-zero VFXBillBoard offsets by serialized file and local GameObject."""
    owners = {(node["sourceFile"], node["gameObject"]) for node in nodes
              if node.get("sourceFile") and node.get("gameObject")}
    offsets = {}
    for source in {key[0] for key in owners}:
        for row in store.iter_rows_by_source_file(source, "MonoBehaviour"):
            doc = store.read_json(row.type, row.name)
            if not doc.get("m_Enabled") or doc.get("billboardMode") != 0 or "rotateInLateTick" not in doc:
                continue
            go = doc.get("m_GameObject") or {}
            key = (source, go.get("m_PathID"))
            angles = doc.get("rotation") or {}
            if go.get("m_FileID") != 0 or key not in owners or not isinstance(angles, dict):
                continue
            xyz = [angles.get(axis) for axis in "xyz"]
            if all(isinstance(a, (float, int)) and math.isfinite(a) for a in xyz):
                offsets[key] = xyz if key not in offsets else None
    return {key: value for key, value in offsets.items() if value is not None}
