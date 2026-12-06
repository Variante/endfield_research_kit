#!/usr/bin/env python3
"""Publish Map-owned Atlas enrichment sidecars (triggers, docs, items, NPCs, devices).

This builder leaves strict ``webui/data/map_recovery/maps/<levelId>.json`` markers
untouched while publishing ``webui/data/map_recovery/atlas/{index.json,<levelId>.json}``
(schema ``endfield.webui.map-atlas.v1``) so the Map page can present:

* exact trigger-volume footprints (``box``, ``sphere``, ``polyline``) and
  Event -> Guard -> Fired Action summaries from the validated Story trigger
  frontier, ``MissionAreaTable``, and ``LevelScriptData``;
* world documents, reading terminals, audio chips, notes, and ambient ``envTalk``
  records joined from ``PrtsDocument``, ``PrtsReading``, ``ReadingPopUpTable``,
  ``NarrativeNoteEntryTable``, ``LevelScriptData`` / ``LevelData`` interactive
  ``componentProperties``, and published Story conversations;
* gatherable item, doodad, and chest identities joined from ``CollectionTable``,
  ``DoodadGeneralTable``, ``RewardDropTable``, and ``ItemTable``, plus official
  map-mark/item icon sprites from ``MapMarkTempTable`` and ``assets/index.json``;
* localized NPC identities and ``#characters`` links from ``NpcProxyTable``,
  ``actors.json``, and ``characters/index.json``;
* intra-script rope/zipline anchor polylines when paired endpoints share an
  exact ``belongLevelScriptId``.

    python -m scripts.webui.map.build_map_atlas_enrichment
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote

if __package__ in {None, ""}:
    raise SystemExit(
        "Run this maintained entry point as: "
        "python -m scripts.webui.map.build_map_atlas_enrichment"
    )

from scripts.common import EXPORT_LAYOUT, write_json
from scripts.repo_paths import REPO_ROOT
from scripts.webui.localization import read_text_table
from scripts.webui.map.build_map_story_flow import (
    LEVELSCRIPT_PATH_RE,
    NON_PLAYBACK_WRAPPER_TOKENS,
    STORY_ID_FIELDS,
    _finite_position,
    _normalize_shape,
    _within_dir,
    load_publication,
    selected_native_signature,
)

SCHEMA = "endfield.webui.map-atlas.v1"
BOUNDARY = (
    "Map-owned presentation and source-join sidecar. Exact trigger footprints "
    "(frontier triggerVolumes and MissionAreaTable), table-backed documents/items, "
    "and Interactive componentProperties keep exact provenance; identifier-stem "
    "device/chest sub-categories remain structuralOnly and claim neither live "
    "availability nor runtime state."
)

SCRIPT_IDENTITY_RE = re.compile(r"^script:(?P<script>[^:]+):(?P<slot>-?\d+)$")
WORLD_IDENTITY_RE = re.compile(r"^world:(?P<logic>[^:]+)$")
STORY_TRIGGER_RE = re.compile(r"^story_trigger:(?P<script>[^:]+):(?P<slot>-?\d+):(?P<idx>\d+)$")
MISSION_AREA_RE = re.compile(r"^mission_area:(?P<mission>[^:]+):(?P<area>[^:]+):(?P<idx>\d+)$")
MISSION_PREFIX_NPC_RE = re.compile(r"^(?:[a-z]+\d+m\d+(?:d\d+)?)(?P<stem>[a-z][a-z0-9_]{2,})$", re.IGNORECASE)

CHEST_SUBTYPES: tuple[tuple[str, str, str], ...] = (
    ("int_trchest_bubble", "气泡锁宝箱", "Bubble-locked chest"),
    ("int_trchest_gold", "贵重宝箱", "Valuable chest"),
    ("int_trchest_high", "高级宝箱", "Advanced chest"),
    ("int_trchest_advanced", "高级宝箱", "Advanced chest"),
    ("int_trchest_middle", "进阶宝箱", "Standard+ chest"),
    ("int_trchest_lock", "机关锁宝箱", "Locked chest"),
    ("int_trchest_puzzle", "解谜宝箱", "Puzzle chest"),
    ("int_trchest_battle", "镇守宝箱", "Guarded chest"),
    ("int_trchest_challenge", "挑战宝箱", "Challenge chest"),
    ("int_trchest_hide", "隐藏宝箱", "Hidden chest"),
    ("int_trchest_common", "普通物资箱", "Common supply chest"),
    ("int_aether_energy_locked_collection", "醚质封锁收集品", "Blight-locked collectible"),
)

REFINED_INTERACTIVE_STEMS: tuple[tuple[str, str, str, str], ...] = (
    ("int_event_trigger", "story_trigger", "事件交互触发点", "Interactive event trigger"),
    ("int_special_sight", "lore_doc", "观测调查点", "Observation point"),
    ("int_narrative_chip", "lore_doc", "叙事芯片 / 录音", "Narrative chip"),
    ("int_narrative_mission", "lore_doc", "任务调查点", "Mission investigation point"),
    ("int_narrative_common", "lore_doc", "世界调查点", "World investigation point"),
    ("int_narrative_drone", "lore_doc", "叙事无人机记录", "Narrative drone log"),
    ("int_narrative_empty", "lore_doc", "场景叙事点", "Scene narrative point"),
    ("int_terminal_reading", "lore_doc", "阅读终端", "Reading terminal"),
    ("int_hidden_mark", "lore_doc", "隐藏线索 / 涂鸦", "Hidden clue"),
    ("int_scannable_trace", "lore_doc", "扫描痕迹", "Scannable trace"),
    ("int_blackbox_entry", "travel_facility", "模拟空间 / 黑盒入口", "Simulation entrance"),
    ("int_campfire", "travel_facility", "营火传送点", "Campfire teleport"),
)

LST_GRAPH_LABELS: tuple[tuple[str, str, str], ...] = (
    ("BubbleLockedChest", "气泡锁解谜", "Bubble-lock puzzle"),
    ("EnergyLocked", "能量锁解谜", "Energy-lock puzzle"),
    ("BattleChest", "清剿敌人解锁", "Clear enemies to unlock"),
    ("Laser", "激光机关解谜", "Laser mechanism"),
    ("Pressure", "压力板机关", "Pressure-plate mechanism"),
    ("Water", "水位机关", "Water-level mechanism"),
    ("Butterfly", "引导蝶护送", "Guide-butterfly escort"),
    ("Challenge", "限时挑战", "Timed challenge"),
    ("SpotDifference", "找不同解谜", "Spot-the-difference puzzle"),
    ("Rune", "符文机关", "Rune mechanism"),
)

EVENT_LABELS_ZH = {
    "ScriptEvent_OnLeaderEnterTriggerVolume": "进入触发区域",
    "ScriptEvent_OnLeaderEnterTriggerVolumeList": "进入触发区域组",
    "ScriptEvent_OnLeaderLeaveTriggerVolume": "离开触发区域",
    "LevelEvent_OnInteract": "交互触发",
    "ScriptEvent_OnInteract": "交互触发",
    "LevelEvent_OnTeleportFinish": "传送抵达触发",
    "ScriptEvent_OnTeleportFinish": "传送抵达触发",
    "LevelEvent_OnMonsterDie": "击败敌人触发",
    "LevelEvent_OnSpawnerWaveClear": "完成刷怪波次触发",
    "ScriptEvent_OnCustomEvent": "脚本自定义事件",
    "LevelEvent_OnQuestStateChange": "任务阶段变更触发",
}

EVENT_LABELS_EN = {
    "ScriptEvent_OnLeaderEnterTriggerVolume": "Enter trigger zone",
    "ScriptEvent_OnLeaderEnterTriggerVolumeList": "Enter trigger zone group",
    "ScriptEvent_OnLeaderLeaveTriggerVolume": "Leave trigger zone",
    "LevelEvent_OnInteract": "Interact with object/NPC",
    "ScriptEvent_OnInteract": "Interact with object/NPC",
    "LevelEvent_OnTeleportFinish": "Arrive via teleport",
    "ScriptEvent_OnTeleportFinish": "Arrive via teleport",
    "LevelEvent_OnMonsterDie": "Defeat enemies",
    "LevelEvent_OnSpawnerWaveClear": "Clear spawner wave",
    "ScriptEvent_OnCustomEvent": "Custom script event",
    "LevelEvent_OnQuestStateChange": "Quest state transition",
}


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def _clean_rich_text(value: str) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"<[^>]+>", "", str(value))
    cleaned = re.sub(r"\{#[^}]*\}", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _text_by_id(texts: dict[str, dict[str, str]], ref: Any) -> dict[str, str]:
    if not isinstance(ref, dict):
        return {}
    raw_id = ref.get("id")
    if raw_id is None or raw_id == 0:
        direct = str(ref.get("text") or "").strip()
        return {"zh": direct, "en": direct} if direct else {}
    key = str(raw_id)
    out: dict[str, str] = {}
    for ui, lang in (("zh", "CN"), ("en", "EN")):
        val = _clean_rich_text(texts.get(lang, {}).get(key, ""))
        if val:
            out[ui] = val
    return out


def _text_by_string_key(
    string_key_tables: dict[str, dict[str, str]],
    key: str,
) -> dict[str, str]:
    if not key:
        return {}
    out: dict[str, str] = {}
    for ui, lang in (("zh", "CN"), ("en", "EN")):
        val = _clean_rich_text(string_key_tables.get(lang, {}).get(key, ""))
        if val:
            out[ui] = val
    return out


def _shape_summary(shape: dict[str, Any]) -> dict[str, str]:
    stype = shape.get("type")
    if stype == "box":
        sz = shape.get("size") or {}
        sx = sz.get("x")
        sz_v = sz.get("z")
        if isinstance(sx, (int, float)) and isinstance(sz_v, (int, float)):
            return {
                "zh": f"矩形区域 {sx:g}m × {sz_v:g}m",
                "en": f"Box {sx:g}m × {sz_v:g}m",
            }
        return {"zh": "矩形触发区", "en": "Box trigger zone"}
    if stype == "sphere":
        r = shape.get("radius")
        if isinstance(r, (int, float)) and r > 0:
            return {"zh": f"圆形区域 R={r:g}m", "en": f"Circle R={r:g}m"}
        return {"zh": "圆形触发区", "en": "Circular trigger zone"}
    if stype == "polyline":
        pts = shape.get("polyLinePoints") or []
        return {"zh": f"多边形区域 ({len(pts)} 顶点)", "en": f"Polygon ({len(pts)} pts)"}
    return {}


def _category_group(kind: str, sub_kind: str, detail_id: str, has_docs: bool, has_stories: bool) -> str:
    for stem, grp, _, _ in REFINED_INTERACTIVE_STEMS:
        if detail_id == stem or detail_id.startswith(stem + "_"):
            return grp
    if has_docs or kind == "narrative" or sub_kind in {"reading_terminal", "scan_trace"}:
        return "lore_doc"
    if kind in {"trigger", "waypoint"} or sub_kind in {"exact_story_trigger_volume", "mission_area"}:
        return "story_trigger"
    if kind == "story" and sub_kind == "atmospheric_npc_cluster":
        return "lore_doc"
    if kind == "story":
        return "story_trigger"
    if kind == "npc" or detail_id.startswith("npc_"):
        return "npc"
    if kind in {"travel", "spawn"} or sub_kind in {
        "power_supply",
        "power_pole",
        "protocol_core",
        "logistics",
        "gas_core",
        "gas_device",
        "travel_pole",
        "shop",
        "depot",
        "dungeon_entry",
        "campfire_teleport",
    }:
        return "travel_facility"
    if kind in {"collectible", "enemy"}:
        return "item_combat"
    if has_stories and kind == "device" and sub_kind == "interactive":
        return "story_trigger"
    return "device" if kind != "scenery" else "scenery"


def _load_icon_lookup(assets_index_path: Path) -> dict[str, str]:
    """Build exact stem -> /export_data/<rel> lookup for UI map & item icons."""
    payload = _read_json(assets_index_path, {})
    entries = payload.get("entries") if isinstance(payload, dict) else []
    if not isinstance(entries, list):
        return {}
    by_stem: dict[str, str] = {}
    for row in entries:
        if not isinstance(row, dict) or row.get("k") != "image":
            continue
        rel = str(row.get("r") or "")
        if not rel.startswith(("Unity/Sprite/", "Unity/Texture2D/")):
            continue
        low = rel.lower()
        if not any(tok in low for tok in ("icon_map", "icicon_map", "item_", "icon_item", "icon_headlabel")):
            continue
        fname = rel.rsplit("/", 1)[-1]
        stem = re.sub(r"_p[0-9a-fA-F]{16}\.[a-z0-9]+$", "", fname)
        stem = re.sub(r"\.[a-z0-9]+$", "", stem)
        key = stem.lower()
        # Prefer Sprite crops over whole Texture2D atlases when both share a stem.
        if key not in by_stem or rel.startswith("Unity/Sprite/"):
            by_stem[key] = f"/export_data/{rel}"
    return by_stem


def _load_text_tables(export_root: Path) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    """Load I18nTextTable_{CN,EN} and TextTable.json string-key -> text maps."""
    texts: dict[str, dict[str, str]] = {}
    for lang in ("CN", "EN"):
        try:
            texts[lang] = read_text_table(export_root / f"game/Table/I18nTextTable_{lang}.json", lang)
        except (OSError, ValueError):
            texts[lang] = {}
    text_table = _read_json(export_root / "game/Table/TextTable.json", {})
    str_keys: dict[str, dict[str, str]] = {"CN": {}, "EN": {}}
    if isinstance(text_table, dict):
        for skey, row in text_table.items():
            if not isinstance(row, dict):
                continue
            ref = row.get("text") if isinstance(row.get("text"), dict) else row
            raw_id = ref.get("id") if isinstance(ref, dict) else None
            if raw_id is not None:
                id_str = str(raw_id)
                for lang in ("CN", "EN"):
                    val = texts.get(lang, {}).get(id_str, "")
                    if val:
                        str_keys[lang][skey] = val
    return texts, str_keys


def _extract_component_props(comp_obj: Any) -> dict[str, Any]:
    """Extract primitive/string values from decoded Interactive componentProperties."""
    if not isinstance(comp_obj, dict):
        return {}
    out: dict[str, Any] = {}
    for comp in comp_obj.get("entries") or []:
        if not isinstance(comp, dict):
            continue
        props = (comp.get("properties") or {}).get("values") or []
        for pv in props:
            if not isinstance(pv, dict):
                continue
            key = str(pv.get("key") or "").strip()
            if not key:
                continue
            val_arr = ((pv.get("value") or {}).get("valueArray") or {}).get("values") or []
            if not val_arr:
                continue
            strings = [
                str(v["valueString"]).strip()
                for v in val_arr
                if isinstance(v, dict) and isinstance(v.get("valueString"), str) and v["valueString"].strip()
            ]
            if strings:
                out[key] = strings[0] if len(strings) == 1 else strings
            elif len(val_arr) == 1 and isinstance(val_arr[0], dict) and "valueBit64" in val_arr[0]:
                out[key] = val_arr[0]["valueBit64"]
    return out


def build(
    *,
    map_root: Path,
    lang_root: Path,
    data_root: Path,
    frontier_path: Path,
    export_root: Path,
    assets_index_path: Path | None = None,
    language: str = "CN",
    game_root: Path | None = None,
    levels: set[str] | None = None,
) -> dict[str, Any]:
    maps_dir = map_root / "maps"
    out_dir = map_root / "atlas"
    out_dir.mkdir(parents=True, exist_ok=True)

    map_index = _read_json(map_root / "index.json", {})
    map_entries = map_index.get("maps") if isinstance(map_index, dict) else []
    if not isinstance(map_entries, list):
        map_entries = []

    texts, str_key_texts = _load_text_tables(export_root)
    icon_lookup = _load_icon_lookup(assets_index_path or (REPO_ROOT / "webui/data/assets/index.json"))

    # 1. Story index + audio voice sidecar check
    story_idx = _read_json(lang_root / "index.json", {})
    story_entries_list = story_idx.get("entries") if isinstance(story_idx, dict) else []
    story_by_key: dict[str, dict[str, Any]] = {}
    story_lower_map: dict[str, str] = {}
    audio_conv_dir = lang_root / "audio/conv"
    voiced_convs = (
        {p.stem for p in audio_conv_dir.glob("*.json")}
        if audio_conv_dir.is_dir()
        else set()
    )
    raw_actor_names = (_read_json(lang_root / "actors.json", {}) or {}).get("actorNames") or {}
    actor_names: dict[str, str] = {}
    if isinstance(raw_actor_names, dict):
        for ak, av in raw_actor_names.items():
            if isinstance(av, list) and av:
                actor_names[str(ak)] = _clean_rich_text(str(av[0]))
            elif isinstance(av, str) and av.strip():
                actor_names[str(ak)] = _clean_rich_text(av)

    for entry in story_entries_list or []:
        if not isinstance(entry, dict) or not entry.get("k"):
            continue
        k = str(entry["k"])
        story_by_key[k] = entry
        story_lower_map.setdefault(k.lower(), k)

    def resolve_story_key(raw: str) -> str:
        cand = str(raw or "").strip()
        if not cand:
            return ""
        if cand in story_by_key:
            return cand
        low = cand.lower()
        if low in story_lower_map:
            return story_lower_map[low]
        for prefix in ("misc_", "dlg_", "cutscene_", "radio_", "text_", "env_", "black_", "sns_"):
            pref = f"{prefix}{low}"
            if pref in story_lower_map:
                return story_lower_map[pref]
        return ""

    def format_story_summary(skey: str, evidence: str = "exact") -> dict[str, Any] | None:
        entry = story_by_key.get(skey)
        if not entry:
            return None
        speakers = [
            actor_names.get(str(cid), str(cid))
            for cid in (entry.get("c") or [])[:4]
            if cid
        ]
        preview = _clean_rich_text(str(entry.get("p") or ""))
        return {
            "key": skey,
            "kind": str(entry.get("d") or "dlg"),
            "missionId": str(entry.get("m") or ""),
            "category": str(entry.get("t") or ""),
            "lineCount": int(entry.get("n") or 0),
            "speakers": speakers,
            "preview": preview[:180],
            "hasVoice": skey in voiced_convs,
            "convHref": f"data/lang/{language}/conv/{quote(skey)}.json",
            "convPath": f"webui/data/lang/{language}/conv/{skey}.json",
            "storyHref": f"?lang={quote(language)}&story={quote(skey)}#story",
            "evidence": evidence,
        }

    # 2. World Documents tables: PrtsDocument, PrtsReading, ReadingPopUpTable, NarrativeNoteEntryTable
    tdir = export_root / "game/Table"
    prts_docs = _read_json(tdir / "PrtsDocument.json", {}) or {}
    prts_readings = _read_json(tdir / "PrtsReading.json", {}) or {}
    reading_popups = _read_json(tdir / "ReadingPopUpTable.json", {}) or {}
    narrative_notes = _read_json(tdir / "NarrativeNoteEntryTable.json", {}) or {}

    def resolve_document(raw_id: str) -> list[dict[str, Any]]:
        rid = str(raw_id or "").strip()
        if not rid:
            return []
        docs: list[dict[str, Any]] = []
        if isinstance(prts_docs.get(rid), dict):
            row = prts_docs[rid]
            names = _text_by_id(texts, row.get("name"))
            descs = _text_by_id(texts, row.get("desc"))
            ckey = resolve_story_key(str(row.get("contentId") or ""))
            s_info = format_story_summary(ckey) if ckey else None
            rkey = resolve_story_key(str(row.get("overrideRadioId") or ""))
            docs.append({
                "id": rid,
                "docKind": "prts_document",
                "title": names or ({"zh": s_info["preview"][:40], "en": s_info["preview"][:40]} if s_info and s_info["preview"] else {"zh": rid, "en": rid}),
                "subtitle": descs,
                "contentKey": ckey,
                "convHref": s_info["convHref"] if s_info else "",
                "storyHref": s_info["storyHref"] if s_info else "",
                "preview": s_info["preview"] if s_info else descs.get("zh", ""),
                "radioKey": rkey,
                "hasVoice": bool((s_info and s_info["hasVoice"]) or (rkey and rkey in voiced_convs)),
                "evidence": "exact",
            })
        if isinstance(prts_readings.get(rid), dict):
            rlist = (prts_readings[rid].get("list") or {})
            items = rlist.values() if isinstance(rlist, dict) else rlist
            for sub in sorted(items, key=lambda x: int(x.get("order") or 0) if isinstance(x, dict) else 0):
                if not isinstance(sub, dict):
                    continue
                names = _text_by_id(texts, sub.get("name"))
                subs = _text_by_id(texts, sub.get("subtitle"))
                ckey = resolve_story_key(str(sub.get("contentId") or ""))
                s_info = format_story_summary(ckey) if ckey else None
                rkey = resolve_story_key(str(sub.get("overrideRadioId") or ""))
                uid = str(sub.get("uniqId") or rid)
                docs.append({
                    "id": uid,
                    "docKind": "reading_terminal",
                    "title": names or {"zh": uid, "en": uid},
                    "subtitle": subs,
                    "contentKey": ckey,
                    "convHref": s_info["convHref"] if s_info else "",
                    "storyHref": s_info["storyHref"] if s_info else "",
                    "preview": s_info["preview"] if s_info else subs.get("zh", ""),
                    "radioKey": rkey,
                    "hasVoice": bool((s_info and s_info["hasVoice"]) or (rkey and rkey in voiced_convs)),
                    "evidence": "exact",
                })
        for cand_rp in (rid, f"rp_{rid}"):
            if isinstance(reading_popups.get(cand_rp), dict):
                row = reading_popups[cand_rp]
                titles = _text_by_id(texts, row.get("title"))
                ckey = resolve_story_key(str(row.get("contentId") or ""))
                s_info = format_story_summary(ckey) if ckey else None
                rkey = resolve_story_key(str(row.get("overrideRadioId") or ""))
                docs.append({
                    "id": cand_rp,
                    "docKind": "reading_popup",
                    "title": titles or ({"zh": s_info["preview"][:40], "en": s_info["preview"][:40]} if s_info and s_info["preview"] else {"zh": cand_rp, "en": cand_rp}),
                    "subtitle": {},
                    "contentKey": ckey,
                    "convHref": s_info["convHref"] if s_info else "",
                    "storyHref": s_info["storyHref"] if s_info else "",
                    "preview": s_info["preview"] if s_info else "",
                    "radioKey": rkey,
                    "hasVoice": bool((s_info and s_info["hasVoice"]) or (rkey and rkey in voiced_convs)),
                    "evidence": "exact",
                })
                break
        if isinstance(narrative_notes.get(rid), dict):
            row = narrative_notes[rid]
            names = _text_by_id(texts, row.get("entryName"))
            descs = _text_by_id(texts, row.get("entryDesc"))
            docs.append({
                "id": rid,
                "docKind": "narrative_note",
                "title": names or {"zh": rid, "en": rid},
                "subtitle": {},
                "contentKey": "",
                "convHref": "",
                "storyHref": "",
                "preview": descs.get("zh") or descs.get("en") or "",
                "inlineText": descs,
                "radioKey": "",
                "hasVoice": False,
                "evidence": "exact",
            })
        return docs

    # 3. ItemTable, CollectionTable, DoodadGeneralTable, RewardDropTable, MapMarkTempTable
    item_table = _read_json(tdir / "ItemTable.json", {}) or {}
    collection_table = _read_json(tdir / "CollectionTable.json", {}) or {}
    doodad_table = _read_json(tdir / "DoodadGeneralTable.json", {}) or {}
    reward_table = _read_json(tdir / "RewardDropTable.json", {}) or {}
    map_mark_temp = _read_json(tdir / "MapMarkTempTable.json", {}) or {}
    scene_collectables = _read_json(tdir / "SceneCollectableItemTable.json", {}) or {}

    def format_item(item_id: str, source_kind: str = "exact") -> dict[str, Any] | None:
        iid = str(item_id or "").strip()
        row = item_table.get(iid)
        if not isinstance(row, dict):
            return None
        names = _text_by_id(texts, row.get("name"))
        icon_id = str(row.get("iconId") or "").strip().lower()
        icon_href = icon_lookup.get(icon_id, "")
        return {
            "itemId": iid,
            "name": names or {"zh": iid, "en": iid},
            "rarity": int(row.get("rarity") or 0),
            "iconHref": icon_href,
            "gameplayHref": f"?gameplayKind=item&gameplay={quote('items:' + iid)}#gameplay",
            "evidence": source_kind,
        }

    def reward_items(reward_ids: list[str]) -> list[dict[str, Any]]:
        seen: set[str] = set()
        items: list[dict[str, Any]] = []
        for rwid in reward_ids:
            rrow = reward_table.get(str(rwid or "").strip())
            if not isinstance(rrow, dict):
                continue
            for iid in rrow.get("itemIds") or []:
                s_iid = str(iid or "").strip()
                if s_iid and s_iid not in seen:
                    seen.add(s_iid)
                    f_it = format_item(s_iid, "exact")
                    if f_it:
                        items.append(f_it)
        return items

    # Also index DoodadGeneralTable by normalized stem for int_doodad_* lookups
    doodad_by_stem: dict[str, dict[str, Any]] = {}
    if isinstance(doodad_table, dict):
        for dk, drow in doodad_table.items():
            if isinstance(drow, dict):
                doodad_by_stem[dk.lower()] = drow

    ORE_CLUSTER_TO_PICKS = {
        "int_doodad_ore_cluster_originium": "picks_originium_ore_cluster_1",
        "int_doodad_ore_cluster_iron": "picks_iron_ore_cluster_1",
        "int_doodad_ore_cluster_copper": "picks_copper_ore_cluster_1",
        "int_doodad_ore_cluster_quartz": "picks_quartz_sand_cluster_1",
        "int_doodad_ore_cluster_sp_metal": "picks_sp_metal_ore_cluster_1",
    }
    CORE_MINE_LABELS = {
        "int_doodad_core_mine_originium": ("源石矿脉（基建矿点）", "Originium Vein (AIC Mining Core)"),
        "int_doodad_core_mine_iron": ("铁矿脉（基建矿点）", "Iron Vein (AIC Mining Core)"),
        "int_doodad_core_mine_copper": ("铜矿脉（基建矿点）", "Copper Vein (AIC Mining Core)"),
        "int_doodad_core_mine_quartz": ("紫晶矿脉（基建矿点）", "Amethyst Vein (AIC Mining Core)"),
        "int_doodad_core_recycle": ("可回收物资源点", "Recyclable Resource Point"),
        "int_doodad_core_spcstone": ("特殊矿石点", "Special Mineral Deposit"),
        "int_doodad_core_spcstone_2": ("特殊矿石点 II", "Special Mineral Deposit II"),
        "int_doodad_core_plant_rabbithole": ("生态采集点", "Ecological Gathering Point"),
        "int_doodad_core_plant_rabbithole_2": ("生态采集点 II", "Ecological Gathering Point II"),
        "int_doodad_core_plant_rabbithole_3": ("生态采集点 III", "Ecological Gathering Point III"),
    }

    def resolve_doodad_entry(detail: str) -> dict[str, Any] | None:
        low = detail.lower().strip()
        if not low:
            return None
        if low in ORE_CLUSTER_TO_PICKS:
            return doodad_by_stem.get(ORE_CLUSTER_TO_PICKS[low])
        if low in doodad_by_stem:
            return doodad_by_stem[low]
        stripped = low.removeprefix("int_doodad_")
        if stripped != low:
            for cand in (
                f"picks_{stripped}",
                f"pick_{stripped}",
                f"picks_{stripped}_1",
                f"picks_{stripped.replace('flower_', 'moss_')}",
            ):
                if cand in doodad_by_stem:
                    return doodad_by_stem[cand]
        return None

    # 4. Characters & NpcProxyTable
    char_idx = _read_json(lang_root / "characters/index.json", {}) or {}
    char_by_alias: dict[str, dict[str, Any]] = {}
    for crec in char_idx.get("records") or []:
        if not isinstance(crec, dict) or not crec.get("id"):
            continue
        cid = str(crec["id"])
        zh_name = str(crec.get("primaryName") or "")
        en_name = ""
        for nrow in crec.get("names") or []:
            if isinstance(nrow, dict):
                if nrow.get("language") == "CN" and not zh_name and nrow.get("text"):
                    zh_name = _clean_rich_text(nrow["text"])
                elif nrow.get("language") == "EN" and not en_name and nrow.get("text"):
                    en_name = _clean_rich_text(nrow["text"])
        info = {
            "characterId": cid,
            "name": {"zh": zh_name or cid, "en": en_name or zh_name or cid},
            "characterHref": f"?character={quote(cid)}#characters",
        }
        char_by_alias[cid.lower()] = info
        for alias in crec.get("aliases") or []:
            if isinstance(alias, str) and alias.strip():
                char_by_alias.setdefault(alias.strip().lower(), info)

    npc_proxy_table = (
        _read_json(export_root / "game/Json/GameplayConfig/NpcProxyTable.json", {}) or {}
    ).get("dataTable") or {}

    def resolve_npc_character(detail_id: str, raw_label: str) -> dict[str, Any] | None:
        proxy_row = npc_proxy_table.get(detail_id) if isinstance(npc_proxy_table, dict) else None
        env_talks: list[str] = []
        override_names: dict[str, str] = {}
        if isinstance(proxy_row, dict):
            for etk in proxy_row.get("envTalkIds") or []:
                resolved_etk = resolve_story_key(str(etk))
                if resolved_etk:
                    env_talks.append(resolved_etk)
            if proxy_row.get("ifOverrideNpcName"):
                okey = str((proxy_row.get("overrideNpcNameId") or {}).get("key") or "").strip()
                override_names = _text_by_string_key(str_key_texts, okey)

        candidates = [raw_label.strip(), detail_id.strip()]
        if "_" in detail_id:
            candidates.append(detail_id.split("_", 1)[0])
        for cand in list(candidates):
            m = MISSION_PREFIX_NPC_RE.match(cand)
            if m:
                candidates.append(m.group("stem"))
        matched_char: dict[str, Any] | None = None
        for cand in candidates:
            low = cand.lower()
            if low in char_by_alias:
                matched_char = dict(char_by_alias[low])
                break
            if f"npcname_{low}" in char_by_alias:
                matched_char = dict(char_by_alias[f"npcname_{low}"])
                break
        if not matched_char and not override_names and not env_talks:
            return None
        base_names = (
            override_names
            or (matched_char["name"] if matched_char else {})
            or ({"zh": actor_names[raw_label], "en": actor_names[raw_label]} if raw_label in actor_names else {})
        )
        out: dict[str, Any] = {
            "name": base_names,
            "characterId": matched_char["characterId"] if matched_char else "",
            "characterHref": matched_char["characterHref"] if matched_char else "",
            "envTalkKeys": env_talks,
            "evidence": "exact" if (override_names or (matched_char and raw_label.lower() in char_by_alias)) else "conditional",
        }
        return out

    # 5. MissionAreaTable shapes
    mission_area_raw = (
        _read_json(export_root / "game/Json/GameplayConfig/MissionAreaTable.json", {}) or {}
    ).get("m_areas") or {}
    mission_areas: dict[str, dict[str, Any]] = {}
    if isinstance(mission_area_raw, dict):
        for group in mission_area_raw.values():
            if not isinstance(group, dict):
                continue
            for area_id, arow in group.items():
                if not isinstance(arow, dict):
                    continue
                shape = _normalize_shape(arow.get("shape") or {})
                if shape:
                    mission_areas[str(area_id)] = {
                        "shape": {**shape, "evidence": "exact"},
                        "needTrackingRoute": bool(arow.get("needTrackingRoute")),
                        "activeOnTravelLine": bool(arow.get("activeOnTravelLine")),
                    }

    # 6. Frontier exact trigger volume shapes & rules
    frontier = _read_json(frontier_path, {}) or {}
    frontier_rows = ((frontier.get("storyTriggerZoneCoverage") or {}).get("rows")) or []
    frontier_by_slot: dict[tuple[str, str, int], dict[str, Any]] = {}
    for row in frontier_rows:
        if not isinstance(row, dict) or row.get("status") != "exact_local_trigger_volume":
            continue
        skey = resolve_story_key(str(row.get("storyKey") or "")) or str(row.get("storyKey") or "")
        for obs in row.get("observations") or []:
            if not isinstance(obs, dict) or obs.get("status") != "exact_local_trigger_volume":
                continue
            lvl = str(obs.get("levelId") or "")
            sid = str(obs.get("scriptId") or "")
            slots = [
                int(s)
                for s in (obs.get("triggerSlotIdFilters") or [])
                if isinstance(s, int) and not isinstance(s, bool)
            ]
            if not slots and isinstance(obs.get("triggerSlotIdFilter"), int):
                slots = [int(obs["triggerSlotIdFilter"])]
            shapes = [
                sh
                for raw_sh in (obs.get("decodedShape") or [])
                if (sh := _normalize_shape(raw_sh)) is not None
            ]
            tv_meta = obs.get("triggerVolume") or {}
            ev_name = str(obs.get("eventName") or "")
            actions = []
            for cand in ((obs.get("playbackControlPathEvidence") or {}).get("candidates") or []):
                if isinstance(cand, dict) and cand.get("storyKey"):
                    ck = resolve_story_key(str(cand["storyKey"])) or str(cand["storyKey"])
                    actions.append({
                        "actionName": str(cand.get("actionName") or ""),
                        "storyKey": ck,
                    })
            if not actions and skey:
                actions.append({"actionName": "PlayStory", "storyKey": skey})
            for slot in slots:
                bucket = frontier_by_slot.setdefault(
                    (lvl, sid, slot),
                    {
                        "shapes": shapes,
                        "eventName": ev_name,
                        "slotId": slot,
                        "triggerCountLimit": tv_meta.get("triggerCountLimit"),
                        "enterCheckOnGround": tv_meta.get("enterCheckOnGround"),
                        "usePointCheck": tv_meta.get("usePointCheck"),
                        "actions": [],
                    },
                )
                if not bucket["shapes"] and shapes:
                    bucket["shapes"] = shapes
                for act in actions:
                    if act not in bucket["actions"]:
                        bucket["actions"].append(act)

    # 7. Data Inspector LevelScript & LevelData interactive componentProperties + rope pairs
    native = selected_native_signature(export_root, game_root)
    ls_records, ls_audit = load_publication(data_root, export_root, "levelscript-data", native)
    ld_records, ld_audit = load_publication(data_root, export_root, "level-data", native)

    script_meta: dict[tuple[str, str], dict[str, Any]] = {}
    script_slot_props: dict[tuple[str, str, int], dict[str, Any]] = {}
    world_logic_props: dict[tuple[str, str], dict[str, Any]] = {}
    rope_endpoints_by_script: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    level_id_re = re.compile(r"(?:^|/)([a-z0-9]+_[a-z0-9_]+?)_lv_data", re.IGNORECASE)
    for rec in ld_records:
        if rec.get("status") not in {"named_exact", "bounded_partial", "exact"}:
            continue
        fields = (rec.get("payload") or {}).get("fields") or {}
        scene_raw = fields.get("sceneId")
        lvl = str(scene_raw.get("value") if isinstance(scene_raw, dict) else scene_raw or "").strip()
        if not lvl:
            src_rel = str((rec.get("source") or {}).get("path") or rec.get("id") or "")
            m_lvl = level_id_re.search(src_rel)
            lvl = m_lvl.group(1).lower() if m_lvl else ""
        if not lvl:
            continue
        ents = (fields.get("interactives") or {}).get("values") or []
        if not ents and isinstance((fields.get("interactives") or {}).get("value"), dict):
            ents = ((fields.get("interactives") or {}).get("value") or {}).get("rows") or []
        for ent in ents:
            if not isinstance(ent, dict) or ent.get("levelLogicId") is None:
                continue
            lid = str(ent["levelLogicId"])
            cprops = _extract_component_props(ent.get("componentProperties"))
            if cprops:
                world_logic_props[(lvl, lid)] = cprops

    for rec in ls_records:
        if rec.get("status") not in {"named_exact", "bounded_partial", "exact"}:
            continue
        src = str((rec.get("source") or {}).get("path") or rec.get("id") or "")
        m = LEVELSCRIPT_PATH_RE.search(src)
        if not m:
            continue
        lvl = m.group("level")
        sid = m.group("script")
        fields = (rec.get("payload") or {}).get("fields") or {}
        lst_tpl = str(fields.get("lstTemplatePath") or "").strip()

        # Collect direct Story playback actions in this script
        script_stories: list[tuple[str, str]] = []
        action_list = (
            (((fields.get("actionMap") or {}).get("dataMap") or {}).get("actionList"))
            or [
                (r.get("value") or {})
                for r in ((fields.get("actionMap") or {}).get("rows") or [])
                if isinstance(r, dict)
            ]
        )
        for act in action_list:
            if not isinstance(act, dict):
                continue
            wrapper = str(act.get("wrapperName") or act.get("typeName") or "")
            short_w = wrapper.rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
            if any(tok in short_w for tok in NON_PLAYBACK_WRAPPER_TOKENS):
                continue
            afields = act.get("fields") or ((act.get("value") or {}).get("fields") if isinstance(act.get("value"), dict) else None) or {}
            if not isinstance(afields, dict):
                continue
            for fname in STORY_ID_FIELDS:
                fval = afields.get(fname)
                raw_v = fval if isinstance(fval, str) else (fval.get("value") if isinstance(fval, dict) and fval.get("idRef", -1) == -1 else None)
                if isinstance(raw_v, str) and raw_v.strip():
                    rk = resolve_story_key(raw_v.strip())
                    if rk and (short_w, rk) not in script_stories:
                        script_stories.append((short_w, rk))

        tv_by_slot: dict[int, list[dict[str, Any]]] = {}
        for tv_ent in ((fields.get("triggerVolumes") or {}).get("entries") or []):
            if not isinstance(tv_ent, dict) or not isinstance(tv_ent.get("key"), int):
                continue
            inner = ((tv_ent.get("value") or {}).get("value") or {})
            shape_rows = ((inner.get("shapeList") or {}).get("rows") or (inner.get("shapeList") or {}).get("shapes") or [])
            shapes = [s for raw in shape_rows if (s := _normalize_shape(raw)) is not None]
            if shapes:
                tv_by_slot[int(tv_ent["key"])] = shapes

        script_meta[(lvl, sid)] = {
            "lstTemplatePath": lst_tpl,
            "stories": script_stories,
            "triggerVolumes": tv_by_slot,
        }

        for ient in ((fields.get("interactives") or {}).get("entries") or []):
            if not isinstance(ient, dict) or not isinstance(ient.get("key"), int):
                continue
            slot_id = int(ient["key"])
            ival = ient.get("value") or {}
            if not isinstance(ival, dict):
                continue
            cprops = _extract_component_props(ival.get("componentProperties"))
            ed_key = str(ival.get("entityDataIdKey") or "")
            pos = _finite_position(ival.get("position"))
            if cprops or lst_tpl:
                script_slot_props[(lvl, sid, slot_id)] = {
                    "props": cprops,
                    "entityDataIdKey": ed_key,
                }
            if pos and ed_key.startswith("int_rope_port"):
                rope_endpoints_by_script[(lvl, sid)].append({
                    "slotId": slot_id,
                    "detailId": ed_key,
                    "position": pos,
                })

    # 8. Build per-level Atlas sidecar
    level_summaries: list[dict[str, Any]] = []
    totals = Counter()

    target_entries = [
        row for row in map_entries
        if isinstance(row, dict) and row.get("id") and (levels is None or str(row["id"]) in levels)
    ]
    # Include variant levelIds as well!
    level_ids: list[str] = []
    seen_lvls: set[str] = set()
    for row in map_entries:
        if not isinstance(row, dict):
            continue
        candidates = [str(row.get("id") or "")] + [
            str(v.get("id") or "")
            for v in (row.get("variants") or [])
            if isinstance(v, dict)
        ]
        for lid in candidates:
            if lid and lid not in seen_lvls and (levels is None or lid in levels):
                seen_lvls.add(lid)
                level_ids.append(lid)

    for level_id in level_ids:
        map_path = _within_dir(maps_dir, f"{level_id}.json")
        map_payload = _read_json(map_path)
        if not isinstance(map_payload, dict):
            continue

        nodes_out: dict[str, dict[str, Any]] = {}
        level_counts = Counter()

        # Scene-level collectables summary (if declared in SceneCollectableItemTable)
        scene_items_info = []
        sc_row = scene_collectables.get(level_id) if isinstance(scene_collectables, dict) else None
        if isinstance(sc_row, dict):
            for sitem in sc_row.get("itemList") or []:
                if isinstance(sitem, dict):
                    lbl = _text_by_id(texts, sitem.get("infoLabel"))
                    img = str(sitem.get("imagePath") or "").rsplit("/", 1)[-1].lower()
                    scene_items_info.append({
                        "label": lbl,
                        "iconHref": icon_lookup.get(img, ""),
                    })

        for idx, mk in enumerate(map_payload.get("markers") or []):
            if not isinstance(mk, dict):
                continue
            identity = str(mk.get("identity") or f"idx:{idx}")
            kind = str(mk.get("kind") or "")
            sub_kind = str(mk.get("subKind") or "")
            detail_id = str(mk.get("detailId") or "")
            raw_label = str(mk.get("label") or "")

            enrichment: dict[str, Any] = {}
            display_label: dict[str, str] = {}
            subtitle: dict[str, str] = {}
            stories_list: list[dict[str, Any]] = []
            seen_story_keys: set[str] = set()
            docs_list: list[dict[str, Any]] = []
            items_list: list[dict[str, Any]] = []
            shape_obj: dict[str, Any] | None = None
            trigger_rule: dict[str, Any] | None = None
            icon_href = ""

            # Existing sceneKeys on marker
            for sk in mk.get("sceneKeys") or []:
                rk = resolve_story_key(str(sk))
                if rk and rk not in seen_story_keys:
                    seen_story_keys.add(rk)
                    s_sum = format_story_summary(rk, "exact")
                    if s_sum:
                        stories_list.append(s_sum)

            # MapMark icon & localized name
            mm = mk.get("mapMark")
            if isinstance(mm, dict) and mm.get("templateId"):
                mm_tpl = map_mark_temp.get(str(mm["templateId"]))
                if isinstance(mm_tpl, dict):
                    act_icon = str(mm_tpl.get("activeIcon") or "").strip().lower()
                    if act_icon and act_icon in icon_lookup:
                        icon_href = icon_lookup[act_icon]
                    mm_names = _text_by_id(texts, mm_tpl.get("name"))
                    if mm_names:
                        display_label = mm_names

            # A. Exact Story Trigger Volume
            m_st = STORY_TRIGGER_RE.match(identity)
            if m_st:
                sid = m_st.group("script")
                slot = int(m_st.group("slot"))
                f_hit = frontier_by_slot.get((level_id, sid, slot))
                s_meta = script_meta.get((level_id, sid)) or {}
                shapes = (f_hit or {}).get("shapes") or (s_meta.get("triggerVolumes") or {}).get(slot) or []
                if shapes:
                    shape_obj = {**shapes[0], "evidence": "exact"}
                    subtitle = _shape_summary(shape_obj)
                if f_hit:
                    ev_name = f_hit.get("eventName") or "ScriptEvent_OnLeaderEnterTriggerVolume"
                    rule_actions = []
                    for act in f_hit.get("actions") or []:
                        rk = act["storyKey"]
                        s_sum = format_story_summary(rk, "exact")
                        if s_sum and rk not in seen_story_keys:
                            seen_story_keys.add(rk)
                            stories_list.append(s_sum)
                        rule_actions.append({
                            "actionName": act["actionName"],
                            "storyKey": rk,
                            "preview": s_sum["preview"][:80] if s_sum else "",
                            "storyHref": s_sum["storyHref"] if s_sum else "",
                            "convHref": s_sum["convHref"] if s_sum else "",
                        })
                    trigger_rule = {
                        "when": {
                            "zh": EVENT_LABELS_ZH.get(ev_name, ev_name),
                            "en": EVENT_LABELS_EN.get(ev_name, ev_name),
                        },
                        "eventName": ev_name,
                        "slotId": slot,
                        "triggerCountLimit": f_hit.get("triggerCountLimit"),
                        "shapeSummary": subtitle,
                        "actions": rule_actions,
                        "evidence": "exact",
                    }
                if stories_list and not display_label:
                    s0 = stories_list[0]
                    short_p = s0["preview"][:26] + ("…" if len(s0["preview"]) > 26 else "")
                    lbl_text = f"{s0['key']} · {short_p}" if short_p else s0["key"]
                    display_label = {"zh": lbl_text, "en": lbl_text}

            # B. Mission Area Trigger
            m_ma = MISSION_AREA_RE.match(identity)
            if m_ma:
                area_id = m_ma.group("area")
                mission_id = m_ma.group("mission")
                ma_info = mission_areas.get(area_id)
                if ma_info:
                    shape_obj = ma_info["shape"]
                    subtitle = _shape_summary(shape_obj)
                mdet = ((map_payload.get("missionDetails") or {}).get(mission_id) or {})
                mname = str(mdet.get("name") or "").strip()
                if mname:
                    display_label = {
                        "zh": f"任务区域 · {mname} ({area_id})",
                        "en": f"Mission Area · {mname} ({area_id})",
                    }
                else:
                    display_label = {
                        "zh": f"任务区域 · {area_id}",
                        "en": f"Mission Area · {area_id}",
                    }

            # C. Interactive componentProperties (Script or World entity)
            cprops: dict[str, Any] = {}
            s_meta_curr: dict[str, Any] = {}
            m_sc = SCRIPT_IDENTITY_RE.match(identity)
            m_wd = WORLD_IDENTITY_RE.match(identity)
            if m_sc:
                sid = m_sc.group("script")
                slot = int(m_sc.group("slot"))
                cprops = ((script_slot_props.get((level_id, sid, slot)) or {}).get("props")) or {}
                s_meta_curr = script_meta.get((level_id, sid)) or {}
            elif m_wd:
                lid = m_wd.group("logic")
                cprops = world_logic_props.get((level_id, lid)) or {}

            click_prompt_key = cprops.get("click_option_name_list")
            if isinstance(click_prompt_key, list):
                click_prompt_key = click_prompt_key[0] if click_prompt_key else ""
            click_prompt = _text_by_string_key(str_key_texts, str(click_prompt_key or ""))

            type_id_val = cprops.get("type_id")
            if isinstance(type_id_val, str) and type_id_val.strip():
                tid = type_id_val.strip()
                # Check document tables first
                found_docs = resolve_document(tid)
                if found_docs:
                    docs_list.extend(found_docs)
                # Also check direct Story key
                rk = resolve_story_key(tid)
                if rk and rk not in seen_story_keys:
                    seen_story_keys.add(rk)
                    s_sum = format_story_summary(rk, "exact")
                    if s_sum:
                        stories_list.append(s_sum)
                        if not found_docs and (kind == "narrative" or detail_id.startswith("int_narrative") or sub_kind == "reading_terminal"):
                            docs_list.append({
                                "id": rk,
                                "docKind": "narrative_chip" if "radio" in rk else "world_text",
                                "title": {"zh": s_sum["preview"][:34] or rk, "en": s_sum["preview"][:34] or rk},
                                "subtitle": {"zh": f"{s_sum['kind']} · {s_sum['lineCount']} 行", "en": f"{s_sum['kind']} · {s_sum['lineCount']} lines"},
                                "contentKey": rk,
                                "convHref": s_sum["convHref"],
                                "storyHref": s_sum["storyHref"],
                                "preview": s_sum["preview"],
                                "radioKey": rk if s_sum["kind"] == "radio" else "",
                                "hasVoice": s_sum["hasVoice"],
                                "evidence": "exact",
                            })

            # Also check if atmospheric_npc_cluster or marker raw_label itself names an env_* / text_* / doc key
            if kind == "story" and sub_kind == "atmospheric_npc_cluster" and raw_label:
                rk = resolve_story_key(raw_label)
                if rk and rk not in seen_story_keys:
                    seen_story_keys.add(rk)
                    s_sum = format_story_summary(rk, "exact")
                    if s_sum:
                        stories_list.append(s_sum)
                if stories_list and not display_label:
                    s0 = stories_list[0]
                    spk = "、".join(s0["speakers"][:2])
                    snip = s0["preview"][:24] + ("…" if len(s0["preview"]) > 24 else "")
                    txt = f"{spk}: {snip}" if spk and snip else (snip or s0["key"])
                    display_label = {"zh": txt, "en": txt}

            if docs_list and not display_label:
                d0 = docs_list[0]
                display_label = d0["title"]
                if d0.get("subtitle"):
                    subtitle = d0["subtitle"]

            # Trigger rule for interactive objects that fire stories or script events
            if not trigger_rule and (docs_list or (stories_list and kind in {"narrative", "device", "npc"})):
                rule_acts = [
                    {
                        "actionName": "OpenDocument",
                        "storyKey": d.get("contentKey") or d["id"],
                        "preview": d.get("preview", "")[:80],
                        "storyHref": d.get("storyHref", ""),
                        "convHref": d.get("convHref", ""),
                    }
                    for d in docs_list
                ] or [
                    {
                        "actionName": "PlayStory",
                        "storyKey": s["key"],
                        "preview": s["preview"][:80],
                        "storyHref": s["storyHref"],
                        "convHref": s["convHref"],
                    }
                    for s in stories_list[:4]
                ]
                prompt_zh = f"（{click_prompt['zh']}）" if click_prompt.get("zh") else ""
                prompt_en = f" ({click_prompt['en']})" if click_prompt.get("en") else ""
                trigger_rule = {
                    "when": {
                        "zh": f"交互触发{prompt_zh}",
                        "en": f"Interact{prompt_en}",
                    },
                    "eventName": "LevelEvent_OnInteract",
                    "actions": rule_acts,
                    "evidence": "exact",
                }

            # D. Chests, Collectibles & Doodads
            if kind == "collectible" or sub_kind == "doodad":
                # Check CollectionTable
                col_row = collection_table.get(detail_id) if isinstance(collection_table, dict) else None
                if isinstance(col_row, dict) and col_row.get("itemId"):
                    f_it = format_item(str(col_row["itemId"]), "exact")
                    if f_it:
                        items_list.append(f_it)
                        if not display_label:
                            display_label = f_it["name"]
                        if not icon_href and f_it["iconHref"]:
                            icon_href = f_it["iconHref"]

                # Check DoodadGeneralTable
                dd_cand = resolve_doodad_entry(detail_id)
                if isinstance(dd_cand, dict):
                    dd_lbl = _text_by_id(texts, dd_cand.get("label"))
                    if dd_lbl and not display_label:
                        display_label = dd_lbl
                    if dd_cand.get("itemId"):
                        f_it = format_item(str(dd_cand["itemId"]), "exact")
                        if f_it:
                            items_list.append(f_it)
                    rw_ids = list(dd_cand.get("pickableRewardId") or []) + list(dd_cand.get("breakedDropRewardId") or [])
                    for r_it in reward_items(rw_ids):
                        if all(x["itemId"] != r_it["itemId"] for x in items_list):
                            items_list.append(r_it)
                    if items_list and not display_label:
                        display_label = items_list[0]["name"]
                    if items_list and not icon_href and items_list[0].get("iconHref"):
                        icon_href = items_list[0]["iconHref"]

                if detail_id.lower() in CORE_MINE_LABELS and not display_label:
                    mzh, men = CORE_MINE_LABELS[detail_id.lower()]
                    display_label = {"zh": mzh, "en": men}
                if detail_id.startswith("int_collection_common") and not display_label:
                    display_label = {"zh": "可收集调查物 / 物资", "en": "Collectible item"}

                # Check Chest subtype + puzzle template
                if sub_kind == "chest" or detail_id.startswith("int_trchest"):
                    for stem, czh, cen in CHEST_SUBTYPES:
                        if detail_id == stem or detail_id.startswith(stem + "_"):
                            if not display_label:
                                display_label = {"zh": czh, "en": cen}
                            break
                    lst_tpl = s_meta_curr.get("lstTemplatePath") or ""
                    for token, gzh, gen in LST_GRAPH_LABELS:
                        if token.lower() in lst_tpl.lower():
                            subtitle = {"zh": gzh, "en": gen}
                            break
                    if not icon_href:
                        icon_href = icon_lookup.get("icon_map_chest", "")

                if sub_kind == "shards" and not display_label:
                    display_label = {"zh": "醚质碎片 / 可击碎箱石", "en": "Destructible crate / shard"}

            # E. Refined Interactive / Device labels
            for stem, _, rzh, ren in REFINED_INTERACTIVE_STEMS:
                if detail_id == stem or detail_id.startswith(stem + "_"):
                    if not display_label:
                        display_label = {"zh": rzh, "en": ren}
                    if click_prompt and not subtitle:
                        subtitle = click_prompt
                    # If an int_event_trigger belongs to a LevelScript with direct story playback, surface it as conditional context!
                    if stem == "int_event_trigger" and s_meta_curr.get("stories") and not stories_list:
                        for _, rk in s_meta_curr["stories"][:3]:
                            s_sum = format_story_summary(rk, "conditional")
                            if s_sum:
                                stories_list.append(s_sum)
                    break

            # F. NPCs & Standing World Characters
            char_info = None
            if kind == "npc" or detail_id.startswith("npc_"):
                char_info = resolve_npc_character(detail_id, raw_label)
                if char_info:
                    if char_info.get("name") and not display_label:
                        display_label = char_info["name"]
                    for etk in char_info.get("envTalkKeys") or []:
                        if etk not in seen_story_keys:
                            seen_story_keys.add(etk)
                            s_sum = format_story_summary(etk, "exact")
                            if s_sum:
                                stories_list.append(s_sum)

            cat_group = (
                "item_combat"
                if (items_list or detail_id.lower() in CORE_MINE_LABELS)
                else _category_group(kind, sub_kind, detail_id, bool(docs_list), bool(stories_list))
            )
            level_counts[f"group:{cat_group}"] += 1
            if shape_obj:
                level_counts["triggerShapes"] += 1
            if docs_list:
                level_counts["documents"] += len(docs_list)
            if stories_list:
                level_counts["stories"] += len(stories_list)
            if items_list:
                level_counts["items"] += len(items_list)
            if char_info:
                level_counts["characters"] += 1

            enrichment["categoryGroup"] = cat_group
            if display_label:
                enrichment["displayLabel"] = display_label
            if subtitle:
                enrichment["subtitle"] = subtitle
            if click_prompt:
                enrichment["interactPrompt"] = click_prompt
            if icon_href:
                enrichment["iconHref"] = icon_href
            if shape_obj:
                enrichment["shape"] = shape_obj
            if trigger_rule:
                enrichment["triggerRule"] = trigger_rule
            if docs_list:
                enrichment["documents"] = docs_list
            if stories_list:
                enrichment["stories"] = stories_list
            if items_list:
                enrichment["items"] = items_list
            if char_info:
                enrichment["character"] = char_info

            nodes_out[identity] = enrichment

        # 9. Build intra-script rope/zipline polylines
        polylines: list[dict[str, Any]] = []
        for (lvl, sid), pts in sorted(rope_endpoints_by_script.items()):
            if lvl != level_id or len(pts) != 2:
                continue
            p0, p1 = pts[0]["position"], pts[1]["position"]
            dist = math.hypot(float(p0["x"]) - float(p1["x"]), float(p0["z"]) - float(p1["z"]))
            if 1.0 <= dist <= 400.0:
                polylines.append({
                    "kind": "rope",
                    "scriptId": sid,
                    "from": p0,
                    "to": p1,
                    "distanceMeters": round(dist, 1),
                    "evidence": "exact",
                })

        level_counts["polylines"] = len(polylines)
        totals.update(level_counts)

        level_doc = {
            "schema": SCHEMA,
            "levelId": level_id,
            "language": language,
            "boundary": BOUNDARY,
            "counts": dict(level_counts),
            "sceneCollectables": scene_items_info,
            "polylines": polylines,
            "nodes": nodes_out,
        }
        write_json(_within_dir(out_dir, f"{level_id}.json"), level_doc)
        level_summaries.append({
            "levelId": level_id,
            "path": f"{level_id}.json",
            "nodeCount": len(nodes_out),
            "counts": dict(level_counts),
        })

    index_doc = {
        "schema": SCHEMA,
        "language": language,
        "boundary": BOUNDARY,
        "levelscriptPublication": ls_audit.get("status", "unavailable"),
        "leveldataPublication": ld_audit.get("status", "unavailable"),
        "levelCount": len(level_summaries),
        "totals": dict(totals),
        "levels": level_summaries,
    }
    write_json(out_dir / "index.json", index_doc)
    return index_doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map-root", type=Path, default=REPO_ROOT / "webui/data/map_recovery")
    parser.add_argument("--language", default="CN")
    parser.add_argument("--data-root", type=Path, default=REPO_ROOT / "webui/data/data_inspector")
    parser.add_argument(
        "--frontier-path",
        type=Path,
        default=REPO_ROOT / "webui/data/_build/story/recovery/native_receiver_activation_frontier.json",
    )
    parser.add_argument("--export-root", type=Path, default=EXPORT_LAYOUT.root)
    parser.add_argument("--game-root", type=Path, default=None)
    parser.add_argument("--level", action="append", default=None)
    args = parser.parse_args(argv)

    lang = str(args.language or "CN").upper()
    summary = build(
        map_root=args.map_root,
        lang_root=REPO_ROOT / f"webui/data/lang/{lang}",
        data_root=args.data_root,
        frontier_path=args.frontier_path,
        export_root=args.export_root,
        language=lang,
        game_root=args.game_root,
        levels=set(args.level) if args.level else None,
    )
    t = summary["totals"]
    print(
        f"map atlas enrichment: {summary['levelCount']} levels, "
        f"{t.get('triggerShapes', 0)} trigger shapes, "
        f"{t.get('documents', 0)} documents, "
        f"{t.get('stories', 0)} story bindings, "
        f"{t.get('items', 0)} item drops, "
        f"{t.get('characters', 0)} characters, "
        f"{t.get('polylines', 0)} rope links"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
