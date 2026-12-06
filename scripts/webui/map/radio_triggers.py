"""Recover ``radio_*`` trigger mechanisms, playback semantics, and spatial carriers.

Synthesizes all client-side ``radio_*`` trigger carriers across:
* ``Table/RadioTable.json`` (authored ``priority``, ``continueAfterDialog``,
  ``continueAfterRadio``, ``radioContinueType``, ``is3D`` line routing);
* ``LevelScriptData`` + ``LevelScriptTemplateData`` unified ``actionMap.dataMap``
  node graphs (``headerList -> getterList -> actionList`` across all 10 control-flow
  edge fields + intra-script ``CallServer -> ScriptEvent_OnCustomEvent``, dynamic
  ``paramSource == 200`` ``levelScriptBriefDataDict`` property bindings,
  ``Play3DRadio`` / ``Play3DRadioAndWait`` 3D emitters, exact ``triggerVolumes[slotId]``,
  entity ``slotId`` / ``logicId`` targets, spawner/encounter hosts, and patrol
  checkpoints);
* ``Json/MissionRuntimeAsset/*.json`` ``clientActionMapKey`` quest lifecycle hooks
  (``1 = OnStartClientAction``, ``2 = OnSucceedClientAction``, ``4 = OnFailedClientAction``);
* ``LevelData`` spatial radio carriers (``functionArea`` ``RadioTriggerZoneData``,
  ``airWalls`` ``pushBackRadioId``, ``npcPatrol`` / ``charPatrol`` ``PatrolSubAction``,
  ``interactives`` ``componentProperties``);
* Table / GameplayConfig / Combat carriers (``FocusModeInstanceTable``,
  ``FactoryBuildingPanelLock``, ``GameModeTable``, ``InnRadioTable``,
  ``AudioRadioContinueTable``, ``ReadingPopUpTable``, ``PrtsMultimedia``,
  ``NumIdStrTable``, ``skill-data``, and ``buff-data``).
"""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re
from typing import Any

LEVELSCRIPT_PATH_RE = re.compile(
    r"LevelScriptData/(?P<level>[^/]+)/(?P<script>[^/.]+)\.json$",
    re.IGNORECASE,
)
RADIO_TOKEN_RE = re.compile(r"\bradio_[a-z0-9_]+\b", re.IGNORECASE)

SCALAR_NEXT_FIELDS = (
    "nextID",
    "onTrueID",
    "onFalseID",
    "defaultID",
    "doID",
    "onBreakID",
    "successID",
    "failID",
)
LIST_NEXT_FIELDS = ("idList", "caseIDList")

RADIO_PLAYBACK_WRAPPERS = frozenset({
    "PlayRadio",
    "PlayRadioAndWait",
    "Play3DRadio",
    "Play3DRadioAndWait",
    "FlushAndPlayRadio",
    "FacSetInteractLockedState",
})


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def _finite_pos(val: Any) -> dict[str, float | None] | None:
    if isinstance(val, (list, tuple)) and len(val) >= 3:
        try:
            x, y, z = float(val[0]), float(val[1]), float(val[2])
            return {"x": round(x, 4), "y": round(y, 4), "z": round(z, 4)}
        except (TypeError, ValueError):
            return None
    if isinstance(val, dict):
        rx = val.get("x")
        rz = val.get("z")
        ry = val.get("y")
        if rx is None or rz is None:
            return None
        try:
            return {
                "x": round(float(rx), 4),
                "y": round(float(ry), 4) if ry is not None else None,
                "z": round(float(rz), 4),
            }
        except (TypeError, ValueError):
            return None
    return None


def _param_val(node: Any) -> Any:
    if isinstance(node, dict):
        if "constValue" in node:
            return node["constValue"]
        if "value" in node:
            return node["value"]
    return node


def _extract_properties_dict(raw_props: Any) -> dict[str, list[str]]:
    """Extract ``prop_key -> [string values]`` from LevelScript / LevelData property blocks."""
    out: dict[str, list[str]] = defaultdict(list)
    entries: list[Any] = []
    if isinstance(raw_props, dict):
        entries = raw_props.get("values") or raw_props.get("entries") or raw_props.get("rows") or []
    elif isinstance(raw_props, list):
        entries = raw_props
    for item in entries:
        if not isinstance(item, dict):
            continue
        k = str(item.get("key") or item.get("name") or "").strip()
        if not k:
            continue
        val_obj = item.get("value")
        if isinstance(val_obj, str) and val_obj.strip():
            out[k].append(val_obj.strip())
            continue
        if isinstance(val_obj, dict):
            s_direct = val_obj.get("valueString") or val_obj.get("value")
            if isinstance(s_direct, str) and s_direct.strip():
                out[k].append(s_direct.strip())
            va = val_obj.get("valueArray")
            if isinstance(va, dict):
                for elem in va.get("values") or va.get("rows") or []:
                    if isinstance(elem, dict) and isinstance(elem.get("valueString"), str) and elem["valueString"].strip():
                        out[k].append(elem["valueString"].strip())
                    elif isinstance(elem, str) and elem.strip():
                        out[k].append(elem.strip())
    return out


def _load_dataset_records(datasets_dir: Path, ds_name: str) -> list[dict[str, Any]]:
    ds_path = datasets_dir / ds_name
    idx_doc = _read_json(ds_path / "index.json") or {}
    shards = sorted({str(c.get("shard")) for c in (idx_doc.get("catalog") or []) if c.get("shard")})
    if not shards and ds_path.is_dir():
        shards = [p.name for p in sorted(ds_path.glob("records.*.json"))]
    out: list[dict[str, Any]] = []
    for sh in shards:
        doc = _read_json(ds_path / sh) or {}
        recs = doc.get("records", doc)
        if isinstance(recs, dict):
            out.extend(v for v in recs.values() if isinstance(v, dict))
        elif isinstance(recs, list):
            out.extend(v for v in recs if isinstance(v, dict))
    return out


def _summarize_header_event(short_header: str, hfields: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return ``(mechanism, badge_zh, badge_en, extra_detail)`` for an ActionHeader."""
    name = short_header.split("_", 1)[-1] if "_" in short_header else short_header
    if "OnLeaderEnterTriggerVolumeList" in short_header:
        slots = _param_val(hfields.get("triggerSlotIds"))
        s_txt = ",".join(str(x) for x in (slots or [])[:3]) if isinstance(slots, list) else ""
        return "trigger_volume", f"进入触发区组 #{s_txt}", f"Enter Trigger Group #{s_txt}", short_header
    if "OnLeaderEnterTriggerVolume" in short_header:
        slot = _param_val(hfields.get("triggerSlotIdFilter"))
        s_txt = f" #{slot}" if isinstance(slot, int) and slot > 0 else ""
        return "trigger_volume", f"踏入触发区{s_txt}", f"Enter Trigger{s_txt}", short_header
    if "OnLeaderLeaveTriggerVolume" in short_header:
        slot = _param_val(hfields.get("triggerSlotIdFilter"))
        s_txt = f" #{slot}" if isinstance(slot, int) and slot > 0 else ""
        return "trigger_volume", f"离开触发区{s_txt}", f"Leave Trigger{s_txt}", short_header
    if "PatrolCheckpointReach" in short_header or "OnPatrolEvent" in short_header:
        pid = _param_val(hfields.get("filteredPatrolId") or hfields.get("patrolIdFilter"))
        pt = _param_val(hfields.get("filteredPointIndex"))
        suffix = f" #{pid}" + (f"·点{pt}" if isinstance(pt, int) and pt >= 0 else "") if pid else ""
        suffix_en = f" #{pid}" + (f" Pt {pt}" if isinstance(pt, int) and pt >= 0 else "") if pid else ""
        return "patrol_checkpoint", f"NPC巡逻抵达{suffix}", f"Patrol Checkpoint{suffix_en}", short_header
    if "OnInteractiveStateChanged" in short_header or "OnInteract" in short_header:
        return "interactive_state", "交互机关状态变更", "Interactive State Change", short_header
    if "OnBeingScanned" in short_header:
        return "scan_trigger", "扫描目标触发", "Scan Target", short_header
    if "Spawner" in short_header or "Encounter" in short_header:
        return "spawner_wave", "战斗波次/遭遇触发", "Combat Spawner / Encounter", short_header
    if "OnBattleSignal" in short_header:
        sig = _param_val(hfields.get("signalId")) or ""
        return "battle_signal", f"战斗信号 {sig}".strip(), f"Battle Signal {sig}".strip(), short_header
    if "HpChanged" in short_header or "EntityDie" in short_header or "CastSkill" in short_header or "EnemyInFight" in short_header:
        return "combat_event", "敌人血量/技能/击败触发", "Combat HP / Skill / Defeat", short_header
    if "OnDialogExit" in short_header:
        did = _param_val(hfields.get("filteredDialogId")) or ""
        return "dialog_exit", f"对话结束衔接 {did}".strip(), f"After Dialog {did}".strip(), short_header
    if "OnQuestStateChanged" in short_header:
        qid = _param_val(hfields.get("filtedQuestId")) or ""
        return "quest_state", f"任务阶段推进 {qid}".strip(), f"Quest State {qid}".strip(), short_header
    if "OnTeleportFinish" in short_header:
        return "teleport_arrival", "传送落地触发", "After Teleport Arrival", short_header
    if "OnGuideGroupComplete" in short_header:
        gid = _param_val(hfields.get("guideGroupId") or hfields.get("guideIdFilter")) or ""
        return "guide_complete", f"教程完成 {gid}".strip(), f"Guide Complete {gid}".strip(), short_header
    if "OnScriptStageChanged" in short_header:
        stg = _param_val(hfields.get("newStageFilter"))
        s_txt = f" #{stg}" if isinstance(stg, int) else ""
        return "script_stage", f"脚本阶段切换{s_txt}", f"Script Stage{s_txt}", short_header
    if "OnCustomEvent" in short_header:
        ek = _param_val(hfields.get("eventKey")) or ""
        return "custom_script_event", f"脚本事件 {ek}".strip(), f"Script Event {ek}".strip(), short_header
    return "script_event", f"脚本触发 ({name})", f"Script ({name})", short_header


def index_radio_triggers(
    *,
    export_root: Path,
    data_root: Path,
    ls_records: list[dict[str, Any]],
    ld_records: list[dict[str, Any]],
    envelopes: dict[tuple[str, str], dict[str, Any]],
    map_entities_by_level: dict[str, dict[str, dict[str, Any]]],
    canonical_key,
) -> dict[str, Any]:
    """Index all ``radio_*`` playback semantics, trigger graphs, and spatial carriers."""
    datasets_dir = data_root / "data_inspector" / "datasets"
    active_client_radios: set[str] = set()
    triggers_by_radio: dict[str, dict[str, Any]] = {}
    placements_by_radio: dict[str, list[dict[str, Any]]] = defaultdict(list)
    quest_bindings_by_radio: dict[str, list[str]] = defaultdict(list)

    def mark_active(raw_id: Any) -> str:
        if not isinstance(raw_id, str) or not raw_id.strip():
            return ""
        ck = canonical_key(raw_id.strip())
        if ck and ck.startswith("radio_"):
            active_client_radios.add(ck)
            return ck
        low = raw_id.strip().lower()
        if low.startswith("radio_"):
            active_client_radios.add(low)
            return low
        return ""

    # 1. Load RadioTable.json authored playback properties
    radio_table = _read_json(export_root / "game" / "Table" / "RadioTable.json") or {}
    radio_meta: dict[str, dict[str, Any]] = {}
    all_radio_table_keys: set[str] = set()
    if isinstance(radio_table, dict):
        for raw_rk, row in radio_table.items():
            if not isinstance(row, dict):
                continue
            rk = canonical_key(raw_rk) or str(raw_rk).strip()
            if not rk.startswith("radio_"):
                continue
            all_radio_table_keys.add(rk)
            lines = row.get("radioSingleDataList") or []
            is_3d = any(isinstance(l, dict) and bool(l.get("is3D")) for l in lines)
            speakers = []
            for l in lines:
                if isinstance(l, dict):
                    sp = str(l.get("actorNameId") or "").strip()
                    if sp and sp not in speakers:
                        speakers.append(sp)
            radio_meta[rk] = {
                "priority": int(row.get("priority") if row.get("priority") is not None else 3),
                "continueAfterDialog": bool(row.get("continueAfterDialog")),
                "continueAfterRadio": bool(row.get("continueAfterRadio")),
                "radioContinueType": int(row.get("radioContinueType") or 0),
                "is3D": is_3d,
                "lineCount": len(lines),
                "speakers": speakers[:4],
            }

    def attach_trigger(
        rk: str,
        *,
        mechanism: str,
        badge_zh: str,
        badge_en: str,
        detail_zh: str,
        detail_en: str,
        rank: int,
        conditions: list[str] | None = None,
        emitter: dict[str, Any] | None = None,
        only_once: bool | None = None,
    ) -> None:
        if not rk:
            return
        cur = triggers_by_radio.get(rk)
        if cur is not None and int(cur.get("_rank", 99)) <= rank:
            if emitter and not cur.get("emitter"):
                cur["emitter"] = emitter
            return
        meta = radio_meta.get(rk) or {}
        pb: dict[str, Any] = {
            "priority": meta.get("priority", 3),
            "is3D": bool(meta.get("is3D") or emitter),
            "continueAfterDialog": bool(meta.get("continueAfterDialog")),
            "continueAfterRadio": bool(meta.get("continueAfterRadio")),
            "lineCount": meta.get("lineCount", 0),
        }
        if only_once is not None:
            pb["onlyOnce"] = only_once
        entry: dict[str, Any] = {
            "_rank": rank,
            "mechanism": mechanism,
            "badge": {"zh": badge_zh, "en": badge_en},
            "detail": {"zh": detail_zh, "en": detail_en},
            "playback": pb,
        }
        if conditions:
            entry["conditions"] = conditions[:4]
        if emitter:
            entry["emitter"] = emitter
        triggers_by_radio[rk] = entry

    # 2. Index NpcProxyTable positions for Play3DRadio npcProxyId fallback
    npc_proxy_pos: dict[str, tuple[str, dict[str, float | None], str]] = {}
    npc_proxy_tbl = (_read_json(export_root / "game" / "Json" / "GameplayConfig" / "NpcProxyTable.json") or {}).get("dataTable") or {}
    if isinstance(npc_proxy_tbl, dict):
        for pid, prow in npc_proxy_tbl.items():
            if not isinstance(prow, dict):
                continue
            p_pos = _finite_pos(prow.get("position"))
            p_lvl = str(prow.get("levelId") or "").strip()
            if p_pos and p_lvl:
                npc_proxy_pos[str(pid)] = (p_lvl, p_pos, str(prow.get("npcId") or pid))
    for lvl, ent_map in map_entities_by_level.items():
        for marker in ent_map.values():
            npid = str(marker.get("npcProxyId") or "").strip()
            if npid and marker.get("position"):
                npc_proxy_pos.setdefault(npid, (lvl, marker["position"], str(marker.get("label") or npid)))

    # 3. Sweep LevelData for entities, spawners, patrols, airWalls, functionArea, and script properties
    ld_entity_pos: dict[tuple[str, str], tuple[dict[str, float | None], str]] = {}
    ld_spawners: dict[tuple[str, str], dict[str, float | None]] = {}
    ld_script_spawners: dict[tuple[str, str], list[dict[str, float | None]]] = defaultdict(list)
    ld_patrol_pts: dict[tuple[str, int, int], dict[str, float | None]] = {}
    ld_script_props: dict[tuple[str, str], dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    airwalls_by_group: dict[str, tuple[str, dict[str, float | None], dict[str, Any] | None]] = {}

    for rec in ld_records:
        if rec.get("status") not in {"named_exact", "bounded_partial", "exact"}:
            continue
        fields = (rec.get("payload") or {}).get("fields") or {}
        scene_raw = fields.get("sceneId")
        level_id = str(scene_raw.get("value") if isinstance(scene_raw, dict) else scene_raw or "").strip()
        if not level_id:
            m_id = re.search(r"(?:^|/)([a-z0-9]+_[a-z0-9_]+?)_lv_data", str(rec.get("id") or ""), re.IGNORECASE)
            level_id = m_id.group(1) if m_id else ""
        if not level_id:
            continue

        # 3a. Entities (interactives, enemies, npcs) — note ['value']['rows']!
        for coll in ("interactives", "enemies", "npcs"):
            rows = ((fields.get(coll) or {}).get("value") or {}).get("rows") or []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                inner = (row.get("levelEntityData") or {}).get("fields") if coll == "npcs" and isinstance(row.get("levelEntityData"), dict) else row
                if not isinstance(inner, dict):
                    continue
                lid = str(inner.get("levelLogicId") or "").strip()
                pos = _finite_pos(inner.get("position"))
                dkey = str(inner.get("entityDataIdKey") or coll)
                if lid and pos:
                    ld_entity_pos[(level_id, lid)] = (pos, dkey)
                # Direct componentProperties radio_* on world interactives
                if coll == "interactives" and pos:
                    raw_cp = json.dumps(row.get("componentProperties") or row.get("properties") or "", ensure_ascii=False)
                    for r_tok in set(RADIO_TOKEN_RE.findall(raw_cp)):
                        rk = mark_active(r_tok)
                        if rk:
                            placements_by_radio[rk].append({
                                "placementTier": "exact",
                                "evidenceGrade": "exact",
                                "levelId": level_id,
                                "position": pos,
                                "markerKind": "device",
                                "markerSubKind": "interactive",
                                "label": dkey,
                                "evidence": f"Exact LevelData interactive component ({dkey})",
                            })
                            attach_trigger(
                                rk,
                                mechanism="interactive_prop",
                                badge_zh=f"场景交互物 ({dkey})",
                                badge_en=f"World Interactive ({dkey})",
                                detail_zh=f"绑定在场景交互实体 {dkey} (#{lid}) 组件属性中",
                                detail_en=f"Bound on LevelData interactive {dkey} (#{lid}) componentProperties",
                                rank=2,
                            )

        # 3b. Spawners
        for srow in (((fields.get("spawners") or {}).get("value") or {}).get("rows") or []):
            if not isinstance(srow, dict):
                continue
            sp_id = str(srow.get("spawnerId") or "").strip()
            bs_id = str(srow.get("belongLevelScriptId") or "").strip()
            s_pos = _finite_pos(srow.get("position"))
            if sp_id and s_pos:
                ld_spawners[(level_id, sp_id)] = s_pos
                if bs_id and bs_id != "0":
                    ld_script_spawners[(level_id, bs_id)].append(s_pos)

        # 3c. Patrol checkpoints + PatrolSubAction.radioId
        for pcoll in ("npcPatrol", "patrols", "charPatrol"):
            p_outer = (fields.get(pcoll) or {}).get("value") or {}
            prows = p_outer.get("rows") or p_outer.get("value") or (p_outer if isinstance(p_outer, list) else [])
            for prow in prows:
                if not isinstance(prow, dict):
                    continue
                pat_id = prow.get("patrolId")
                pts_outer = prow.get("points") or {}
                pts = pts_outer.get("rows") or pts_outer.get("value") or (pts_outer if isinstance(pts_outer, list) else [])
                for pt_idx, pt in enumerate(pts):
                    if not isinstance(pt, dict):
                        continue
                    pt_pos = _finite_pos(pt.get("position"))
                    if not pt_pos:
                        continue
                    if isinstance(pat_id, int):
                        ld_patrol_pts[(level_id, pat_id, pt_idx)] = pt_pos
                    acts_outer = pt.get("actions") or {}
                    acts = acts_outer.get("rows") or acts_outer.get("value") or (acts_outer if isinstance(acts_outer, list) else [])
                    for act in acts:
                        if not isinstance(act, dict):
                            continue
                        rk = mark_active(act.get("radioId"))
                        if not rk:
                            continue
                        atype = int(act.get("type") or 6)
                        rad = float(act.get("radius") or 0.0)
                        wtime = float(act.get("radioWaitTime") or 0.0)
                        shape = {"type": "sphere", "position": pt_pos, "radius": round(rad, 3)} if atype == 9 and rad > 0 else None
                        placements_by_radio[rk].append({
                            "placementTier": "script_envelope",
                            "evidenceGrade": "conditional",
                            "levelId": level_id,
                            "position": pt_pos,
                            "shape": shape,
                            "envelopeKind": "patrolCheckpoint",
                            "evidence": f"Authored {pcoll} #{pat_id} checkpoint #{pt_idx} PatrolSubAction (conditional)",
                        })
                        mode_zh = f"靠近 {rad:g}m 触发" if atype == 9 else (f"驻留 {wtime:g}s 触发" if atype == 10 else "抵达路点触发")
                        mode_en = f"Within {rad:g}m" if atype == 9 else (f"Wait {wtime:g}s" if atype == 10 else "At Checkpoint")
                        attach_trigger(
                            rk,
                            mechanism="patrol_checkpoint",
                            badge_zh=f"巡逻路点 #{pat_id}·{pt_idx} ({mode_zh})",
                            badge_en=f"Patrol #{pat_id} Pt {pt_idx} ({mode_en})",
                            detail_zh=f"NPC 巡逻路线 #{pat_id} 第 {pt_idx} 路点子动作 ({mode_zh})",
                            detail_en=f"Authored {pcoll} #{pat_id} point #{pt_idx} PatrolSubAction ({mode_en})",
                            rank=3,
                        )

        # 3d. LevelData.functionArea -> RadioTriggerZoneData
        fa_fields = (((fields.get("functionArea") or {}).get("value") or {}).get("fields") or {})
        base_rows = (fa_fields.get("baseData") or {}).get("rows") or []
        spec_rows = (fa_fields.get("specificDatas") or {}).get("rows") or []
        for b_row, s_wrap in zip(base_rows, spec_rows):
            if not isinstance(b_row, dict) or not isinstance(s_wrap, dict):
                continue
            s_val = s_wrap.get("value") or {}
            if not isinstance(s_val, dict) or "RadioTriggerZoneData" not in str(s_wrap.get("specificDataType") or s_val.get("recordType") or ""):
                continue
            rk = mark_active(s_val.get("radioId"))
            z_pos = _finite_pos(b_row.get("postion") or b_row.get("position"))
            if not rk or not z_pos:
                continue
            stype = int(b_row.get("shapeType") or 1)
            z_shape: dict[str, Any] | None = None
            if stype == 2 and b_row.get("radius"):
                z_shape = {"type": "sphere", "position": z_pos, "radius": round(float(b_row["radius"]), 3)}
            elif stype == 1 and isinstance(b_row.get("size"), (list, dict)):
                sz = b_row["size"]
                sx = sz[0] if isinstance(sz, list) and len(sz) >= 3 else (sz.get("x") if isinstance(sz, dict) else None)
                sz_z = sz[2] if isinstance(sz, list) and len(sz) >= 3 else (sz.get("z") if isinstance(sz, dict) else None)
                if sx and sz_z:
                    z_shape = {"type": "box", "position": z_pos, "size": {"x": round(float(sx), 3), "z": round(float(sz_z), 3)}}
            trig_id = str(s_val.get("triggerId") or b_row.get("uniqueId") or "")
            placements_by_radio[rk].append({
                "placementTier": "exact",
                "evidenceGrade": "exact",
                "levelId": level_id,
                "position": z_pos,
                "shape": z_shape,
                "markerKind": "trigger",
                "markerSubKind": "radio_trigger_zone",
                "evidence": f"Exact LevelData.functionArea RadioTriggerZoneData ({trig_id})",
            })
            conds = [
                f"{k}={s_val[k]}"
                for k in ("hideBeforeMissionId", "hideAfterMissionId", "hideCompleteMissionId")
                if s_val.get(k)
            ]
            attach_trigger(
                rk,
                mechanism="radio_trigger_zone",
                badge_zh=f"进入通讯触发区 {trig_id}".strip(),
                badge_en=f"Radio Trigger Zone {trig_id}".strip(),
                detail_zh=f"LevelData.functionArea 3D 通讯触发区域 {trig_id}",
                detail_en=f"LevelData.functionArea 3D RadioTriggerZoneData {trig_id}",
                rank=1,
                conditions=conds,
                only_once=bool(s_val.get("useRadioTriggerOnce")),
            )

        # 3e. LevelData.airWalls -> pushBackRadioId
        for aw in (((fields.get("airWalls") or {}).get("value") or {}).get("rows") or []):
            if not isinstance(aw, dict):
                continue
            bounds = aw.get("bounds") or {}
            aw_pos = _finite_pos(bounds.get("center"))
            b_size = bounds.get("size")
            aw_shape: dict[str, Any] | None = None
            if aw_pos and isinstance(b_size, list) and len(b_size) >= 3:
                aw_shape = {"type": "box", "position": aw_pos, "size": {"x": round(float(b_size[0]), 3), "z": round(float(b_size[2]), 3)}}
            gid = str(aw.get("groupId") or "")
            if gid and aw_pos:
                airwalls_by_group[gid] = (level_id, aw_pos, aw_shape)
            rk = mark_active(aw.get("pushBackRadioId"))
            if rk and aw_pos:
                placements_by_radio[rk].append({
                    "placementTier": "script_envelope",
                    "evidenceGrade": "conditional",
                    "levelId": level_id,
                    "position": aw_pos,
                    "shape": aw_shape,
                    "envelopeKind": "airWallBoundary",
                    "evidence": f"LevelData.airWalls #{gid} pushBackRadioId boundary centroid",
                })
                attach_trigger(
                    rk,
                    mechanism="airwall_pushback",
                    badge_zh="触碰空气墙边界劝返",
                    badge_en="AirWall Boundary Pushback",
                    detail_zh=f"玩家触碰关卡边界空气墙 #{gid} (AirWallGroup.pushBackRadioId) 时播放",
                    detail_en=f"Played when touching active boundary AirWallGroup #{gid} (pushBackRadioId)",
                    rank=2,
                )

        # 3f. levelScriptBriefDataDict dynamic property overrides
        lsb = (
            ((fields.get("levelScriptBriefDataDict") or {}).get("value") or {}).get("entries")
            or ((fields.get("levelScriptBriefs") or {}).get("rows"))
            or []
        )
        for entry in lsb:
            if not isinstance(entry, dict):
                continue
            sid = str(entry.get("scriptId") if entry.get("scriptId") is not None else entry.get("key") or "").strip()
            if not sid:
                continue
            inner_val = ((entry.get("value") or {}).get("value") or {}).get("fields") or entry.get("value") or entry
            props = _extract_properties_dict(inner_val.get("properties") if isinstance(inner_val, dict) else None)
            for pk, pvals in props.items():
                ld_script_props[(level_id, sid)][pk].extend(pvals)
                for pv in pvals:
                    mark_active(pv)
            # Encounter @<id>_spawner_id property
            for pk, pvals in props.items():
                if pk.endswith("_spawner_id"):
                    for pv in pvals:
                        if (level_id, pv) in ld_spawners:
                            ld_script_spawners[(level_id, sid)].append(ld_spawners[(level_id, pv)])

    # 4. Load LevelScriptTemplateData for lstTemplatePath fallback
    templates_by_stem: dict[str, dict[str, Any]] = {}
    for trec in _load_dataset_records(datasets_dir, "levelscript-template-data"):
        tid = str(trec.get("id") or "")
        stem = Path(tid).stem.lower()
        tfields = (trec.get("payload") or {}).get("fields") or {}
        if stem and tfields:
            templates_by_stem[stem] = tfields
            for r_tok in set(RADIO_TOKEN_RE.findall(json.dumps(tfields, ensure_ascii=False))):
                mark_active(r_tok)

    # 5. Walk LevelScriptData headerList -> getterList -> actionList
    for rec in ls_records:
        if rec.get("status") not in {"named_exact", "bounded_partial", "exact"}:
            continue
        rec_source = str((rec.get("source") or {}).get("path") or "")
        rec_id = str(rec.get("id") or "")
        m_ls = LEVELSCRIPT_PATH_RE.search(rec_source) or LEVELSCRIPT_PATH_RE.search(rec_id)
        if not m_ls:
            continue
        level_id = m_ls.group("level")
        script_id = m_ls.group("script")
        fields = (rec.get("payload") or {}).get("fields") or {}
        src_path = f"export_full/{rec_source or rec_id}" if not (rec_source or rec_id).startswith("export_full/") else (rec_source or rec_id)

        # Local entity slots (30xxx enemies, 40xxx interactives, 50xxx npcs)
        local_slots: dict[int, tuple[dict[str, float | None], str]] = {}
        for coll in ("enemies", "interactives", "npcs"):
            for entry in ((fields.get(coll) or {}).get("entries") or []):
                if not isinstance(entry, dict) or not isinstance(entry.get("key"), int):
                    continue
                slot_k = int(entry["key"])
                val = entry.get("value") or {}
                inner = (val.get("levelEntityData") or {}).get("fields") if coll == "npcs" and isinstance(val.get("levelEntityData"), dict) else val
                if isinstance(inner, dict):
                    s_pos = _finite_pos(inner.get("position"))
                    s_lbl = str(inner.get("entityDataIdKey") or f"slot:{slot_k}")
                    if s_pos:
                        local_slots[slot_k] = (s_pos, s_lbl)
                    if coll == "interactives" and s_pos:
                        for r_tok in set(RADIO_TOKEN_RE.findall(json.dumps(val.get("componentProperties") or val.get("properties") or "", ensure_ascii=False))):
                            rk = mark_active(r_tok)
                            if rk:
                                placements_by_radio[rk].append({
                                    "placementTier": "exact",
                                    "evidenceGrade": "exact",
                                    "levelId": level_id,
                                    "scriptId": script_id,
                                    "position": s_pos,
                                    "markerKind": "device",
                                    "markerSubKind": "interactive",
                                    "sourcePath": src_path,
                                    "evidence": f"Exact LevelScript {script_id} interactive slot #{slot_k} ({s_lbl})",
                                })

        # Modules (EncounterData introPart/battlePart/tailPart radios)
        mod_entries = (fields.get("modules") or {}).get("entries") or []
        if mod_entries:
            mod_raw = json.dumps(mod_entries, ensure_ascii=False)
            for r_tok in set(RADIO_TOKEN_RE.findall(mod_raw)):
                rk = mark_active(r_tok)
                if rk:
                    sp_list = ld_script_spawners.get((level_id, script_id)) or []
                    if sp_list:
                        placements_by_radio[rk].append({
                            "placementTier": "exact",
                            "evidenceGrade": "exact",
                            "levelId": level_id,
                            "scriptId": script_id,
                            "position": sp_list[0],
                            "sourcePath": src_path,
                            "evidence": f"Exact LevelScript {script_id} EncounterData spawner host",
                        })
                    attach_trigger(
                        rk,
                        mechanism="spawner_wave",
                        badge_zh="遭遇战阶段触发",
                        badge_en="Encounter Phase",
                        detail_zh=f"LevelScript {script_id} EncounterData 遭遇战模块阶段触发",
                        detail_en=f"Triggered by LevelScript {script_id} EncounterData module phase",
                        rank=2,
                    )

        # Merged script properties (template defaults -> script properties -> LevelData brief overrides)
        tpl_path = str(_param_val(fields.get("lstTemplatePath")) or "").strip()
        tpl_fields = templates_by_stem.get(Path(tpl_path).stem.lower()) if tpl_path else None
        merged_props: dict[str, list[str]] = defaultdict(list)
        if tpl_fields:
            for pk, pvals in _extract_properties_dict(tpl_fields.get("properties")).items():
                merged_props[pk].extend(pvals)
        for pk, pvals in _extract_properties_dict(fields.get("properties")).items():
            if pvals:
                merged_props[pk] = list(pvals)
        for pk, pvals in ld_script_props.get((level_id, script_id), {}).items():
            if pvals:
                merged_props[pk] = list(pvals)

        dm = ((fields.get("actionMap") or {}).get("dataMap") or {})
        if not dm.get("actionList") and tpl_fields:
            dm = (((tpl_fields.get("actionMap") or {}).get("fields") or {}).get("dataMap") or (tpl_fields.get("actionMap") or {}).get("dataMap") or {})

        headers = [h for h in (dm.get("headerList") or []) if isinstance(h, dict)]
        actions = [a for a in (dm.get("actionList") or []) if isinstance(a, dict)]
        getters = [g for g in (dm.get("getterList") or []) if isinstance(g, dict)]
        if not actions:
            continue

        action_by_id: dict[int, dict[str, Any]] = {}
        for act in actions:
            af = act.get("fields") or {}
            aid = af.get("ID")
            if isinstance(aid, int):
                action_by_id[aid] = act

        getter_by_id: dict[int, dict[str, Any]] = {}
        for g in getters:
            gf = g.get("fields") or {}
            gid = gf.get("ID")
            if isinstance(gid, int):
                getter_by_id[gid] = g

        # Index ScriptEvent_OnCustomEvent headers by uid / eventKey for CallServer callback bridging
        custom_event_next: dict[str, int] = {}
        for h in headers:
            hw = str(h.get("wrapperName") or h.get("typeName") or "")
            if "ScriptEvent_OnCustomEvent" not in hw:
                continue
            hf = h.get("fields") or {}
            nxt = hf.get("nextID")
            if not isinstance(nxt, int) or nxt < 0:
                continue
            uid = str(hf.get("uid") or "").strip().lstrip("#")
            ek = str(_param_val(hf.get("eventKey")) or "").strip().lstrip("#")
            if uid:
                custom_event_next[uid] = nxt
            if ek:
                custom_event_next[ek] = nxt

        def resolve_entity_ptr(ep: Any) -> tuple[dict[str, float | None] | None, str]:
            if not isinstance(ep, dict):
                return None, ""
            inner = ep.get("value") if isinstance(ep.get("value"), dict) else ep
            if not isinstance(inner, dict):
                return None, ""
            if inner.get("useSlotId"):
                slot_v = inner.get("slotId")
                if isinstance(slot_v, int) and slot_v > 0:
                    ent_hit = (map_entities_by_level.get(level_id) or {}).get(f"script:{script_id}:{slot_v}")
                    if ent_hit and ent_hit.get("position"):
                        return ent_hit["position"], str(ent_hit.get("label") or f"slot:{slot_v}")
                    if slot_v in local_slots:
                        return local_slots[slot_v]
            else:
                logic_v = inner.get("logicId")
                if logic_v not in (None, 0, "0", ""):
                    lid_s = str(logic_v)
                    ent_hit = (map_entities_by_level.get(level_id) or {}).get(f"world:{lid_s}")
                    if ent_hit and ent_hit.get("position"):
                        return ent_hit["position"], str(ent_hit.get("label") or f"world:{lid_s}")
                    if (level_id, lid_s) in ld_entity_pos:
                        return ld_entity_pos[(level_id, lid_s)]
            return None, ""

        def resolve_radio_ids(r_field: Any) -> list[str]:
            if isinstance(r_field, str):
                rk = mark_active(r_field)
                return [rk] if rk else []
            if not isinstance(r_field, dict):
                return []
            psrc = int(r_field.get("paramSource") or 0)
            id_ref = int(r_field.get("idRef") if r_field.get("idRef") is not None else -1)
            if psrc == 0 and id_ref == -1:
                rk = mark_active(r_field.get("value") or r_field.get("constValue"))
                return [rk] if rk else []
            if psrc == 200:
                p_key = str(r_field.get("path") or "").strip()
                return [rk for raw in merged_props.get(p_key, []) if (rk := mark_active(raw))]
            if id_ref >= 0 and id_ref in getter_by_id:
                gf = getter_by_id[id_ref].get("fields") or {}
                lst_f = gf.get("list") or {}
                if isinstance(lst_f, dict) and int(lst_f.get("paramSource") or 0) == 200:
                    p_key = str(lst_f.get("path") or "").strip()
                    return [rk for raw in merged_props.get(p_key, []) if (rk := mark_active(raw))]
            return []

        tv_by_slot = (envelopes.get((level_id, script_id)) or {}).get("triggerVolumes") or {}

        # Walk reachable actions from every event header
        for h in headers:
            hw = str(h.get("wrapperName") or h.get("typeName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
            hf = h.get("fields") or {}
            start_id = hf.get("nextID")
            if not isinstance(start_id, int) or start_id < 0:
                continue

            mechanism, badge_zh, badge_en, short_hdr = _summarize_header_event(hw, hf)

            # Determine header-level spatial coordinate & shape
            hdr_pos: dict[str, float | None] | None = None
            hdr_shape: dict[str, Any] | None = None
            hdr_tier = "exact"
            hdr_ev = f"Exact LevelScript {script_id} {short_hdr}"

            if "OnLeaderEnterTriggerVolumeList" in hw:
                raw_sids = _param_val(hf.get("triggerSlotIds"))
                if isinstance(raw_sids, list):
                    for sid_i in raw_sids:
                        if isinstance(sid_i, int) and sid_i in tv_by_slot:
                            hdr_shape = tv_by_slot[sid_i][0]
                            hdr_pos = hdr_shape.get("position")
                            hdr_ev = f"Exact LevelScript {script_id} triggerVolume #{sid_i} ({short_hdr})"
                            break
            elif "TriggerVolume" in hw:
                slot_i = _param_val(hf.get("triggerSlotIdFilter"))
                if isinstance(slot_i, int) and slot_i in tv_by_slot:
                    hdr_shape = tv_by_slot[slot_i][0]
                    hdr_pos = hdr_shape.get("position")
                    hdr_ev = f"Exact LevelScript {script_id} triggerVolume #{slot_i} ({short_hdr})"
            elif "PatrolCheckpointReach" in hw:
                pid_i = _param_val(hf.get("filteredPatrolId"))
                pt_i = _param_val(hf.get("filteredPointIndex"))
                if isinstance(pid_i, int) and isinstance(pt_i, int) and (level_id, pid_i, pt_i) in ld_patrol_pts:
                    hdr_pos = ld_patrol_pts[(level_id, pid_i, pt_i)]
                    hdr_ev = f"Exact LevelScript {script_id} patrol #{pid_i} checkpoint #{pt_i}"
                else:
                    t_proxy = str(_param_val(hf.get("targetProxy")) or "").strip()
                    if t_proxy and t_proxy in npc_proxy_pos and npc_proxy_pos[t_proxy][0] == level_id:
                        hdr_pos = npc_proxy_pos[t_proxy][1]
                        hdr_ev = f"Exact LevelScript {script_id} patrol proxy {t_proxy}"
            elif any(k in hw for k in ("InteractiveStateChanged", "BeingScanned", "EntityHpChanged", "HpChanged", "EnemyInFight")):
                ep_cand = hf.get("targetEntity") or hf.get("entityFilter")
                if isinstance(ep_cand, dict):
                    hdr_pos, ent_lbl = resolve_entity_ptr(ep_cand)
                    if hdr_pos:
                        hdr_ev = f"Exact LevelScript {script_id} entity {ent_lbl} ({short_hdr})"
            elif "Spawner" in hw or "Encounter" in hw:
                spf = _param_val(hf.get("spawnerFilter") or hf.get("lsmPtr") or hf.get("lsvPtr"))
                sp_id = str(spf.get("id") if isinstance(spf, dict) else spf or "").strip()
                if sp_id and (level_id, sp_id) in ld_spawners:
                    hdr_pos = ld_spawners[(level_id, sp_id)]
                    hdr_ev = f"Exact LevelScript {script_id} spawner #{sp_id} ({short_hdr})"
                elif ld_script_spawners.get((level_id, script_id)):
                    hdr_pos = ld_script_spawners[(level_id, script_id)][0]
                    hdr_ev = f"Exact LevelScript {script_id} spawner host ({short_hdr})"

            if "OnQuestStateChanged" in hw:
                qid_h = str(_param_val(hf.get("filtedQuestId")) or "").strip()
            else:
                qid_h = ""

            # Traverse reachable actions (including CallServer -> OnCustomEvent bridges)
            visited_aids: set[int] = set()
            queue: list[int] = [start_id]
            while queue:
                aid = queue.pop(0)
                if aid in visited_aids or aid not in action_by_id:
                    continue
                visited_aids.add(aid)
                act = action_by_id[aid]
                aw = str(act.get("wrapperName") or act.get("typeName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
                short_aw = aw.split("_")[-1] if "Beyond_Gameplay_Actions_" in aw else aw
                af = act.get("fields") or {}

                # Enqueue control-flow successors
                for sf_name in SCALAR_NEXT_FIELDS:
                    nxt_v = af.get(sf_name)
                    if isinstance(nxt_v, int) and nxt_v >= 0 and nxt_v not in visited_aids:
                        queue.append(nxt_v)
                for lf_name in LIST_NEXT_FIELDS:
                    lst_v = af.get(lf_name)
                    if isinstance(lst_v, list):
                        for nxt_v in lst_v:
                            if isinstance(nxt_v, int) and nxt_v >= 0 and nxt_v not in visited_aids:
                                queue.append(nxt_v)
                if short_aw == "CallServer":
                    for cuid in af.get("callClientOutputUIDs") or []:
                        c_key = str(cuid or "").strip().lstrip("#")
                        if c_key in custom_event_next:
                            c_nxt = custom_event_next[c_key]
                            if c_nxt not in visited_aids:
                                queue.append(c_nxt)

                if short_aw not in RADIO_PLAYBACK_WRAPPERS:
                    continue

                r_ids = resolve_radio_ids(af.get("radioId"))
                if not r_ids:
                    continue

                # Check 3D emitter for Play3DRadio / Play3DRadioAndWait
                emitter_info: dict[str, Any] | None = None
                emit_pos: dict[str, float | None] | None = None
                if short_aw in {"Play3DRadio", "Play3DRadioAndWait"}:
                    use_proxy = bool(_param_val(af.get("useNpcProxy")))
                    att_raw = af.get("attenuationType")
                    att_name = str(att_raw.get("enumName") or att_raw.get("value") or "") if isinstance(att_raw, dict) else ""
                    if use_proxy:
                        np_id = str(_param_val(af.get("npcProxyId")) or "").strip()
                        if np_id and np_id in npc_proxy_pos:
                            p_lvl, p_pos, p_lbl = npc_proxy_pos[np_id]
                            if p_lvl == level_id:
                                emit_pos = p_pos
                            emitter_info = {"kind": "npc_proxy", "id": np_id, "label": p_lbl, "attenuation": att_name, "position": p_pos}
                        elif np_id:
                            emitter_info = {"kind": "npc_proxy", "id": np_id, "label": np_id, "attenuation": att_name}
                    else:
                        e_pos, e_lbl = resolve_entity_ptr(af.get("entityPtr"))
                        if e_pos:
                            emit_pos = e_pos
                            emitter_info = {"kind": "entity", "id": e_lbl, "label": e_lbl, "attenuation": att_name, "position": e_pos}

                only_once_v = _param_val(af.get("onlyOnce"))
                only_once_b = bool(only_once_v) if isinstance(only_once_v, bool) else None

                eff_pos = hdr_pos or emit_pos
                eff_shape = hdr_shape if hdr_pos else None
                eff_ev = hdr_ev if hdr_pos else (
                    f"Exact Play3DRadio 3D emitter ({emitter_info['label']}) in LevelScript {script_id}"
                    if emit_pos and emitter_info
                    else ""
                )

                # Narrow script-owned entity/spawner group fallback when header is non-spatial (e.g. OnCustomEvent / OnBattleSignal)
                eff_tier = hdr_tier
                if eff_pos is None:
                    if local_slots:
                        first_slot_pos, first_slot_lbl = next(iter(local_slots.values()))
                        eff_pos = first_slot_pos
                        eff_tier = "script_envelope"
                        eff_ev = f"LevelScript {script_id} local entity slot ({first_slot_lbl}) for {short_hdr}"
                    elif ld_script_spawners.get((level_id, script_id)):
                        eff_pos = ld_script_spawners[(level_id, script_id)][0]
                        eff_tier = "script_envelope"
                        eff_ev = f"LevelScript {script_id} owned spawner group for {short_hdr}"

                for rk in r_ids:
                    if qid_h:
                        quest_bindings_by_radio[rk].append(qid_h)
                    if eff_pos is not None:
                        placements_by_radio[rk].append({
                            "placementTier": eff_tier,
                            "evidenceGrade": "exact" if eff_tier == "exact" else "conditional",
                            "levelId": level_id,
                            "scriptId": script_id,
                            "position": eff_pos,
                            "shape": eff_shape,
                            "eventNames": [short_hdr],
                            "sourcePath": src_path,
                            "evidence": eff_ev,
                        })
                    emit_suffix_zh = f" · 3D声源: {emitter_info['label']}" if emitter_info and emitter_info.get("label") else ""
                    emit_suffix_en = f" · 3D Emitter: {emitter_info['label']}" if emitter_info and emitter_info.get("label") else ""
                    attach_trigger(
                        rk,
                        mechanism="factory_lock" if short_aw == "FacSetInteractLockedState" else mechanism,
                        badge_zh=("建筑交互锁定提示" if short_aw == "FacSetInteractLockedState" else badge_zh) + emit_suffix_zh,
                        badge_en=("Locked Facility Prompt" if short_aw == "FacSetInteractLockedState" else badge_en) + emit_suffix_en,
                        detail_zh=f"{short_hdr} → {short_aw} (脚本 {level_id}/{script_id}){emit_suffix_zh}",
                        detail_en=f"{short_hdr} → {short_aw} ({level_id}/{script_id}){emit_suffix_en}",
                        rank=1 if eff_tier == "exact" else 2,
                        emitter=emitter_info,
                        only_once=only_once_b,
                    )

    # 6. MissionRuntimeAsset quest lifecycle client actions
    mra_dir = export_root / "game" / "Json" / "MissionRuntimeAsset"
    if mra_dir.is_dir():
        for mpath in sorted(mra_dir.glob("*.json")):
            mdoc = _read_json(mpath)
            if not isinstance(mdoc, dict):
                continue
            ckeys = mdoc.get("clientActionMapKey") or []
            cvals = mdoc.get("clientActionMapValue") or []
            dm = ((mdoc.get("actionMapRaw") or {}).get("dataMap") or {})
            acts = dm.get("actionList") or []
            act_by_id = {int(a["_ID"]): a for a in acts if isinstance(a, dict) and isinstance(a.get("_ID"), int)}
            for k_entry, start_aid in zip(ckeys, cvals):
                if not isinstance(k_entry, dict) or not isinstance(start_aid, int):
                    continue
                qid = str(k_entry.get("questId") or "").strip()
                act_code = int(k_entry.get("action") or 0)
                phase_zh = "任务接取/开始" if act_code == 1 else ("任务目标达成" if act_code == 2 else "任务失败")
                phase_en = "Quest Started" if act_code == 1 else ("Quest Completed" if act_code == 2 else "Quest Failed")
                seen_mra: set[int] = set()
                q_mra = [start_aid]
                while q_mra:
                    cur_id = q_mra.pop(0)
                    if cur_id in seen_mra or cur_id not in act_by_id:
                        continue
                    seen_mra.add(cur_id)
                    anode = act_by_id[cur_id]
                    nxt = anode.get("_nextID")
                    if isinstance(nxt, int) and nxt >= 0:
                        q_mra.append(nxt)
                    for sub_id in anode.get("_idList") or []:
                        if isinstance(sub_id, int) and sub_id >= 0:
                            q_mra.append(sub_id)
                    atype = str(anode.get("$type") or "")
                    if "PlayRadio" in atype:
                        raw_r = _param_val(anode.get("_radioId") or anode.get("radioId"))
                        rk = mark_active(raw_r)
                        if rk:
                            if qid:
                                quest_bindings_by_radio[rk].append(qid)
                            attach_trigger(
                                rk,
                                mechanism="quest_lifecycle",
                                badge_zh=f"{phase_zh} ({qid})" if qid else phase_zh,
                                badge_en=f"{phase_en} ({qid})" if qid else phase_en,
                                detail_zh=f"MissionRuntimeAsset {mpath.stem}: 子任务 {qid} {phase_zh}时自动播放",
                                detail_en=f"MissionRuntimeAsset {mpath.stem}: auto-played on {phase_en} ({qid})",
                                rank=2,
                            )

    # 7. FocusModeInstanceTable, FactoryBuildingPanelLock, GameModeTable, InnRadioTable, ReadingPopUp, PRTS,Continue, Skills/Buffs
    focus_tbl = (_read_json(export_root / "game" / "Json" / "GameplayConfig" / "FocusModeInstanceTable.json") or {}).get("dataTable") or {}
    if isinstance(focus_tbl, dict):
        for fid, frow in focus_tbl.items():
            if not isinstance(frow, dict):
                continue
            rk = mark_active(frow.get("radioIdInteractLocked"))
            if not rk:
                continue
            for aw_gid in frow.get("airWallList") or []:
                hit_aw = airwalls_by_group.get(str(aw_gid))
                if hit_aw:
                    aw_lvl, aw_pos, aw_shape = hit_aw
                    placements_by_radio[rk].append({
                        "placementTier": "script_envelope",
                        "evidenceGrade": "conditional",
                        "levelId": aw_lvl,
                        "position": aw_pos,
                        "shape": aw_shape,
                        "envelopeKind": "focusModeAirWall",
                        "evidence": f"FocusModeInstanceTable {fid} airWall #{aw_gid} boundary",
                    })
                    break
            attach_trigger(
                rk,
                mechanism="factory_lock",
                badge_zh=f"专注模式交互锁定 ({fid})",
                badge_en=f"Focus Mode Facility Lock ({fid})",
                detail_zh=f"专注剧情模式 ({fid}) 下尝试操作工业设施时的锁定提示语音",
                detail_en=f"Played when interacting with locked factory facilities during Focus Mode ({fid})",
                rank=3,
            )

    for tbl_rel, mech, b_zh, b_en, d_zh, d_en in (
        ("Table/FactoryBuildingPanelLock.json", "factory_lock", "任务期间工业建筑锁定", "Quest Facility Lock", "在指定任务阶段操作被锁定的工业设施时触发", "Triggered when clicking a quest-locked factory facility"),
        ("Table/InnRadioTable.json", "inn_hub", "休憩站经营条件触发", "Inn Minigame Trigger", "由 InnRadioSystem 根据客栈忙碌度/连击/上菜状态触发", "Triggered by InnRadioSystem Lua state conditions"),
        ("Table/AudioRadioContinueTable.json", "interrupt_resume", "打断恢复衔接语音", "Interruption Resume Bridge", "当通讯被对话打断并在结束后续播时，自动插入的过渡语音 (优先级 -1000)", "Auto-inserted at priority -1000 before resuming an interrupted radio"),
        ("Table/ReadingPopUpTable.json", "reading_popup", "阅读弹窗伴随语音", "Reading Popup Audio", "打开阅读物弹窗界面 (PRTSRadio) 时播放", "Played inside ReadingCtrl / PRTSRadio UI popup"),
        ("Table/PrtsMultimedia.json", "prts_archive", "PRTS 档案多媒体记录", "PRTS Multimedia Record", "在 PRTS 终端档案库中点播的语音记录", "Played from PRTS terminal multimedia archive"),
        ("Table/NumIdStrTable.json", "table_alias", "数值编号映射表引用", "NumIdStrTable Reference", "注册于 NumIdStrTable 供运行时系统按数值 ID 调用", "Registered in NumIdStrTable for numeric ID lookup"),
        ("Json/GameplayConfig/GameModeTable.json", "factory_lock", "挑战/专注模式禁用基建提示", "GameMode Facility Forbid", "GameModeTable (ForbidInteractFacBuilding) 拦截基建操作时触发", "Played via ForbidParamsWithRadioReason when facility interaction is forbidden"),
    ):
        tdoc = _read_json(export_root / "game" / tbl_rel)
        if tdoc is not None:
            for r_tok in set(RADIO_TOKEN_RE.findall(json.dumps(tdoc, ensure_ascii=False))):
                rk = mark_active(r_tok)
                if rk:
                    attach_trigger(rk, mechanism=mech, badge_zh=b_zh, badge_en=b_en, detail_zh=d_zh, detail_en=d_en, rank=4)

    for ds_combat in ("skill-data", "buff-data", "interactive-data"):
        for crec in _load_dataset_records(datasets_dir, ds_combat):
            cid = str(crec.get("id") or "")
            raw_c = json.dumps(crec.get("payload") or "", ensure_ascii=False)
            if "radio_" not in raw_c:
                continue
            for r_tok in set(RADIO_TOKEN_RE.findall(raw_c)):
                rk = mark_active(r_tok)
                if rk and ds_combat in {"skill-data", "buff-data"}:
                    attach_trigger(
                        rk,
                        mechanism="battle_signal",
                        badge_zh=f"首领/技能战斗信号 ({Path(cid).stem})",
                        badge_en=f"Combat Skill/Buff Signal ({Path(cid).stem})",
                        detail_zh=f"由战斗技能/状态 {Path(cid).stem} 发送 SendBattleSignalToLevel 触发",
                        detail_en=f"Triggered via SendBattleSignalToLevel from {ds_combat} ({Path(cid).stem})",
                        rank=3,
                    )

    # Strip internal _rank before publishing
    clean_triggers: dict[str, dict[str, Any]] = {}
    for rk, tinfo in triggers_by_radio.items():
        clean = {k: v for k, v in tinfo.items() if k != "_rank"}
        clean_triggers[rk] = clean

    # Populate RadioTable-only metadata for any remaining active or unreferenced radios
    unreferenced_radio_keys = all_radio_table_keys - active_client_radios
    for rk in unreferenced_radio_keys:
        meta = radio_meta.get(rk) or {}
        clean_triggers.setdefault(rk, {
            "mechanism": "unreferenced_table_row",
            "badge": {"zh": "未引用表项 (疑似废案/仅服务端)", "en": "Unreferenced RadioTable Row"},
            "detail": {
                "zh": "仅存在于 RadioTable.json，客户端脚本/任务/巡逻/空气墙均无触发引用",
                "en": "Defined in RadioTable.json with zero client trigger references across scripts, quests, patrols, or tables",
            },
            "playback": {
                "priority": meta.get("priority", 3),
                "is3D": bool(meta.get("is3D")),
                "continueAfterDialog": bool(meta.get("continueAfterDialog")),
                "continueAfterRadio": bool(meta.get("continueAfterRadio")),
                "lineCount": meta.get("lineCount", 0),
            },
        })

    return {
        "placementsByRadio": dict(placements_by_radio),
        "questBindingsByRadio": dict(quest_bindings_by_radio),
        "triggersByRadio": clean_triggers,
        "unreferencedRadioKeys": unreferenced_radio_keys,
        "activeClientRadios": active_client_radios,
    }
