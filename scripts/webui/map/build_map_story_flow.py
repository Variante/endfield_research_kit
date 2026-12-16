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
from scripts.game_data.dialog_tree import DialogTreeError, decode_dialog_tree, dialog_stage
from scripts.game_data.levelscript_union_tags import contract_native_inputs
from scripts.game_data.unity_store import UnityObjectStore
from scripts.repo_paths import REPO_ROOT
from scripts.webui.data_inspector.contract import json_safe
from scripts.webui.map.mission_conditions import do_compare_int, eval_condition_node, preview_mission_state
from scripts.webui.data_inspector.publication import load_dataset
from scripts.webui.map.radio_triggers import index_radio_triggers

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
    "env",
    "misc",
    "prts",
    "responsive",
})
SOURCE_EDGE_KINDS = frozenset({
    "levelscriptChain",
    "levelscriptFileOrder",
    "levelscriptCrossFileOrder",
    "questSequence",
    "dialogFinish",
    "dialogTree",
    "questPrev",
    "timeline",
    "attachedTo",
})
CHAIN_PROPAGATION_EDGE_KINDS = frozenset({
    "dialogTree",
    "authoredMenu",
    "levelscriptChain",
    "levelscriptFileOrder",
    "questSequence",
    "dialogFinish",
    "questPrev",
    "timeline",
    "attachedTo",
})
_QUEST_ID_TOKEN_RE = re.compile(r"\b([a-z0-9_]+_q#[a-zA-Z0-9_]+)\b")
_STORY_SEQ_RE = re.compile(
    r"^(?:misc_)?(?P<fam>dlg|radio|cutscene|remotecomm|black|sns|env|text|prts)_[a-z0-9]+_(?:New)?(?P<num>\d+)(?:d(?P<dec>\d+))?$",
    re.IGNORECASE,
)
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
    if abs(float(x)) < 1e-4 and abs(float(z)) < 1e-4 and (y_val is None or abs(y_val) < 1e-4):
        return None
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


_GENERIC_SCENE_TAGS = frozenset({
    "indie", "map01", "map02", "base01", "dung01", "dung02", "序章", "第一章", "第二章",
})


def _index_cinematic_text_assets(export_root: Path) -> dict[str, dict[str, Any]]:
    """Read authored ``cutsceneDebugCamDatas``, ``tagGroup.tags``, and ``audioEvents`` from Unity TextAssets."""
    tdir = export_root / "game/Unity/TextAsset"
    out: dict[str, dict[str, Any]] = {}
    if not tdir.is_dir():
        return out
    pid_re = re.compile(r"^(.*)_p[0-9A-Fa-f]{16}\.txt$")
    for pat in ("cutscene_*.txt", "m_cutscene_*.txt", "f_cutscene_*.txt", "levelseq_*.txt"):
        for path in sorted(tdir.glob(pat)):
            try:
                raw = path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            if "cutsceneDebugCamDatas" not in raw and "tagGroup" not in raw:
                continue
            try:
                doc = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if not isinstance(doc, dict):
                continue
            m = pid_re.match(path.name)
            key = str(doc.get("cutsceneName") or (m.group(1) if m else path.stem)).strip()
            if not key:
                continue
            raw_tags = [
                str(t).strip()
                for t in ((doc.get("tagGroup") or {}).get("tags") or [])
                if isinstance(t, str) and str(t).strip()
            ]
            label_tags = [
                t for t in raw_tags
                if t.lower() not in _GENERIC_SCENE_TAGS
                and not re.match(r"^(?:dg|lv|sdg|rdg|cdg)\d+$", t, flags=re.IGNORECASE)
            ]
            cams_raw = doc.get("cutsceneDebugCamDatas") or []
            shots: list[dict[str, Any]] = []
            for c_node in cams_raw:
                if not isinstance(c_node, dict):
                    continue
                pos = c_node.get("pos") or {}
                rot = c_node.get("rot") or {}
                px, py, pz = pos.get("x"), pos.get("y"), pos.get("z")
                qx, qy, qz, qw = rot.get("x"), rot.get("y"), rot.get("z"), rot.get("w")
                if not all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in (px, py, pz, qx, qy, qz, qw)):
                    continue
                qx_f, qy_f, qz_f, qw_f = float(qx), float(qy), float(qz), float(qw)
                q_nrm = math.sqrt(qx_f * qx_f + qy_f * qy_f + qz_f * qz_f + qw_f * qw_f)
                if q_nrm > 1e-6:
                    qx_f, qy_f, qz_f, qw_f = qx_f / q_nrm, qy_f / q_nrm, qz_f / q_nrm, qw_f / q_nrm
                # Unity forward R(q) * (0, 0, 1); viewer X is negated (-fx_u, fy_u, fz_u)
                fx_u = 2.0 * (qx_f * qz_f + qw_f * qy_f)
                fy_u = 2.0 * (qy_f * qz_f - qw_f * qx_f)
                fz_u = 1.0 - 2.0 * (qx_f * qx_f + qy_f * qy_f)
                horiz = max(1e-5, math.hypot(-fx_u, fz_u))
                yaw = math.atan2(-fx_u, -fz_u)
                pitch = max(-1.45, min(1.45, math.atan2(fy_u, horiz)))
                fov = float(c_node.get("fov") or 45.0)
                shot_row: dict[str, Any] = {
                    "pos": [round(float(px), 3), round(float(py), 3), round(float(pz), 3)],
                    "yaw": round(yaw, 4),
                    "pitch": round(pitch, 4),
                    "quat": [round(qx_f, 5), round(qy_f, 5), round(qz_f, 5), round(qw_f, 5)],
                    "fov": round(fov, 1),
                    "seqId": key,
                    "label": " · ".join(label_tags) if label_tags else key,
                }
                if c_node.get("name"):
                    shot_row["name"] = str(c_node["name"])
                shots.append(shot_row)
            cam_info: dict[str, Any] | None = dict(shots[0]) if shots else None
            if cam_info is not None and len(shots) > 1:
                cam_info["shots"] = shots
            audio_evs = [str(a) for a in (doc.get("audioEvents") or []) if isinstance(a, str) and a]
            if cam_info or label_tags or audio_evs:
                entry_payload = {
                    "id": key,
                    "tags": label_tags,
                    "audioEvents": audio_evs[:4],
                    "cam": cam_info,
                }
                alias_keys = [key.casefold()]
                stripped = re.sub(r"^[mf]_(?=cutscene_)", "", key, flags=re.IGNORECASE).casefold()
                if stripped not in alias_keys:
                    alias_keys.append(stripped)
                for ak in alias_keys:
                    prev = out.get(ak)
                    if prev is None or (cam_info and not prev.get("cam")) or (label_tags and not prev.get("tags")):
                        out[ak] = entry_payload
    return out


def _mp_const(val: Any) -> Any:
    if isinstance(val, dict):
        if val.get("idRef", -1) != -1 or val.get("paramSource", 0) not in (0, -1):
            return None
        return val.get("value")
    return val


def _extract_script_decor_and_cinematics(
    data_map: dict[str, Any],
    action_list: list[dict[str, Any]],
    canonical_key=None,
) -> dict[str, Any]:
    """Trace ``OnScriptActive`` quest-gated decoration rules, per-chain event decoration toggles, and ``levelSeqId`` refs."""
    header_list = data_map.get("headerList") or []
    getter_list = data_map.get("getterList") or []

    header_ids: set[int] = set()
    for h in header_list:
        if isinstance(h, dict):
            hid = (h.get("fields") or {}).get("ID")
            if isinstance(hid, int) and not isinstance(hid, bool):
                header_ids.add(hid)

    actions_by_id: dict[int, dict[str, Any]] = {}
    level_seq_ids: list[str] = []
    for act in action_list:
        if not isinstance(act, dict):
            continue
        af = act.get("fields") or ((act.get("value") or {}).get("fields") if isinstance(act.get("value"), dict) else None) or {}
        if not isinstance(af, dict):
            continue
        aid = af.get("ID")
        if isinstance(aid, int) and not isinstance(aid, bool) and aid not in header_ids:
            actions_by_id[aid] = act
        wname = str(act.get("wrapperName") or act.get("typeName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
        if "LevelSequence" in wname and not wname.startswith(("Stop", "Unload", "Cancel")):
            seq_raw = _mp_const(af.get("levelSeqId"))
            if isinstance(seq_raw, str) and seq_raw.strip() and seq_raw.strip() not in level_seq_ids:
                level_seq_ids.append(seq_raw.strip())

    getters_by_id: dict[int, dict[str, Any]] = {}
    for g in getter_list:
        if not isinstance(g, dict):
            continue
        gf = g.get("fields") or {}
        gid = gf.get("ID")
        if isinstance(gid, int) and not isinstance(gid, bool):
            getters_by_id[gid] = g

    def build_ref_guard(field_obj: Any, depth: int = 0) -> dict[str, Any]:
        if depth > 12:
            return {"op": "unknown"}
        if isinstance(field_obj, bool):
            return {"op": "const", "val": field_obj}
        if not isinstance(field_obj, dict):
            return {"op": "unknown"}
        id_ref = field_obj.get("idRef", -1)
        p_src = field_obj.get("paramSource", 0)
        if isinstance(id_ref, int) and id_ref >= 0 and id_ref in getters_by_id:
            return build_getter_guard(id_ref, depth + 1)
        if p_src == 300 and isinstance(field_obj.get("path"), str):
            return {"op": "prop", "name": field_obj["path"], "want": True}
        if p_src == 0 and isinstance(field_obj.get("value"), bool):
            return {"op": "const", "val": bool(field_obj["value"])}
        return {"op": "unknown"}

    def build_getter_guard(gid: int, depth: int = 0) -> dict[str, Any]:
        if depth > 12 or gid not in getters_by_id:
            return {"op": "unknown"}
        g = getters_by_id[gid]
        gw = str(g.get("wrapperName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
        gf = g.get("fields") or {}
        if gw.endswith(("CheckMissionOrQuestIsProcessing", "CheckMissionOrQuestIsComplete")):
            is_q = bool(_mp_const(gf.get("isQuest")))
            target_id = str(_mp_const(gf.get("missionId")) or "").strip()
            if not target_id:
                return {"op": "unknown"}
            want_state = 2 if gw.endswith("IsProcessing") else 3
            return {"op": "q_cmp" if is_q else "m_cmp", "id": target_id, "cmp": 0, "val": want_state}
        if gw.endswith(("CompareQuestState", "CompareMissionState")):
            cmp_op = _mp_const(gf.get("comparer"))
            val_b = _mp_const(gf.get("valueB"))
            va_obj = gf.get("valueA")
            va_ref = va_obj.get("idRef", -1) if isinstance(va_obj, dict) else -1
            src_g = getters_by_id.get(va_ref) if isinstance(va_ref, int) else None
            if src_g and isinstance(cmp_op, int) and isinstance(val_b, int):
                sf = src_g.get("fields") or {}
                sw = str(src_g.get("wrapperName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
                if sw.endswith("GetQuestState"):
                    qid = str(_mp_const(sf.get("questId")) or "").strip()
                    if qid:
                        return {"op": "q_cmp", "id": qid, "cmp": int(cmp_op), "val": int(val_b)}
                elif sw.endswith("GetMissionState"):
                    mid = str(_mp_const(sf.get("missionId")) or "").strip()
                    if mid:
                        return {"op": "m_cmp", "id": mid, "cmp": int(cmp_op), "val": int(val_b)}
            return {"op": "unknown"}
        if gw.endswith("BoolGetterInvert"):
            return {"op": "not", "sub": build_ref_guard(gf.get("value"), depth + 1)}
        if gw.endswith(("BoolGetterOr", "BoolGetterAnd")):
            comb = "or" if gw.endswith("Or") else "and"
            sa = build_ref_guard(gf.get("valueA"), depth + 1)
            sb = build_ref_guard(gf.get("valueB"), depth + 1)
            return {"op": comb, "subs": [sa, sb]}
        if gw.endswith(("BoolGetterMultOr", "BoolGetterMultAnd")):
            comb = "or" if gw.endswith("Or") else "and"
            lst = gf.get("list") or []
            return {"op": comb, "subs": [build_ref_guard(item, depth + 1) for item in lst]}
        if gw.endswith("GetterBool"):
            return build_ref_guard(gf.get("value"), depth + 1)
        if gw.endswith("BooleanCompare"):
            cmp_op = _mp_const(gf.get("comparer"))
            va = gf.get("valueA")
            vb = _mp_const(gf.get("valueB"))
            if isinstance(va, dict) and va.get("paramSource") == 300 and isinstance(va.get("path"), str) and isinstance(vb, bool) and cmp_op in (0, 1):
                want = vb if cmp_op == 0 else (not vb)
                return {"op": "prop", "name": va["path"], "want": want}
        return {"op": "unknown"}

    def guard_kind(node: dict[str, Any]) -> str:
        """Classify guard as ``'const'``, ``'quest'``, ``'prop_done'``, ``'prop_init'``, or ``'unknown'``."""
        op = node.get("op")
        if op == "const":
            return "const"
        if op in ("q_cmp", "m_cmp"):
            return "quest"
        if op == "prop":
            return "prop_done" if node.get("want") is True else "prop_init"
        if op == "not":
            sk = guard_kind(node.get("sub") or {})
            if sk == "prop_done":
                return "prop_init"
            if sk == "prop_init":
                return "prop_done"
            return sk
        if op in ("and", "or"):
            sub_kinds = [guard_kind(s) for s in (node.get("subs") or [])]
            non_const = [k for k in sub_kinds if k != "const"]
            if not non_const:
                return "const"
            if all(k == "quest" for k in non_const):
                return "quest"
            if all(k == "prop_done" for k in non_const):
                return "prop_done"
            if all(k == "prop_init" for k in non_const):
                return "prop_init"
            return "unknown"
        return "unknown"

    quest_decor_rules: list[dict[str, Any]] = []
    event_decor_map: dict[str, bool] = {}
    story_chain_decor: dict[str, dict[str, bool]] = defaultdict(dict)
    story_chain_seqs: dict[str, list[str]] = defaultdict(list)
    unclaimed_decor: dict[str, bool] = {}
    unclaimed_seqs: list[str] = []
    init_pre_seqs: list[str] = []

    def walk_chain(start_id: Any, guards: list[dict[str, Any]], mode: str) -> tuple[dict[str, bool], list[str], list[str]]:
        c_decor: dict[str, bool] = {}
        c_seqs: list[str] = []
        c_stories: list[str] = []
        stack: list[tuple[int, list[dict[str, Any]]]] = []
        if isinstance(start_id, int) and not isinstance(start_id, bool) and start_id in actions_by_id:
            stack.append((start_id, guards))
        visited: set[tuple[int, int]] = set()
        steps = 0
        while stack and steps < 256:
            aid, cur_guards = stack.pop()
            sig = (aid, len(cur_guards))
            if sig in visited or aid not in actions_by_id:
                continue
            visited.add(sig)
            steps += 1
            act = actions_by_id[aid]
            aw = str(act.get("wrapperName") or act.get("typeName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
            af = act.get("fields") or ((act.get("value") or {}).get("fields") if isinstance(act.get("value"), dict) else None) or {}
            nxt = af.get("nextID")

            if "LevelSequence" in aw and not aw.startswith(("Stop", "Unload", "Cancel")):
                seq_raw = _mp_const(af.get("levelSeqId"))
                if isinstance(seq_raw, str) and seq_raw.strip():
                    s_clean = seq_raw.strip()
                    if s_clean not in c_seqs:
                        c_seqs.append(s_clean)
                    if mode == "active" and "LoadLevelSequence" in aw:
                        comb_g = {"op": "and", "subs": cur_guards} if cur_guards else {"op": "const", "val": True}
                        if guard_kind(comb_g) in ("prop_init", "const") and s_clean not in init_pre_seqs:
                            init_pre_seqs.append(s_clean)

            if canonical_key is not None and not any(tok in aw for tok in NON_PLAYBACK_WRAPPER_TOKENS):
                for fname in STORY_ID_FIELDS:
                    fval = af.get(fname)
                    if isinstance(fval, str):
                        raw_val = fval
                    elif isinstance(fval, dict) and fval.get("idRef", -1) == -1 and fval.get("paramSource", 0) == 0:
                        raw_val = fval.get("value")
                    else:
                        continue
                    if not isinstance(raw_val, str) or not raw_val.strip():
                        continue
                    cands = [raw_val.strip()]
                    if fname in {"readingPopId", "popUpId"} and not raw_val.startswith("text_"):
                        cands.append(f"text_{raw_val.strip()}")
                    for cand in cands:
                        resolved = canonical_key(cand)
                        if resolved and resolved not in c_stories:
                            c_stories.append(resolved)
                            break

            if aw.endswith(("ShowSceneDecorationNew", "ShowSceneDecorationWithHandle", "ForceShowDecorationWithHandle")):
                uid_raw = _mp_const(af.get("targetDynamicEntity"))
                vis_raw = _mp_const(af.get("visible"))
                if uid_raw is not None and isinstance(vis_raw, bool):
                    uid_str = str(uid_raw)
                    if mode == "active":
                        comb_guard = {"op": "and", "subs": cur_guards} if cur_guards else {"op": "const", "val": True}
                        gk = guard_kind(comb_guard)
                        if gk in ("quest", "const"):
                            quest_decor_rules.append({
                                "uid": uid_str,
                                "visible": vis_raw,
                                "guard": comb_guard,
                                "guardKind": gk,
                            })
                        elif gk == "prop_done":
                            event_decor_map[uid_str] = vis_raw
                            c_decor[uid_str] = vis_raw
                    else:
                        comb_guard = {"op": "and", "subs": cur_guards} if cur_guards else {"op": "const", "val": True}
                        if guard_kind(comb_guard) != "prop_init":
                            event_decor_map[uid_str] = vis_raw
                            c_decor[uid_str] = vis_raw

            if aw.endswith("Split"):
                if isinstance(nxt, int) and nxt in actions_by_id:
                    stack.append((nxt, cur_guards))
                for bid in reversed(af.get("idList") or []):
                    if isinstance(bid, int) and not isinstance(bid, bool) and bid in actions_by_id:
                        stack.append((bid, cur_guards))
                continue
            if aw.endswith("IfElseAction"):
                c_guard = build_ref_guard(af.get("condition"))
                t_id = af.get("onTrueID")
                f_id = af.get("onFalseID")
                if isinstance(nxt, int) and nxt in actions_by_id:
                    stack.append((nxt, cur_guards))
                if isinstance(f_id, int) and f_id in actions_by_id:
                    stack.append((f_id, [*cur_guards, {"op": "not", "sub": c_guard}]))
                if isinstance(t_id, int) and t_id in actions_by_id:
                    stack.append((t_id, [*cur_guards, c_guard]))
                continue
            if aw.endswith("CheckBoolIfTrue"):
                c_guard = build_ref_guard(af.get("value"))
                if isinstance(nxt, int) and nxt in actions_by_id:
                    stack.append((nxt, [*cur_guards, c_guard]))
                continue
            if aw.endswith("CheckBoolIfFalse"):
                c_guard = {"op": "not", "sub": build_ref_guard(af.get("value"))}
                if isinstance(nxt, int) and nxt in actions_by_id:
                    stack.append((nxt, [*cur_guards, c_guard]))
                continue
            if isinstance(nxt, int) and nxt in actions_by_id:
                stack.append((nxt, cur_guards))
        return c_decor, c_seqs, c_stories

    for hdr in header_list:
        if not isinstance(hdr, dict):
            continue
        hw = str(hdr.get("wrapperName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
        hf = hdr.get("fields") or {}
        nxt = hf.get("nextID")
        val_guard = build_ref_guard(hf.get("validate"))
        init_guards = [] if (val_guard.get("op") == "const" and val_guard.get("val") is True) else [val_guard]
        if hw.endswith("ScriptEvent_OnScriptActive"):
            c_decor, c_seqs, c_stories = walk_chain(nxt, init_guards, "active")
        elif hw.endswith("LevelEvent_OnQuestStateChanged"):
            fqid = str(_mp_const(hf.get("filtedQuestId")) or "").strip()
            fst = _mp_const(hf.get("filtedNewState"))
            if hf.get("filterMode") and fqid and isinstance(fst, int):
                q_guard = {"op": "q_cmp", "id": fqid, "cmp": 0, "val": int(fst)}
                c_decor, c_seqs, c_stories = walk_chain(nxt, [*init_guards, q_guard], "active")
            else:
                c_decor, c_seqs, c_stories = walk_chain(nxt, init_guards, "event")
        else:
            c_decor, c_seqs, c_stories = walk_chain(nxt, init_guards, "event")

        if c_stories:
            for sk_item in c_stories:
                story_chain_decor[sk_item].update(c_decor)
                seq_list = story_chain_seqs[sk_item]
                for sq in c_seqs:
                    if sq not in seq_list:
                        seq_list.append(sq)
        else:
            unclaimed_decor.update(c_decor)
            for sq in c_seqs:
                if sq not in unclaimed_seqs:
                    unclaimed_seqs.append(sq)

    if not header_list:
        unclaimed_seqs = list(level_seq_ids)

    event_decor_effects = [{"uid": k, "visible": v} for k, v in event_decor_map.items()]
    story_chain_effects = {
        sk_item: {
            "decor": [{"uid": k, "visible": v} for k, v in story_chain_decor.get(sk_item, {}).items()],
            "seqs": list(story_chain_seqs.get(sk_item, [])),
        }
        for sk_item in set(story_chain_decor) | set(story_chain_seqs)
    }
    return {
        "questDecorRules": quest_decor_rules,
        "eventDecorEffects": event_decor_effects,
        "levelSeqIds": level_seq_ids,
        "storyChainEffects": story_chain_effects,
        "unclaimedDecorEffects": [{"uid": k, "visible": v} for k, v in unclaimed_decor.items()],
        "unclaimedSeqIds": unclaimed_seqs,
        "initPreSeqIds": init_pre_seqs if event_decor_effects else [],
    }


def _collect_guard_ids(guard: dict[str, Any], out_quests: set[str], out_missions: set[str]) -> None:
    op = guard.get("op")
    if op == "q_cmp" and guard.get("id"):
        out_quests.add(str(guard["id"]))
    elif op == "m_cmp" and guard.get("id"):
        out_missions.add(str(guard["id"]))
    elif op == "not":
        _collect_guard_ids(guard.get("sub") or {}, out_quests, out_missions)
    elif op in ("and", "or"):
        for sub in guard.get("subs") or []:
            _collect_guard_ids(sub, out_quests, out_missions)


def _eval_decor_guard(guard: dict[str, Any], quest_state_fn, mission_state_fn) -> bool:
    op = guard.get("op")
    if op == "const":
        return bool(guard.get("val"))
    if op == "q_cmp":
        return do_compare_int(quest_state_fn(str(guard.get("id") or "")), int(guard.get("cmp") or 0), int(guard.get("val") or 0))
    if op == "m_cmp":
        return do_compare_int(mission_state_fn(str(guard.get("id") or "")), int(guard.get("cmp") or 0), int(guard.get("val") or 0))
    if op == "not":
        return not _eval_decor_guard(guard.get("sub") or {}, quest_state_fn, mission_state_fn)
    if op == "and":
        subs = guard.get("subs") or []
        return all(_eval_decor_guard(s, quest_state_fn, mission_state_fn) for s in subs) if subs else True
    if op == "or":
        subs = guard.get("subs") or []
        return any(_eval_decor_guard(s, quest_state_fn, mission_state_fn) for s in subs) if subs else False
    return False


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
        for ent in (((fields.get("interactives") or {}).get("value") or {}).get("rows") or (fields.get("interactives") or {}).get("values") or []):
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

        data_map = (fields.get("actionMap") or {}).get("dataMap") or {}
        action_list = (
            data_map.get("actionList")
            or [
                (r.get("value") or {})
                for r in ((fields.get("actionMap") or {}).get("rows") or [])
                if isinstance(r, dict)
            ]
        )
        decor_graph = _extract_script_decor_and_cinematics(data_map, action_list, canonical_key)
        decor_show = 0
        decor_hide = 0
        entity_vis_toggles = 0
        env_enables: list[dict[str, Any]] = []
        state_overrides: list[dict[str, Any]] = []
        npc_teleports: list[str] = []

        for action in action_list:
            if not isinstance(action, dict):
                continue
            wrapper = str(action.get("wrapperName") or action.get("typeName") or "")
            short_wrapper = wrapper.rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
            afields = action.get("fields") or ((action.get("value") or {}).get("fields") if isinstance(action.get("value"), dict) else None) or {}
            if isinstance(afields, dict):
                if short_wrapper.endswith(("ShowSceneDecorationNew", "ShowSceneDecorationWithHandle", "ForceShowDecorationWithHandle")):
                    vis_obj = afields.get("visible")
                    vis_val = vis_obj.get("value") if isinstance(vis_obj, dict) else vis_obj
                    if vis_val is False:
                        decor_hide += 1
                    else:
                        decor_show += 1
                elif short_wrapper.endswith("SetOverrideSceneState"):
                    st_obj = afields.get("targetSceneState")
                    en_obj = afields.get("targetEnable")
                    st_val = st_obj.get("value") if isinstance(st_obj, dict) else st_obj
                    en_val = en_obj.get("value") if isinstance(en_obj, dict) else en_obj
                    if isinstance(st_val, str) and st_val.strip():
                        state_overrides.append({"stateName": st_val.strip(), "enable": bool(en_val)})
                elif short_wrapper.endswith("EnvironmentEnable"):
                    en_obj = afields.get("enable")
                    en_val = en_obj.get("value") if isinstance(en_obj, dict) else en_obj
                    env_enables.append({"enable": bool(en_val)})
                elif short_wrapper.endswith(("TeleportNpcProxy", "TeleportGameplayNpc")):
                    npc_obj = afields.get("npcProxyId") or afields.get("npcId")
                    npc_val = npc_obj.get("value") if isinstance(npc_obj, dict) else npc_obj
                    if isinstance(npc_val, str) and npc_val.strip() and npc_val.strip() not in npc_teleports:
                        npc_teleports.append(npc_val.strip())
                elif short_wrapper.endswith((
                    "SetEntitiesVisibility",
                    "PlayDialogAndHideSceneObjectAction",
                    "StartCutsceneAndHideSceneObjectAction",
                    "StartCutsceneAndControlSceneObjectAction",
                    "PlayLevelSequenceAndControlSceneObjectsAction",
                )):
                    entity_vis_toggles += 1

            if any(tok in short_wrapper for tok in NON_PLAYBACK_WRAPPER_TOKENS):
                continue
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

        mutations: list[dict[str, Any]] = []
        for ov in state_overrides:
            mutations.append({"kind": "override_scene_state", "stateName": ov["stateName"], "enable": ov["enable"]})
        if decor_show or decor_hide:
            mutations.append({"kind": "scene_decoration", "showCount": decor_show, "hideCount": decor_hide})
        if env_enables:
            mutations.append({"kind": "environment_volume", "count": len(env_enables), "enable": env_enables[-1]["enable"]})
        if entity_vis_toggles:
            mutations.append({"kind": "scene_objects", "count": entity_vis_toggles})
        if npc_teleports:
            mutations.append({"kind": "npc_reposition", "npcs": npc_teleports[:6], "count": len(npc_teleports)})

        risk_wids = sorted(set(risk_entities.get((level_id, script_id), [])))
        raw_fields_json = json.dumps(fields, ensure_ascii=False) if fields else ""
        script_quest_ids = sorted(set(_QUEST_ID_TOKEN_RE.findall(raw_fields_json))) if "_q#" in raw_fields_json else []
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
            "sceneMutations": mutations,
            "questIds": script_quest_ids,
            "questDecorRules": decor_graph["questDecorRules"],
            "eventDecorEffects": decor_graph["eventDecorEffects"],
            "levelSeqIds": decor_graph["levelSeqIds"],
            "storyChainEffects": decor_graph["storyChainEffects"],
            "unclaimedDecorEffects": decor_graph["unclaimedDecorEffects"],
            "unclaimedSeqIds": decor_graph["unclaimedSeqIds"],
            "initPreSeqIds": decor_graph["initPreSeqIds"],
        }
    return envelopes, playback_by_story


def _load_level_scene_state_specs(export_root: Path, level_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Resolve authored ``MapConfig`` ``sceneStates`` and ``sceneStateConditions`` per gameplay level."""
    from scripts.webui.map.map_recovery_sources import authored_streaming_scene

    mc_dir = export_root / "game/Json/MapConfig"
    lvl_cfg_dir = export_root / "game/Json/LevelConfig"
    raw_mc: dict[str, dict[str, Any]] = {}
    if mc_dir.is_dir():
        for p in sorted(mc_dir.glob("*.json")):
            doc = _read_json(p)
            if isinstance(doc, dict) and doc.get("sceneStates"):
                raw_mc[p.stem.casefold()] = doc

    specs: dict[str, dict[str, Any]] = {}
    for lid in level_ids:
        auth = authored_streaming_scene(lid, level_config_root=lvl_cfg_dir) if lvl_cfg_dir.is_dir() else None
        scene_id = auth["sceneId"] if auth else lid
        doc = raw_mc.get(lid.casefold()) or raw_mc.get(scene_id.casefold())
        if not doc:
            continue
        raw_states = doc.get("sceneStates") or {}
        if not isinstance(raw_states, dict) or not raw_states:
            continue
        states = {
            str(k): int(v)
            for k, v in raw_states.items()
            if isinstance(k, str) and k and isinstance(v, int) and not isinstance(v, bool) and v >= 0
        }
        conds = [
            {"stateName": str(r.get("stateName") or ""), "condition": r.get("condition")}
            for r in (doc.get("sceneStateConditions") or [])
            if isinstance(r, dict) and r.get("stateName") in states and isinstance(r.get("condition"), dict)
        ]
        # Default 0-valued MapVars/GlobalVars when a pair of conditions explicitly tests 0 vs 1
        default_map_vars: dict[str, int] = {}
        default_global_vars: dict[str, int] = {}
        for crow in conds:
            c = crow["condition"]
            ct = str(c.get("$type") or "").split(",", 1)[0].rsplit(".", 1)[-1]
            if ct == "SimpleConditionCheckMapVar" and int(c.get("compareOperator") or 0) == 0 and int(c.get("compareTarget") or -1) == 0:
                default_map_vars[str(c.get("mapVarName") or "")] = 0
            elif ct == "SimpleConditionCheckGlobalVar" and int(c.get("compareOperator") or 0) == 0 and int(c.get("compareTarget") or -1) == 0:
                default_global_vars[str(c.get("globalVarName") or "")] = 0
        specs[lid] = {
            "sceneId": scene_id,
            "mapConfigId": str(doc.get("mapIdStr") or lid),
            "states": states,
            "conditions": conds,
            "defaultMapVars": default_map_vars,
            "defaultGlobalVars": default_global_vars,
        }
    return specs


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


def _local_wireframe_shape(shape: dict[str, Any] | None) -> dict[str, Any] | None:
    """Keep 3D/2D wireframe shapes only for genuine local trigger volumes (<= 35 m), never 125-200 m streaming spheres."""
    if not isinstance(shape, dict):
        return None
    st = shape.get("type")
    if st == "sphere":
        rad = float(shape.get("radius") or 0.0)
        return shape if 0.0 < rad <= 35.0 else None
    if st == "box":
        sz = shape.get("size") or {}
        sx = float(sz.get("x") or 0.0)
        szz = float(sz.get("z") or 0.0)
        return shape if (0.0 < sx <= 70.0 and 0.0 < szz <= 70.0) else None
    return shape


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
                    "shape": _local_wireframe_shape(shapes[0]),
                    "envelopeKind": "triggerVolume",
                    "sourcePath": env["sourcePath"],
                }
        if env["startShapes"]:
            shapes = env["startShapes"]
            pos = _centroid([s["position"] for s in shapes])
            if pos:
                return {
                    "position": pos,
                    "shape": _local_wireframe_shape(shapes[0]),
                    "envelopeKind": "startShape",
                    "sourcePath": env["sourcePath"],
                }
        # Prefer actual gameplay triggerVolumes, risk entities, and registry script slots
        # BEFORE falling back to 125-200 m `activeShape` streaming wake-up spheres!
        tv_map = env.get("triggerVolumes") or {}
        if len(tv_map) == 1:
            only_shapes = next(iter(tv_map.values()))
            pos = _centroid([s["position"] for s in only_shapes])
            if pos:
                return {
                    "position": pos,
                    "shape": _local_wireframe_shape(only_shapes[0]),
                    "envelopeKind": "triggerVolume",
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
        if len(tv_map) > 1:
            all_tv_shapes = [s for sh_list in tv_map.values() for s in sh_list]
            all_tv_pos = [s["position"] for s in all_tv_shapes if s.get("position")]
            pos = _centroid(all_tv_pos)
            if pos:
                cx, cz = float(pos["x"]), float(pos["z"])
                env_rad = max(
                    (
                        math.hypot(float(s["position"]["x"]) - cx, float(s["position"]["z"]) - cz)
                        + float(s.get("radius") or 12.0)
                        for s in all_tv_shapes
                        if s.get("position")
                    ),
                    default=25.0,
                )
                return {
                    "position": pos,
                    "shape": None,
                    "envelopeKind": "triggerVolumeGroup",
                    "envelopeRadius": round(env_rad, 2),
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
    if env and env["activeShapes"]:
        shapes = env["activeShapes"]
        pos = _centroid([s["position"] for s in shapes])
        if pos:
            cx, cz = float(pos["x"]), float(pos["z"])
            env_rad = max(
                (
                    math.hypot(float(s["position"]["x"]) - cx, float(s["position"]["z"]) - cz)
                    + (
                        float(s.get("radius") or 0.0)
                        if s.get("type") == "sphere"
                        else 0.5 * math.hypot(
                            float((s.get("size") or {}).get("x") or 40.0),
                            float((s.get("size") or {}).get("z") or 40.0),
                        )
                    )
                    for s in shapes
                    if s.get("position")
                ),
                default=150.0,
            )
            return {
                "position": pos,
                "shape": None,
                "envelopeKind": "activeShape",
                "envelopeRadius": round(env_rad, 2),
                "sourcePath": env["sourcePath"],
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

    # Manual override order / possiblyUnused in story_order.json are intentionally
    # not trusted: ordering and inclusion come strictly from game-data evidence.
    reviewed_anchors = _read_json(story_order_path.with_name("map_story_anchors.json"), {}) or {}

    # Load optional story_source_links.json (MissionRuntimeAsset / LevelScript owner links)
    source_links_path = lang_root.parent.parent / "_build/story/story_source_links.json"
    raw_source_links = (_read_json(source_links_path, {}) or {}).get("links") or {}
    source_links_by_story: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if isinstance(raw_source_links, dict):
        for raw_sk, link_rows in raw_source_links.items():
            ck = canonical_key(raw_sk)
            if ck and isinstance(link_rows, list):
                for lrow in link_rows:
                    if isinstance(lrow, dict):
                        source_links_by_story[ck].append(lrow)

    # Pre-scan conv/*.json for _debug.attachedTo edges and speaker actors
    conv_attached_parent: dict[str, str] = {}
    conv_speakers_by_story: dict[str, list[str]] = {}
    if conv_dir.is_dir():
        for sk in entries_by_key:
            cpath = conv_dir / f"{sk}.json"
            if not cpath.is_file():
                continue
            cdoc = _read_json(cpath)
            if not isinstance(cdoc, dict):
                continue
            att_raw = (((cdoc.get("_debug") or {}).get("attachedTo") or {}).get("source") or {}).get("key")
            att_ck = canonical_key(att_raw)
            if att_ck and att_ck != sk:
                conv_attached_parent[sk] = att_ck
            spk_list: list[str] = []
            for ln in cdoc.get("lines") or []:
                if not isinstance(ln, dict):
                    continue
                for fld in ("actorId", "aid", "actor"):
                    val = str(ln.get(fld) or "").strip()
                    if val and val not in {"-", "???", "？？？"} and val.lower() not in spk_list:
                        spk_list.append(val.lower())
            if spk_list:
                conv_speakers_by_story[sk] = spk_list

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

    # 2b. Harvest exact componentProperties.type_id / envTalkIds marker bindings & NPC speaker markers from atlas/
    atlas_dir = map_root / "atlas"
    npc_markers_by_level: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for lvl, ent_map in map_entities_by_level.items():
        atlas_nodes = ((_read_json(atlas_dir / f"{lvl}.json", {}) or {}).get("nodes") or {}) if atlas_dir.is_dir() else {}
        for ident, marker in ent_map.items():
            pos = marker["position"]
            anode = atlas_nodes.get(ident) if isinstance(atlas_nodes, dict) else None
            if isinstance(anode, dict):
                for ast in anode.get("stories") or []:
                    if isinstance(ast, dict) and ast.get("evidence") == "exact":
                        ck = canonical_key(ast.get("key"))
                        if ck and not any(m["levelId"] == lvl and m["markerIdentity"] == ident for m in exact_markers_by_story[ck]):
                            exact_markers_by_story[ck].append({
                                "levelId": lvl,
                                "position": pos,
                                "markerIdentity": ident,
                                "markerKind": str(marker.get("kind") or ""),
                                "markerSubKind": str(marker.get("subKind") or ""),
                                "label": str(marker.get("label") or ""),
                                "shape": marker.get("triggerShape") or anode.get("shape"),
                                "evidence": "Exact interactive component / NPC envTalk binding",
                            })
                for adoc in anode.get("documents") or []:
                    if isinstance(adoc, dict) and adoc.get("contentKey"):
                        ck = canonical_key(adoc.get("contentKey"))
                        if ck and not any(m["levelId"] == lvl and m["markerIdentity"] == ident for m in exact_markers_by_story[ck]):
                            exact_markers_by_story[ck].append({
                                "levelId": lvl,
                                "position": pos,
                                "markerIdentity": ident,
                                "markerKind": str(marker.get("kind") or ""),
                                "markerSubKind": str(marker.get("subKind") or ""),
                                "label": str(marker.get("label") or ""),
                                "shape": marker.get("triggerShape") or anode.get("shape"),
                                "evidence": f"Exact world document component ({adoc.get('docKind') or 'document'})",
                            })
            if marker.get("kind") == "npc" or (isinstance(anode, dict) and anode.get("categoryGroup") == "npc"):
                tokens: set[str] = set()
                for raw_tok in (marker.get("label"), marker.get("detailId"), marker.get("npcProxyId")):
                    s_tok = str(raw_tok or "").strip().lower()
                    if s_tok:
                        tokens.add(s_tok)
                        if "_" in s_tok:
                            tokens.add(s_tok.split("_", 1)[0])
                if isinstance(anode, dict) and isinstance(anode.get("character"), dict):
                    ch = anode["character"]
                    if ch.get("characterId"):
                        tokens.add(str(ch["characterId"]).strip().lower())
                    for nm in (ch.get("name") or {}).values():
                        if isinstance(nm, str) and nm.strip():
                            tokens.add(nm.strip().lower())
                if tokens:
                    owners = set(marker.get("missions") or [])
                    if marker.get("missionId"):
                        owners.add(marker["missionId"])
                    npc_markers_by_level[lvl].append({
                        "identity": ident,
                        "position": pos,
                        "missions": owners,
                        "tokens": tokens,
                        "label": str(marker.get("label") or ident),
                    })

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
    radio_index = index_radio_triggers(
        export_root=export_root,
        data_root=data_root,
        ls_records=loaded_datasets.get("levelscript-data", []),
        ld_records=loaded_datasets.get("level-data", []),
        envelopes=envelopes,
        map_entities_by_level=map_entities_by_level,
        canonical_key=canonical_key,
    )
    radio_placements_by_key: dict[str, list[dict[str, Any]]] = radio_index["placementsByRadio"]
    radio_quest_bindings: dict[str, list[str]] = radio_index["questBindingsByRadio"]
    radio_triggers_by_key: dict[str, dict[str, Any]] = radio_index["triggersByRadio"]
    unreferenced_radio_keys: set[str] = radio_index["unreferencedRadioKeys"]
    for rk, r_pls in radio_placements_by_key.items():
        for r_pl in r_pls:
            if r_pl.get("placementTier") == "exact" and r_pl.get("levelId") and r_pl.get("position"):
                if not any(m["levelId"] == r_pl["levelId"] for m in exact_markers_by_story[rk]):
                    exact_markers_by_story[rk].append(r_pl)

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
    _scene3d_quest_gates_cache: dict[str, set[str]] = {}
    _unity_store: UnityObjectStore | None = None
    _dlg_asset_files: dict[str, str] = {}
    _dlg_stage_cache: dict[str, dict[str, Any] | None] = {}
    from scripts.common import ExportLayout
    try:
        if ExportLayout(export_root).unity_store_path.is_file():
            _unity_store = UnityObjectStore.for_export(export_root)
            _by_obj_name: dict[str, list[str]] = defaultdict(list)
            for _row in _unity_store.rows("TextAsset", "dlg_*"):
                _by_obj_name[str(_row.object_name)].append(_row.name)
            _dlg_asset_files = {k: v[0] for k, v in _by_obj_name.items() if len(v) == 1}
    except (OSError, ValueError):
        _unity_store = None

    def _get_dialog_stage(asset_name: str) -> dict[str, Any] | None:
        if asset_name in _dlg_stage_cache:
            return _dlg_stage_cache[asset_name]
        if _unity_store is None or asset_name not in _dlg_asset_files:
            _dlg_stage_cache[asset_name] = None
            return None
        try:
            st = dialog_stage(decode_dialog_tree(_unity_store.read_bytes("TextAsset", _dlg_asset_files[asset_name])))
        except (DialogTreeError, OSError, ValueError):
            st = None
        _dlg_stage_cache[asset_name] = st
        return st

    def _level_declared_bounds(lvl_id: str) -> tuple[float, float, float, float] | None:
        mp = map_payloads.get(lvl_id) or {}
        wb = ((mp.get("minimap") or {}).get("worldBounds")) or ((mp.get("mapConfig") or {}).get("worldBounds"))
        if not isinstance(wb, dict):
            return None
        vals = (wb.get("minX"), wb.get("maxX"), wb.get("minZ"), wb.get("maxZ"))
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            return None
        return (float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]))

    def _edge_has_non_playback_action(edge_obj: dict[str, Any]) -> bool:
        for act in edge_obj.get("sourceActions") or ():
            s_act = str(act or "")
            if any(tok in s_act for tok in NON_PLAYBACK_WRAPPER_TOKENS):
                return True
        for acls in edge_obj.get("sourceActionClasses") or ():
            s_cls = str(acls or "").lower()
            if s_cls.startswith(("preload_", "unload_", "stop_", "cancel_", "clear_")):
                return True
        return False

    def _get_level_quest_gates(lvl_id: str) -> set[str]:
        if lvl_id in _scene3d_quest_gates_cache:
            return _scene3d_quest_gates_cache[lvl_id]
        qset: set[str] = set()
        s3d_idx = map_root / "scene3d" / lvl_id / "index.json"
        if s3d_idx.is_file() and s3d_idx.stat().st_size <= 512_000:
            sdoc = _read_json(s3d_idx) or {}
            for ctrl in sdoc.get("dynamicControls") or []:
                if not isinstance(ctrl, dict) or ctrl.get("kind") != "mission":
                    continue
                for g in ctrl.get("gates") or []:
                    if not isinstance(g, dict) or not g.get("loadWhen", True):
                        continue
                    for c in g.get("conditions") or []:
                        if (
                            isinstance(c, dict)
                            and c.get("isQuest") is True
                            and c.get("same", True) is True
                            and int(c.get("state") or 0) == 3
                            and c.get("id")
                        ):
                            qset.add(str(c["id"]))
        _scene3d_quest_gates_cache[lvl_id] = qset
        return qset

    for mid in all_mission_ids:
        mdoc = mission_docs.get(mid) or {}
        flow = mdoc.get("flow") or {}
        tr = mdoc.get("timelineRecovery") or {}
        extras = mdoc.get("extras") or {}

        # Variant runtime sub-missions (e.g. c16m1d5 for c16m1) whose quest pins / runtime links serve this mission
        variant_missions: set[str] = {mid}
        for vm in flow.get("sceneGraphVariantMissions") or []:
            if isinstance(vm, str) and vm.strip():
                variant_missions.add(vm.strip())
        for vatt in tr.get("variantMissionRuntimeAttachments") or []:
            if isinstance(vatt, dict) and vatt.get("variantMission"):
                variant_missions.add(str(vatt["variantMission"]).strip())

        # Universe of published Story keys for this mission (never discarding possiblyUnused / automaticUnused)
        universe_keys: list[str] = list(entries_by_mission.get(mid, []))
        seen_u = set(universe_keys)

        def _add_universe(raw_k: object) -> str:
            ck = canonical_key(raw_k)
            if ck and ck not in seen_u:
                seen_u.add(ck)
                universe_keys.append(ck)
            return ck

        for conn in flow.get("missionStoryConnections") or []:
            if isinstance(conn, dict) and conn.get("key"):
                owner_m = str(conn.get("storyOwnerMission") or "").strip()
                if conn.get("direction") == "context" and owner_m and owner_m not in variant_missions:
                    continue
                _add_universe(conn["key"])
        for node in list((flow.get("sceneGraph") or {}).get("nodes") or []) + list(flow.get("nodes") or []):
            if isinstance(node, dict) and node.get("key"):
                _add_universe(node["key"])
        for unlinked in flow.get("unlinked") or []:
            _add_universe(unlinked if isinstance(unlinked, str) else (unlinked or {}).get("key"))
        raw_scene_pins = flow.get("scenePins") or {}
        if isinstance(raw_scene_pins, dict):
            for raw_k in raw_scene_pins:
                _add_universe(raw_k)
        for vatt in tr.get("variantMissionRuntimeAttachments") or []:
            if isinstance(vatt, dict) and vatt.get("sceneKey"):
                _add_universe(vatt["sceneKey"])

        # Quest metadata & quest-to-story links (including variant runtime sub-missions)
        quest_order_by_id: dict[str, int] = {}
        quest_story_bindings: dict[str, list[str]] = defaultdict(list)
        for vmid in sorted(variant_missions):
            for ck_map, qids_map in (map_quest_story_bindings.get(vmid) or {}).items():
                quest_story_bindings[ck_map].extend(qids_map)
        for rk_q in universe_keys:
            for r_qid in radio_quest_bindings.get(rk_q, []):
                if "_" in r_qid and r_qid.split("_", 1)[0] in variant_missions:
                    quest_story_bindings[rk_q].append(r_qid)

        def _lookup_quest_points(qid: str) -> list[dict[str, Any]]:
            pts: list[dict[str, Any]] = []
            for vmid in sorted(variant_missions):
                pts.extend(quest_points_by_mission_quest.get((vmid, qid), []))
            if not pts and "_" in qid:
                prefix_mid = qid.split("_", 1)[0]
                pts.extend(quest_points_by_mission_quest.get((prefix_mid, qid), []))
            return pts

        quest_nodes_by_id: dict[str, dict[str, Any]] = {}
        quest_initial_rank: dict[str, tuple[int, int]] = {}
        for vmid in [mid, *sorted(variant_missions - {mid})]:
            vdoc = mission_docs.get(vmid) or {}
            vflow = vdoc.get("flow") or {}
            vtr = vdoc.get("timelineRecovery") or {}
            for idx_q, q in enumerate(vflow.get("quests") or []):
                if not isinstance(q, dict) or not q.get("id"):
                    continue
                qid = str(q["id"])
                f_idx = int(q.get("flowIndex") or 0) if isinstance(q.get("flowIndex"), int) else 0
                quest_initial_rank.setdefault(qid, (f_idx, len(quest_initial_rank)))
                qps = _lookup_quest_points(qid)
                if qid not in quest_nodes_by_id:
                    quest_nodes_by_id[qid] = {
                        "id": qid,
                        "questOrder": len(quest_nodes_by_id),
                        "prevQuestIds": [str(p) for p in (q.get("prev") or q.get("prevQuests") or []) if p],
                        "points": qps,
                    }
                for sf in (q.get("storyFiles") or []) + (q.get("radios") or []):
                    raw_sf = sf if isinstance(sf, str) else (sf or {}).get("key")
                    ck = canonical_key(raw_sf)
                    if ck:
                        quest_story_bindings[ck].append(qid)

            tr_quests = vtr.get("quests") or {}
            for q in (tr_quests.values() if isinstance(tr_quests, dict) else tr_quests):
                if not isinstance(q, dict) or not q.get("questId"):
                    continue
                qid = str(q["questId"])
                f_idx = int(q.get("flowIndex") or 0) if isinstance(q.get("flowIndex"), int) else 0
                quest_initial_rank.setdefault(qid, (f_idx, len(quest_initial_rank)))
                if qid not in quest_nodes_by_id:
                    quest_nodes_by_id[qid] = {
                        "id": qid,
                        "questOrder": len(quest_nodes_by_id),
                        "prevQuestIds": [str(p) for p in (q.get("prevQuestIds") or q.get("prevQuests") or []) if p],
                        "points": _lookup_quest_points(qid),
                    }

        for vatt in tr.get("variantMissionRuntimeAttachments") or []:
            if isinstance(vatt, dict) and vatt.get("sceneKey") and vatt.get("questId"):
                ck = canonical_key(vatt["sceneKey"])
                qid = str(vatt["questId"])
                if ck and qid:
                    quest_story_bindings[ck].append(qid)
                    if qid not in quest_nodes_by_id:
                        qps = _lookup_quest_points(qid)
                        if qps:
                            quest_initial_rank.setdefault(qid, (0, len(quest_initial_rank)))
                            quest_nodes_by_id[qid] = {"id": qid, "questOrder": len(quest_nodes_by_id), "prevQuestIds": [], "points": qps}

        quest_edges: list[dict[str, Any]] = []
        seen_qedges: set[tuple[str, str]] = set()
        for qe in tr.get("questEdges") or []:
            if not isinstance(qe, dict):
                continue
            q_from = str(qe.get("from") or "").strip()
            q_to = str(qe.get("to") or "").strip()
            if q_from and q_to and q_from != q_to and (q_from, q_to) not in seen_qedges:
                seen_qedges.add((q_from, q_to))
                quest_edges.append({"from": q_from, "to": q_to, "kind": str(qe.get("kind") or "questPrev")})
        for qid, qnode in quest_nodes_by_id.items():
            for p_id in qnode.get("prevQuestIds") or []:
                if p_id and p_id != qid and (p_id, qid) not in seen_qedges:
                    seen_qedges.add((p_id, qid))
                    quest_edges.append({"from": p_id, "to": qid, "kind": "questPrev"})

        quest_prev_adj: dict[str, list[str]] = defaultdict(list)
        quest_next_adj: dict[str, list[str]] = defaultdict(list)
        for qe in quest_edges:
            quest_prev_adj[qe["to"]].append(qe["from"])
            quest_next_adj[qe["from"]].append(qe["to"])

        # Compute true topological order over the authored Quest DAG (`prevQuestIds`).
        # Order each mission/variant sub-mission DAG as a contiguous block first so sub-mission
        # quests (e.g. e5m2d5 in e5m2, c16m1d5 in c16m1) never zipper-interleave by q_depth.
        import heapq as _qheap
        all_qids = list(quest_nodes_by_id.keys())

        def _topo_sort_quest_subset(subset_qids: list[str]) -> list[str]:
            sub_set = set(subset_qids)
            q_in_deg: dict[str, int] = {q: 0 for q in subset_qids}
            q_adj: dict[str, list[str]] = defaultdict(list)
            for qe in quest_edges:
                u_q, v_q = qe["from"], qe["to"]
                if u_q in sub_set and v_q in sub_set:
                    q_adj[u_q].append(v_q)
                    q_in_deg[v_q] += 1
            q_depth: dict[str, int] = {q: 0 for q in subset_qids}
            q_ready: list[tuple[tuple[int, int, int, str], str]] = [
                ((0, *quest_initial_rank.get(q, (9, 9999)), q), q)
                for q in subset_qids
                if q_in_deg[q] == 0
            ]
            _qheap.heapify(q_ready)
            out_q: list[str] = []
            seen_q: set[str] = set()
            while q_ready:
                _qp, cq = _qheap.heappop(q_ready)
                if cq in seen_q:
                    continue
                seen_q.add(cq)
                out_q.append(cq)
                for nq in q_adj.get(cq, []):
                    q_depth[nq] = max(q_depth[nq], q_depth[cq] + 1)
                    q_in_deg[nq] -= 1
                    if q_in_deg[nq] == 0:
                        _qheap.heappush(
                            q_ready,
                            ((q_depth[nq], *quest_initial_rank.get(nq, (9, 9999)), nq), nq),
                        )
            for rem_q in sorted(subset_qids, key=lambda q: (*quest_initial_rank.get(q, (9, 9999)), q)):
                if rem_q not in seen_q:
                    out_q.append(rem_q)
            return out_q

        if len(variant_missions) <= 1:
            topo_q_list = _topo_sort_quest_subset(all_qids)
        else:
            q_by_vm: dict[str, list[str]] = defaultdict(list)
            for q in all_qids:
                q_pfx = q.split("_", 1)[0] if "_" in q else ""
                q_by_vm[q_pfx if q_pfx in variant_missions else mid].append(q)
            topo_q_list = _topo_sort_quest_subset(q_by_vm.get(mid, []))
            sub_vms = [vm for vm in sorted(variant_missions - {mid}) if q_by_vm.get(vm)]
            if sub_vms:
                # Reverse quest -> bound story sequence lookup for fallback splicing
                stories_by_q: dict[str, list[str]] = defaultdict(list)
                for sk_b, qlist_b in quest_story_bindings.items():
                    for qb in qlist_b:
                        stories_by_q[qb].append(sk_b)

                def _quest_seq_samples(qids_sample: list[str], fam_target: str) -> list[float]:
                    vals: list[float] = []
                    for qs in qids_sample:
                        for sk_s in stories_by_q.get(qs, ()):
                            m_sq = _STORY_SEQ_RE.match(sk_s)
                            if m_sq and m_sq.group("fam").lower() == fam_target:
                                whole = float(int(m_sq.group("num")))
                                dec_s = m_sq.group("dec")
                                vals.append(whole + (float(f"0.{dec_s}") if dec_s else 0.0))
                    return sorted(vals)

                raw_mruntime = _read_json(export_root / f"game/Json/MissionRuntimeAsset/{mid}.json", {})
                raw_qdic = (raw_mruntime.get("questDic") or {}) if isinstance(raw_mruntime, dict) else {}

                for vm in sub_vms:
                    vm_topo = _topo_sort_quest_subset(q_by_vm[vm])
                    if not topo_q_list:
                        topo_q_list.extend(vm_topo)
                        continue
                    # 1. Exact MissionRuntimeAsset parent quest reference to sub-mission `vm`
                    host_qids = [
                        pq for pq in topo_q_list
                        if pq in raw_qdic and vm in json.dumps(raw_qdic[pq], ensure_ascii=False)
                    ]
                    if host_qids:
                        ins_idx = topo_q_list.index(host_qids[-1]) + 1
                        topo_q_list[ins_idx:ins_idx] = vm_topo
                        continue
                    # 2. Fallback: cross-quest edges between `mid` and `vm`
                    parent_preds = [
                        qe["from"] for qe in quest_edges
                        if qe["to"] in set(vm_topo) and qe["from"] in set(topo_q_list)
                    ]
                    if parent_preds:
                        last_pred = max(parent_preds, key=lambda pq: topo_q_list.index(pq))
                        ins_idx = topo_q_list.index(last_pred) + 1
                        topo_q_list[ins_idx:ins_idx] = vm_topo
                        continue
                    # 3. Fallback: compare bound story sequence numbers (`dlg`, then `radio`)
                    spliced = False
                    for fam_chk in ("dlg", "radio"):
                        vm_seqs = _quest_seq_samples(vm_topo, fam_chk)
                        if not vm_seqs:
                            continue
                        vm_med = vm_seqs[len(vm_seqs) // 2]
                        parent_q_seqs = [
                            (pq, pseqs[len(pseqs) // 2])
                            for pq in topo_q_list
                            if (pseqs := _quest_seq_samples([pq], fam_chk))
                        ]
                        if parent_q_seqs:
                            earlier = [pq for pq, pmed in parent_q_seqs if pmed <= vm_med]
                            if not earlier:
                                ins_idx = topo_q_list.index(parent_q_seqs[0][0])
                            else:
                                ins_idx = topo_q_list.index(earlier[-1]) + 1
                            topo_q_list[ins_idx:ins_idx] = vm_topo
                            spliced = True
                            break
                    if not spliced:
                        topo_q_list.extend(vm_topo)

        for idx_tq, tq in enumerate(topo_q_list):
            quest_order_by_id[tq] = idx_tq
            if tq in quest_nodes_by_id:
                quest_nodes_by_id[tq]["questOrder"] = idx_tq

        def _nearest_pinned_quest_points(start_qid: str) -> tuple[str, list[dict[str, Any]]]:
            direct = _lookup_quest_points(start_qid)
            if direct:
                return start_qid, direct
            # Walk upstream first (up to 6 hops), then downstream (up to 6 hops)
            for adj in (quest_prev_adj, quest_next_adj):
                visited = {start_qid}
                frontier = [start_qid]
                for _ in range(6):
                    nxt_f: list[str] = []
                    for cur_q in frontier:
                        for nb_q in adj.get(cur_q, []):
                            if nb_q in visited:
                                continue
                            visited.add(nb_q)
                            pts = _lookup_quest_points(nb_q)
                            if pts:
                                return nb_q, pts
                            nxt_f.append(nb_q)
                    if not nxt_f:
                        break
                    frontier = nxt_f
            return start_qid, []

        # Direct scenePins from mission/*.json
        scene_pins_by_story: dict[str, list[dict[str, Any]]] = defaultdict(list)
        if isinstance(raw_scene_pins, dict):
            for raw_sk, pin_list in raw_scene_pins.items():
                ck = canonical_key(raw_sk)
                if not ck or not isinstance(pin_list, list):
                    continue
                for pin in pin_list:
                    if not isinstance(pin, dict):
                        continue
                    lvl = str(pin.get("scene") or pin.get("levelId") or pin.get("mapId") or "").strip()
                    pos = _finite_position(pin.get("position"))
                    if lvl and pos:
                        scene_pins_by_story[ck].append({
                            "levelId": lvl,
                            "position": pos,
                            "sourceType": str(pin.get("sourceType") or "scenePin"),
                            "questIds": [str(q) for q in (pin.get("questIds") or []) if q],
                        })
                    for qid in pin.get("questIds") or []:
                        if qid:
                            quest_story_bindings[ck].append(str(qid))

        # Script candidates & decoded LevelScript spatial candidates per Story key
        script_refs_by_story: dict[str, list[dict[str, Any]]] = defaultdict(list)
        spatial_vector_by_story: dict[str, list[dict[str, Any]]] = defaultdict(list)
        source_link_levels_by_story: dict[str, list[str]] = defaultdict(list)

        for sk in universe_keys:
            for lrow in source_links_by_story.get(sk, []):
                m_ls = LEVELSCRIPT_PATH_RE.search(str(lrow.get("file") or ""))
                if m_ls:
                    script_refs_by_story[sk].append({
                        "levelId": m_ls.group("level"),
                        "scriptId": m_ls.group("script"),
                        "eventNames": [],
                        "slotId": None,
                    })
                owner = ((lrow.get("context") or {}).get("owner") or {}) if isinstance(lrow.get("context"), dict) else {}
                o_lvl = str(owner.get("levelId") or "").strip()
                o_mid = str(owner.get("missionId") or "").strip()
                o_sid = str(owner.get("scriptId") or "").strip()
                if o_lvl and o_sid:
                    script_refs_by_story[sk].append({"levelId": o_lvl, "scriptId": o_sid, "eventNames": [], "slotId": None})
                if o_lvl and o_lvl in map_payloads and o_lvl not in source_link_levels_by_story[sk]:
                    source_link_levels_by_story[sk].append(o_lvl)
                if o_mid and o_mid != mid and o_mid.lower().startswith(mid.lower() + "d"):
                    variant_missions.add(o_mid)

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
        # NOTE: `_debug.attachedTo` in conv/*.json is a synthetic numeric-stem grouping (e.g. matching
        # `radio_e1m1_2` at x=+117 to `dlg_e1m1_2` at x=-61 purely because both end in `_2`), NOT a
        # causal runtime edge! Never add `conv_attached_parent` to `source_edges`; use it only as a
        # fallback placement hint in Tier 4a when `sk` has no spatial or quest placement of its own.
        source_edges: list[tuple[str, str, str]] = []
        chain_out: dict[str, list[tuple[str, str]]] = defaultdict(list)
        chain_in: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for sk in universe_keys:
            parent_att = conv_attached_parent.get(sk)
            if parent_att:
                chain_out[parent_att].append((sk, "attachedTo"))
                chain_in[sk].append((parent_att, "attachedTo"))

        raw_scene_adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for edge in tr.get("sourceBackedSceneEdges") or []:
            if not isinstance(edge, dict) or _edge_has_non_playback_action(edge):
                continue
            raw_u = str(edge.get("from") or "").strip()
            raw_v = str(edge.get("to") or "").strip()
            u = canonical_key(raw_u)
            v = canonical_key(raw_v)
            kind = str(edge.get("kind") or "sourceEdge")
            if raw_u and raw_v and raw_u != raw_v and kind in SOURCE_EDGE_KINDS:
                raw_scene_adj[u or raw_u].append((v or raw_v, kind))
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
            if not isinstance(edge, dict) or _edge_has_non_playback_action(edge):
                continue
            raw_u = str(edge.get("from") or "").strip()
            raw_v = str(edge.get("to") or "").strip()
            u = canonical_key(raw_u)
            v = canonical_key(raw_v)
            ev_list = edge.get("evidence") if isinstance(edge.get("evidence"), list) else []
            kind = str(edge.get("kind") or (ev_list[0] if ev_list else "") or "")
            if raw_u and raw_v and raw_u != raw_v and kind in SOURCE_EDGE_KINDS:
                raw_scene_adj[u or raw_u].append((v or raw_v, kind))
            if u and v and u != v:
                if kind in SOURCE_EDGE_KINDS:
                    source_edges.append((u, v, kind))
                if kind in CHAIN_PROPAGATION_EDGE_KINDS:
                    chain_out[u].append((v, kind))
                    chain_in[v].append((u, kind))

        # Contract intermediate non-Story nodes (e.g. #hash / $slot nodes in LevelScript chains)
        # up to 8 hops so causal chains like dlg_9 -> #0b957b5e -> misc_dlg_9d5 -> 96222214 -> misc_dlg_9d7 -> dlg_10 stay intact!
        story_key_set = set(universe_keys)
        existing_pairs = {(u, v) for u, v, _ in source_edges}
        for start_sk in universe_keys:
            if start_sk not in raw_scene_adj:
                continue
            visited_mid: set[str] = {start_sk}
            frontier_mid: list[tuple[str, str]] = [
                (nxt, knd) for nxt, knd in raw_scene_adj[start_sk] if nxt not in story_key_set
            ]
            for _ in range(8):
                if not frontier_mid:
                    break
                next_frontier: list[tuple[str, str]] = []
                for mid_node, first_kind in frontier_mid:
                    if mid_node in visited_mid:
                        continue
                    visited_mid.add(mid_node)
                    for nb, nb_kind in raw_scene_adj.get(mid_node, []):
                        eff_kind = first_kind if first_kind in CHAIN_PROPAGATION_EDGE_KINDS else nb_kind
                        if nb in story_key_set:
                            if nb != start_sk and (start_sk, nb) not in existing_pairs:
                                existing_pairs.add((start_sk, nb))
                                source_edges.append((start_sk, nb, eff_kind))
                                if eff_kind in CHAIN_PROPAGATION_EDGE_KINDS:
                                    chain_out[start_sk].append((nb, eff_kind))
                                    chain_in[nb].append((start_sk, eff_kind))
                        elif nb not in visited_mid:
                            next_frontier.append((nb, eff_kind))
                frontier_mid = next_frontier

        sp_map = tr.get("scenePlacement") or {}
        for raw_sk, info in (sp_map.items() if isinstance(sp_map, dict) else ()):
            ck = canonical_key(raw_sk)
            if not ck or not isinstance(info, dict):
                continue
            for qid in info.get("questIds") or ([info["questId"]] if info.get("questId") else []):
                if qid:
                    quest_story_bindings[ck].append(str(qid))
            for cand_key in ("spatialQuestCandidates", "inheritedSpatialQuestCandidates"):
                for sp_cand in info.get(cand_key) or []:
                    if not isinstance(sp_cand, dict):
                        continue
                    c_lvl = str(sp_cand.get("levelId") or sp_cand.get("mapId") or "").strip()
                    c_pos = _finite_position(sp_cand.get("position"))
                    if c_lvl and c_pos:
                        spatial_vector_by_story[ck].append({
                            "levelId": c_lvl,
                            "scriptId": str(sp_cand.get("scriptId") or ""),
                            "position": c_pos,
                            "sourcePath": str(sp_cand.get("file") or ""),
                        })

        # Resolve each Story key's global placement(s) across levels (Tiers 1..3)
        story_placements: dict[str, list[dict[str, Any]]] = {}
        for sk in universe_keys:
            entry = entries_by_key.get(sk) or {}
            sk_kind = str(entry.get("d") or "")

            # Tier 1: Exact Map marker (including exact interactive type_id / NPC envTalk joins)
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

            # Tier 2: LevelScript spatial envelope & decoded LevelScript spatial vectors
            candidates: list[dict[str, Any]] = []
            seen_ls: set[tuple[str, str]] = set()
            for r_env in radio_placements_by_key.get(sk, []):
                r_pos = _finite_position(r_env.get("position"))
                if r_env.get("placementTier") == "script_envelope" and r_env.get("levelId") and r_pos is not None:
                    r_pair = (str(r_env["levelId"]), str(r_env.get("scriptId") or r_env.get("envelopeKind") or ""))
                    if r_pair not in seen_ls:
                        seen_ls.add(r_pair)
                        candidates.append({**r_env, "position": r_pos})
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
                f_pos = _finite_position(resolved.get("position")) if resolved else None
                if resolved and f_pos is not None:
                    candidates.append({
                        "placementTier": "script_envelope",
                        "evidenceGrade": "conditional",
                        "levelId": f_obs["levelId"],
                        "scriptId": f_obs["scriptId"],
                        "eventNames": [f_obs["eventName"]] if f_obs.get("eventName") else [],
                        "position": f_pos,
                        "shape": resolved["shape"],
                        "envelopeKind": resolved["envelopeKind"],
                        "envelopeRadius": resolved.get("envelopeRadius"),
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
                    w_pos = _finite_position(resolved.get("position")) if resolved else None
                    if resolved and w_pos is not None:
                        candidates.append({
                            "placementTier": "script_envelope",
                            "evidenceGrade": "conditional",
                            "levelId": level_id,
                            "scriptId": script_id,
                            "eventNames": [wrapper_name],
                            "position": w_pos,
                            "shape": resolved["shape"],
                            "envelopeKind": resolved["envelopeKind"],
                            "envelopeRadius": resolved.get("envelopeRadius"),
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
                    res_pos = _finite_position(resolved.get("position")) if resolved else None
                    if resolved and res_pos is not None:
                        candidates.append({
                            "placementTier": "script_envelope",
                            "evidenceGrade": "conditional",
                            "levelId": ref["levelId"],
                            "scriptId": ref["scriptId"],
                            "eventNames": ref.get("eventNames") or [],
                            "position": res_pos,
                            "shape": resolved["shape"],
                            "envelopeKind": resolved["envelopeKind"],
                            "envelopeRadius": resolved.get("envelopeRadius"),
                            "sourcePath": resolved["sourcePath"],
                            "evidence": (
                                f"LevelScript {ref['scriptId']} {resolved['envelopeKind']} envelope "
                                "(conditional, not an exact trigger point)"
                            ),
                        })
            if not candidates and spatial_vector_by_story.get(sk):
                sp_v = spatial_vector_by_story[sk][0]
                sp_pos = _finite_position(sp_v.get("position"))
                if sp_pos is not None:
                    candidates.append({
                        "placementTier": "script_envelope",
                        "evidenceGrade": "conditional",
                        "levelId": sp_v["levelId"],
                        "scriptId": sp_v["scriptId"],
                        "eventNames": [],
                        "position": sp_pos,
                        "shape": None,
                        "envelopeKind": "scriptSpatialVector",
                        "sourcePath": sp_v["sourcePath"],
                        "evidence": f"Decoded LevelScript spatial vector in {sp_v['levelId']} (conditional)",
                    })
            if candidates:
                story_placements[sk] = candidates
                continue

            # Tier 3: Mission scenePins & Quest tracking anchors (including Quest-DAG neighbor walk)
            if sk_kind != "sns":
                q_anchors: list[dict[str, Any]] = []
                seen_qa: set[tuple[str, str]] = set()
                for spin in scene_pins_by_story.get(sk, []):
                    qa_key = (spin["levelId"], spin["questIds"][0] if spin["questIds"] else "scenePin")
                    if qa_key in seen_qa:
                        continue
                    seen_qa.add(qa_key)
                    q_anchors.append({
                        "placementTier": "quest_anchor",
                        "evidenceGrade": "conditional",
                        "levelId": spin["levelId"],
                        "questId": spin["questIds"][0] if spin["questIds"] else "",
                        "position": spin["position"],
                        "shape": None,
                        "evidence": f"Mission scenePin ({spin['sourceType']}) tracking position",
                    })
                for qid in quest_story_bindings.get(sk, []):
                    resolved_qid, qps = _nearest_pinned_quest_points(qid)
                    for qp in qps:
                        qa_key = (qp["levelId"], resolved_qid)
                        if qa_key in seen_qa:
                            continue
                        seen_qa.add(qa_key)
                        q_anchors.append({
                            "placementTier": "quest_anchor",
                            "evidenceGrade": "conditional",
                            "levelId": qp["levelId"],
                            "questId": resolved_qid,
                            "position": qp["position"],
                            "shape": None,
                            "evidence": (
                                f"Quest {qid} tracking anchor (quest-scoped Story; exact trigger point unresolved)"
                                if resolved_qid == qid
                                else f"Quest {qid} anchored via adjacent pinned quest {resolved_qid}"
                            ),
                        })
                if q_anchors:
                    story_placements[sk] = q_anchors
                    continue

            story_placements[sk] = []

        # A reviewed room reference can orient an otherwise unplaced exchange.
        # Resolve both ends from this publication. Never infer quest timing here.
        for sk in universe_keys:
            ref = reviewed_anchors.get(sk)
            if not ref or ref.get("missionId") != mid or story_placements.get(sk):
                continue
            lvl, qid = ref["levelId"], ref["questId"]
            points = [q for q in quest_points_by_mission_quest[(mid, qid)] if q["levelId"] == lvl]
            actor = map_entities_by_level.get(lvl, {}).get(ref["speakerMarker"])
            if (len(points) != 1 or not actor or not actor.get("registryBacked")
                    or actor.get("npcProxyId") != ref["proxyId"]
                    or str(actor.get("label") or "").lower() not in conv_speakers_by_story.get(sk, [])):
                continue
            story_placements[sk] = [{
                "placementTier": "quest_anchor", "evidenceGrade": "conditional",
                "levelId": lvl, "position": points[0]["position"], "shape": None,
                "chainKind": "reviewedQuest",
                "speakerPreview": {"proxyId": actor["npcProxyId"], "position": actor["position"]},
                "evidence": f"Reviewed room preview via {qid} and {actor['npcProxyId']} (conditional, trigger and actor activation unresolved)",
            }]

        # Refine trigger-volume / script-envelope / quest-anchor dialogue placements with
        # authored on-level DialogTree stage actor coordinates (`dialogType == 2`) when present.
        if _unity_store is not None:
            for sk in universe_keys:
                pls_dt = story_placements.get(sk) or []
                if not pls_dt:
                    continue
                asset_name = sk.removeprefix("misc_") if sk.startswith("misc_dlg_") else sk
                if not asset_name.startswith("dlg_"):
                    continue
                stage = _get_dialog_stage(asset_name)
                if not stage or stage.get("dialogType") != 2 or not stage.get("actors"):
                    continue
                actors_w = [a["world"] for a in stage["actors"] if isinstance(a.get("world"), list) and len(a["world"]) >= 3]
                if not actors_w:
                    continue
                stage_pos = _finite_position([
                    sum(w[0] for w in actors_w) / len(actors_w),
                    sum(w[1] for w in actors_w) / len(actors_w),
                    sum(w[2] for w in actors_w) / len(actors_w),
                ])
                if stage_pos is None:
                    continue
                for pl in pls_dt:
                    ptier = pl.get("placementTier")
                    p_pos = pl.get("position")
                    p_lvl = str(pl.get("levelId") or "")
                    if ptier not in {"exact", "script_envelope", "quest_anchor"} or not isinstance(p_pos, dict) or not p_lvl:
                        continue
                    if ptier == "exact":
                        is_trigger_marker = (
                            pl.get("markerKind") == "trigger"
                            or str(pl.get("markerSubKind") or "") in {"story_trigger", "exact_story_trigger_volume", "mission_area"}
                            or p_pos.get("y") in (None, 0.0)
                        )
                        if not is_trigger_marker:
                            continue
                    lvl_wb = _level_declared_bounds(p_lvl)
                    if lvl_wb is not None:
                        if not (lvl_wb[0] - 5.0 <= float(stage_pos["x"]) <= lvl_wb[1] + 5.0 and lvl_wb[2] - 5.0 <= float(stage_pos["z"]) <= lvl_wb[3] + 5.0):
                            continue
                    sh = pl.get("shape") if isinstance(pl.get("shape"), dict) else None
                    trig_rad = float(pl.get("envelopeRadius") or 0.0)
                    oversized_shape = False
                    if sh:
                        if sh.get("type") == "sphere" and isinstance(sh.get("radius"), (int, float)):
                            r_sh = float(sh["radius"])
                            trig_rad = max(trig_rad, r_sh)
                            oversized_shape = r_sh >= 10.0
                        elif sh.get("type") == "box" and isinstance(sh.get("size"), dict):
                            bx_w = float((sh["size"].get("x") or 0.0))
                            bz_w = float((sh["size"].get("z") or 0.0))
                            trig_rad = max(trig_rad, 0.5 * math.hypot(bx_w, bz_w))
                            oversized_shape = max(bx_w, bz_w) >= 12.0
                    d_xz = math.hypot(float(stage_pos["x"]) - float(p_pos["x"]), float(stage_pos["z"]) - float(p_pos["z"]))
                    if d_xz > max(25.0, trig_rad + 12.0):
                        continue
                    pl["triggerPosition"] = p_pos
                    pl["position"] = dict(stage_pos)
                    pl["dialogStage"] = {"asset": asset_name, "actorCount": len(actors_w)}
                    pl["evidence"] = f"{pl.get('evidence') or 'Story placement'}; refined to DialogTree stage ({asset_name})"
                    if oversized_shape or ptier == "script_envelope":
                        pl["shape"] = None

            # Align multi-volume / broad same-script cutscenes directly chained (`levelscriptChain`)
            # to an on-stage dialogue in the exact same LevelScript (e.g. cutscene_e1m10_2 in 9800020005).
            for sk in universe_keys:
                pls_cs = story_placements.get(sk) or []
                if len(pls_cs) != 1:
                    continue
                pl0 = pls_cs[0]
                if pl0.get("placementTier") != "script_envelope" or pl0.get("dialogStage"):
                    continue
                if pl0.get("envelopeKind") not in {"triggerVolumeGroup", "activeShape", "startShape"}:
                    continue
                lvl_cs = str(pl0.get("levelId") or "")
                sid_cs = str(pl0.get("scriptId") or "")
                if not lvl_cs or not sid_cs:
                    continue
                chain_nbs = [
                    nb for nb, ek in [*chain_in.get(sk, []), *chain_out.get(sk, [])]
                    if ek == "levelscriptChain"
                ]
                for nb in chain_nbs:
                    nb_pls = story_placements.get(nb) or []
                    nb_match = next(
                        (
                            np for np in nb_pls
                            if np.get("levelId") == lvl_cs
                            and np.get("dialogStage")
                            and (
                                str(np.get("scriptId") or "") == sid_cs
                                or any(sr.get("levelId") == lvl_cs and str(sr.get("scriptId") or "") == sid_cs for sr in script_refs_by_story.get(nb, []))
                            )
                        ),
                        None,
                    )
                    if nb_match is not None:
                        pl0["triggerPosition"] = pl0["position"]
                        pl0["position"] = dict(nb_match["position"])
                        pl0["shape"] = None
                        pl0["evidence"] = f"{pl0.get('evidence') or 'Script envelope'}; aligned to same-script chain stage ({nb})"
                        break

        # Tier 4a: Chained continuations & attachedTo propagation (multi-hop BFS across source edges)
        universe_set = set(universe_keys)
        changed = True
        rounds = 0
        while changed and rounds < 16:
            changed = False
            rounds += 1
            for sk in universe_keys:
                if story_placements.get(sk) or sk in unreferenced_radio_keys:
                    continue
                entry = entries_by_key.get(sk) or {}
                if entry.get("d") == "sns":
                    continue
                parent_hit = None
                for parent_k, edge_kind in chain_in.get(sk, []):
                    if story_placements.get(parent_k):
                        parent_hit = (parent_k, edge_kind, story_placements[parent_k][0])
                        break
                if parent_hit is None:
                    for child_k, edge_kind in chain_out.get(sk, []):
                        if story_placements.get(child_k):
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

        # Determine levels touched so far by placed steps, quest pins, or map declarations
        prelim_levels: list[str] = []
        for sk in universe_keys:
            for pl in story_placements.get(sk, []):
                lvl = pl.get("levelId")
                if lvl and lvl in map_payloads and lvl not in prelim_levels:
                    prelim_levels.append(lvl)
        for qnode in quest_nodes_by_id.values():
            for qp in qnode.get("points") or []:
                lvl = qp.get("levelId")
                if lvl and lvl in map_payloads and lvl not in prelim_levels:
                    prelim_levels.append(lvl)
        for lvl, payload in sorted(map_payloads.items()):
            if any(vm in (payload.get("missions") or []) for vm in variant_missions) and lvl not in prelim_levels:
                prelim_levels.append(lvl)

        # Tier 4b: Speaker NPC placement on mission levels for still-unplaced dialogues/radios
        if prelim_levels:
            for sk in universe_keys:
                if story_placements.get(sk) or sk in unreferenced_radio_keys:
                    continue
                entry = entries_by_key.get(sk) or {}
                if entry.get("d") in {"sns", "black", "video"}:
                    continue
                speakers = conv_speakers_by_story.get(sk) or []
                if not speakers:
                    continue
                best_npc = None
                for lvl in prelim_levels:
                    for npc_m in npc_markers_by_level.get(lvl, []):
                        if any(sp in npc_m["tokens"] for sp in speakers):
                            if npc_m["missions"] & variant_missions:
                                best_npc = (lvl, npc_m, True)
                                break
                            if not npc_m["missions"] and best_npc is None:
                                best_npc = (lvl, npc_m, False)
                    if best_npc and best_npc[2]:
                        break
                if best_npc is not None:
                    n_lvl, npc_m, _ = best_npc
                    story_placements[sk] = [{
                        "placementTier": "chained_anchor",
                        "evidenceGrade": "conditional",
                        "levelId": n_lvl,
                        "position": npc_m["position"],
                        "shape": None,
                        "markerIdentity": npc_m["identity"],
                        "chainKind": "speakerNpc",
                        "evidence": f"Speaker NPC ({npc_m['label']}) placed on {n_lvl} in mission scope (conditional)",
                    }]

        universe_rank = {sk: idx for idx, sk in enumerate(universe_keys)}

        # Separate non-sequential ambient NPC chatter (`env_envTalk_*`), world lore (`text_*` / `prts_*`),
        # and unreferenced RadioTable-only cut rows from sequential mission checkpoints.
        has_main_outgoing = {
            u
            for u, v, _k in source_edges
            if u in universe_set
            and v in universe_set
            and str((entries_by_key.get(v) or {}).get("d") or "") not in {"env", "text", "prts"}
        }
        has_any_real_edge = {
            ep
            for u, v, _k in source_edges
            if u in universe_set and v in universe_set
            for ep in (u, v)
        }
        prelim_ambient: list[str] = []
        unreferenced_unused_keys: list[str] = []
        main_universe_keys: list[str] = []
        for sk in universe_keys:
            sk_kind = str((entries_by_key.get(sk) or {}).get("d") or "")
            is_quest_bound = any(q in quest_order_by_id for q in (quest_story_bindings.get(sk) or []))
            if (
                sk in unreferenced_radio_keys
                and not story_placements.get(sk)
                and not is_quest_bound
                and sk not in has_any_real_edge
            ):
                unreferenced_unused_keys.append(sk)
            elif sk_kind in {"env", "text", "prts"} and not is_quest_bound and sk not in has_main_outgoing:
                prelim_ambient.append(sk)
            else:
                main_universe_keys.append(sk)
        if not main_universe_keys:
            # Keep ambient/lore missions intact when they have no other narrative beats
            main_universe_keys = list(universe_keys)
            ambient_keys: list[str] = []
        else:
            ambient_keys = prelim_ambient
        main_set = set(main_universe_keys)

        # Build per-level authored Quest Polyline `(questOrder, x, z)` for localized spatial progress projection
        quest_track_by_lvl: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
        for qid in sorted(quest_nodes_by_id, key=lambda q: quest_order_by_id.get(q, 999999)):
            q_ord_f = float(quest_order_by_id.get(qid, 0))
            for qp in (quest_nodes_by_id[qid].get("points") or []):
                q_lvl = str(qp.get("levelId") or "")
                q_pos = qp.get("position") or {}
                if q_lvl and q_pos.get("x") is not None and q_pos.get("z") is not None:
                    quest_track_by_lvl[q_lvl].append((q_ord_f, float(q_pos["x"]), float(q_pos["z"])))

        def _parse_story_seq(sk: str) -> tuple[str, float | None]:
            m_seq = _STORY_SEQ_RE.match(sk)
            if m_seq:
                fam = m_seq.group("fam").lower()
                whole = float(int(m_seq.group("num")))
                dec_s = m_seq.group("dec")
                frac = float(f"0.{dec_s}") if dec_s else 0.0
                return fam, whole + frac
            entry = entries_by_key.get(sk) or {}
            fam_fb = str(entry.get("d") or "other").lower()
            if fam_fb == "misc":
                fam_fb = "dlg"
            raw_s = entry.get("s")
            if isinstance(raw_s, (int, float)) and raw_s > 0:
                return fam_fb, float(raw_s)
            return fam_fb, None

        story_fam_seq: dict[str, tuple[str, float | None]] = {
            sk: _parse_story_seq(sk) for sk in main_universe_keys
        }
        max_q_ord = float(max(quest_order_by_id.values(), default=max(len(main_universe_keys) - 1, 1)))

        # Step A: Direct quest bindings + single-quest LevelScript bindings
        direct_prog: dict[str, float] = {}
        for sk in main_universe_keys:
            qids_valid = [quest_order_by_id[q] for q in (quest_story_bindings.get(sk) or []) if q in quest_order_by_id]
            if qids_valid:
                direct_prog[sk] = float(min(qids_valid))
                continue
            # Check if hosting LevelScript references a single quest in this mission
            script_q_cands: set[int] = set()
            for pl in story_placements.get(sk, []):
                if pl.get("levelId") and pl.get("scriptId"):
                    env_qids = (envelopes.get((str(pl["levelId"]), str(pl["scriptId"]))) or {}).get("questIds") or []
                    valid_eq = [quest_order_by_id[q] for q in env_qids if q in quest_order_by_id]
                    if len(valid_eq) == 1:
                        script_q_cands.add(valid_eq[0])
            for sref in script_refs_by_story.get(sk, []):
                env_qids = (envelopes.get((str(sref["levelId"]), str(sref["scriptId"]))) or {}).get("questIds") or []
                valid_eq = [quest_order_by_id[q] for q in env_qids if q in quest_order_by_id]
                if len(valid_eq) == 1:
                    script_q_cands.add(valid_eq[0])
            if len(script_q_cands) == 1:
                direct_prog[sk] = float(next(iter(script_q_cands)))

        # Step B: Project localized spatial placements (`exact` or tight local script triggers, never 200m `activeShape` or `speakerNpc`)
        # onto the authored Quest Polyline on that level! When an arena is visited multiple times across quests (e.g. FactorySite in e1m2),
        # disambiguate overlapping quest segments (within +18 m of closest) using direct quest anchors in the same Story family.
        direct_knots_by_fam: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for sk_d, dp_v in direct_prog.items():
            fam_d, seq_d = story_fam_seq.get(sk_d, ("other", None))
            if seq_d is not None:
                direct_knots_by_fam[fam_d].append((seq_d, dp_v))
        for fam_d in direct_knots_by_fam:
            direct_knots_by_fam[fam_d].sort()

        spatial_prog: dict[str, float] = {}
        for sk in main_universe_keys:
            pls = story_placements.get(sk) or []
            if not pls:
                continue
            pl0 = pls[0]
            tier0 = pl0.get("placementTier")
            env_k0 = pl0.get("envelopeKind")
            chain_k0 = pl0.get("chainKind")
            if chain_k0 == "speakerNpc":
                continue
            if tier0 == "script_envelope" and env_k0 in {"activeShape", "triggerVolumeGroup"}:
                env_rad = pl0.get("envelopeRadius")
                if isinstance(env_rad, (int, float)) and float(env_rad) > 200.0:
                    continue
            p_lvl = str(pl0.get("levelId") or "")
            pos0 = pl0.get("position") or {}
            track = quest_track_by_lvl.get(p_lvl) or []
            if not track or pos0.get("x") is None or pos0.get("z") is None:
                continue
            sx, sz = float(pos0["x"]), float(pos0["z"])
            seg_hits: list[tuple[float, float]] = []
            if len(track) == 1:
                d0 = math.hypot(sx - track[0][1], sz - track[0][2])
                if d0 <= 120.0:
                    seg_hits.append((d0, track[0][0]))
            else:
                wide_hits: list[tuple[float, float]] = []
                for idx_t in range(len(track) - 1):
                    qa, ax, az = track[idx_t]
                    qb, bx, bz = track[idx_t + 1]
                    vx, vz = bx - ax, bz - az
                    seg_len_sq = vx * vx + vz * vz
                    if seg_len_sq < 1e-4:
                        t_proj = 0.0
                        px, pz = ax, az
                    else:
                        t_proj = max(0.0, min(1.0, ((sx - ax) * vx + (sz - az) * vz) / seg_len_sq))
                        px, pz = ax + t_proj * vx, az + t_proj * vz
                    dist = math.hypot(sx - px, sz - pz)
                    # Prevent an outgoing chord from a stationary multi-quest room cluster (e.g. q#1 == q#2 == q#4)
                    # from undercutting the room vertex distance by a few centimeters for markers inside that room.
                    if (
                        seg_len_sq > 6.25
                        and idx_t > 0
                        and t_proj < 0.45
                        and math.hypot(track[idx_t - 1][1] - ax, track[idx_t - 1][2] - az) <= 2.5
                    ):
                        d_room_vtx = math.hypot(sx - ax, sz - az)
                        if d_room_vtx <= 12.0:
                            dist = max(dist, d_room_vtx)
                    proj_q = qa + t_proj * (qb - qa)
                    if dist <= 55.0:
                        seg_hits.append((dist, proj_q))
                    elif dist <= 160.0:
                        wide_hits.append((dist, proj_q))
                # Upstream opening corridor before track[0] (even when track[0][0] == 0.0)
                qa0, ax0, az0 = track[0]
                _, bx0, bz0 = track[1]
                vx0, vz0 = bx0 - ax0, bz0 - az0
                seg0_sq = vx0 * vx0 + vz0 * vz0
                t_raw0 = ((sx - ax0) * vx0 + (sz - az0) * vz0) / max(seg0_sq, 1e-4)
                d_start = math.hypot(sx - ax0, sz - az0)
                d_end = math.hypot(sx - track[-1][1], sz - track[-1][2])
                if not seg_hits and t_raw0 < 0.0 and d_start <= 500.0 and d_start < d_end:
                    seg_hits.append((d_start, qa0 - min(0.95, d_start / 500.0)))
                elif not seg_hits:
                    # Downstream tail corridor past track[-1]
                    qan, axn, azn = track[-1]
                    _, axp, azp = track[-2]
                    vxn, vzn = axn - axp, azn - azp
                    segn_sq = vxn * vxn + vzn * vzn
                    t_rawn = ((sx - axn) * vxn + (sz - azn) * vzn) / max(segn_sq, 1e-4)
                    if t_rawn > 0.0 and d_end <= 500.0 and d_end < d_start:
                        seg_hits.append((d_end, qan + min(0.95, d_end / 500.0)))
                if not seg_hits and wide_hits:
                    seg_hits.append(min(wide_hits, key=lambda h: h[0]))
            if not seg_hits:
                continue
            min_d = min(h[0] for h in seg_hits)
            near_hits = [h for h in seg_hits if h[0] <= min_d + 18.0]
            fam_s, seq_s = story_fam_seq.get(sk, ("other", None))
            d_knots = direct_knots_by_fam.get(fam_s) or []
            chosen_hit: tuple[float, float] | None = None
            if seq_s is not None and d_knots:
                lo_bound = max((kp for ks, kp in d_knots if ks < seq_s), default=-1e9)
                eq_bound = max((kp for ks, kp in d_knots if ks == seq_s), default=-1e9)
                hi_bound = min((kp for ks, kp in d_knots if ks > seq_s), default=1e9)
                eff_lo = max(lo_bound, eq_bound)
                in_bounds = [h for h in near_hits if eff_lo - 0.05 <= h[1] <= hi_bound + 0.05]
                if in_bounds:
                    chosen_hit = min(in_bounds, key=lambda h: (round(h[0], 1), h[1]))
                else:
                    cand_hit = min(near_hits, key=lambda h: (round(h[0], 1), h[1]))
                    # Only accept an out-of-band spatial hit if it does not cross a direct quest knot
                    # from another map visit (e.g. returning to a hub map at mission epilogue).
                    if eff_lo - 0.5 <= cand_hit[1] <= hi_bound + 0.5:
                        chosen_hit = cand_hit
            else:
                chosen_hit = min(near_hits, key=lambda h: (round(h[0], 1), h[1]))
            if chosen_hit is not None:
                spatial_prog[sk] = chosen_hit[1]

        # Step B2: Sub-level quest-completion stage bounds (e.g. indie_dg004 gated on e0m0_q#13 == 3)
        sublevel_completed_quests: dict[str, set[str]] = {}
        sublevel_min_prog: dict[str, float] = {}
        if quest_track_by_lvl and quest_order_by_id:
            placed_lvls = {
                str(story_placements[sk][0]["levelId"])
                for sk in main_universe_keys
                if story_placements.get(sk) and story_placements[sk][0].get("levelId")
            }
            for sub_lvl in sorted(placed_lvls):
                if sub_lvl in quest_track_by_lvl:
                    continue
                req_qids = {q for q in _get_level_quest_gates(sub_lvl) if q in quest_order_by_id}
                if req_qids:
                    gate_ord = max(quest_order_by_id[q] for q in req_qids)
                    sublevel_completed_quests[sub_lvl] = {
                        q for q, qo in quest_order_by_id.items() if qo <= gate_ord
                    }
                    sublevel_min_prog[sub_lvl] = float(gate_ord) + 0.5
                    for sk in main_universe_keys:
                        pls_sub = story_placements.get(sk) or []
                        if pls_sub and pls_sub[0].get("levelId") == sub_lvl and sk not in direct_prog:
                            _, seq_sub = story_fam_seq.get(sk, ("other", None))
                            spatial_prog[sk] = sublevel_min_prog[sub_lvl] + (float(seq_sub) * 0.02 if seq_sub is not None else 0.0)

        # Step C: Piecewise-linear interpolation for UNANCHORED members within each numbered Story family
        # (partitioning into monotonic non-decreasing knot chains so out-of-band sub-series never invert!)
        # For direct_prog entries that also have a spatial projection, preserve the exact quest ordinal
        # while using the fractional spatial sub-progress within [q_ord, q_ord + 0.90] to order stops along the path.
        refined_direct: dict[str, float] = {}
        for sk_d, q_ord in direct_prog.items():
            sp_v = spatial_prog.get(sk_d)
            if sp_v is not None and abs(sp_v - q_ord) <= 1.25:
                sub_frac = max(0.0, min(0.90, sp_v - math.floor(sp_v))) if sp_v >= q_ord else 0.0
                refined_direct[sk_d] = q_ord + sub_frac
            else:
                refined_direct[sk_d] = q_ord
        anchor_prog: dict[str, float] = {**spatial_prog, **refined_direct}
        by_family: dict[str, list[tuple[float, str]]] = defaultdict(list)
        for sk in main_universe_keys:
            fam, seq = story_fam_seq[sk]
            if seq is not None and fam != "video":
                by_family[fam].append((seq, sk))

        computed_prog: dict[str, float] = dict(anchor_prog)
        for fam, fam_items in by_family.items():
            fam_items.sort(key=lambda pair: (pair[0], universe_rank.get(pair[1], 0)))
            knots: list[tuple[float, float]] = [
                (seq_v, anchor_prog[sk]) for seq_v, sk in fam_items if sk in anchor_prog
            ]
            if knots:
                merged_knots: list[tuple[float, float]] = []
                for sq, pv in knots:
                    if merged_knots and abs(merged_knots[-1][0] - sq) < 1e-6:
                        merged_knots[-1] = (sq, (merged_knots[-1][1] + pv) * 0.5)
                    else:
                        merged_knots.append((sq, pv))
                # Split into maximal monotonically non-decreasing sub-chains (pb >= pa - 0.1)
                mono_chains: list[list[tuple[float, float]]] = []
                for sq, pv in merged_knots:
                    placed_in_chain = False
                    for ch in mono_chains:
                        if pv >= ch[-1][1] - 0.1:
                            ch.append((sq, pv))
                            placed_in_chain = True
                            break
                    if not placed_in_chain:
                        mono_chains.append([(sq, pv)])
                for seq_v, sk in fam_items:
                    if sk in computed_prog:
                        continue
                    active_chain = min(
                        mono_chains,
                        key=lambda ch: min(abs(seq_v - ks) for ks, _ in ch),
                    )
                    if len(active_chain) >= 2 and active_chain[-1][0] > active_chain[0][0]:
                        slope = max(
                            0.12,
                            (active_chain[-1][1] - active_chain[0][1]) / (active_chain[-1][0] - active_chain[0][0]),
                        )
                    else:
                        slope = 0.15 if len(mono_chains) > 1 else max(0.25, max_q_ord / max(fam_items[-1][0], 1.0))
                    if seq_v <= active_chain[0][0]:
                        s0, p0 = active_chain[0]
                        if s0 > 1.0 and p0 > 0.05 and len(mono_chains) == 1:
                            computed_prog[sk] = max(-0.98, p0 * ((seq_v - 0.8) / max(s0 - 0.8, 0.2)))
                        else:
                            computed_prog[sk] = max(-0.98, p0 - (s0 - seq_v) * min(slope, 0.2))
                    elif seq_v >= active_chain[-1][0]:
                        sn, pn = active_chain[-1]
                        computed_prog[sk] = pn + (seq_v - sn) * slope
                    else:
                        for ki in range(len(active_chain) - 1):
                            sa, pa = active_chain[ki]
                            sb, pb = active_chain[ki + 1]
                            if sa <= seq_v <= sb:
                                frac_k = (seq_v - sa) / max(sb - sa, 1e-6)
                                computed_prog[sk] = pa + frac_k * max(0.0, pb - pa)
                                break
            else:
                # Unanchored family: spread proportionally across `[0, max_q_ord]` by sequence rank
                n_fam = len(fam_items)
                for idx_f, (seq_v, sk) in enumerate(fam_items):
                    if n_fam == 1:
                        # Single opening cutscene/blackscreen with seq 1 starts at mission prologue; otherwise mid-mission
                        min_existing = min(computed_prog.values(), default=0.05)
                        computed_prog[sk] = min(0.05, min_existing - 0.02) if seq_v <= 1.0 and fam in {"cutscene", "black", "dlg"} else max_q_ord * 0.5
                    else:
                        computed_prog[sk] = (idx_f / (n_fam - 1)) * max_q_ord

        # Step D: Pair `video_*` and `attachedTo` / chained companions right beside their host Story!
        for sk in main_universe_keys:
            if sk in computed_prog:
                continue
            # Match `video_cs_video_dlg_e1m2_1` or `video_remotecomm_e1m2_1` to its companion story key
            matched_host = None
            for cand_host in main_universe_keys:
                if cand_host != sk and cand_host in computed_prog and sk.endswith(cand_host):
                    matched_host = cand_host
                    break
            if matched_host:
                computed_prog[sk] = computed_prog[matched_host] + 0.01
                continue
            # Propagate from upstream/downstream chain neighbors
            nb_progs = [
                computed_prog[p_k] + 0.02
                for p_k, _ in chain_in.get(sk, [])
                if p_k in computed_prog
            ] + [
                computed_prog[c_k] - 0.02
                for c_k, _ in chain_out.get(sk, [])
                if c_k in computed_prog
            ]
            if nb_progs:
                computed_prog[sk] = sum(nb_progs) / len(nb_progs)
            else:
                u_i = universe_rank.get(sk, 0)
                computed_prog[sk] = (u_i / max(len(universe_keys) - 1, 1)) * max_q_ord

        FAMILY_TIE_ORDER = {
            "black": 0,
            "cutscene": 1,
            "dlg": 2,
            "remotecomm": 3,
            "video": 4,
            "radio": 5,
            "sns": 6,
        }

        def _natural_key_tuple(sk: str) -> tuple[float, int, float, int, str]:
            fam, seq_v = story_fam_seq.get(sk, ("other", None))
            prog_v = round(float(computed_prog.get(sk, 0.0)), 4)
            fam_rank = FAMILY_TIE_ORDER.get(fam, 7)
            u_idx = universe_rank.get(sk, 999999)
            return (prog_v, fam_rank, seq_v if seq_v is not None else 9999.0, u_idx, sk)

        # Build cycle-free DAG over `source_edges` (prioritizing strong causal edges first)
        EDGE_KIND_PRIO = {
            "attachedTo": 0,
            "dialogTree": 1,
            "dialogFinish": 2,
            "levelscriptChain": 3,
            "questSequence": 4,
            "questPrev": 5,
            "timeline": 6,
            "levelscriptFileOrder": 7,
            "levelscriptCrossFileOrder": 8,
        }
        sorted_src_edges = sorted(
            [(u, v, k) for u, v, k in source_edges if u in main_set and v in main_set and u != v],
            key=lambda item: EDGE_KIND_PRIO.get(item[2], 9),
        )
        in_deg: dict[str, int] = {sk: 0 for sk in main_universe_keys}
        dag_out: dict[str, list[str]] = defaultdict(list)
        seen_dag_edges: set[tuple[str, str]] = set()

        def _can_reach(src_node: str, dst_node: str) -> bool:
            stack = [src_node]
            vis = {src_node}
            while stack:
                cur_n = stack.pop()
                if cur_n == dst_node:
                    return True
                for nxt_n in dag_out.get(cur_n, ()):
                    if nxt_n not in vis:
                        vis.add(nxt_n)
                        stack.append(nxt_n)
            return False

        STRONG_CAUSAL_KINDS = {
            "attachedTo", "dialogTree", "dialogFinish",
            "levelscriptChain", "questSequence", "questPrev", "timeline",
        }
        strong_dag_edges: set[tuple[str, str]] = set()

        def _story_pos_xy(sk_p: str) -> tuple[str, float, float] | None:
            pls_p = story_placements.get(sk_p) or []
            if not pls_p:
                return None
            p0 = pls_p[0]
            pos_p = p0.get("position") or {}
            if pos_p.get("x") is None or pos_p.get("z") is None:
                return None
            return (str(p0.get("levelId") or ""), float(pos_p["x"]), float(pos_p["z"]))

        for u, v, kind in sorted_src_edges:
            if (u, v) in seen_dag_edges or _can_reach(v, u):
                continue
            # Do not let file-declaration order override spatial progression along the Quest Polyline
            if kind == "levelscriptCrossFileOrder":
                if u in computed_prog and v in computed_prog and computed_prog[u] > computed_prog[v] + 0.05:
                    continue
            elif kind == "levelscriptFileOrder":
                if u in spatial_prog and v in spatial_prog and spatial_prog[u] > spatial_prog[v] + 0.05:
                    pu, pv = _story_pos_xy(u), _story_pos_xy(v)
                    if pu and pv and pu[0] == pv[0] and math.hypot(pu[1] - pv[1], pu[2] - pv[2]) > 8.0:
                        continue
            seen_dag_edges.add((u, v))
            if kind in STRONG_CAUSAL_KINDS:
                strong_dag_edges.add((u, v))
            dag_out[u].append(v)
            in_deg[v] += 1

        # Propagate upper progress bounds backwards across strong causal DAG edges so an opening chain
        # root (e.g. cutscene_e0m2_1 -> ... -> dlg_e0m2_1) is never delayed past an unrelated later scene.
        for _ in range(8):
            changed_ub = False
            for u_s, v_s in strong_dag_edges:
                if u_s in computed_prog and v_s in computed_prog and computed_prog[u_s] > computed_prog[v_s] - 0.002:
                    computed_prog[u_s] = computed_prog[v_s] - 0.002
                    changed_ub = True
            if not changed_ub:
                break

        import heapq
        ready_heap: list[tuple[tuple[float, int, float, int, str], str]] = [
            (_natural_key_tuple(sk), sk) for sk in main_universe_keys if in_deg[sk] == 0
        ]
        heapq.heapify(ready_heap)
        active_keys: list[str] = []
        placed_in_order: set[str] = set()
        while ready_heap:
            _prio, curr_k = heapq.heappop(ready_heap)
            if curr_k in placed_in_order:
                continue
            placed_in_order.add(curr_k)
            active_keys.append(curr_k)
            for nxt_k in dag_out.get(curr_k, []):
                in_deg[nxt_k] -= 1
                if in_deg[nxt_k] == 0:
                    heapq.heappush(ready_heap, (_natural_key_tuple(nxt_k), nxt_k))
        if len(active_keys) < len(main_universe_keys):
            rem = [sk for sk in main_universe_keys if sk not in placed_in_order]
            rem.sort(key=_natural_key_tuple)
            active_keys.extend(rem)

        # Step E: Local spatial path refinement for contiguous same-level unordered runs
        # (e.g. parallel tombstones or multi-trigger quest clusters with no strong causal DAG edges between them).
        def _path_len(seq_keys: list[str], prev_xy: tuple[float, float] | None, next_xy: tuple[float, float] | None) -> float:
            pts_l = [(_story_pos_xy(k)[1], _story_pos_xy(k)[2]) for k in seq_keys]  # type: ignore[index]
            total = 0.0
            if prev_xy is not None:
                total += math.hypot(pts_l[0][0] - prev_xy[0], pts_l[0][1] - prev_xy[1])
            for ii in range(len(pts_l) - 1):
                total += math.hypot(pts_l[ii + 1][0] - pts_l[ii][0], pts_l[ii + 1][1] - pts_l[ii][1])
            if next_xy is not None:
                total += math.hypot(next_xy[0] - pts_l[-1][0], next_xy[1] - pts_l[-1][1])
            return total

        run_i = 0
        while run_i < len(active_keys):
            p_start = _story_pos_xy(active_keys[run_i])
            if p_start is None:
                run_i += 1
                continue
            run_lvl = p_start[0]
            q_bucket = int(round(computed_prog.get(active_keys[run_i], 0.0)))
            run_j = run_i + 1
            while run_j < len(active_keys):
                pj = _story_pos_xy(active_keys[run_j])
                if pj is None or pj[0] != run_lvl:
                    break
                if int(round(computed_prog.get(active_keys[run_j], 0.0))) != q_bucket:
                    break
                # Stop run if any strong causal edge exists between earlier run members and run_j
                has_strong = any(
                    (active_keys[kk], active_keys[run_j]) in strong_dag_edges
                    or (active_keys[run_j], active_keys[kk]) in strong_dag_edges
                    for kk in range(run_i, run_j)
                )
                if has_strong:
                    break
                run_j += 1
            if run_j - run_i >= 3:
                seg = active_keys[run_i:run_j]
                prev_xy = None
                for kk in range(run_i - 1, -1, -1):
                    pk = _story_pos_xy(active_keys[kk])
                    if pk and pk[0] == run_lvl:
                        prev_xy = (pk[1], pk[2])
                        break
                next_xy = None
                for kk in range(run_j, len(active_keys)):
                    pk = _story_pos_xy(active_keys[kk])
                    if pk and pk[0] == run_lvl:
                        next_xy = (pk[1], pk[2])
                        break
                # Greedy nearest-neighbor from prev_xy (or from first item if no prev_xy)
                remaining = list(seg)
                ordered: list[str] = []
                cur_xy = prev_xy
                if cur_xy is None:
                    first_k = remaining.pop(0)
                    ordered.append(first_k)
                    pf = _story_pos_xy(first_k)
                    cur_xy = (pf[1], pf[2])  # type: ignore[index]
                while remaining:
                    best_k = min(
                        remaining,
                        key=lambda k: math.hypot(_story_pos_xy(k)[1] - cur_xy[0], _story_pos_xy(k)[2] - cur_xy[1]),  # type: ignore[index]
                    )
                    remaining.remove(best_k)
                    ordered.append(best_k)
                    pb = _story_pos_xy(best_k)
                    cur_xy = (pb[1], pb[2])  # type: ignore[index]
                old_len = _path_len(seg, prev_xy, next_xy)
                new_len = _path_len(ordered, prev_xy, next_xy)
                if new_len + 15.0 < old_len and new_len < old_len * 0.90:
                    active_keys[run_i:run_j] = ordered
            run_i = run_j

        # Tier 4c: For any Story with an explicit story_source_links owner.levelId on a level
        # that already hosts spatial points for this mission, anchor onto the nearest chronological
        # placed neighbor on that level so MissionRuntimeAsset radios/dialogs appear on the map!
        for idx_k, sk in enumerate(active_keys):
            if story_placements.get(sk):
                continue
            entry = entries_by_key.get(sk) or {}
            if entry.get("d") == "sns":
                continue
            cand_lvls = source_link_levels_by_story.get(sk) or []
            if not cand_lvls:
                continue
            target_lvl = cand_lvls[0]
            # Find nearest preceding or succeeding placed step on target_lvl, else first quest pin on target_lvl
            chosen_anchor: tuple[str, dict[str, Any]] | None = None
            for delta in range(1, len(active_keys)):
                for cand_idx in (idx_k - delta, idx_k + delta):
                    if 0 <= cand_idx < len(active_keys):
                        nb_k = active_keys[cand_idx]
                        for pl in story_placements.get(nb_k, []):
                            if pl.get("levelId") == target_lvl and pl.get("position"):
                                chosen_anchor = (nb_k, pl)
                                break
                    if chosen_anchor:
                        break
                if chosen_anchor:
                    break
            if chosen_anchor is not None:
                nb_k, pl = chosen_anchor
                story_placements[sk] = [{
                    "placementTier": "chained_anchor",
                    "evidenceGrade": "conditional",
                    "levelId": target_lvl,
                    "position": pl["position"],
                    "shape": None,
                    "anchorStoryKey": nb_k,
                    "chainKind": "missionRuntimeLevel",
                    "evidence": f"MissionRuntimeAsset level binding ({target_lvl}), grouped at adjacent step {nb_k}",
                }]
            else:
                lvl_qps = [
                    qp
                    for qnode in quest_nodes_by_id.values()
                    for qp in (qnode.get("points") or [])
                    if qp.get("levelId") == target_lvl and qp.get("position")
                ]
                if lvl_qps:
                    story_placements[sk] = [{
                        "placementTier": "quest_anchor",
                        "evidenceGrade": "conditional",
                        "levelId": target_lvl,
                        "questId": lvl_qps[0]["questId"],
                        "position": lvl_qps[0]["position"],
                        "shape": None,
                        "evidence": f"MissionRuntimeAsset level binding ({target_lvl}) anchored at mission entry quest {lvl_qps[0]['questId']}",
                    }]

        unused_keys: list[str] = list(unreferenced_unused_keys)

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
        for sk in [*active_keys, *ambient_keys]:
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
            "variantMissions": sorted(variant_missions),
            "activeKeys": active_keys,
            "ambientKeys": ambient_keys,
            "unusedKeys": unused_keys,
            "placements": story_placements,
            "questNodes": quest_nodes_by_id,
            "questOrder": quest_order_by_id,
            "questEdges": quest_edges,
            "questBindings": quest_story_bindings,
            "spatialProg": spatial_prog,
            "sublevelCompletedQuests": sublevel_completed_quests,
            "scriptRefs": script_refs_by_story,
            "hasSourcePath": _has_source_path,
            "directSourcePairs": direct_source_pairs,
            "touchedLevels": touched_levels,
            "usesManualOrder": False,
        }

    # 6. Project per-level story_flow/<levelId>.json payloads
    cinematic_assets = _index_cinematic_text_assets(export_root)
    envelopes_by_level: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for (elvl, esid), einfo in sorted(envelopes.items()):
        envelopes_by_level[elvl].append((esid, einfo))
    level_scene_specs = _load_level_scene_state_specs(export_root, sorted(map_payloads.keys()))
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
        lvl_spec = level_scene_specs.get(lvl)
        lvl_scripts = envelopes_by_level.get(lvl, [])
        lvl_entities = map_entities_by_level.get(lvl) or {}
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
            quest_order = model["questOrder"]
            quest_by_ord = {ord_v: qid for qid, ord_v in quest_order.items()}
            ordered_q_ords = sorted(quest_by_ord.keys())
            quest_bindings = model["questBindings"]
            spatial_prog = model.get("spatialProg") or {}
            script_refs = model["scriptRefs"]
            variant_set = set(model.get("variantMissions") or [mid])
            def _mission_state_at(q_mid: str) -> int:
                return preview_mission_state(mid, q_mid, variant_set)

            def _make_quest_state_fn(cur_q_ord: int | None, completed_extra: set[str] | None = None):
                def _quest_state_at(qid: str) -> int:
                    if completed_extra and qid in completed_extra:
                        return 3  # Completed
                    if qid in quest_order:
                        if cur_q_ord is None:
                            return 0
                        q_o = quest_order[qid]
                        if q_o < cur_q_ord:
                            return 3  # Completed
                        if q_o == cur_q_ord:
                            return 2  # Processing
                        return 0
                    prefix_m = qid.split("_", 1)[0] if "_" in qid else ""
                    if prefix_m:
                        m_st = _mission_state_at(prefix_m)
                        if m_st == 3:
                            return 3
                    return 0

                return _quest_state_at

            def _eval_lvl_states(
                cur_q_ord: int | None,
                overrides: dict[str, bool],
                completed_extra: set[str] | None = None,
            ) -> list[dict[str, Any]]:
                if not lvl_spec:
                    return []
                _quest_state_at = _make_quest_state_fn(cur_q_ord, completed_extra)

                active_names: dict[str, int] = {}
                for crow in lvl_spec["conditions"]:
                    sname = crow["stateName"]
                    if eval_condition_node(
                        crow["condition"],
                        quest_state_fn=_quest_state_at,
                        mission_state_fn=_mission_state_at,
                        map_vars=lvl_spec["defaultMapVars"],
                        global_vars=lvl_spec["defaultGlobalVars"],
                    ):
                        active_names[sname] = lvl_spec["states"][sname]
                for ov_name, ov_en in overrides.items():
                    if ov_name in lvl_spec["states"]:
                        if ov_en:
                            active_names[ov_name] = lvl_spec["states"][ov_name]
                        else:
                            active_names.pop(ov_name, None)
                # If a scene has states with NO conditions at all (e.g. indie_dg006), default to index 0
                if not active_names and not lvl_spec["conditions"] and lvl_spec["states"]:
                    first_name = min(lvl_spec["states"].items(), key=lambda kv: kv[1])[0]
                    active_names[first_name] = lvl_spec["states"][first_name]
                return [{"name": k, "index": v} for k, v in sorted(active_names.items(), key=lambda kv: kv[1])]

            # Collect mission-relevant quest-gated ShowSceneDecoration rules on this level
            mission_script_ids = {
                str(sref["scriptId"])
                for sk_m in active_keys
                for sref in (script_refs.get(sk_m) or [])
                if sref.get("levelId") == lvl and sref.get("scriptId")
            } | {
                str(pl["scriptId"])
                for sk_m in active_keys
                for pl in (placements.get(sk_m) or [])
                if pl.get("levelId") == lvl and pl.get("scriptId")
            }
            mission_quest_decor_rules: list[dict[str, Any]] = []
            for esid, einfo in lvl_scripts:
                for rule in einfo.get("questDecorRules") or []:
                    rq: set[str] = set()
                    rm: set[str] = set()
                    _collect_guard_ids(rule["guard"], rq, rm)
                    if rq or rm:
                        q_prefixes = {q.split("_", 1)[0] for q in rq if "_" in q}
                        if (rq & set(quest_order)) or (q_prefixes & variant_set) or (rm & variant_set):
                            mission_quest_decor_rules.append({**rule, "_scriptId": esid})
                    elif esid in mission_script_ids:
                        mission_quest_decor_rules.append({**rule, "_scriptId": esid})

            # Bind pure LevelSequence scripts (e.g. levelseq_e0m0_watchtowerhitandfall) that have no Story ID
            # of their own to the nearest local spatial step along the mission route (within 65 m)
            seq_prefix = f"levelseq_{mid.lower()}_"
            extra_step_scripts: dict[int, list[str]] = defaultdict(list)
            placed_step_coords: list[tuple[int, float, float]] = []
            for idx_s, sk_s in enumerate(active_keys, 1):
                lpl = next((p for p in (placements.get(sk_s) or []) if p.get("levelId") == lvl and p.get("position")), None)
                if lpl and lpl["position"].get("x") is not None and lpl["position"].get("z") is not None:
                    placed_step_coords.append((idx_s, float(lpl["position"]["x"]), float(lpl["position"]["z"])))
            if placed_step_coords:
                for esid, einfo in lvl_scripts:
                    if esid in mission_script_ids:
                        continue
                    lseqs = [sq for sq in (einfo.get("levelSeqIds") or []) if sq.lower().startswith(seq_prefix)]
                    if not lseqs or (not einfo.get("eventDecorEffects") and not any(cinematic_assets.get(sq.casefold()) for sq in lseqs)):
                        continue
                    # Compute local trigger volume / startShape centroid (excluding broad activeShapes)
                    tv_pts = [s["position"] for sh_list in (einfo.get("triggerVolumes") or {}).values() for s in sh_list if s.get("position")]
                    st_pts = [s["position"] for s in (einfo.get("startShapes") or []) if s.get("position")]
                    rk_pts = [
                        lvl_entities[f"world:{wid}"]["position"]
                        for wid in (einfo.get("riskWorldIds") or [])
                        if f"world:{wid}" in lvl_entities and lvl_entities[f"world:{wid}"].get("position")
                    ] or list(einfo.get("ldRiskPositions") or [])
                    anchor_pos = _centroid(tv_pts or st_pts or rk_pts)
                    if not anchor_pos or anchor_pos.get("x") is None or anchor_pos.get("z") is None:
                        continue
                    ax, az = float(anchor_pos["x"]), float(anchor_pos["z"])
                    best_step, best_d = min(
                        ((st_i, math.hypot(ax - sx, az - sz)) for st_i, sx, sz in placed_step_coords),
                        key=lambda item: item[1],
                    )
                    if best_d <= 65.0:
                        extra_step_scripts[best_step].append(esid)

            script_first_step: dict[str, int] = {}
            for idx_s, sk_s in enumerate(active_keys, 1):
                for plvl, psid, _pw in ls_playback_by_story.get(sk_s) or []:
                    if plvl == lvl:
                        script_first_step.setdefault(str(psid), idx_s)
                for pl_item in placements.get(sk_s) or []:
                    if pl_item.get("levelId") == lvl and pl_item.get("scriptId"):
                        script_first_step.setdefault(str(pl_item["scriptId"]), idx_s)
                for sref in script_refs.get(sk_s) or []:
                    if sref.get("levelId") == lvl and sref.get("scriptId"):
                        script_first_step.setdefault(str(sref["scriptId"]), idx_s)
                for extra_sid in extra_step_scripts.get(idx_s, ()):
                    script_first_step.setdefault(str(extra_sid), idx_s)

            # Detect quests of this mission/variants referenced in MapConfig conditions
            terminal_q_ord = max(quest_order.values()) if quest_order else None
            terminal_q_ids = {
                q for q, ord_v in quest_order.items() if terminal_q_ord is not None and ord_v == terminal_q_ord
            }
            if lvl_spec:
                def _collect_cond_quests(cnode: Any, acc: set[str]) -> None:
                    if not isinstance(cnode, dict):
                        return
                    if cnode.get("questId"):
                        acc.add(str(cnode["questId"]))
                    for sub_c in cnode.get("subConditions") or []:
                        _collect_cond_quests(sub_c, acc)

                cond_qids: set[str] = set()
                for crow in lvl_spec["conditions"]:
                    _collect_cond_quests(crow["condition"], cond_qids)
                for cqid in cond_qids:
                    if "_" in cqid and cqid.split("_", 1)[0] in variant_set:
                        terminal_q_ids.add(cqid)

            steps_out: list[dict[str, Any]] = []
            running_q_ord: int | None = min(quest_order.values()) if quest_order else None
            running_active_qid: str = (
                min(quest_order.items(), key=lambda kv: kv[1])[0] if quest_order else ""
            )
            extra_script_ids = {s for sl in extra_step_scripts.values() for s in sl}
            pre_seq_post_uids: dict[str, set[str]] = {}
            for esid, einfo in lvl_scripts:
                if esid not in mission_script_ids and esid not in extra_script_ids:
                    continue
                post_uids_set = {
                    str(ed["uid"])
                    for ed in (einfo.get("eventDecorEffects") or [])
                    if isinstance(ed, dict) and ed.get("visible") and ed.get("uid")
                }
                for pre_sq in einfo.get("initPreSeqIds") or []:
                    pre_seq_post_uids.setdefault(str(pre_sq), set()).update(post_uids_set)

            running_overrides: dict[str, bool] = {}
            latched_event_decor: dict[str, int] = {f"seq:{sq}": 1 for sq in pre_seq_post_uids}
            prev_decor_map: dict[str, int] | None = dict(latched_event_decor) if pre_seq_post_uids else None
            prev_state_names: list[str] | None = None
            total_active_keys = len(active_keys)
            sublevel_completed_map: dict[str, set[str]] = model.get("sublevelCompletedQuests") or {}
            entered_sublevel_done: set[str] = set()

            for idx_step, sk in enumerate(active_keys, 1):
                entry = entries_by_key.get(sk) or {}
                pls = placements.get(sk) or []
                local_pl = next((p for p in pls if p.get("levelId") == lvl), None)
                other_pl = next((p for p in pls if p.get("levelId") and p.get("levelId") != lvl), None)
                step_lvl_hint = str((local_pl or other_pl or {}).get("levelId") or "")
                if step_lvl_hint and step_lvl_hint in sublevel_completed_map:
                    entered_sublevel_done.update(sublevel_completed_map[step_lvl_hint])
                pre_step_latched = dict(latched_event_decor)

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
                if sk in radio_triggers_by_key:
                    step_row["radioTrigger"] = radio_triggers_by_key[sk]
                qids = sorted(
                    set(quest_bindings.get(sk) or []),
                    key=lambda q: (quest_order.get(q, 999999), q),
                )
                if qids:
                    step_row["questIds"] = qids
                    known_q = [q for q in qids if q in quest_order]
                    if known_q:
                        best_q = max(known_q, key=lambda q: quest_order[q])
                        if running_q_ord is None or quest_order[best_q] >= running_q_ord:
                            running_q_ord = quest_order[best_q]
                            running_active_qid = best_q
                    elif not running_active_qid:
                        running_active_qid = qids[0]
                elif sk in spatial_prog and ordered_q_ords:
                    # Each quest tracking point qo marks the completion target of quest qo:
                    # once spatial progression passes qo (+0.08 tolerance), quest qo is completed
                    # and the next quest segment becomes active.
                    sp_v = float(spatial_prog[sk])
                    upcoming = [qo for qo in ordered_q_ords if qo >= sp_v - 0.08]
                    best_ord = upcoming[0] if upcoming else ordered_q_ords[-1]
                    if running_q_ord is None or best_ord > running_q_ord:
                        running_q_ord = best_ord
                        running_active_qid = quest_by_ord[best_ord]
                if running_active_qid:
                    step_row["activeQuestId"] = running_active_qid

                # Collect script-driven dynamic scene mutations, event decorations, and director cameras on this step
                step_mutations: list[dict[str, Any]] = []
                seen_mut_scripts: set[tuple[str, str]] = set()
                # Primary playback scripts (PlayCutscene / PlayDialog / local placement / bound LevelSeq)
                primary_scripts: list[tuple[str, str]] = []
                for plvl, psid, _pw in ls_playback_by_story.get(sk) or []:
                    primary_scripts.append((str(plvl), str(psid)))
                if local_pl and local_pl.get("scriptId"):
                    primary_scripts.append((lvl, str(local_pl["scriptId"])))
                for extra_sid in extra_step_scripts.get(idx_step, ()):
                    primary_scripts.append((lvl, extra_sid))
                primary_set = set(primary_scripts)

                cand_scripts: list[tuple[str, str]] = list(primary_scripts)
                for sref in script_refs.get(sk) or []:
                    if sref.get("levelId") and sref.get("scriptId"):
                        cand_scripts.append((str(sref["levelId"]), str(sref["scriptId"])))

                step_seq_ids: list[str] = [sk]
                seen_step_scripts: set[tuple[str, str]] = set()
                for slvl, ssid in cand_scripts:
                    if (slvl, ssid) in seen_step_scripts:
                        continue
                    seen_step_scripts.add((slvl, ssid))
                    env_info = envelopes.get((slvl, ssid))
                    if not env_info:
                        continue
                    chain_map = env_info.get("storyChainEffects") or {}
                    has_specific_chain_fx = any((v.get("decor") or v.get("seqs")) for v in chain_map.values())
                    if has_specific_chain_fx and sk in chain_map:
                        my_fx = chain_map[sk]
                        if not (my_fx.get("decor") or my_fx.get("seqs")):
                            # Another header chain in this multi-story script owns the decoration/sequence effects;
                            # do not trigger them early on this step or mark the script's unclaimed mutations consumed.
                            continue
                        if slvl == lvl and (slvl, ssid) in primary_set:
                            for ed in my_fx.get("decor") or []:
                                latched_event_decor[ed["uid"]] = 1 if ed["visible"] else 0
                            for sq_id in my_fx.get("seqs") or []:
                                if sq_id not in step_seq_ids:
                                    step_seq_ids.append(sq_id)
                        if (slvl, ssid) not in seen_mut_scripts:
                            seen_mut_scripts.add((slvl, ssid))
                            for mut in env_info.get("sceneMutations") or []:
                                if mut["kind"] == "override_scene_state" and slvl == lvl:
                                    running_overrides[mut["stateName"]] = mut["enable"]
                                if mut not in step_mutations:
                                    step_mutations.append(mut)
                            if slvl == lvl and (slvl, ssid) in primary_set:
                                for ed in env_info.get("unclaimedDecorEffects") or []:
                                    latched_event_decor[ed["uid"]] = 1 if ed["visible"] else 0
                                for sq_id in env_info.get("unclaimedSeqIds") or []:
                                    if sq_id not in step_seq_ids:
                                        step_seq_ids.append(sq_id)
                        continue
                    if (slvl, ssid) in seen_mut_scripts:
                        continue
                    seen_mut_scripts.add((slvl, ssid))
                    for mut in env_info.get("sceneMutations") or []:
                        if mut["kind"] == "override_scene_state" and slvl == lvl:
                            running_overrides[mut["stateName"]] = mut["enable"]
                        if mut not in step_mutations:
                            step_mutations.append(mut)
                    if slvl == lvl and (slvl, ssid) in primary_set:
                        for ed in env_info.get("eventDecorEffects") or []:
                            latched_event_decor[ed["uid"]] = 1 if ed["visible"] else 0
                        for sq_id in env_info.get("levelSeqIds") or []:
                            if sq_id not in step_seq_ids:
                                step_seq_ids.append(sq_id)
                if step_mutations:
                    step_row["sceneChanges"] = step_mutations

                # Resolve authored director camera & narrative scene tags from Unity TextAsset
                sk_tail = re.sub(r"^(?:cutscene|dlg|radio|misc_dlg)_[a-z0-9]+_", "", sk.lower())
                sk_tail = re.sub(r"cam$", "", sk_tail)
                best_cam_score = -1
                chosen_cam: dict[str, Any] | None = None
                step_scene_tags: list[str] = []
                for sq_id in step_seq_ids:
                    c_meta = cinematic_assets.get(sq_id.casefold())
                    if not c_meta:
                        continue
                    for tg in c_meta.get("tags") or []:
                        if tg not in step_scene_tags:
                            step_scene_tags.append(tg)
                    if c_meta.get("cam"):
                        sq_low = sq_id.lower()
                        score = (
                            10 if sq_low == sk.lower() else
                            6 if (len(sk_tail) >= 4 and sk_tail in sq_low) else
                            1
                        )
                        if score > best_cam_score:
                            best_cam_score = score
                            chosen_cam = dict(c_meta["cam"])
                            if c_meta.get("audioEvents"):
                                chosen_cam["audioEvents"] = c_meta["audioEvents"]
                if chosen_cam is not None:
                    if step_scene_tags:
                        chosen_cam["label"] = " · ".join(step_scene_tags)
                    step_row["directorCam"] = chosen_cam
                if step_scene_tags:
                    step_row["sceneTags"] = step_scene_tags
                    if re.match(r"^root\s+\d+,", str(step_row.get("preview") or "")):
                        step_row["preview"] = " · ".join(step_scene_tags)
                elif re.match(r"^root\s+\d+,", str(step_row.get("preview") or "")):
                    step_row["preview"] = ""

                # On the final step of a multi-step mission, evaluate terminal quest completion so
                # end-of-mission scene shifts (e.g. e1m2_q#6 rainy->sunny, e1m9d5_q#1 construction->default,
                # c37m2d5_q#14 war->after) appear at the closing climax step!
                extra_done_set: set[str] = set(entered_sublevel_done)
                if total_active_keys >= 2 and idx_step == total_active_keys and terminal_q_ids:
                    extra_done_set.update(terminal_q_ids)
                extra_done = extra_done_set or None
                step_quest_fn = _make_quest_state_fn(running_q_ord, extra_done)
                completed_qids = sorted(
                    q for q in quest_order if step_quest_fn(q) == 3
                )
                if completed_qids:
                    step_row["completedQuestIds"] = completed_qids

                # Evaluate cumulative DynamicStreaming script decoration state (`activeDecor`) at this step.
                # 1. Unguarded `const` OnScriptActive rules apply only once their hosting script is active
                #    (`idx_step >= script_first_step[esid]`), and BEFORE explicit quest-gated rules.
                # 2. Explicit `quest` rules evaluate second and clear stale event latches when turning an entity OFF.
                # 3. Steps that themselves trigger a `LoadLevelSequence` collapse (`pre_sq` 1 -> 0) publish
                #    BOTH pre-collapse `activeDecor` (initial state during cutscene) AND `postActiveDecor`
                #    (collapsed state after cutscene, latched onto all subsequent steps).
                step_seq_low = {s.lower() for s in step_seq_ids}
                triggered_pre_seqs: list[str] = []
                for pre_sq, post_uids_set in pre_seq_post_uids.items():
                    was_on = pre_step_latched.get(f"seq:{pre_sq}") == 1
                    now_off = pre_sq.lower() in step_seq_low or any(latched_event_decor.get(u) == 1 for u in post_uids_set)
                    if now_off:
                        latched_event_decor[f"seq:{pre_sq}"] = 0
                        if was_on:
                            triggered_pre_seqs.append(pre_sq)

                base_quest_decor: dict[str, int] = {}
                for rule in mission_quest_decor_rules:
                    if rule.get("guardKind") != "const":
                        continue
                    r_sid = str(rule.get("_scriptId") or "")
                    if r_sid in script_first_step and idx_step < script_first_step[r_sid]:
                        continue
                    if _eval_decor_guard(rule["guard"], step_quest_fn, _mission_state_at):
                        base_quest_decor[rule["uid"]] = 1 if rule["visible"] else 0
                for rule in mission_quest_decor_rules:
                    if rule.get("guardKind") == "const":
                        continue
                    if _eval_decor_guard(rule["guard"], step_quest_fn, _mission_state_at):
                        vis_i = 1 if rule["visible"] else 0
                        base_quest_decor[rule["uid"]] = vis_i
                        if vis_i == 0 and latched_event_decor.get(rule["uid"]) == 1:
                            latched_event_decor.pop(rule["uid"], None)
                            pre_step_latched.pop(rule["uid"], None)

                post_decor_map: dict[str, int] = dict(base_quest_decor)
                post_decor_map.update(latched_event_decor)
                for pre_sq, post_uids_set in pre_seq_post_uids.items():
                    if any(post_decor_map.get(u) == 1 for u in post_uids_set):
                        post_decor_map[f"seq:{pre_sq}"] = 0

                if triggered_pre_seqs:
                    pre_decor_map: dict[str, int] = dict(base_quest_decor)
                    pre_decor_map.update(pre_step_latched)
                    for pre_sq in triggered_pre_seqs:
                        pre_decor_map[f"seq:{pre_sq}"] = 1
                        for pu in pre_seq_post_uids.get(pre_sq, ()):
                            if pre_step_latched.get(pu) != 1:
                                pre_decor_map[pu] = 0
                    step_row["activeDecor"] = dict(sorted(pre_decor_map.items()))
                    step_row["postActiveDecor"] = dict(sorted(post_decor_map.items()))
                    cur_decor_map = post_decor_map
                else:
                    cur_decor_map = post_decor_map
                    if cur_decor_map:
                        step_row["activeDecor"] = dict(sorted(cur_decor_map.items()))

                if prev_decor_map is not None and cur_decor_map != prev_decor_map:
                    shown_uids = sorted(
                        uid for uid, v in cur_decor_map.items()
                        if v == 1 and prev_decor_map.get(uid, 0) != 1
                    )
                    hidden_uids = sorted(
                        uid for uid, v in cur_decor_map.items()
                        if v == 0 and prev_decor_map.get(uid, -1) == 1
                    ) + sorted(
                        uid for uid, pv in prev_decor_map.items()
                        if pv == 1 and uid not in cur_decor_map
                    )
                    if shown_uids or hidden_uids:
                        step_row["decorTransition"] = {
                            "shown": shown_uids,
                            "hidden": sorted(set(hidden_uids)),
                            **({"hasPrePost": True, "transitionRatio": 0.7} if triggered_pre_seqs else {}),
                            **({"tags": step_scene_tags} if step_scene_tags else {}),
                        }
                elif prev_decor_map is None and latched_event_decor:
                    shown_init = sorted(uid for uid, v in latched_event_decor.items() if v == 1)
                    if shown_init:
                        step_row["decorTransition"] = {
                            "shown": shown_init,
                            "hidden": [],
                            **({"tags": step_scene_tags} if step_scene_tags else {}),
                        }
                prev_decor_map = cur_decor_map

                cur_states = _eval_lvl_states(running_q_ord, running_overrides, extra_done)
                if cur_states:
                    step_row["activeSceneStates"] = cur_states
                cur_state_names = [s["name"] for s in cur_states]
                if prev_state_names is not None and cur_state_names != prev_state_names:
                    added = [n for n in cur_state_names if n not in prev_state_names]
                    removed = [n for n in prev_state_names if n not in cur_state_names]
                    step_row["sceneTransition"] = {
                        "added": added,
                        "removed": removed,
                        "questId": next(iter(sorted(terminal_q_ids)), running_active_qid) if extra_done else running_active_qid,
                    }
                prev_state_names = cur_state_names

                if local_pl is not None:
                    step_row.update({
                        "placementTier": local_pl["placementTier"],
                        "evidenceGrade": local_pl["evidenceGrade"],
                        "levelId": lvl,
                        "position": local_pl["position"],
                        "evidence": local_pl["evidence"],
                    })
                    for opt_k in ("speakerPreview", "markerIdentity", "markerKind", "markerSubKind", "scriptId", "envelopeKind", "questId", "anchorStoryKey", "chainKind", "sourcePath"):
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

            # When a cutscene closes a quest and the immediately following step activates a
            # DynamicStreaming decor entity (e.g. e0m0_q#10 cutscene_e0m0_tombstonecollapseCam ->
            # e0m0_q#11 showing 8700000011 indie_tombstone+1_001_01), surface that decor during
            # the cutscene step itself so the cutscene's director camera frames the live prop/VFX.
            for idx_s in range(len(steps_out) - 1):
                s_cur = steps_out[idx_s]
                s_nxt = steps_out[idx_s + 1]
                if (
                    s_cur.get("kind") != "cutscene"
                    or not s_cur.get("directorCam")
                    or s_cur.get("postActiveDecor")
                ):
                    continue
                q_cur = s_cur.get("activeQuestId")
                q_nxt = s_nxt.get("activeQuestId")
                if not q_cur or not q_nxt or q_cur == q_nxt:
                    continue
                nxt_trans = s_nxt.get("decorTransition")
                if not isinstance(nxt_trans, dict):
                    continue
                shown_nxt = [
                    u for u in (nxt_trans.get("shown") or [])
                    if isinstance(u, str) and not u.startswith("seq:")
                ]
                cur_decor = s_cur.get("activeDecor")
                if not shown_nxt or not isinstance(cur_decor, dict):
                    continue
                promoted = [u for u in shown_nxt if cur_decor.get(u, 0) == 0]
                if not promoted:
                    continue
                for u in promoted:
                    cur_decor[u] = 1
                s_cur["activeDecor"] = dict(sorted(cur_decor.items()))
                cur_trans = s_cur.get("decorTransition")
                if isinstance(cur_trans, dict):
                    cur_trans["shown"] = sorted(set(cur_trans.get("shown") or []) | set(promoted))
                else:
                    s_cur["decorTransition"] = {
                        "shown": sorted(promoted),
                        "hidden": [],
                        **({"tags": s_cur["sceneTags"]} if s_cur.get("sceneTags") else {}),
                    }
                rem_shown = [u for u in (nxt_trans.get("shown") or []) if u not in promoted]
                if rem_shown or (nxt_trans.get("hidden") or []):
                    nxt_trans["shown"] = rem_shown
                else:
                    s_nxt.pop("decorTransition", None)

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

            ambient_out: list[dict[str, Any]] = []
            for ak in model.get("ambientKeys") or []:
                a_entry = entries_by_key.get(ak) or {}
                a_pls = model["placements"].get(ak) or []
                a_local = next((p for p in a_pls if p.get("levelId") == lvl), None)
                if a_pls and a_local is None:
                    continue
                a_row: dict[str, Any] = {
                    "key": ak,
                    "kind": str(a_entry.get("d") or "env"),
                    "title": str(a_entry.get("title") or ak),
                    "preview": _clean_preview(str(a_entry.get("p") or "")),
                    "convHref": f"/data/lang/{language}/conv/{ak}.json",
                    "convPath": f"webui/data/lang/{language}/conv/{ak}.json",
                    "storyHref": f"?lang={language}&story={ak}#story",
                    "placementTier": a_local["placementTier"] if a_local else "non_spatial",
                    "position": a_local.get("position") if a_local else None,
                    "markerIdentity": a_local.get("markerIdentity") if a_local else None,
                }
                ambient_out.append(a_row)

            unused_out = [
                {
                    "key": uk,
                    "kind": str((entries_by_key.get(uk) or {}).get("d") or "cutscene"),
                    "title": str((entries_by_key.get(uk) or {}).get("title") or uk),
                    "preview": _clean_preview(str((entries_by_key.get(uk) or {}).get("p") or "")),
                    "convHref": f"/data/lang/{language}/conv/{uk}.json",
                    "storyHref": f"?lang={language}&story={uk}#story",
                    **({"radioTrigger": radio_triggers_by_key[uk]} if uk in radio_triggers_by_key else {}),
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

            # Build chronological Mission Scene & State Progression Timeline
            scene_timeline: list[dict[str, Any]] = []
            for s in steps_out:
                if s["placementTier"] not in {"cross_level", "non_spatial"}:
                    s_lvl = lvl
                elif s["placementTier"] == "cross_level":
                    s_lvl = str(s.get("targetLevelId") or "")
                elif s.get("sceneTransition"):
                    s_lvl = lvl
                else:
                    s_lvl = ""
                if not s_lvl:
                    # Attach HUD/non-spatial beat to current open stage if one exists
                    if scene_timeline:
                        scene_timeline[-1]["stepEnd"] = s["step"]
                    continue
                s_states = [st["name"] for st in (s.get("activeSceneStates") or [])] if s_lvl == lvl else []
                s_state_indices = [st["index"] for st in (s.get("activeSceneStates") or [])] if s_lvl == lvl else []
                decor_changes = sum(
                    int(c.get("showCount", 0)) + int(c.get("hideCount", 0)) + int(c.get("count", 0))
                    for c in (s.get("sceneChanges") or [])
                )
                if (
                    scene_timeline
                    and scene_timeline[-1]["levelId"] == s_lvl
                    and scene_timeline[-1]["sceneStates"] == s_states
                ):
                    scene_timeline[-1]["stepEnd"] = s["step"]
                    scene_timeline[-1]["decorMutationCount"] += decor_changes
                else:
                    scene_timeline.append({
                        "stage": len(scene_timeline) + 1,
                        "levelId": s_lvl,
                        "levelName": level_names.get(s_lvl, ""),
                        "isLocal": s_lvl == lvl,
                        "stepStart": s["step"],
                        "stepEnd": s["step"],
                        "firstStepIndex": s["step"] - 1,
                        "questId": s.get("activeQuestId") or "",
                        "sceneStates": s_states,
                        "sceneStateIndices": s_state_indices,
                        "transition": s.get("sceneTransition") if s_lvl == lvl else None,
                        "decorMutationCount": decor_changes,
                    })
                if s_lvl != lvl and s.get("sceneTransition"):
                    local_states = [st["name"] for st in (s.get("activeSceneStates") or [])]
                    local_indices = [st["index"] for st in (s.get("activeSceneStates") or [])]
                    scene_timeline.append({
                        "stage": len(scene_timeline) + 1,
                        "levelId": lvl,
                        "levelName": level_names.get(lvl, ""),
                        "isLocal": True,
                        "stepStart": s["step"],
                        "stepEnd": s["step"],
                        "firstStepIndex": s["step"] - 1,
                        "questId": s.get("activeQuestId") or "",
                        "sceneStates": local_states,
                        "sceneStateIndices": local_indices,
                        "transition": s.get("sceneTransition"),
                        "decorMutationCount": decor_changes,
                    })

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
                    "ambientCount": len(ambient_out),
                    "unusedCandidates": len(unused_out),
                },
                "sceneTimeline": scene_timeline,
                "availableSceneStates": (
                    [{"name": k, "index": v} for k, v in sorted(lvl_spec["states"].items(), key=lambda kv: kv[1])]
                    if lvl_spec
                    else []
                ),
                "otherLevels": other_levels,
                "stops": stops,
                "flowEdges": flow_edges,
                "questEdges": level_quest_edges,
                "steps": steps_out,
                "ambientSteps": ambient_out,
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
