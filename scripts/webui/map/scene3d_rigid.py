"""Small rigid channels of exported ship fixtures, in OBJ mesh space."""
from __future__ import annotations

import math
import re
import zlib
from collections.abc import Iterator
from pathlib import Path

from scripts.game_data.fbx_binary import extract_fbx_posed_scene, parse_fbx_nodes


def _curves(text: str, path: str, fields=(("m_RotationCurves", "xyzw"), ("m_PositionCurves", "xyz"))
            ) -> Iterator[list[tuple[float, ...]]]:
    """Read the exporter's uncompressed rotation and position curves only."""
    token = f"path_{zlib.crc32(path.encode())}"
    for field, axes in fields:
        section = text.partition(f"  {field}:")[2].partition("\n  m_")[0]
        for block in section.split("  - curve:")[1:]:
            body, _, suffix = block.partition("path: ")
            if not suffix or suffix.splitlines()[0].strip() != token:
                continue
            keys = []
            for t, row in re.findall(r"time: ([^\n]+)\n +value: \{([^}]+)\}", body):
                components = re.findall(r"([xyzw]): ([-+\d.Ee]+)", row)
                if "".join(k for k, _ in components) != axes:
                    break
                key = (float(t), *(float(v) for _, v in components))
                if not all(map(math.isfinite, key)) or (keys and keys[-1][0] >= key[0]):
                    break
                keys.append(key)
            else:
                if keys:
                    yield keys


def portal_spin(store) -> float | None:
    """Local Z radians/s for the active visit portal's co-axial sign bands."""
    clips = store.rows("AnimationClip", "A_fx_interactive_baseportal_startloop_2503_p*.anim")
    if len(clips) != 1:
        return None
    text = store.read_bytes("AnimationClip", clips[0].name).decode("utf-8").replace("\r\n", "\n")
    return _linear_z_spin(text, "internal/huan_01")


def satellite_spin(store) -> float | None:
    """The exterior array turns at the Root pivot, not its bounds centre."""
    name = "anm_com_satellite+1_001_01"
    clips = store.rows_by_object_name("AnimationClip", "A_" + name)
    models = store.rows_by_object_name("Animator", "P_" + name)
    if len(clips) != 1 or len(models) != 1:
        return None
    scene = extract_fbx_posed_scene(store.read_bytes("Animator", models[0].name), False)
    parents = scene["parentModel"]
    nodes = scene["models"]
    roots = [i for i, n in nodes.items() if n["name"] == "Root"
             and nodes.get(parents.get(i), {}).get("name") == "P_" + name]
    if len(roots) != 1:
        return None
    leaves = [i for i, n in nodes.items() if n["name"] == "S_" + name + "_lod0" and parents.get(i) == roots[0]]
    if len(leaves) != 1 or any(abs(x - float(j % 5 == 0)) > 1e-5
                              for i in (roots[0], leaves[0]) for j, x in enumerate(scene["worldMatrices"][i])):
        return None
    text = store.read_bytes("AnimationClip", clips[0].name).decode("utf-8").replace("\r\n", "\n")
    if "m_LoopTime: 1" not in text:
        return None
    return _linear_z_spin(text, "Root")


def _linear_z_spin(text, path):
    curves = list(_curves(text, path, (("m_EulerCurves", "xyz"),)))
    if len(curves) != 1 or len(curves[0]) != 2:
        return None
    (start, x, y, z), (end, x1, y1, z1) = curves[0]
    if start or end <= 0 or (x, y) != (x1, y1) or not math.isclose(abs(z1 - z), 360, abs_tol=0.001):
        return None
    # Only linear whole turns can be represented as a constant rate. The
    # mirrored mesh reverses Unity local Z rotation.
    rate = (z1 - z) / end
    section = text.partition("  m_EulerCurves:")[2].partition("\n  m_")[0]
    if section.count("  - curve:") != 1:
        return None
    keys = section.split("time: ")[1:]
    for key, field in zip(keys, ("outSlope", "inSlope")):
        slope = re.search(field + r": .*?z: ([-+\d.Ee]+)", key)
        if not slope or not math.isclose(float(slope[1]), rate, abs_tol=0.001):
            return None
    return -math.radians(rate)


def _using_bands(data):
    """Match each active ring to the exported standby mesh and its own material."""
    nodes = {key: children for key, _, children in parse_fbx_nodes(data)}
    objects = {p[0]: (kind, p[1].split("\0")[0], fields)
               for kind, p, fields in nodes.get("Objects", ()) if len(p) > 1 and isinstance(p[1], str)}
    links = [(p[1], p[2]) for key, p, _ in nodes.get("Connections", ()) if key == "C" and p[0] == "OO"]
    rings = {}
    for key, (kind, name, fields) in objects.items():
        if kind != "Model" or name not in ("shouquan1", "shouquan2", "yunzhuan1", "yunzhuan2"):
            continue
        if name in rings or not any(a == key and objects.get(b, ("", ""))[1] == name[:-1] for a,b in links):
            return None
        children = [objects[a] for a,b in links if b == key and a in objects]
        geometry = [items for tag, _, items in children if tag == "Geometry"]
        materials = [mat for tag, mat, _ in children if tag == "Material"]
        if len(geometry) != 1 or len(materials) != 1:
            return None
        surface = {tag: (p, sub) for tag, p, sub in geometry[0]
                   if tag in ("Vertices", "PolygonVertexIndex", "LayerElementUV")}
        pos = [p[4:] for field, _, items in fields if field == "Properties70"
               for tag, p, _ in items if tag == "P" and p[0] == "Lcl Translation"]
        if len(surface) != 3 or len(pos) != 1:
            return None
        rings[name] = (surface, materials[0], pos[0])
    if len(rings) != 4:
        return None
    result = []
    for i in ("1", "2"):
        before, standby, pos = rings["shouquan"+i]
        after, active, dest = rings["yunzhuan"+i]
        if before != after or pos != dest:
            return None
        result.append((standby, active, dest))
    return result


def attach_beacon_rings(catalog):
    """Two alternative bands only. The using-state floor effect is separate."""
    store = catalog.store
    clips = store.rows_by_object_name("AnimationClip", "A_campfire_using")
    sources = store.rows_by_object_name("Animator", "P_interactive_campfire_effect")
    if len(clips) != 1 or not sources:
        return
    pairs = [_using_bands(store.read_bytes("Animator", row.name)) for row in sources]
    if not pairs[0] or any(pair != pairs[0] for pair in pairs):
        return
    text = store.read_text("AnimationClip", clips[0].name)
    bands = {}
    for i, (standby, active, pos) in enumerate(pairs[0]):
        rows = store.rows_by_object_name("Material", active)
        curves = list(_curves(text, f"yunzhuan/yunzhuan{i+1}", (("m_EulerCurves","xyz"), ("m_ScaleCurves","xyz"))))
        if len(rows) != 1 or len(curves) != 2:
            return
        angles, scales = curves
        if (len(angles) != 2 or math.dist(angles[0], (0,-90,0,90*i)) > .002
                or math.dist(angles[1], (40,-90,0,90*i-360)) > .002
                or any(key[1:] != scales[0][1:] for key in scales)):
            return
        props = store.read_json("Material", rows[0].name)["m_SavedProperties"]
        base = catalog._texture_slot(props["m_TexEnvs"], ("_MainTex",))
        tint = props["m_Colors"].get("_TintColor")
        if not base or not tint:
            return
        material = dict(name=active, tier="conditional", look="unlit", layout=0, blend="additive",
                        cull=0, queue=3100+i, baseColor=[tint[k] for k in "rgba"], textures={"base":base})
        _, x, y, z = scales[0]
        axes = [0,0,x,0, y,0,0,0, 0,z,0,0] if i else [x,0,0,0, 0,0,-y,0, 0,z,0,0]
        bands[standby] = (material, axes + pos + [1])
    for tpl in catalog.templates.values():
        if tpl["detailId"] != "int_campfire_v2_smaller":
            continue
        swaps = [(j, bands[catalog.materials[d[2]]["name"]]) for j,d in enumerate(tpl["draws"])
                 if d[2] is not None and catalog.materials[d[2]].get("name") in bands]
        if len(swaps) != 2:
            continue
        tpl["usingRings"] = {}
        for j, (mat, transform) in swaps:
            tpl["usingRings"][str(j)] = [len(catalog.materials), transform]
            catalog.materials.append(mat)


def _motion(store, scene, machine):
    clip = "A_prop_zmdmachine+1_004_01_openidle_01" if machine else "A_interactive_campfire+1_003_01_openidle_01"
    rows = store.rows("AnimationClip", clip + "_p*.anim")
    if len(rows) != 1:
        return {}
    text = store.read_bytes("AnimationClip", rows[0].name).decode("utf-8").replace("\r\n", "\n")
    rest = {m["name"]: m["translation"] for m in scene["models"].values()}
    if machine:
        base = "Root/Bone001/Bone002/Bone003"
        paths = (base, base + "/Bone004")
    else:
        paths = tuple("Root/Bone_campfire_Body/Bone_campfire_" + suffix for suffix in ("shitou", "yuanhuan"))
    result = {"clip": clip, "duration": 0, "tracks": []}
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        if name not in rest:
            return {}
        track = {}
        for keys in _curves(text, path):
            result["duration"] = max(result["duration"], keys[-1][0])
            if len(keys[0]) == 4:
                # The carriage's local Y projects onto -X, its child's onto -Y.
                # The teleport rig's local Z projects onto mesh Y.
                axis = 1 if machine else 2
                sign = -1 if machine else 1
                track["offset"] = [[k[0], round(sign * (k[axis + 1] - rest[name][axis]), 6)] for k in keys]
            elif not machine:
                angles = []
                for t, x, y, z, w in keys:
                    if abs(x) + abs(y) > 0.001:
                        return {}
                    a = -2 * math.atan2(z, w)  # Unity to OBJ handedness
                    if angles:
                        a = angles[-1][1] + math.remainder(a - angles[-1][1], math.tau)
                    angles.append([t, round(a, 6)])
                track["angle"] = angles
        if not track.get("offset") or (not machine and not track.get("angle")):
            return {}
        result["tracks"].append(track)
    return result if result["duration"] > 0 else {}


def fixture_bindings(layout, store, *, machine=False):
    """Map OBJ names to verified skin assignments and FBX material slots."""
    stem = "P_animation_zmdmachine+1_004_01" if machine else "P_interactive_campfire+1_003_01"
    bones = ("Bone003", "Bone004") if machine else ("Bone_campfire_shitou", "Bone_campfire_yuanhuan")
    result = {}
    for row in store.rows("Animator", stem + "*.fbx"):
        data = store.read_bytes("Animator", row.name)
        scene = extract_fbx_posed_scene(data, use_anim_frame0=False)
        motion = _motion(store, scene, machine)
        geometry = {props[1].split("\0")[0]: node[1][0]
                    for tag, _, children in parse_fbx_nodes(data) if tag == "Objects"
                    for kind, props, nodes in children if kind == "Geometry"
                    for node in nodes if node[0] == "Vertices"}
        for mesh in scene["meshes"]:
            name = mesh["name"]
            if not name.startswith("S_") or name not in geometry:
                continue
            for obj in layout.unity_type_dir("Mesh").glob(name + "_p*.obj"):
                lines = obj.read_text(encoding="utf-8").splitlines()
                positions = [float(v) for line in lines if line.startswith("v ") for v in line.split()[1:4]]
                verts = geometry[name]
                if not positions or len(verts) != len(positions) or any(abs(x - y) > 1e-5 for x, y in zip(verts, positions)):
                    continue
                parts = [0] * (len(positions) // 3)
                for cluster in mesh["skinClusters"]:
                    bone = cluster["boneName"]
                    if (bone in bones and len(cluster["weights"]) == len(cluster["indexes"])
                            and all(w == 1 for w in cluster["weights"])):
                        for vi in cluster["indexes"]:
                            parts[vi] = bones.index(bone) + 1
                info = {}
                if motion and any(parts):
                    # parseObj deduplicates face tokens in first-use order, including UV seams.
                    tokens = dict.fromkeys(t for line in lines if line.startswith("f ") for t in line.split()[1:])
                    info = {"rigidParts": [parts[int(t.partition("/")[0]) - 1] for t in tokens], "motion": motion}
                result[obj.name] = (mesh["materials"], info)
        if result:
            break
    return result


def attach_motion(meshes, bindings):
    for mesh in meshes:
        binding = bindings.get(Path(mesh.get("rel") or "").name)
        if binding:
            mesh.update(binding[1])
