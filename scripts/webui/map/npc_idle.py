"""Conditional limb retargeting for Map's clothed NPC previews.

Resolve each atmospheric proxy by its own default GameplayTag. Retarget the
ACL body and end effectors to the exported bind skeleton. A default does not
establish the live Animator state, twist solve or transition timing.
"""
from __future__ import annotations

import math
import re
import struct
import sys
import zlib
from pathlib import Path

from scripts.game_data.memorypack.npc_montage import NpcMontageFramingError, montage_decoder
from scripts.game_data.fbx_binary import (
    fbx_local_matrix,
    mat4_inv,
    mat4_mul,
    unity_qvv_to_fbx_local_matrix,
)
from scripts.game_data.unity_prefab_acl import col_mat4_mul, iter_acl_transform_frames, unity_quat_trs_col_matrix
from scripts.webui.map.npc_lap import lap_offsets

_SPINE = "Root/Bip001/Bip001_Pelvis/Bip001_Spine/Bip001_Spine1/Bip001_Spine2"
_HEAD = _SPINE + "/Bip001_Neck/Bip001_Head"
_SIDES = ("L", "R")


def arm_paths(side):
    upper = f"{_SPINE}/Bip001_{side}_Clavicle/Bip001_{side}_UpperArm"
    fore = f"{upper}/Bip001_{side}_Forearm"
    return upper, fore, f"{fore}/Bip001_{side}_Hand"


def _crc(path):
    return zlib.crc32(path.encode())


def _leg_groups():
    for i, side in enumerate(_SIDES):
        thigh, calf, foot = _leg(side)
        first = 37 + i * 3
        for j, (parent, segment) in enumerate(((thigh, "Thigh"), (calf, "Calf"))):
            # The calf and thigh twists are descendants with their own
            # cloth weights. Inherit the parent solve, without inventing roll.
            twist = f"Bip001_{side}{segment}Twist"
            for path in (parent, f"{parent}/{twist}", f"{parent}/{twist}/{twist}1"):
                yield _crc(path), first + j
        for path in (foot, f"{foot}/Bip001_{side}_Toe0"):
            yield _crc(path), first + 2


def _digits():
    for side in _SIDES:
        wrist = arm_paths(side)[2]
        for finger in range(5):
            parent = wrist
            for suffix in ("", "1", "2"):
                path = f"{parent}/Bip001_{side}_Finger{finger}{suffix}"
                yield _crc(path), _crc(parent), _crc(wrist)
                parent = path


def _leg(side):
    thigh = f"Root/Bip001/Bip001_Pelvis/Bip001_{side}_Thigh"
    calf = f"{thigh}/Bip001_{side}_Calf"
    return thigh, calf, f"{calf}/Bip001_{side}_Foot"


# One-based palette IDs. A missing influence keeps its bind-space weight.
_DIGITS = tuple(_digits())
_LEGS = tuple(tuple(map(_crc, _leg(side))) for side in _SIDES)
_TO_BIND = [-1,0,0,0, 0,0,1,0, 0,-1,0,0, 0,0,0,1]
_TO_VIEW = mat4_inv(_TO_BIND)
_IDENTITY = [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]


def arm_groups(scene):
    """Group twists, fingers and sleeve bones by their FBX ancestors."""
    models, parents = scene["models"], scene["parentModel"]
    groups, joints = {}, {}
    for mid in models:
        names = []
        cur = mid
        while cur in models and len(names) < 64:
            names.append(models[cur]["name"])
            if names[-1] == "Root":
                break
            cur = parents.get(cur)
        path = "/".join(reversed(names))
        for i, side in enumerate(_SIDES):
            upper, fore, hand = arm_paths(side)
            if path == upper or path.startswith(upper + "/"):
                crc = zlib.crc32(path.encode())
                groups[crc] = 2 * i + (2 if path == fore or path.startswith(fore + "/") else 1)
                if path == hand or path.startswith(hand + "/"):
                    groups[crc] = 5 + i
                if path in (upper, fore, hand):
                    joints[crc] = scene["worldMatrices"][mid][12:15]
    return groups, joints


def _segment(a, b, dest_a, dest_b):
    """Shortest arc rotation from a-b to dest_a-dest_b, column-major."""
    def unit(p, q):
        return [(y - x) / math.dist(p, q) for x, y in zip(p, q)]

    u, v = unit(a, b), unit(dest_a, dest_b)
    x = u[1] * v[2] - u[2] * v[1]
    y = u[2] * v[0] - u[0] * v[2]
    z = u[0] * v[1] - u[1] * v[0]
    c = sum(p * q for p, q in zip(u, v))
    if c < -0.9999:
        raise ValueError("ambiguous arm rotation")
    k = 1 / (1 + c)
    rot = [c+x*x*k, y*x*k+z, z*x*k-y, 0,
           x*y*k-z, c+y*y*k, z*y*k+x, 0,
           x*z*k+y, y*z*k-x, c+z*z*k, 0]
    shift = [dest_a[i] - sum(a[j] * rot[4*j+i] for j in range(3)) for i in range(3)]
    return [round(t, 6) for t in rot + shift + [1]]


def _point(matrix, point):
    return [matrix[12+i] + sum(point[j]*matrix[4*j+i] for j in range(3)) for i in range(3)]


def _body_matrix(root, hips):
    # RootT is a normalized centre of mass, not a local Hips translation.
    # In the absence of an Avatar mass solve use the bind hip height as
    # scale and pivot. Reflect both vectors and quaternions exactly once.
    x, y, z, qx, qy, qz, qw = root
    scale = hips[1]
    body = unity_quat_trs_col_matrix((0, 0, 0), (qx, -qy, -qz, qw), (1, 1, 1))
    pivot = _point(body, hips)
    for i, offset in enumerate((-x, y-1, z)):
        body[12+i] = hips[i] - pivot[i] + offset * scale
    return body


def _solve(joints, target, body=None):
    shoulder, elbow, wrist = joints
    a, b = math.dist(shoulder, elbow), math.dist(elbow, wrist)
    origin = shoulder
    if body is not None:
        shoulder = _point(body, shoulder)
    d = math.dist(shoulder, target)
    if not (0.1 < a < 0.5 and 0.1 < b < 0.5 and abs(a-b) + 0.01 < d < 1.25 * (a+b)):
        raise ValueError("unreachable arm")
    axis = [(t - s) / d for s, t in zip(shoulder, target)]
    reach = min(d, (a + b) * 0.985)
    along = (a*a - b*b + reach*reach) / (2 * reach)
    # A raised wrist needs a low, outboard elbow. A fixed backward pole
    # would put the elbow inside the rib cage for folded arms.
    raised = min(1.0, max(0.0, (axis[1] + 0.94) * 3.5))
    # When reaching across the chest a purely downward pole cuts the
    # forearm through the jacket. Ease the elbow forward as the wrist
    # crosses the midline, leaving the wrist target and bone lengths intact.
    # Use the bind shoulder. Spine2 can carry a posed shoulder across root
    # X=0 several times in a loop without changing the arm's anatomical side.
    side = math.copysign(1, origin[0])
    cross = min(1.0, max(0.0, -side * target[0] / a * 2))
    forward = cross * cross * (3 - 2 * cross) * min(1.0, max(0.0, axis[2] * 3))
    # Hand-on-hip (akimbo) pulls the wrist vertically toward the shoulder while
    # keeping axis.y near -1; flare the bent elbow outboard instead of behind the back.
    akimbo = (min(1.0, max(0.0, (0.82 - reach / (a + b)) * 4.0))
              * min(1.0, max(0.0, (-0.70 - axis[1]) * 4.0)))
    hint = [side * (0.45 * raised + 1.35 * akimbo), -raised,
            raised - 1 + raised * forward + 0.35 * akimbo]
    along_axis = sum(p * q for p, q in zip(axis, hint))
    pole = [p - along_axis*q for p, q in zip(hint, axis)]
    bend = math.sqrt(max(0, a*a - along*along)) / max(math.hypot(*pole), 1e-6)
    hinge = [s + along*u + bend*p for s, u, p in zip(shoulder, axis, pole)]
    end = [s + reach*u for s, u in zip(shoulder, axis)]
    # Bend from the posed upper arm. A direct bind-to-goal rotation becomes
    # ambiguous when the forearm folds back opposite its bind direction.
    upper = _segment(origin, elbow, shoulder, hinge)
    bend_pose = _segment(hinge, _point(upper, wrist), hinge, end)
    lower = col_mat4_mul(bend_pose, upper)
    return upper + [round(v, 6) for v in lower]


def _wrist_matrix(bind, wrist, forearm, rotation):
    # The modular OBJ's Z-up bind space maps into the viewer as (-x,z,-y).
    # IK is already Y-up Unity. Preserve the solved chain endpoint when a
    # target exceeds reach, rotating only the hand and its descendants.
    x, y, z, w = rotation
    if abs(math.hypot(x, y, z, w) - 1) > 0.002:
        raise ValueError("invalid hand quaternion")
    rotated = unity_quat_trs_col_matrix((0, 0, 0), (x, -y, -z, w), (-1, 1, 1))
    pose = col_mat4_mul(rotated, col_mat4_mul(bind, _TO_BIND))
    for i in range(3):
        pose[12+i] = forearm[12+i] + sum(
            (forearm[j*4+i] - pose[j*4+i]) * wrist[j] for j in range(3))
    return [round(v, 6) for v in pose]


def _finger_chains(indices, attrs, bind):
    """Precompute the local pivots, retaining offsets from this mesh's rig."""
    chains = []
    for child, parent, hand in _DIGITS:
        if child not in bind or parent not in bind or hand not in bind:
            chains.append(None)
            continue
        local = col_mat4_mul(bind[parent], mat4_inv(bind[child]))
        after = col_mat4_mul(bind[child], _TO_BIND)
        idx = indices.get(child) if (child, 2) in attrs else None
        chains.append((child, parent, local, after, idx))
    return chains


def _fingers(chains, tracks, hand_poses):
    result = []
    poses = dict(hand_poses)
    for chain in chains:
        if not chain or chain[1] not in poses:
            result.extend(_IDENTITY)
            continue
        child, parent, local, after, idx = chain
        if idx is not None:
            rotation = tracks[idx]["rotation"]
            if abs(math.hypot(*rotation) - 1) < 0.002:
                local = unity_quat_trs_col_matrix(local[12:15], rotation, (1, 1, 1))
        poses[child] = col_mat4_mul(poses[parent], local)
        result.extend(round(v, 6) for v in col_mat4_mul(poses[child], after))
    return result


def _stance(leg, foot, knee, bind, body=None):
    """Keep each foot planted at its root-space IK goal, using the knee pole."""
    hip, joint, ankle = ([-m[12], m[14], -m[13]] for m in (mat4_inv(bind[h]) for h in leg))
    x, y, z = foot["translation"]
    target = (-x, y, z)
    origin = hip
    if body is not None:
        hip = _point(body, hip)
    a, b, d = math.dist(origin, joint), math.dist(joint, ankle), math.dist(hip, target)
    if not (0.2 < min(a, b) and abs(a-b) + 0.05 < d <= 1.04 * (a+b)):
        if body is not None:
            raise ValueError("unreachable foot")
        return _IDENTITY * 3
    axis = [(t-s)/d for s, t in zip(hip, target)]
    kx, ky, kz = knee["translation"]
    pole = [p-s for p, s in zip((-kx, ky, kz), hip)]
    projection = sum(t*p for t, p in zip(axis, pole))
    pole = [p-projection*t for t, p in zip(axis, pole)]
    along = min(a, (a*a - b*b + d*d) / (2*d))
    bend = math.sqrt(max(0, a*a - along*along)) / max(math.hypot(*pole), 1e-6)
    hinge = [s + along*u + bend*p for s, u, p in zip(hip, axis, pole)]
    upper = _segment(origin, joint, hip, hinge)
    lower = _segment(joint, ankle, hinge, target)
    # A small bind-length mismatch is spread over the calf, never a gap at the ankle.
    for i in range(3):
        delta = target[i] - lower[12+i] - sum(lower[j*4+i]*ankle[j] for j in range(3))
        for j in range(3):
            adjust = delta * (ankle[j]-joint[j]) / (b*b)
            lower[j*4+i] += adjust
            lower[12+i] -= adjust * joint[j]
    return upper + [round(x, 6) for x in lower] + _wrist_matrix(bind[leg[2]], ankle, lower, foot["rotation"])


def _sample_track(track, cycle):
    """Match the viewer's normalized, linearly sampled mount clock."""
    t = cycle * (len(track) - 1)
    i = int(t)
    a, b = track[i], track[min(i + 1, len(track) - 1)]
    return [x + (y - x) * (t - i) for x, y in zip(a, b)]


MAX_YUP_EXTRA_SLOTS = 52


def fbx_rig_info(scene, relaxed_pose=None):
    """Build exact FBX hierarchy metadata and palette slot bindings for a Y-up actor rig.

    Slots 1..6 hold upper arms, forearms, and wrists; 7..36 hold the 30 finger joints;
    45..96 hold up to 52 weighted sleeve, collar, cuff, elbow-corrective, twist, and
    coat/hair helper bones so authored ACL local QVV tracks deform jackets cleanly.
    """
    models = scene["models"]
    parents = scene["parentModel"]
    w_base_map = scene["worldMatrices"]
    relaxed = relaxed_pose or {}

    # Sum LOD0 skin weights per bone model ID (falling back to all meshes if no lod0 label).
    meshes = scene.get("meshes") or ()
    lod0_meshes = [m for m in meshes if "lod0" in str(m.get("name") or "").lower()] or list(meshes)
    bone_weights: dict[int, float] = {}
    for me in lod0_meshes:
        for cl in me.get("skinClusters") or ():
            bname = cl.get("boneName")
            wsum = sum(float(w) for w in (cl.get("weights") or ()) if w > 0)
            if bname and wsum > 0:
                bone_weights[bname] = bone_weights.get(bname, 0.0) + wsum

    mid_to_path: dict[int, str] = {}
    mid_to_crc: dict[int, int] = {}
    depth_of: dict[int, int] = {}
    for mid in models:
        names = []
        cur = mid
        while cur in models and len(names) < 64:
            names.append(models[cur]["name"])
            if names[-1] == "Root":
                break
            cur = parents.get(cur)
        if names and names[-1] == "Root" and len(names) > 1:
            rel = "/".join(reversed(names))
            mid_to_path[mid] = rel
            mid_to_crc[mid] = _crc(rel)
            depth_of[mid] = len(names)

    upper_paths = [arm_paths(s)[0] for s in _SIDES]
    fore_paths = [arm_paths(s)[1] for s in _SIDES]
    hand_paths = [arm_paths(s)[2] for s in _SIDES]
    fixed_slots: dict[int, int] = {}
    joints: dict[int, list[float]] = {}
    for i, side in enumerate(_SIDES):
        up_p, fo_p, ha_p = arm_paths(side)
        fixed_slots[_crc(up_p)] = 2 * i + 1
        fixed_slots[_crc(fo_p)] = 2 * i + 2
        fixed_slots[_crc(ha_p)] = 5 + i
    for idx_d, (child_crc, _, _) in enumerate(_DIGITS):
        fixed_slots[child_crc] = 7 + idx_d

    stop_paths = {
        "Root",
        "Root/Bip001",
        "Root/Bip001/Bip001_Pelvis",
        "Root/Bip001/Bip001_Pelvis/Bip001_Spine",
        "Root/Bip001/Bip001_Pelvis/Bip001_Spine/Bip001_Spine1",
        _SPINE,
        _SPINE + "/Bip001_Neck",
        _HEAD,
        *(_SPINE + f"/Bip001_{s}_Clavicle" for s in _SIDES),
    }

    tier_a: list[tuple[int, float, int]] = []
    tier_b: list[tuple[float, int, int]] = []
    for mid, rel in mid_to_path.items():
        crc = mid_to_crc[mid]
        if crc in fixed_slots or rel in stop_paths:
            if crc in fixed_slots and rel in (*upper_paths, *fore_paths, *hand_paths):
                joints[crc] = w_base_map[mid][12:15]
            continue
        if not rel.startswith(_SPINE + "/"):
            continue
        bname = str(models[mid].get("name") or "")
        w = bone_weights.get(bname, 0.0)
        if w <= 1e-3 or bname.lower().endswith("_nub"):
            continue
        if rel.startswith(_HEAD + "/"):
            low_n = bname.lower()
            if not any(low_n.startswith(pfx) for pfx in ("hair_", "ear_", "hat_", "ribbon_", "acc_")):
                continue
        is_arm_or_collar = (
            any(rel.startswith(up + "/") for up in upper_paths)
            or "/collar_base_" in rel
        )
        if is_arm_or_collar:
            tier_a.append((depth_of[mid], -w, mid))
        else:
            tier_b.append((-w, depth_of[mid], mid))

    tier_a.sort()
    tier_b.sort()
    chosen_extra_mids: list[int] = []
    for _d, _nw, mid in tier_a:
        if len(chosen_extra_mids) >= MAX_YUP_EXTRA_SLOTS:
            break
        chosen_extra_mids.append(mid)
    for _nw, _d, mid in tier_b:
        if len(chosen_extra_mids) >= MAX_YUP_EXTRA_SLOTS:
            break
        chosen_extra_mids.append(mid)
    chosen_extra_mids.sort(key=lambda m_id: (depth_of[m_id], mid_to_path[m_id]))

    assigned = dict(fixed_slots)
    next_slot = 45
    for mid in chosen_extra_mids:
        assigned[mid_to_crc[mid]] = next_slot
        next_slot += 1
    max_slot = max(44, next_slot - 1)

    groups: dict[int, int] = {}
    for mid, rel in mid_to_path.items():
        crc = mid_to_crc[mid]
        if crc in assigned:
            groups[crc] = assigned[crc]
            continue
        cur = parents.get(mid)
        inherited = 0
        guard = 0
        while cur in mid_to_path and guard < 64:
            anc_rel = mid_to_path[cur]
            anc_crc = mid_to_crc[cur]
            if anc_crc in assigned:
                inherited = assigned[anc_crc]
                break
            if anc_rel in stop_paths:
                break
            cur = parents.get(cur)
            guard += 1
        if inherited:
            groups[crc] = inherited

    ordered_mids = sorted(mid_to_path, key=lambda m_id: (depth_of[m_id], mid_to_path[m_id]))
    bones = []
    crc_set = set(mid_to_crc.values())
    for mid in ordered_mids:
        crc = mid_to_crc[mid]
        pid = parents.get(mid)
        pcrc = mid_to_crc.get(pid, 0) if pid in mid_to_crc else 0
        if pcrc not in crc_set:
            pcrc = 0
        minfo = models[mid]
        bname = str(minfo.get("name") or "")
        rest_m = fbx_local_matrix(
            tuple(minfo["translation"]),
            tuple(minfo["rotation"]),
            tuple(minfo["scaling"]),
            tuple(minfo["preRotation"]),
        )
        rot_deg = relaxed.get(bname)
        if rot_deg:
            delta_m = fbx_local_matrix((0.0, 0.0, 0.0), rot_deg, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
            relaxed_m = mat4_mul(delta_m, rest_m)
        else:
            relaxed_m = rest_m
        wb = w_base_map[mid]
        bones.append((
            crc,
            pcrc,
            rest_m,
            relaxed_m,
            tuple(float(x) for x in minfo["scaling"]),
            wb,
            mat4_inv(wb),
        ))

    try:
        arms = [[joints[_crc(p)] for p in arm_paths(s)] for s in _SIDES]
    except KeyError:
        return None

    slot_bones = sorted((slot, crc) for crc, slot in assigned.items() if crc in crc_set)
    return {
        "arms": arms,
        "groups": groups,
        "bones": bones,
        "slotBones": slot_bones,
        "maxSlot": max_slot,
        "upperCrcs": tuple(_crc(arm_paths(s)[0]) for s in _SIDES),
        "foreCrcs": tuple(_crc(arm_paths(s)[1]) for s in _SIDES),
        "handCrcs": tuple(_crc(arm_paths(s)[2]) for s in _SIDES),
    }


def _sample_yup(order, attrs, decoded, rig):
    """Evaluate exact FBX+ACL forward kinematics on top of solved limbs for a Y-up character."""
    root = zlib.crc32(b"Root/IK_Root")
    hands = [zlib.crc32(f"Root/IK_Root/IK_Hand_{s}_001".encode()) for s in _SIDES]
    if any((h, 1) not in attrs or order.count(h) != 1 for h in hands):
        return None
    frames = decoded["frames"]
    if len(frames) < 2 or any(len(f["tracks"]) != len(order) for f in frames):
        return None
    indices = [order.index(h) for h in hands]
    root_index = order.index(root) if root in order else None
    if any(math.dist(frames[0]["tracks"][i]["translation"],
                     frames[-1]["tracks"][i]["translation"]) > 0.02 for i in indices):
        return None
    duration = frames[-1]["time"]
    if duration <= 0:
        return None

    index = {h: i for i, h in enumerate(order) if order.count(h) == 1}
    mask_by_crc = {
        h: ((1 if (h, 1) in attrs else 0) | (2 if (h, 2) in attrs else 0) | (4 if (h, 3) in attrs else 0))
        for h in index
    }
    arms = rig["arms"]
    upper_crcs = rig["upperCrcs"]
    fore_crcs = rig["foreCrcs"]
    hand_crcs = rig["handCrcs"]
    bones = rig["bones"]
    slot_bones = rig["slotBones"]
    max_slot = rig["maxSlot"]

    last = len(frames) - 1
    steps = min(last, max(1, round(last * 15 / decoded["sample_rate"])))
    samples = []
    for step in range(steps + 1):
        frame = frames[round(step * last / steps)]
        tracks = frame["tracks"]
        if root_index is not None:
            r = tracks[root_index]
            if (math.hypot(*r["translation"]) > 0.001 or abs(r["rotation"][3]) < 0.99999
                    or math.dist(r["scale"], (1, 1, 1)) > 0.001):
                return None

        up_deltas = {}
        fo_deltas = {}
        hand_quats = {}
        for i, (arm, idx) in enumerate(zip(arms, indices)):
            tx, ty, tz = tracks[idx]["translation"]
            seg = _solve(arm, (-tx, ty, tz))
            up_deltas[upper_crcs[i]] = seg[:16]
            fo_deltas[fore_crcs[i]] = seg[16:]
            if (hands[i], 2) in attrs:
                q = tracks[idx]["rotation"]
                if abs(math.hypot(*q) - 1) < 0.002:
                    hand_quats[hand_crcs[i]] = q

        w_anim = {0: list(_IDENTITY)}
        for crc, pcrc, rest_m, relaxed_m, scaling, wb, _inv_wb in bones:
            if crc in up_deltas:
                w_anim[crc] = mat4_mul(wb, up_deltas[crc])
                continue
            if crc in fo_deltas:
                w_anim[crc] = mat4_mul(wb, fo_deltas[crc])
                continue
            if crc in hand_crcs:
                w_no_rot = mat4_mul(rest_m, w_anim[pcrc])
                q = hand_quats.get(crc)
                if q is not None:
                    hw = unity_qvv_to_fbx_local_matrix((0.0, 0.0, 0.0), q, (1.0, 1.0, 1.0))
                    hw[12], hw[13], hw[14] = w_no_rot[12], w_no_rot[13], w_no_rot[14]
                    w_anim[crc] = hw
                else:
                    w_anim[crc] = w_no_rot
                continue

            mask = mask_by_crc.get(crc, 0)
            if mask:
                tr = tracks[index[crc]]
                ut = tr["translation"] if (mask & 1) else (-rest_m[12], rest_m[13], rest_m[14])
                sc = tr["scale"] if (mask & 4) else scaling
                if mask & 2:
                    loc = unity_qvv_to_fbx_local_matrix(ut, tr["rotation"], sc)
                else:
                    loc = list(rest_m)
                    for row_i in range(3):
                        old_s = max(1e-8, math.hypot(rest_m[row_i * 4], rest_m[row_i * 4 + 1], rest_m[row_i * 4 + 2]))
                        ratio = float(sc[row_i]) / old_s
                        loc[row_i * 4] *= ratio
                        loc[row_i * 4 + 1] *= ratio
                        loc[row_i * 4 + 2] *= ratio
                    loc[12], loc[13], loc[14] = -float(ut[0]), float(ut[1]), float(ut[2])
            else:
                loc = relaxed_m
            w_anim[crc] = mat4_mul(loc, w_anim[pcrc])

        inv_map = {b[0]: b[6] for b in bones}
        palette = list(_IDENTITY) * max_slot
        for slot, crc in slot_bones:
            delta = mat4_mul(inv_map[crc], w_anim[crc])
            base_off = (slot - 1) * 16
            for k in range(16):
                palette[base_off + k] = round(delta[k], 5)
        samples.append(palette)

    return {"duration": duration, "frames": samples, "body": False}


def _anchor_spine(body, chest, pivot):
    """Keep RootQ but place the lower torso under the measured Spine2 pivot."""
    out = body.copy()
    for i, (actual, expected) in enumerate(zip(_point(body, pivot), _point(chest, pivot))):
        out[12+i] += expected - actual
    return out


def _sample(order, attrs, decoded, joints, binds=None, spine=None, *, seated=False, wrist_drop=(0., 0.)):
    root = zlib.crc32(b"Root/IK_Root")
    hands = [zlib.crc32(f"Root/IK_Root/IK_Hand_{s}_001".encode()) for s in _SIDES]
    if any((h, 1) not in attrs or order.count(h) != 1 for h in hands):
        return None
    frames = decoded["frames"]
    if len(frames) < 2 or any(len(f["tracks"]) != len(order) for f in frames):
        return None
    indices = [order.index(h) for h in hands]
    root_index = order.index(root) if root in order else None
    # Only root-relative hand targets with a stationary identity IK parent.
    samples = []
    index = {h: i for i, h in enumerate(order) if order.count(h) == 1}
    palms = [_crc(arm_paths(side)[2]) for side in _SIDES]
    if binds:
        chains = _finger_chains(index, attrs, binds)
        wrist_bases = [col_mat4_mul(_TO_VIEW, mat4_inv(binds[h])) for h in palms]
    feet = [(_crc(f"Root/IK_Foot_{s}_001"), _crc(f"Root/IK_Knee_{s}_001")) for s in _SIDES]
    can_step = binds and all(h in binds for leg in _LEGS for h in leg) and all(
        f in index and k in index and (f, 1) in attrs and (f, 2) in attrs and (k, 1) in attrs for f, k in feet)
    roots = decoded.get("bodyRoots") if can_step else None
    if roots:
        left, right = (mat4_inv(binds[leg[0]]) for leg in _LEGS)
        hips = [sign * (left[i] + right[i]) / 2 for sign, i in ((-1, 12), (1, 14), (-1, 13))]
    chest_pivot = None
    if seated and roots and spine and _crc(_SPINE) in binds:
        x, y, z = mat4_inv(binds[_crc(_SPINE)])[12:15]
        chest_pivot = [-x, z, -y]
    # Evenly cover the full loop including both seam samples.
    last = len(frames) - 1
    steps = min(last, max(1, round(last * 15 / decoded["sample_rate"])))
    for step in range(steps + 1):
        frame_index = round(step * last / steps)
        frame = frames[frame_index]
        body = _body_matrix(roots[frame_index], hips) if roots else None
        shoulders = _sample_track(spine, step / steps) if spine else body
        # Seated RootT includes the mass of both raised thighs. Treating it
        # as a hip translation lifts the lap through the stationary hands.
        if chest_pivot is not None:
            body = _anchor_spine(body, shoulders, chest_pivot)
        tracks = frame["tracks"]
        if root_index is not None:
            r = tracks[root_index]
            if (math.hypot(*r["translation"]) > 0.001 or abs(r["rotation"][3]) < 0.99999
                    or math.dist(r["scale"], (1, 1, 1)) > 0.001):
                return None
        palette = []
        wrists = []
        hand_poses = {}
        for i, (arm, idx) in enumerate(zip(joints, indices)):
            x, y, z = tracks[idx]["translation"]
            segments = _solve(arm, (-x, y - wrist_drop[i], z), shoulders)
            palette.extend(segments)
            if binds:
                forearm = segments[16:]
                if (hands[i], 2) in attrs:
                    palm = _wrist_matrix(binds[palms[i]], arm[-1], forearm, tracks[idx]["rotation"])
                else:
                    palm = forearm
                wrists.extend(palm)
                hand_poses[palms[i]] = col_mat4_mul(palm, wrist_bases[i])
        palette.extend(wrists)
        if binds:
            palette.extend(_fingers(chains, tracks, hand_poses))
            for leg, (foot, knee) in zip(_LEGS, feet):
                palette.extend(_stance(leg, tracks[index[foot]], tracks[index[knee]], binds, body)
                               if can_step else _IDENTITY * 3)
        if body is not None:
            palette.extend(round(v, 6) for v in body)
        samples.append(palette)
    duration = frames[-1]["time"]
    if duration <= 0:
        return None
    # Compare the source targets in metres. A nearly folded arm (whisper)
    # amplifies millimetres of wrist motion into a much larger change in the
    # translation column of the rotation about the elbow.
    goals = indices + ([index[f] for f, _ in feet] if can_step else [])
    if any(math.dist(frames[0]["tracks"][i]["translation"],
                     frames[-1]["tracks"][i]["translation"]) > 0.02 for i in goals):
        return None
    if roots and math.dist(roots[0][:3], roots[-1][:3]) > 0.02:
        return None
    return {"duration": duration, "frames": samples, "body": bool(roots)}


def _match_montage(npc, records, store):
    if not npc.get("ambient") or npc.get("missions") or npc.get("montageMask") != 0:
        return None
    rows = records.get(npc.get("defaultMontage"), ())
    if len(rows) != 1:
        return None
    relative, info = rows[0]
    family = relative.parts[0].casefold()
    name = info.get("name") or ""
    if (not re.match(rf"npc_(?:tpl_)?{re.escape(family)}_", npc.get("template") or "")
            or not name.casefold().endswith("_loop") or not info.get("duration", 0) > 0
            or len(store.rows_by_object_name("AnimationClip", name)) != 1):
        return None
    return {"source": relative.as_posix(), "clip": name, "seconds": info["duration"]}


def resolve_montages(layout, store, aboard, strings):
    """A CommonForm tag is usable only after a complete, bookended read."""
    tags = {n["defaultMontage"] for n in aboard if n.get("defaultMontage")}
    base = layout.json_dir / "NPC/MontageJson/MontageNew/Humanoid/CommonForm"
    if not tags or not base.is_dir():
        return {}
    records = {}
    dynamic = {}
    try:
        with montage_decoder(strings=strings) as decode:
            for path in sorted(base.rglob("*.json")):
                row = decode(path.read_bytes())
                if not row["wholeSchemaExact"] or not row["physicalEOF"]:
                    return {}
                if row["tag"] in tags:
                    relative = path.relative_to(base)
                    records.setdefault(row["tag"], []).append((relative, row["clipInfo"] or {}))
                    if (row.get("data") or {}).get("gpuMountPointDataPathHash"):
                        dynamic[relative.as_posix()] = row["data"]
    except (NpcMontageFramingError, OSError) as exc:
        print(f"build_map_npc3d: no verified CommonForm defaults ({exc})", file=sys.stderr)
        return {}
    for npc in aboard:
        match = _match_montage(npc, records, store)
        if match:
            npc["montage"] = match
    return dynamic


def resolve_dialog_montages(layout, store, strings, requests):
    """Resolve DialogTree montage tags to a character's own state loops.

    ``requests`` maps a named template (``npc_chr_NNNN_<name>``) to its unique
    tags. The DialogTree tag IDs and paths differ from the MontageNew records
    (``Humanoid/Girl/Pelica`` vs ``Humanoid/Particular/Girl/Pelica``), so the
    join is by the final tag segment inside the character's own folder, with
    ``Virtual`` tags in its ``virtual`` subfolder. It is conditional. Only a
    decoded, bookended record with a unique ``_loop`` clip is accepted;
    one-shot gestures have no clip and are skipped. Returns ``(template, tag)``
    mapped to the verified clip metadata.
    """
    base = layout.json_dir / "NPC/MontageJson/MontageNew"
    names = {}
    for template in requests:
        named = re.fullmatch(r"npc_chr_[0-9]+_(.+)", template)
        if named:
            names[template] = named[1].casefold()
    if not names or not base.is_dir():
        return {}
    folders = {}
    for path in base.rglob("*"):
        if path.is_dir() and path.parent.name.casefold() != "virtual" and path.name.casefold() in names.values():
            folders.setdefault(path.name.casefold(), []).append(path)
    result = {}
    try:
        with montage_decoder(strings=strings) as decode:
            for template, name in sorted(names.items()):
                dirs = folders.get(name) or []
                if len(dirs) != 1:
                    continue
                for tag in sorted(set(requests[template])):
                    segment = tag.rsplit("/", 1)[-1].casefold()
                    folder = dirs[0] / "virtual" if "/virtual" in tag.casefold() else dirs[0]
                    files = [p for p in folder.glob("*.json") if p.stem.casefold().endswith("_" + segment)]
                    if len(files) != 1:
                        continue
                    row = decode(files[0].read_bytes())
                    info = row.get("clipInfo") or {}
                    clip = info.get("name") or ""
                    if (not row["wholeSchemaExact"] or not row["physicalEOF"]
                            or not clip.casefold().endswith("_loop") or not info.get("duration", 0) > 0
                            or len(store.rows_by_object_name("AnimationClip", clip)) != 1):
                        continue
                    result[template, tag] = {"tag": tag, "clip": clip, "seconds": info["duration"],
                                             "source": files[0].relative_to(base).as_posix()}
    except (NpcMontageFramingError, OSError) as exc:
        print(f"build_map_npc3d: no verified dialogue montages ({exc})", file=sys.stderr)
        return {}
    return result


def _unique_behaviour(store, name):
    rows = store.rows_by_object_name("MonoBehaviour", name)
    if len(rows) == 1:
        doc = store.read_json("MonoBehaviour", rows[0].name) or {}
        if doc.get("m_Name") == name:
            return doc
    return {}


def _mount_frames(track, point, seconds, fps):
    """Baked GPU mount samples are frame-major in character root space."""
    points = track.get("mountPoints") or []
    offsets = track.get("preserveMeshOffsets") or []
    frames = track.get("frames") or []
    count = track.get("clipFrameCount", 0)
    if (points.count(point) != 1 or len(offsets) != len(points) or offsets[points.index(point)]
            or count < 2 or len(frames) != len(points) * count or fps <= 0
            or abs((count - 1) - seconds * fps) > 1.001):
        return []
    # The rigid mesh's authored -90 degree X correction is already applied
    # by the Z-up NPC vertex path. Only mirror the Unity mount into OBJ space.
    result = []
    for frame in frames[points.index(point)::len(points)]:
        pos = frame.get("position") or {}
        rot = (frame.get("rotation") or {}).get("value") or {}
        p = [pos.get(k) for k in "xyz"]
        q = [rot.get(k) for k in "xyzw"]
        if (not all(isinstance(x, (float, int)) and math.isfinite(x) for x in p + q)
                or abs(math.hypot(*q) - 1) > 1e-3):
            return []
        m = unity_quat_trs_col_matrix((-p[0], p[1], p[2]), (q[0], -q[1], -q[2], q[3]), (1, 1, 1))
        result.append([round(x, 6) for x in m])
    if math.dist(result[0][12:15], result[-1][12:15]) > 0.02:
        return []
    return result


def _rigid_mount(catalog, data):
    entities = data.get("dynamicEntities") or []
    if len(entities) != 1:
        return None
    entity = entities[0]
    if (entity.get("type") != 0 or entity.get("syncAnimatorWithOwner") or entity.get("effectPath")
            or entity.get("extraEffects") or entity.get("hideAccName")):
        return None
    prefab = Path(catalog.asset_path(entity.get("prefabPathHash")))
    track = Path(catalog.asset_path(data.get("gpuMountPointDataPathHash")))
    if not prefab.stem.startswith("P_npc_") or not track.stem.endswith("_MPData"):
        return None
    name = "data_npc_accessory_" + prefab.stem.removeprefix("P_npc_")
    doc = _unique_behaviour(catalog.store, name)
    if (doc.get("accPathHash") != entity["prefabPathHash"] or doc.get("accName") != name
            or doc.get("meshType") != 0 or (doc.get("attach") or {}).get("bUseRootOffset") != 0):
        return None
    guid = doc.get("accGuid") or {}
    words = [guid.get(f"val{i}") for i in range(4)]
    if (not all(isinstance(v, int) and 0 <= v <= 0xffffffff for v in words)
            or struct.pack("<4I", *words).hex().upper() != (entity.get("prefabGuid") or {}).get("rawHex")):
        return None
    # Admit only single rigid meshes using the same axis convention on every LOD.
    for lod in range(4):
        parts = (doc.get("meshAssets") or {}).get(f"partSubMeshsLOD{lod}") or []
        if len(parts) != 1 or not parts[0].get("hasOriginalTransform"):
            return None
        for field, keys, expected in (("Position", "xyz", (0, 0, 0)), ("Scale", "xyz", (1, 1, 1)),
                                      ("Rotation", "xyzw", (-math.sqrt(.5), 0, 0, math.sqrt(.5)))):
            values = parts[0].get("originalLocal" + field) or {}
            if not all(abs(values.get(k, math.inf) - v) < 1e-5 for k, v in zip(keys, expected)):
                return None
    mp = _unique_behaviour(catalog.store, track.stem)
    frames = _mount_frames(mp, entity.get("mountPoint"), data["clipInfo"]["duration"], data["frameRate"])
    if not frames:
        return None
    draws = catalog.accessory_draws(name)
    if {d[3] for d in draws} != set(range(4)):
        return None
    return {"prefab": prefab.stem, "track": track.stem, "point": entity["mountPoint"],
            "frames": frames, "draws": draws}


def publish_mounts(catalog, aboard, sources):
    """Select by montage, never template. Preview the steady loop only."""
    mounts = {}
    for source in sorted({n["montage"]["source"] for n in aboard if (n.get("montage") or {}).get("palette")}):
        if source in sources:
            mount = _rigid_mount(catalog, sources[source])
            if mount:
                mounts[source] = mount
    return mounts


def _bone_frames(catalog, family, data, path, bind):
    # Several mounts can target one bone. Exclude locked or offset variants,
    # and require the remaining tracks to agree in character root space.
    avatar = _unique_behaviour(catalog.store, "data_npc_avatartemplet_" + family)
    name = Path(catalog.asset_path(data.get("gpuMountPointDataPathHash"))).stem
    if not name.endswith("_MPData"):
        return None
    track = _unique_behaviour(catalog.store, name)
    selected = None
    for mount in avatar.get("mountconfigs") or ():
        if (mount.get("avatarBonePath") != path or mount.get("bLocalLockRotation") != 0
                or mount.get("bLockLocalPosition") != 0
                or any((mount.get(field) or {}).get(k) != 0
                       for field in ("attachOffset", "localRotationOffset") for k in "xyz")):
            continue
        frames = _mount_frames(track, mount["mountType"], data["clipInfo"]["duration"], data["frameRate"])
        if not frames:
            continue
        if selected and any(math.dist(a, b) > 1e-4 for a, b in zip(selected, frames)):
            return None
        selected = frames
    if not selected:
        return None
    # Frames already reflect both X axes. Undo the input reflection before
    # applying the exported Unity inverse bind to the upright OBJ coordinates.
    inverse_bind = col_mat4_mul(bind, _TO_BIND)
    for i in range(0, 16, 4):
        inverse_bind[i] *= -1
    return [[round(x, 6) for x in col_mat4_mul(frame, inverse_bind)] for frame in selected]


def publish_idle(layout, catalog, templates, aboard, mount_sources=None, dialog_poses=None):
    """Publish compact, shared palettes only for compatible rigs on this deck.

    ``dialog_poses`` maps a named template to holders with a ``clip``. They
    reuse the named rig's arm-only solve and receive a ``palette``.
    """
    # Some actors only ship a customized standing loop. Require the same
    # actor stem, and never substitute a seated, special or additive clip.
    available = {str(r.object_name).casefold()
                 for r in catalog.store.rows("AnimationClip", "A_actor_*_loop*")}
    candidates = {}
    meshes = catalog.meshes
    # Modular meshes use the same CRC paths as the named actor skeletons.
    common = {}
    for groups, _ in catalog.arm_rigs.values():
        common.update(groups)
    for i, (child, _, _) in enumerate(_DIGITS):
        common[child] = 7 + i
    common.update(_leg_groups())
    head_hash = _crc(_HEAD)
    # The neck and clavicles descend from Spine2. Keep the shoulder pivots
    # and the clothing above the chest on the same baked transform.
    chest = {_crc(_SPINE), _crc(_SPINE + "/Bip001_Neck")}
    chest.update(_crc(_SPINE + f"/Bip001_{side}_Clavicle") for side in _SIDES)
    track_cache = {}
    bindings = {}
    placements = {}
    for npc in aboard:
        if npc.get("template"):
            placements.setdefault(npc["template"], []).append(npc)
    for key in dialog_poses or ():
        placements.setdefault(key, [])
    for key in sorted(placements):
        tpl = templates.get(key)
        if not tpl:
            continue
        named = re.fullmatch(r"npc_chr_[0-9]+_(.+)", key)
        modular = re.match(r"npc_(?:tpl_)?(gentleman|lady|boy|girl)_", key)
        yup_rig = None
        if named and tpl.get("yUp") and key in catalog.arm_rigs:
            clip = next((f"a_actor_{named[1]}_{suffix}" for suffix in
                         ("dialog_state_idle_loop", "customized_state_idle_loop", "idle_loop")
                         if f"a_actor_{named[1]}_{suffix}" in available), None)
            if not clip:
                continue
            yup_rig = getattr(catalog, "fbx_rigs", {}).get(key)
            if yup_rig:
                groups, joints = yup_rig["groups"], {}
            else:
                groups, joints = catalog.arm_rigs[key]
        elif modular and not tpl.get("yUp"):
            clip = next((c for c in (
                f"a_actor_{modular[1]}npc_customized_state_idle_loop",
                f"a_actor_{modular[1]}_idle_loop",
            ) if c in available), f"a_actor_{modular[1]}npc_customized_state_idle_loop")
            groups, joints = common, {}
        else:
            continue
        parts = {}
        bind_by_hash = {}
        for idx, *_ in tpl["draws"]:
            rel = meshes[idx]["rel"]
            if idx not in bindings:
                path = (catalog.posed_dir if tpl.get("yUp") else catalog.mesh_dir) / Path(rel).name
                hashes, poses = [], []
                with path.open(encoding="utf-8") as stream:
                    for line in stream:
                        if line.startswith("#@bonehash "):
                            hashes.append(int(line.split()[1]))
                        elif line.startswith("#@bindpose unity "):
                            poses.append(list(map(float, line.split()[2:])))
                bindings[idx] = hashes, poses
            hashes, poses = bindings[idx]
            if not hashes or len(hashes) != len(poses):
                continue
            # Facial bones, ears and hair inherit the head as a rigid group.
            # Facial deformation and secondary hair physics remain unresolved.
            head_part = modular and re.match(r"S_npc_\w+?_(?:face|hair|iris|ear|beard|glass)_", Path(rel).name, re.I)
            ids = [43 if head_part or (modular and h == head_hash)
                   else 44 if modular and h in chest else groups.get(h, 0) for h in hashes]
            if not any(ids):
                continue
            parts[idx] = ids
            if not tpl.get("yUp"):
                for h, pose, group in zip(hashes, poses, ids):
                    if group and h not in joints and len(pose) == 16:
                        x, y, z = mat4_inv(pose)[12:15]
                        joints[h] = [-x, z, -y]
                        bind_by_hash[h] = pose
        if not parts:
            continue
        if yup_rig is not None:
            arms = yup_rig["arms"]
        else:
            try:
                arms = [[joints[zlib.crc32(p.encode())] for p in arm_paths(side)] for side in _SIDES]
            except KeyError:
                continue
        binds = bind_by_hash if modular else None
        for path, field in ((_HEAD, "headTracks"), (_SPINE, "spineTracks")):
            if not binds or _crc(path) not in binds or not mount_sources:
                continue
            bind = binds[_crc(path)]
            for npc in placements[key]:
                action = npc.get("montage")
                if not action or action["source"] not in mount_sources:
                    continue
                source = action["source"]
                cache_key = (source, path, tuple(round(x, 5) for x in bind))
                if cache_key not in track_cache:
                    track_cache[cache_key] = _bone_frames(catalog, modular[1], mount_sources[source], path, bind)
                if track_cache[cache_key]:
                    tpl.setdefault(field, {})[source] = track_cache[cache_key]
        if not binds and yup_rig is None:
            # Posed FBX meshes without a full FBX rig fall back to rigid forearm hands.
            parts = {idx: [{5: 2, 6: 4}.get(g, g) for g in ids] for idx, ids in parts.items()}
        candidates.setdefault(clip, []).append((tpl, arms, parts, binds, "idle", yup_rig, key))
        if named and not binds:
            for holder in (dialog_poses or {}).get(key, ()):
                candidates.setdefault(holder["clip"].casefold(), []).append(
                    (tpl, arms, parts, binds, dict(holder, armsOnly=True), yup_rig, key))
        if modular:
            for npc in placements[key]:
                choice = npc.get("montage")
                if choice:
                    action = choice["clip"].casefold()
                    candidates.setdefault(action, []).append((tpl, arms, parts, binds, choice, None, key))
    leg_joints = {h for leg in _LEGS for h in leg}
    palettes = {}
    for clip, order, attrs, decoded in iter_acl_transform_frames(layout, set(candidates), humanoid=True):
        rigs = {}
        for tpl, arms, parts, binds, role, yup_rig, tpl_key in candidates[clip]:
            arms_only = role != "idle" and role.get("armsOnly")
            if arms_only and abs(role["seconds"] - decoded["duration"]) > 1e-4:
                continue
            if role != "idle" and not arms_only and (not decoded.get("bodyRoots")
                                   or abs(role["seconds"] - decoded["duration"]) > 1e-4):
                continue
            signature = tuple(round(x, 4) for arm in arms for joint in arm for x in joint)
            if yup_rig is not None:
                signature += ("yup", tpl_key)
            spine = None if role == "idle" or arms_only else tpl.get("spineTracks", {}).get(role["source"])
            # Only share an arm solve when it used the same cached chest track.
            signature += (id(spine),)
            signature += tuple((h, tuple(round(x, 5) for x in bind)) for h, bind in sorted((binds or {}).items())
                               if 5 <= common.get(h, 0) <= 36 or h in leg_joints)
            seated = bool(spine and binds and re.search(r"_sit\d*_loop$", clip))
            if seated:
                # Different outfits on the same rig can have different lap heights.
                signature += (tuple(sorted(idx for idx in parts if any(
                    token in meshes[idx]["rel"].lower() for token in ("_body_", "_cloth_")))),)
            if signature not in rigs:
                try:
                    data = (_sample_yup(order, attrs, decoded, yup_rig)
                            if yup_rig is not None
                            else _sample(order, attrs, decoded, arms, binds, spine, seated=seated))
                except ValueError:
                    continue
                if not data:
                    continue
                if seated and data["body"]:
                    drop = lap_offsets(catalog.mesh_dir, meshes, parts, tpl["draws"], data["frames"])
                    if any(drop):
                        # Solve from the shoulder again, so the sleeve, wrist and
                        # fingers remain joined. Preserve the raw solve on failure.
                        try:
                            fitted = _sample(order, attrs, decoded, arms, binds, spine,
                                             seated=True, wrist_drop=drop)
                        except ValueError:
                            fitted = None
                        if fitted:
                            data = dict(fitted, previewWristDrop=drop)
                name = f"{clip}:{len(rigs)}"
                palettes[name] = data
                rigs[signature] = name
            if role != "idle" and not arms_only and not palettes[rigs[signature]]["body"]:
                continue
            if role == "idle":
                tpl["idle"] = rigs[signature]
            else:
                role["palette"] = rigs[signature]
                if arms_only:
                    role["target"]["palette"] = rigs[signature]
            for idx, ids in parts.items():
                meshes[idx]["armGroups"] = ids
    return palettes
