"""Read Hypergryph ``HGCorrectiveBoneData`` objects (Unity class 1186182244).

A few character rigs ship one of these native assets beside their postmodel
prefab: the prefab bundle's preload table lists it, and UnityPlayer's
CorrectiveBone system drives bones the animation clips never key from it.
AnimeStudio decodes it through the bundle's serialized type tree, so this
module reads that JSON document rather than raw bytes. The layout matches
UnityPlayer's transfer function field for field:

- ``m_Name``;
- ``controlPoints[]``: ``name`` (driver bone), ``twistStrength``, ``bindPose``
  (the driver's local bind transform), and ``children`` with four slots
  ``tzPlus``/``tzMinus``/``tyPlus``/``tyMinus``, each a bone name, an ``Attr``
  ``{pullStrength, pushStrength}`` and the slot bone's local bind transform
  under the driver. An empty name marks an unused slot;
- ``twistControlPoints[]``: ``name`` (driver bone), ``mode`` (1 = the driver's
  roll is handed up the limb, 0 = the driver's own roll is undone), ``bindPose``
  and ``children[]`` ``{name, value, bindPose}``.

``bindPose`` is a ``BindPoseMatrix`` (``m<row><col>``, column vectors,
translation in ``m03``/``m13``/``m23``) in Unity's left-handed space.

What this proves: the stored fields and their bind transforms. How the
runtime turns them into bone poses is implemented, with its evidence, by
``scripts.webui.assets.corrective_bones``; which rigs ship the asset is a
property of the installed build, not of this reader.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

CLASS_ID = 1186182244
TYPE_NAME = "HGCorrectiveBoneData"
SLOTS = ("tzPlus", "tzMinus", "tyPlus", "tyMinus")

Vec = tuple[float, float, float]
Quat = tuple[float, float, float, float]


class CorrectiveBoneDataError(ValueError):
    pass


@dataclass(frozen=True)
class BindPose:
    t: Vec
    q: Quat
    s: Vec


@dataclass(frozen=True)
class Slot:
    kind: str
    name: str
    pull: float
    push: float
    bind: BindPose


@dataclass(frozen=True)
class ControlPoint:
    name: str
    twist_strength: float
    bind: BindPose
    slots: tuple[Slot, ...]


@dataclass(frozen=True)
class TwistChild:
    name: str
    value: float
    bind: BindPose


@dataclass(frozen=True)
class TwistControlPoint:
    name: str
    mode: float
    bind: BindPose
    children: tuple[TwistChild, ...]


@dataclass(frozen=True)
class CorrectiveBoneData:
    name: str
    control_points: tuple[ControlPoint, ...]
    twist_points: tuple[TwistControlPoint, ...]

    def bone_names(self) -> set[str]:
        names = set()
        for point in self.control_points:
            names.add(point.name)
            names.update(slot.name for slot in point.slots)
        for point in self.twist_points:
            names.add(point.name)
            names.update(child.name for child in point.children)
        return names


def _matrix_quat(m: list[list[float]]) -> Quat:
    """Rotation of a column-vector 3x3 matrix whose columns may carry scale."""
    cols = [[m[r][c] for r in range(3)] for c in range(3)]
    norms = [math.sqrt(sum(v * v for v in col)) or 1.0 for col in cols]
    r = [[cols[c][row] / norms[c] for c in range(3)] for row in range(3)]
    trace = r[0][0] + r[1][1] + r[2][2]
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        q = ((r[2][1] - r[1][2]) / s, (r[0][2] - r[2][0]) / s, (r[1][0] - r[0][1]) / s, 0.25 * s)
    elif r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        s = math.sqrt(1.0 + r[0][0] - r[1][1] - r[2][2]) * 2
        q = (0.25 * s, (r[0][1] + r[1][0]) / s, (r[0][2] + r[2][0]) / s, (r[2][1] - r[1][2]) / s)
    elif r[1][1] > r[2][2]:
        s = math.sqrt(1.0 + r[1][1] - r[0][0] - r[2][2]) * 2
        q = ((r[0][1] + r[1][0]) / s, 0.25 * s, (r[1][2] + r[2][1]) / s, (r[0][2] - r[2][0]) / s)
    else:
        s = math.sqrt(1.0 + r[2][2] - r[0][0] - r[1][1]) * 2
        q = ((r[0][2] + r[2][0]) / s, (r[1][2] + r[2][1]) / s, 0.25 * s, (r[1][0] - r[0][1]) / s)
    n = math.sqrt(sum(v * v for v in q)) or 1.0
    return tuple(v / n for v in q)  # type: ignore[return-value]


def bind_pose(raw: dict[str, Any]) -> BindPose:
    """``BindPoseMatrix`` ``{m00..m33}`` -> local ``(t, q, s)``."""
    try:
        m = [[float(raw[f"m{r}{c}"]) for c in range(4)] for r in range(4)]
    except (KeyError, TypeError, ValueError) as exc:
        raise CorrectiveBoneDataError(f"bad BindPoseMatrix: {exc}") from exc
    scale = tuple(math.sqrt(sum(m[r][c] ** 2 for r in range(3))) for c in range(3))
    if not any(scale):
        return BindPose((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0))
    return BindPose((m[0][3], m[1][3], m[2][3]), _matrix_quat(m), scale)  # type: ignore[arg-type]


def parse(doc: dict[str, Any]) -> CorrectiveBoneData:
    """Read one AnimeStudio JSON document of an ``HGCorrectiveBoneData``."""
    if not isinstance(doc.get("controlPoints"), list) or not isinstance(doc.get("twistControlPoints"), list):
        raise CorrectiveBoneDataError("document lacks controlPoints/twistControlPoints")
    points = []
    for raw in doc["controlPoints"]:
        children = raw.get("children") or {}
        slots = []
        for kind in SLOTS:
            attr = children.get(f"{kind}Attr") or {}
            slots.append(Slot(
                kind, str(children.get(kind) or ""),
                float(attr.get("pullStrength") or 0.0), float(attr.get("pushStrength") or 0.0),
                bind_pose(children.get(f"{kind}BindPose") or {}),
            ))
        points.append(ControlPoint(str(raw.get("name") or ""), float(raw.get("twistStrength") or 0.0),
                                   bind_pose(raw.get("bindPose") or {}), tuple(slots)))
    twists = []
    for raw in doc["twistControlPoints"]:
        kids = tuple(TwistChild(str(c.get("name") or ""), float(c.get("value") or 0.0), bind_pose(c.get("bindPose") or {}))
                     for c in raw.get("children") or [])
        twists.append(TwistControlPoint(str(raw.get("name") or ""), float(raw.get("mode") or 0.0),
                                        bind_pose(raw.get("bindPose") or {}), kids))
    return CorrectiveBoneData(str(doc.get("m_Name") or ""), tuple(points), tuple(twists))
