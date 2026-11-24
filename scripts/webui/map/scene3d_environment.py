"""Height-fog candidates for the Map 3D scene from name-matched environment phases.

Read after endfield-noclip (0BSD) ``docs/game-data/environment.md`` and
``docs/game-data/sky-and-fog.md#fog`` plus ``packages/viewer/src/environment/
derive.ts`` (``heightFogLook``, ``FOG_UNIT`` 0.1). The game blends
``HGEnvironmentVolume`` phases at runtime; the volume -> phase references sit
in StreamingChunkData that is not decoded here, so this module only lists the
``Env_<level>_*`` MonoBehaviour phases whose names carry the level id
(``conditional``: name join, no placement or priority).

Each candidate exports noclip's packed two-layer height fog. While
``volumetricFogConfig.enable`` is set (PC path) the layer parameters come from
the volumetric section's own height-fog set and on/off from
``heightFogConfig.enable`` (sky-and-fog.md). The atmosphere (distance) fog
is packed as derive.ts ``atmosphereFogLook`` does (raw colours times the
phase's pre-exposed sun, ``directLux / (1.2 * 2^directEV100)``). The
volumetric (froxel) medium's range, albedo, emission and light scales are
exported as ``volumetricFog`` (derive.ts ``volumetricFogLook``); the viewer
integrates it analytically instead of with froxels. Directional inscatter,
flow noise and the phase's light direction are not exported.
"""

from __future__ import annotations

from typing import Any

FOG_UNIT = 0.1
# Phases for local gate volumes are named after the gate; they are listed but
# not chosen as the default (a name rule, recorded as such in the evidence).
LOCAL_TOKENS = ("gate", "gata")


def _rgb(value: Any) -> list[float] | None:
    if not isinstance(value, dict) or "r" not in value:
        return None
    return [round(float(value[c]), 4) for c in "rgb"]


def _height_fog(phase: dict[str, Any]) -> dict[str, Any] | None:
    height = phase.get("heightFogConfig") or {}
    volumetric = phase.get("volumetricFogConfig") or {}
    if not height.get("enable"):
        return None
    use_volumetric = bool(volumetric.get("enable"))
    source = volumetric if use_volumetric else height
    try:
        layers = [
            [round(source["heightFogDensity"] * FOG_UNIT, 6), round(source["heightFogFalloff"] * FOG_UNIT, 6),
             round(source["heightFogStartHeight"], 3)],
            [round(source["heightFogDensitySecond"] * FOG_UNIT, 6),
             round(source["heightFogFalloffSecond"] * FOG_UNIT, 6),
             round(source["heightFogStartHeightSecond"], 3)],
        ]
        return {
            "set": "volumetricFogConfig" if use_volumetric else "heightFogConfig",
            "layers": layers,
            "inscatter": _rgb(source.get("heightFogInscatter")),
            "maxOpacity": round(float(source.get("heightFogMaxOpacity", 1.0)), 4),
            "startDistance": round(float(source.get("heightFogStartDistance", 0.0)), 3),
            "cutoffDistance": round(float(source.get("heightFogCutoffDistance", 1e5)), 3),
        }
    except (KeyError, TypeError):
        return None


def _atmosphere_fog(phase: dict[str, Any]) -> dict[str, Any] | None:
    """noclip derive.ts atmosphereFogLook: packed as fog.wgsl reads it (colours raw)."""
    fog = phase.get("fogConfig") or {}
    atmosphere = phase.get("atmosphereConfig") or {}
    light = phase.get("lightConfig") or {}
    if not fog.get("enable"):
        return None
    try:
        # noclip sun.ts exposedSunIntensity: directLux / (1.2 * 2^directEV100).
        sun_intensity = float(light["directLux"]) / (1.2 * 2 ** float(light["directEV100"]))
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
        return {
            "extinction": [round(v, 6) for v in extinction],
            "rayleigh": [round(over(rayleigh, i) * sun[i], 6) for i in range(3)],
            "mie": [round(over(mie, i) * sun[i], 6) for i in range(3)],
            "ambient": [round(ambient_in[i] * (rayleigh[i] + mie[i]) / max(extinction[i], 1e-9), 6)
                        for i in range(3)],
            "mieAnisotropy": round(float(fog["mieAnisotropy"]), 4),
            "startDistance": round(fog["startDistance"] * 0.001, 6),
            "distanceScale": round(fog["fallOffDistance"] * 0.001, 6),
            "fallOffHeight": round(float(fog["fallOffHeight"]), 3),
            "startHeight": round(float(fog["startHeight"]), 3),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _volumetric_fog(phase: dict[str, Any]) -> dict[str, Any] | None:
    """The froxel medium's lighting inputs (noclip derive.ts volumetricFogLook).

    noclip fills the first ``volumetricFogDistance`` metres of every view ray
    with a froxel medium (render/sky/volumetric-fog.wgsl): extinction is the
    height-fog density times ``extinctionScale``, in-scatter is
    ``albedo * (sun * directScale * phase(g) + skySH * skyScale / PI) + emissive``.
    The raw ``heightFogInscatter`` colour only lights the ray past that range
    (fog.wgsl ``fog_over``). Returned colours are already pre-exposed: the sun
    is ``directColor * directLux / (1.2 * 2^directEV100)``; the viewer supplies
    the sky term from the ambient SH it already lights surfaces with.
    """
    volumetric = phase.get("volumetricFogConfig") or {}
    if not volumetric.get("enable"):
        return None
    light = phase.get("lightConfig") or {}
    try:
        sun_intensity = float(light["directLux"]) / (1.2 * 2 ** float(light["directEV100"]))
        sun = [c * sun_intensity for c in _rgb(light["directColor"]) or [1.0, 1.0, 1.0]]
    except (KeyError, TypeError, ValueError):
        sun = None
    albedo = volumetric.get("volumetricFogAlbedo")
    if isinstance(albedo, dict):
        albedo = _rgb(albedo)
    elif isinstance(albedo, (int, float)):
        albedo = [float(albedo)] * 3
    return {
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


def _rain(phase: dict) -> dict | None:
    """The phase's rain wetness, packed after endfield-noclip environment/wetness.ts.

    Only the wetness part is published: the viewer has no rain occlusion map (all
    surfaces count as open to the sky), and standing water needs a ripple
    threshold above 0, which the Wuling phases do not set.
    """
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
    """The phase's sky ambient SH and indirect factors (noclip derive.ts).

    ``skyConfig.skyAmbientSH`` is a Unity ``SphericalHarmonicsL2`` stored as
    keys ``sh[ 0]``..``sh[26]`` (channel-major R0-8, G9-17, B18-26). noclip
    scales it by ``indirectDiffuseFactor`` and evaluates ShadeSH9
    (``shaderSh``); ``indirectSpecularFactor`` scales the sky reflection.
    The coefficients are exported raw; the viewer packs and scales them.
    """
    sky = phase.get("skyConfig") or {}
    light = phase.get("lightConfig") or {}
    sh = sky.get("skyAmbientSH")
    if not isinstance(sh, dict):
        return None
    try:
        coeffs = [round(float(sh[f"sh[{i:2d}]"]), 5) for i in range(27)]
    except (KeyError, TypeError, ValueError):
        return None
    # _IVDefaultSHAr/g/b (noclip derive.ts ivDefaultSh): the irradiance volume's
    # sky fallback, customIVDefaultSH when useCustomIVDefaultSH is set.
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


def environment_candidates(store, level: str) -> dict[str, Any] | None:
    """{"phases": [...], "default": name or None} for ``Env_<level>_*`` phases."""
    prefix = f"Env_{level}_"
    phases = []
    for row in store.iter_rows("MonoBehaviour"):
        if not row.name.startswith(prefix):
            continue
        payload = store.read_json("MonoBehaviour", row.name)
        name = payload.get("m_Name") or row.name
        fog = _height_fog(payload)
        if fog:
            entry = {"name": name, "heightFog": fog}
            atmosphere = _atmosphere_fog(payload)
            if atmosphere:
                entry["atmosphereFog"] = atmosphere
            volumetric = _volumetric_fog(payload)
            if volumetric:
                entry["volumetricFog"] = volumetric
            lighting = _lighting(payload)
            if lighting:
                entry["lighting"] = lighting
            rain = _rain(payload)
            if rain:
                entry["rain"] = rain
            phases.append(entry)
    if not phases:
        return None
    phases.sort(key=lambda item: item["name"])
    default = next((p["name"] for p in phases if not any(t in p["name"].lower() for t in LOCAL_TOKENS)), None)
    return {"phases": phases, "default": default}
