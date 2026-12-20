"""Minimal binary FBX reader for Unity Animator/Model hierarchies and skin clusters.

Reads binary FBX 7.x files stored in ``UnityObjectStore`` (``Animator`` class) to
recover exact ``Model -> Material`` bindings, ``Geometry`` vertex counts/bounds,
frame-0 ``AnimationCurve`` transforms, and ``Skin`` / ``Cluster`` deformer weights.
"""
from __future__ import annotations

import math
import struct
from typing import Any
import zlib

FBX_MAGIC = b"Kaydara FBX Binary  \x00"

IDENTITY_M16: tuple[float, ...] = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)


def mat4_mul(a: list[float] | tuple[float, ...], b: list[float] | tuple[float, ...]) -> list[float]:
    """Row-vector 4x4 matrix multiply ``a * b`` (matching FBX ``TransformLink`` and ``scene3d`` ``m``)."""
    out = [0.0] * 16
    for r in range(4):
        r4 = r * 4
        a0, a1, a2, a3 = a[r4], a[r4 + 1], a[r4 + 2], a[r4 + 3]
        for c in range(4):
            out[r4 + c] = a0 * b[c] + a1 * b[4 + c] + a2 * b[8 + c] + a3 * b[12 + c]
    return out


def mat4_inv(m: list[float] | tuple[float, ...]) -> list[float]:
    """Invert an affine/general 4x4 matrix via Gauss-Jordan elimination."""
    aug = [
        [float(m[r * 4 + c]) for c in range(4)] + [1.0 if r == c else 0.0 for c in range(4)]
        for r in range(4)
    ]
    for col in range(4):
        piv = max(range(col, 4), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            return list(IDENTITY_M16)
        if piv != col:
            aug[col], aug[piv] = aug[piv], aug[col]
        div = aug[col][col]
        for j in range(8):
            aug[col][j] /= div
        for r in range(4):
            if r != col and abs(aug[r][col]) > 0.0:
                fac = aug[r][col]
                for j in range(8):
                    aug[r][j] -= fac * aug[col][j]
    out: list[float] = []
    for r in range(4):
        out.extend(aug[r][4:8])
    return out


def fbx_local_matrix(
    translation: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotation_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scaling: tuple[float, float, float] = (1.0, 1.0, 1.0),
    pre_rotation_deg: tuple[float, float, float] | None = None,
) -> list[float]:
    """Build FBX row-vector local matrix ``S * R * PreR * T`` (XYZ Euler order)."""
    def _rot_xyz(deg: tuple[float, float, float]) -> list[float]:
        rx, ry, rz = math.radians(deg[0]), math.radians(deg[1]), math.radians(deg[2])
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        m_rx = [1.0, 0.0, 0.0, 0.0, 0.0, cx, sx, 0.0, 0.0, -sx, cx, 0.0, 0.0, 0.0, 0.0, 1.0]
        m_ry = [cy, 0.0, -sy, 0.0, 0.0, 1.0, 0.0, 0.0, sy, 0.0, cy, 0.0, 0.0, 0.0, 0.0, 1.0]
        m_rz = [cz, sz, 0.0, 0.0, -sz, cz, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
        return mat4_mul(mat4_mul(m_rx, m_ry), m_rz)

    sx, sy, sz = float(scaling[0]), float(scaling[1]), float(scaling[2])
    m = [sx, 0.0, 0.0, 0.0, 0.0, sy, 0.0, 0.0, 0.0, 0.0, sz, 0.0, 0.0, 0.0, 0.0, 1.0]
    m = mat4_mul(m, _rot_xyz(rotation_deg))
    if pre_rotation_deg and any(abs(v) > 1e-6 for v in pre_rotation_deg):
        m = mat4_mul(m, _rot_xyz(pre_rotation_deg))
    m[12] = float(translation[0])
    m[13] = float(translation[1])
    m[14] = float(translation[2])
    return m


def parse_fbx_nodes(data: bytes, skip_array_nodes: frozenset[str] = frozenset()) -> list[tuple[str, list[Any], list[Any]]]:
    """Parse binary FBX top-level nodes; optionally skip decompressing heavy array nodes."""
    if len(data) < 27 or not data.startswith(FBX_MAGIC):
        return []
    version = struct.unpack_from("<I", data, 23)[0]
    is64 = version >= 7500
    null_len = 25 if is64 else 13

    def read_prop(p: int, skip_arrays: bool) -> tuple[Any, int]:
        t = chr(data[p])
        p += 1
        if t == "Y":
            return struct.unpack_from("<h", data, p)[0], p + 2
        if t == "C":
            return bool(data[p]), p + 1
        if t == "I":
            return struct.unpack_from("<i", data, p)[0], p + 4
        if t == "F":
            return struct.unpack_from("<f", data, p)[0], p + 4
        if t == "D":
            return struct.unpack_from("<d", data, p)[0], p + 8
        if t == "L":
            return struct.unpack_from("<q", data, p)[0], p + 8
        if t in "fidlcb":
            arr_len, enc, comp_len = struct.unpack_from("<III", data, p)
            p += 12
            if skip_arrays:
                return None, p + comp_len
            raw = data[p : p + comp_len]
            p += comp_len
            if enc == 1:
                raw = zlib.decompress(raw)
            if t == "b":
                return raw, p
            fmt = {"f": "f", "i": "i", "d": "d", "l": "q", "c": "B"}[t]
            return list(struct.unpack(f"<{arr_len}{fmt}", raw)), p
        if t in "SR":
            slen = struct.unpack_from("<I", data, p)[0]
            p += 4
            b = data[p : p + slen]
            p += slen
            return (b.decode("utf-8", "replace") if t == "S" else b), p
        raise ValueError(f"Unsupported FBX property type {t!r}")

    def read_node(p: int) -> tuple[tuple[str, list[Any], list[Any]] | None, int]:
        if is64:
            end_off, num_props, prop_len = struct.unpack_from("<QQQ", data, p)
            name_len = data[p + 24]
            p += 25
        else:
            end_off, num_props, prop_len = struct.unpack_from("<III", data, p)
            name_len = data[p + 12]
            p += 13
        if end_off == 0:
            return None, p
        name = data[p : p + name_len].decode("utf-8", "replace")
        p += name_len
        props_end = p + prop_len
        skip_arr = name in skip_array_nodes
        props: list[Any] = []
        for _ in range(num_props):
            val, p = read_prop(p, skip_arr)
            props.append(val)
        p = props_end
        children: list[Any] = []
        while p < end_off - null_len:
            ch, p = read_node(p)
            if ch is None:
                break
            children.append(ch)
        return (name, props, children), end_off

    pos = 27
    nodes: list[tuple[str, list[Any], list[Any]]] = []
    limit = len(data) - null_len
    while pos < limit:
        n, pos = read_node(pos)
        if n is None:
            break
        nodes.append(n)
    return nodes


_SKIP_UV_NORMAL_ARRAYS = frozenset({
    "Normals",
    "NormalsW",
    "UV",
    "UVIndex",
    "Tangents",
    "Binormals",
    "Colors",
    "ColorIndex",
    "PolygonVertexIndex",
    "Edges",
    "KeyTime",
    "KeyAttrFlags",
    "KeyAttrDataFloat",
    "KeyAttrRefCount",
})


def extract_fbx_mesh_bindings(data: bytes) -> list[dict[str, Any]]:
    """Extract mesh ``Model`` nodes with connected ``Material`` names and ``Geometry`` bounds."""
    nodes = parse_fbx_nodes(data, skip_array_nodes=_SKIP_UV_NORMAL_ARRAYS)
    objs = next((n for n in nodes if n[0] == "Objects"), None)
    conns = next((n for n in nodes if n[0] == "Connections"), None)
    if objs is None or conns is None:
        return []

    models: dict[int, dict[str, Any]] = {}
    materials: dict[int, str] = {}
    geos: dict[int, dict[str, Any]] = {}

    for ntype, nprops, nchildren in objs[2]:
        if not nprops:
            continue
        nid = int(nprops[0])
        nname = nprops[1].split("\x00", 1)[0] if len(nprops) > 1 and isinstance(nprops[1], str) else str(nid)
        nsub = str(nprops[2]) if len(nprops) > 2 else ""
        if ntype == "Model":
            t = (0.0, 0.0, 0.0)
            r = (0.0, 0.0, 0.0)
            s = (1.0, 1.0, 1.0)
            for ch in nchildren:
                if ch[0] == "Properties70":
                    for p in ch[2]:
                        if p[1] and len(p[1]) >= 7:
                            pname = p[1][0]
                            if pname == "Lcl Translation":
                                t = (float(p[1][4]), float(p[1][5]), float(p[1][6]))
                            elif pname == "Lcl Rotation":
                                r = (float(p[1][4]), float(p[1][5]), float(p[1][6]))
                            elif pname == "Lcl Scaling":
                                s = (float(p[1][4]), float(p[1][5]), float(p[1][6]))
            models[nid] = {
                "id": nid,
                "name": nname,
                "subType": nsub,
                "translation": t,
                "rotation": r,
                "scaling": s,
            }
        elif ntype == "Material":
            materials[nid] = nname
        elif ntype == "Geometry":
            verts: list[float] | None = None
            for ch in nchildren:
                if ch[0] == "Vertices" and ch[1] and isinstance(ch[1][0], list):
                    verts = ch[1][0]
                    break
            vcnt = (len(verts) // 3) if verts else 0
            bounds = None
            if vcnt > 0 and verts is not None:
                xs, ys, zs = verts[0::3], verts[1::3], verts[2::3]
                bounds = (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))
            geos[nid] = {"name": nname, "vertexCount": vcnt, "bounds": bounds}

    parent_model: dict[int, int] = {}
    model_mats: dict[int, list[str]] = {}
    model_geo: dict[int, dict[str, Any]] = {}

    for c in conns[2]:
        if len(c[1]) < 3:
            continue
        src, dst = int(c[1][1]), int(c[1][2])
        if src in models and dst in models:
            parent_model[src] = dst
        elif src in materials and dst in models:
            model_mats.setdefault(dst, []).append(materials[src])
        elif src in geos and dst in models:
            model_geo[dst] = geos[src]

    out: list[dict[str, Any]] = []
    for mid, minfo in models.items():
        if minfo["subType"] != "Mesh":
            continue
        has_limb_parent = False
        cur = parent_model.get(mid)
        guard = 0
        while cur in models and guard < 64:
            if models[cur]["subType"] == "LimbNode":
                has_limb_parent = True
                break
            cur = parent_model.get(cur)
            guard += 1
        geo_info = model_geo.get(mid) or {}
        out.append({
            "name": minfo["name"],
            "materials": model_mats.get(mid, []),
            "vertexCount": int(geo_info.get("vertexCount") or 0),
            "bounds": geo_info.get("bounds"),
            "hasLimbParent": has_limb_parent,
            "translation": minfo["translation"],
            "rotation": minfo["rotation"],
            "scaling": minfo["scaling"],
        })
    return out


_SKIP_GEOMETRY_MATERIAL_ARRAYS = _SKIP_UV_NORMAL_ARRAYS | frozenset({
    "Vertices",
    "Weights",
    "Indexes",
    "Matrix",
    "Transform",
    "TransformLink",
})


def extract_fbx_geometry_materials(data: bytes) -> list[dict[str, Any]]:
    """Each mesh ``Geometry`` with the Materials its ``Model`` connects, in slot order.

    FBX ``LayerElementMaterial`` indices address the Materials connected to the
    owning Model in connection order, so ``materials[i]`` shades the polygons
    whose index is ``i``. ``polygons`` counts them per slot when the layer maps
    by polygon (``None`` for ``AllSame`` or a missing layer); callers compare it
    with another export of the same mesh before trusting slot order there.
    Evidence tier: ``direct`` for the stored FBX's own Geometry -> Model ->
    Material connections; names only, the Material objects are not identified.
    """
    nodes = parse_fbx_nodes(data, skip_array_nodes=_SKIP_GEOMETRY_MATERIAL_ARRAYS)
    objs = next((n for n in nodes if n[0] == "Objects"), None)
    conns = next((n for n in nodes if n[0] == "Connections"), None)
    if objs is None or conns is None:
        return []
    kinds: dict[int, str] = {}
    names: dict[int, str] = {}
    slot_counts: dict[int, list[int] | None] = {}
    for ntype, nprops, nchildren in objs[2]:
        if not nprops:
            continue
        nid = int(nprops[0])
        kinds[nid] = ntype
        names[nid] = nprops[1].split("\x00", 1)[0] if len(nprops) > 1 and isinstance(nprops[1], str) else ""
        if ntype != "Geometry":
            continue
        counts = None
        layer = next((ch for ch in nchildren if ch[0] == "LayerElementMaterial"), None)
        if layer is not None:
            mapping = next((ch[1][0] for ch in layer[2] if ch[0] == "MappingInformationType" and ch[1]), "")
            indices = next((ch[1][0] for ch in layer[2] if ch[0] == "Materials" and ch[1]), None)
            if mapping == "ByPolygon" and isinstance(indices, list) and indices and min(indices) >= 0:
                counts = [0] * (max(indices) + 1)
                for index in indices:
                    counts[index] += 1
        slot_counts[nid] = counts
    geometry_of: dict[int, int] = {}
    materials_of: dict[int, list[str]] = {}
    for c in conns[2]:
        if len(c[1]) < 3:
            continue
        src, dst = int(c[1][1]), int(c[1][2])
        if kinds.get(dst) != "Model":
            continue
        if kinds.get(src) == "Geometry":
            geometry_of[dst] = src
        elif kinds.get(src) == "Material":
            materials_of.setdefault(dst, []).append(names[src])
    return [
        {"name": names[geo], "materials": materials_of.get(model, []), "polygons": slot_counts.get(geo)}
        for model, geo in geometry_of.items()
    ]


def unity_qvv_to_fbx_local_matrix(
    translation: list[float] | tuple[float, float, float],
    quat_xyzw: list[float] | tuple[float, float, float, float],
    scaling: list[float] | tuple[float, float, float],
) -> list[float]:
    """Convert Unity ``Transform`` local ``(pos, quat_xyzw, scale)`` into FBX row-vector local matrix."""
    tx, ty, tz = -float(translation[0]), float(translation[1]), float(translation[2])
    qx, qy, qz, qw = float(quat_xyzw[0]), -float(quat_xyzw[1]), -float(quat_xyzw[2]), float(quat_xyzw[3])
    sx, sy, sz = float(scaling[0]), float(scaling[1]), float(scaling[2])
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    r00 = 1.0 - 2.0 * (yy + zz)
    r01 = 2.0 * (xy + wz)
    r02 = 2.0 * (xz - wy)
    r10 = 2.0 * (xy - wz)
    r11 = 1.0 - 2.0 * (xx + zz)
    r12 = 2.0 * (yz + wx)
    r20 = 2.0 * (xz + wy)
    r21 = 2.0 * (yz - wx)
    r22 = 1.0 - 2.0 * (xx + yy)
    return [
        sx * r00, sx * r01, sx * r02, 0.0,
        sy * r10, sy * r11, sy * r12, 0.0,
        sz * r20, sz * r21, sz * r22, 0.0,
        tx, ty, tz, 1.0,
    ]


def extract_fbx_posed_scene(
    data: bytes,
    use_anim_frame0: bool = True,
    acl_pose_by_crc: dict[int, dict[str, Any]] | None = None,
    bone_local_rot_deg: dict[str, tuple[float, float, float]] | None = None,
) -> dict[str, Any]:
    """Evaluate FBX ``Model`` world matrices (at frame 0 or with Unity ACL QVV overrides) and ``Skin`` clusters."""
    nodes = parse_fbx_nodes(data, skip_array_nodes=_SKIP_UV_NORMAL_ARRAYS)
    objs = next((n for n in nodes if n[0] == "Objects"), None)
    conns = next((n for n in nodes if n[0] == "Connections"), None)
    if objs is None or conns is None:
        return {"models": {}, "meshes": []}

    models: dict[int, dict[str, Any]] = {}
    materials: dict[int, str] = {}
    geos: dict[int, dict[str, Any]] = {}
    skins: dict[int, list[int]] = {}
    clusters: dict[int, dict[str, Any]] = {}
    curve_nodes: dict[int, dict[str, float]] = {}
    curves_v0: dict[int, float] = {}

    for ntype, nprops, nchildren in objs[2]:
        if not nprops:
            continue
        nid = int(nprops[0])
        nname = nprops[1].split("\x00", 1)[0] if len(nprops) > 1 and isinstance(nprops[1], str) else str(nid)
        nsub = str(nprops[2]) if len(nprops) > 2 else ""
        if ntype == "Model":
            t = [0.0, 0.0, 0.0]
            r = [0.0, 0.0, 0.0]
            pre_r = [0.0, 0.0, 0.0]
            s = [1.0, 1.0, 1.0]
            for ch in nchildren:
                if ch[0] == "Properties70":
                    for p in ch[2]:
                        if p[1] and len(p[1]) >= 7:
                            pname = p[1][0]
                            if pname == "Lcl Translation":
                                t = [float(p[1][4]), float(p[1][5]), float(p[1][6])]
                            elif pname == "Lcl Rotation":
                                r = [float(p[1][4]), float(p[1][5]), float(p[1][6])]
                            elif pname == "PreRotation":
                                pre_r = [float(p[1][4]), float(p[1][5]), float(p[1][6])]
                            elif pname == "Lcl Scaling":
                                s = [float(p[1][4]), float(p[1][5]), float(p[1][6])]
            models[nid] = {
                "id": nid,
                "name": nname,
                "subType": nsub,
                "translation": t,
                "rotation": r,
                "preRotation": pre_r,
                "scaling": s,
            }
        elif ntype == "Material":
            materials[nid] = nname
        elif ntype == "Geometry":
            verts: list[float] | None = None
            for ch in nchildren:
                if ch[0] == "Vertices" and ch[1] and isinstance(ch[1][0], list):
                    verts = ch[1][0]
                    break
            geos[nid] = {"id": nid, "name": nname, "vertexCount": (len(verts) // 3) if verts else 0}
        elif ntype == "Deformer":
            if nsub == "Skin":
                skins[nid] = []
            elif nsub == "Cluster":
                cinfo: dict[str, Any] = {"id": nid, "name": nname, "indexes": [], "weights": [], "transform": list(IDENTITY_M16), "transformLink": list(IDENTITY_M16), "boneId": None}
                for ch in nchildren:
                    if ch[0] == "Indexes" and ch[1] and isinstance(ch[1][0], list):
                        cinfo["indexes"] = ch[1][0]
                    elif ch[0] == "Weights" and ch[1] and isinstance(ch[1][0], list):
                        cinfo["weights"] = ch[1][0]
                    elif ch[0] == "Transform" and ch[1] and isinstance(ch[1][0], list) and len(ch[1][0]) == 16:
                        cinfo["transform"] = [float(v) for v in ch[1][0]]
                    elif ch[0] == "TransformLink" and ch[1] and isinstance(ch[1][0], list) and len(ch[1][0]) == 16:
                        cinfo["transformLink"] = [float(v) for v in ch[1][0]]
                clusters[nid] = cinfo
        elif ntype == "AnimationCurveNode":
            defaults: dict[str, float] = {}
            for ch in nchildren:
                if ch[0] == "Properties70":
                    for p in ch[2]:
                        if p[1] and len(p[1]) >= 5 and isinstance(p[1][4], (int, float)):
                            defaults[str(p[1][0])] = float(p[1][4])
            curve_nodes[nid] = defaults
        elif ntype == "AnimationCurve":
            for ch in nchildren:
                if ch[0] == "KeyValueFloat" and ch[1] and isinstance(ch[1][0], list) and ch[1][0]:
                    fv = float(ch[1][0][0])
                    if math.isfinite(fv):
                        curves_v0[nid] = fv
                    break

    parent_model: dict[int, int] = {}
    model_mats: dict[int, list[str]] = {}
    model_geo: dict[int, int] = {}
    geo_skin: dict[int, int] = {}
    cnode_to_model: list[tuple[int, int, str]] = []

    for c in conns[2]:
        if len(c[1]) < 3:
            continue
        ctype = str(c[1][0])
        src, dst = int(c[1][1]), int(c[1][2])
        prop = str(c[1][3]) if len(c[1]) > 3 else ""
        if src in models and dst in models:
            parent_model[src] = dst
        elif src in materials and dst in models:
            model_mats.setdefault(dst, []).append(materials[src])
        elif src in geos and dst in models:
            model_geo[dst] = src
        elif src in skins and dst in geos:
            geo_skin[dst] = src
        elif src in clusters and dst in skins:
            skins[dst].append(src)
        elif src in models and dst in clusters:
            clusters[dst]["boneId"] = src
        elif ctype == "OP" and src in curves_v0 and dst in curve_nodes:
            curve_nodes[dst][prop] = curves_v0[src]
        elif ctype == "OP" and src in curve_nodes and dst in models:
            cnode_to_model.append((src, dst, prop))

    if use_anim_frame0:
        for cn_id, m_id, prop in cnode_to_model:
            vals = curve_nodes[cn_id]
            minfo = models[m_id]
            if prop == "Lcl Translation":
                for idx, k in enumerate(("d|X", "d|Y", "d|Z")):
                    if k in vals:
                        minfo["translation"][idx] = vals[k]
            elif prop == "Lcl Rotation":
                for idx, k in enumerate(("d|X", "d|Y", "d|Z")):
                    if k in vals:
                        minfo["rotation"][idx] = vals[k]
            elif prop == "Lcl Scaling":
                for idx, k in enumerate(("d|X", "d|Y", "d|Z")):
                    if k in vals:
                        minfo["scaling"][idx] = vals[k]

    world_cache: dict[int, list[float]] = {}
    acl_local_override: dict[int, list[float]] = {}
    matched_bone_count = 0
    if acl_pose_by_crc:
        _identity_row = [
            1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0,
        ]
        for mid in models:
            chain_ids: list[int] = []
            chain_names: list[str] = []
            cur_m: int | None = mid
            guard = 0
            while cur_m is not None and cur_m in models and guard < 64:
                chain_ids.append(cur_m)
                chain_names.append(models[cur_m]["name"])
                cur_m = parent_model.get(cur_m)
                guard += 1
            chain_ids.reverse()
            chain_names.reverse()
            if "Root" not in chain_names:
                continue
            r_idx = chain_names.index("Root")
            for anc_id in chain_ids[: r_idx + 1]:
                acl_local_override.setdefault(anc_id, list(_identity_row))
            rel_p = "/".join(chain_names[r_idx:])
            if rel_p == "Root":
                continue
            crc = zlib.crc32(rel_p.encode("utf-8")) & 0xFFFFFFFF
            ov = acl_pose_by_crc.get(crc)
            if not ov:
                continue
            mask = int(ov.get("mask") or 0)
            if not mask:
                continue
            matched_bone_count += 1
            minfo = models[mid]
            rest_m = fbx_local_matrix(
                tuple(minfo["translation"]),  # type: ignore[arg-type]
                tuple(minfo["rotation"]),     # type: ignore[arg-type]
                tuple(minfo["scaling"]),      # type: ignore[arg-type]
                tuple(minfo["preRotation"]),  # type: ignore[arg-type]
            )
            # Start from rest TRS in FBX space and replace animated channels from Unity ACL QVV
            t_fbx = [rest_m[12], rest_m[13], rest_m[14]]
            if mask & 1 and isinstance(ov.get("t"), list) and len(ov["t"]) == 3:
                ut = ov["t"]
                t_fbx = [-float(ut[0]), float(ut[1]), float(ut[2])]
            s_fbx = list(minfo["scaling"])
            if mask & 4 and isinstance(ov.get("s"), list) and len(ov["s"]) == 3:
                s_fbx = [float(ov["s"][0]), float(ov["s"][1]), float(ov["s"][2])]
            if mask & 2 and isinstance(ov.get("q"), list) and len(ov["q"]) == 4:
                acl_local_override[mid] = unity_qvv_to_fbx_local_matrix(
                    (-t_fbx[0], t_fbx[1], t_fbx[2]),
                    ov["q"],
                    s_fbx,
                )
            else:
                # Keep rest rotation basis, update translation/scale
                m_up = list(rest_m)
                for row_i in range(3):
                    old_s = max(1e-8, math.hypot(rest_m[row_i * 4], rest_m[row_i * 4 + 1], rest_m[row_i * 4 + 2]))
                    ratio = s_fbx[row_i] / old_s
                    m_up[row_i * 4] *= ratio
                    m_up[row_i * 4 + 1] *= ratio
                    m_up[row_i * 4 + 2] *= ratio
                m_up[12], m_up[13], m_up[14] = t_fbx[0], t_fbx[1], t_fbx[2]
                acl_local_override[mid] = m_up

    if bone_local_rot_deg:
        for mid, minfo in models.items():
            rot_deg = bone_local_rot_deg.get(str(minfo.get("name") or ""))
            if not rot_deg:
                continue
            base_loc = acl_local_override.get(mid)
            if base_loc is None:
                base_loc = fbx_local_matrix(
                    tuple(minfo["translation"]),  # type: ignore[arg-type]
                    tuple(minfo["rotation"]),     # type: ignore[arg-type]
                    tuple(minfo["scaling"]),      # type: ignore[arg-type]
                    tuple(minfo["preRotation"]),  # type: ignore[arg-type]
                )
            delta_m = fbx_local_matrix((0.0, 0.0, 0.0), rot_deg, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
            acl_local_override[mid] = mat4_mul(delta_m, base_loc)
            matched_bone_count += 1

    def get_world_matrix(mid: int, depth: int = 0) -> list[float]:
        if mid in world_cache:
            return world_cache[mid]
        if mid in acl_local_override:
            loc = acl_local_override[mid]
        else:
            minfo = models[mid]
            loc = fbx_local_matrix(
                tuple(minfo["translation"]),  # type: ignore[arg-type]
                tuple(minfo["rotation"]),     # type: ignore[arg-type]
                tuple(minfo["scaling"]),      # type: ignore[arg-type]
                tuple(minfo["preRotation"]),  # type: ignore[arg-type]
            )
        pid = parent_model.get(mid)
        if pid in models and depth < 64:
            w = mat4_mul(loc, get_world_matrix(pid, depth + 1))
        else:
            w = loc
        world_cache[mid] = w
        return w

    for mid in models:
        get_world_matrix(mid)

    meshes_out: list[dict[str, Any]] = []
    for mid, minfo in models.items():
        if minfo["subType"] != "Mesh":
            continue
        gid = model_geo.get(mid)
        if gid is None:
            continue
        ginfo = geos[gid]
        sid = geo_skin.get(gid)
        skin_clusters: list[dict[str, Any]] = []
        if sid is not None:
            for cid in skins.get(sid, ()):
                cl = clusters[cid]
                bid = cl.get("boneId")
                if bid in models and cl["indexes"]:
                    skin_clusters.append({
                        "boneName": models[bid]["name"],
                        "boneWorld": world_cache[bid],
                        "transform": cl["transform"],
                        "transformLink": cl["transformLink"],
                        "indexes": cl["indexes"],
                        "weights": cl["weights"],
                    })
        meshes_out.append({
            "modelId": mid,
            "name": minfo["name"],
            "geoName": ginfo["name"],
            "vertexCount": ginfo["vertexCount"],
            "materials": model_mats.get(mid, []),
            "worldMatrix": world_cache[mid],
            "skinClusters": skin_clusters,
        })

    return {
        "models": models,
        "worldMatrices": world_cache,
        "parentModel": parent_model,
        "meshes": meshes_out,
        "matchedBoneCount": matched_bone_count,
    }


def deform_obj_with_skin_clusters(
    src_obj: "Any",
    dst_obj: "Any",
    mesh_world: list[float],
    skin_clusters: list[dict[str, Any]],
    *,
    to_root_space: bool = False,
    expected_vertex_count: int | None = None,
) -> tuple[float, float, float, float, float, float] | None:
    """Apply FBX linear-blend skinning to ``v`` and ``vn`` in ``src_obj``.

    When ``to_root_space=True``, outputs directly in FBX Root Y-up space
    (``Transform_k * M_bone_k``); otherwise transforms back into ``mesh_world``
    local space (``Transform_k * M_bone_k * inv(M_mesh)``).
    """
    from pathlib import Path

    src_p = Path(src_obj)
    dst_p = Path(dst_obj)
    try:
        lines = src_p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    v_line_idxs: list[int] = []
    verts: list[tuple[float, float, float]] = []
    vn_line_idxs: list[int] = []
    norms: list[tuple[float, float, float]] = []
    tan_line_idxs: list[int] = []
    tans: list[tuple[float, float, float, str]] = []
    vn_to_v: dict[int, int] = {}
    for li, line in enumerate(lines):
        if line.startswith("v "):
            parts = line.split()
            if len(parts) >= 4:
                v_line_idxs.append(li)
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif line.startswith("vn "):
            parts = line.split()
            if len(parts) >= 4:
                vn_line_idxs.append(li)
                norms.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif line.startswith("#@tangent "):
            parts = line.split()
            if len(parts) >= 5:
                tan_line_idxs.append(li)
                tans.append((float(parts[1]), float(parts[2]), float(parts[3]), parts[4]))
        elif line.startswith("f "):
            for tok in line.split()[1:]:
                segs = tok.split("/")
                if len(segs) >= 3 and segs[0] and segs[2]:
                    vi = int(segs[0])
                    ni = int(segs[2])
                    if vi > 0 and ni > 0 and (ni - 1) not in vn_to_v:
                        vn_to_v[ni - 1] = vi - 1
    n_verts = len(verts)
    if n_verts == 0:
        return None
    if expected_vertex_count is not None and expected_vertex_count > 0 and n_verts != expected_vertex_count:
        return None

    inv_mesh = None if to_root_space else mat4_inv(mesh_world)
    acc_m = [[0.0] * 12 for _ in range(n_verts)]
    w_sum = [0.0] * n_verts
    # row-vector skin matrix: [vx, vy, vz, 1] * M_deform -> store (m0,m4,m8,m12, m1,m5,m9,m13, m2,m6,m10,m14)
    for cl in skin_clusters:
        base_m = mat4_mul(cl["transform"], cl["boneWorld"])
        m_def = base_m if inv_mesh is None else mat4_mul(base_m, inv_mesh)
        d0, d4, d8, d12 = m_def[0], m_def[4], m_def[8], m_def[12]
        d1, d5, d9, d13 = m_def[1], m_def[5], m_def[9], m_def[13]
        d2, d6, d10, d14 = m_def[2], m_def[6], m_def[10], m_def[14]
        for vi, wt in zip(cl["indexes"], cl["weights"]):
            if 0 <= vi < n_verts and wt > 0.0:
                row = acc_m[vi]
                row[0] += wt * d0; row[1] += wt * d4; row[2] += wt * d8; row[3] += wt * d12
                row[4] += wt * d1; row[5] += wt * d5; row[6] += wt * d9; row[7] += wt * d13
                row[8] += wt * d2; row[9] += wt * d6; row[10] += wt * d10; row[11] += wt * d14
                w_sum[vi] += wt

    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    for vi, li in enumerate(v_line_idxs):
        vx_o, vy_o, vz_o = verts[vi]
        ws = w_sum[vi]
        if ws > 1e-6:
            inv_w = 1.0 / ws
            r = acc_m[vi]
            nx = (vx_o * r[0] + vy_o * r[1] + vz_o * r[2] + r[3]) * inv_w
            ny = (vx_o * r[4] + vy_o * r[5] + vz_o * r[6] + r[7]) * inv_w
            nz = (vx_o * r[8] + vy_o * r[9] + vz_o * r[10] + r[11]) * inv_w
            lines[li] = f"v {nx:.5f} {ny:.5f} {nz:.5f}"
        else:
            nx, ny, nz = vx_o, vy_o, vz_o
        if nx < min_x: min_x = nx
        if nx > max_x: max_x = nx
        if ny < min_y: min_y = ny
        if ny > max_y: max_y = ny
        if nz < min_z: min_z = nz
        if nz > max_z: max_z = nz

    for ni, li in enumerate(vn_line_idxs):
        vi = vn_to_v.get(ni, ni if ni < n_verts else -1)
        if 0 <= vi < n_verts and w_sum[vi] > 1e-6:
            ox, oy, oz = norms[ni]
            r = acc_m[vi]
            rx = ox * r[0] + oy * r[1] + oz * r[2]
            ry = ox * r[4] + oy * r[5] + oz * r[6]
            rz = ox * r[8] + oy * r[9] + oz * r[10]
            ln = math.sqrt(rx * rx + ry * ry + rz * rz)
            if ln > 1e-8:
                rx /= ln; ry /= ln; rz /= ln
                lines[li] = f"vn {rx:.5f} {ry:.5f} {rz:.5f}"

    if len(tans) == n_verts:
        for vi, li in enumerate(tan_line_idxs):
            if w_sum[vi] > 1e-6:
                tx, ty, tz, tw_s = tans[vi]
                r = acc_m[vi]
                rx = tx * r[0] + ty * r[1] + tz * r[2]
                ry = tx * r[4] + ty * r[5] + tz * r[6]
                rz = tx * r[8] + ty * r[9] + tz * r[10]
                ln = math.sqrt(rx * rx + ry * ry + rz * rz)
                if ln > 1e-8:
                    rx /= ln; ry /= ln; rz /= ln
                    lines[li] = f"#@tangent {rx:.6f} {ry:.6f} {rz:.6f} {tw_s}"

    dst_p.parent.mkdir(parents=True, exist_ok=True)
    dst_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return (min_x, max_x, min_y, max_y, min_z, max_z)
