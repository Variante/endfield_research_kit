"""Exact FlatBuffer reader for DynamicStreaming ``fb_main_*.bytes`` entities and load gates.

Follows this repository's native contracts (``dynamic_main_vector_native.json``,
``dynamic_root_comp_native.json``, ``dynamic_resource_comp_native.json``,
``dynamic_scalar_components_native.json``) and ``tools/endfield-kitchensink``
``packages/formats/src/endfield/dynamic-scene.ts`` (0BSD):

* ``RootComp`` (grid slot 33, stride 84) owns ``DataIndex`` slices (slot 5, stride 16);
* ``IdComp`` (type 15, slot 17, stride 16) carries ``uid`` (``ShowSceneDecoration*`` target);
* ``ScriptControlComp`` (type 29, slot 31, stride 4) carries ``defaultLoad`` (0 or 1);
* ``MissionControlComp`` (type 25, slot 27, stride 32) + ``MissionCondition``
  (type 14, slot 16, stride 16) carry mission/quest visibility gates;
* ``GlobalVarControlComp`` (type 26, slot 28, stride 40) and ``MapVarControlComp``
  (type 51, slot 52, stride 48) carry variable visibility gates;
* ``SettlementControlComp`` (type 27, slot 29, stride 20), ``FactoryRegionControlComp``
  (type 28, slot 30, stride 8), and ``PoiControlComp`` (type 55, slot 55, stride 8)
  carry progression controllers;
* ``ErosionRootComp`` (type 34, slot 36, stride 48) and ``SludgeComp`` (type 42,
  slot 44, stride 264) carry blight/sludge core bindings;
* ``ResourceComp`` (type 30, slot 32, stride 132) + ``LodGridResource`` (type 59,
  slot 57, stride 92) + ``ResourceGroupWithStateDesc`` (type 10, slot 12, stride 88)
  bind each entity to ``Models`` (type 5, slot 7, stride 104), ``Effects`` (type 6,
  slot 8, stride 144), and ``Ecs`` (type 7, slot 9, stride 36: ``chunk``, ``index``
  = ``EntityDraws.group``, ``sceneIndex``).
"""

from __future__ import annotations

from pathlib import Path
import struct
from typing import Any

from scripts.game_data.dynamic_streaming import (
    _bounded_vector,
    _field_span,
    _i32,
    _root_layout,
    _table_layout,
    _u32,
    _vector,
)

# EDynamicSceneData values (DataIndex / DataGroup `type`)
DYN_MODEL = 5
DYN_EFFECT = 6
DYN_ECS = 7
DYN_RESOURCE_GROUP = 10
DYN_MISSION_CONDITION = 14
DYN_ID_COMP = 15
DYN_MISSION_CONTROL = 25
DYN_GLOBAL_VAR_CONTROL = 26
DYN_SETTLEMENT_CONTROL = 27
DYN_FACTORY_REGION_CONTROL = 28
DYN_SCRIPT_CONTROL = 29
DYN_RESOURCE_COMP = 30
DYN_EROSION_ROOT = 34
DYN_MODEL_VIEW_STATE = 35
DYN_SLUDGE_COMP = 42
DYN_EXTRA_SCENE = 44
DYN_WATER_PIPE = 47
DYN_MAP_VAR_CONTROL = 51
DYN_POI_CONTROL = 55
DYN_LOD_GRID_RESOURCE = 59

# FlatBuffer slots on root and SingleGrid tables
SLOT_ROOT_GRIDS = 3
SLOT_ROOT_STRINGS = 4
SLOT_GRID_UID = 0
SLOT_INTEGERS = 3
SLOT_DATA_INDEX = 5
SLOT_MODELS = 7
SLOT_EFFECTS = 8
SLOT_ECS = 9
SLOT_RESOURCE_GROUP = 12
SLOT_MISSION_CONDITION = 16
SLOT_ID_COMP = 17
SLOT_MISSION_CONTROL = 27
SLOT_GLOBAL_VAR_CONTROL = 28
SLOT_SETTLEMENT_CONTROL = 29
SLOT_FACTORY_REGION_CONTROL = 30
SLOT_SCRIPT_CONTROL = 31
SLOT_RESOURCE_COMP = 32
SLOT_ROOT_COMP = 33
SLOT_EROSION_ROOT = 36
SLOT_MODEL_VIEW_STATE = 37
SLOT_SLUDGE_COMP = 44
SLOT_EXTRA_SCENE = 46
SLOT_WATER_PIPE = 49
SLOT_MAP_VAR_CONTROL = 52
SLOT_POI_CONTROL = 55
SLOT_LOD_GRID_RESOURCE = 57

# Record widths in bytes
WIDTH_DATA_INDEX = 16
WIDTH_MODEL = 104
WIDTH_EFFECT = 144
WIDTH_ECS = 36
WIDTH_RESOURCE_GROUP = 88
WIDTH_MISSION_CONDITION = 16
WIDTH_ID_COMP = 16
WIDTH_MISSION_CONTROL = 32
WIDTH_GLOBAL_VAR_CONTROL = 40
WIDTH_SETTLEMENT_CONTROL = 20
WIDTH_FACTORY_REGION_CONTROL = 8
WIDTH_SCRIPT_CONTROL = 4
WIDTH_RESOURCE_COMP = 132
WIDTH_ROOT_COMP = 84
WIDTH_MAP_VAR_CONTROL = 48
WIDTH_POI_CONTROL = 8
WIDTH_EXTRA_SCENE = 40
WIDTH_EROSION_ROOT = 48
WIDTH_MODEL_VIEW_STATE = 36
WIDTH_SLUDGE_COMP = 264
WIDTH_WATER_PIPE = 48
WIDTH_LOD_GRID_RESOURCE = 92


def _u8(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 1 > len(data):
        raise ValueError(f"u8 outside payload at {offset}/{len(data)}")
    return data[offset]


def _u64(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 8 > len(data):
        raise ValueError(f"u64 outside payload at {offset}/{len(data)}")
    return struct.unpack_from("<Q", data, offset)[0]


def _i64(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 8 > len(data):
        raise ValueError(f"i64 outside payload at {offset}/{len(data)}")
    return struct.unpack_from("<q", data, offset)[0]


def _vec3(data: bytes, offset: int) -> tuple[float, float, float]:
    if offset < 0 or offset + 12 > len(data):
        raise ValueError(f"vec3 outside payload at {offset}/{len(data)}")
    x, y, z = struct.unpack_from("<3f", data, offset)
    return (round(float(x), 4), round(float(y), 4), round(float(z), 4))


def _read_fb_string(data: bytes, slot: int) -> str:
    rel = _u32(data, slot)
    if rel == 0:
        return ""
    target = slot + rel
    if target < 0 or target + 4 > len(data):
        raise ValueError(f"string offset {target} outside payload")
    length = _u32(data, target)
    start = target + 4
    end = start + length
    if end > len(data):
        raise ValueError(f"string body {start}:{end} outside payload")
    return data[start:end].decode("utf-8", errors="replace")


def _data_ref(data: bytes, at: int) -> dict[str, int]:
    return {
        "type": _i32(data, at + 4),
        "grid": _u32(data, at + 8),
        "index": _i32(data, at + 12),
        "count": _i32(data, at + 16),
    }


def read_dynamic_scene_main(data: bytes) -> dict[str, Any]:
    """Decode all grids, resource slices, and ``RootComp`` entities from one ``fb_main_*.bytes`` file."""
    root = _root_layout(data)
    str_vec, str_cnt = _vector(data, root, SLOT_ROOT_STRINGS)

    def root_string(idx: int) -> str:
        if idx < 0 or idx >= str_cnt:
            raise ValueError(f"root string {idx} outside {str_cnt}")
        return _read_fb_string(data, str_vec + idx * 4)

    grid_vec, grid_cnt = _vector(data, root, SLOT_ROOT_GRIDS)
    grid_tables: dict[int, dict[str, Any]] = {}
    grid_order: list[int] = []
    for g_i in range(grid_cnt):
        slot = grid_vec + g_i * 4
        tbl = _table_layout(data, slot + _u32(data, slot))
        uid_addr = _field_span(data, tbl, SLOT_GRID_UID, 4)
        grid_id = _u32(data, uid_addr) if uid_addr is not None else 0
        if grid_id in grid_tables:
            raise ValueError(f"duplicate dynamic grid {grid_id}")
        grid_tables[grid_id] = tbl
        grid_order.append(grid_id)

    vec_cache: dict[tuple[int, int, int], tuple[int, int]] = {}

    def grid_vec_bounds(grid_id: int, slot_idx: int, width: int) -> tuple[int, int]:
        ck = (grid_id, slot_idx, width)
        cached = vec_cache.get(ck)
        if cached is not None:
            return cached
        tbl = grid_tables.get(grid_id)
        if tbl is None:
            raise ValueError(f"missing grid {grid_id}")
        body, cnt, _ = _bounded_vector(data, tbl, slot_idx, width)
        vec_cache[ck] = (body, cnt)
        return body, cnt

    def row_in(grid_id: int, slot_idx: int, idx: int, width: int, what: str) -> int:
        body, cnt = grid_vec_bounds(grid_id, slot_idx, width)
        if idx < 0 or idx >= cnt:
            raise ValueError(f"{what} {idx} outside {cnt} in grid {grid_id}")
        return body + idx * width

    def decode_var_comp(kind: str, at: int) -> tuple[dict[str, Any], dict[str, Any] | None]:
        control_load = _u8(data, at + 4)
        compare = _i32(data, at + 8)
        var_info: dict[str, Any] = {
            "kind": kind,
            "key": _i32(data, at),
            "mapId": _i32(data, at + 40) if kind == "mapVar" else None,
        }
        gate = (
            None
            if control_load == 0
            else {
                "kind": kind,
                "key": var_info["key"],
                "mapId": var_info["mapId"],
                "compare": compare,
                "value": _i64(data, at + 16),
            }
        )
        return var_info, gate

    grids_out: dict[int, dict[str, Any]] = {}
    entities_out: list[dict[str, Any]] = []

    for grid_id in grid_order:
        int_body, int_cnt = grid_vec_bounds(grid_id, SLOT_INTEGERS, 4)

        def visibility(at: int) -> list[int]:
            invalid = _u8(data, at)
            idx = _i32(data, at + 12)
            cnt = _i32(data, at + 16)
            if invalid or cnt <= 0 or idx < 0 or idx + cnt > int_cnt:
                return []
            return [_i32(data, int_body + (idx + k) * 4) for k in range(cnt)]

        m_body, m_cnt = grid_vec_bounds(grid_id, SLOT_MODELS, WIDTH_MODEL)
        models = []
        for n in range(m_cnt):
            at = m_body + n * WIDTH_MODEL
            models.append({
                "pathHash": _u64(data, at + 64),
                "position": _vec3(data, at + 16),
                "rotation": _vec3(data, at + 28),
                "scale": _vec3(data, at + 40),
            })

        e_body, e_cnt = grid_vec_bounds(grid_id, SLOT_ECS, WIDTH_ECS)
        ecs_rows = []
        for n in range(e_cnt):
            at = e_body + n * WIDTH_ECS
            ecs_rows.append({
                "chunk": _i32(data, at),
                "index": _i32(data, at + 4),
                "sceneIndex": _i32(data, at + 32),
            })

        fx_body, fx_cnt = grid_vec_bounds(grid_id, SLOT_EFFECTS, WIDTH_EFFECT)
        effects = []
        for n in range(fx_cnt):
            at = fx_body + n * WIDTH_EFFECT
            effects.append({
                "pathHash": _u64(data, at + 48),
                "position": _vec3(data, at + 12),
                "rotation": _vec3(data, at + 24),
                "scale": _vec3(data, at + 36),
            })

        grids_out[grid_id] = {
            "id": grid_id,
            "models": models,
            "ecs": ecs_rows,
            "effects": effects,
        }

        roots_body, roots_cnt = grid_vec_bounds(grid_id, SLOT_ROOT_COMP, WIDTH_ROOT_COMP)
        for r_i in range(roots_cnt):
            at = roots_body + r_i * WIDTH_ROOT_COMP
            comps = _data_ref(data, at + 8)
            entity: dict[str, Any] = {
                "grid": grid_id,
                "uid": None,
                "entityType": _u32(data, at),
                "controllers": [],
                "gates": [],
                "variables": [],
                "viewState": None,
                "resourceGroups": [],
                "states": visibility(at + 36),
                "areas": visibility(at + 60),
                "scriptDefaultLoad": None,
                "erosionCore": None,
                "sludgeCore": None,
            }
            for c_i in range(comps["count"]):
                di = row_in(grid_id, SLOT_DATA_INDEX, comps["index"] + c_i, WIDTH_DATA_INDEX, "DataIndex")
                dtype = _i32(data, di + 4)
                dgrid = _u32(data, di + 8)
                didx = _i32(data, di + 12)

                if dtype == DYN_ID_COMP:
                    id_at = row_in(grid_id, SLOT_ID_COMP, didx, WIDTH_ID_COMP, "IdComp")
                    entity["uid"] = _u64(data, id_at)
                elif dtype == DYN_SCRIPT_CONTROL:
                    sc_at = row_in(grid_id, SLOT_SCRIPT_CONTROL, didx, WIDTH_SCRIPT_CONTROL, "ScriptControlComp")
                    entity["scriptDefaultLoad"] = _i32(data, sc_at) == 1
                elif dtype == DYN_MISSION_CONTROL:
                    mc_at = row_in(dgrid, SLOT_MISSION_CONTROL, didx, WIDTH_MISSION_CONTROL, "MissionControlComp")
                    cond_ref = _data_ref(data, mc_at)
                    to_be_true = _i32(data, mc_at + 28)
                    conds = []
                    for k in range(cond_ref["count"]):
                        q_at = row_in(
                            cond_ref["grid"],
                            SLOT_MISSION_CONDITION,
                            cond_ref["index"] + k,
                            WIDTH_MISSION_CONDITION,
                            "MissionCondition",
                        )
                        conds.append({
                            "id": root_string(_i32(data, q_at)),
                            "isQuest": _i32(data, q_at + 4) != 0,
                            "state": _i32(data, q_at + 8),
                            "same": _i32(data, q_at + 12) == 1,
                        })
                    entity["gates"].append({
                        "kind": "mission",
                        "all": _i32(data, mc_at + 24) == 0,
                        "loadWhen": to_be_true == 1,
                        "conditions": conds,
                    })
                elif dtype == DYN_GLOBAL_VAR_CONTROL:
                    gv_at = row_in(dgrid, SLOT_GLOBAL_VAR_CONTROL, didx, WIDTH_GLOBAL_VAR_CONTROL, "GlobalVarControlComp")
                    v_info, v_gate = decode_var_comp("globalVar", gv_at)
                    entity["variables"].append(v_info)
                    if v_gate is not None:
                        entity["gates"].append(v_gate)
                elif dtype == DYN_MAP_VAR_CONTROL:
                    mv_at = row_in(dgrid, SLOT_MAP_VAR_CONTROL, didx, WIDTH_MAP_VAR_CONTROL, "MapVarControlComp")
                    v_info, v_gate = decode_var_comp("mapVar", mv_at)
                    entity["variables"].append(v_info)
                    if v_gate is not None:
                        entity["gates"].append(v_gate)
                elif dtype == DYN_SETTLEMENT_CONTROL:
                    st_at = row_in(grid_id, SLOT_SETTLEMENT_CONTROL, didx, WIDTH_SETTLEMENT_CONTROL, "SettlementControlComp")
                    entity["controllers"].append({
                        "kind": "settlement",
                        "settlementId": root_string(_i32(data, st_at)),
                        "isMain": _u8(data, st_at + 16) != 0,
                    })
                elif dtype == DYN_FACTORY_REGION_CONTROL:
                    fr_at = row_in(grid_id, SLOT_FACTORY_REGION_CONTROL, didx, WIDTH_FACTORY_REGION_CONTROL, "FactoryRegionControlComp")
                    entity["controllers"].append({
                        "kind": "factoryRegion",
                        "regionId": root_string(_i32(data, fr_at)),
                    })
                elif dtype == DYN_POI_CONTROL:
                    poi_at = row_in(grid_id, SLOT_POI_CONTROL, didx, WIDTH_POI_CONTROL, "PoiControlComp")
                    entity["controllers"].append({
                        "kind": "poi",
                        "poiId": root_string(_i32(data, poi_at)),
                        "domainType": _i32(data, poi_at + 4),
                    })
                elif dtype == DYN_EROSION_ROOT:
                    er_at = row_in(dgrid, SLOT_EROSION_ROOT, didx, WIDTH_EROSION_ROOT, "ErosionRootComp")
                    entity["erosionCore"] = {
                        "id": _u64(data, er_at),
                        "position": _vec3(data, er_at + 32),
                    }
                elif dtype == DYN_SLUDGE_COMP:
                    sl_at = row_in(dgrid, SLOT_SLUDGE_COMP, didx, WIDTH_SLUDGE_COMP, "SludgeComp")
                    entity["sludgeCore"] = {
                        "id": _u64(data, sl_at + 248),
                        "position": _vec3(data, sl_at + 96),
                    }
                elif dtype == DYN_MODEL_VIEW_STATE:
                    vs_at = row_in(dgrid, SLOT_MODEL_VIEW_STATE, didx, WIDTH_MODEL_VIEW_STATE, "ModelViewStateControllerNewComp")
                    m_idx = _i32(data, vs_at)
                    entity["viewState"] = {
                        "model": None if m_idx < 0 else root_string(m_idx),
                        "oldVersion": _u8(data, vs_at + 4) != 0,
                    }
                elif dtype == DYN_RESOURCE_COMP:
                    rc_at = row_in(grid_id, SLOT_RESOURCE_COMP, didx, WIDTH_RESOURCE_COMP, "ResourceComp")
                    res = _data_ref(data, rc_at)
                    lod_by_group: dict[int, int] = {}
                    lod_info = _data_ref(data, rc_at + 100)
                    if _i32(data, rc_at + 100) == 0 and lod_info["count"] > 0 and lod_info["type"] == DYN_LOD_GRID_RESOURCE:
                        for k in range(lod_info["count"]):
                            lgr_at = row_in(
                                lod_info["grid"],
                                SLOT_LOD_GRID_RESOURCE,
                                lod_info["index"] + k,
                                WIDTH_LOD_GRID_RESOURCE,
                                "LodGridResource",
                            )
                            rank = 0
                            for off in (12, 28, 44):
                                if _i32(data, lgr_at + off) != 0:
                                    continue
                                if _u32(data, lgr_at + off + 8) == grid_id:
                                    lod_by_group[_i32(data, lgr_at + off + 12)] = rank
                                rank += 1
                    for k in range(res["count"]):
                        grp_idx = res["index"] + k
                        desc_at = row_in(grid_id, SLOT_RESOURCE_GROUP, grp_idx, WIDTH_RESOURCE_GROUP, "ResourceGroupWithStateDesc")
                        entity["resourceGroups"].append({
                            "resources": _data_ref(data, desc_at),
                            "sceneState": _u32(data, desc_at + 24),
                            "logicState": _u32(data, desc_at + 28),
                            "levelNum": _i32(data, desc_at + 32),
                            "factoryIndex": _i32(data, desc_at + 36),
                            "states": visibility(desc_at + 40),
                            "areas": visibility(desc_at + 64),
                            "lod": lod_by_group.get(grp_idx),
                        })
            entities_out.append(entity)

    return {"grids": grids_out, "entities": entities_out}


def index_level_dynamic_controls(scene_dir: Path) -> dict[str, Any]:
    """Build ECS group, Model, and Effect placement ownership and control descriptors for a scene folder."""
    if not scene_dir.is_dir():
        return {
            "controls": [],
            "ecsGroupControl": {},
            "ecsStandInGroups": set(),
            "modelControl": {},
            "modelStandIn": set(),
            "effectControl": {},
            "effectStandIn": set(),
        }

    controls: list[dict[str, Any]] = []
    control_by_sig: dict[str, int] = {}
    ecs_group_control: dict[tuple[int, int, int], int] = {}
    ecs_standin_groups: set[tuple[int, int, int]] = set()
    model_control: dict[tuple[str, int, int], int] = {}
    model_standin: set[tuple[str, int, int]] = set()
    effect_control: dict[tuple[str, int, int], int] = {}
    effect_standin: set[tuple[str, int, int]] = set()

    parsed_files: list[tuple[str, dict[str, Any]]] = []
    all_grids: dict[int, tuple[str, dict[str, Any]]] = {}
    for mpath in sorted(scene_dir.glob("fb_main_*.bytes")):
        try:
            parsed = read_dynamic_scene_main(mpath.read_bytes())
        except (OSError, ValueError):
            continue
        parsed_files.append((mpath.name, parsed))
        for gid, gdict in parsed["grids"].items():
            all_grids.setdefault(gid, (mpath.name, gdict))

    for mfile_name, parsed in parsed_files:
        for ent_idx, ent in enumerate(parsed["entities"]):
            uid = ent["uid"]
            script_def = ent["scriptDefaultLoad"]
            gates = ent["gates"]
            controllers = ent["controllers"]
            erosion = ent["erosionCore"]
            sludge = ent["sludgeCore"]
            ent_states = ent["states"]

            # Classify control kind & default visibility (matching endfield-kitchensink scene-controls.md)
            has_control = (
                script_def is not None
                or bool(gates)
                or bool(controllers)
                or erosion is not None
                or sludge is not None
                or bool(ent_states)
            )

            # Check if this entity has rank-0 finest LOD resource groups so rank > 0 stand-ins can be skipped
            rgs = ent["resourceGroups"]
            has_rank0 = any(rg.get("lod") == 0 for rg in rgs)

            for rg in rgs:
                lod_rank = rg.get("lod")
                res = rg["resources"]
                g_pair = all_grids.get(res["grid"])
                if g_pair is None or res["count"] <= 0:
                    continue
                target_mfile, r_grid = g_pair
                is_standin = bool(has_rank0 and lod_rank is not None and lod_rank > 0)
                rg_states = sorted(set(ent_states) | set(rg.get("states") or []))
                logic_mask = int(rg.get("logicState") or 0)

                if is_standin:
                    if res["type"] == DYN_ECS:
                        for k in range(res["index"], res["index"] + res["count"]):
                            if 0 <= k < len(r_grid["ecs"]):
                                er = r_grid["ecs"][k]
                                ecs_standin_groups.add((er["sceneIndex"], er["chunk"], er["index"]))
                    elif res["type"] == DYN_MODEL:
                        for k in range(res["index"], res["index"] + res["count"]):
                            model_standin.add((target_mfile, res["grid"], k))
                    elif res["type"] == DYN_EFFECT:
                        for k in range(res["index"], res["index"] + res["count"]):
                            effect_standin.add((target_mfile, res["grid"], k))
                    continue

                if not has_control and not rg_states and logic_mask == 0:
                    continue

                # Determine control group signature & metadata
                stem_tok = mfile_name.removesuffix(".bytes")
                if script_def is not None and uid is not None:
                    kind = "script"
                    cid = f"script:{uid}"
                    default_on = bool(script_def)
                elif erosion is not None or sludge is not None:
                    core = erosion or sludge
                    kind = "erosion" if erosion is not None else "sludge"
                    cid = f"{kind}:{core['id']}:{logic_mask}"
                    # Blight/sludge intact logic state (bit 1 or 0) starts visible; cleared/destroyed variants hidden
                    default_on = logic_mask in (0, 1, 2)
                elif controllers:
                    c0 = controllers[0]
                    ckind = c0["kind"]
                    target_id = c0.get("settlementId") or c0.get("regionId") or c0.get("poiId") or str(uid or ent_idx)
                    kind = ckind
                    cid = f"{ckind}:{target_id}:{logic_mask}"
                    # Level 0 / bit 0 (or unmasked) is the initial unbuilt/level-1 state
                    default_on = logic_mask in (0, 1)
                elif gates:
                    kind = "mission" if any(g["kind"] == "mission" for g in gates) else "var"
                    uid_tok = str(uid) if uid is not None else f"{stem_tok}_{ent['grid']}_{ent_idx}"
                    cid = f"{kind}:{uid_tok}"
                    # Evaluated dynamically when missionGates match; fallback default when no mission is selected:
                    default_on = True
                    for g in gates:
                        if g["kind"] == "mission":
                            # At initial mission state (all quests state 0), check if condition holds
                            cond_vals = [
                                ((0 == c["state"]) if c["same"] else (0 != c["state"]))
                                for c in g["conditions"]
                            ]
                            sat = all(cond_vals) if g["all"] else any(cond_vals)
                            if sat != g["loadWhen"]:
                                default_on = False
                        elif g["kind"] in ("mapVar", "globalVar"):
                            # Initial var default = 0
                            cmp_op = g["compare"]
                            target_v = g["value"]
                            sat = (
                                (0 == target_v) if cmp_op == 0 else
                                (0 != target_v) if cmp_op == 1 else
                                (0 > target_v) if cmp_op == 2 else
                                (0 >= target_v) if cmp_op == 3 else
                                (0 < target_v) if cmp_op == 4 else
                                (0 <= target_v) if cmp_op == 5 else False
                            )
                            if not sat:
                                default_on = False
                else:
                    kind = "state"
                    uid_tok = str(uid) if uid is not None else f"{stem_tok}_{ent['grid']}_{ent_idx}_{logic_mask}"
                    cid = f"state:{uid_tok}:{','.join(map(str, rg_states))}"
                    default_on = not rg_states

                sig = f"{cid}|st:{','.join(map(str, rg_states))}"
                c_idx = control_by_sig.get(sig)
                if c_idx is None:
                    c_idx = len(controls)
                    control_by_sig[sig] = c_idx
                    ctrl_row: dict[str, Any] = {
                        "id": cid,
                        "kind": kind,
                        "defaultOn": 1 if default_on else 0,
                    }
                    if uid is not None:
                        ctrl_row["uid"] = str(uid)
                    if script_def is not None:
                        ctrl_row["scriptDefault"] = 1 if script_def else 0
                    if gates:
                        ctrl_row["gates"] = gates
                    if controllers:
                        ctrl_row["controllers"] = controllers
                    if logic_mask:
                        ctrl_row["logicState"] = logic_mask
                    if rg_states:
                        ctrl_row["states"] = rg_states
                    if erosion is not None:
                        ctrl_row["coreId"] = str(erosion["id"])
                    elif sludge is not None:
                        ctrl_row["coreId"] = str(sludge["id"])
                    controls.append(ctrl_row)

                if res["type"] == DYN_ECS:
                    for k in range(res["index"], res["index"] + res["count"]):
                        if 0 <= k < len(r_grid["ecs"]):
                            er = r_grid["ecs"][k]
                            ecs_group_control[(er["sceneIndex"], er["chunk"], er["index"])] = c_idx
                elif res["type"] == DYN_MODEL:
                    for k in range(res["index"], res["index"] + res["count"]):
                        model_control[(target_mfile, res["grid"], k)] = c_idx
                elif res["type"] == DYN_EFFECT:
                    for k in range(res["index"], res["index"] + res["count"]):
                        effect_control[(target_mfile, res["grid"], k)] = c_idx

    # Ensure no group that is rank-0 on any entity is accidentally treated as stand-in-only
    ecs_standin_groups -= set(ecs_group_control.keys())
    model_standin -= set(model_control.keys())
    effect_standin -= set(effect_control.keys())

    return {
        "controls": controls,
        "ecsGroupControl": ecs_group_control,
        "ecsStandInGroups": ecs_standin_groups,
        "modelControl": model_control,
        "modelStandIn": model_standin,
        "effectControl": effect_control,
        "effectStandIn": effect_standin,
    }
