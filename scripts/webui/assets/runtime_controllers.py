"""Animator controllers that gameplay assigns at runtime, joined to the model prefab.

Most gameplay postmodels (``chr_0003_endminf_postmodel``, enemies, ability
entities) ship an ``Animator`` whose ``m_Controller`` is null: the entity
template hands the controller over when it spawns the model. The assignment
is stored data, joined exactly:

1. ``TemplateDataConfig`` MonoBehaviours (``data_<entity>``) hold a managed
   ``ModelComponentData.modelId`` and an ``*AnimationComponentData._animCfgPath``
   (``Data/Json/AnimationConfig/anim_cfg_<x>.json``).
2. ``modelId`` keys ``GameplayConfig/ModelTable.json`` ``data``, whose ``path``
   is the model prefab, the Animator's AssetMap container.
3. The AnimationConfig's ``controllerPath`` (read by
   ``scripts.game_data.animation_config_binary``) is a StringPathHash value;
   ``StringPathHash.bin`` turns it into the controller asset path.
4. That path is an ``m_Container`` key of the AssetBundle in a serialized file
   holding AnimatorController/AnimatorOverrideController rows, whose own-file
   ``asset`` PPtr is the controller.

Evidence tier: ``direct`` at every step, on the condition that the model is
spawned through its template. A prefab that two templates bind to different
controllers, a controller path no container or more than one container ships,
and an unresolved hash publish a ``reason`` and no controller: the viewer then
keeps showing no state list rather than guessing. What the template does not
prove: the runtime state the controller starts in, parameter values, and any
later ``runtimeAnimatorController`` swap (skills, cutscenes, NPC variants that
are not spawned through a template).

The join reads every MonoBehaviour (about a minute), so the Assets build
writes it once to ``webui/data/_build/assets/runtime_controllers.json`` with a
key over its inputs' sizes and mtimes. ``load_runtime_controllers`` returns the
map only while that key still matches, so a stale join binds nothing.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from scripts.game_data.animation_config_binary import AnimationConfigFramingError, frame_animation_config
from scripts.game_data.bundle_image_references import BundleIndex
from scripts.game_data.extend_data_binary import STRING_PATH_HASH_PATH
from scripts.game_data.streaming.init_chunk_draws import InitChunkDrawError, StringPathCatalog
from scripts.game_data.string_pool import export_string_pool
from scripts.game_data.unity_store import UnityObjectStore, store_path
from scripts.repo_paths import REPO_ROOT
from scripts.source_paths import ExportLayout

SCHEMA = "endfield.assets-runtime-controllers.v1"
CACHE_PATH = REPO_ROOT / "webui/data/_build/assets/runtime_controllers.json"
CONTROLLER_TYPES = ("AnimatorController", "AnimatorOverrideController")
_ANIM_CFG_PREFIX = "Data/Json/"
_MASK64 = (1 << 64) - 1


def _inputs(layout: ExportLayout) -> dict[str, Path]:
    json_dir = layout.game / "Json"
    return {
        "store": store_path(layout.root),
        "modelTable": json_dir / "GameplayConfig" / "ModelTable.json",
        "animationConfig": json_dir / "AnimationConfig",
        "stringPathHash": layout.raw_file(STRING_PATH_HASH_PATH),
    }


def input_key(layout: ExportLayout) -> dict[str, Any] | None:
    """Sizes and mtimes of every input, or ``None`` when one is missing."""
    rows = []
    for name, path in _inputs(layout).items():
        if not path.exists():
            return None
        files = sorted(path.iterdir()) if path.is_dir() else [path]
        for file in files:
            stat = file.stat()
            rows.append((name, file.name, stat.st_size, stat.st_mtime_ns))
    return {"schema": SCHEMA, "inputs": hashlib.sha256(json.dumps(rows).encode()).hexdigest()}


def template_bindings(store: UnityObjectStore) -> list[tuple[str, str | None, str | None]]:
    """``(template name, modelId, _animCfgPath)`` of every template with an animation component."""
    found = []
    for row, data in store.iter_documents("MonoBehaviour"):
        if b'"_animCfgPath"' not in data:
            continue
        document = json.loads(data)
        model = config = None
        for ref in (document.get("references") or {}).get("RefIds") or []:
            values = ref.get("data") or {}
            if (ref.get("type") or {}).get("class") == "ModelComponentData" and isinstance(values.get("modelId"), str):
                model = values["modelId"]
            if isinstance(values.get("_animCfgPath"), str):
                config = values["_animCfgPath"]
        found.append((row.object_name or row.name, model, config or None))
    return found


def controller_paths(config_dir: Path, catalog: StringPathCatalog, strings) -> dict[str, str | None]:
    """AnimationConfig file name -> controller asset path (``None``: unresolved)."""
    paths: dict[str, str | None] = {}
    for file in sorted(config_dir.iterdir()):
        try:
            value = frame_animation_config(file.read_bytes(), strings=strings)["prefix"]["fields"]["controllerPath"]
            paths[file.name.lower()] = catalog.lookup(int(value) & _MASK64) if value else None
        except (AnimationConfigFramingError, InitChunkDrawError, KeyError, TypeError):
            paths[file.name.lower()] = None
    return paths


def controller_containers(store: UnityObjectStore) -> dict[str, list[tuple[str, int]]]:
    """Lower-case controller container path -> ``(serialized file, PathID)`` of each own-file asset."""
    bundles = BundleIndex(store)
    files = {row.source_file for kind in CONTROLLER_TYPES for row in store.iter_rows(kind) if row.source_file}
    found: dict[str, dict[tuple[str, int], None]] = defaultdict(dict)
    for cab in sorted(files):
        for container in bundles.containers(cab):
            if container.asset_file_id == 0 and container.asset_path_id:
                found[container.path.lower()][(cab, container.asset_path_id)] = None
    return {path: list(rows) for path, rows in found.items()}


def join(
    templates: Iterable[tuple[str, str | None, str | None]],
    models: dict[str, Any],
    configs: dict[str, str | None],
    containers: dict[str, list[tuple[str, int]]],
) -> dict[str, dict[str, Any]]:
    """Lower-case prefab container -> ``{controller, cab, pathId, templates}`` or ``{reason, templates}``."""
    by_prefab: dict[str, dict[str, Any]] = {}
    for name, model, config in templates:
        prefab = (models.get(model) or {}).get("path") if model else None
        if not isinstance(prefab, str) or not config:
            continue
        entry = by_prefab.setdefault(prefab.lower(), {"templates": [], "controllers": {}})
        entry["templates"].append(name)
        logical = config[len(_ANIM_CFG_PREFIX):] if config.startswith(_ANIM_CFG_PREFIX) else config
        path = configs.get(PurePosixPath(logical).name.lower())
        entry["controllers"][path or f"unresolved:{logical}"] = None
    out: dict[str, dict[str, Any]] = {}
    for prefab, entry in sorted(by_prefab.items()):
        result: dict[str, Any] = {"templates": sorted(set(entry["templates"]))}
        paths = list(entry["controllers"])
        if len(paths) > 1:
            result["reason"] = "templates bind different controllers: " + ", ".join(sorted(paths))
        elif paths[0].startswith("unresolved:"):
            result["reason"] = f"controllerPath of {paths[0][11:]} has no StringPathHash entry"
        else:
            rows = containers.get(paths[0].lower()) or []
            result["controller"] = paths[0]
            if len(rows) == 1:
                result["cab"], result["pathId"] = rows[0][0], str(rows[0][1])
            else:
                result["reason"] = f"{len(rows)} bundle containers ship {paths[0]}"
        out[prefab] = result
    return out


def build_runtime_controllers(layout: ExportLayout | None = None, *, cache_path: Path = CACHE_PATH) -> dict[str, Any]:
    """Join and write the map; returns the written payload (``status`` says why it is empty)."""
    layout = layout or ExportLayout.configured()
    key = input_key(layout)
    if key is None:
        payload = {"key": None, "status": "missing_inputs", "prefabs": {}}
    else:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if cached.get("key") == key:
                return cached
        except (OSError, ValueError, AttributeError):
            pass
        inputs = _inputs(layout)
        models = json.loads(inputs["modelTable"].read_text(encoding="utf-8")).get("data") or {}
        catalog = StringPathCatalog(inputs["stringPathHash"].read_bytes())
        configs = controller_paths(inputs["animationConfig"], catalog, export_string_pool(layout.game / "Json"))
        with UnityObjectStore(inputs["store"]) as store:
            prefabs = join(template_bindings(store), models, configs, controller_containers(store))
        payload = {"key": key, "status": "joined", "prefabs": prefabs}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return payload


def load_runtime_controllers(layout: ExportLayout | None = None, *, cache_path: Path = CACHE_PATH) -> dict[str, dict[str, Any]]:
    """The built map while its key matches the current inputs, else ``{}``."""
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    key = input_key(layout or ExportLayout.configured())
    if not isinstance(cached, dict) or key is None or cached.get("key") != key:
        return {}
    return cached.get("prefabs") or {}
