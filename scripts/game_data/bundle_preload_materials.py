"""Materials an exported Animator's prefab loads, from its AssetBundle preload table.

An exported Animator FBX keeps renderer material *names* but not which
Material object each one is. Same-name Materials are common (shared
templates, per-character copies, LOD stand-ins), so a name join leaves the
model ambiguous or wrong. The bundle the prefab was built into resolves it:

* the Animator's export manifest row names its serialized file (``CAB-...``);
* that CAB's AssetBundle object lists ``m_Container`` entries whose
  ``preloadIndex``/``preloadSize`` window into ``m_PreloadTable``. Unity
  stores the complete dependency closure of each container asset there, so
  the prefab's window holds its Animator component and every Material its
  renderers reference;
* each preload entry is ``(m_FileID, m_PathID)``. ``m_FileID == 0`` is the
  bundle's own CAB, matched exactly by (CAB, PathID) against the stored
  Material rows. External entries name their file only through the bundle's
  externals list, which is not exported, so they match by PathID and only
  when exactly one stored Material carries it.

Evidence tier: ``direct`` for the Animator -> bundle -> preload membership;
the result is the prefab's Material cohort, not a renderer-slot assignment.
A cohort may include Materials that only scripts or effects in the prefab
reference, and a bundle holding several prefabs that each contain the
Animator yields their intersection. The viewer still binds a mesh group by
its material name, now restricted to this cohort.

Missing manifests or an absent store yield an empty result (fail closed);
an Animator without a readable bundle is simply left out.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from scripts.game_data.extraction.export_full_from_game import animestudio_type_export_manifest_path
from scripts.source_paths import INSTALLED_LAYERS

ANIMATOR_TYPE = "Animator"
BUNDLE_TYPE = "AssetBundle"
MATERIAL_TYPE = "Material"


def _animator_serialized_files(export_root: Path) -> dict[str, str]:
    """Stored Animator FBX name -> serialized file, later layers overriding."""
    found: dict[str, str] = {}
    for layer in INSTALLED_LAYERS:
        path = animestudio_type_export_manifest_path(export_root, layer, "convert_by_type", ANIMATOR_TYPE)
        if not path.is_file():
            continue
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                output = str(row.get("output") or "")
                cab = row.get("serializedFile")
                if row.get("kind") != "output" or not cab or not output.lower().endswith(".fbx"):
                    continue
                found[output.split("/", 1)[-1]] = str(cab)
    return found


def _window(bundle: dict, path_id: int) -> list[dict]:
    """Preload entries shared by every container whose window holds ``path_id``."""
    table = bundle.get("m_PreloadTable") or []
    windows = []
    for container in bundle.get("m_Container") or []:
        value = container.get("Value") if isinstance(container, dict) else None
        if not isinstance(value, dict):
            continue
        start = int(value.get("preloadIndex") or 0)
        entries = table[start:start + int(value.get("preloadSize") or 0)]
        if any(entry.get("m_FileID") == 0 and entry.get("m_PathID") == path_id for entry in entries):
            windows.append(entries)
    if not windows:
        return []
    if len(windows) == 1:
        return windows[0]
    keys = set.intersection(*({(e.get("m_FileID"), e.get("m_PathID")) for e in w} for w in windows))
    return [entry for entry in windows[0] if (entry.get("m_FileID"), entry.get("m_PathID")) in keys]


def animator_preload_materials(export_root: Path, store) -> dict[str, list[str]]:
    """Stored Animator FBX name -> stored Material names its prefab preloads."""
    if store is None:
        return {}
    serialized = _animator_serialized_files(export_root)
    if not serialized:
        return {}

    bundles: dict[str, list[str]] = defaultdict(list)
    for row in store.rows(BUNDLE_TYPE):
        if row.source_file:
            bundles[row.source_file].append(row.name)
    materials_by_slot: dict[tuple[str, int], str] = {}
    materials_by_path: dict[int, list[str]] = defaultdict(list)
    for row in store.rows(MATERIAL_TYPE):
        if row.path_id is None:
            continue
        materials_by_path[row.path_id].append(row.name)
        if row.source_file:
            materials_by_slot[(row.source_file, row.path_id)] = row.name

    animator_path_ids = {row.name: row.path_id for row in store.rows(ANIMATOR_TYPE) if row.name in serialized}
    loaded: dict[str, dict | None] = {}
    result: dict[str, list[str]] = {}
    for name, cab in serialized.items():
        path_id = animator_path_ids.get(name)
        names = bundles.get(cab) or []
        if path_id is None or len(names) != 1:
            continue
        if cab not in loaded:
            try:
                loaded[cab] = json.loads(store.read_bytes(BUNDLE_TYPE, names[0]))
            except (KeyError, UnicodeDecodeError, json.JSONDecodeError):
                loaded[cab] = None
        bundle = loaded[cab]
        if not bundle:
            continue
        materials: list[str] = []
        for entry in _window(bundle, path_id):
            entry_path = entry.get("m_PathID")
            if entry.get("m_FileID") == 0:
                material = materials_by_slot.get((cab, entry_path))
            else:
                candidates = materials_by_path.get(entry_path) or []
                material = candidates[0] if len(candidates) == 1 else None
            if material and material not in materials:
                materials.append(material)
        if materials:
            result[name] = materials
    return result
