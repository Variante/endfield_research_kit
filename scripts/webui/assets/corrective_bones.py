"""Pose the bones UnityPlayer's CorrectiveBone system drives from a clip pose.

Endfield's UnityPlayer runs a Hypergryph post-animation pass over Animators
that carry an ``HGCorrectiveBoneData`` (read by
``scripts.game_data.hg_corrective_bone``). The clips never key these bones,
so without this pass they hold their bind pose. Every rotation here is a
bone's *local* rotation in Unity space, the space clip tracks are stored in;
slot bones are direct children of their driver (checked against the FBX
hierarchy), twist children sit under the driver or its parent.

Control points (UnityPlayer's per-frame corrective solve), per driver bone:

- ``d = conj(bind.q) * q``: the driver's rotation away from its bind pose;
  ``v = d * (1, 0, 0)``, the bone axis after the swing.
- ``A = acos(v.x) / (pi/2)``, how far the axis left bind, and the swing
  direction ``phi = deg(acos(-v.y / |(-v.y, -v.z)|))``, negated unless
  ``-v.z > 0``.
- Four direction weights ``w_c = A * (90 - clamp(dist(phi, c), 0, 90)) / 90``
  for ``c`` = 0, 180, -90, 90 (``dist`` wraps at 360).
- ``conj(d)`` splits into swing and twist about local X,
  ``conj(d) = Sw * Tw``, and ``cp = Sw^0.5 * Tw^(1 - twistStrength)``: half
  the swing and most of the roll are taken back. The solve forms the swing as
  ``conj(d) * conj(Tw)`` and multiplies swing first; clips that also key these
  bones (mimino ``battle_air_atk_*``) agree within 0.2° on every hinge,
  hand and foot slot, whereas the opposite order misses the hand by 14°.
  Upper-arm (and, in the large-swing loop clip, thigh) slots and their
  ``SP_twist`` bones stay 1-4° off, with the ``SP_twist_0``/``_1`` errors in
  their 2:1 weight ratio: the keys measure the ball joint's roll differently
  at large swing, while the native code takes the ``(x, w)`` projection.
- Each named slot moves along its bind frame: ``ty`` slots by
  ``0.01 * (w0 * pull + w180 * push)`` on local Y, ``tz`` slots by
  ``0.01 * (w-90 * pull + w90 * push)`` on local Z, then
  ``t = cp * (bind.t + bind.q * offset * bind.s)``, ``q = cp * bind.q``.

Twist control points (UnityPlayer's twist writeback), per driver:

- ``d = conj(bind.q) * q`` in the positive-w hemisphere, conjugated when
  ``mode < 0.5``; ``T`` = its twist about local X.
- Each child gets ``q = T^w * child.bind.q`` with ``w = value`` for mode 1
  (the driver's roll handed up the limb) and ``1 - value`` for mode 0 (the
  driver's own roll partly undone); translation stays at bind.

``^`` is Unity's ``Quaternion.Slerp`` from identity. What this does not
reproduce: the runtime's ordering against other post-animation passes
(physics bones, constraints), which the viewer does not run either.
"""

from __future__ import annotations

import math
from typing import Callable, Iterable, Sequence

from scripts.game_data.hg_corrective_bone import BindPose, CorrectiveBoneData

Vec = Sequence[float]
Quat = Sequence[float]


def qmul(a: Quat, b: Quat) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz]


def qconj(q: Quat) -> list[float]:
    return [-q[0], -q[1], -q[2], q[3]]


def qnorm(q: Quat) -> list[float]:
    n = math.sqrt(sum(v * v for v in q))
    return [0.0, 0.0, 0.0, 1.0] if n < 1e-12 else [v / n for v in q]


def qrot(q: Quat, v: Vec) -> list[float]:
    return qmul(qmul(q, [v[0], v[1], v[2], 0.0]), qconj(q))[:3]


def slerp_from_identity(q: Quat, t: float) -> list[float]:
    """Unity ``Quaternion.Slerp(identity, q, t)`` (shortest arc, ``t`` clamped)."""
    t = min(max(t, 0.0), 1.0)
    q = qnorm(q)
    if q[3] < 0:
        q = [-v for v in q]
    angle = math.acos(min(1.0, q[3]))
    if angle < 1e-6:
        return qnorm([q[0] * t, q[1] * t, q[2] * t, 1.0 - t + t * q[3]])
    s = math.sin(angle)
    a, b = math.sin((1 - t) * angle) / s, math.sin(t * angle) / s
    return qnorm([b * q[0], b * q[1], b * q[2], a + b * q[3]])


def x_twist(q: Quat) -> list[float]:
    return qnorm([q[0], 0.0, 0.0, q[3]])


def direction_weight(center: float, phi: float) -> float:
    d = abs(phi - center)
    if d > 180.0:
        d = 360.0 - d
    return (90.0 - min(max(d, 0.0), 90.0)) / 90.0


def control_point_weights(delta: Quat) -> tuple[float, float, float, float]:
    """``(w0, w180, w-90, w90)`` of a driver rotation relative to its bind."""
    v = qrot(delta, (1.0, 0.0, 0.0))
    amount = math.acos(min(max(v[0], -1.0), 1.0)) / (math.pi / 2)
    y, z = -v[1], -v[2]
    length = math.hypot(y, z)
    phi = math.degrees(math.acos(min(max(y / length, -1.0), 1.0))) if length > 1e-12 else 90.0
    if not z > 0:
        phi = -phi
    return tuple(amount * direction_weight(c, phi) for c in (0.0, 180.0, -90.0, 90.0))  # type: ignore[return-value]


Xform = tuple[list[float], list[float]]


def _slot_pose(bind: BindPose, offset: Vec, cp: Quat) -> Xform:
    moved = [o * s for o, s in zip(offset, bind.s)]
    p = [a + b for a, b in zip(bind.t, qrot(bind.q, moved))]
    return qrot(cp, p), qnorm(qmul(cp, bind.q))


def solve(data: CorrectiveBoneData, local_rotation: Callable[[str], Quat | None]) -> dict[str, Xform]:
    """Driven bone name -> local ``(t, q)``; ``local_rotation`` reads a driver's current local rotation."""
    out: dict[str, Xform] = {}
    for point in data.control_points:
        slots = [slot for slot in point.slots if slot.name]
        q = local_rotation(point.name) if slots else None
        if q is None:
            continue
        delta = qmul(qconj(point.bind.q), q)
        w0, w180, wn90, w90 = control_point_weights(delta)
        back = qconj(delta)
        twist = x_twist(back)
        swing = qmul(back, qconj(twist))  # back = swing * twist
        cp = qnorm(qmul(slerp_from_identity(swing, 0.5), slerp_from_identity(twist, 1.0 - point.twist_strength)))
        for slot in slots:
            if slot.kind.startswith("ty"):
                offset = (0.0, 0.01 * (w0 * slot.pull + w180 * slot.push), 0.0)
            else:
                offset = (0.0, 0.0, 0.01 * (wn90 * slot.pull + w90 * slot.push))
            out[slot.name] = _slot_pose(slot.bind, offset, cp)
    for point in data.twist_points:
        children = [child for child in point.children if child.name]
        q = local_rotation(point.name) if children else None
        if q is None:
            continue
        delta = qmul(qconj(point.bind.q), q)
        if delta[3] < 0:
            delta = [-v for v in delta]
        handed_up = point.mode >= 0.5
        twist = x_twist(delta if handed_up else qconj(delta))
        for child in children:
            weight = child.value if handed_up else 1.0 - child.value
            out[child.name] = (list(child.bind.t), qnorm(qmul(slerp_from_identity(twist, weight), child.bind.q)))
    return out


def resolve_paths(data: CorrectiveBoneData, paths: Iterable[str]) -> dict[str, str] | None:
    """Bone name -> the unique skeleton path ending in it, or ``None`` when any name is missing or ambiguous."""
    by_leaf: dict[str, list[str]] = {}
    for path in paths:
        by_leaf.setdefault(path.rsplit("/", 1)[-1], []).append(path)
    found = {}
    for name in data.bone_names():
        if not name:
            continue
        hits = by_leaf.get(name) or []
        if len(hits) != 1:
            return None
        found[name] = hits[0]
    return found
