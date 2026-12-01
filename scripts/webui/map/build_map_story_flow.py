#!/usr/bin/env python3
"""Publish Map-owned Mission Story Flow sidecars from Story, Map, and Data publications.

This sidecar keeps Map's strict entity/marker truth boundary intact while giving
the 2D Map an opt-in Mission Story Flow view that accounts for every Story file
owned by a mission on a map:

* ``exact`` - Story already placed on an exact Map marker (local trigger volume,
  NPC proxy, teleport arrival, spawner/encounter host, patrol checkpoint, or
  world narrative component);
* ``script_envelope`` - conditional placement on the hosting LevelScript's
  authored ``triggerVolumes``, ``startShapeList``, ``activeShapeList``, or
  script-owned entity group when the Story's trigger event itself is non-spatial
  (for example ``ScriptEvent_OnCustomEvent`` or ``LevelEvent_OnBattleSignal``);
* ``quest_anchor`` - conditional placement on an authored quest tracking point
  when the Story is bound to that quest without a narrower spatial carrier;
* ``chained_anchor`` - in-place continuation grouped onto an upstream/downstream
  anchored Story node connected by an explicit scene-graph edge;
* ``cross_level`` - Story driven in another level, surfacing an explicit
  cross-map portal link rather than a fabricated local coordinate;
* ``non_spatial`` - HUD/SNS/mission-wide Story or unreferenced cutscene
  definition retained in the ordered step list with ``position: null``.

Directed edges distinguish authored quest/scene-graph transitions (``source``),
cross-level excursions (``cross_level_bridge``), and Story presentation sequence
(``presentation_order``). Manual ``story_order.json`` entries remain labeled as
presentation order and are never promoted to causal source edges.

    python -m scripts.webui.map.build_map_story_flow
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
from typing import Any

if __package__ in {None, ""}:
    raise SystemExit(
        "Run this maintained entry point as: "
        "python -m scripts.webui.map.build_map_story_flow"
    )

from scripts.common import (
    EXPORT_LAYOUT,
    GLOBAL_METADATA_REL,
    check_installed_native_inputs,
    resolve_installed_game_data_root,
)
from scripts.game_data.codecs.levelscript import (
    active_shapes as levelscript_active_shapes,
    top_level_tail as levelscript_top_level_tail,
)
from scripts.game_data.codecs.levelscript.framing_common import _u64_offsets
from scripts.game_data.levelscript_union_tags import contract_native_inputs
from scripts.repo_paths import REPO_ROOT
from scripts.webui.data_inspector.contract import json_safe
from scripts.webui.data_inspector.publication import load_dataset

SCHEMA = "endfield.webui.map-story-flow.v1"
DATASETS = {
    "levelscript-data": "game/Json/LevelScriptData",
    "level-data": "game/Json/LevelData",
}
BOUNDARY = (
    "Opt-in Mission Story Flow projection. Exact marker anchors preserve Map's "
    "identity-verified Story placements; script_envelope anchors show the hosting "
    "LevelScript's authored startShapeList/activeShapeList/entity envelope as "
    "conditional context, not an exact Story trigger point; quest_anchor and "
    "chained_anchor steps group quest-bound and in-place continuation scenes onto "
    "their parent anchor; non-spatial SNS/HUD scenes and unused cutscene "
    "candidates retain null coordinates. Presentation-order edges never claim "
    "server or runtime causality."
)

STORY_ID_FIELDS = frozenset({
    "cutsceneId",
    "dialogId",
    "radioId",
    "readingPopId",
    "popUpId",
    "fmvId",
    "remoteCommId",
    "narrativeId",
    "blackScreenId",
    "storyId",
    "textId",
})
NON_PLAYBACK_WRAPPER_TOKENS = ("Preload", "Unload", "Stop", "Cancel", "Clear")
NARRATIVE_KINDS = frozenset({
    "dlg",
    "radio",
    "cutscene",
    "black",
    "sns",
    "remotecomm",
    "video",
    "text",
})
SOURCE_EDGE_KINDS = frozenset({
    "levelscriptChain",
    "levelscriptFileOrder",
    "levelscriptCrossFileOrder",
    "dialogTree",
    "questPrev",
    "timeline",
})
CHAIN_PROPAGATION_EDGE_KINDS = frozenset({
    "dialogTree",
    "authoredMenu",
    "levelscriptChain",
    "levelscriptFileOrder",
    "levelscriptCrossFileOrder",
})
TIER_RANK = {
    "exact": 0,
    "script_envelope": 1,
    "quest_anchor": 2,
    "chained_anchor": 3,
    "cross_level": 4,
    "non_spatial": 5,
}
MISSION_ID_RE = re.compile(r"^[A-Za-z0-9_]+$")
LEVELSCRIPT_PATH_RE = re.compile(
    r"(?:^|/)LevelScriptData/(?P<level>[^/]+)/(?P<script>[^/.]+)\.json$"
)


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def _within_dir(root: Path, filename: str) -> Path:
    path = (root / filename).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"{filename} escapes its directory") from exc
    if path.parent != root.resolve():
        raise ValueError(f"{filename} escapes its directory")
    return path


def _finite_position(value: Any) -> dict[str, float | None] | None:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        x, y, z = value[0], value[1], value[2]
    elif isinstance(value, dict):
        x, y, z = value.get("x"), value.get("y"), value.get("z")
    else:
        return None
    if (
        isinstance(x, bool)
        or isinstance(z, bool)
        or not isinstance(x, (int, float))
        or not isinstance(z, (int, float))
        or not math.isfinite(float(x))
        or not math.isfinite(float(z))
    ):
        return None
    y_val = (
        float(y)
        if isinstance(y, (int, float)) and not isinstance(y, bool) and math.isfinite(float(y))
        else None
    )
    return {"x": round(float(x), 4), "y": round(y_val, 4) if y_val is not None else None, "z": round(float(z), 4)}


def selected_native_signature(
    export_root: Path,
    game_root: Path | None = None,
) -> tuple[dict[str, Any], str]:
    """Authenticate the selected install; never fall back from an alternate export."""
    expected = contract_native_inputs()
    signature: dict[str, Any] = {"unionTagNativeInputs": expected}
    if any(
        re.fullmatch(r"[0-9A-Fa-f]{64}", str(expected.get(key) or "")) is None
        for key in ("gameAssemblySha256", "metadataSha256")
    ):
        return {**signature, "nativeStatus": "unavailable"}, "Union-tag contract native inputs are invalid."
    if game_root is None:
        if export_root.resolve() != EXPORT_LAYOUT.root.resolve():
            return (
                {**signature, "nativeStatus": "unavailable"},
                "Alternate export requires --game-root to authenticate its native-backed records.",
            )
        game_root = resolve_installed_game_data_root()
    gate = check_installed_native_inputs(
        expected["gameAssemblySha256"],
        expected["metadataSha256"],
        gameassembly=game_root.parent / "GameAssembly.dll",
        metadata=game_root / GLOBAL_METADATA_REL,
    )
    signature.update(
        gameAssemblySha256=gate.gameassembly_sha256,
        metadataSha256=gate.metadata_sha256,
        nativeStatus=gate.status,
    )
    return signature, "" if gate.validated else f"Selected native inputs {gate.status}: {gate.detail}"


def load_publication(
    data_root: Path,
    export_root: Path,
    dataset: str,
    native: tuple[dict[str, Any], str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate a Data dataset against the selected export and native inputs."""
    def check(recorded: dict[str, Any]) -> str:
        selected, diagnostic = (
            native if native is not None else selected_native_signature(export_root)
        )
        if selected.get("nativeStatus") != "validated":
            return diagnostic or "selected native inputs are not validated"
        rec_native = recorded.get("selectedNative")
        if not isinstance(rec_native, dict):
            return "Data publication missing selectedNative provenance"
        expected_safe = json_safe(selected)
        if any(rec_native.get(k) != v for k, v in expected_safe.items()):
            return "Data publication native provenance differs from the selected build"
        root_gate = rec_native.get("rootSourceGate")
        if isinstance(root_gate, dict) and root_gate.get("status") != "validated":
            return f"Data publication rootSourceGate is {root_gate.get('status')}"
        return ""

    return load_dataset(
        data_root,
        export_root,
        dataset,
        DATASETS[dataset],
        signature_check=check,
    )


def _normalize_shape(raw_shape: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize either a triggerVolume row or a start/activeShapeList entry."""
    if not isinstance(raw_shape, dict):
        return None
    pos = _finite_position(raw_shape.get("position"))
    if pos is None:
        return None
    raw_type = raw_shape.get("type", raw_shape.get("shapeType"))
    if isinstance(raw_type, int) and not isinstance(raw_type, bool):
        shape_type = {1: "box", 2: "sphere", 3: "polyline"}.get(raw_type, "")
    else:
        shape_type = str(raw_type or "").strip().lower()
    if shape_type not in {"box", "sphere", "polyline"}:
        return None
    rot = raw_shape.get("rotation") or raw_shape.get("eulerAngles") or {}
    size = raw_shape.get("size") or {}
    radius = raw_shape.get("radius")
    poly_raw = raw_shape.get("polyLinePoints")
    if isinstance(poly_raw, dict):
        poly_list = poly_raw.get("rows") or poly_raw.get("points") or []
    elif isinstance(poly_raw, list):
        poly_list = poly_raw
    else:
        poly_list = []
    poly_points = [
        {"x": round(float(pt["x"]), 4), "y": round(float(pt["y"]), 4)}
        for pt in poly_list
        if isinstance(pt, dict)
        and isinstance(pt.get("x"), (int, float))
        and not isinstance(pt.get("x"), bool)
        and isinstance(pt.get("y"), (int, float))
        and not isinstance(pt.get("y"), bool)
        and math.isfinite(float(pt["x"]))
        and math.isfinite(float(pt["y"]))
    ]
    out: dict[str, Any] = {"type": shape_type, "position": pos}
    if shape_type == "box":
        sx = size[0] if isinstance(size, (list, tuple)) and len(size) >= 3 else (size.get("x") if isinstance(size, dict) else None)
        sz = size[2] if isinstance(size, (list, tuple)) and len(size) >= 3 else (size.get("z") if isinstance(size, dict) else None)
        if isinstance(sx, (int, float)) and isinstance(sz, (int, float)):
            out["size"] = {"x": round(float(sx), 4), "z": round(float(sz), 4)}
        yaw = rot[1] if isinstance(rot, (list, tuple)) and len(rot) >= 3 else (rot.get("y") if isinstance(rot, dict) else 0.0)
        if isinstance(yaw, (int, float)) and math.isfinite(float(yaw)):
            out["rotation"] = {"y": round(float(yaw), 4)}
    elif shape_type == "sphere" and isinstance(radius, (int, float)) and not isinstance(radius, bool):
        out["radius"] = round(float(radius), 4)
    elif shape_type == "polyline" and len(poly_points) >= 3:
        out["polyLinePoints"] = poly_points
    return out


def _index_levelscript_envelopes(
    ls_records: list[dict[str, Any]],
    ld_records: list[dict[str, Any]],
    canonical_key,
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, list[tuple[str, str, str]]]]:
    """Extract authored spatial envelopes and direct playback actions per LevelScript."""
    risk_entities: dict[tuple[str, str], list[str]] = defaultdict(list)
    ld_entity_positions: dict[tuple[str, str], dict[str, float | None]] = {}
    for rec in ld_records:
        if rec.get("status") not in {"named_exact", "bounded_partial", "exact"}:
            continue
        fields = (rec.get("payload") or {}).get("fields") or {}
        scene_raw = fields.get("sceneId")
        level_id = str(scene_raw.get("value") if isinstance(scene_raw, dict) else scene_raw or "").strip()
        if not level_id:
            continue
        for ent in ((fields.get("interactives") or {}).get("values") or []):
            if isinstance(ent, dict) and ent.get("levelLogicId") is not None:
                ent_pos = _finite_position(ent.get("position") or (ent.get("transform") or {}).get("position"))
                if ent_pos:
                    ld_entity_positions[(level_id, str(ent["levelLogicId"]))] = ent_pos
        lsb = (
            ((fields.get("levelScriptBriefDataDict") or {}).get("value") or {}).get("entries")
            or ((fields.get("levelScriptBriefs") or {}).get("rows"))
            or []
        )
        for entry in lsb:
            if not isinstance(entry, dict):
                continue
            sid = str(entry.get("scriptId") if entry.get("scriptId") is not None else entry.get("key") or "").strip()
            raw_ids = entry.get("interactiveActiveRiskEntityIdList")
            if raw_ids is None:
                inner_f = (((entry.get("value") or {}).get("value") or {}).get("fields") or {})
                raw_ids = (inner_f.get("interactiveActiveRiskEntityIdList") or {}).get("values")
            if sid and isinstance(raw_ids, list):
                for eid in raw_ids:
                    if eid is not None and eid != "":
                        risk_entities[(level_id, sid)].append(str(eid))

    envelopes: dict[tuple[str, str], dict[str, Any]] = {}
    playback_by_story: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for rec in ls_records:
        if rec.get("status") not in {"named_exact", "bounded_partial", "exact"}:
            continue
        rec_source = str((rec.get("source") or {}).get("path") or "")
        rec_id = str(rec.get("id") or "")
        match = LEVELSCRIPT_PATH_RE.search(rec_source) or LEVELSCRIPT_PATH_RE.search(rec_id)
        if not match:
            continue
        level_id = match.group("level")
        script_id = match.group("script")
        src_rel = rec_source or rec_id
        fields = (rec.get("payload") or {}).get("fields") or {}

        tv_by_slot: dict[int, list[dict[str, Any]]] = {}
        for entry in ((fields.get("triggerVolumes") or {}).get("entries") or []):
            if not isinstance(entry, dict):
                continue
            slot = entry.get("key")
            if not isinstance(slot, int) or isinstance(slot, bool):
                continue
            inner = ((entry.get("value") or {}).get("value") or {})
            shape_rows = ((inner.get("shapeList") or {}).get("rows") or (inner.get("shapeList") or {}).get("shapes") or [])
            shapes = [s for raw in shape_rows if (s := _normalize_shape(raw)) is not None]
            if shapes:
                tv_by_slot[slot] = shapes

        start_shapes = [
            s
            for raw in ((fields.get("startShapeList") or {}).get("shapes") or [])
            if (s := _normalize_shape(raw)) is not None
        ]
        active_shapes = [
            s
            for raw in ((fields.get("activeShapeList") or {}).get("shapes") or [])
            if (s := _normalize_shape(raw)) is not None
        ]

        action_list = (
            (((fields.get("actionMap") or {}).get("dataMap") or {}).get("actionList"))
            or [
                (r.get("value") or {})
                for r in ((fields.get("actionMap") or {}).get("rows") or [])
                if isinstance(r, dict)
            ]
        )
        for action in action_list:
            if not isinstance(action, dict):
                continue
            wrapper = str(action.get("wrapperName") or action.get("typeName") or "")
            short_wrapper = wrapper.rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
            if any(tok in short_wrapper for tok in NON_PLAYBACK_WRAPPER_TOKENS):
                continue
            afields = action.get("fields") or ((action.get("value") or {}).get("fields") if isinstance(action.get("value"), dict) else None) or {}
            if not isinstance(afields, dict):
                continue
            for fname in STORY_ID_FIELDS:
                fval = afields.get(fname)
                if isinstance(fval, str):
                    raw_val = fval
                elif isinstance(fval, dict):
                    if fval.get("idRef", -1) != -1 or fval.get("paramSource", 0) != 0:
                        continue
                    raw_val = fval.get("value")
                else:
                    continue
                if not isinstance(raw_val, str) or not raw_val.strip():
                    continue
                candidates = [raw_val.strip()]
                if fname in {"readingPopId", "popUpId"} and not raw_val.startswith("text_"):
                    candidates.append(f"text_{raw_val.strip()}")
                for cand in candidates:
                    resolved = canonical_key(cand)
                    if resolved:
                        playback_by_story[resolved].append((level_id, script_id, short_wrapper))
                        break

        risk_wids = sorted(set(risk_entities.get((level_id, script_id), [])))
        envelopes[(level_id, script_id)] = {
            "sourcePath": f"export_full/{src_rel}" if not src_rel.startswith("export_full/") else src_rel,
            "triggerVolumes": tv_by_slot,
            "startShapes": start_shapes,
            "activeShapes": active_shapes,
            "riskWorldIds": risk_wids,
            "ldRiskPositions": [
                ld_entity_positions[(level_id, wid)]
                for wid in risk_wids
                if (level_id, wid) in ld_entity_positions
            ],
        }
    return envelopes, playback_by_story


def _fallback_levelscript_envelope(
    export_root: Path,
    level_id: str,
    script_id: str,
) -> dict[str, Any] | None:
    """Decode startShapeList / unique activeShapeList directly from export LevelScriptData."""
    if not script_id.isdigit():
        return None
    script_path = export_root / "game/Json/LevelScriptData" / level_id / f"{script_id}.json"
    if not script_path.is_file():
        return None
    try:
        data = script_path.read_bytes()
    except OSError:
        return None
    if not data or data[0] != 28:
        return None
    numeric_id = int(script_id)
    offsets = _u64_offsets(data, numeric_id)
    if not offsets:
        return None
    tails = [
        levelscript_top_level_tail.decode_tail_candidate(data, off)
        for off in offsets
    ]
    best = max(tails, key=lambda item: int(item.get("score") or 0), default={})
    start_shapes = [
        s
        for raw in ((best.get("startShapeList") or {}).get("shapes") or [])
        if (s := _normalize_shape(raw)) is not None
    ]
    active_shapes: list[dict[str, Any]] = []
    script_off = best.get("scriptIdOffset")
    if isinstance(script_off, int) and script_off > 2:
        cands = levelscript_active_shapes.find_active_shape_candidates(
            data, 2, script_off
        )
        if len(cands) == 1:
            active_shapes = [
                s
                for raw in ((cands[0].get("shapeList") or {}).get("shapes") or [])
                if (s := _normalize_shape(raw)) is not None
            ]
    if not start_shapes and not active_shapes:
        return None
    try:
        rel_src = script_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        rel_src = f"export_full/game/Json/LevelScriptData/{level_id}/{script_id}.json"
    return {
        "sourcePath": rel_src,
        "triggerVolumes": {},
        "startShapes": start_shapes,
        "activeShapes": active_shapes,
        "riskWorldIds": [],
        "ldRiskPositions": [],
    }


def _centroid(positions: list[dict[str, float | None]]) -> dict[str, float | None] | None:
    if not positions:
        return None
    xs = [float(p["x"]) for p in positions if p.get("x") is not None]
    zs = [float(p["z"]) for p in positions if p.get("z") is not None]
    ys = [float(p["y"]) for p in positions if p.get("y") is not None]
    if not xs or not zs:
        return None
    return {
        "x": round(sum(xs) / len(xs), 4),
        "y": round(sum(ys) / len(ys), 4) if ys else None,
        "z": round(sum(zs) / len(zs), 4),
    }


def _resolve_script_anchor(
    level_id: str,
    script_id: str,
    slot_hint: int | None,
    envelopes: dict[tuple[str, str], dict[str, Any]],
    map_entities_by_level: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any] | None:
    env = envelopes.get((level_id, script_id))
    level_entities = map_entities_by_level.get(level_id) or {}
    if env:
        if slot_hint is not None and slot_hint in env["triggerVolumes"]:
            shapes = env["triggerVolumes"][slot_hint]
            pos = _centroid([s["position"] for s in shapes])
            if pos:
                return {
                    "position": pos,
                    "shape": shapes[0],
                    "envelopeKind": "triggerVolume",
                    "sourcePath": env["sourcePath"],
                }
        if env["startShapes"]:
            shapes = env["startShapes"]
            pos = _centroid([s["position"] for s in shapes])
            if pos:
                return {
                    "position": pos,
                    "shape": shapes[0],
                    "envelopeKind": "startShape",
                    "sourcePath": env["sourcePath"],
                }
        if env["activeShapes"]:
            shapes = env["activeShapes"]
            pos = _centroid([s["position"] for s in shapes])
            if pos:
                return {
                    "position": pos,
                    "shape": shapes[0],
                    "envelopeKind": "activeShape",
                    "sourcePath": env["sourcePath"],
                }
        risk_positions = [
            level_entities[f"world:{wid}"]["position"]
            for wid in env["riskWorldIds"]
            if f"world:{wid}" in level_entities
        ] or list(env.get("ldRiskPositions") or [])
        if risk_positions:
            pos = _centroid(risk_positions)
            if pos:
                return {
                    "position": pos,
                    "shape": None,
                    "envelopeKind": "riskEntityGroup",
                    "sourcePath": env["sourcePath"],
                }

    script_slot_positions = [
        marker["position"]
        for ident, marker in level_entities.items()
        if ident.startswith(f"script:{script_id}:") or ident == f"world:{script_id}"
    ]
    if script_slot_positions:
        pos = _centroid(script_slot_positions)
        if pos:
            return {
                "position": pos,
                "shape": None,
                "envelopeKind": "registryScriptSlots",
                "sourcePath": f"export_full/game/Json/LevelScriptData/{level_id}/{script_id}.json",
            }
    return None


def _clean_preview(text: str) -> str:
    cleaned = re.sub(r"<@[^>]*>", "", str(text or ""))
    cleaned = re.sub(r"</[^>]+>", "", cleaned)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    cleaned = cleaned.replace("\\n", " ").replace("\n", " ").strip()
    return cleaned[:120]


def build(
    *,
    map_root: Path = REPO_ROOT / "webui/data/map_recovery",
    lang_root: Path = REPO_ROOT / "webui/data/lang/CN",
    data_root: Path = REPO_ROOT / "webui/data/data_inspector",
    frontier_path: Path = REPO_ROOT / "webui/data/_build/story/recovery/native_receiver_activation_frontier.json",
    story_order_path: Path = REPO_ROOT / "webui/overrides/story_order.json",
    export_root: Path = EXPORT_LAYOUT.root,
    game_root: Path | None = None,
    language: str = "CN",
    levels: set[str] | None = None,
) -> dict[str, Any]:
    """Build ``story_flow/index.json`` and per-level ``story_flow/<levelId>.json``."""
    out_dir = map_root / "story_flow"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Load published Story catalog and manual presentation order
    story_index = _read_json(lang_root / "index.json", {}) or {}
    story_entries = story_index.get("entries") if isinstance(story_index, dict) else None
    story_available = isinstance(story_entries, list) and bool(story_entries)
    entries_by_key: dict[str, dict[str, Any]] = {}
    folded_keys: dict[str, list[str]] = defaultdict(list)
    entries_by_mission: dict[str, list[str]] = defaultdict(list)
    for row in story_entries or []:
        if not isinstance(row, dict) or not row.get("k"):
            continue
        key = str(row["k"])
        entries_by_key[key] = row
        folded_keys[key.casefold()].append(key)
        mission_id = str(row.get("m") or "").strip()
        if mission_id and row.get("d") in NARRATIVE_KINDS:
            entries_by_mission[mission_id].append(key)

    conv_dir = lang_root / "conv"
    if conv_dir.is_dir():
        for conv_file in sorted(conv_dir.glob("*.json")):
            stem = conv_file.stem
            if stem not in entries_by_key:
                folded_keys[stem.casefold()].append(stem)

    def canonical_key(raw: object) -> str:
        token = str(raw or "").strip()
        if not token or token.startswith("#"):
            return ""
        if token in entries_by_key:
            return token
        misc = f"misc_{token}"
        if misc in entries_by_key:
            return misc
        matches = folded_keys.get(token.casefold()) or []
        if len(matches) == 1:
            return matches[0]
        misc_matches = folded_keys.get(misc.casefold()) or []
        if len(misc_matches) == 1:
            return misc_matches[0]
        return ""

    story_order_doc = _read_json(story_order_path, {}) or {}
    manual_missions = (
        story_order_doc.get("missions")
        if isinstance(story_order_doc, dict) and isinstance(story_order_doc.get("missions"), dict)
        else {}
    )

    # 2. Load published Map payloads (exact markers + questPoints + level names)
    map_index_doc = _read_json(map_root / "index.json", {}) or {}
    for map_row in (map_index_doc.get("maps") or [] if isinstance(map_index_doc, dict) else []):
        if isinstance(map_row, dict) and map_row.get("id") is not None:
            _within_dir(out_dir, f"{map_row['id']}.json")
            for var_row in map_row.get("variants") or []:
                if isinstance(var_row, dict) and var_row.get("id") is not None:
                    _within_dir(out_dir, f"{var_row['id']}.json")

    maps_dir = map_root / "maps"
    map_payloads: dict[str, dict[str, Any]] = {}
    map_entities_by_level: dict[str, dict[str, dict[str, Any]]] = {}
    exact_markers_by_story: dict[str, list[dict[str, Any]]] = defaultdict(list)
    quest_points_by_mission_quest: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    map_quest_story_bindings: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    level_names: dict[str, str] = {}

    if maps_dir.is_dir():
        for path in sorted(maps_dir.glob("*.json")):
            payload = _read_json(path)
            if not isinstance(payload, dict):
                continue
            lvl = str(payload.get("levelId") or payload.get("id") or path.stem)
            _within_dir(out_dir, f"{lvl}.json")
            map_payloads[lvl] = payload
            level_names[lvl] = str(payload.get("name") or "")
            ent_map: dict[str, dict[str, Any]] = {}
            for marker in payload.get("markers") or []:
                if not isinstance(marker, dict):
                    continue
                pos = _finite_position(marker.get("position"))
                if not pos:
                    continue
                ident = str(marker.get("identity") or "")
                if ident:
                    ent_map[ident] = {**marker, "position": pos}
                for sk in marker.get("sceneKeys") or []:
                    ck = canonical_key(sk) or str(sk)
                    exact_markers_by_story[ck].append({
                        "levelId": lvl,
                        "position": pos,
                        "markerIdentity": ident,
                        "markerKind": str(marker.get("kind") or ""),
                        "markerSubKind": str(marker.get("subKind") or ""),
                        "label": str(marker.get("label") or ""),
                        "shape": marker.get("triggerShape"),
                        "evidence": str(marker.get("evidence") or "Exact Map marker binding"),
                    })
            map_entities_by_level[lvl] = ent_map
            for qp in payload.get("questPoints") or []:
                if not isinstance(qp, dict):
                    continue
                pos = _finite_position(qp.get("position"))
                mid = str(qp.get("missionId") or "").strip()
                qid = str(qp.get("questId") or "").strip()
                if pos and mid and qid:
                    quest_points_by_mission_quest[(mid, qid)].append({
                        "levelId": lvl,
                        "questId": qid,
                        "questOrder": qp.get("questOrder"),
                        "objective": str(qp.get("objective") or ""),
                        "position": pos,
                    })
                    for sk in qp.get("sceneKeys") or []:
                        ck = canonical_key(sk)
                        if ck:
                            map_quest_story_bindings[mid][ck].append(qid)

    # 3. Load Data datasets (levelscript-data & level-data) for conditional script envelopes
    native = selected_native_signature(export_root, game_root)
    loaded_datasets: dict[str, list[dict[str, Any]]] = {}
    dataset_audits: list[dict[str, Any]] = []
    for ds_id in DATASETS:
        rows, audit = load_publication(data_root, export_root, ds_id, native)
        loaded_datasets[ds_id] = rows
        dataset_audits.append(audit)

    envelopes, ls_playback_by_story = _index_levelscript_envelopes(
        loaded_datasets.get("levelscript-data", []),
        loaded_datasets.get("level-data", []),
        canonical_key,
    )

    # 4. Load optional native_receiver_activation_frontier from _build
    frontier_doc = _read_json(frontier_path, {}) or {}
    frontier_cov = (
        frontier_doc.get("storyTriggerZoneCoverage")
        if isinstance(frontier_doc, dict)
        else None
    ) or {}
    frontier_rows = frontier_cov.get("rows") or []
    frontier_status = "validated" if frontier_rows else "unavailable"
    frontier_by_story: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in frontier_rows:
        if not isinstance(row, dict) or not row.get("storyKey"):
            continue
        ck = canonical_key(row["storyKey"]) or str(row["storyKey"])
        for obs in row.get("observations") or []:
            if isinstance(obs, dict) and obs.get("levelId") and obs.get("scriptId"):
                frontier_by_story[ck].append({
                    "levelId": str(obs["levelId"]),
                    "scriptId": str(obs["scriptId"]),
                    "eventName": str(obs.get("eventName") or ""),
                    "status": str(obs.get("status") or ""),
                    "slotId": obs.get("triggerSlotIdFilter")
                    if isinstance(obs.get("triggerSlotIdFilter"), int)
                    and not isinstance(obs.get("triggerSlotIdFilter"), bool)
                    else None,
                })

    if native[0].get("nativeStatus") == "validated":
        needed_pairs = {
            (row["levelId"], row["scriptId"])
            for rows in frontier_by_story.values()
            for row in rows
            if row.get("levelId") and row.get("scriptId")
        }
        for pair in sorted(needed_pairs):
            if pair not in envelopes:
                fb_env = _fallback_levelscript_envelope(
                    export_root, pair[0], pair[1]
                )
                if fb_env is not None:
                    envelopes[pair] = fb_env

    # 5. Load mission/*.json sidecars and compute global per-mission flow models
    mission_dir = lang_root / "mission"
    mission_docs: dict[str, dict[str, Any]] = {}
    if mission_dir.is_dir():
        for mpath in sorted(mission_dir.glob("*.json")):
            mid = mpath.stem
            if not MISSION_ID_RE.match(mid):
                continue
            mdoc = _read_json(mpath)
            if isinstance(mdoc, dict):
                mission_docs[mid] = mdoc

    all_mission_ids = sorted(
        set(mission_docs.keys())
        | {m for payload in map_payloads.values() for m in (payload.get("missions") or [])}
    )

    mission_models: dict[str, dict[str, Any]] = {}
    mission_levels_index: dict[str, list[str]] = {}

    for mid in all_mission_ids:
        mdoc = mission_docs.get(mid) or {}
        flow = mdoc.get("flow") or {}
        tr = mdoc.get("timelineRecovery") or {}
        extras = mdoc.get("extras") or {}
        manual = manual_missions.get(mid) if isinstance(manual_missions.get(mid), dict) else {}
        manual_order_list = [
            ck for raw in (manual.get("order") or []) if (ck := canonical_key(raw))
        ]
        possibly_unused = {
            ck for raw in (manual.get("possiblyUnused") or []) if (ck := canonical_key(raw))
        }

        # Universe of published Story keys for this mission
        universe_keys: list[str] = list(entries_by_mission.get(mid, []))
        seen_u = set(universe_keys)
        for conn in flow.get("missionStoryConnections") or []:
            if isinstance(conn, dict) and conn.get("key"):
                ck = canonical_key(conn["key"])
                if ck and ck not in seen_u:
                    seen_u.add(ck)
                    universe_keys.append(ck)
        for node in (flow.get("sceneGraph") or {}).get("nodes") or []:
            if isinstance(node, dict) and node.get("key"):
                ck = canonical_key(node["key"])
                if ck and ck not in seen_u:
                    seen_u.add(ck)
                    universe_keys.append(ck)
        for unlinked in flow.get("unlinked") or []:
            raw_k = unlinked if isinstance(unlinked, str) else (unlinked or {}).get("key")
            ck = canonical_key(raw_k)
            if ck and ck not in seen_u:
                seen_u.add(ck)
                universe_keys.append(ck)

        # Quest metadata & quest-to-story links
        quest_order_by_id: dict[str, int] = {}
        quest_story_bindings: dict[str, list[str]] = defaultdict(list)
        for ck_map, qids_map in (map_quest_story_bindings.get(mid) or {}).items():
            quest_story_bindings[ck_map].extend(qids_map)
        quest_nodes_by_id: dict[str, dict[str, Any]] = {}
        for idx_q, q in enumerate(flow.get("quests") or []):
            if not isinstance(q, dict) or not q.get("id"):
                continue
            qid = str(q["id"])
            q_ord = q.get("questOrder") if isinstance(q.get("questOrder"), int) else idx_q
            quest_order_by_id[qid] = q_ord
            qps = quest_points_by_mission_quest.get((mid, qid), [])
            quest_nodes_by_id[qid] = {
                "id": qid,
                "questOrder": q_ord,
                "prevQuestIds": [str(p) for p in (q.get("prev") or q.get("prevQuests") or []) if p],
                "points": qps,
            }
            for sf in (q.get("storyFiles") or []) + (q.get("radios") or []):
                raw_sf = sf if isinstance(sf, str) else (sf or {}).get("key")
                ck = canonical_key(raw_sf)
                if ck:
                    quest_story_bindings[ck].append(qid)

        tr_quests = tr.get("quests") or {}
        for q in (tr_quests.values() if isinstance(tr_quests, dict) else tr_quests):
            if not isinstance(q, dict) or not q.get("questId"):
                continue
            qid = str(q["questId"])
            if qid not in quest_nodes_by_id:
                q_ord = len(quest_order_by_id)
                quest_order_by_id[qid] = q_ord
                quest_nodes_by_id[qid] = {
                    "id": qid,
                    "questOrder": q_ord,
                    "prevQuestIds": [str(p) for p in (q.get("prevQuestIds") or q.get("prevQuests") or []) if p],
                    "points": quest_points_by_mission_quest.get((mid, qid), []),
                }

        quest_edges: list[dict[str, Any]] = []
        seen_qedges: set[tuple[str, str]] = set()
        for qe in tr.get("questEdges") or []:
            if not isinstance(qe, dict):
                continue
            q_from = str(qe.get("from") or "").strip()
            q_to = str(qe.get("to") or "").strip()
            if q_from and q_to and (q_from, q_to) not in seen_qedges:
                seen_qedges.add((q_from, q_to))
                quest_edges.append({"from": q_from, "to": q_to, "kind": str(qe.get("kind") or "questPrev")})
        for qid, qnode in quest_nodes_by_id.items():
            for p_id in qnode.get("prevQuestIds") or []:
                if p_id and (p_id, qid) not in seen_qedges:
                    seen_qedges.add((p_id, qid))
                    quest_edges.append({"from": p_id, "to": qid, "kind": "questPrev"})

        # Script candidates per Story key within this mission
        script_refs_by_story: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for conn in flow.get("missionStoryConnections") or []:
            if not isinstance(conn, dict) or not conn.get("key"):
                continue
            ck = canonical_key(conn["key"])
            if not ck:
                continue
            for qid in (conn.get("anchorQuestIds") or conn.get("questIds") or []):
                if qid:
                    quest_story_bindings[ck].append(str(qid))
            for occ in conn.get("levelScriptOccurrences") or []:
                if isinstance(occ, dict) and occ.get("levelId") and occ.get("scriptId"):
                    owners = occ.get("nativeEventOwners") or []
                    ev_names = [str(o.get("headerName") or "") for o in owners if isinstance(o, dict) and o.get("headerName")]
                    slots = [
                        s for o in owners if isinstance(o, dict)
                        for s in (o.get("triggerSlotIds") or [])
                        if isinstance(s, int) and not isinstance(s, bool)
                    ]
                    script_refs_by_story[ck].append({
                        "levelId": str(occ["levelId"]),
                        "scriptId": str(occ["scriptId"]),
                        "eventNames": ev_names,
                        "slotId": slots[0] if len(slots) == 1 else None,
                    })
            for sf in conn.get("sourceFiles") or []:
                m_ls = LEVELSCRIPT_PATH_RE.search(str(sf or ""))
                if m_ls:
                    script_refs_by_story[ck].append({
                        "levelId": m_ls.group("level"),
                        "scriptId": m_ls.group("script"),
                        "eventNames": [],
                        "slotId": None,
                    })

        for raw_sk, sb in (extras.get("sceneBindings") or {}).items():
            ck = canonical_key(raw_sk)
            for chain in (sb or {}).get("chains") or []:
                if not isinstance(chain, dict):
                    continue
                lvl = str(chain.get("levelId") or "").strip()
                cfile = str(chain.get("file") or "").strip()
                sid = Path(cfile).stem if cfile else ""
                if not lvl or not sid:
                    continue
                if ck:
                    script_refs_by_story[ck].append({"levelId": lvl, "scriptId": sid, "eventNames": [], "slotId": None})
                for step in chain.get("steps") or []:
                    for pl in (step or {}).get("payloads") or []:
                        pck = canonical_key((pl or {}).get("sceneKey"))
                        if pck:
                            script_refs_by_story[pck].append({"levelId": lvl, "scriptId": sid, "eventNames": [], "slotId": None})

        for ctx in tr.get("sourceBackedStoryCallContexts") or []:
            if not isinstance(ctx, dict):
                continue
            m_ls = LEVELSCRIPT_PATH_RE.search(str(ctx.get("sourceFile") or ""))
            if not m_ls:
                continue
            for raw_sk in ctx.get("sceneKeys") or []:
                ck = canonical_key(raw_sk)
                if ck:
                    script_refs_by_story[ck].append({
                        "levelId": m_ls.group("level"),
                        "scriptId": m_ls.group("script"),
                        "eventNames": [],
                        "slotId": None,
                    })

        # Scene graph & source-backed ordering edges
        source_edges: list[tuple[str, str, str]] = []
        chain_out: dict[str, list[tuple[str, str]]] = defaultdict(list)
        chain_in: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for edge in tr.get("sourceBackedSceneEdges") or []:
            if not isinstance(edge, dict):
                continue
            u = canonical_key(edge.get("from"))
            v = canonical_key(edge.get("to"))
            kind = str(edge.get("kind") or "sourceEdge")
            if u and v and u != v:
                if kind in SOURCE_EDGE_KINDS:
                    source_edges.append((u, v, kind))
                if kind in CHAIN_PROPAGATION_EDGE_KINDS:
                    chain_out[u].append((v, kind))
                    chain_in[v].append((u, kind))
            for sf in edge.get("sourceFiles") or []:
                m_ls = LEVELSCRIPT_PATH_RE.search(str(sf or ""))
                if m_ls:
                    for endpoint in (u, v):
                        if endpoint and not script_refs_by_story[endpoint]:
                            script_refs_by_story[endpoint].append({
                                "levelId": m_ls.group("level"),
                                "scriptId": m_ls.group("script"),
                                "eventNames": [],
                                "slotId": None,
                            })

        for edge in list((flow.get("sceneGraph") or {}).get("edges") or []) + list(flow.get("edges") or []):
            if not isinstance(edge, dict):
                continue
            u = canonical_key(edge.get("from"))
            v = canonical_key(edge.get("to"))
            ev_list = edge.get("evidence") if isinstance(edge.get("evidence"), list) else []
            kind = str(edge.get("kind") or (ev_list[0] if ev_list else "") or "")
            if u and v and u != v:
                if kind in SOURCE_EDGE_KINDS:
                    source_edges.append((u, v, kind))
                if kind in CHAIN_PROPAGATION_EDGE_KINDS:
                    chain_out[u].append((v, kind))
                    chain_in[v].append((u, kind))

        sp_map = tr.get("scenePlacement") or {}
        for raw_sk, info in (sp_map.items() if isinstance(sp_map, dict) else ()):
            ck = canonical_key(raw_sk)
            if not ck or not isinstance(info, dict):
                continue
            for qid in info.get("questIds") or ([info["questId"]] if info.get("questId") else []):
                if qid:
                    quest_story_bindings[ck].append(str(qid))

        # Resolve each Story key's global placement(s) across levels (Tiers 1..3)
        story_placements: dict[str, list[dict[str, Any]]] = {}
        for sk in universe_keys:
            entry = entries_by_key.get(sk) or {}
            sk_kind = str(entry.get("d") or "")
            is_unused = bool(entry.get("automaticUnused")) or (
                sk in possibly_unused
                and sk not in exact_markers_by_story
                and sk not in frontier_by_story
                and sk not in ls_playback_by_story
            )
            if is_unused:
                story_placements[sk] = []
                continue

            # Tier 1: Exact Map marker
            if sk in exact_markers_by_story:
                story_placements[sk] = [
                    {
                        "placementTier": "exact",
                        "evidenceGrade": "exact",
                        **m_info,
                    }
                    for m_info in exact_markers_by_story[sk]
                ]
                continue

            # Tier 2: LevelScript spatial envelope
            candidates: list[dict[str, Any]] = []
            seen_ls: set[tuple[str, str]] = set()
            for f_obs in frontier_by_story.get(sk, []):
                pair = (f_obs["levelId"], f_obs["scriptId"])
                if pair in seen_ls:
                    continue
                seen_ls.add(pair)
                resolved = _resolve_script_anchor(
                    f_obs["levelId"],
                    f_obs["scriptId"],
                    f_obs.get("slotId"),
                    envelopes,
                    map_entities_by_level,
                )
                if resolved:
                    candidates.append({
                        "placementTier": "script_envelope",
                        "evidenceGrade": "conditional",
                        "levelId": f_obs["levelId"],
                        "scriptId": f_obs["scriptId"],
                        "eventNames": [f_obs["eventName"]] if f_obs.get("eventName") else [],
                        "position": resolved["position"],
                        "shape": resolved["shape"],
                        "envelopeKind": resolved["envelopeKind"],
                        "sourcePath": resolved["sourcePath"],
                        "evidence": (
                            f"LevelScript {f_obs['scriptId']} {resolved['envelopeKind']} envelope "
                            f"({f_obs.get('eventName') or 'script event'}; conditional, not an exact trigger point)"
                        ),
                    })
            if not candidates:
                for level_id, script_id, wrapper_name in ls_playback_by_story.get(sk, []):
                    pair = (level_id, script_id)
                    if pair in seen_ls:
                        continue
                    seen_ls.add(pair)
                    resolved = _resolve_script_anchor(
                        level_id, script_id, None, envelopes, map_entities_by_level
                    )
                    if resolved:
                        candidates.append({
                            "placementTier": "script_envelope",
                            "evidenceGrade": "conditional",
                            "levelId": level_id,
                            "scriptId": script_id,
                            "eventNames": [wrapper_name],
                            "position": resolved["position"],
                            "shape": resolved["shape"],
                            "envelopeKind": resolved["envelopeKind"],
                            "sourcePath": resolved["sourcePath"],
                            "evidence": (
                                f"LevelScript {script_id} {resolved['envelopeKind']} envelope "
                                f"({wrapper_name}; conditional, not an exact trigger point)"
                            ),
                        })
            if not candidates:
                for ref in script_refs_by_story.get(sk, []):
                    pair = (ref["levelId"], ref["scriptId"])
                    if pair in seen_ls:
                        continue
                    seen_ls.add(pair)
                    resolved = _resolve_script_anchor(
                        ref["levelId"],
                        ref["scriptId"],
                        ref.get("slotId"),
                        envelopes,
                        map_entities_by_level,
                    )
                    if resolved:
                        candidates.append({
                            "placementTier": "script_envelope",
                            "evidenceGrade": "conditional",
                            "levelId": ref["levelId"],
                            "scriptId": ref["scriptId"],
                            "eventNames": ref.get("eventNames") or [],
                            "position": resolved["position"],
                            "shape": resolved["shape"],
                            "envelopeKind": resolved["envelopeKind"],
                            "sourcePath": resolved["sourcePath"],
                            "evidence": (
                                f"LevelScript {ref['scriptId']} {resolved['envelopeKind']} envelope "
                                "(conditional, not an exact trigger point)"
                            ),
                        })
            if candidates:
                story_placements[sk] = candidates
                continue

            # Tier 3: Quest tracking anchor (exclude SNS phone messages so chats stay HUD-only)
            if sk_kind != "sns" and quest_story_bindings.get(sk):
                q_anchors: list[dict[str, Any]] = []
                seen_qa: set[tuple[str, str]] = set()
                for qid in quest_story_bindings[sk]:
                    for qp in quest_points_by_mission_quest.get((mid, qid), []):
                        qa_key = (qp["levelId"], qid)
                        if qa_key in seen_qa:
                            continue
                        seen_qa.add(qa_key)
                        q_anchors.append({
                            "placementTier": "quest_anchor",
                            "evidenceGrade": "conditional",
                            "levelId": qp["levelId"],
                            "questId": qid,
                            "position": qp["position"],
                            "shape": None,
                            "evidence": f"Quest {qid} tracking anchor (quest-scoped Story; exact trigger point unresolved)",
                        })
                if q_anchors:
                    story_placements[sk] = q_anchors
                    continue

            story_placements[sk] = []

        # Tier 4: Chained in-place continuations (BFS from Tier 1..3 anchors within this mission)
        universe_set = set(universe_keys)
        changed = True
        rounds = 0
        while changed and rounds < 8:
            changed = False
            rounds += 1
            for sk in universe_keys:
                if story_placements.get(sk):
                    continue
                entry = entries_by_key.get(sk) or {}
                if entry.get("d") == "sns" or entry.get("automaticUnused") or sk in possibly_unused:
                    continue
                # Prefer upstream placed neighbor (in-place continuation after parent scene)
                parent_hit = None
                for parent_k, edge_kind in chain_in.get(sk, []):
                    if parent_k in universe_set and story_placements.get(parent_k):
                        parent_hit = (parent_k, edge_kind, story_placements[parent_k][0])
                        break
                if parent_hit is None:
                    for child_k, edge_kind in chain_out.get(sk, []):
                        if child_k in universe_set and story_placements.get(child_k):
                            parent_hit = (child_k, edge_kind, story_placements[child_k][0])
                            break
                if parent_hit is not None:
                    anchor_k, edge_kind, base = parent_hit
                    story_placements[sk] = [{
                        "placementTier": "chained_anchor",
                        "evidenceGrade": "conditional",
                        "levelId": base["levelId"],
                        "position": base["position"],
                        "shape": None,
                        "anchorStoryKey": base.get("anchorStoryKey") or anchor_k,
                        "chainKind": edge_kind,
                        "scriptId": base.get("scriptId"),
                        "questId": base.get("questId"),
                        "markerIdentity": base.get("markerIdentity"),
                        "evidence": (
                            f"Chained continuation ({edge_kind}) attached to {anchor_k}; "
                            "no independent spatial coordinate"
                        ),
                    }]
                    changed = True

        # Determine active vs unused, and sort active steps deterministically
        manual_rank = {k: i for i, k in enumerate(manual_order_list)}
        active_keys: list[str] = []
        unused_keys: list[str] = []
        for sk in universe_keys:
            entry = entries_by_key.get(sk) or {}
            is_unused = bool(entry.get("automaticUnused")) or (
                sk in possibly_unused and not story_placements.get(sk)
            )
            if is_unused:
                unused_keys.append(sk)
            else:
                active_keys.append(sk)

        def _base_sort_key(sk: str) -> tuple[int, int, int, str]:
            entry = entries_by_key.get(sk) or {}
            if sk in manual_rank:
                return (0, manual_rank[sk], int(entry.get("s") or 0), sk)
            qids = quest_story_bindings.get(sk) or []
            q_rank = min((quest_order_by_id[q] for q in qids if q in quest_order_by_id), default=999999)
            s_val = int(entry.get("s") or 999999)
            return (1, q_rank if q_rank < 999999 else s_val, s_val, sk)

        active_keys.sort(key=_base_sort_key)

        # Build direct source-edge lookup for step transition annotations
        direct_source_pairs: dict[tuple[str, str], str] = {}
        adj_source: dict[str, set[str]] = defaultdict(set)
        for u, v, kind in source_edges:
            if u in universe_set and v in universe_set:
                direct_source_pairs.setdefault((u, v), kind)
                adj_source[u].add(v)

        def _has_source_path(u_set: set[str], v_set: set[str]) -> str | None:
            for u in u_set:
                for v in v_set:
                    if (u, v) in direct_source_pairs:
                        return direct_source_pairs[(u, v)]
            # Also check 1-hop through non-spatial intermediate scene in same mission
            for u in u_set:
                for mid_k in adj_source.get(u, ()):
                    if not story_placements.get(mid_k):
                        for v in v_set:
                            if v in adj_source.get(mid_k, ()):
                                return "sourceChain"
            return None

        # Collect levels touched by this mission
        touched_levels: list[str] = []
        for sk in active_keys:
            for pl in story_placements.get(sk, []):
                lvl = pl.get("levelId")
                if lvl and lvl in map_payloads and lvl not in touched_levels:
                    touched_levels.append(lvl)
        for qnode in quest_nodes_by_id.values():
            for qp in qnode.get("points") or []:
                lvl = qp.get("levelId")
                if lvl and lvl in map_payloads and lvl not in touched_levels:
                    touched_levels.append(lvl)
        for lvl, payload in sorted(map_payloads.items()):
            if mid in (payload.get("missions") or []) and lvl not in touched_levels:
                touched_levels.append(lvl)
        if touched_levels:
            mission_levels_index[mid] = touched_levels

        mission_models[mid] = {
            "missionId": mid,
            "activeKeys": active_keys,
            "unusedKeys": sorted(unused_keys),
            "placements": story_placements,
            "questNodes": quest_nodes_by_id,
            "questEdges": quest_edges,
            "questBindings": quest_story_bindings,
            "hasSourcePath": _has_source_path,
            "directSourcePairs": direct_source_pairs,
            "touchedLevels": touched_levels,
            "usesManualOrder": bool(manual_rank),
        }

    # 6. Project per-level story_flow/<levelId>.json payloads
    target_levels = sorted(map_payloads.keys()) if not levels else sorted(set(levels) & set(map_payloads.keys()))
    if not levels:
        for old_file in out_dir.glob("*.json"):
            if old_file.name != "index.json":
                old_file.unlink()

    existing_index = _read_json(out_dir / "index.json", {}) if levels else {}
    existing_level_rows = {
        str(r["levelId"]): r
        for r in (existing_index.get("levels") or [])
        if isinstance(r, dict) and r.get("levelId")
    }

    for lvl in target_levels:
        map_payload = map_payloads[lvl]
        lvl_missions = sorted(
            {
                *(map_payload.get("missions") or []),
                *[
                    mid
                    for mid, model in mission_models.items()
                    if lvl in model["touchedLevels"]
                ],
            }
        )
        missions_out: dict[str, Any] = {}
        placed_step_total = 0
        step_total = 0

        for mid in lvl_missions:
            model = mission_models.get(mid)
            if not model:
                continue
            active_keys = model["activeKeys"]
            placements = model["placements"]
            quest_nodes = model["questNodes"]
            quest_bindings = model["questBindings"]

            steps_out: list[dict[str, Any]] = []
            for idx_step, sk in enumerate(active_keys, 1):
                entry = entries_by_key.get(sk) or {}
                pls = placements.get(sk) or []
                local_pl = next((p for p in pls if p.get("levelId") == lvl), None)
                other_pl = next((p for p in pls if p.get("levelId") and p.get("levelId") != lvl), None)

                prev_sk = active_keys[idx_step - 2] if idx_step > 1 else ""
                edge_from_prev = model["directSourcePairs"].get((prev_sk, sk)) if prev_sk else None

                conv_rel = f"data/lang/{language}/conv/{sk}.json"
                step_row: dict[str, Any] = {
                    "step": idx_step,
                    "key": sk,
                    "kind": str(entry.get("d") or "story"),
                    "title": str(entry.get("title") or sk),
                    "preview": _clean_preview(str(entry.get("p") or "")),
                    "convHref": f"/{conv_rel}",
                    "convPath": f"webui/{conv_rel}",
                    "storyHref": f"?lang={language}&story={sk}#story",
                    "orderEvidence": edge_from_prev or ("manual_order" if model["usesManualOrder"] else "published_order"),
                }
                qids = sorted(set(quest_bindings.get(sk) or []))
                if qids:
                    step_row["questIds"] = qids

                if local_pl is not None:
                    step_row.update({
                        "placementTier": local_pl["placementTier"],
                        "evidenceGrade": local_pl["evidenceGrade"],
                        "levelId": lvl,
                        "position": local_pl["position"],
                        "evidence": local_pl["evidence"],
                    })
                    for opt_k in ("markerIdentity", "markerKind", "markerSubKind", "scriptId", "envelopeKind", "questId", "anchorStoryKey", "chainKind", "sourcePath"):
                        if local_pl.get(opt_k):
                            step_row[opt_k] = local_pl[opt_k]
                    if local_pl.get("shape"):
                        step_row["shape"] = local_pl["shape"]
                    if local_pl.get("eventNames"):
                        step_row["eventNames"] = local_pl["eventNames"]
                    placed_step_total += 1
                elif other_pl is not None:
                    target_lvl = str(other_pl["levelId"])
                    step_row.update({
                        "placementTier": "cross_level",
                        "evidenceGrade": other_pl["evidenceGrade"],
                        "targetLevelId": target_lvl,
                        "targetLevelName": level_names.get(target_lvl, ""),
                        "mapHref": f"?map={target_lvl}&mission={mid}#map",
                        "position": None,
                        "evidence": f"Placed in {target_lvl} ({other_pl['placementTier']})",
                    })
                else:
                    sk_kind = str(entry.get("d") or "")
                    non_spatial_kind = (
                        "sns_hud"
                        if sk_kind == "sns"
                        else "quest_no_pin"
                        if qids
                        else "unplaced_narrative"
                    )
                    step_row.update({
                        "placementTier": "non_spatial",
                        "evidenceGrade": "unresolved",
                        "nonSpatialKind": non_spatial_kind,
                        "position": None,
                        "evidence": (
                            "SNS phone message (HUD-only, non-spatial)"
                            if non_spatial_kind == "sns_hud"
                            else "Quest-referenced Story without a spatial tracking pin"
                            if non_spatial_kind == "quest_no_pin"
                            else "No spatial carrier in decoded LevelScript, Registry, or Quest pins"
                        ),
                    })
                steps_out.append(step_row)
                step_total += 1

            # Group local spatial steps into ordered Spatial Stops (merging consecutive
            # steps on the same anchor/coordinate so multi-line arenas stay readable)
            stops: list[dict[str, Any]] = []

            def _anchor_group_key(s: dict[str, Any]) -> str:
                if s.get("markerIdentity"):
                    return f"marker:{s['markerIdentity']}"
                if s.get("scriptId"):
                    pos = s["position"]
                    return f"script:{s['scriptId']}:{round(float(pos['x']), 1)}:{round(float(pos['z']), 1)}"
                if s.get("questId"):
                    return f"quest:{s['questId']}"
                pos = s["position"]
                return f"pos:{round(float(pos['x']), 1)}:{round(float(pos['z']), 1)}"

            # Merge consecutive spatial steps with the same anchor key (or within 1.5m)
            for s in steps_out:
                if s["placementTier"] in {"cross_level", "non_spatial"} or not s.get("position"):
                    continue
                gkey = _anchor_group_key(s)
                if stops:
                    prev_stop = stops[-1]
                    dx = float(s["position"]["x"]) - float(prev_stop["position"]["x"])
                    dz = float(s["position"]["z"]) - float(prev_stop["position"]["z"])
                    if prev_stop["_groupKey"] == gkey or math.hypot(dx, dz) <= 1.5:
                        prev_stop["stories"].append(s)
                        s["stopId"] = prev_stop["id"]
                        if TIER_RANK[s["placementTier"]] < TIER_RANK[prev_stop["bestTier"]]:
                            prev_stop["bestTier"] = s["placementTier"]
                            prev_stop["evidenceGrade"] = s["evidenceGrade"]
                            prev_stop["position"] = s["position"]
                        if not prev_stop.get("shape") and s.get("shape"):
                            prev_stop["shape"] = s["shape"]
                        continue
                stop_idx = len(stops) + 1
                stop_id = f"flow_stop:{lvl}:{mid}:{stop_idx}"
                s["stopId"] = stop_id
                stops.append({
                    "id": stop_id,
                    "stopIndex": stop_idx,
                    "missionId": mid,
                    "levelId": lvl,
                    "position": s["position"],
                    "bestTier": s["placementTier"],
                    "evidenceGrade": s["evidenceGrade"],
                    "shape": s.get("shape"),
                    "stories": [s],
                    "portals": [],
                    "_groupKey": gkey,
                })

            for st in stops:
                st.pop("_groupKey", None)
                step_nums = [x["step"] for x in st["stories"]]
                st["stepStart"] = min(step_nums)
                st["stepEnd"] = max(step_nums)
                st["storyCount"] = len(st["stories"])
                first_story = st["stories"][0]
                st["label"] = (
                    f"#{st['stepStart']}"
                    if st["storyCount"] == 1
                    else f"#{st['stepStart']}–{st['stepEnd']} ({st['storyCount']})"
                )
                st["primaryKey"] = first_story["key"]
                st["primaryPreview"] = first_story["preview"] or first_story["title"]

            # Detect cross-level excursions between consecutive stops (or before first / after last)
            stop_by_id = {st["id"]: st for st in stops}
            cross_runs: list[dict[str, Any]] = []
            cur_run: dict[str, Any] | None = None
            last_local_stop_id = ""
            for s in steps_out:
                if s.get("stopId"):
                    if cur_run is not None:
                        cur_run["returnStopId"] = s["stopId"]
                        cross_runs.append(cur_run)
                        cur_run = None
                    last_local_stop_id = s["stopId"]
                elif s["placementTier"] == "cross_level":
                    tlvl = s["targetLevelId"]
                    if cur_run and cur_run["targetLevelId"] == tlvl:
                        cur_run["storyKeys"].append(s["key"])
                        cur_run["stepEnd"] = s["step"]
                    else:
                        if cur_run is not None:
                            cross_runs.append(cur_run)
                        cur_run = {
                            "fromStopId": last_local_stop_id,
                            "returnStopId": "",
                            "targetLevelId": tlvl,
                            "targetLevelName": s.get("targetLevelName") or "",
                            "mapHref": s["mapHref"],
                            "stepStart": s["step"],
                            "stepEnd": s["step"],
                            "storyKeys": [s["key"]],
                        }
            if cur_run is not None:
                cross_runs.append(cur_run)

            for run in cross_runs:
                host_stop = (
                    stop_by_id.get(run["fromStopId"])
                    or stop_by_id.get(run["returnStopId"])
                )
                if host_stop is not None:
                    host_stop["portals"].append({
                        "direction": "excursion"
                        if run["fromStopId"] and run["returnStopId"]
                        else ("exit" if run["fromStopId"] else "entry"),
                        "targetLevelId": run["targetLevelId"],
                        "targetLevelName": run["targetLevelName"],
                        "mapHref": run["mapHref"],
                        "stepStart": run["stepStart"],
                        "stepEnd": run["stepEnd"],
                        "storyCount": len(run["storyKeys"]),
                        "storyKeys": run["storyKeys"],
                    })

            # Build directed Stop-to-Stop flow edges
            flow_edges: list[dict[str, Any]] = []
            cross_bridge_pairs = {
                (r["fromStopId"], r["returnStopId"]): r
                for r in cross_runs
                if r["fromStopId"] and r["returnStopId"]
            }
            for idx_st in range(len(stops) - 1):
                st_a = stops[idx_st]
                st_b = stops[idx_st + 1]
                bridge = cross_bridge_pairs.get((st_a["id"], st_b["id"]))
                keys_a = {x["key"] for x in st_a["stories"]}
                keys_b = {x["key"] for x in st_b["stories"]}
                src_kind = model["hasSourcePath"](keys_a, keys_b)
                # Also treat authored quest succession as source-backed when stops sit on quests a -> b
                if not src_kind:
                    qa_set = {q for x in st_a["stories"] for q in (x.get("questIds") or [])}
                    qb_set = {q for x in st_b["stories"] for q in (x.get("questIds") or [])}
                    if any(qe["from"] in qa_set and qe["to"] in qb_set for qe in model["questEdges"]):
                        src_kind = "questPrev"

                evidence_kind = (
                    "cross_level_bridge"
                    if bridge
                    else ("source" if src_kind else "presentation_order")
                )
                edge_obj: dict[str, Any] = {
                    "fromStopId": st_a["id"],
                    "toStopId": st_b["id"],
                    "fromPosition": st_a["position"],
                    "toPosition": st_b["position"],
                    "evidence": evidence_kind,
                    "sourceKind": src_kind,
                }
                if bridge:
                    edge_obj["viaLevelId"] = bridge["targetLevelId"]
                    edge_obj["viaLevelName"] = bridge["targetLevelName"]
                    edge_obj["viaStoryCount"] = len(bridge["storyKeys"])
                flow_edges.append(edge_obj)

            # Directed Quest DAG edges for this level
            level_quest_edges: list[dict[str, Any]] = []
            for qe in model["questEdges"]:
                pts_a = [
                    p for p in (quest_nodes.get(qe["from"], {}).get("points") or [])
                    if p["levelId"] == lvl
                ]
                pts_b = [
                    p for p in (quest_nodes.get(qe["to"], {}).get("points") or [])
                    if p["levelId"] == lvl
                ]
                all_a = quest_nodes.get(qe["from"], {}).get("points") or []
                all_b = quest_nodes.get(qe["to"], {}).get("points") or []
                if pts_a and pts_b:
                    level_quest_edges.append({
                        "fromQuestId": qe["from"],
                        "toQuestId": qe["to"],
                        "fromPosition": pts_a[0]["position"],
                        "toPosition": pts_b[0]["position"],
                        "kind": qe["kind"],
                        "crossLevel": False,
                    })
                elif pts_a and all_b:
                    other_b = next((p for p in all_b if p["levelId"] != lvl), None)
                    if other_b:
                        level_quest_edges.append({
                            "fromQuestId": qe["from"],
                            "toQuestId": qe["to"],
                            "fromPosition": pts_a[0]["position"],
                            "toPosition": None,
                            "targetLevelId": other_b["levelId"],
                            "targetLevelName": level_names.get(other_b["levelId"], ""),
                            "mapHref": f"?map={other_b['levelId']}&mission={mid}#map",
                            "kind": qe["kind"],
                            "crossLevel": True,
                        })

            unused_out = [
                {
                    "key": uk,
                    "kind": str((entries_by_key.get(uk) or {}).get("d") or "cutscene"),
                    "title": str((entries_by_key.get(uk) or {}).get("title") or uk),
                    "preview": _clean_preview(str((entries_by_key.get(uk) or {}).get("p") or "")),
                    "convHref": f"/data/lang/{language}/conv/{uk}.json",
                    "storyHref": f"?lang={language}&story={uk}#story",
                }
                for uk in model["unusedKeys"]
            ]

            tier_counts = Counter(s["placementTier"] for s in steps_out)
            other_levels = [
                {
                    "levelId": tl,
                    "name": level_names.get(tl, ""),
                    "mapHref": f"?map={tl}&mission={mid}#map",
                }
                for tl in model["touchedLevels"]
                if tl != lvl
            ]

            if not steps_out and not level_quest_edges and not unused_out:
                continue

            missions_out[mid] = {
                "missionId": mid,
                "name": str((map_payload.get("missionDetails", {}).get(mid) or {}).get("name") or ""),
                "counts": {
                    "totalSteps": len(steps_out),
                    "placedSteps": sum(
                        1 for s in steps_out if s["placementTier"] in {"exact", "script_envelope", "quest_anchor", "chained_anchor"}
                    ),
                    "stopCount": len(stops),
                    "exact": tier_counts.get("exact", 0),
                    "scriptEnvelope": tier_counts.get("script_envelope", 0),
                    "questAnchor": tier_counts.get("quest_anchor", 0),
                    "chainedAnchor": tier_counts.get("chained_anchor", 0),
                    "crossLevel": tier_counts.get("cross_level", 0),
                    "nonSpatial": tier_counts.get("non_spatial", 0),
                    "unusedCandidates": len(unused_out),
                },
                "otherLevels": other_levels,
                "stops": stops,
                "flowEdges": flow_edges,
                "questEdges": level_quest_edges,
                "steps": steps_out,
                "unusedCandidates": unused_out,
            }

        shard_payload = {
            "schema": SCHEMA,
            "levelId": lvl,
            "missionCount": len(missions_out),
            "missions": missions_out,
        }
        (out_dir / f"{lvl}.json").write_text(
            json.dumps(shard_payload, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        existing_level_rows[lvl] = {
            "levelId": lvl,
            "path": f"{lvl}.json",
            "missionCount": len(missions_out),
            "placedStepCount": placed_step_total,
            "totalStepCount": step_total,
        }

    level_descriptors = [
        existing_level_rows[k] for k in sorted(existing_level_rows.keys())
    ]
    index_payload = {
        "schema": SCHEMA,
        "language": language,
        "boundary": BOUNDARY,
        "storyPublicationStatus": "available" if story_available else "unavailable",
        "frontierStatus": frontier_status,
        "datasets": dataset_audits,
        "levelCount": len(level_descriptors),
        "placedStepCount": sum(int(r.get("placedStepCount") or 0) for r in level_descriptors),
        "totalStepCount": sum(int(r.get("totalStepCount") or 0) for r in level_descriptors),
        "missionLevels": mission_levels_index,
        "levels": level_descriptors,
    }
    (out_dir / "index.json").write_text(
        json.dumps(index_payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return index_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map-root", type=Path, default=REPO_ROOT / "webui/data/map_recovery")
    parser.add_argument("--lang-root", type=Path, default=REPO_ROOT / "webui/data/lang/CN")
    parser.add_argument("--data-root", type=Path, default=REPO_ROOT / "webui/data/data_inspector")
    parser.add_argument(
        "--frontier",
        type=Path,
        default=REPO_ROOT / "webui/data/_build/story/recovery/native_receiver_activation_frontier.json",
    )
    parser.add_argument("--story-order", type=Path, default=REPO_ROOT / "webui/overrides/story_order.json")
    parser.add_argument("--export-root", type=Path, default=EXPORT_LAYOUT.root)
    parser.add_argument("--game-root", type=Path, default=None)
    parser.add_argument("--language", default="CN")
    parser.add_argument("--level", action="append", default=[], help="build only these level ids")
    args = parser.parse_args(argv)
    summary = build(
        map_root=args.map_root,
        lang_root=args.lang_root,
        data_root=args.data_root,
        frontier_path=args.frontier,
        story_order_path=args.story_order,
        export_root=args.export_root,
        game_root=args.game_root,
        language=args.language.upper(),
        levels=set(args.level) if args.level else None,
    )
    print(
        f"map story flow: {summary['levelCount']} levels, "
        f"{summary['placedStepCount']} placed story steps"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
