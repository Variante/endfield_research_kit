"""Project previous-export material candidates only for displayed old models."""

from __future__ import annotations

import hashlib
import json
import struct
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Callable

from scripts.common import path_id_export_base_stem, path_id_export_path_id
from scripts.game_data.unity_store import open_store_if_present
from scripts.webui.assets.fbx_root import read_fbx_material_names
from scripts.webui.assets.index import (
    _extract_material_texture_refs,
    _material_blend,
    _normalize_material_base,
    _normalize_model_base,
)

# Keep the feed bounded to maps the shared viewer actually samples.
_PREVIEW_SLOTS = frozenset({
    "_BaseMap", "_BaseColorMap", "_MainTex", "_NormalMap", "_BumpMap",
    "_MROMap", "_MetallicGlossMap", "_DiffRampMap", "_SDFLightmap", "_ShadowLutTex",
    "_SpecRampMap", "_SDFMask", "_HighlightMap", "_SplitNormalMap", "_StrokeMap", "_MatcapTex", "_OutlineMask",
    "_EmissionMap", "_EmissiveMap", "_DetailMap", "_Layer1BaseMap", "_Layer1BumpMap",
    "_LayerBlendMaskMap", "_MaskTex", "_AlphaMask", "_MaskMap",
})


def previous_model_materials(
    root: Path, assets: dict, entries: list[dict], file_path: Callable[[Path, dict], Path | None],
) -> dict | None:
    """Retain only resolvable previous bindings and hashes of their source bytes.

    The export_previous route can point at a different baseline after publication.
    A current texture may replace a pruned old copy only with the same SHA256.
    """
    old = [e for e in entries if e.get("old_asset_rel") and e.get("asset_kind") == "model"
           and e.get("extension", "").lower() in (".obj", ".fbx")]
    if not old:
        return None
    store = open_store_if_present(root)
    if store is None:
        return None

    names: set[str] = set()
    obj_materials: dict[str, set[str]] = {}
    obj_bases: dict[str, list[str]] = defaultdict(list)
    for entry in old:
        rel = entry["old_asset_rel"]
        asset = assets.get(rel)
        if not asset or asset.get("missing_on_disk"):
            continue
        path = file_path(root, asset)
        logical = PurePosixPath(rel)
        if path:
            raw = path.read_bytes()
        elif logical.parent == PurePosixPath("Unity/Animator") and store.exists("Animator", logical.name):
            raw = store.read_bytes("Animator", logical.name)
        else:
            continue
        entry["old_model_sha256"] = hashlib.sha256(raw).hexdigest()
        if logical.suffix.lower() == ".fbx":
            try:
                names.update(name.lower() for name in read_fbx_material_names(raw) if name)
            except (struct.error, ValueError):
                # A malformed preview must not suppress the file change.
                continue
        else:
            labels = set()
            for line in raw.decode("utf-8", "replace").splitlines():
                parts = line.partition("#")[0].split(None, 1)
                if len(parts) == 2 and parts[0] == "usemtl":
                    labels.add(parts[1].strip().lower())
            obj_materials[rel] = labels
            names.update(labels)
            if not labels:
                base = path_id_export_base_stem(logical.stem) or logical.stem
                obj_bases[_normalize_model_base(base)].append(rel)

    if not names and not obj_bases:
        return None
    candidates = defaultdict(list)
    for filename in store.names("Material", "*.json"):
        name = path_id_export_base_stem(Path(filename).stem)
        if not name:
            continue
        key = name.lower()
        for rel in obj_bases.get(_normalize_material_base(name), ()):
            obj_materials[rel].add(key)
            names.add(key)
        if key in names:
            candidates[key].append(filename)

    by_pid = defaultdict(list)
    by_name = defaultdict(list)
    for rel, asset in assets.items():
        if not rel.startswith("Unity/Texture2D/") or asset.get("missing_on_disk"):
            continue
        stem = PurePosixPath(rel).stem
        pid = path_id_export_path_id(stem)
        if pid:
            by_pid[pid.upper()].append(rel)
        by_name[(path_id_export_base_stem(stem) or stem).lower()].append(rel)

    textures = {}
    relations = {}
    linked = {}
    for key, files in sorted(candidates.items()):
        if len(files) != 1:
            continue
        material_rel = "Unity/Material/" + files[0]
        try:
            material = json.loads(store.read_bytes("Material", files[0]))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(material, dict):
            continue
        refs = []
        for ref in _extract_material_texture_refs(material):
            if ref["slot"] not in _PREVIEW_SLOTS:
                continue
            choices = by_pid.get(ref["pid"]) if ref.get("pid") else by_name.get(ref["name"].lower())
            if not choices or len(choices) != 1:
                continue
            rel = choices[0]
            if rel not in textures:
                path = file_path(root, assets[rel])
                if not path:
                    continue
                with path.open("rb") as stream:
                    textures[rel] = hashlib.file_digest(stream, "sha256").hexdigest()
            refs.append({"slot": ref["slot"], "rel": rel})
        blend = _material_blend(material, refs)
        if refs or blend:
            relations[material_rel] = {"textures": refs, "blend": blend}
            linked[key] = {"name": key, "rel": material_rel}
    for rel, labels in obj_materials.items():
        if labels and labels <= linked.keys():
            relations[rel] = {"materials": [linked[k] for k in sorted(labels)]}
    return {"relations": relations, "textures": textures} if linked else None
