"""DialogTree TextAsset reader: dialogue stage actors and montage tags.

A DialogTree TextAsset stores its graph as base64 UTF-8 JSON in
``m_Script`` (``type`` ``Beyond.Gameplay.DialogTree``). ``derivedData``
carries the stage root (``rootPos``, ``rootRot.y``) and ``privateActors``,
whose ``position``/``rotation.y`` are local to that root. World placement is
``rootPos + Ry(rootRot) * local`` with Unity's left-handed Y rotation, and
world yaw is ``rootRot + local yaw``. The installed ``dlg_e1m10_4`` Perlica
actor lands exactly on proxy ``pelica_base01_lv001_e1m10002`` and the
``dlg_e1m10_5`` actor on the last point of patrol 20003, which is how the
transform order was checked.

``DialogAnimActData`` / ``DTExActorNodeData`` entries name per-actor
``montageDesc.montageKeyTag.tagName`` values. They are returned in graph
order, without inferring line timing or which one plays first at runtime.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
from typing import Any

TREE_TYPE = "Beyond.Gameplay.DialogTree"


class DialogTreeError(ValueError):
    pass


def decode_dialog_tree(textasset: bytes | dict) -> dict[str, Any]:
    """Return the decoded DialogTree graph from an exported TextAsset document."""
    doc = json.loads(textasset) if isinstance(textasset, (bytes, bytearray, str)) else textasset
    script = doc.get("m_Script") if isinstance(doc, dict) else None
    if not isinstance(script, str):
        raise DialogTreeError("TextAsset has no m_Script string")
    try:
        tree = json.loads(base64.b64decode(script, validate=True).decode("utf-8-sig"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DialogTreeError(f"m_Script is not base64 JSON ({exc})") from exc
    if not isinstance(tree, dict) or tree.get("type") != TREE_TYPE:
        raise DialogTreeError("m_Script is not a Beyond.Gameplay.DialogTree")
    return tree


def _num(node: Any, key: str) -> float:
    value = node.get(key, 0.0) if isinstance(node, dict) else 0.0
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise DialogTreeError(f"non-numeric {key}")
    return float(value)


def stage_world(root: dict, root_yaw: float, local: dict, local_yaw: float) -> tuple[list[float], float]:
    a = math.radians(root_yaw)
    x, y, z = _num(local, "x"), _num(local, "y"), _num(local, "z")
    world = [_num(root, "x") + x * math.cos(a) + z * math.sin(a),
             _num(root, "y") + y,
             _num(root, "z") - x * math.sin(a) + z * math.cos(a)]
    return world, (root_yaw + local_yaw) % 360.0


def _montage_tags(nodes: Any) -> dict[str, list[str]]:
    tags: dict[str, list[str]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            desc = node.get("montageDesc")
            if isinstance(desc, dict):
                name = (desc.get("montageKeyTag") or {}).get("tagName")
                actor = desc.get("actorId")
                if name and actor and name not in tags.setdefault(actor, []):
                    tags[actor].append(name)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(nodes)
    return tags


def dialog_stage(tree: dict[str, Any]) -> dict[str, Any] | None:
    """Stage root, private actors in world space and montage tags, or None."""
    data = tree.get("derivedData")
    if not isinstance(data, dict) or not isinstance(data.get("rootPos"), dict):
        return None
    root = data["rootPos"]
    root_yaw = _num(data.get("rootRot") or {}, "y")
    actors = []
    for actor in data.get("privateActors") or ():
        template = actor.get("templateId") if isinstance(actor, dict) else None
        if not template:
            continue
        world, yaw = stage_world(root, root_yaw, actor.get("position") or {},
                                 _num(actor.get("rotation") or {}, "y"))
        actors.append({"template": str(template), "world": [round(v, 4) for v in world],
                       "yaw": round(yaw, 3)})
    return {
        "dialogType": data.get("_dialogType"),
        "root": [_num(root, k) for k in "xyz"],
        "rootYaw": root_yaw,
        "actors": actors,
        "montages": _montage_tags(tree.get("nodes")),
    }
