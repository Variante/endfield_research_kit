"""Cached extraction helpers for DynamicStreaming prefab hierarchies and ACL pose0 clips.

Uses ``configured_animestudio_cli()`` and ``endfield_acl_sampler`` when uncached,
persisting compact decoded intermediates under ``webui/data/_build/`` so ordinary
page rebuilds stay fast and self-contained.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from scripts.game_data.fbx_binary import IDENTITY_M16, mat4_mul
from scripts.game_data.unity_scene import read_scene_object
from scripts.repo_paths import REPO_ROOT
from scripts.source_paths import ExportLayout, configured_animestudio_cli

PREFAB_CACHE_SCHEMA = "endfield.dyn-prefab-hierarchies.v2"
ENVVOL_PREFAB_CACHE_SCHEMA = "endfield.envvolume-prefab-transforms.v1"
ACL_CACHE_SCHEMA = "endfield.prop3d-acl-poses.v1"

ACL_SAMPLER_Candidates = (
    REPO_ROOT / "tools/endfield_acl_sampler/bin/endfield_acl_sampler.exe",
    REPO_ROOT / "endfield_reconstruction_lab/tools/acl_sampler/build/Release/endfield_acl_sampler.exe",
)

BAD_RENDERER_TOKS = (
    "collider", "_col", "_ucx", "_ubx", "_usp", "shadowproxy", "_proxy", "_bound",
    "decal", "navmesh", "occlusion", "airwall", "trigger",
)


def _find_acl_sampler() -> Path | None:
    for cand in ACL_SAMPLER_Candidates:
        if cand.is_file():
            return cand
    return None


def _vec_xyz(d: Any, default: float = 0.0) -> tuple[float, float, float]:
    if not isinstance(d, dict):
        return (default, default, default)
    x = d.get("X", d.get("x", default))
    y = d.get("Y", d.get("y", default))
    z = d.get("Z", d.get("z", default))
    return (float(x), float(y), float(z))


def _quat_xyzw(d: Any) -> tuple[float, float, float, float]:
    if not isinstance(d, dict):
        return (0.0, 0.0, 0.0, 1.0)
    x = float(d.get("X", d.get("x", 0.0)))
    y = float(d.get("Y", d.get("y", 0.0)))
    z = float(d.get("Z", d.get("z", 0.0)))
    w = float(d.get("W", d.get("w", 1.0)))
    return (x, y, z, w)


def unity_quat_trs_col_matrix(
    pos: tuple[float, float, float],
    quat: tuple[float, float, float, float],
    scale: tuple[float, float, float],
) -> list[float]:
    """Column-major 4x4 Unity local-to-parent TRS matrix ``T * R(q) * S``."""
    tx, ty, tz = pos
    qx, qy, qz, qw = quat
    sx, sy, sz = scale
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    # Column 0 = R * (sx, 0, 0)
    c0x = (1.0 - 2.0 * (yy + zz)) * sx
    c0y = (2.0 * (xy + wz)) * sx
    c0z = (2.0 * (xz - wy)) * sx
    # Column 1 = R * (0, sy, 0)
    c1x = (2.0 * (xy - wz)) * sy
    c1y = (1.0 - 2.0 * (xx + zz)) * sy
    c1z = (2.0 * (yz + wx)) * sy
    # Column 2 = R * (0, 0, sz)
    c2x = (2.0 * (xz + wy)) * sz
    c2y = (2.0 * (yz - wx)) * sz
    c2z = (1.0 - 2.0 * (xx + yy)) * sz
    return [
        c0x, c0y, c0z, 0.0,
        c1x, c1y, c1z, 0.0,
        c2x, c2y, c2z, 0.0,
        tx, ty, tz, 1.0,
    ]


def col_mat4_mul(parent_col: list[float] | tuple[float, ...], child_col: list[float] | tuple[float, ...]) -> list[float]:
    """Column-major matrix product ``parent_col * child_col`` (identical to ``mat4_mul(child_col, parent_col)``)."""
    return mat4_mul(child_col, parent_col)


_ANCHOR_TYPE_PRI: dict[str, int] = {
    "GameObject": 6,
    "Transform": 5,
    "ParticleSystem": 4,
    "ParticleSystemRenderer": 4,
    "MeshRenderer": 4,
    "SkinnedMeshRenderer": 4,
    "LODGroup": 3,
    "Animator": 3,
    "MonoBehaviour": 3,
    "Mesh": 2,
}


def _locate_containers_in_asset_maps(
    layout: ExportLayout,
    containers_casefold: set[str],
) -> dict[str, dict[str, Any]]:
    """Find the best hierarchy AssetMap anchor row per ``container`` (``Persistent`` overriding ``StreamingAssets``)."""
    found: dict[str, tuple[int, int, dict[str, Any]]] = {}
    if not containers_casefold:
        return {}
    for layer_idx, (layer, fname) in enumerate((
        ("StreamingAssets", "endfield_streamingassets_assets.json"),
        ("Persistent", "endfield_persistent_assets.json"),
    )):
        am = layout.asset_map_dir(layer) / fname
        if not am.is_file():
            continue
        raw = am.read_bytes()
        low = raw.lower()
        for cont in containers_casefold:
            needle = f'"container": "{cont}"'.encode("utf-8")
            pos = 0
            any_exact = False
            while True:
                idx = low.find(needle, pos)
                if idx < 0:
                    if not any_exact and pos == 0:
                        idx = low.find(cont.encode("utf-8"))
                    if idx < 0:
                        break
                    pos = len(low)
                else:
                    any_exact = True
                    pos = idx + len(needle)
                lo = raw.rfind(b"{", max(0, idx - 900), idx)
                hi = raw.find(b"}", idx, min(len(raw), idx + 900))
                if lo < 0 or hi < 0:
                    continue
                try:
                    obj = json.loads(raw[lo : hi + 1].decode("utf-8"))
                except ValueError:
                    continue
                src = str(obj.get("Source") or "")
                if not src or not Path(src).is_file():
                    continue
                pri = _ANCHOR_TYPE_PRI.get(str(obj.get("Type") or ""), 1)
                prev = found.get(cont)
                if prev is None or (pri, layer_idx) > (prev[0], prev[1]):
                    found[cont] = (pri, layer_idx, obj)
                    if pri >= 6 and layer_idx == 1:
                        break
    return {cont: item[2] for cont, item in found.items()}


def _srgb_to_linear_ch(c: float) -> float:
    if c <= 0.0:
        return 0.0
    if c <= 0.04045:
        return c / 12.92
    if c <= 1.0:
        return ((c + 0.055) / 1.055) ** 2.4
    return c ** 2.2


def _rgba_linear(col: Any, default: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)) -> list[float]:
    if not isinstance(col, dict):
        return list(default)
    r = float(col.get("r", col.get("R", default[0])))
    g = float(col.get("g", col.get("G", default[1])))
    b = float(col.get("b", col.get("B", default[2])))
    a = float(col.get("a", col.get("A", default[3])))
    return [
        round(_srgb_to_linear_ch(r), 5),
        round(_srgb_to_linear_ch(g), 5),
        round(_srgb_to_linear_ch(b), 5),
        round(max(0.0, min(1.0, a)), 4),
    ]


def _eval_anim_curve(curve_obj: Any, t: float, default: float = 1.0) -> float:
    if not isinstance(curve_obj, dict):
        return default
    keys = curve_obj.get("m_Curve")
    if not isinstance(keys, list) or not keys:
        return default
    if t <= float(keys[0].get("time", 0.0)):
        return float(keys[0].get("value", default))
    if t >= float(keys[-1].get("time", 1.0)):
        return float(keys[-1].get("value", default))
    for i in range(len(keys) - 1):
        k0, k1 = keys[i], keys[i + 1]
        t0 = float(k0.get("time", 0.0))
        t1 = float(k1.get("time", 1.0))
        if t <= t1:
            dt = t1 - t0
            if dt <= 1e-6:
                return float(k0.get("value", default))
            u = (t - t0) / dt
            v0 = float(k0.get("value", default))
            v1 = float(k1.get("value", default))
            m0 = float(k0.get("outSlope", 0.0)) * dt
            m1 = float(k1.get("inSlope", 0.0)) * dt
            if not math.isfinite(m0) or abs(m0) > 1e4:
                return v0
            if not math.isfinite(m1) or abs(m1) > 1e4:
                return v0 + (v1 - v0) * u
            u2 = u * u
            u3 = u2 * u
            return (2.0 * u3 - 3.0 * u2 + 1.0) * v0 + (u3 - 2.0 * u2 + u) * m0 + (-2.0 * u3 + 3.0 * u2) * v1 + (u3 - u2) * m1
    return float(keys[-1].get("value", default))


_LUT5_T = (0.0, 0.25, 0.5, 0.75, 1.0)


def _minmax_curve_lut5(mmc: Any, default: float = 1.0) -> tuple[list[float], list[float]]:
    if isinstance(mmc, (int, float)):
        v = round(float(mmc), 5)
        return ([v] * 5, [v] * 5)
    if not isinstance(mmc, dict):
        v = round(default, 5)
        return ([v] * 5, [v] * 5)
    state = int(mmc.get("minMaxState", 0))
    sc = float(mmc.get("scalar", default))
    msc = float(mmc.get("minScalar", sc))
    if state == 0:
        v = round(sc, 5)
        return ([v] * 5, [v] * 5)
    if state == 3:
        return ([round(msc, 5)] * 5, [round(sc, 5)] * 5)
    if state == 1:
        hi = [round(sc * _eval_anim_curve(mmc.get("maxCurve"), t, 1.0), 5) for t in _LUT5_T]
        return (list(hi), hi)
    lo = [round(msc * _eval_anim_curve(mmc.get("minCurve"), t, 1.0), 5) for t in _LUT5_T]
    hi = [round(sc * _eval_anim_curve(mmc.get("maxCurve"), t, 1.0), 5) for t in _LUT5_T]
    return (lo, hi)


def _minmax_pair(mmc: Any, default: float = 0.0) -> list[float]:
    lo, hi = _minmax_curve_lut5(mmc, default)
    if lo == hi:
        # For curves evaluated over emitter cycle, average the 5 stops when non-constant
        if len(set(hi)) == 1:
            return [hi[0], hi[0]]
        return [min(hi), max(hi)]
    return [lo[0] if len(set(lo)) == 1 else sum(lo) / 5.0, hi[0] if len(set(hi)) == 1 else sum(hi) / 5.0]


def _eval_unity_gradient(grad: Any, t: float) -> list[float]:
    if not isinstance(grad, dict):
        return [1.0, 1.0, 1.0, 1.0]
    n_c = max(1, min(8, int(grad.get("m_NumColorKeys") or 2)))
    n_a = max(1, min(8, int(grad.get("m_NumAlphaKeys") or 2)))
    mode = int(grad.get("m_Mode") or 0)
    c_stops: list[tuple[float, tuple[float, float, float]]] = []
    for i in range(n_c):
        ct = float(grad.get(f"ctime{i}", 0)) / 65535.0
        kd = grad.get(f"key{i}") or {}
        c_stops.append((ct, (
            _srgb_to_linear_ch(float(kd.get("r", 1.0))),
            _srgb_to_linear_ch(float(kd.get("g", 1.0))),
            _srgb_to_linear_ch(float(kd.get("b", 1.0))),
        )))
    a_stops: list[tuple[float, float]] = []
    for i in range(n_a):
        at = float(grad.get(f"atime{i}", 0)) / 65535.0
        kd = grad.get(f"key{i}") or {}
        a_stops.append((at, max(0.0, min(1.0, float(kd.get("a", 1.0))))))

    if t <= c_stops[0][0] or len(c_stops) == 1:
        rgb = c_stops[0][1]
    elif t >= c_stops[-1][0]:
        rgb = c_stops[-1][1]
    else:
        rgb = c_stops[-1][1]
        for i in range(len(c_stops) - 1):
            t0, c0 = c_stops[i]
            t1, c1 = c_stops[i + 1]
            if t <= t1:
                if mode == 1 or t1 - t0 <= 1e-6:
                    rgb = c1 if t >= t1 else c0
                else:
                    u = (t - t0) / (t1 - t0)
                    rgb = (c0[0] + (c1[0] - c0[0]) * u, c0[1] + (c1[1] - c0[1]) * u, c0[2] + (c1[2] - c0[2]) * u)
                break

    if t <= a_stops[0][0] or len(a_stops) == 1:
        alp = a_stops[0][1]
    elif t >= a_stops[-1][0]:
        alp = a_stops[-1][1]
    else:
        alp = a_stops[-1][1]
        for i in range(len(a_stops) - 1):
            t0, a0 = a_stops[i]
            t1, a1 = a_stops[i + 1]
            if t <= t1:
                if mode == 1 or t1 - t0 <= 1e-6:
                    alp = a1 if t >= t1 else a0
                else:
                    u = (t - t0) / (t1 - t0)
                    alp = a0 + (a1 - a0) * u
                break
    return [round(rgb[0], 5), round(rgb[1], 5), round(rgb[2], 5), round(alp, 4)]


def _minmax_gradient_lut5(mmg: Any) -> tuple[list[list[float]], list[list[float]]]:
    if not isinstance(mmg, dict):
        w = [1.0, 1.0, 1.0, 1.0]
        return ([w] * 5, [w] * 5)
    state = int(mmg.get("minMaxState", 0))
    if state == 0:
        c = _rgba_linear(mmg.get("maxColor"))
        return ([c] * 5, [c] * 5)
    if state == 2:
        c0 = _rgba_linear(mmg.get("minColor"))
        c1 = _rgba_linear(mmg.get("maxColor"))
        return ([c0] * 5, [c1] * 5)
    if state == 1:
        hi = [_eval_unity_gradient(mmg.get("maxGradient"), t) for t in _LUT5_T]
        return (list(hi), hi)
    lo = [_eval_unity_gradient(mmg.get("minGradient"), t) for t in _LUT5_T]
    hi = [_eval_unity_gradient(mmg.get("maxGradient"), t) for t in _LUT5_T]
    return (lo, hi)


def _stepped_velocity(curve: Any) -> list[list[float]]:
    """Preserve constant-tangent keys. A min/max pair loses reversals and their timing."""
    if not isinstance(curve, dict) or curve.get("minMaxState") != 1:
        return []
    keys = (curve.get("maxCurve") or {}).get("m_Curve") or []
    if len(keys) < 2 or not all(math.isinf(float(k.get("outSlope", 0))) for k in keys[:-1]):
        return []
    scale = float(curve.get("scalar", 1))
    return [[round(float(k["time"]), 6), round(scale * float(k["value"]), 6)] for k in keys]


def _extract_bundle_particles(
    bundle_objs: dict[str, list[dict[str, Any]]],
    active_go_mat: dict[int, tuple[str, list[float], tuple[float, float, float]]],
) -> list[dict[str, Any]]:
    ps_docs = bundle_objs.get("ParticleSystem") or []
    psr_docs = bundle_objs.get("ParticleSystemRenderer") or []
    if not ps_docs or not psr_docs or not active_go_mat:
        return []

    psr_by_go: dict[int, dict[str, Any]] = {}
    for doc in psr_docs:
        if doc.get("m_Enabled", True) is False:
            continue
        go_pid = int((doc.get("m_GameObject") or {}).get("m_PathID") or 0)
        if go_pid:
            psr_by_go[go_pid] = doc

    # Identify active sub-emitter targets so they do not auto-play independently
    ps_pid_set = {int((d.get("$animestudio") or {}).get("pathId") or 0) for d in ps_docs}
    sub_targets: set[int] = set()
    for doc in ps_docs:
        sub_mod = doc.get("SubModule") or {}
        if not sub_mod.get("enabled"):
            continue
        for se in sub_mod.get("subEmitters") or []:
            if not isinstance(se, dict) or float(se.get("emitProbability", 1.0)) <= 0.0:
                continue
            ep = int((se.get("emitter") or {}).get("m_PathID") or 0)
            if ep and ep in ps_pid_set:
                sub_targets.add(ep)

    out_particles: list[dict[str, Any]] = []
    for doc in ps_docs:
        ps_pid = int((doc.get("$animestudio") or {}).get("pathId") or 0)
        if ps_pid in sub_targets:
            continue
        if doc.get("playOnAwake", True) is False:
            continue
        go_pid = int((doc.get("m_GameObject") or {}).get("m_PathID") or 0)
        if go_pid not in active_go_mat or go_pid not in psr_by_go:
            continue
        psr = psr_by_go[go_pid]
        rmode = int(psr.get("m_RenderMode", 0))
        if rmode not in (0, 1, 2, 3, 4):
            continue

        mats: list[dict[str, Any]] = []
        for mat_ref in psr.get("m_Materials") or []:
            if isinstance(mat_ref, dict) and not mat_ref.get("IsNull"):
                mpid = int(mat_ref.get("m_PathID") or 0)
                mname = str(mat_ref.get("Name") or "")
                if mpid or mname:
                    mats.append({"pid": mpid, "name": mname})
        if not mats:
            continue

        meshes: list[dict[str, Any]] = []
        if rmode == 4:
            for mk in ("m_Mesh", "m_Mesh1", "m_Mesh2", "m_Mesh3"):
                mref = psr.get(mk)
                if isinstance(mref, dict) and not mref.get("IsNull"):
                    mpid = int(mref.get("m_PathID") or 0)
                    mname = str(mref.get("Name") or "")
                    if mpid or mname:
                        meshes.append({"pid": mpid, "name": mname})
            if not meshes:
                continue

        emis = doc.get("EmissionModule") or {}
        if emis.get("enabled", True) is False:
            continue
        r_lo, r_hi = _minmax_curve_lut5(emis.get("rateOverTime"), 0.0)
        rate = round((sum(r_lo) + sum(r_hi)) / 10.0, 4)
        bursts: list[list[float]] = []
        for b in emis.get("m_Bursts") or []:
            if not isinstance(b, dict) or float(b.get("probability", 1.0)) <= 0.0:
                continue
            cc = b.get("countCurve")
            if cc is not None:
                c_pair = _minmax_pair(cc, 0.0)
                b_cnt = max(0.0, round((c_pair[0] + c_pair[1]) * 0.5))
            else:
                b_cnt = max(0.0, float(b.get("maxCount", b.get("scalar", 0.0))))
            if b_cnt > 0:
                bursts.append([
                    round(float(b.get("time", 0.0)), 4),
                    int(b_cnt),
                    max(1, int(b.get("cycleCount") or 1)),
                    round(float(b.get("repeatInterval") or 0.01), 4),
                ])
        if rate <= 1e-4 and not bursts:
            continue

        init = doc.get("InitialModule") or {}
        ring = int(doc.get("ringBufferMode") or 0)
        raw_max_p = int(init.get("maxNumParticles") or 0)
        if raw_max_p <= 0 and ring == 0:
            continue
        max_p = min(max(raw_max_p, 1), 192)

        gname, c_mat, loc_scale = active_go_mat[go_pid]
        life = [round(max(0.05, v), 4) for v in _minmax_pair(init.get("startLifetime"), 1.0)]
        speed = [round(v, 4) for v in _minmax_pair(init.get("startSpeed"), 0.0)]
        size3d = bool(init.get("size3D", False))
        sx_p = [round(v, 4) for v in _minmax_pair(init.get("startSize"), 1.0)]
        if size3d:
            sy_p = [round(v, 4) for v in _minmax_pair(init.get("startSizeY"), 1.0)]
            sz_p = [round(v, 4) for v in _minmax_pair(init.get("startSizeZ"), 1.0)]
            size_init: list[Any] = [sx_p, sy_p, sz_p]
        else:
            size_init = sx_p

        rot3d = bool(init.get("rotation3D", False))
        rz_p = [round(v, 4) for v in _minmax_pair(init.get("startRotation"), 0.0)]
        if rot3d:
            rx_p = [round(v, 4) for v in _minmax_pair(init.get("startRotationX"), 0.0)]
            ry_p = [round(v, 4) for v in _minmax_pair(init.get("startRotationY"), 0.0)]
            rot_init: list[Any] = [rx_p, ry_p, rz_p]
        else:
            rot_init = rz_p

        sc_lo, sc_hi = _minmax_gradient_lut5(init.get("startColor"))
        start_col = [sc_lo[0], sc_hi[-1]]
        grav = [round(v, 4) for v in _minmax_pair(init.get("gravityModifier"), 0.0)]

        shape_mod = doc.get("ShapeModule") or {}
        rad_raw = shape_mod.get("radius")
        rad_val = float(rad_raw.get("value", 1.0)) if isinstance(rad_raw, dict) else float(rad_raw if isinstance(rad_raw, (int, float)) else 1.0)
        arc_raw = shape_mod.get("arc")
        arc_val = float(arc_raw.get("value", 360.0)) if isinstance(arc_raw, dict) else float(arc_raw if isinstance(arc_raw, (int, float)) else 360.0)
        shape_out = {
            "on": 1 if shape_mod.get("enabled", True) else 0,
            "type": int(shape_mod.get("type") or 0),
            "r": round(rad_val, 4),
            "dr": round(float(shape_mod.get("donutRadius") or 0.2), 4),
            "th": round(float(shape_mod.get("radiusThickness", 1.0)), 4),
            "ang": round(float(shape_mod.get("angle", 25.0)), 4),
            "arc": round(arc_val, 3),
            "pos": [round(v, 4) for v in _vec_xyz(shape_mod.get("m_Position"), 0.0)],
            "rot": [round(v, 3) for v in _vec_xyz(shape_mod.get("m_Rotation"), 0.0)],
            "scale": [round(v, 4) for v in _vec_xyz(shape_mod.get("m_Scale"), 1.0)],
            "randDir": round(float(shape_mod.get("randomDirectionAmount") or 0.0), 4),
        }

        p_entry: dict[str, Any] = {
            "name": gname or "particles",
            "simulationSpeed": round(float(doc.get("simulationSpeed", 1.0)), 6),
            "localMatrix": [round(v, 6) for v in c_mat],
            "localScale": [round(v, 5) for v in loc_scale],
            "rm": rmode,
            "align": int(psr.get("m_RenderAlignment") or 0),
            "sortingOrder": int(psr.get("m_SortingOrder") or 0),
            "lenScale": round(float(psr.get("m_LengthScale", 2.0)), 4),
            "velScale": round(float(psr.get("m_VelocityScale", 0.0)), 4),
            "freeStretch": 1 if psr.get("m_FreeformStretching") else 0,
            "pivot": [round(v, 4) for v in _vec_xyz(psr.get("m_Pivot"), 0.0)],
            "minSz": round(float(psr.get("m_MinParticleSize", 0.0)), 5),
            "maxSz": round(float(psr.get("m_MaxParticleSize", 0.5)), 5),
            "loop": 1 if doc.get("looping", True) else 0,
            "ring": ring,
            "dur": round(max(0.1, float(doc.get("lengthInSec") or 5.0)), 4),
            "space": int(doc.get("moveWithTransform") or 0),
            "scaling": int(doc.get("scalingMode") or 0),
            "maxP": max_p,
            "rate": rate,
            "bursts": bursts,
            "life": life,
            "speed": speed,
            "size3D": 1 if size3d else 0,
            "size": size_init,
            "rot3D": 1 if rot3d else 0,
            "rot": rot_init,
            "grav": grav,
            "startColor": start_col,
            "shape": shape_out,
            "materials": mats,
        }
        if meshes:
            p_entry["meshes"] = meshes

        vel_mod = doc.get("VelocityModule") or {}
        if vel_mod.get("enabled"):
            vx = _minmax_pair(vel_mod.get("x"), 0.0)
            vy = _minmax_pair(vel_mod.get("y"), 0.0)
            vz = _minmax_pair(vel_mod.get("z"), 0.0)
            sm = _minmax_pair(vel_mod.get("speedModifier"), 1.0)
            p_entry["velOL"] = {
                "world": 1 if vel_mod.get("inWorldSpace") else 0,
                "v": [round(vx[0], 4), round(vx[1], 4), round(vy[0], 4), round(vy[1], 4), round(vz[0], 4), round(vz[1], 4)],
                "spdMod": round((sm[0] + sm[1]) * 0.5, 4),
            }

            steps = [_stepped_velocity(vel_mod.get(axis)) for axis in "xyz"]
            if any(steps):
                p_entry["velOL"]["steps"] = steps
            orbit = _minmax_pair(vel_mod.get("orbitalZ"))
            if any(orbit):
                p_entry["velOL"]["orbitalZ"] = orbit

        col_mod = doc.get("ColorModule") or {}
        if col_mod.get("enabled"):
            c_lo, c_hi = _minmax_gradient_lut5(col_mod.get("gradient"))
            p_entry["colOL"] = [c_lo, c_hi]

        sz_mod = doc.get("SizeModule") or {}
        if sz_mod.get("enabled"):
            if sz_mod.get("separateAxes"):
                p_entry["sizeOL3D"] = [
                    list(_minmax_curve_lut5(sz_mod.get("curve"), 1.0)),
                    list(_minmax_curve_lut5(sz_mod.get("y"), 1.0)),
                    list(_minmax_curve_lut5(sz_mod.get("z"), 1.0)),
                ]
            else:
                p_entry["sizeOL"] = list(_minmax_curve_lut5(sz_mod.get("curve"), 1.0))

        rot_mod = doc.get("RotationModule") or {}
        if rot_mod.get("enabled"):
            rz_ol = _minmax_pair(rot_mod.get("curve"), 0.0)
            if rot_mod.get("separateAxes"):
                rx_ol = _minmax_pair(rot_mod.get("x"), 0.0)
                ry_ol = _minmax_pair(rot_mod.get("y"), 0.0)
                p_entry["rotOL"] = [
                    round(rx_ol[0], 4), round(rx_ol[1], 4),
                    round(ry_ol[0], 4), round(ry_ol[1], 4),
                    round(rz_ol[0], 4), round(rz_ol[1], 4),
                ]
            else:
                p_entry["rotOL"] = [0.0, 0.0, 0.0, 0.0, round(rz_ol[0], 4), round(rz_ol[1], 4)]

        uv_mod = doc.get("UVModule") or {}
        if uv_mod.get("enabled") and int(uv_mod.get("mode") or 0) == 0:
            tx = max(1, int(uv_mod.get("tilesX") or 1))
            ty = max(1, int(uv_mod.get("tilesY") or 1))
            if tx > 1 or ty > 1:
                if uv_mod.get("frameOverTime") and not uv_mod.get("timeMode"):
                    p_entry["frameOL"] = _minmax_curve_lut5(uv_mod["frameOverTime"], 0.0)
                p_entry["uvSheet"] = [
                    tx,
                    ty,
                    round(max(0.01, float(uv_mod.get("cycles") or 1.0)), 4),
                    int(uv_mod.get("rowMode") or 0),
                    int(uv_mod.get("rowIndex") or 0),
                ]

        cust_mod = doc.get("CustomDataModule") or {}
        if cust_mod.get("enabled") and int(cust_mod.get("mode0") or 0) == 1:
            vcnt = min(4, max(0, int(cust_mod.get("vectorComponentCount0") or 0)))
            if vcnt > 0:
                p_entry["custom1"] = [
                    list(_minmax_curve_lut5(cust_mod.get(f"vector0_{ci}"), 0.0))
                    for ci in range(vcnt)
                ]

        out_particles.append(p_entry)
    return out_particles


def _parse_extracted_bundle(
    prefab_stem: str,
    bundle_objs: dict[str, list[dict[str, Any]]],
) -> dict[str, list[Any]]:
    """Extract active renderer draws AND ParticleSystem emitters + child-to-root matrices from one prefab bundle."""
    gos: dict[int, dict[str, Any]] = {}
    transforms: dict[int, dict[str, Any]] = {}
    mesh_filters: dict[int, tuple[int, str]] = {}
    renderers: dict[int, dict[str, Any]] = {}
    lod_groups: list[list[tuple[float, list[int]]]] = []

    for doc in bundle_objs.get("GameObject", ()):
        pid = int(doc["$animestudio"]["pathId"])
        active = doc.get("m_IsActive", doc.get("m_Active", True))
        gos[pid] = {
            "name": str(doc.get("m_Name") or doc.get("Name") or ""),
            "active": bool(active) if active is not None else True,
        }

    for doc in bundle_objs.get("Transform", ()):
        pid = int(doc["$animestudio"]["pathId"])
        go_ref = doc.get("m_GameObject") or {}
        go_pid = int(go_ref.get("m_PathID") or 0)
        father_pid = int((doc.get("m_Father") or {}).get("m_PathID") or 0)
        children_pids = [
            int(ch.get("m_PathID") or 0)
            for ch in (doc.get("m_Children") or [])
            if isinstance(ch, dict) and int(ch.get("m_PathID") or 0) != 0
        ]
        transforms[pid] = {
            "go": go_pid,
            "father": father_pid,
            "children": children_pids,
            "pos": _vec_xyz(doc.get("m_LocalPosition"), 0.0),
            "quat": _quat_xyzw(doc.get("m_LocalRotation")),
            "scale": _vec_xyz(doc.get("m_LocalScale"), 1.0),
        }

    for doc in bundle_objs.get("MeshFilter", ()):
        go_pid = int((doc.get("m_GameObject") or {}).get("m_PathID") or 0)
        m_ref = doc.get("m_Mesh") or {}
        m_pid = int(m_ref.get("m_PathID") or 0)
        m_name = str(m_ref.get("Name") or "")
        if go_pid and m_pid:
            mesh_filters[go_pid] = (m_pid, m_name)

    for rtype in ("MeshRenderer", "SkinnedMeshRenderer"):
        for doc in bundle_objs.get(rtype, ()):
            if doc.get("m_Enabled", True) is False:
                continue
            r_pid = int(doc["$animestudio"]["pathId"])
            go_pid = int((doc.get("m_GameObject") or {}).get("m_PathID") or 0)
            if not go_pid:
                continue
            if rtype == "SkinnedMeshRenderer":
                m_ref = doc.get("m_Mesh") or {}
                m_pid = int(m_ref.get("m_PathID") or 0)
                m_name = str(m_ref.get("Name") or "")
            else:
                m_pid, m_name = mesh_filters.get(go_pid, (0, ""))
            if not m_pid:
                continue
            mats: list[dict[str, Any]] = []
            for mat_ref in doc.get("m_Materials") or []:
                if isinstance(mat_ref, dict) and not mat_ref.get("IsNull"):
                    mpid = int(mat_ref.get("m_PathID") or 0)
                    mname = str(mat_ref.get("Name") or "")
                    if mpid or mname:
                        mats.append({"pid": mpid, "name": mname})
            if mats:
                renderers[r_pid] = {
                    "go": go_pid,
                    "meshPid": m_pid,
                    "meshName": m_name,
                    "materials": mats,
                    "sortingOrder": int(doc.get("m_SortingOrder") or 0),
                    "sourceFile": doc["$animestudio"].get("sourceFile", ""),
                }

    for doc in bundle_objs.get("LODGroup", ()):
        if doc.get("m_Enabled", True) is False:
            continue
        levels: list[tuple[float, list[int]]] = []
        for l_entry in doc.get("m_LODs") or []:
            if not isinstance(l_entry, dict):
                continue
            srh = float(l_entry.get("screenRelativeHeight") or 0.01)
            rpids = [
                int((rr.get("renderer") or {}).get("m_PathID") or 0)
                for rr in (l_entry.get("renderers") or [])
                if isinstance(rr, dict) and int((rr.get("renderer") or {}).get("m_PathID") or 0) != 0
            ]
            levels.append((srh, rpids))
        if levels:
            lod_groups.append(levels)

    if not transforms:
        return {"nodes": [], "particles": [], "effectSockets": []}

    # Map renderer_pid -> (lod_index, upper_sq, lower_sq)
    renderer_lod: dict[int, tuple[int, float, float]] = {}
    for levels in lod_groups:
        n_lv = len(levels)
        for li, (srh, rpids) in enumerate(levels):
            upper = -1.0 if li == 0 else round(max(1e-5, levels[li - 1][0] ** 2), 6)
            lower = 0.000001 if li == n_lv - 1 else round(max(1e-5, srh ** 2), 6)
            for rpid in rpids:
                renderer_lod[rpid] = (li, upper, lower)

    # Identify root Transform(s) of this prefab
    roots = [tid for tid, t in transforms.items() if t["father"] not in transforms]
    stem_low = prefab_stem.lower()
    matching_roots = [
        tid for tid in roots
        if gos.get(transforms[tid]["go"], {}).get("name", "").lower() == stem_low
    ]
    start_roots = matching_roots or roots

    active_go_mat: dict[int, tuple[str, list[float], tuple[float, float, float]]] = {}

    ancestors: dict[int, tuple[str, ...]] = {}

    def walk(tid: int, parent_mat: list[float] | None, is_root: bool, depth: int,
             parents: tuple[str, ...] = ()) -> None:
        if depth > 48 or tid not in transforms:
            return
        t = transforms[tid]
        go_info = gos.get(t["go"]) or {"name": "", "active": True}
        if not go_info["active"]:
            return
        ancestors[t["go"]] = parents
        gname_low = go_info["name"].lower()
        if any(tok in gname_low for tok in BAD_RENDERER_TOKS):
            return
        # Root prefab GameObject's own world placement comes from FBDynamicSceneModel / FBDynamicSceneEffect TRS!
        if is_root:
            cur_mat = list(IDENTITY_M16)
        else:
            loc = unity_quat_trs_col_matrix(t["pos"], t["quat"], t["scale"])
            cur_mat = col_mat4_mul(parent_mat, loc) if parent_mat is not None else loc
        active_go_mat[t["go"]] = (go_info["name"], cur_mat, t["scale"])

        # Check if children contain both "Active" and "Negative" state branches; skip "Negative" when so
        child_names = {
            gos.get(transforms[cid]["go"], {}).get("name", "").lower()
            for cid in t["children"]
            if cid in transforms
        }
        skip_neg = "active" in child_names and "negative" in child_names
        for cid in t["children"]:
            if cid not in transforms:
                continue
            cname = gos.get(transforms[cid]["go"], {}).get("name", "").lower()
            if skip_neg and cname == "negative":
                continue
            walk(cid, cur_mat, False, depth + 1, (*parents, go_info["name"]))

    for r_tid in start_roots:
        walk(r_tid, None, True, 0)

    out_nodes: list[dict[str, Any]] = []
    lod_re = re.compile(r"^(.*)_lod([0-4])$", re.IGNORECASE)
    for rpid, rinfo in renderers.items():
        go_pid = rinfo["go"]
        if go_pid not in active_go_mat:
            continue
        gname, c_mat, _lscale = active_go_mat[go_pid]
        mname = rinfo["meshName"] or gname
        if any(tok in mname.lower() for tok in BAD_RENDERER_TOKS):
            continue
        if rpid in renderer_lod:
            lod_i, upper, lower = renderer_lod[rpid]
        else:
            lm = lod_re.match(mname)
            lod_i = int(lm.group(2)) if lm else 0
            upper = -1.0 if lod_i == 0 else round(0.02 / (4 ** (lod_i - 1)), 6)
            lower = 0.000001
        out_nodes.append({
            "name": gname or mname,
            "meshPid": rinfo["meshPid"],
            "meshName": mname,
            "lod": lod_i,
            "upper": upper,
            "lower": lower,
            "localMatrix": [round(v, 6) for v in c_mat],
            "materials": rinfo["materials"],
            "sortingOrder": rinfo["sortingOrder"],
            "sourceFile": rinfo["sourceFile"],
            "gameObject": go_pid,
            "ancestors": list(ancestors[go_pid]),
        })

    out_particles = _extract_bundle_particles(bundle_objs, active_go_mat)
    # ModelView effects can target a Transform with no renderer. Preserve
    # ambiguous sockets as a list so callers never select one by traversal order.
    sockets = [mat for name, mat, _ in active_go_mat.values() if name == "Effect"]
    return {"nodes": out_nodes, "particles": out_particles, "effectSockets": sockets}


def _parse_extracted_bundle_hierarchy(
    prefab_stem: str,
    bundle_objs: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Extract active renderer draws + child-to-root column-major matrices from one prefab bundle."""
    return _parse_extracted_bundle(prefab_stem, bundle_objs)["nodes"]


def _restore_saved_activity(objects: dict[str, list[dict[str, Any]]], raw_by_hash: dict[str, bytes]) -> None:
    """Join the dedicated JSON (which can end at m_Name) to its exact GameObject bytes."""
    ids = set()
    sources = set()
    for doc in objects.get("GameObject", ()):
        meta = doc["$animestudio"]
        sources.add(meta["sourceFile"])
        raw = raw_by_hash.get(meta.get("rawDataSha256"))
        label = f"{meta['sourceFile']} GameObject {meta['pathId']} ({doc.get('m_Name')})"
        if raw is None or len(raw) != meta.get("rawDataLength"):
            raise ValueError(f"{label}: missing or mismatched Raw sidecar")
        try:
            parsed = read_scene_object("GameObject", raw)
        except ValueError as exc:
            raise ValueError(f"{label}: {exc}") from exc
        if parsed["name"] != doc.get("m_Name") or any(
            key in doc and doc[key] != parsed["active"] for key in ("m_IsActive", "m_Active")
        ):
            raise ValueError(f"{label}: JSON disagrees with serialized name or activity")
        doc["m_IsActive"] = parsed["active"]
        if meta["pathId"] in ids:
            raise ValueError(f"{label}: duplicate local ID")
        ids.add(meta["pathId"])
    transforms = objects.get("Transform", ())
    if len(sources) != 1 or not transforms:
        raise ValueError("incomplete GameObject/Transform hierarchy for saved activity")
    for transform in transforms:
        ref = transform.get("m_GameObject") or {}
        meta = transform["$animestudio"]
        if (meta["sourceFile"] not in sources or ref.get("m_FileID") != 0
                or ref.get("m_PathID") not in ids):
            raise ValueError(f"{meta['sourceFile']} Transform {meta['pathId']}: missing local GameObject")


def resolve_dynamic_prefab_bundles(
    layout: ExportLayout,
    prefab_paths: set[str] | list[str],
    cache_path: Path,
    *,
    require_effect_sockets: bool = False,
    ordered_effects: set[str] | None = None,
    require_ancestors: set[str] | None = None,
    require_saved_activity: set[str] | None = None,
) -> dict[str, dict[str, list[Any]]]:
    """Return cached or freshly extracted ``{"nodes": [...], "particles": [...]}`` keyed by casefolded ``prefab_path``."""
    wanted = {str(p).strip().replace("\\", "/").casefold() for p in prefab_paths if p}
    if not wanted:
        return {}

    cache_doc: dict[str, Any] = {}
    if cache_path.is_file():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("schema") == PREFAB_CACHE_SCHEMA:
                cache_doc = loaded
        except (OSError, ValueError):
            cache_doc = {}
    entries: dict[str, dict[str, Any]] = dict(cache_doc.get("prefabs") or {})
    check_activity = wanted.intersection(require_saved_activity or ())

    # Refresh just the affected entries from older hierarchy caches.
    missing = {
        p for p in wanted
        if p not in entries
        or (p in check_activity and not entries[p].get("savedActivityVerified"))
        or (require_effect_sockets and "effectSockets" not in entries[p])
        or (require_ancestors and p in require_ancestors
            and any("ancestors" not in node for node in entries[p].get("nodes") or ()))
        or (ordered_effects and p in ordered_effects
            and (any("sortingOrder" not in node or "gameObject" not in node for node in entries[p].get("nodes") or ())
                 or any("sortingOrder" not in ps or "simulationSpeed" not in ps for ps in entries[p].get("particles") or ())))
    }
    cli = configured_animestudio_cli()
    if missing and cli.is_file():
        anchors = _locate_containers_in_asset_maps(layout, missing)
        if anchors:
            by_src: dict[str, dict[int, dict[str, Any]]] = defaultdict(dict)
            cont_by_src_off: dict[tuple[str, int], list[str]] = defaultdict(list)
            for cont, row in anchors.items():
                src = str(row["Source"])
                off = int(row["Offset"])
                by_src[src][off] = row
                cont_by_src_off[(str(Path(src).resolve()).casefold(), off)].append(cont)

            extracted_by_key: dict[tuple[str, int], dict[str, list[dict[str, Any]]]] = defaultdict(
                lambda: defaultdict(list)
            )
            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                out_dir = td_p / "out"
                for j, (src, off_rows) in enumerate(sorted(by_src.items())):
                    filt = td_p / f"f_{j}.json"
                    filt.write_text(json.dumps(list(off_rows.values())), encoding="utf-8")
                    sub_out = out_dir / f"s_{j}"
                    raw_out = td_p / f"raw_{j}"
                    src_key = str(Path(src).resolve()).casefold()
                    active_keys = {(src_key, off) for off in off_rows
                                   if check_activity.intersection(cont_by_src_off[src_key, off])}
                    secondary = ["--secondary_export_type", "Raw", "--secondary_export_path",
                                 str(raw_out), "--secondary_types", "GameObject"] if active_keys else []
                    res = subprocess.run(
                        [
                            str(cli), src, str(sub_out),
                            "--game", "ArknightsEndfield",
                            "--silent",
                            "--types",
                            "GameObject", "Transform", "MeshFilter", "MeshRenderer",
                            "SkinnedMeshRenderer", "LODGroup", "ParticleSystem", "ParticleSystemRenderer",
                            "--filter_data", str(filt),
                            "--group_assets", "ByType",
                            "--export_type", "JSON",
                            *secondary,
                        ],
                        capture_output=True,
                        text=True,
                    )
                    if res.returncode != 0 or not sub_out.is_dir():
                        continue
                    for tdir in sub_out.iterdir():
                        if not tdir.is_dir():
                            continue
                        tname = tdir.name
                        for jfile in tdir.glob("*.json"):
                            try:
                                doc = json.loads(jfile.read_bytes())
                            except (OSError, ValueError):
                                continue
                            meta = doc.get("$animestudio") or {}
                            sp = str(meta.get("sourceOriginalPath") or src)
                            so = int(meta.get("sourceOffset") or 0)
                            bkey = (str(Path(sp).resolve()).casefold(), so)
                            extracted_by_key[bkey][tname].append(doc)
                    if active_keys:
                        raw_by_hash = {}
                        for path in raw_out.rglob("*.dat"):
                            raw = path.read_bytes()
                            raw_by_hash[hashlib.sha256(raw).hexdigest()] = raw
                        for key in sorted(active_keys):
                            try:
                                _restore_saved_activity(extracted_by_key[key], raw_by_hash)
                            except ValueError as exc:
                                raise ValueError(f"{src} offset {key[1]}: {exc}") from exc

            changed = False
            for bkey, conts in cont_by_src_off.items():
                bobjs = extracted_by_key.get(bkey) or {}
                for cont in conts:
                    if cont in check_activity and not bobjs:
                        continue
                    entries[cont] = _parse_extracted_bundle(Path(cont).stem, bobjs)
                    if cont in check_activity:
                        entries[cont]["savedActivityVerified"] = True
                    changed = True
            if changed:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(
                    json.dumps({"schema": PREFAB_CACHE_SCHEMA, "prefabs": entries}, separators=(",", ":")),
                    encoding="utf-8",
                )

    for p in sorted(check_activity):
        if not entries.get(p, {}).get("savedActivityVerified"):
            raise ValueError(f"{p}: could not verify saved GameObject activity with {cli}")
    return {
        p: {
            "nodes": entries[p].get("nodes") or [],
            "particles": entries[p].get("particles") or [],
            **({"effectSockets": entries[p].get("effectSockets") or []} if require_effect_sockets else {}),
        }
        for p in wanted
        if p in entries
    }


def resolve_dynamic_prefab_hierarchies(
    layout: ExportLayout,
    prefab_paths: set[str] | list[str],
    cache_path: Path,
) -> dict[str, list[dict[str, Any]]]:
    """Return cached or freshly extracted renderer hierarchies keyed by casefolded ``prefab_path``."""
    bundles = resolve_dynamic_prefab_bundles(layout, prefab_paths, cache_path)
    return {p: b["nodes"] for p, b in bundles.items()}


def _parse_extracted_envvolume_transforms(
    prefab_stem: str,
    bundle_objs: dict[str, list[dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Extract active ``GameObject`` child-to-root column-major matrices from an envvolume prefab bundle."""
    gos: dict[int, dict[str, Any]] = {}
    transforms: dict[int, dict[str, Any]] = {}
    for doc in bundle_objs.get("GameObject", ()):
        pid = int(doc["$animestudio"]["pathId"])
        active = doc.get("m_IsActive", doc.get("m_Active", True))
        gos[pid] = {
            "name": str(doc.get("m_Name") or doc.get("Name") or ""),
            "active": bool(active) if active is not None else True,
        }
    for doc in bundle_objs.get("Transform", ()):
        pid = int(doc["$animestudio"]["pathId"])
        go_pid = int((doc.get("m_GameObject") or {}).get("m_PathID") or 0)
        father_pid = int((doc.get("m_Father") or {}).get("m_PathID") or 0)
        children_pids = [
            int(ch.get("m_PathID") or 0)
            for ch in (doc.get("m_Children") or [])
            if isinstance(ch, dict) and int(ch.get("m_PathID") or 0) != 0
        ]
        transforms[pid] = {
            "go": go_pid,
            "father": father_pid,
            "children": children_pids,
            "pos": _vec_xyz(doc.get("m_LocalPosition"), 0.0),
            "quat": _quat_xyzw(doc.get("m_LocalRotation")),
            "scale": _vec_xyz(doc.get("m_LocalScale"), 1.0),
        }
    if not transforms:
        return {}
    roots = [tid for tid, t in transforms.items() if t["father"] not in transforms]
    stem_low = prefab_stem.lower()
    matching_roots = [
        tid for tid in roots
        if gos.get(transforms[tid]["go"], {}).get("name", "").lower() == stem_low
    ]
    start_roots = matching_roots or roots
    out: dict[str, dict[str, Any]] = {}

    def walk(tid: int, parent_mat: list[float] | None, is_root: bool, depth: int) -> None:
        if depth > 48 or tid not in transforms:
            return
        t = transforms[tid]
        go_info = gos.get(t["go"]) or {"name": "", "active": True}
        if not go_info["active"]:
            return
        if is_root:
            cur_mat = list(IDENTITY_M16)
        else:
            loc = unity_quat_trs_col_matrix(t["pos"], t["quat"], t["scale"])
            cur_mat = col_mat4_mul(parent_mat, loc) if parent_mat is not None else loc
        if t["go"]:
            out[str(t["go"])] = {
                "name": go_info["name"],
                "localMatrix": [round(v, 6) for v in cur_mat],
            }
        for cid in t["children"]:
            walk(cid, cur_mat, False, depth + 1)

    for r_tid in start_roots:
        walk(r_tid, None, True, 0)
    return out


def resolve_envvolume_prefab_transforms(
    layout: ExportLayout,
    prefab_paths: set[str] | list[str],
    cache_path: Path,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Return cached or freshly extracted active GameObject transforms keyed by casefolded ``prefab_path``."""
    wanted = {str(p).strip().replace("\\", "/").casefold() for p in prefab_paths if p}
    if not wanted:
        return {}

    cache_doc: dict[str, Any] = {}
    if cache_path.is_file():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("schema") == ENVVOL_PREFAB_CACHE_SCHEMA:
                cache_doc = loaded
        except (OSError, ValueError):
            cache_doc = {}
    entries: dict[str, dict[str, dict[str, Any]]] = dict(cache_doc.get("prefabs") or {})

    missing = {p for p in wanted if p not in entries}
    cli = configured_animestudio_cli()
    if missing and cli.is_file():
        anchors = _locate_containers_in_asset_maps(layout, missing)
        if anchors:
            by_src: dict[str, dict[int, dict[str, Any]]] = defaultdict(dict)
            cont_by_src_off: dict[tuple[str, int], list[str]] = defaultdict(list)
            for cont, row in anchors.items():
                src = str(row["Source"])
                off = int(row["Offset"])
                by_src[src][off] = row
                cont_by_src_off[(str(Path(src).resolve()).casefold(), off)].append(cont)

            extracted_by_key: dict[tuple[str, int], dict[str, list[dict[str, Any]]]] = defaultdict(
                lambda: defaultdict(list)
            )
            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                out_dir = td_p / "out"
                for j, (src, off_rows) in enumerate(sorted(by_src.items())):
                    filt = td_p / f"f_{j}.json"
                    filt.write_text(json.dumps(list(off_rows.values())), encoding="utf-8")
                    sub_out = out_dir / f"s_{j}"
                    res = subprocess.run(
                        [
                            str(cli), src, str(sub_out),
                            "--game", "ArknightsEndfield",
                            "--silent",
                            "--types", "GameObject", "Transform",
                            "--filter_data", str(filt),
                            "--group_assets", "ByType",
                            "--export_type", "JSON",
                        ],
                        capture_output=True,
                        text=True,
                    )
                    if res.returncode != 0 or not sub_out.is_dir():
                        continue
                    for tdir in sub_out.iterdir():
                        if not tdir.is_dir():
                            continue
                        tname = tdir.name
                        for jfile in tdir.glob("*.json"):
                            try:
                                doc = json.loads(jfile.read_bytes())
                            except (OSError, ValueError):
                                continue
                            meta = doc.get("$animestudio") or {}
                            sp = str(meta.get("sourceOriginalPath") or src)
                            so = int(meta.get("sourceOffset") or 0)
                            bkey = (str(Path(sp).resolve()).casefold(), so)
                            extracted_by_key[bkey][tname].append(doc)

            changed = False
            for bkey, conts in cont_by_src_off.items():
                bobjs = extracted_by_key.get(bkey) or {}
                for cont in conts:
                    entries[cont] = _parse_extracted_envvolume_transforms(Path(cont).stem, bobjs)
                    changed = True
            if changed:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(
                    json.dumps({"schema": ENVVOL_PREFAB_CACHE_SCHEMA, "prefabs": entries}, separators=(",", ":")),
                    encoding="utf-8",
                )

    return {p: entries[p] for p in wanted if p in entries}


def _acl_source_track_order(clip: dict[str, Any], track_count: int) -> list[int]:
    gbs = (clip.get("m_ClipBindingConstant") or {}).get("genericBindings") or []
    orders = [
        [int(b["path"]) & 0xFFFFFFFF for b in gbs if b.get("typeID") in ("Transform", 4) and int(b.get("attribute") or 0) == attr]
        for attr in (1, 2, 3)
    ]
    complete = [o for o in (orders[1], orders[0], orders[2]) if len(o) == track_count]
    return complete[0] if complete else []


def _complete_loop_samples(decoded):
    """ACL can omit the terminal copy of frame zero independently in each buffer."""
    rate = decoded["sample_rate"]
    frames = decoded["frames"]
    if rate <= 0 or not frames:
        return False
    end = decoded["duration"]
    if abs(frames[-1]["time"] - end + 1 / rate) < 1e-5 and frames[0]["time"] == 0:
        frames.append({**frames[0], "time": end})
    return abs(frames[-1]["time"] - end) < 1e-5


def _humanoid_root_frames(clip, decoded, sampler, directory):
    """RootT/RootQ in Endfield's Motion + Root + four goals + 101-muscle stream."""
    acl = clip.get("m_AclCompressedBuffer") or {}
    data = acl.get("FloatBufferData")
    bindings = (clip.get("m_ClipBindingConstant") or {}).get("genericBindings") or []
    animator = [b for b in bindings if b.get("typeID") in ("Animator", 95)]
    if (not data or len(animator) != acl.get("FloatCurveCount")
            or [b.get("attribute") for b in animator[:143]] != list(range(143))
            or any(b.get("path") != 0 for b in animator[:143])):
        return None
    source, output = directory / "body.acl", directory / "body.json"
    source.write_bytes(base64.b64decode(data))
    output.unlink(missing_ok=True)
    if subprocess.run([str(sampler), str(source), str(output)], capture_output=True).returncode:
        return None
    scalar = json.loads(output.read_bytes())
    if (not scalar.get("ok") or not scalar.get("hash_ok") or scalar.get("num_tracks") != len(animator)
            or not _complete_loop_samples(scalar)
            or scalar.get("sample_rate") != decoded.get("sample_rate")
            or abs(scalar["duration"] - decoded["duration"]) > 1e-5
            or len(scalar["frames"]) != len(decoded["frames"])):
        return None
    roots = []
    for frame, transform in zip(scalar["frames"], decoded["frames"]):
        if len(frame["tracks"]) != len(animator) or abs(frame["time"] - transform["time"]) > 1e-5:
            return None
        values = [v["value"] for v in frame["tracks"][7:14]]
        if not all(map(math.isfinite, values)) or abs(math.hypot(*values[3:]) - 1) > 0.002:
            return None
        roots.append(values)
    return roots


def iter_acl_transform_frames(layout: ExportLayout, clip_names: set[str], *, humanoid=False):
    """Yield named decoded ACL clips with their ordered Transform paths and channel masks."""
    missing = {name.lower() for name in clip_names}
    cli = configured_animestudio_cli()
    sampler = _find_acl_sampler()
    if missing and cli.is_file() and sampler is not None:
        found_rows: dict[str, dict[str, Any]] = {}
        for layer, fname in (
            ("StreamingAssets", "endfield_streamingassets_assets.json"),
            ("Persistent", "endfield_persistent_assets.json"),
        ):
            am = layout.asset_map_dir(layer) / fname
            if not am.is_file():
                continue
            raw = am.read_bytes()
            low = raw.lower()
            for cname in missing:
                needle = f'"name": "{cname}"'.encode("utf-8")
                idx = low.find(needle)
                if idx < 0:
                    continue
                lo = raw.rfind(b"{", max(0, idx - 800), idx)
                hi = raw.find(b"}", idx, min(len(raw), idx + 800))
                if lo < 0 or hi < 0:
                    continue
                try:
                    obj = json.loads(raw[lo : hi + 1].decode("utf-8"))
                except ValueError:
                    continue
                if obj.get("Type") == "AnimationClip" and Path(str(obj.get("Source") or "")).is_file():
                    found_rows[cname] = obj

        if found_rows:
            by_src: dict[str, dict[int, dict[str, Any]]] = defaultdict(dict)
            for cname, r in found_rows.items():
                by_src[str(r["Source"])][int(r["Offset"])] = r
            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                c_out = td_p / "clips"
                for j, (src, off_rows) in enumerate(sorted(by_src.items())):
                    filt = td_p / f"fc_{j}.json"
                    filt.write_text(json.dumps(list(off_rows.values())), encoding="utf-8")
                    subprocess.run(
                        [
                            str(cli), src, str(c_out),
                            "--game", "ArknightsEndfield",
                            "--silent",
                            "--types", "AnimationClip",
                            "--filter_data", str(filt),
                            "--group_assets", "ByType",
                            "--export_type", "JSON",
                        ],
                        capture_output=True,
                        text=True,
                    )
                anim_dir = c_out / "AnimationClip"
                if anim_dir.is_dir():
                    for jfile in anim_dir.glob("*.json"):
                        try:
                            cdoc = json.loads(jfile.read_bytes())
                        except (OSError, ValueError):
                            continue
                        cname_low = str(cdoc.get("m_Name") or cdoc.get("Name") or "").strip().lower()
                        if cname_low not in missing:
                            continue
                        b64 = str((cdoc.get("m_AclCompressedBuffer") or {}).get("TransformBufferData") or "")
                        if not b64:
                            continue
                        acl_bin = td_p / f"{cname_low}.acl"
                        acl_dec = td_p / f"{cname_low}.dec.json"
                        acl_bin.write_bytes(base64.b64decode(b64))
                        sres = subprocess.run([str(sampler), str(acl_bin), str(acl_dec)], capture_output=True, text=True)
                        if sres.returncode != 0 or not acl_dec.is_file():
                            continue
                        dec = json.loads(acl_dec.read_bytes())
                        if not dec.get("ok") or not dec.get("frames"):
                            continue
                        n_tracks = int(dec.get("num_tracks") or 0)
                        order = _acl_source_track_order(cdoc, n_tracks)
                        if len(order) != n_tracks:
                            continue
                        gbs = (cdoc.get("m_ClipBindingConstant") or {}).get("genericBindings") or []
                        attrs_set = {
                            (int(b["path"]) & 0xFFFFFFFF, int(b["attribute"]))
                            for b in gbs
                            if b.get("typeID") in ("Transform", 4)
                        }
                        if humanoid:
                            muscle = cdoc.get("m_MuscleClip") or {}
                            if (not muscle.get("m_LoopTime") or muscle.get("m_Mirror")
                                    or not dec.get("hash_ok") or not _complete_loop_samples(dec)):
                                continue
                            dec["bodyRoots"] = _humanoid_root_frames(cdoc, dec, sampler, td_p)
                        missing.remove(cname_low)
                        yield cname_low, order, attrs_set, dec


def resolve_acl_clip_pose0(
    layout: ExportLayout,
    clip_names: list[str] | set[str],
    cache_path: Path,
) -> dict[str, dict[int, dict[str, Any]]]:
    """Decode frame 0 of named ACL ``AnimationClip``s into ``{crc32_u32: {t, q, s, mask}}``."""
    wanted = {str(n).strip().lower() for n in clip_names if n}
    if not wanted:
        return {}

    cache_doc: dict[str, Any] = {}
    if cache_path.is_file():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("schema") == ACL_CACHE_SCHEMA:
                cache_doc = loaded
        except (OSError, ValueError):
            cache_doc = {}
    clips_cache: dict[str, dict[str, Any]] = dict(cache_doc.get("clips") or {})

    missing = {c for c in wanted if c not in clips_cache}
    changed = False
    for cname_low, order, attrs_set, dec in iter_acl_transform_frames(layout, missing):
        n_tracks = len(order)
        frame0_tracks = dec["frames"][0].get("tracks") or []
        if len(frame0_tracks) != n_tracks:
            continue
        pose_map: dict[str, dict[str, Any]] = {}
        for ti, crc in enumerate(order):
            mask = (
                (1 if (crc, 1) in attrs_set else 0)
                | (2 if (crc, 2) in attrs_set else 0)
                | (4 if (crc, 3) in attrs_set else 0)
            )
            if not mask:
                continue
            tr = frame0_tracks[ti]
            pose_map[str(crc)] = {
                "t": [round(float(v), 5) for v in tr["translation"]],
                "q": [round(float(v), 6) for v in tr["rotation"]],
                "s": [round(float(v), 5) for v in tr["scale"]],
                "mask": mask,
            }
        clips_cache[cname_low] = pose_map
        changed = True
    if changed:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps({"schema": ACL_CACHE_SCHEMA, "clips": clips_cache}, separators=(",", ":")),
            encoding="utf-8",
        )

    out: dict[str, dict[int, dict[str, Any]]] = {}
    for cname in wanted:
        raw_map = clips_cache.get(cname)
        if raw_map:
            out[cname] = {int(k): v for k, v in raw_map.items()}
    return out
