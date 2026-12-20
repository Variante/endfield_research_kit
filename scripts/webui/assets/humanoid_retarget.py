"""Mecanim humanoid muscle clips -> Transform rotations for one Avatar.

Endfield's humanoid clips drive the body (hips, spine, neck, head, limbs)
through Unity's muscle space, stored in the clip's ACL float stream
(``Motion`` 7 + ``Root`` 7 + four IK goals 28 + 61 muscles + 40 finger
DoF), and keep Transform curves only for the bones Mecanim does not own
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

The clip's IK goals are the check: Unity bakes each hand/foot goal (body
space, divided by ``m_Scale``) from the import-time pose, so the posed hands
land on them and the feet on them less a fixed sole offset along the goal's
x axis, within ACL quantisation (``test_humanoid_retarget.py``). Applying the
goals would therefore not move an in-place clip, and Endfield's controllers
enable no Mecanim IK pass.

Not reproduced: Mecanim's twist redistribution (``m_ArmTwist`` and friends),
finger muscles (only used when the Avatar maps hands) and translation DoF. Root motion is removed (the body is expressed relative
to the clip's ``Motion`` transform), so a clip plays in place.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

Quat = list[float]
Vec = list[float]

#: Mecanim human bone index -> muscle index per (twist, Y, Z) DoF. Endfield's
#: UnityPlayer (2021.3.34f5, custom) has 61 muscles, not stock Unity's 55: each
#: leg adds Foot Twist Roll, Toes Left-Right and Toes Twist Roll (11 DoF), which
#: shifts every later muscle. The order is UnityPlayer's muscle-name pointer
#: table (``Spine Front-Back`` ... ``Right Hand In-Out``, 61 entries), and the
#: Avatars give the foot and toes limits on all three axes.
BONE_DOF: dict[int, tuple[int, int, int]] = {
    7: (2, 1, 0), 8: (5, 4, 3), 9: (8, 7, 6), 10: (11, 10, 9), 11: (14, 13, 12),
    1: (23, 22, 21), 3: (25, -1, 24), 5: (28, 27, 26), 20: (31, 30, 29),
    2: (34, 33, 32), 4: (36, -1, 35), 6: (39, 38, 37), 21: (42, 41, 40),
    12: (-1, 44, 43), 14: (47, 46, 45), 16: (49, -1, 48), 18: (-1, 51, 50),
    13: (-1, 53, 52), 15: (56, 55, 54), 17: (58, -1, 57), 19: (-1, 60, 59),
}
#: Avatar twist-split field -> (human bone, the human bone that takes the rest)
#: per side; upper first so a forearm split sees the upper arm's.
TWIST_PAIRS: dict[str, tuple[tuple[int, int], ...]] = {
    "m_ArmTwist": ((14, 16), (15, 17)), "m_ForeArmTwist": ((16, 18), (17, 19)),
    "m_UpperLegTwist": ((1, 3), (2, 4)), "m_LegTwist": ((3, 5), (4, 6)),
}
HIPS, LEFT_UPPER_LEG, RIGHT_UPPER_LEG, LEFT_UPPER_ARM, RIGHT_UPPER_ARM = 0, 1, 2, 14, 15
#: Float-stream layout of a humanoid clip (``HumanoidMuscleType``).
MOTION, ROOT, LIMB_GOALS, MUSCLES, MUSCLE_COUNT = 0, 7, 14, 42, 61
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
        self.twist = {key: float(human[key]) if human.get(key) is not None else 0.5 for key in TWIST_PAIRS}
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
        # Up stays exact and right is re-orthogonalised against it: keeping
        # right exact instead rolls the hips by up to ~4 degrees whenever the
        # spine bends sideways, which the clips' own IK goals rule out.
        z = _cross(x, up)
        x = _cross(up, z)
        return centre, _basis_quat(_unit(x), _unit(up), _unit(z))

    def muscles_of(self, local_q: list[Quat]) -> dict[int, Vec]:
        return {bone: self.axes[self.bone_index[bone]].to_muscles(local_q[self.bone_index[bone]])
                for bone in BONE_DOF if self.bone_index[bone] >= 0 and self.axes[self.bone_index[bone]]}

    def _split_twist(self, local: list[Xform], muscles: Sequence[float]) -> None:
        """Hand each limb bone's twist muscle on to its child by the Avatar's split.

        A bone keeps ``w`` of its twist DoF (``m_ArmTwist`` upper arm,
        ``m_ForeArmTwist`` forearm, ``m_UpperLegTwist`` thigh, ``m_LegTwist``
        calf) and the child takes the rest, so the child's world transform is
        unchanged. Unity's importer folds the hand's and foot's roll, which have
        no twist muscle, into the forearm and calf twist; the character avatars'
        ``1, 0, 1, 0`` give it back to the wrist and ankle, leaving elbow and
        knee as hinges, which is how the source Biped rig and its keyed twist
        helpers carry the roll.
        """
        for key, bone, child in ((k, b, c) for k, pairs in TWIST_PAIRS.items() for b, c in pairs):
            keep = self.twist[key]
            node, below = (self.bone_index[b] if b < len(self.bone_index) else -1 for b in (bone, child))
            if keep == 1.0 or node < 0 or below < 0 or self.axes[node] is None:
                continue
            m = [float(muscles[i]) if i >= 0 else 0.0 for i in BONE_DOF[bone]]
            full = self.axes[node].from_muscles(m)
            delta = qmul(qconj(full), self.axes[node].from_muscles([m[0] * keep, m[1], m[2]]))
            local[node] = (local[node][0], qnorm(qmul(local[node][1], delta)))
            # The child need not be the bone's direct skeleton child.
            path = [below]
            while path[-1] >= 0 and self.parents[path[-1]] != node:
                path.append(self.parents[path[-1]])
            first = path[-1]
            if first < 0:
                continue
            local[first] = xmul(([0.0, 0.0, 0.0], qconj(delta)), local[first])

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
        self._split_twist(local, muscles)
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
