"""Shared Map condition evaluation. Series order models preview progress only."""
from __future__ import annotations

import re
from typing import Any


_MISSION_SERIES_RE = re.compile(r"^([a-zA-Z]+)(\d+)m(\d+)(?:d(\d+))?$", re.IGNORECASE)


def mission_series_key(mid: str) -> tuple[str, int, int, int] | None:
    m = _MISSION_SERIES_RE.match(str(mid or "").strip())
    if not m:
        return None
    return (m.group(1).lower(), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0))


def do_compare_int(actual: int, op: int, target: int) -> bool:
    """Evaluate ``Beyond.TableUtils.DoCompare`` (enum validated in ``dynamic_visibility_runtime_claims.json``)."""
    if op == 0:
        return actual == target
    if op == 1:
        return actual != target
    if op == 2:
        return actual > target
    if op == 3:
        return actual >= target
    if op == 4:
        return actual < target
    if op == 5:
        return actual <= target
    return False


def eval_condition_node(
    cond: Any,
    *,
    quest_state_fn,
    mission_state_fn,
    map_vars: dict[str, int],
    global_vars: dict[str, int],
) -> bool:
    if not isinstance(cond, dict):
        return False
    ctype = str(cond.get("$type") or "").split(",", 1)[0].rsplit(".", 1)[-1]
    if ctype == "SimpleConditionCheckQuestState":
        qid = str(cond.get("questId") or "")
        op = int(cond.get("compareOperator") or 0)
        target = int(cond.get("compareTarget") or 0)
        return do_compare_int(quest_state_fn(qid), op, target)
    if ctype == "SimpleConditionCheckMissionState":
        mid = str(cond.get("missionId") or "")
        op = int(cond.get("compareOperator") or 0)
        target = int(cond.get("compareTarget") or 0)
        return do_compare_int(mission_state_fn(mid), op, target)
    if ctype == "SimpleConditionCheckMapVar":
        vname = str(cond.get("mapVarName") or "")
        if vname not in map_vars:
            return False
        op = int(cond.get("compareOperator") or 0)
        target = int(cond.get("compareTarget") or 0)
        return do_compare_int(map_vars[vname], op, target)
    if ctype == "SimpleConditionCheckGlobalVar":
        vname = str(cond.get("globalVarName") or "")
        if vname not in global_vars:
            return False
        op = int(cond.get("compareOperator") or 0)
        target = int(cond.get("compareTarget") or 0)
        return do_compare_int(global_vars[vname], op, target)
    if ctype == "CombinedConditionRuntime":
        is_or = int(cond.get("conditionOperator") or 0) == 1
        subs = cond.get("subConditions") or []
        results = [
            eval_condition_node(
                sub,
                quest_state_fn=quest_state_fn,
                mission_state_fn=mission_state_fn,
                map_vars=map_vars,
                global_vars=global_vars,
            )
            for sub in subs
        ]
        val = any(results) if is_or else all(results)
        return (not val) if bool(cond.get("reverse")) else val
    return False


def preview_mission_state(active: str, target: str, variants=()) -> int:
    if target in variants or target.casefold() == active.casefold():
        return 2  # Processing
    current, other = mission_series_key(active), mission_series_key(target)
    if current and other and current[0] == other[0]:
        # Only main story previews span chapters. Side chains stay within their chain ID.
        if (current[0] == "e" or current[1] == other[1]) and other < current:
            return 3  # Completed
    return 0
