"""Mecanim humanoid muscle clips -> Transform rotations for one Avatar.

Endfield's humanoid clips drive the body (hips, spine, neck, head, limbs)
through Unity's muscle space, stored in the clip's ACL float stream
(``Motion`` 7 + ``Root`` 7 + four IK goals 28 + 55 muscles + 40 finger DoF +
TDoF), and keep Transform curves only for the bones Mecanim does not own
(twist helpers, fingers of an avatar without hands, weapons, cloth). This
module turns one frame of muscles into local Transform rotations for the
Avatar's human bones, in Unity's left-handed space like any Transform curve.

The Avatar supplies everything: the human skeleton (``m_Human.m_Skeleton``,
its T-pose ``m_SkeletonPose``, per-bone ``m_AxesArray``), the human bone map
(``m_HumanBoneIndex``), bone masses and ``m_Scale``. The mapping follows
Mecanim's axes:

- a bone's muscles fill its ``(twist, Y, Z)`` degrees of freedom; a muscle
  ``m`` becomes the angle ``m * max`` (``m >= 0``) or ``-m * min`` times the
  axis sign, then ``q = preQ * ZYRoll(tan(angle / 2)) * conj(postQ)``;
- the body transform (``RootT * m_Scale``, ``RootQ``) places the hips: the
  posed skeleton's own body transform -- mass-weighted bone centres and the
  hips/shoulders frame -- is computed and the hips are moved by the
  difference.

The inverse of the axis map, applied to the Avatar's own T-pose, yields
Unity's documented T-pose muscles (upper leg 0.6, knee 1, arm 0.4 / 0.3,
elbow 1), which ``scripts/tests/test_humanoid_retarget.py`` checks on a
recorded avatar fragment; the hips/shoulders frame reproduces
``m_Human.m_RootX`` rotation exactly and its position within a few
millimetres.

Not reproduced: Mecanim's twist redistribution (``m_ArmTwist`` and friends),
the foot/hand IK goals, finger muscles (only used when the Avatar maps hands)
and translation DoF. Root motion is removed (the body is expressed relative
to the clip's ``Motion`` transform), so a clip plays in place.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

Quat = list[float]
Vec = list[float]

#: Mecanim human bone index -> muscle index per (twist, Y, Z) DoF.
BONE_DOF: dict[int, tuple[int, int, int]] = {
    7: (2, 1, 0), 8: (5, 4, 3), 9: (8, 7, 6), 10: (11, 10, 9), 11: (14, 13, 12),
    1: (23, 22, 21), 2: (31, 30, 29), 3: (25, -1, 24), 4: (33, -1, 32),
    5: (-1, 27, 26), 6: (-1, 35, 34), 20: (-1, -1, 28), 21: (-1, -1, 36),
    12: (-1, 38, 37), 13: (-1, 47, 46), 14: (41, 40, 39), 15: (50, 49, 48),
    16: (43, -1, 42), 17: (52, -1, 51), 18: (-1, 45, 44), 19: (-1, 54, 53),
}
HIPS, LEFT_UPPER_LEG, RIGHT_UPPER_LEG, LEFT_UPPER_ARM, RIGHT_UPPER_ARM = 0, 1, 2, 14, 15
#: Float-stream layout of a humanoid clip (``HumanoidMuscleType``).
MOTION, ROOT, MUSCLES, MUSCLE_COUNT = 0, 7, 42, 55
HUMANOID_FLOAT_COUNT = 143
#: Human bone -> the human bone whose head ends it (for bone mass centres).
BONE_CHILD = {0: 7, 1: 3, 2: 4, 3: 5, 4: 6, 5: 20, 6: 21, 7: 8, 8: 9, 9: 10, 10: 11,
              12: 14, 13: 15, 14: 16, 15: 17, 16: 18, 17: 19}


def _v(d: dict[str, Any]) -> list[float]:
    return [float(d["X"]), float(d["Y"]), float(d["Z"])] + ([float(d["W"])] if "W" in d else [])


def qmul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz]


def qconj(q: Quat) -> Quat:
    return [-q[0], -q[1], -q[2], q[3]]


def qnorm(q: Quat) -> Quat:
    n = math.sqrt(sum(v * v for v in q)) or 1.0
    return [v / n for v in q]


def qrot(q: Quat, v: Vec) -> Vec:
    return qmul(qmul(q, [v[0], v[1], v[2], 0.0]), qconj(q))[:3]


def _add(a: Vec, b: Vec) -> Vec:
    return [x + y for x, y in zip(a, b)]


def _sub(a: Vec, b: Vec) -> Vec:
    return [x - y for x, y in zip(a, b)]


def _scale(a: Vec, s: float) -> Vec:
    return [x * s for x in a]


def _cross(a: Vec, b: Vec) -> Vec:
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _unit(a: Vec) -> Vec:
    n = math.sqrt(sum(x * x for x in a)) or 1.0
    return [x / n for x in a]


def _basis_quat(x: Vec, y: Vec, z: Vec) -> Quat:
    m00, m01, m02, m10, m11, m12, m20, m21, m22 = x[0], y[0], z[0], x[1], y[1], z[1], x[2], y[2], z[2]
    trace = m00 + m11 + m22
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        return qnorm([(m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s, 0.25 * s])
    if m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2
        return qnorm([0.25 * s, (m01 + m10) / s, (m02 + m20) / s, (m21 - m12) / s])
    if m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2
        return qnorm([(m01 + m10) / s, 0.25 * s, (m12 + m21) / s, (m02 - m20) / s])
    s = math.sqrt(1.0 + m22 - m00 - m11) * 2
    return qnorm([(m02 + m20) / s, (m12 + m21) / s, 0.25 * s, (m10 - m01) / s])


Xform = tuple[Vec, Quat]


def xmul(a: Xform, b: Xform) -> Xform:
    return _add(a[0], qrot(a[1], b[0])), qnorm(qmul(a[1], b[1]))


def xinv(a: Xform) -> Xform:
    qi = qconj(a[1])
    return _scale(qrot(qi, a[0]), -1.0), qi


def zyroll_to_quat(v: Vec) -> Quat:
    return qnorm([v[0], v[1] + v[0] * v[2], v[2] - v[0] * v[1], 1.0])


def quat_to_zyroll(q: Quat) -> Vec:
    x, y, z = q[0] / q[3], q[1] / q[3], q[2] / q[3]
    return [x, (y - x * z) / (1 + x * x), (z + x * y) / (1 + x * x)]


class Axes:
    def __init__(self, raw: dict[str, Any]) -> None:
        self.pre = _v(raw["m_PreQ"])
        self.post = _v(raw["m_PostQ"])
        self.sgn = _v(raw["m_Sgn"])
        self.min = _v(raw["m_Limit"]["m_Min"])
        self.max = _v(raw["m_Limit"]["m_Max"])
        self.type = int(raw.get("m_Type") or 0)

    def from_muscles(self, m: Sequence[float]) -> Quat:
        angles = [(-v * self.min[i] if v < 0 else v * self.max[i]) * self.sgn[i] for i, v in enumerate(m)]
        rot = zyroll_to_quat([math.tan(0.5 * max(-3.1, min(3.1, a))) for a in angles])
        return qnorm(qmul(qmul(self.pre, rot), qconj(self.post)))

    def to_muscles(self, q: Quat) -> Vec:
        qp = qnorm(qmul(qmul(qconj(self.pre), q), self.post))
        if qp[3] < 0:
            qp = [-v for v in qp]
        out = []
        for i, t in enumerate(quat_to_zyroll(qp)):
            angle = 2 * math.atan(t) * self.sgn[i]
            limit = self.max[i] if angle >= 0 else -self.min[i]
            out.append(angle / limit if limit else 0.0)
        return out


class HumanRig:
    """The parts of one Avatar that place its human bones."""

    def __init__(self, avatar: dict[str, Any]) -> None:
        body = avatar["m_Avatar"]
        human = body["m_Human"]
        skeleton = human["m_Skeleton"]
        self.name = str(avatar.get("m_Name") or "")
        self.parents = [int(n["m_ParentId"]) for n in skeleton["m_Node"]]
        axes = [Axes(a) for a in skeleton.get("m_AxesArray") or []]
        self.axes = [axes[int(n["m_AxesId"])] if int(n["m_AxesId"]) >= 0 else None for n in skeleton["m_Node"]]
        self.pose = [(_v(x["t"]), _v(x["q"])) for x in human["m_SkeletonPose"]["m_X"]]
        self.bone_index = [int(i) for i in human["m_HumanBoneIndex"]]
        self.mass = [float(m) for m in human["m_HumanBoneMass"]]
        self.scale = float(human["m_Scale"])
        ids = [int(i) & 0xFFFFFFFF for i in body["m_AvatarSkeleton"]["m_ID"]]
        self.paths = [ids[int(i)] for i in body["m_HumanSkeletonIndexArray"]]
        if len(self.paths) != len(self.parents) or len(self.bone_index) < 22:
            raise ValueError("Avatar human skeleton does not match its index arrays")

    @property
    def hips(self) -> int:
        return self.bone_index[HIPS]

    def _globals(self, local: list[Xform]) -> list[Xform]:
        out: list[Xform] = []
        for i, parent in enumerate(self.parents):
            out.append(local[i] if parent < 0 else xmul(out[parent], local[i]))
        return out

    def body_xform(self, world: list[Xform]) -> Xform:
        """Mecanim's body transform of a posed skeleton: mass centre + hips/shoulders frame."""
        pos = lambda bone: world[self.bone_index[bone]][0]
        centre = [0.0, 0.0, 0.0]
        for bone, node in enumerate(self.bone_index):
            if node < 0 or bone >= len(self.mass):
                continue
            child = BONE_CHILD.get(bone)
            point = pos(bone)
            if child is not None and self.bone_index[child] >= 0:
                point = _scale(_add(point, pos(child)), 0.5)
            centre = _add(centre, _scale(point, self.mass[bone]))
        legs_l, legs_r = pos(LEFT_UPPER_LEG), pos(RIGHT_UPPER_LEG)
        arms_l, arms_r = pos(LEFT_UPPER_ARM), pos(RIGHT_UPPER_ARM)
        x = _add(_sub(legs_r, legs_l), _sub(arms_r, arms_l))
        up = _sub(_scale(_add(arms_l, arms_r), 0.5), _scale(_add(legs_l, legs_r), 0.5))
        z = _cross(x, up)
        y = _cross(z, x)
        return centre, _basis_quat(_unit(x), _unit(y), _unit(z))

    def muscles_of(self, local_q: list[Quat]) -> dict[int, Vec]:
        return {bone: self.axes[self.bone_index[bone]].to_muscles(local_q[self.bone_index[bone]])
                for bone in BONE_DOF if self.bone_index[bone] >= 0 and self.axes[self.bone_index[bone]]}

    def pose_frame(self, values: Sequence[float], *, in_place: bool = True) -> list[Xform]:
        """Local (t, q) of every human skeleton node for one humanoid float frame."""
        local = [(list(t), list(q)) for t, q in self.pose]
        muscles = values[MUSCLES:MUSCLES + MUSCLE_COUNT]
        for bone, dof in BONE_DOF.items():
            node = self.bone_index[bone] if bone < len(self.bone_index) else -1
            if node < 0 or self.axes[node] is None:
                continue
            m = [float(muscles[i]) if i >= 0 else 0.0 for i in dof]
            local[node] = (local[node][0], self.axes[node].from_muscles(m))
        world = self._globals(local)
        current = self.body_xform(world)
        target: Xform = (_scale([float(v) for v in values[ROOT:ROOT + 3]], self.scale),
                         qnorm([float(v) for v in values[ROOT + 3:ROOT + 7]]))
        if in_place:
            motion: Xform = (_scale([float(v) for v in values[MOTION:MOTION + 3]], self.scale),
                             qnorm([float(v) for v in values[MOTION + 3:MOTION + 7]]))
            target = xmul(xinv(motion), target)
        hips = self.hips
        moved = xmul(xmul(target, xinv(current)), world[hips])
        parent = self.parents[hips]
        local[hips] = xmul(xinv(world[parent]), moved) if parent >= 0 else moved
        return local


def humanoid_float_frames(bindings: Iterable[dict[str, Any]], float_count: int) -> bool:
    """True when a clip's float stream starts with the 143 humanoid values in order."""
    animator = [b for b in bindings if b.get("typeID") in ("Animator", 95)]
    if len(animator) != float_count or len(animator) < HUMANOID_FLOAT_COUNT:
        return False
    head = animator[:HUMANOID_FLOAT_COUNT]
    return all(int(b.get("attribute") or 0) == i and int(b.get("path") or 0) == 0 for i, b in enumerate(head))
