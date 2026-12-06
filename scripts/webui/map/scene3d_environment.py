"""Environment phases, physical atmosphere/celestial sky, lighting, grading, and volumes for Map 3D.

Follows ``tools/endfield-kitchensink`` (0BSD):
* ``docs/game-data/environment.md`` & ``packages/formats/src/endfield/environment-volume.ts``:
  chunk-streamed ``HGEnvironmentVolume`` placement, priority, blend distance, and Global
  volume ``m_active`` section composition;
* ``apps/noclip/viewer/src/environment/sun.ts`` & ``derive.ts``:
  ``exposedSunIntensity``, ``towardsLight``, ``towardsEffectLight``, ``skyViewScale``,
  two-layer height fog, atmosphere fog, volumetric fog, cloud panorama, and rain wetness;
* ``apps/noclip/viewer/src/render/sky/atmosphere-shader.ts`` & ``celestial-look.ts``:
  spherical-shell Rayleigh + Mie + Ozone atmosphere parameters, sun disc, nebula,
  and ``HGRP/SkydomeStar`` planets;
* ``apps/noclip/viewer/src/environment/color-grading.ts``:
  LMS white balance, ACEScg contrast/saturation/filter, Shadows-Midtones-Highlights,
  and Lift-Gamma-Gain.
"""

from __future__ import annotations

import math
from pathlib import Path
import struct
from typing import Any

from scripts.common import OUT_DIR
from scripts.webui.map.scene3d_common import pid_hex as _pid_hex, srgb_to_linear as _srgb_to_linear
from scripts.game_data.dynamic_streaming import (
    _bounded_vector as dyn_bounded_vector,
    _field_span as dyn_field_span,
    _root_layout as dyn_root_layout,
    _table_layout as dyn_table_layout,
    _u32 as dyn_u32,
    _vector as dyn_vector,
)
from scripts.game_data.streaming.environment_volumes import (
    VOL_BOX,
    VOL_CYLINDER,
    VOL_GLOBAL,
    VOL_POLY_AREA,
    VOL_SPHERE,
    ChunkEnvironmentVolume,
    read_level_environment_volumes,
)
from scripts.game_data.unity_prefab_acl import col_mat4_mul, resolve_envvolume_prefab_transforms

FOG_UNIT = 0.1
LOCAL_TOKENS = ("gate", "gata")
SKY_PLANET_DISTANCE = 2000.0
HG_ENV_VOLUME_SCRIPT_PID = -1591109113233594916
DYN_MODEL_GRID_FIELD = 7
DYN_MODEL_STRIDE = 104

_PREFAB_ENV_VOLUMES_CACHE: dict[Any, dict[str, list[dict[str, Any]]]] = {}

ENVIRONMENT_SECTIONS = (
    "lightConfig",
    "skyConfig",
    "atmosphereConfig",
    "fogConfig",
    "heightFogConfig",
    "volumetricFogConfig",
    "cloudConfig",
    "windConfig",
    "lightShaftConfig",
    "colorGradingConfig",
    "autoExposureConfig",
    "shadowConfig",
    "celestialConfig",
    "starConfig",
    "rainConfig",
    "snowConfig",
    "lensFlareConfig",
)


def _rgb(value: Any) -> list[float] | None:
    if not isinstance(value, dict) or "r" not in value:
        return None
    return [round(float(value[c]), 6) for c in "rgb"]


def _rgba(value: Any, fallback: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)) -> list[float]:
    if isinstance(value, dict):
        if "r" in value:
            return [
                float(value.get("r", fallback[0])),
                float(value.get("g", fallback[1])),
                float(value.get("b", fallback[2])),
                float(value.get("a", fallback[3])),
            ]
        if "x" in value:
            return [
                float(value.get("x", fallback[0])),
                float(value.get("y", fallback[1])),
                float(value.get("z", fallback[2])),
                float(value.get("w", fallback[3])),
            ]
    return list(fallback)


def _linear_rgb(value: Any, fallback: tuple[float, float, float] = (1.0, 1.0, 1.0)) -> list[float]:
    if isinstance(value, dict) and "r" in value:
        return [_srgb_to_linear(float(value[c])) for c in "rgb"]
    return [_srgb_to_linear(c) for c in fallback]


def _pitch_yaw(value: Any, fallback: tuple[float, float] = (38.0, 35.0)) -> tuple[float, float]:
    if isinstance(value, dict) and "x" in value and "y" in value:
        return (float(value["x"]), float(value["y"]))
    return fallback


def _towards_light_unity(py: tuple[float, float]) -> list[float]:
    """Unity unit vector pointing toward the light (sun.ts towardsLight)."""
    p = math.radians(py[0])
    y = math.radians(py[1])
    return [-math.cos(p) * math.sin(y), math.sin(p), -math.cos(p) * math.cos(y)]


def _to_viewer_dir(u_dir: list[float]) -> list[float]:
    """Mirror Unity X -> viewer frame (-ux, uy, uz)."""
    return [round(-u_dir[0], 6), round(u_dir[1], 6), round(u_dir[2], 6)]


def _effect_pitch_yaw(light: dict[str, Any], effect: str) -> tuple[float, float]:
    base = _pitch_yaw(light.get("directPitchYaw"))
    if int(light.get(f"{effect}PitchYawMode", 0) or 0) == 1:
        return _pitch_yaw(light.get(f"{effect}PitchYaw"), base)
    return base


def _exposed_sun_intensity(light: dict[str, Any]) -> float:
    lux = float(light.get("directLux", 60000.0))
    ev = float(light.get("directEV100", 13.0))
    return lux / (1.2 * (2.0 ** ev))


def _compose_with_global(phase: dict[str, Any], global_phase: dict[str, Any] | None) -> dict[str, Any]:
    """Inherit inactive ``m_active == 0`` sections from the level's Global volume phase."""
    if not global_phase or phase is global_phase:
        return phase
    merged = dict(phase)
    for sec in ENVIRONMENT_SECTIONS:
        raw = phase.get(sec)
        if isinstance(raw, dict) and raw.get("m_active") in (0, False):
            g_sec = global_phase.get(sec)
            if isinstance(g_sec, dict):
                merged[sec] = g_sec
    return merged


def _sun_look(phase: dict[str, Any]) -> dict[str, Any] | None:
    light = phase.get("lightConfig") or {}
    if not isinstance(light, dict) or "directLux" not in light:
        return None
    try:
        intensity = _exposed_sun_intensity(light)
        lin_col = _linear_rgb(light.get("directColor"), (1.0, 0.97, 0.92))
        sun_u = _towards_light_unity(_pitch_yaw(light.get("directPitchYaw")))
        sky_u = _towards_light_unity(_effect_pitch_yaw(light, "atmosphere"))
        return {
            "dir": _to_viewer_dir(sun_u),
            "skySunUnity": [round(v, 6) for v in sky_u],
            "illuminance": [round(c * intensity, 5) for c in lin_col],
            "specular": round(float(light.get("directSpecularIntensity", 1.0)), 4),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _resolve_tex_rel(pptr: Any, tex_by_pid: dict[str, list[str]] | None) -> str | None:
    if not tex_by_pid or not isinstance(pptr, dict):
        return None
    pid = int(pptr.get("m_PathID") or 0)
    if pid == 0:
        return None
    files = tex_by_pid.get(_pid_hex(pid))
    if files and len(files) == 1:
        return f"Unity/Texture2D/{files[0]}"
    return None


def _parse_mat_kv(seq: Any) -> dict[str, Any]:
    if isinstance(seq, dict):
        return seq
    out: dict[str, Any] = {}
    for item in seq or []:
        if isinstance(item, dict):
            if "first" in item and "second" in item:
                out[str(item["first"])] = item["second"]
            elif len(item) == 1:
                k, v = next(iter(item.items()))
                out[str(k)] = v
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            out[str(item[0])] = item[1]
    return out


def _angle_axis_cols(deg: float, axis: tuple[float, float, float]) -> list[list[float]]:
    ax, ay, az = axis
    ln = math.hypot(ax, ay, az) or 1.0
    x, y, z = ax / ln, ay / ln, az / ln
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    t = 1.0 - c
    return [
        [t * x * x + c, t * x * y + s * z, t * x * z - s * y],
        [t * x * y - s * z, t * y * y + c, t * y * z + s * x],
        [t * x * z + s * y, t * y * z - s * x, t * z * z + c],
    ]


def _mul_mat3_vec(cols: list[list[float]], v: tuple[float, float, float] | list[float]) -> list[float]:
    return [
        cols[0][0] * v[0] + cols[1][0] * v[1] + cols[2][0] * v[2],
        cols[0][1] * v[0] + cols[1][1] * v[1] + cols[2][1] * v[2],
        cols[0][2] * v[0] + cols[1][2] * v[1] + cols[2][2] * v[2],
    ]


def _sky_planet(
    planet_cfg: Any,
    moon_cfg: Any,
    store: Any,
    tex_by_pid: dict[str, list[str]] | None,
) -> dict[str, Any] | None:
    """Pack ``HGRP/SkydomeStar`` planet (celestial-look.ts skyPlanetLook) in Unity coords."""
    if not isinstance(planet_cfg, dict) or not planet_cfg.get("drawPlanetInSkydome"):
        return None
    drawer = planet_cfg.get("skydomeDrawer") or {}
    mat_pptr = drawer.get("drawMaterial") or {}
    mat_pid = int(mat_pptr.get("m_PathID") or 0) if isinstance(mat_pptr, dict) else 0
    if mat_pid == 0 or store is None:
        return None
    moon = moon_cfg if isinstance(moon_cfg, dict) else {}
    distance = float(moon.get("orbitRadius", 185000.0)) - float(moon.get("radius", 59772.0))
    if distance <= 0.0:
        return None
    # Locate material in UnityObjectStore by PathID
    mat_rows = (
        [r for r in store.rows_by_path_id(mat_pid) if r.type == "Material"]
        if hasattr(store, "rows_by_path_id")
        else []
    )
    if not mat_rows:
        return None
    mjson = store.read_json("Material", mat_rows[0].name)
    sp = mjson.get("m_SavedProperties") or {}
    texs = _parse_mat_kv(sp.get("m_TexEnvs"))
    floats = _parse_mat_kv(sp.get("m_Floats"))
    colors = _parse_mat_kv(sp.get("m_Colors"))
    main_rel = _resolve_tex_rel((texs.get("_MainTex") or {}).get("m_Texture"), tex_by_pid)
    if not main_rel:
        return None
    emissive_rel = _resolve_tex_rel((texs.get("_EmissiveTex") or {}).get("m_Texture"), tex_by_pid)

    prop = planet_cfg.get("objectProperty") or {}
    radius_world = float(prop.get("radius", 5000.0))
    radius_unit = radius_world / distance
    if radius_unit <= 1e-5:
        return None

    rz = _angle_axis_cols(float(prop.get("selfTiltZ", 0.0)), (0.0, 0.0, 1.0))
    rx = _angle_axis_cols(float(prop.get("selfTiltX", 0.0)), (1.0, 0.0, 0.0))
    tilt = [_mul_mat3_vec(rx, col) for col in rz]
    up = _mul_mat3_vec(tilt, (0.0, 1.0, 0.0))
    spin = _angle_axis_cols(float(prop.get("selfRotationY", 0.0)), (up[0], up[1], up[2]))
    right = _mul_mat3_vec(spin, _mul_mat3_vec(tilt, (1.0, 0.0, 0.0)))
    front = _mul_mat3_vec(spin, _mul_mat3_vec(tilt, (0.0, 0.0, 1.0)))

    center = _towards_light_unity(_pitch_yaw(drawer.get("pitchYaw"), (20.0, 0.0)))
    light_dir = _towards_light_unity(_pitch_yaw(drawer.get("incidentLightingPitchYaw"), (45.0, 0.0)))
    col_raw = _rgba(colors.get("_Color"), (1.0, 1.0, 1.0, 1.0))
    em_raw = _rgba(colors.get("_PlanetEmissive"), (0.0, 0.0, 0.0, 1.0))
    col = (
        col_raw[:3]
        if any(v > 1.0 for v in col_raw[:3])
        else [_srgb_to_linear(col_raw[0]), _srgb_to_linear(col_raw[1]), _srgb_to_linear(col_raw[2])]
    )
    em = (
        em_raw[:3]
        if any(v > 1.0 for v in em_raw[:3])
        else [_srgb_to_linear(em_raw[0]), _srgb_to_linear(em_raw[1]), _srgb_to_linear(em_raw[2])]
    )

    ring_cfg = planet_cfg.get("ring") if isinstance(planet_cfg.get("ring"), dict) else {}
    ring_params = [0.0, 0.0, 0.0]
    ring_rel = None
    ring_col_out = [0.0, 0.0, 0.0, 0.0]
    if planet_cfg.get("enableRing") and float(ring_cfg.get("width", 0.0)) > 0.0:
        r_width = float(ring_cfg["width"])
        r_outer = min(float(ring_cfg.get("outerRadius", distance * 0.5)), distance - 10.0)
        if r_outer > 1e-3:
            ring_params = [
                round(distance / r_outer, 6),
                round(distance / r_width, 6),
                round((r_width - r_outer) / r_width, 6),
            ]
            ring_rel = _resolve_tex_rel((texs.get("_RingTex") or {}).get("m_Texture"), tex_by_pid)
            rc = _rgba(ring_cfg.get("ringColor"), (1.0, 1.0, 1.0, 1.0))
            ring_col_out = [
                round(_srgb_to_linear(rc[0]), 5),
                round(_srgb_to_linear(rc[1]), 5),
                round(_srgb_to_linear(rc[2]), 5),
                round(rc[3], 4),
            ]

    atmo_out = None
    if planet_cfg.get("enableAtmosphere") and isinstance(planet_cfg.get("atmosphere"), dict):
        at = planet_cfg["atmosphere"]
        atmo_out = {
            "unlit": 1.0 if float(at.get("bakeFaceVisibility", 0.0)) else 0.0,
            "height": round(float(at.get("atmosphereHeight", 50.0)), 4),
            "viewSamples": min(max(int(float(at.get("numInscatteredSamplePoints", 8))), 1), 8),
            "scattering": round(float(at.get("coff_R", 2.0)), 5),
            "lightSamples": min(max(int(float(at.get("numOpticalDepthSamplePoints", 4))), 1), 4),
            "falloff": round(max(30.0 - float(at.get("heightScale_R", 10.0)), 1e-4), 5),
            "brightness": round(float(at.get("atmosphereBrightness", 20.0)), 4),
            "hueShift": round(float(at.get("atmosphereHueshift", 0.0)), 5),
            "planetRadius": round(radius_unit * SKY_PLANET_DISTANCE, 4),
            "distance": SKY_PLANET_DISTANCE,
        }

    out: dict[str, Any] = {
        "main": main_rel,
        "center": [round(v, 6) for v in center],
        "up": [round(v, 6) for v in up],
        # Game hands right over as "forward" and front as "right" (celestial-look.ts L285-286)
        "forward": [round(v, 6) for v in right],
        "right": [round(v, 6) for v in front],
        "light": [round(v, 6) for v in light_dir],
        "radius": round(radius_unit, 6),
        "color": [round(col[0], 5), round(col[1], 5), round(col[2], 5)],
        "emissive": [round(em[0], 5), round(em[1], 5), round(em[2], 5)],
        "sharpness": round(float(floats.get("_StarNdlSharp", 1.0)), 4),
        "backFace": round(float(floats.get("_StarBackFaceAlpha", 0.0)), 4),
        "horizonFade": 1.0 if float(planet_cfg.get("drawPlanetBelowHorizon", 0.0)) else 0.0,
    }
    if emissive_rel:
        out["emissiveTex"] = emissive_rel
    if ring_rel and ring_params[1] != 0.0:
        out["ringTex"] = ring_rel
        out["ring"] = ring_params
        out["ringColor"] = ring_col_out
        out["ringShadowSoftness"] = round(max(float(floats.get("_RingShadowSoftness", 0.02)), 1e-4), 5)
    if atmo_out:
        out["atmosphere"] = atmo_out
    return out


def _ray_planet(
    adv_cfg: Any,
    light_cfg: dict[str, Any],
    store: Any,
    tex_by_pid: dict[str, list[str]] | None,
) -> dict[str, Any] | None:
    """Pack ``HGRP/Planet/PlanetBillboard`` ray-traced planet (environments.ts lowerRayPlanetMaterial)."""
    if not isinstance(adv_cfg, dict) or not adv_cfg.get("drawAdvancedPlanet") or store is None:
        return None
    mat_pptr = adv_cfg.get("advancedPlanetMat") or {}
    mat_pid = int(mat_pptr.get("m_PathID") or 0) if isinstance(mat_pptr, dict) else 0
    if mat_pid == 0 or not hasattr(store, "rows_by_path_id"):
        return None
    mat_rows = [r for r in store.rows_by_path_id(mat_pid) if r.type == "Material"]
    if not mat_rows:
        return None
    mjson = store.read_json("Material", mat_rows[0].name)
    sp = mjson.get("m_SavedProperties") or {}
    texs = _parse_mat_kv(sp.get("m_TexEnvs"))
    floats = _parse_mat_kv(sp.get("m_Floats"))
    colors = _parse_mat_kv(sp.get("m_Colors"))
    keywords = set(mjson.get("m_ValidKeywords") or [])

    base_env = texs.get("_BaseColorMap") or {}
    base_rel = _resolve_tex_rel(base_env.get("m_Texture"), tex_by_pid)
    rsm_rel = _resolve_tex_rel((texs.get("_RSM") or {}).get("m_Texture"), tex_by_pid)
    clouds_rel = _resolve_tex_rel((texs.get("_CloudsTexMain") or {}).get("m_Texture"), tex_by_pid)
    lut_rel = _resolve_tex_rel((texs.get("_TransmittanceLLUT") or {}).get("m_Texture"), tex_by_pid)
    if not (base_rel and rsm_rel and clouds_rel):
        return None

    def f(name: str, default: float = 0.0) -> float:
        v = floats.get(name)
        return float(v) if isinstance(v, (int, float)) else default

    def lin_of(name: str, scale_v: float = 1.0, fallback: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> list[float]:
        c = _linear_rgb(colors.get(name), fallback)
        return [round(v * scale_v, 6) for v in c]

    radius = f("_RealPlanetRadius", 6000.0)
    if radius <= 1.0:
        return None
    offset = f("_GlobalRadiusOffset", 0.0)
    ground_r = 0.92 * radius + offset
    top_r = f("_AtmosphereRatios", 1.025) * radius + offset
    ray_h = max(0.06 * (top_r - ground_r), 1e-3)
    density = f("_Density_Multiplier", 1.0)
    phi = math.radians(f("_Phi2", 0.0))
    theta = math.radians(f("_Theta2", 0.0))
    dist = f("_Dist", 20000.0)
    origin = _rgba(colors.get("_PlanetWSBase"), (0.0, 0.0, 0.0, 0.0))
    pitch = math.radians(f("_Pitch", 0.0))
    roll = math.radians(f("_Roll", 0.0))
    amb_raw = _rgba(colors.get("_Ambient"), (0.0, 0.0, 0.0, 0.0))

    b_scale = base_env.get("m_Scale") or {}
    b_off = base_env.get("m_Offset") or {}
    base_st = [
        round(float(b_scale.get("X", 1.0)), 5),
        round(float(b_scale.get("Y", 1.0)), 5),
        round(float(b_off.get("X", 0.0)), 5),
        round(float(b_off.get("Y", 0.0)), 5),
    ]

    if f("_CustomLightDirection", 0.0) != 0.0:
        cl = _rgba(colors.get("_CustomLightDir"), (0.0, 1.0, 0.0, 0.0))
        ln = math.hypot(cl[0], cl[1], cl[2]) or 1.0
        light_u = [cl[0] / ln, cl[1] / ln, cl[2] / ln]
    else:
        light_u = _towards_light_unity(_pitch_yaw(light_cfg.get("directPitchYaw")))

    sun_int = _exposed_sun_intensity(light_cfg)
    l_scale = f("_DirectLightIntensityBillboard", 1.0)
    if f("_CustomLightColorPla", 0.0) != 0.0:
        light_col = lin_of("_CustomLightColPla", l_scale, (1.0, 1.0, 1.0))
    else:
        dc_lin = _linear_rgb(light_cfg.get("directColor"), (1.0, 0.97, 0.92))
        light_col = [round(v * (sun_int / math.pi) * l_scale, 5) for v in dc_lin]

    return {
        "textures": {"base": base_rel, "rsm": rsm_rel, "clouds": clouds_rel, **({"lut": lut_rel} if lut_rel else {})},
        "center": [
            round(origin[0] - math.sin(phi) * dist, 3),
            round(origin[1] + math.sin(theta) * dist, 3),
            round(origin[2] - math.cos(theta) * math.cos(phi) * dist, 3),
        ],
        "radius": round(radius, 3),
        "radii": [
            round(ground_r, 3),
            round(top_r, 3),
            round(radius + f("_CloudsHeight", 50.0), 3),
            min(max(int(round(f("_StepsI", 3.0))), 1), 6),
        ],
        "heights": [
            round(ray_h, 4),
            round(max(ray_h * f("_Mie_Height_Scale", 0.25), 1e-3), 4),
            round(f("_g", 0.76), 4),
            1.0 if (lut_rel and f("_Use_Lut", 0.0) != 0.0) else 0.0,
        ],
        "rayleigh": [*lin_of("_Ray", density), round(f("_Light_Intensity_Multiplier", 1.0), 5)],
        "mie": [*lin_of("_Mie", density), 1.0 if "_ENABLE_CLOUDS_SHADOW" in keywords else 0.0],
        "light": [round(v, 6) for v in light_u],
        "lightColor": light_col,
        "tilt": [
            [round(math.cos(roll), 6), round(-math.sin(roll) * math.cos(pitch), 6), round(math.sin(roll) * math.sin(pitch), 6)],
            [round(math.sin(roll), 6), round(math.cos(roll) * math.cos(pitch), 6), round(-math.cos(roll) * math.sin(pitch), 6)],
            [0.0, round(math.sin(pitch), 6), round(math.cos(pitch), 6)],
        ],
        "uv": [round(f("_PlanetRotateStart", 0.0) * 0.001, 5), base_st[2], base_st[0], base_st[1]],
        "tint": lin_of("_TintColor", 1.0, (1.0, 1.0, 1.0)),
        "seaShallow": lin_of("_SeaShallow"),
        "seaDeep": lin_of("_SeaDeep"),
        "fresnel": lin_of("_FresnelColor"),
        "indirect": lin_of("_IndirectColor", f("_IndirectIntensity", 0.0)),
        "cloudShadow": lin_of("_CloudsShadowColor", 1.0, (1.0, 1.0, 1.0)),
        "ambient": lin_of("_Ambient", density * amb_raw[3]),
        "surface": [
            round(f("_CloudsAlphaMain", 1.0), 4),
            round(f("_Light_Intensity_Clouds_Multiplier", 1.0), 4),
            round(f("_Roughness", 0.5), 4),
            1.0 if f("_UseRoughnessMap", 0.0) != 0.0 else 0.0,
        ],
    }


def _sky_look(
    phase: dict[str, Any],
    store: Any = None,
    tex_by_pid: dict[str, list[str]] | None = None,
) -> dict[str, Any] | None:
    """Physical spherical-shell atmosphere + celestial sky look (atmosphere-shader.ts & celestial-look.ts)."""
    atmo = phase.get("atmosphereConfig") or {}
    sky = phase.get("skyConfig") or {}
    light = phase.get("lightConfig") or {}
    if not isinstance(atmo, dict) or "groundRadius" not in atmo:
        return None
    try:
        sun_int = _exposed_sun_intensity(light)
        lux_fac = float(sky.get("proceduralSkyLuxFactor", 1.0))
        outer = _rgb(atmo.get("outerSunIrradianceColor")) or [1.0, 1.0, 1.0]
        sky_illum = [round(c * sun_int * lux_fac, 5) for c in outer]
        bottom_r = float(atmo.get("groundRadius", 6360.0))
        top_r = bottom_r + max(float(atmo.get("atmosphereHeight", 60.0)), 0.05)

        ray_s = float(atmo.get("rayleighScatteringScale", 1.0))
        ray_c = _rgb(atmo.get("rayleighScattering")) or [0.058, 0.135, 0.331]
        mie_s = float(atmo.get("mieScatteringScale", 0.0))
        mie_c = _rgb(atmo.get("mieScattering")) or [0.02, 0.02, 0.02]
        abs_s = float(atmo.get("mieAbsorptionScale", 0.0))
        abs_c = _rgb(atmo.get("mieAbsorption")) or [0.004, 0.004, 0.004]
        oz_s = float(atmo.get("ozoneAbsorptionScale", 0.0))
        oz_c = _rgb(atmo.get("ozoneAbsorption")) or [0.00065, 0.00188, 0.000085]

        ray = [ray_c[i] * ray_s for i in range(3)]
        mie = [mie_c[i] * mie_s for i in range(3)]
        mie_ext = [mie[i] + abs_c[i] * abs_s for i in range(3)]
        ozone = [oz_c[i] * oz_s for i in range(3)]

        out: dict[str, Any] = {
            "planet": [
                round(bottom_r, 4),
                round(top_r, 4),
                round(float(atmo.get("mieAnisotropy", 0.8)), 4),
                round(float(atmo.get("multiScatteringFactor", 1.0)), 4),
            ],
            "rayleigh": [
                round(ray[0], 6),
                round(ray[1], 6),
                round(ray[2], 6),
                round(max(float(atmo.get("rayleighExponentialDistribution", 8.0)), 1e-3), 5),
            ],
            "mieScattering": [
                round(mie[0], 6),
                round(mie[1], 6),
                round(mie[2], 6),
                round(max(float(atmo.get("mieExponentialDistribution", 1.2)), 1e-3), 5),
            ],
            "mieExtinction": [round(mie_ext[0], 6), round(mie_ext[1], 6), round(mie_ext[2], 6)],
            "ozone": [
                round(ozone[0], 6),
                round(ozone[1], 6),
                round(ozone[2], 6),
                round(float(atmo.get("tentTipAltitude", 25.0)), 4),
            ],
            "ozoneTent": [
                round(float(atmo.get("tentTipValue", 0.0)), 4),
                round(max(float(atmo.get("tentWidth", 15.0)), 0.01), 4),
            ],
            "groundAlbedo": _rgb(atmo.get("groundAlbedo")) or [0.0, 0.0, 0.0],
            "illuminance": sky_illum,
            "distance": round(float(sky.get("skyDistance", 5000.0)), 2),
        }

        if sky.get("enableSunDisc"):
            disc_scale = (sun_int / math.pi) * lux_fac
            if disc_scale > 0.0:
                d_col = _rgb(sky.get("sunDiscColor")) or [1.0, 0.9, 0.75]
                d_dir = _towards_light_unity(_effect_pitch_yaw(light, "sunDisc"))
                d_rad = max(float(sky.get("sunDiscRadius", 0.05)), 0.0)
                out["sunDisc"] = {
                    "dir": [round(v, 6) for v in d_dir],
                    "color": [round(c * disc_scale, 5) for c in d_col],
                    "sharpness": round(8.0 * (d_rad ** 0.65), 5),
                    "ramp": round(float(sky.get("sunDiscRampIntensity", 0.4)), 4),
                }

        star = phase.get("starConfig") or {}
        if isinstance(star, dict) and star.get("enableNebula"):
            neb_rel = _resolve_tex_rel(star.get("nebulaMap"), tex_by_pid)
            if neb_rel:
                nt = _rgb(star.get("nebulaTint")) or [1.0, 1.0, 1.0]
                out["nebula"] = {
                    "rel": neb_rel,
                    "tint": [round(nt[0] * 2.0, 5), round(nt[1] * 2.0, 5), round(nt[2] * 2.0, 5)],
                    "rotation": round(math.radians(float(star.get("nebulaMapRotation", 0.0))), 5),
                    "planetMask": round(float(star.get("celestialNebulaConverage", 0.0)), 4),
                }
        if isinstance(star, dict) and star.get("enableStars"):
            st0 = _rgba(star.get("starsTint"), (1.0, 1.0, 1.0, 1.0))
            st1 = _rgba(star.get("starsTint1"), (1.0, 1.0, 1.0, 1.0))
            nt_raw = _rgba(star.get("nebulaTint"), (1.0, 1.0, 1.0, 1.0))
            mm = star.get("minMaxRange") if isinstance(star.get("minMaxRange"), dict) else {}
            dens_rel = _resolve_tex_rel(star.get("skyBoxStarRangeMap"), tex_by_pid)
            star_obj: dict[str, Any] = {
                "params": [
                    [
                        round(1.0 - float(star.get("starsDensity", 0.005)), 6),
                        round(float(star.get("starsExposure", 1.0)), 4),
                        round(float(star.get("starsTilling", 1.0)), 4),
                        round(float(star.get("starsFlickerSpeed", 0.0)), 4),
                    ],
                    [round(st0[0], 4), round(st0[1], 4), round(st0[2], 4), round(float(star.get("thresholdSoftness", 0.5)), 4)],
                    [round(st1[0], 4), round(st1[1], 4), round(st1[2], 4), round(float(star.get("starDensityMapMaskThres", 0.0)), 4)],
                    [
                        round(float(mm.get("x", 100.0)), 3),
                        round(float(mm.get("y", 1000.0)), 3),
                        round(float(star.get("cloudRingStarCoverage", 1.0)), 4),
                        round(float(star.get("skyBoxStarDensityMapRotation", 0.0)), 4),
                    ],
                    [
                        round(float(star.get("brightnessRandomSeed", 0.0)), 4),
                        round(float(star.get("debugMode", 0.0)), 4),
                        round(float(star.get("nebulaMapRotation", 0.0)), 4),
                        round(float(star.get("nebulaStarConverage", 0.0)), 4),
                    ],
                    [round(nt_raw[0], 4), round(nt_raw[1], 4), round(nt_raw[2], 4), round(float(star.get("starRingStarCoverage", 0.0)), 4)],
                    [
                        round(float(star.get("colorRandomSeed", 0.0)), 4),
                        round(float(star.get("distributionRandomSeed", 0.0)), 4),
                        round(float(star.get("celestialNebulaConverage", 0.0)), 4),
                        0.0,
                    ],
                ],
            }
            if dens_rel:
                star_obj["densityTex"] = dens_rel
            out["stars"] = star_obj

        cloud = phase.get("cloudConfig") or {}
        if isinstance(cloud, dict) and cloud.get("enable"):
            cloud_rel = _resolve_tex_rel(cloud.get("cloudTexture"), tex_by_pid)
            if cloud_rel:
                ct = _rgba(cloud.get("cloudTint"), (1.0, 1.0, 1.0, 0.5))
                br = (
                    (float(cloud.get("cloudBrightness", 1.0)) + sun_int / math.pi) * lux_fac
                    if cloud.get("lightAffectCloud")
                    else float(cloud.get("cloudAbsoluteBrightness", 1.0))
                )
                fade_a = float(cloud.get("cloudFadeAlpha", 1.0))
                c_scale = fade_a * br
                a_scale = fade_a * (br if cloud.get("brightnessAffectCloudAlpha") else 1.0)
                single = int(cloud.get("cloudTextureMode", 0) or 0) == 0
                out["cloud"] = {
                    "rel": cloud_rel,
                    "tint": [
                        round(ct[0] * c_scale, 5),
                        round(ct[1] * c_scale, 5),
                        round(ct[2] * c_scale, 5),
                        round(ct[3] * a_scale, 5),
                    ],
                    "contrast": round(float(cloud.get("cloudContrast", 1.0)), 4),
                    "opacity": [
                        round(float(cloud.get("cloudOpacityR", 1.0)) if single else 1.0, 4),
                        round(float(cloud.get("cloudOpacityG", 1.0)) if single else 1.0, 4),
                    ],
                    "singleChannel": 1 if single else 0,
                    "rotation": round(math.radians(float(cloud.get("rotation", 0.0))), 5),
                    "afterPlanets": 1 if cloud.get("drawCloudAfterPlanet") else 0,
                }

        celestial = phase.get("celestialConfig") or {}
        if isinstance(celestial, dict):
            moon_cfg = celestial.get("moonConfig")
            planets = []
            for key in ("planetConfig", "talosAlphaConfig"):
                pl = _sky_planet(celestial.get(key), moon_cfg, store, tex_by_pid)
                if pl:
                    planets.append(pl)
            if planets:
                out["planets"] = planets
            ray_pl = _ray_planet(celestial.get("advancedPlanetConfig"), light, store, tex_by_pid)
            if ray_pl:
                out["rayPlanet"] = ray_pl

        return out
    except (KeyError, TypeError, ValueError):
        return None


def _color_balance(temperature: float, tint: float) -> list[float]:
    t1 = temperature / 65.0
    t2 = tint / 65.0
    x = 0.31271 - t1 * (0.1 if t1 < 0.0 else 0.05)
    y = 2.87 * x - 3.0 * x * x - 0.27509507 + t2 * 0.05
    cap_x = x / y
    cap_z = (1.0 - x - y) / y
    l_val = 0.7328 * cap_x + 0.4296 - 0.1624 * cap_z
    m_val = -0.7036 * cap_x + 1.6975 + 0.0061 * cap_z
    s_val = 0.003 * cap_x + 0.0136 + 0.9834 * cap_z
    return [0.949237 / l_val, 1.03542 / m_val, 1.08728 / s_val]


def _tone_tint(c: list[float]) -> list[float]:
    offset = c[3] * (1.0 if c[3] < 0.0 else 4.0)
    return [
        max(0.0, _srgb_to_linear(c[0]) + offset),
        max(0.0, _srgb_to_linear(c[1]) + offset),
        max(0.0, _srgb_to_linear(c[2]) + offset),
    ]


def _luma709(c: list[float]) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _grading_look(phase: dict[str, Any]) -> dict[str, Any] | None:
    """Pack ``HGColorGradingConfig`` after ``color-grading.ts`` ``gradingLook``."""
    cg = phase.get("colorGradingConfig")
    if not isinstance(cg, dict):
        return None
    wb_on = bool(cg.get("whiteBalanceEnabled"))
    adj_on = bool(cg.get("colorAdjustmentsEnabled"))
    smh_on = bool(cg.get("shadowsMidtonesHighlightsEnabled"))
    lgg_on = bool(cg.get("liftGammaGainEnabled"))
    if not (wb_on or adj_on or smh_on or lgg_on):
        return None

    post_exp = 2.0 ** float(cg.get("colorAdjustmentsPostExposure", 0.0)) if adj_on else 1.0
    contrast = float(cg.get("colorAdjustmentsContrast", 0.0)) / 100.0 + 1.0 if adj_on else 1.0
    saturation = float(cg.get("colorAdjustmentsSaturation", 0.0)) / 100.0 + 1.0 if adj_on else 1.0
    hue_shift = float(cg.get("colorAdjustmentsHueShift", 0.0)) / 360.0 if adj_on else 0.0
    cf_raw = _rgba(cg.get("colorAdjustmentsColorFilter"), (1.0, 1.0, 1.0, 1.0)) if adj_on else [1.0, 1.0, 1.0, 1.0]
    color_filter = [_srgb_to_linear(cf_raw[0]), _srgb_to_linear(cf_raw[1]), _srgb_to_linear(cf_raw[2])]
    cb = _color_balance(
        float(cg.get("whiteBalanceTemperature", 0.0)) if wb_on else 0.0,
        float(cg.get("whiteBalanceTint", 0.0)) if wb_on else 0.0,
    )

    smh = cg.get("shadowsMidtonesHighlights") if smh_on and isinstance(cg.get("shadowsMidtonesHighlights"), dict) else {}
    shadows = _tone_tint(_rgba(smh.get("shadows"), (1.0, 1.0, 1.0, 0.0))) if smh_on else [1.0, 1.0, 1.0]
    midtones = _tone_tint(_rgba(smh.get("midtones"), (1.0, 1.0, 1.0, 0.0))) if smh_on else [1.0, 1.0, 1.0]
    highlights = _tone_tint(_rgba(smh.get("highlights"), (1.0, 1.0, 1.0, 0.0))) if smh_on else [1.0, 1.0, 1.0]
    limits = [
        float(smh.get("shadowsStart", 0.0)) if smh_on else 0.0,
        float(smh.get("shadowsEnd", 0.3)) if smh_on else 0.3,
        float(smh.get("highlightsStart", 0.55)) if smh_on else 0.55,
        float(smh.get("highlightsEnd", 1.0)) if smh_on else 1.0,
    ]

    lgg = cg.get("liftGammaGain") if lgg_on and isinstance(cg.get("liftGammaGain"), dict) else {}
    if lgg_on:
        lc_raw = _rgba(lgg.get("lift"), (1.0, 1.0, 1.0, 0.0))
        lc = [_srgb_to_linear(lc_raw[i]) * 0.15 for i in range(3)]
        ll = _luma709(lc)
        lift = [lc[i] - ll + lc_raw[3] for i in range(3)]

        gc_raw = _rgba(lgg.get("gamma"), (1.0, 1.0, 1.0, 0.0))
        gc = [_srgb_to_linear(gc_raw[i]) * 0.8 for i in range(3)]
        gl_lum = _luma709(gc)
        gw = gc_raw[3] + 1.0
        gamma = [1.0 / max(gc[i] - gl_lum + gw, 1e-3) for i in range(3)]

        gnc_raw = _rgba(lgg.get("gain"), (1.0, 1.0, 1.0, 0.0))
        gnc = [_srgb_to_linear(gnc_raw[i]) * 0.8 for i in range(3)]
        gn_lum = _luma709(gnc)
        gnw = gnc_raw[3] + 1.0
        gain = [gnc[i] - gn_lum + gnw for i in range(3)]
    else:
        lift = [0.0, 0.0, 0.0]
        gamma = [1.0, 1.0, 1.0]
        gain = [1.0, 1.0, 1.0]

    return {
        "exposure": round(post_exp, 5),
        "balance": [round(v, 5) for v in cb],
        "filter": [round(v, 5) for v in color_filter],
        "hueSatCon": [round(hue_shift, 5), round(saturation, 5), round(contrast, 5)],
        "shadows": [round(v, 5) for v in shadows],
        "midtones": [round(v, 5) for v in midtones],
        "highlights": [round(v, 5) for v in highlights],
        "limits": [round(v, 4) for v in limits],
        "lift": [round(v, 5) for v in lift],
        "gamma": [round(v, 5) for v in gamma],
        "gain": [round(v, 5) for v in gain],
    }


def _height_fog(phase: dict[str, Any]) -> dict[str, Any] | None:
    height = phase.get("heightFogConfig") or {}
    volumetric = phase.get("volumetricFogConfig") or {}
    light = phase.get("lightConfig") or {}
    if not height.get("enable"):
        return None
    use_volumetric = bool(volumetric.get("enable"))
    source = volumetric if use_volumetric else height
    try:
        layers = [
            [
                round(source["heightFogDensity"] * FOG_UNIT, 6),
                round(source["heightFogFalloff"] * FOG_UNIT, 6),
                round(source["heightFogStartHeight"], 3),
            ],
            [
                round(source["heightFogDensitySecond"] * FOG_UNIT, 6),
                round(source["heightFogFalloffSecond"] * FOG_UNIT, 6),
                round(source["heightFogStartHeightSecond"], 3),
            ],
        ]
        dir_col = _rgb(source.get("heightFogDirectionalInscattering")) or [0.0, 0.0, 0.0]
        dir_vec = _to_viewer_dir(
            _towards_light_unity(_effect_pitch_yaw(light, "heightFogDirectionalInscattering"))
        )
        return {
            "set": "volumetricFogConfig" if use_volumetric else "heightFogConfig",
            "layers": layers,
            "inscatter": _rgb(source.get("heightFogInscatter")),
            "maxOpacity": round(float(source.get("heightFogMaxOpacity", 1.0)), 4),
            "startDistance": round(float(source.get("heightFogStartDistance", 0.0)), 3),
            "startTransition": round(max(float(source.get("heightFogStartTransition", 0.001)), 1e-5), 5),
            "cutoffDistance": round(float(source.get("heightFogCutoffDistance", 1e5)), 3),
            "cutoffTransition": round(max(float(source.get("heightFogCutoffTransition", 0.001)), 1e-5), 5),
            "directional": dir_col,
            "directionalDirection": dir_vec,
            "directionalExponent": round(max(float(source.get("heightFogDirectionalInscatteringExponent", 4.0)), 0.1), 4),
            "directionalStartDistance": round(float(source.get("heightFogDirectionalInscatteringStartDistance", 0.0)), 3),
        }
    except (KeyError, TypeError):
        return None


def _auto_exposure(phase: dict[str, Any]) -> dict[str, Any] | None:
    """Pack ``HGAutoExposureConfig`` after ``exposure.ts`` ``autoExposureLook``."""
    ae = phase.get("autoExposureConfig")
    if not isinstance(ae, dict):
        return None

    def vec2(val: Any, fallback: tuple[float, float]) -> list[float]:
        if isinstance(val, dict) and "x" in val and "y" in val:
            return [round(float(val["x"]), 5), round(float(val["y"]), 5)]
        return [fallback[0], fallback[1]]

    return {
        "mode": "auto" if int(ae.get("autoExposureMode", 0) or 0) == 0 else "manual",
        "compensation": round(float(ae.get("autoExposureManualEvCompensationAuto", 0.0)), 5),
        "manualEv": round(float(ae.get("autoExposureManualEvCompensationManual", 0.0)), 5),
        "upSpeed": round(max(float(ae.get("autoExposureLerpUpSpeed", 1.0)), 0.05), 4),
        "downSpeed": round(max(float(ae.get("autoExposureLerpDownSpeed", 1.0)), 0.05), 4),
        "meteringRange": vec2(ae.get("autoExposureEv100Range"), (-8.0, 4.0)),
        "binRange": vec2(ae.get("autoExposureEv100HistogramRange"), (-8.0, 4.0)),
        "centerWeighted": 1 if int(ae.get("autoExposureMeteringMode", 0) or 0) == 1 else 0,
        "percentiles": vec2(ae.get("autoExposurePixelLuminanceRange"), (0.05, 0.95)),
        "evLimits": vec2(ae.get("autoExposureEvClampRange"), (0.0, 8.0)),
    }


def _light_shaft(phase: dict[str, Any]) -> dict[str, Any] | None:
    """Pack ``HGLightShaftConfig`` after ``derive.ts`` ``lightShaftLook``."""
    ls = phase.get("lightShaftConfig")
    if not isinstance(ls, dict) or not ls.get("enable"):
        return None
    light = phase.get("lightConfig") or {}
    return {
        "sunDir": _to_viewer_dir(_towards_light_unity(_effect_pitch_yaw(light, "lightShaft"))),
        "bloomScale": round(float(ls.get("bloomScale", 1.0)), 4),
        "threshold": round(float(ls.get("bloomThreshold", 1.0)), 4),
        "maxBrightness": round(float(ls.get("bloomMaxBrightness", 1.0)), 4),
        "tint": _rgb(ls.get("bloomTint")) or [1.0, 1.0, 1.0],
        "blurIntensity": round(float(ls.get("blurIntensity", 0.1)), 4),
        "occlusionDepthRange": round(float(ls.get("occlusionDepthRange", 100.0)), 2),
    }


def _shadow_look(phase: dict[str, Any], tex_by_pid: dict[str, list[str]] | None) -> dict[str, Any] | None:
    """Pack ``HGShadowConfig`` after ``derive.ts`` (``csmIntensity``, ``disableCsmBlendFactor``, ``csmRampTexture``)."""
    sh = phase.get("shadowConfig")
    if not isinstance(sh, dict):
        return None
    strength = float(sh.get("csmIntensity", 1.0))
    softness = float(sh.get("csmShadowSoftness", 0.01))
    override = float(sh.get("disableCsmBlendFactor", 0.0))
    attenuation = float(sh.get("csmSimulatedAttenuation", 0.0))
    ramp_rel = _resolve_tex_rel(sh.get("csmRampTexture"), tex_by_pid)
    out: dict[str, Any] = {
        "strength": round(strength, 4),
        "softness": round(softness, 5),
        "override": round(override, 4),
        "attenuation": round(attenuation, 4),
    }
    if ramp_rel:
        out["rampRel"] = ramp_rel
    return out


def _cloud_shadow_look(phase: dict[str, Any], tex_by_pid: dict[str, list[str]] | None) -> dict[str, Any] | None:
    """Pack ``cloudConfig.cloudShadowConfig`` after ``derive.ts`` ``cloudShadowLook`` (Unity coords)."""
    cloud = phase.get("cloudConfig")
    if not isinstance(cloud, dict) or not cloud.get("enable") or not cloud.get("enableCloudShadow"):
        return None
    cfg = cloud.get("cloudShadowConfig")
    if not isinstance(cfg, dict):
        return None
    rel = _resolve_tex_rel(cfg.get("cloudShadowTexture"), tex_by_pid)
    if not rel:
        return None
    light = phase.get("lightConfig") or {}
    py = _effect_pitch_yaw(light, "cloudShadow")
    factor = min(max(abs(math.cos(py[0] / 360.0)), 0.001), 1.0)
    u_travel = [-v for v in _towards_light_unity(py)]
    coverage = float(cfg.get("cloudShadowCoverage", 1.0))
    if coverage <= 1e-4:
        return None
    dist_scale = float(cfg.get("cloudShadowDistanceScale", 1.0))
    center_raw = cfg.get("cloudShadowEnvCenter") or {}
    cx = float(center_raw.get("x", 0.0)) if isinstance(center_raw, dict) else 0.0
    cy = float(center_raw.get("y", 0.0)) if isinstance(center_raw, dict) else 0.0
    cz = float(center_raw.get("z", 0.0)) if isinstance(center_raw, dict) else 0.0
    flow_dir = cfg.get("cloudShadowFlowDirection") or {}
    fx = float(flow_dir.get("x", 0.0)) if isinstance(flow_dir, dict) else 0.0
    fy = float(flow_dir.get("y", 0.0)) if isinstance(flow_dir, dict) else 0.0
    speed = float(cfg.get("cloudShadowFlowSpeed", 0.0))
    return {
        "rel": rel,
        "center": [round(cx, 3), round(cy, 3), round(cz, 3)],
        "scale": round(0.001 / coverage, 7),
        "flow": [round((fx * speed) / 1000.0, 6), round((fy * speed) / 1000.0, 6)],
        "alpha": round(float(cfg.get("cloudShadowAlpha", 0.5)), 4),
        "start": round(float(cfg.get("cloudShadowScaleStartDistance", 100.0)), 2),
        "end": round(float(cfg.get("cloudShadowScaleEndDistance", 500.0)), 2),
        "farScale": round(1.0 / max(dist_scale, 1e-4), 5),
        "projection": [round(u_travel[0] / factor, 6), round(u_travel[1] / factor, 6), round(u_travel[2] / factor, 6)],
    }


def _atmosphere_fog(phase: dict[str, Any]) -> dict[str, Any] | None:
    """noclip derive.ts atmosphereFogLook: packed as fog.wgsl reads it (colours raw)."""
    fog = phase.get("fogConfig") or {}
    atmosphere = phase.get("atmosphereConfig") or {}
    light = phase.get("lightConfig") or {}
    if not fog.get("enable"):
        return None
    try:
        sun_intensity = _exposed_sun_intensity(light)
        sun = [c * sun_intensity for c in _rgb(light["directColor"])]
        mie = [c * fog["mieScatteringScale"] for c in _rgb(fog["mieScattering"])]
        rayleigh_scale = fog["rayleighScatteringScale"]
        if rayleigh_scale < 0:
            rayleigh_scale = atmosphere["rayleighScatteringScale"]
        rayleigh = [c * rayleigh_scale for c in _rgb(fog["rayleighScattering"])]
        absorption = [c * atmosphere["mieAbsorptionScale"] for c in _rgb(atmosphere["mieAbsorption"])]
        extinction = [mie[i] + rayleigh[i] + absorption[i] for i in range(3)]
        ambient_in = [c * sun_intensity for c in _rgb(fog["inscatterAmbientColor"])]
        over = lambda c, i: c[i] / max(extinction[i], 1e-9)  # noqa: E731
        atmo_sun = _to_viewer_dir(_towards_light_unity(_effect_pitch_yaw(light, "atmosphere")))
        return {
            "sunDir": atmo_sun,
            "extinction": [round(v, 6) for v in extinction],
            "rayleigh": [round(over(rayleigh, i) * sun[i], 6) for i in range(3)],
            "mie": [round(over(mie, i) * sun[i], 6) for i in range(3)],
            "ambient": [
                round(ambient_in[i] * (rayleigh[i] + mie[i]) / max(extinction[i], 1e-9), 6)
                for i in range(3)
            ],
            "mieAnisotropy": round(float(fog["mieAnisotropy"]), 4),
            "startDistance": round(fog["startDistance"] * 0.001, 6),
            "distanceScale": round(fog["fallOffDistance"] * 0.001, 6),
            "fallOffHeight": round(float(fog["fallOffHeight"]), 3),
            "startHeight": round(float(fog["startHeight"]), 3),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _volumetric_fog(phase: dict[str, Any]) -> dict[str, Any] | None:
    """The froxel medium's lighting inputs (noclip derive.ts volumetricFogLook)."""
    volumetric = phase.get("volumetricFogConfig") or {}
    if not volumetric.get("enable"):
        return None
    light = phase.get("lightConfig") or {}
    try:
        sun_intensity = _exposed_sun_intensity(light)
        sun = [c * sun_intensity for c in _rgb(light["directColor"]) or [1.0, 1.0, 1.0]]
        sun_dir = _to_viewer_dir(_towards_light_unity(_effect_pitch_yaw(light, "atmosphere")))
    except (KeyError, TypeError, ValueError):
        sun = None
        sun_dir = None
    albedo = volumetric.get("volumetricFogAlbedo")
    if isinstance(albedo, dict):
        albedo = _rgb(albedo)
    elif isinstance(albedo, (int, float)):
        albedo = [float(albedo)] * 3
    out: dict[str, Any] = {
        "distance": float(volumetric.get("volumetricFogDistance", 0.0)),
        "startDistance": float(volumetric.get("volumetricFogStartDistance", 0.0)),
        "nearFadeIn": float(volumetric.get("volumetricFogNearFadeInDistance", 0.0)),
        "albedo": albedo or [1.0, 1.0, 1.0],
        "emissive": _rgb(volumetric.get("volumetricFogEmissive")) or [0.0, 0.0, 0.0],
        "extinctionScale": float(volumetric.get("volumetricFogExtinctionScale", 1.0)),
        "anisotropy": float(volumetric.get("volumetricFogScatteringDistribution", 0.0)),
        "directScale": float(volumetric.get("volumetricFogDirectLightingScatteringIntensity", 1.0)),
        "skyScale": float(volumetric.get("volumetricFogSkyLightingScatteringIntensity", 1.0)),
        "sun": [round(c, 4) for c in sun] if sun else None,
    }
    if sun_dir:
        out["sunDir"] = sun_dir
    return out


def _rain(phase: dict[str, Any]) -> dict[str, Any] | None:
    rain = phase.get("rainConfig")
    if not isinstance(rain, dict):
        return None

    def f(key: str) -> float:
        value = rain.get(key, 0)
        return float(value) if isinstance(value, (int, float)) else 0.0

    if not f("enableWetness") or f("wetness") <= 0:
        return None
    return {
        "wetness": f("wetness"),
        "basePorosity": f("wetnessBasePorosity"),
        "porosityFactor": f("wetnessPorosityFactor"),
        "range": 100.0,
        "farFactor": f("farSceneWetnessDistanceFactor"),
        "farWetness": f("farSceneWetnessValue"),
        "baseWetness": f("baseWetnessLevel"),
        "verticalWetness": f("verticalWetnessScalar"),
        "rippleThreshold": max(0.0, f("rippleRoughnessMaskThreshold")),
    }


def _lighting(phase: dict[str, Any]) -> dict[str, Any] | None:
    sky = phase.get("skyConfig") or {}
    light = phase.get("lightConfig") or {}
    sh = sky.get("skyAmbientSH")
    if not isinstance(sh, dict):
        return None
    try:
        coeffs = [round(float(sh[f"sh[{i:2d}]"]), 5) for i in range(27)]
    except (KeyError, TypeError, ValueError):
        return None
    iv_default = coeffs
    custom = sky.get("customIVDefaultSH")
    if sky.get("useCustomIVDefaultSH") and isinstance(custom, dict):
        try:
            iv_default = [round(float(custom[f"sh[{i:2d}]"]), 5) for i in range(27)]
        except (KeyError, TypeError, ValueError):
            iv_default = coeffs
    return {
        "skyAmbientSH": coeffs,
        "ivDefaultSH": iv_default,
        "skyDirectIntensity": float(sky.get("skyDirectIntensity", 1.0)),
        "indirectDiffuse": float(light.get("indirectDiffuseFactor", 1.0)),
        "indirectSpecular": float(light.get("indirectSpecularFactor", 1.0)),
    }


def _unity_trs_col_matrix(
    px: float, py: float, pz: float,
    rx_deg: float, ry_deg: float, rz_deg: float,
    sx: float, sy: float, sz: float,
) -> list[float]:
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)
    cx_r, sx_r = math.cos(rx), math.sin(rx)
    cy_r, sy_r = math.cos(ry), math.sin(ry)
    cz_r, sz_r = math.cos(rz), math.sin(rz)

    def xform(vx: float, vy: float, vz: float) -> tuple[float, float, float]:
        vx *= sx
        vy *= sy
        vz *= sz
        x1 = cz_r * vx - sz_r * vy
        y1 = sz_r * vx + cz_r * vy
        z1 = vz
        x2 = x1
        y2 = cx_r * y1 - sx_r * z1
        z2 = sx_r * y1 + cx_r * z1
        x3 = cy_r * x2 + sy_r * z2
        y3 = y2
        z3 = -sy_r * x2 + cy_r * z2
        return (x3, y3, z3)

    c0 = xform(1.0, 0.0, 0.0)
    c1 = xform(0.0, 1.0, 0.0)
    c2 = xform(0.0, 0.0, 1.0)
    return [
        c0[0], c0[1], c0[2], 0.0,
        c1[0], c1[1], c1[2], 0.0,
        c2[0], c2[1], c2[2], 0.0,
        px, py, pz, 1.0,
    ]


def _box_shape_from_col_matrix(m: list[float]) -> dict[str, Any] | None:
    """Convert a 4x4 column-major Unity world matrix into ``{kind: 'box', center, toBox, half, area}``."""
    sx = math.hypot(m[0], m[1], m[2])
    sy = math.hypot(m[4], m[5], m[6])
    sz = math.hypot(m[8], m[9], m[10])
    if sx <= 1e-4 or sy <= 1e-4 or sz <= 1e-4:
        return None
    ux = (m[0] / sx, m[1] / sx, m[2] / sx)
    uy = (m[4] / sy, m[5] / sy, m[6] / sy)
    uz = (m[8] / sz, m[9] / sz, m[10] / sz)
    return {
        "kind": "box",
        "center": [round(m[12], 3), round(m[13], 3), round(m[14], 3)],
        "toBox": [
            round(ux[0], 6), round(ux[1], 6), round(ux[2], 6),
            round(uy[0], 6), round(uy[1], 6), round(uy[2], 6),
            round(uz[0], 6), round(uz[1], 6), round(uz[2], 6),
        ],
        "half": [round(sx * 0.5, 3), round(sy * 0.5, 3), round(sz * 0.5, 3)],
        "area": round(sx * sz, 2),
    }


def _unit_cube_shape(
    pos: tuple[float, float, float],
    rot_deg: tuple[float, float, float],
    scale: tuple[float, float, float],
) -> dict[str, Any]:
    """Box volume inverse-rotation matrix and half extents in Unity world space (environment.ts unitCubeShape)."""
    rx, ry, rz = (math.radians(d) for d in rot_deg)
    cx_r, sx_r = math.cos(rx), math.sin(rx)
    cy_r, sy_r = math.cos(ry), math.sin(ry)
    cz_r, sz_r = math.cos(rz), math.sin(rz)

    def to_box(vx: float, vy: float, vz: float) -> tuple[float, float, float]:
        x, y, z = vx, vy, vz
        x, z = x * cy_r - z * sy_r, x * sy_r + z * cy_r
        y, z = y * cx_r + z * sx_r, -y * sx_r + z * cx_r
        x, y = x * cz_r + y * sz_r, -x * sz_r + y * cz_r
        return (x, y, z)

    c0 = to_box(1.0, 0.0, 0.0)
    c1 = to_box(0.0, 1.0, 0.0)
    c2 = to_box(0.0, 0.0, 1.0)
    hx = abs(scale[0]) * 0.5
    hy = abs(scale[1]) * 0.5
    hz = abs(scale[2]) * 0.5
    return {
        "kind": "box",
        "center": [round(v, 3) for v in pos],
        "toBox": [
            round(c0[0], 6), round(c1[0], 6), round(c2[0], 6),
            round(c0[1], 6), round(c1[1], 6), round(c2[1], 6),
            round(c0[2], 6), round(c1[2], 6), round(c2[2], 6),
        ],
        "half": [round(hx, 3), round(hy, 3), round(hz, 3)],
        "area": round(abs(scale[0] * scale[2]), 2),
    }


def _polygon_area(pts: tuple[tuple[float, float], ...]) -> float:
    twice = 0.0
    n = len(pts)
    for i in range(n):
        j = (i - 1) % n
        twice += pts[j][0] * pts[i][1] - pts[i][0] * pts[j][1]
    return abs(twice) * 0.5


def _volume_shape(vol: ChunkEnvironmentVolume) -> dict[str, Any] | None:
    vt = vol.volume_type
    if vt == VOL_GLOBAL:
        return {"kind": "global", "area": 1e18}
    if vt == VOL_BOX:
        if any(abs(s) <= 1e-4 for s in vol.scale):
            return None
        return _unit_cube_shape(vol.position, vol.rotation, vol.scale)
    if vt == VOL_SPHERE:
        r = max(abs(vol.scale[0]), abs(vol.scale[1]), abs(vol.scale[2])) * 0.5
        if r <= 1e-4:
            return None
        return {
            "kind": "sphere",
            "center": [round(v, 3) for v in vol.position],
            "radius": round(r, 3),
            "area": round(math.pi * r * r, 2),
        }
    if vt == VOL_CYLINDER:
        r = max(abs(vol.scale[0]), abs(vol.scale[2])) * 0.5
        hy = abs(vol.scale[1]) * 0.5
        if r <= 1e-4 or hy <= 1e-4:
            return None
        return {
            "kind": "cylinder",
            "center": [round(v, 3) for v in vol.position],
            "radius": round(r, 3),
            "halfY": round(hy, 3),
            "area": round(math.pi * r * r, 2),
        }
    if vt == VOL_POLY_AREA and vol.prism is not None and len(vol.prism.points) >= 3:
        bottom = vol.prism.position[1] + vol.prism.base_height_offset
        top = bottom + vol.prism.height
        return {
            "kind": "prism",
            "points": [[round(px, 3), round(pz, 3)] for px, pz in vol.prism.points],
            "bottom": round(bottom, 3),
            "top": round(top, 3),
            "center": [
                round(vol.prism.position[0], 3),
                round((bottom + top) * 0.5, 3),
                round(vol.prism.position[2], 3),
            ],
            "area": round(_polygon_area(vol.prism.points), 2),
        }
    return None


def _prefab_polyline_shape(
    poly: dict[str, Any] | None,
    inst_pos: tuple[float, float, float],
) -> dict[str, Any] | None:
    if not isinstance(poly, dict):
        return None
    pos_list = poly.get("m_posList")
    if not isinstance(pos_list, list) or len(pos_list) < 3:
        return None
    m_pos = poly.get("m_position") or {}
    px = float(m_pos.get("x", 0.0))
    py = float(m_pos.get("y", 0.0))
    pz = float(m_pos.get("z", 0.0))
    if abs(px) < 1e-4 and abs(py) < 1e-4 and abs(pz) < 1e-4:
        px, py, pz = inst_pos
    m_rot = poly.get("m_rotation") or {}
    theta = math.radians(float(m_rot.get("y", 0.0)))
    cos_y = math.cos(theta)
    sin_y = math.sin(theta)
    pts: list[tuple[float, float]] = []
    for p in pos_list:
        if not isinstance(p, dict):
            continue
        lx = float(p.get("x", 0.0))
        lz = float(p.get("y", 0.0))
        pts.append((px + lx * cos_y + lz * sin_y, pz - lx * sin_y + lz * cos_y))
    if len(pts) < 3:
        return None
    height = float(poly.get("m_height", 5.0))
    base_off = float(poly.get("m_baseHeightOffset", 0.0))
    bottom = py + base_off
    top = bottom + height
    return {
        "kind": "prism",
        "points": [[round(wx, 3), round(wz, 3)] for wx, wz in pts],
        "bottom": round(bottom, 3),
        "top": round(top, 3),
        "center": [round(px, 3), round((bottom + top) * 0.5, 3), round(pz, 3)],
        "area": round(_polygon_area(tuple(pts)), 2),
    }


def _prefab_env_volumes_by_container(store: Any) -> dict[str, list[dict[str, Any]]]:
    """Index enabled prefab ``HGEnvironmentVolume`` rows keyed by AssetBundle container path."""
    if not (
        hasattr(store, "iter_rows_by_script_path_id")
        and hasattr(store, "iter_rows_by_source_file")
        and hasattr(store, "rows_by_path_id")
    ):
        return {}
    cache_key = getattr(store, "path", id(store))
    cached = _PREFAB_ENV_VOLUMES_CACHE.get(cache_key)
    if cached is not None:
        return cached

    by_sf: dict[str, dict[int, Any]] = {}
    for row in store.iter_rows_by_script_path_id(HG_ENV_VOLUME_SCRIPT_PID, "MonoBehaviour"):
        if row.source_file:
            by_sf.setdefault(row.source_file, {})[int(row.path_id)] = row

    parsed_by_row: dict[tuple[str, int], dict[str, Any] | None] = {}

    def decode_row(sf: str, pid: int, fallback_stem: str) -> dict[str, Any] | None:
        key = (sf, pid)
        if key in parsed_by_row:
            return parsed_by_row[key]
        row = by_sf[sf][pid]
        payload = store.read_json("MonoBehaviour", row.name)
        if not int(payload.get("m_Enabled", 1)):
            parsed_by_row[key] = None
            return None
        phase_pid = int((payload.get("_envPhase") or {}).get("m_PathID") or 0)
        if not phase_pid:
            parsed_by_row[key] = None
            return None
        phase_rows = [r for r in store.rows_by_path_id(phase_pid) if r.type == "MonoBehaviour"]
        if not phase_rows:
            parsed_by_row[key] = None
            return None
        phase_payload = store.read_json("MonoBehaviour", phase_rows[0].name)
        phase_name = str(phase_payload.get("m_Name") or phase_rows[0].object_name or phase_rows[0].name)
        target_name = str(payload.get("m_Name") or "").strip()
        if not target_name:
            for ref in (payload.get("$animestudio") or {}).get("pptrReferences") or ():
                if isinstance(ref, dict) and ref.get("path") == "$.m_GameObject" and ref.get("targetName"):
                    target_name = str(ref["targetName"]).strip()
                    break
        if not target_name:
            target_name = fallback_stem
        item = {
            "pathId": pid,
            "goPid": int((payload.get("m_GameObject") or {}).get("m_PathID") or 0),
            "name": target_name,
            "volumeType": int(payload.get("_volumeType", 0)),
            "blendMode": int(payload.get("_blendMode", 0)),
            "priority": float(payload.get("_priority", 0.0)),
            "blendDistance": float(payload.get("_blendDistance", 0.0)),
            "polyLineShape": payload.get("_polyLineShape"),
            "phaseName": phase_name,
            "phasePayload": phase_payload,
        }
        parsed_by_row[key] = item
        return item

    out: dict[str, list[dict[str, Any]]] = {}
    for sf, pid_map in by_sf.items():
        ab_rows = [r for r in store.iter_rows_by_source_file(sf) if r.type == "AssetBundle"]
        for ab in ab_rows:
            ab_json = store.read_json("AssetBundle", ab.name)
            preload = ab_json.get("m_PreloadTable") or []
            for entry in ab_json.get("m_Container") or ():
                if not isinstance(entry, dict):
                    continue
                ckey = str(entry.get("Key") or "").casefold()
                if not ckey or "/levelseq/" in ckey:
                    continue
                val = entry.get("Value") or {}
                p_idx = int(val.get("preloadIndex", 0))
                p_cnt = int(val.get("preloadSize", 0))
                seen_pids: set[int] = set()
                fallback_stem = Path(ckey).stem
                for pref in preload[p_idx : p_idx + p_cnt]:
                    if not isinstance(pref, dict) or int(pref.get("m_FileID", -1)) != 0:
                        continue
                    mpid = int(pref.get("m_PathID") or 0)
                    if mpid in pid_map and mpid not in seen_pids:
                        seen_pids.add(mpid)
                        decoded = decode_row(sf, mpid, fallback_stem)
                        if decoded is not None:
                            out.setdefault(ckey, []).append(decoded)

    _PREFAB_ENV_VOLUMES_CACHE[cache_key] = out
    return out


def _active_output_keys(raw_phase: dict[str, Any]) -> list[str]:
    """Return output entry keys driven by ``m_active == 1`` sections on ``raw_phase`` itself."""
    def on(sec: str) -> bool:
        d = raw_phase.get(sec)
        return isinstance(d, dict) and d.get("m_active") not in (0, False, None)

    keys: list[str] = []
    if on("heightFogConfig") or on("volumetricFogConfig"):
        keys.append("heightFog")
    if on("volumetricFogConfig"):
        keys.append("volumetricFog")
    if on("fogConfig") or on("atmosphereConfig") or on("lightConfig"):
        keys.append("atmosphereFog")
    if on("skyConfig") or on("lightConfig"):
        keys.append("lighting")
    if on("lightConfig"):
        keys.append("sun")
    if on("atmosphereConfig") or on("skyConfig") or on("starConfig") or on("cloudConfig") or on("celestialConfig"):
        keys.append("sky")
    if on("colorGradingConfig"):
        keys.append("grading")
    if on("autoExposureConfig"):
        keys.append("autoExposure")
    if on("lightShaftConfig"):
        keys.append("lightShaft")
    if on("rainConfig"):
        keys.append("rain")
    if on("shadowConfig"):
        keys.append("shadow")
    if on("cloudConfig") or on("lightConfig"):
        keys.append("cloudShadow")
    return keys


def _pack_phase_entry(
    name: str,
    phase: dict[str, Any],
    store: Any = None,
    tex_by_pid: dict[str, list[str]] | None = None,
    raw_phase: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    fog = _height_fog(phase)
    sun = _sun_look(phase)
    sky = _sky_look(phase, store, tex_by_pid)
    lighting = _lighting(phase)
    if not (fog or sun or sky or lighting):
        return None
    entry: dict[str, Any] = {"name": name}
    if fog:
        entry["heightFog"] = fog
    atmosphere = _atmosphere_fog(phase)
    if atmosphere:
        entry["atmosphereFog"] = atmosphere
    volumetric = _volumetric_fog(phase)
    if volumetric:
        entry["volumetricFog"] = volumetric
    if lighting:
        entry["lighting"] = lighting
    if sun:
        entry["sun"] = sun
    if sky:
        entry["sky"] = sky
    grading = _grading_look(phase)
    if grading:
        entry["grading"] = grading
    auto_exp = _auto_exposure(phase)
    if auto_exp:
        entry["autoExposure"] = auto_exp
    light_shaft = _light_shaft(phase)
    if light_shaft:
        entry["lightShaft"] = light_shaft
    rain = _rain(phase)
    if rain:
        entry["rain"] = rain
    shadow = _shadow_look(phase, tex_by_pid)
    if shadow:
        entry["shadow"] = shadow
    cloud_shadow = _cloud_shadow_look(phase, tex_by_pid)
    if cloud_shadow:
        entry["cloudShadow"] = cloud_shadow
    if raw_phase is not None:
        entry["activeKeys"] = _active_output_keys(raw_phase)
    return entry


def environment_candidates(
    store: Any,
    level: str,
    *,
    layout: Any = None,
    catalog: Any = None,
    tex_by_pid: dict[str, list[str]] | None = None,
    dyn_index: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Publish ``{"phases": [...], "volumes": [...], "default": name}`` for ``level``."""
    raw_phases: dict[str, dict[str, Any]] = {}

    # 1. Fast indexed prefix lookup for Env_<level>_* MonoBehaviours
    prefix = f"Env_{level}_"
    if hasattr(store, "rows"):
        rows_iter = store.rows("MonoBehaviour", f"{prefix}*")
    elif hasattr(store, "iter_rows"):
        rows_iter = (r for r in store.iter_rows("MonoBehaviour") if r.name.startswith(prefix))
    else:
        rows_iter = ()
    for row in rows_iter:
        if not row.name.startswith(prefix):
            continue
        payload = store.read_json("MonoBehaviour", row.name)
        pname = str(payload.get("m_Name") or row.name)
        raw_phases.setdefault(pname, payload)

    # 2. Decode exact spatial HGEnvironmentVolumes from InitChunkData + StreamingChunkData
    chunk_vols: list[ChunkEnvironmentVolume] = []
    if layout is not None and catalog is not None:
        stream_dir = Path(layout.raw) / "Streaming" / "PC" / level / "Streaming"
        chunk_vols = read_level_environment_volumes(stream_dir)
        for vol in chunk_vols:
            if vol.env_phase_hash is None:
                continue
            phase_path = catalog.lookup(vol.env_phase_hash)
            if not phase_path:
                continue
            pname = Path(phase_path).stem
            if pname not in raw_phases and hasattr(store, "rows_by_object_name"):
                mrows = store.rows_by_object_name("MonoBehaviour", pname)
                if mrows:
                    payload = store.read_json("MonoBehaviour", mrows[0].name)
                    raw_phases[str(payload.get("m_Name") or pname)] = payload

    # Collect unconditional Global volume phases in ascending priority order (so Env_Migrated_gvp_*
    # global volumes stack their m_active==1 colorGrading/autoExposure sections into the baseline)
    global_stack: list[tuple[float, int, str]] = []
    published_volumes: list[dict[str, Any]] = []
    for vol in chunk_vols:
        if vol.env_phase_hash is None or catalog is None:
            continue
        phase_path = catalog.lookup(vol.env_phase_hash)
        if not phase_path:
            continue
        pname = Path(phase_path).stem
        if pname not in raw_phases:
            continue
        shape = _volume_shape(vol)
        if shape is None:
            continue
        if vol.volume_type == VOL_GLOBAL and not vol.scene_states:
            global_stack.append((float(vol.priority), int(vol.entity_id), pname))
        v_row: dict[str, Any] = {
            "id": vol.entity_id,
            "name": vol.name.split("#", 1)[0],
            "phase": pname,
            "priority": round(vol.priority, 3),
            "blendMode": int(vol.blend_mode),
            "blendDistance": round(vol.blend_distance, 3),
            "shape": shape,
        }
        if vol.scene_states:
            v_row["sceneStates"] = list(vol.scene_states)
        published_volumes.append(v_row)

    # 3. Decode DynamicStreaming FBDynamicSceneModel prefab HGEnvironmentVolume placements
    if layout is not None and catalog is not None:
        ddir = Path(layout.raw) / "DynamicStreaming" / "PC" / "Scene" / level
        if ddir.is_dir():
            prefab_map = _prefab_env_volumes_by_container(store)
            if prefab_map:
                mod_ctrl = (dyn_index or {}).get("modelControl") or {}
                mod_standin = (dyn_index or {}).get("modelStandIn") or set()
                pending_prefab_vols: list[tuple[str, list[dict[str, Any]], tuple[float, ...], tuple[float, ...], int | None]] = []
                used_containers: set[str] = set()
                for mpath in sorted(ddir.glob("fb_main_*.bytes")):
                    try:
                        raw = mpath.read_bytes()
                        root = dyn_root_layout(raw)
                        grid_vec, grid_cnt = dyn_vector(raw, root, 3)
                    except (OSError, ValueError):
                        continue
                    for g_idx in range(grid_cnt):
                        slot = grid_vec + g_idx * 4
                        try:
                            tbl = dyn_table_layout(raw, slot + dyn_u32(raw, slot))
                            uid_addr = dyn_field_span(raw, tbl, 0, 4)
                            grid_id = dyn_u32(raw, uid_addr) if uid_addr is not None else 0
                            body, cnt, _ = dyn_bounded_vector(raw, tbl, DYN_MODEL_GRID_FIELD, DYN_MODEL_STRIDE)
                        except ValueError:
                            continue
                        for r_idx in range(cnt):
                            m_key = (mpath.name, grid_id, r_idx)
                            if m_key in mod_standin:
                                continue
                            off = body + r_idx * DYN_MODEL_STRIDE
                            path_hash = struct.unpack_from("<Q", raw, off + 64)[0]
                            prefab_path = catalog.lookup(path_hash)
                            if not prefab_path:
                                continue
                            p_case = prefab_path.casefold()
                            vdefs = prefab_map.get(p_case)
                            if not vdefs:
                                continue
                            trs9 = struct.unpack_from("<9f", raw, off + 16)
                            vis4 = struct.unpack_from("<4f", raw, off + 72)
                            c_idx = mod_ctrl.get(m_key)
                            used_containers.add(p_case)
                            pending_prefab_vols.append((p_case, vdefs, trs9, vis4, c_idx))

                prefab_transforms = resolve_envvolume_prefab_transforms(
                    layout,
                    used_containers,
                    OUT_DIR / "_build" / "envvolume_prefab_transforms.json",
                )
                prefab_seq = 0
                for p_case, vdefs, trs9, vis4, c_idx in pending_prefab_vols:
                    px, py, pz, rx, ry, rz, sx, sy, sz = trs9
                    vis_cx, vis_cy, vis_cz, vis_cull = vis4
                    u_root = _unity_trs_col_matrix(px, py, pz, rx, ry, rz, sx, sy, sz)
                    bundle_gos = prefab_transforms.get(p_case)
                    for vdef in vdefs:
                        go_pid = int(vdef.get("goPid") or 0)
                        local_mat: list[float] | None = None
                        if bundle_gos:
                            if go_pid and str(go_pid) not in bundle_gos:
                                # GameObject is inactive inside the prefab hierarchy
                                continue
                            if go_pid and str(go_pid) in bundle_gos:
                                local_mat = bundle_gos[str(go_pid)]["localMatrix"]
                        world_mat = col_mat4_mul(u_root, local_mat) if local_mat is not None else u_root
                        pname = vdef["phaseName"]
                        raw_phases.setdefault(pname, vdef["phasePayload"])
                        vt = vdef["volumeType"]
                        if vt == VOL_GLOBAL:
                            shape: dict[str, Any] | None = {
                                "kind": "global",
                                "area": 1e18,
                                "center": [round(world_mat[12], 3), round(world_mat[13], 3), round(world_mat[14], 3)],
                            }
                            if c_idx is None:
                                global_stack.append((float(vdef["priority"]), 900_000_000 + prefab_seq + 1, pname))
                        elif vt == VOL_POLY_AREA:
                            shape = _prefab_polyline_shape(vdef["polyLineShape"], (px, py, pz))
                        elif vt == VOL_BOX and local_mat is not None:
                            shape = _box_shape_from_col_matrix(world_mat)
                        elif vt == VOL_SPHERE and local_mat is not None:
                            wsx = math.hypot(world_mat[0], world_mat[1], world_mat[2])
                            wsy = math.hypot(world_mat[4], world_mat[5], world_mat[6])
                            wsz = math.hypot(world_mat[8], world_mat[9], world_mat[10])
                            sr = max(wsx, wsy, wsz) * 0.5
                            shape = (
                                {
                                    "kind": "sphere",
                                    "center": [round(world_mat[12], 3), round(world_mat[13], 3), round(world_mat[14], 3)],
                                    "radius": round(sr, 3),
                                    "area": round(math.pi * sr * sr, 2),
                                }
                                if sr > 1e-4
                                else None
                            )
                        elif vt == VOL_CYLINDER and local_mat is not None:
                            wsx = math.hypot(world_mat[0], world_mat[1], world_mat[2])
                            wsy = math.hypot(world_mat[4], world_mat[5], world_mat[6])
                            wsz = math.hypot(world_mat[8], world_mat[9], world_mat[10])
                            cr = max(wsx, wsz) * 0.5
                            chy = wsy * 0.5
                            shape = (
                                {
                                    "kind": "cylinder",
                                    "center": [round(world_mat[12], 3), round(world_mat[13], 3), round(world_mat[14], 3)],
                                    "radius": round(cr, 3),
                                    "halfY": round(chy, 3),
                                    "area": round(math.pi * cr * cr, 2),
                                }
                                if cr > 1e-4 and chy > 1e-4
                                else None
                            )
                        else:
                            r = max(abs(vis_cull) * 0.3, 12.0)
                            shape = {
                                "kind": "sphere",
                                "center": [round(vis_cx, 3), round(vis_cy, 3), round(vis_cz, 3)],
                                "radius": round(r, 3),
                                "area": round(math.pi * r * r, 2),
                            }
                        if shape is None:
                            continue
                        prefab_seq += 1
                        pv_row: dict[str, Any] = {
                            "id": 900_000_000 + prefab_seq,
                            "name": vdef["name"],
                            "phase": pname,
                            "priority": round(vdef["priority"], 3),
                            "blendMode": int(vdef.get("blendMode", 0)),
                            "blendDistance": round(vdef["blendDistance"], 3),
                            "shape": shape,
                            "prefab": True,
                        }
                        if c_idx is not None:
                            pv_row["dc"] = int(c_idx)
                        published_volumes.append(pv_row)

    global_stack.sort(key=lambda item: (item[0], item[1]))
    global_phase_name: str | None = global_stack[-1][2] if global_stack else None
    global_payload: dict[str, Any] | None = None
    for _prio, _eid, gp_name in global_stack:
        gp = raw_phases.get(gp_name)
        if not gp:
            continue
        if global_payload is None:
            global_payload = dict(gp)
        else:
            for sec in ENVIRONMENT_SECTIONS:
                raw_sec = gp.get(sec)
                if isinstance(raw_sec, dict) and raw_sec.get("m_active") not in (0, False, None):
                    global_payload[sec] = raw_sec

    phases: list[dict[str, Any]] = []
    valid_phase_names: set[str] = set()
    for pname in sorted(raw_phases):
        raw_p = raw_phases[pname]
        composed = _compose_with_global(raw_p, global_payload)
        entry = _pack_phase_entry(pname, composed, store, tex_by_pid, raw_phase=raw_p)
        if entry:
            phases.append(entry)
            valid_phase_names.add(pname)

    if not phases:
        return None

    published_volumes = [v for v in published_volumes if v["phase"] in valid_phase_names]
    # Sort volumes in stacking order (lowest priority / largest footprint first, highest priority last)
    published_volumes.sort(
        key=lambda v: (
            0 if v["shape"]["kind"] == "global" else 1,
            float(v["priority"]),
            -float(v["shape"].get("area", 0.0)),
            int(v["id"]),
        )
    )

    default = (
        global_phase_name
        if global_phase_name in valid_phase_names
        else next(
            (p["name"] for p in phases if not any(t in p["name"].lower() for t in LOCAL_TOKENS)),
            phases[0]["name"],
        )
    )
    result: dict[str, Any] = {"phases": phases, "default": default}
    if published_volumes:
        result["volumes"] = published_volumes
    return result
