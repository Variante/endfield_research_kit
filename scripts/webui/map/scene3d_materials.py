"""Classify an exported HGRP Material for the Map page's 3D scene viewer.

The family table and the render-state rules are reimplemented from
endfield-noclip (0BSD, https://github.com/mary-ext/endfield-noclip):
``packages/extractor/src/game/materials/material-classify.ts`` (``FAMILIES``,
``classifyHgrpMaterial``) and the texture-layout notes in
``docs/game-data/materials.md``. The viewer "look" a family is drawn with
follows ``packages/viewer/src/looks/material-looks.ts``.

Evidence boundary:

* the shader name comes from the material's ``m_Shader`` PathID joined to the
  one Shader row the asset maps list for it (``conditional``: the PPtr FileID
  is not checked, see ``scan_asset_map_shaders``);
* the family is a regex over that shader name (``conditional`` on the name);
* render state (queue, blend factors, alpha test, cull, depth write, texture
  layout) is read from the material's saved properties and keywords. noclip
  counts only properties the shader declares; the exported Shader objects are
  absent, so a stale saved property of a previous shader can leak in here
  (``conditional``);
* the look is a viewer drawing route, not a claim about the game's shader:
  ``lit`` approximates HGRP Lit, ``mist`` the FogSimple/CloudCard cards,
  ``unlit`` MattePainting, and ``hidden`` marks families this viewer does not
  draw (volumetric light beams, VFX, water) rather than drawing them wrongly.
"""

from __future__ import annotations

import math

import re
from typing import Any, Callable

from scripts.webui.map.scene3d_common import srgb_to_linear as _srgb_to_linear

FAMILIES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), family)
    for pattern, family in (
        (r"^HGRP/Lit$", "lit"),
        (r"^HGRP/LitTransparent$", "litTransparent"),
        (r"^HGRP/LitEffect$", "litEffect"),
        (r"^Hidden/HGRP/LitEffectBlend$", "litEffect"),
        (r"^HGRP/LitForward$", "litForward"),
        (r"^HGRP/Factory/LitFactory", "litEffect"),
        (r"^HGRP/Factory/FactoryLeaf", "leaf"),
        (r"^HGRP/Foliage/Leaf$", "leaf"),
        (r"^HGRP/Foliage/Trunk$", "trunk"),
        (r"^HGRP/Foliage/Grass$", "grass"),
        (r"^HGRP/Foliage/Glow$", "foliageGlow"),
        (r"^HGRP/Foliage/MushroomAnimation$", "mushroom"),
        (r"^HGRP/Foliage/.*card\s*mesh\s*lod$", "cardMesh"),
        (r"^HGRP/FogSimple$", "fogSimple"),
        (r"^HGRP/CloudCard$", "cloudCard"),
        (r"^HGRP/WaterProxy$", "waterProxy"),
        (r"^HGRP/WaterDecal$", "waterDecal"),
        (r"^HGRP/Effect/VFXWaterDitherAlpha$", "vfxDitherAlpha"),
        (r"water", "water"),
        (r"decal", "decal"),
        (r"^HGRP/Effect/VFXBase", "vfxBase"),
        (r"^HGRP/Effect/VFXAdvance", "vfxAdvance"),
        (r"^HGRP/CharacterNPR_VFX$", "vfxAdvance"),
        (r"^HGRP/CharacterNPR", "characterNpr"),
        (r"^HGRP/Effect/VFXRefract", "vfxRefract"),
        (r"^HGRP/Effect/VFXDitherAlpha", "vfxDitherAlpha"),
        (r"^HGRP/Effect/VFXSmoke_SixWay$", "vfxSmokeSixWay"),
        (r"FakeVolumeFog", "vfxFakeVolumeFog"),
        (r"^Hidden/VLB_", "volumetricBeam"),
        (r"terrain", "terrain"),
        (r"hlod", "hlod"),
        (r"^HGRP/MattePainting$", "mattePainting"),
        (r"^HGRP/(?:Erosion(?:Dynamic)?|SludgeV2)$", "erosion"),
    )
)

# Families drawn through the lit route (noclip draws LitEffect "as Lit").
# Note: `decal` (`HGRP/DecalLit`, `HGRP/WetnessDecal`, `HGRP/Effect/VFXDecal`) uses unit
# `Cube.fbx` deferred depth-projection volumes (often binding channel-packed R/G/B masks like
# `T_fx_flow_605_D`); without a deferred GBuffer depth pass they must stay `hidden`, whereas
# surface-hugging mesh decals (`M_mdecal_*`, `M_meshdecal_*`) use `HGRP/Lit` (`family == "lit"`).
LIT_FAMILIES = frozenset({"lit", "litTransparent", "litEffect", "litForward", "characterNpr", "leaf", "trunk", "grass",
                          "foliageGlow", "mushroom", "cardMesh", "terrain", "hlod", "erosion"})
MIST_FAMILIES = frozenset({"fogSimple", "cloudCard"})
UNLIT_FAMILIES = frozenset({"mattePainting"})
MIST_CARD_DRAWN_KEYWORDS = frozenset({"_USE_FOG", "_USE_SOFTBLEND", "_USE_LIGHTING"})
BEAM_DRAWN_KEYWORDS = frozenset({"VLB_DEPTH_BLEND", "VLB_NOISE_3D", "VLB_USE_FOG"})
DITHER_LIT_KEYWORDS = frozenset({"_NORMAL_MAP", "_USE_MAIN2", "_SUBSURFACE", "_USE_MASK"})
DITHER_EFFECT_KEYWORDS = frozenset({"_USE_DISSOLVE", "_USE_DISTURB", "_USE_MASK", "_USE_POLARUV", "_USE_SCREENUV"})
VFX_ROLE_TEXTURES = ("_DisturbTex1", "_DisturbTex2", "_WeightTex", "_MaskTex", "_BlendTex", "_DissolveTex")
VFX_ROLE_NAMES = ("disturb1", "disturb2", "weight", "mask", "blend", "dissolve")
# Foliage cards are cut out by base alpha in the game's foliage shaders.
CUTOUT_FAMILIES = frozenset({"leaf", "grass", "cardMesh"})
TWO_SIDED_FAMILIES = frozenset({"leaf", "grass", "cardMesh"})
# Families whose shaders select per-slot UV0 vs UV1 via dedicated floats (materials.ts LIT_UV_SET_FAMILIES).
LIT_UV_SET_FAMILIES = frozenset({"lit", "litTransparent", "litEffect", "litForward", "trunk"})

_BLEND_NAMES = {(5, 10): "alphaBlend", (1, 10): "premultiplied"}


def shader_family(shader: str | None) -> str:
    if not shader:
        return "unknown"
    for pattern, family in FAMILIES:
        if pattern.search(shader):
            return family
    return "unknown"


def _number(floats: dict, *names: str) -> float | None:
    for name in names:
        value = floats.get(name)
        if isinstance(value, (int, float)):
            return float(value)
    return None


def classify(payload: dict, shader: str | None) -> dict[str, Any]:
    """Return the render state the viewer needs for one Material document."""
    saved = payload.get("m_SavedProperties") or {}
    floats = saved.get("m_Floats") or {}
    keywords = set(payload.get("m_ValidKeywords") or [])
    keywords.update(str(payload.get("m_ShaderKeywords") or "").split())
    family = shader_family(shader)
    custom = payload.get("m_CustomRenderQueue")
    # noclip: the custom queue, else the shader's, else 2000. The Shader objects
    # are not exported, so a material without a custom queue reads 2000.
    queue = int(custom) if isinstance(custom, int) and custom >= 0 else 2000
    blended = (
        queue >= 3000
        or _number(floats, "_SurfaceType") == 1
        or _number(floats, "_EnableAlphaBlend") == 1
        or family in {"fogSimple", "litTransparent", "cloudCard"}
    )
    alpha_tested = "_ALPHATEST_ON" in keywords or _number(floats, "_EnableAlphaTest") == 1
    src = int(_number(floats, "_SrcBlend") if _number(floats, "_SrcBlend") is not None else 5)
    dst = int(_number(floats, "_DstBlend") if _number(floats, "_DstBlend") is not None else 10)
    out: dict[str, Any] = {"family": family, "queue": queue}
    if blended:
        out["blend"] = "additive" if dst == 1 else _BLEND_NAMES.get((src, dst), "custom")
        out["blendFactors"] = [src, dst]
    elif alpha_tested or queue >= 2450 or family in CUTOUT_FAMILIES:
        out["blend"] = "alphaTest"
        threshold = _number(floats, "_AlphaClipThreshold", "_Cutoff")
        out["clip"] = round(threshold if threshold is not None else 0.5, 4)
        channel = _number(floats, "_AlphaMaskChannel")
        if channel:
            out["clipChannel"] = int(channel)
    else:
        out["blend"] = "opaque"
    cull = _number(floats, "_CullMode", "_Cull")
    out["cull"] = 0 if family in TWO_SIDED_FAMILIES else int(cull if cull is not None else 2)
    zwrite = _number(floats, "_ZWrite", "_ZWriteGBuffer")
    out["zWrite"] = "_ZWRITE_OFF" not in keywords and (bool(zwrite) if zwrite is not None else not blended)
    # _BaseTextureMapCount picks the Lit texture layout; HGRP Foliage leaf/grass/card/glow/mushroom
    # shaders do not declare _BaseTextureMapCount (stale 0 may linger from Lit) and always use layout 2.
    count = _number(floats, "_BaseTextureMapCount")
    if family == "characterNpr":
        out["layout"] = 4 if ("_METALLICSPECGLOSSMAP" in keywords or (_number(floats, "_UseMetallicGlossMap") or 0.0) > 0.5) else 0
    elif family in {"leaf", "grass", "cardMesh", "foliageGlow", "mushroom"}:
        out["layout"] = 2
    elif count is not None:
        out["layout"] = int(count)
    elif "_TWO_BASEMAP" in keywords:
        out["layout"] = 2
    else:
        out["layout"] = 0
    if family in LIT_FAMILIES or shader is None:
        # an unresolved shader keeps the lit preview rather than vanishing
        out["look"] = "lit"
    elif family in MIST_FAMILIES:
        tex_envs = saved.get("m_TexEnvs") or {}
        if family == "fogSimple":
            main_tex = (tex_envs.get("_MainTex") or {}).get("m_Texture") or {}
            has_main = not main_tex.get("IsNull", True) and bool(main_tex.get("m_PathID"))
            extra_kw = keywords - MIST_CARD_DRAWN_KEYWORDS
            valid_blend = out.get("blend") in {"premultiplied", "additive"}
            if not (has_main and valid_blend and not extra_kw):
                out["look"] = "hidden"
                return out
        out["look"] = "mist"
        for key, default in (("_BaseAlphaIntensity", 1.0), ("_DistanceFadeStart", 0.0),
                             ("_DistanceFadeEnd", 0.0), ("_NearCameraFadeDistanceStart", 0.0),
                             ("_NearCameraFadeDistanceEnd", 0.0), ("_TopFadeContract", 1.0),
                             ("_TopFadeOffset", 0.0), ("_FogNoiseIntensity", 0.0)):
            value = _number(floats, key)
            out[key.lstrip("_")] = round(value if value is not None else default, 4)
        if "_USE_SOFTBLEND" in keywords:
            soft_d = _number(floats, "_SoftDistance")
            out["SoftDistance"] = round(max(soft_d if soft_d is not None else 1.0, 1e-3), 4)
    elif family in UNLIT_FAMILIES:
        out["look"] = "unlit"
    elif family == "volumetricBeam":
        extra_kw = keywords - BEAM_DRAWN_KEYWORDS
        bmode = _number(floats, "_BlendMode") or 0.0
        bsrc = int(_number(floats, "_BlendSrcFactor") if _number(floats, "_BlendSrcFactor") is not None else 1)
        bdst = int(_number(floats, "_BlendDstFactor") if _number(floats, "_BlendDstFactor") is not None else 1)
        additive = abs(bmode - 1.0) < 0.5 and bsrc == 1 and bdst == 1
        blended_beam = abs(bmode) < 0.5 and bsrc == 5 and bdst == 10
        if extra_kw or not (additive or blended_beam):
            out["look"] = "hidden"
            return out
        out["look"] = "beam"
        out["cull"] = 0
        out["zWrite"] = False
        out["blend"] = "additive" if additive else "premultiplied"
        out["blendFactors"] = [bsrc, bdst]
    elif family in {"vfxBase", "vfxAdvance"}:
        ink_only = _number(floats, "_OnlyShowAfterInkWash") or 0.0
        stencil_op = int(_number(floats, "_StencilOp") or 0)
        if _number(floats, "_UseVFXPortal") == 1 and blended and not out["zWrite"]:
            comp = _number(floats, "_StencilComp")
            # Only the invisible aperture can skip shading. A coloured
            # writer or another comparison needs a different fragment pass.
            writer = (comp, stencil_op) == (8, 2) and _number(floats, "_TintColorAlpha") == 0
            if (writer or (comp, stencil_op) == (3, 0)) and _number(floats, "_ZTest") in (4, 8):
                out["portalStencil"] = {
                    "write": stencil_op == 2,
                    "ref": int(_num(floats, "_StencilRef", 0)),
                    "mask": int(_num(floats, "_StencilWriteMask" if stencil_op == 2 else "_StencilReadMask", 255)),
                    "alwaysDepth": _number(floats, "_ZTest") == 8,
                }
            else:
                out["look"] = "hidden"
                return out
        bmode_i = int(round(_number(floats, "_BlendMode") or 0.0))
        use_interior = (_number(floats, "_UseInterior") or 0.0) != 0.0
        is_opaque_vfx = out.get("blend") == "opaque"
        if (
            ink_only != 0.0
            or (stencil_op == 2 and "portalStencil" not in out)
            or bmode_i not in (0, 1)
            or use_interior
            or (is_opaque_vfx and not out.get("zWrite"))
            or ("_USE_GLOBAL_APPEAR" in keywords)
        ):
            out["look"] = "hidden"
            return out
        out["look"] = "vfx"
        if not is_opaque_vfx:
            out["zWrite"] = False
            out["blend"] = "additive" if bmode_i == 1 else "premultiplied"
            out["blendFactors"] = [1, 1] if bmode_i == 1 else [1, 10]
            if out["queue"] < 3000:
                out["queue"] = 3000
    elif family == "vfxRefract" and _supports_rgb_split(keywords, floats) and (src, dst) == (5, 10) and blended:
        out.update(look="refract", zWrite=False)
    elif family == "vfxDitherAlpha":
        no_lit_shader = bool(shader and shader.lower() == "hgrp/effect/vfxditheralphanolighting")
        lit_dither = not no_lit_shader and (_number(floats, "_UseLighting") or 0.0) != 0.0
        fx_kws = keywords & DITHER_EFFECT_KEYWORDS
        has_main2_fx = (
            bool(shader and shader.lower() == "hgrp/effect/vfxditheralpha")
            and "_USE_MAIN2" in keywords
            and not lit_dither
            and ((_number(floats, "_UseMainTex2AsAlpha") if _number(floats, "_UseMainTex2AsAlpha") is not None else 1.0) == 0.0
                 or (_number(floats, "_MainTex2BlendMode") or 0.0) != 0.0)
        )
        is_dither_fx = (bool(fx_kws) and not (fx_kws == {"_USE_MASK"} and lit_dither)) or has_main2_fx
        if is_dither_fx:
            if lit_dither or "_USE_GLOBAL_APPEAR" in keywords or (_number(floats, "_DitherAlphaMode") or 0.0) != 0.0:
                out["look"] = "hidden"
                return out
            out["look"] = "vfx"
            out["zWrite"] = False
            out["blend"] = "premultiplied"
            out["blendFactors"] = [1, 10]
            if out["queue"] < 3000:
                out["queue"] = 3000
        elif not (keywords - DITHER_LIT_KEYWORDS):
            out["look"] = "lit" if lit_dither else "unlit"
        else:
            out["look"] = "hidden"
            return out
    else:
        out["look"] = "hidden"
    # Emission (noclip surfaces/lit.ts + foliage.ts + foliage-glow.ts):
    # - `foliageGlow` (`HGRP/Foliage/Glow`) always emits `_EmissiveColor * base.a` (channel 1).
    # - `mushroom` (`HGRP/Foliage/MushroomAnimation`) emits `_NoMapEmissiveColor` via channel 1 or 3.
    # - `_EMISSIVE_MAP` scales `_EmissiveColor` by `_EmissiveMap.r`.
    # - `_EMISSIVE_MASK` scales by `_EmissiveMaskChannel` (> 0).
    mask_channel = _number(floats, "_EmissiveMaskChannel") or 0
    if family == "foliageGlow":
        out["emission"] = "mask"
        out["emissiveMaskChannel"] = 1
        out["albedoAffectEmissive"] = round(_number(floats, "_EmissiveIgnoreAlbedo") or 0.0, 4)
    elif family == "mushroom":
        mode = _number(floats, "_EmissiveNoMapMode")
        mode_val = mode if mode is not None else 0.0
        m_ch = 1 if mode_val < 0.5 else (3 if mode_val >= 1.5 else 0)
        if m_ch > 0:
            out["emission"] = "mask"
            out["emissiveMaskChannel"] = m_ch
            affect_m = _number(floats, "_NoMapAlbedoAffectEmissive")
            out["albedoAffectEmissive"] = round(affect_m if affect_m is not None else 1.0, 4)
    elif family == "characterNpr":
        if "_EMISSION" in keywords or (_number(floats, "_UseEmission") or 0.0) > 0.5:
            out["emission"] = "map"
    elif "_EMISSIVE_MAP" in keywords:
        out["emission"] = "map"
    elif "_EMISSIVE_MASK" in keywords and mask_channel > 0:
        out["emission"] = "mask"
        out["emissiveMaskChannel"] = int(mask_channel)
    if "emission" in out and "albedoAffectEmissive" not in out:
        affect = _number(floats, "_AlbedoAffectEmissive")
        out["albedoAffectEmissive"] = round(affect if affect is not None else 1.0, 4)
    if "emission" in out and family in {"lit", "litTransparent", "litEffect", "litForward"}:
        if (family == "lit" and "_EMISSIVE_ANIM" in keywords
                and _num(floats, "_EnableEmissiveAnimFlicker", 0) <= 0.5):
            speed = _num(floats, "_EmissiveAnimSpeed", 0)
            interval = _num(floats, "_EmissiveAnimInterval", 1)
            if speed and interval > 0:
                depth = (saved.get("m_Colors", {}).get("_EmissiveColor") or {}).get("a", 1)
                out["emissivePulse"] = [speed / (40 * math.pi), _num(floats, "_EmissiveAnimRandom", 0),
                                        interval, _num(floats, "_EmissiveMinBrightness", 0), depth]
        ign = _number(floats, "_IgnorePostExposure")
        if ign is not None and abs(ign - 1.0) > 1e-4:
            out["ignorePostExposure"] = round(ign, 4)
    return out


def resolve_emissive_color(payload: dict, family: str) -> list[float] | None:
    """Resolve linear HDR emissive RGB following `lit.ts`, `foliage.ts`, and `foliage-glow.ts`.

    - `HGRP/LitEffect` flags `_EmissiveColor` as `[HDR][Gamma]`, so Unity linearizes it via
      `GammaToLinearSpace` (`_srgb_to_linear`), whereas `HGRP/Lit` stores `[HDR]` already linear.
    - `_EMISSIVE_ANIM_SWEEP` scales steady resting emission outside the sweep band by `1 - alpha`.
    - `HGRP/Foliage/MushroomAnimation` reads `_NoMapEmissiveColor` (scaled by resting intensity
      when `_EnableInteractiveEmissive > 0.5`).
    """
    saved = payload.get("m_SavedProperties") or {}
    floats = saved.get("m_Floats") or {}
    colors = saved.get("m_Colors") or {}
    keywords = set(payload.get("m_ValidKeywords") or [])

    if family == "characterNpr":
        if "_EMISSION" not in keywords and _num(floats, "_UseEmission", 0.0) <= 0.5:
            return None
        val_c = colors.get("_EmissionColor") or colors.get("_EmissiveColor")
        if not isinstance(val_c, dict):
            return None
        brt = _num(floats, "_EmissionBrightness", 1.0)
        rc = float(val_c.get("r", 0.0)) * brt
        gc = float(val_c.get("g", 0.0)) * brt
        bc = float(val_c.get("b", 0.0)) * brt
        if not (rc > 0.0 or gc > 0.0 or bc > 0.0):
            return None
        return [round(rc, 5), round(gc, 5), round(bc, 5), round(float(val_c.get("a", 1.0)), 4)]

    if family == "mushroom":
        raw = _rgba(colors, "_NoMapEmissiveColor", (0.0, 0.0, 0.0, 1.0))
        rest_scale = (
            _num(floats, "_CharacterOutEmissiveIntensity", 0.0)
            if _num(floats, "_EnableInteractiveEmissive", 0.0) > 0.5
            else 1.0
        )
        rgb = [raw[0] * rest_scale, raw[1] * rest_scale, raw[2] * rest_scale]
        return [round(v, 5) for v in (*rgb, 1.0)] if any(v > 0.0 for v in rgb) else None

    val = colors.get("_EmissiveColor") or colors.get("_EmissionColor")
    if not isinstance(val, dict):
        return None
    r = float(val.get("r", 0.0))
    g = float(val.get("g", 0.0))
    b = float(val.get("b", 0.0))
    a = float(val.get("a", 1.0))
    if family == "litEffect":
        r, g, b = _srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b)
    if family in {"lit", "litEffect"} and "_EMISSIVE_ANIM_SWEEP" in keywords:
        keep = 1.0 - min(max(a, 0.0), 1.0)
        r, g, b = r * keep, g * keep, b * keep
    if not (r > 0.0 or g > 0.0 or b > 0.0):
        return None
    return [round(r, 5), round(g, 5), round(b, 5), round(a, 4)]


def _rgba(colors: dict, name: str, default: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    val = colors.get(name)
    if not isinstance(val, dict):
        return default
    return (
        float(val.get("r", default[0])),
        float(val.get("g", default[1])),
        float(val.get("b", default[2])),
        float(val.get("a", default[3])),
    )


def _num(floats: dict, name: str, default: float) -> float:
    val = floats.get(name)
    return float(val) if isinstance(val, (int, float)) else default


def _supports_rgb_split(keywords, floats):
    """Masked, normal-driven polar distortion with RGB split. No spread or dissolve."""
    return (keywords == {"_USE_MASK", "_USE_POLARUV", "_USE_RBOFFSET", "_USE_RGBOFFSET"}
            and _number(floats, "_RefractIsNormal") == 1
            and _number(floats, "_ZTest") == 4
            and _number(floats, "_ZWrite") == 0 and _number(floats, "_CullMode") == 0
            and _number(floats, "_RefractSwitchUV") == 2
            and _number(floats, "_UseMaskTexAsAlpha") == 1
            and not any(_number(floats, k) for k in ("_MaskSwitchUV", "_MaskTexUVRotate",
                                                     "_RefractTexUVRotate", "_UseMainTexAsMask")))


def extract_surface_layers(
    payload: dict,
    shader: str | None,
    family: str,
    tex_fn: Callable[[dict, tuple[str, ...]], dict[str, Any] | None],
) -> dict[str, Any]:
    """Extract binary-exact HGRP Lit overlays, tri-channel masks, erosion, and foliage surface inputs.

    Follows ``tools/endfield-kitchensink/apps/noclip/packer/src/game/materials/surfaces/``
    (``lit.ts``, ``lit-overlays.ts``, ``erosion.ts``, ``foliage.ts``).
    """
    saved = payload.get("m_SavedProperties") or {}
    tex_envs = saved.get("m_TexEnvs") or {}
    floats = saved.get("m_Floats") or {}
    colors = saved.get("m_Colors") or {}
    keywords = set(payload.get("m_ValidKeywords") or [])
    keywords.update(str(payload.get("m_ShaderKeywords") or "").split())
    out: dict[str, Any] = {}

    if family == "characterNpr":
        use_mg = "_METALLICSPECGLOSSMAP" in keywords or _num(floats, "_UseMetallicGlossMap", 0.0) > 0.5
        mg_tex = tex_fn(tex_envs, ("_MetallicGlossMap",)) if use_mg else None
        if mg_tex and mg_tex.get("rel"):
            out["RoughnessMin"] = 0.0
            out["RoughnessMax"] = round(_num(floats, "_Smoothness", 0.5), 4)
            out["Metallic"] = round(_num(floats, "_Metallic", 1.0), 4)
            out["OcclusionStrength"] = round(_num(floats, "_OcclusionStrength", 1.0), 4)
        else:
            out["layout"] = 0
            out["RoughnessMin"] = 0.56
            out["RoughnessMax"] = 0.84
            out["Metallic"] = 0.06

    if family in {"lit", "litTransparent", "litEffect", "litForward"} and "_EMISSIVE_MAP" in keywords:
        em_type = _num(floats, "_EmissiveType", 0.0)
        if em_type != 0.0:
            sweep = family in {"lit", "litEffect"} and "_EMISSIVE_ANIM_SWEEP" in keywords
            added_ch: list[list[float]] = []
            any_pos = False
            for cname in ("_EmissiveColorG", "_EmissiveColorB", "_EmissiveColorA"):
                raw_c = _rgba(colors, cname, (0.0, 0.0, 0.0, 1.0))
                cr, cg, cb = raw_c[0], raw_c[1], raw_c[2]
                if family == "litEffect":
                    cr, cg, cb = _srgb_to_linear(cr), _srgb_to_linear(cg), _srgb_to_linear(cb)
                scale_c = em_type * (1.0 - min(max(raw_c[3], 0.0), 1.0) if sweep else 1.0)
                rgb_c = [round(cr * scale_c, 5), round(cg * scale_c, 5), round(cb * scale_c, 5)]
                if any(v > 0.0 for v in rgb_c):
                    any_pos = True
                added_ch.append(rgb_c)
            if any_pos:
                out["emissiveChannels"] = added_ch

    if family == "litTransparent":
        if "_USE_FRESNEL" in keywords:
            fc = _rgba(colors, "_FresnelColor", (1.0, 1.0, 1.0, 1.0))
            out["fresnel"] = {
                "color": [round(fc[0], 5), round(fc[1], 5), round(fc[2], 5), round(fc[3], 4)],
                "params": [
                    round(_num(floats, "_FresnelBias", 0.0), 4),
                    round(_num(floats, "_FresnelPower", 1.0), 4),
                    round(_num(floats, "_FresnelFlip", 0.0), 4),
                    round(_num(floats, "_FresnelAffectOpacity", 1.0), 4),
                ],
                "mask": [
                    round(_num(floats, "_FresnelMapChannel", 0.0), 4),
                    round(_num(floats, "_FresnelMaskOffset", 0.0), 4),
                    1 if _num(floats, "_FresnelUseMeshNormal", 0.0) != 0.0 else 0,
                ],
            }
        if "_SUBSURFACE" in keywords:
            out["subsurface"] = [
                round(_num(floats, "_SubsurfaceHue", 1.0), 4),
                round(_num(floats, "_SubsurfaceSaturation", 1.0), 4),
                round(_num(floats, "_SubsurfaceValue", 1.0), 4),
                round(_num(floats, "_SubsurfaceIndirect", 1.0), 4),
            ]

    lit = family in {"lit", "litEffect", "litForward"}
    if lit and "_TRI_CHANNEL_MASK" in keywords:
        mask_tex = tex_fn(tex_envs, ("_MaskMap",))
        if mask_tex and mask_tex.get("rel"):
            switched = any(str(k).startswith("_TRI_CHANNEL_MASK_SWITCH_TEXTURE") for k in keywords)
            albs: list[list[float]] = []
            roughs: list[float] = []
            metals: list[float] = []
            scales: list[float] = []
            offsets: list[float] = []
            for idx, ch in enumerate(("R", "G", "B")):
                raw = _rgba(colors, f"_MaskAlbedo{ch}", (1.0, 1.0, 1.0, 0.0))
                strength = 0.0 if (switched and idx > 0) else raw[3]
                albs.append([
                    round(_srgb_to_linear(raw[0]), 5),
                    round(_srgb_to_linear(raw[1]), 5),
                    round(_srgb_to_linear(raw[2]), 5),
                    round(strength, 4),
                ])
                roughs.append(round(_num(floats, f"_MaskRoghness{ch}", 1.0), 4))
                metals.append(round(_num(floats, f"_MaskMetallic{ch}", 0.0), 4))
                scales.append(round(_num(floats, f"_Mask{ch}Scale", 0.0), 4))
                offsets.append(round(_num(floats, f"_Mask{ch}Offset", 0.0), 4))
            tri_obj: dict[str, Any] = {
                "tex": mask_tex,
                "alb": albs,
                "rough": roughs,
                "metal": metals,
                "scale": scales,
                "offset": offsets,
            }
            if family in LIT_UV_SET_FAMILIES and _num(floats, "_MaskUVSet", 0.0) >= 0.5:
                tri_obj["uv1"] = 1
            out["triMask"] = tri_obj

    if lit and "_DETAIL_MAP" in keywords:
        det_tex = tex_fn(tex_envs, ("_DetailMap",))
        if det_tex and det_tex.get("rel"):
            ov = _rgba(colors, "_DetailOverlayColor", (0.0, 0.0, 0.0, 0.0))
            det_obj: dict[str, Any] = {
                "tex": det_tex,
                "params": [
                    round(_num(floats, "_DetailMode", 1.0), 4),
                    round(_num(floats, "_DetailMaskMode", 0.0), 4),
                    round(_num(floats, "_DetailNormalIntensity", 1.0), 4),
                    round(_num(floats, "_DetailPBRIntensity", 0.0), 4),
                ],
                "fade": [
                    round(_num(floats, "_DetailFalloffStart", 0.0), 4),
                    round(_num(floats, "_DetailFalloffEnd", 0.0), 4),
                    round(_num(floats, "_DetailBaseColorBrighterScale", 1.0), 4),
                ],
                "overlay": [
                    round(_srgb_to_linear(ov[0]), 5),
                    round(_srgb_to_linear(ov[1]), 5),
                    round(_srgb_to_linear(ov[2]), 5),
                    round(ov[3], 4),
                ],
            }
            if family in LIT_UV_SET_FAMILIES and _num(floats, "_DetailUVSet", 0.0) >= 0.5:
                det_obj["uv1"] = 1
            out["detail"] = det_obj

    if lit and "_PARALLAX_MAP" not in keywords:
        source = -1
        lmask_tex: dict[str, Any] | None = None
        if "_LAYERBLEND_TOP" in keywords:
            source = 0
        elif (
            "_LAYERBLEND_MASK" in keywords
            and "_LAYERBLEND_NOISEBLEND" not in keywords
            and "_LAYERBLEND_MASK_PARALLAX_PBR" not in keywords
        ):
            mtype = _num(floats, "_LayerBlendMaskType", 0.0)
            if mtype < 0.5:
                # lit-overlays.ts + viewer/materials.md: unbound _LayerBlendMaskMap defaults to shader "white"
                # (full coverage = 1.0, source 5). When _LayerBlendMaskUVType == 0, the shader samples UV1,
                # falling back to UV0 when UV1 is absent (matching game). Mark uv1=1 so trim-sheet meshes
                # with repeating UV0 (`uvTiled`) can skip tiling a 0..1 mask while 0..1 unwrapped meshes draw snow/moss.
                mtex = tex_fn(tex_envs, ("_LayerBlendMaskMap",))
                if mtex is None:
                    source = 5
                elif mtex.get("rel"):
                    mtex = dict(mtex)
                    mtex.pop("st", None)
                    if _num(floats, "_LayerBlendMaskUVType", 0.0) < 0.5:
                        mtex["uv1"] = 1
                    lmask_tex = mtex
                    source = 1
            else:
                source = min(max(int(round(mtype)), 1), 4) + 1
        if source >= 0:
            lbase = tex_fn(tex_envs, ("_Layer1BaseMap",))
            lbump = tex_fn(tex_envs, ("_Layer1BumpMap",))
            if lbase and lbase.get("rel") and lbump and lbump.get("rel"):
                lbase = dict(lbase)
                lbump = dict(lbump)
                lbase.pop("st", None)
                lbump.pop("st", None)
                off = _rgba(colors, "_Layer1Offset", (0.0, 0.0, 0.0, 0.0))
                tiling = _num(floats, "_Layer1Tilling", 1.0)
                uv_raw = _num(floats, "_LayerBlendUVType", 0.0)
                uv_type = 1 if 0.5 < uv_raw < 1.5 else (2 if uv_raw >= 1.5 else 0)
                ht_on = _num(floats, "_LayerBlendHeight", 0.0) != 0.0
                ht_trans = _num(floats, "_LayerBlendHeightTransition", 1.0) if ht_on else 0.0
                ltint = _rgba(colors, "_Layer1TintColor", (1.0, 1.0, 1.0, 1.0))
                lbright = _num(floats, "_Layer1ColorBrighterScale", 1.0)
                sat = min(max(_num(floats, "_Layer1Saturation", 0.0) + 1.0, 0.0), 1.0)
                layer_obj: dict[str, Any] = {
                    "base": lbase,
                    "bump": lbump,
                    "source": source,
                    "uvType": uv_type,
                    "st": [round(tiling, 5), round(tiling, 5), round(off[0], 5), round(off[1], 5)],
                    "top": [
                        round(_num(floats, "_TopBlendWithBumpMap", 0.0), 4),
                        round(_num(floats, "_TopBlendThreshold", 0.5), 4),
                        round(max(_num(floats, "_TopBlendSmoothness", 0.5), 1e-5), 5),
                    ],
                    "height": [1.0 if ht_on else 0.0, round(ht_trans, 4)],
                    "tint": [
                        round(_srgb_to_linear(ltint[0]) * lbright, 5),
                        round(_srgb_to_linear(ltint[1]) * lbright, 5),
                        round(_srgb_to_linear(ltint[2]) * lbright, 5),
                        round(sat, 4),
                    ],
                    "blend": [
                        round(_num(floats, "_Layer1BaseColorBlendMode", 0.0), 4),
                        round(_num(floats, "_Layer1BaseColorAdditiveIntensity", 1.0), 4),
                        1.0 if _num(floats, "_LayerMetallicType", 0.0) != 0.0 else 0.0,
                        round(_num(floats, "_Layer1Metallic", 0.0), 4),
                    ],
                    "normal": [
                        round(_num(floats, "_Layer1BumpScale", 1.0), 4),
                        round(_num(floats, "_Layer1BaseNormalIntensity", 0.0), 4),
                        round(_num(floats, "_Layer1AOStrength", 1.0), 4),
                        1.0 if (family == "litForward" and _num(floats, "_LayerAOType", 0.0) != 0.0) else 0.0,
                    ],
                }
                if ht_on:
                    bht = tex_fn(tex_envs, ("_BaseHeightMap",))
                    if bht and bht.get("rel"):
                        bht = dict(bht)
                        bht.pop("st", None)
                        layer_obj["heightMap"] = bht
                if lmask_tex is not None:
                    layer_obj["mask"] = lmask_tex
                if "_LAYERBLEND_MOSS" in keywords:
                    layer_obj["moss"] = [
                        round(_num(floats, "_Layer1FuzzyCoreDarkness", 0.0), 4),
                        round(_num(floats, "_Layer1FuzzyEdgeBrightness", 0.0), 4),
                        round(max(_num(floats, "_Layer1FuzzyEdgeShadowRange", 1.0), 1e-4), 4),
                        round(_num(floats, "_Layer1FuzzyEdgeShadowOffset", 0.0), 4),
                        round(_num(floats, "_Layer1FuzzyEdgeShadowIntensity", 0.0), 4),
                        round(max(_num(floats, "_Layer1FuzzyDarkPower", 1.0), 0.1), 4),
                        round(max(_num(floats, "_Layer1FuzzyBrightPower", 1.0), 0.1), 4),
                        round(_num(floats, "_Layer1FuzzyNormalStrength", 0.0), 4),
                    ]
                out["layer"] = layer_obj

    if (lit or family in {"trunk", "foliageGlow"}) and "_TERRAIN_BLEND" in keywords and _num(floats, "_EnableTerrainBlend", 0.0) >= 0.5:
        tb_factor = _num(floats, "_TerrainBlendFactor", 1.0)
        tb_falloff = _num(floats, "_TerrainBlendFallOff", 1.0)
        tb_hoff = _num(floats, "_TerrainBlendHeightOffset", 0.0)
        tb_norm = _num(floats, "_TerrainBlendNormalFactor", 0.0)
        if tb_factor > 1e-4:
            out["terrainBlend"] = [
                round(tb_factor, 4),
                round(max(tb_falloff, 0.05), 4),
                round(tb_hoff, 4),
                round(tb_norm, 4),
            ]

    if family == "mattePainting":
        tint = _rgba(colors, "_TintColor", (1.0, 1.0, 1.0, 1.0))
        intensity = _num(floats, "_TintColorIntensity", 1.0)
        mp_obj: dict[str, Any] = {
            "color": [
                round(_srgb_to_linear(tint[0]) * intensity, 5),
                round(_srgb_to_linear(tint[1]) * intensity, 5),
                round(_srgb_to_linear(tint[2]) * intensity, 5),
            ],
            "highlight": [
                round(_num(floats, "_ExpThreshold", 1.0), 4),
                round(_num(floats, "_ExpIntensity", 0.0), 4),
            ],
        }
        if "_ALPHATEST_ON" in keywords or _num(floats, "_EnableAlphaTest", 0.0) == 1.0:
            clip_v = _num(floats, "_AlphaClipThreshold", _num(floats, "_Cutoff", 0.5))
            scale_a = tint[3] * _num(floats, "_TintColorAlpha", 1.0)
            mp_obj["clip"] = 2.0 if (clip_v > 1.0 or scale_a <= 0.0) else round(clip_v / scale_a, 4)
        out["mattePainting"] = mp_obj

    if family == "foliageGlow":
        # foliage-glow.ts: two-basemap layout, metallic = 0, brighterScale = 1, roughness [0, 1]
        out["BaseColorBrighterScale"] = 1.0
        out["Metallic"] = 0.0
        out["RoughnessMin"] = 0.0
        out["RoughnessMax"] = 1.0
        out["OcclusionStrength"] = 1.0

    if family == "erosion" and shader and "sludge" in shader.lower():
        # surfaces/sludge.ts (`HGRP/SludgeV2`): HDR _BaseColor * _ColorAlbedoPercent, _MainTex / _MainTex3
        bc1 = _rgba(colors, "_BaseColor", (1.0, 1.0, 1.0, 1.0))
        alb_pct = _num(floats, "_ColorAlbedoPercent", 1.0)
        out["linearBaseColor"] = [
            round(bc1[0] * alb_pct, 5),
            round(bc1[1] * alb_pct, 5),
            round(bc1[2] * alb_pct, 5),
            1.0,
        ]
        out["RoughnessMin"] = round(_num(floats, "_RoughnessMin", 0.0), 4)
        out["RoughnessMax"] = round(_num(floats, "_RoughnessMax", 1.0), 4)
        out["Metallic"] = round(_num(floats, "_Metallic", 0.0), 4)
        out["OcclusionStrength"] = round(_num(floats, "_OcclusionStrength", 1.0), 4)
    elif family == "erosion":
        is_dyn = bool(shader and "dynamic" in shader.lower())
        etex: dict[str, Any] = {}
        for kname, sname in (
            ("colorLut", "_ColorLUTMap"),
            ("baseNormal", "_BaseNormalMap"),
            ("metalMix", "_MetalMixMap"),
            ("detailNormal", "_DetailNormalMap"),
            ("noisePattern", "_NoisePatternMap"),
            ("flowRamp", "_FlowRampMap"),
        ):
            if kname == "colorLut" and not is_dyn:
                continue
            t = tex_fn(tex_envs, (sname,))
            if t and t.get("rel"):
                t = dict(t)
                t.pop("st", None)
                etex[kname] = t
        bc = _rgba(colors, "_BaseColor", (1.0, 1.0, 1.0, 1.0))
        base_lin = [bc[0], bc[1], bc[2]] if is_dyn else [_srgb_to_linear(bc[0]), _srgb_to_linear(bc[1]), _srgb_to_linear(bc[2])]
        mc = _rgba(colors, "_MetallicColor", (1.0, 1.0, 1.0, 1.0))
        nt = _rgba(colors, "_NoisePatternTintColor", (1.0, 1.0, 1.0, 1.0))
        nat = _rgba(colors, "_NoisePatternAlphaTintColor", (0.0, 0.0, 0.0, 1.0))
        ftop = _rgba(colors, "_FlowTopColor", (1.0, 1.0, 1.0, 1.0))
        fbot = _rgba(colors, "_FlowBottomColor", (1.0, 1.0, 1.0, 1.0))
        out["erosion"] = {
            "dynamic": int(is_dyn),
            "textures": etex,
            "baseColor": [round(v, 5) for v in base_lin],
            "metalColor": [round(mc[0], 5), round(mc[1], 5), round(mc[2], 5)],
            "tiling": [
                round(_num(floats, "_BaseNormalTilling", 1.0), 4),
                round(_num(floats, "_DetailNormalTilling", 1.0), 4),
                round(_num(floats, "_NoisePatternMapTilling", 1.0), 4),
            ],
            "surface": [
                round(_num(floats, "_Roughness", 0.0), 4),
                round(_num(floats, "_DetailRoughnessCover", 0.0), 4),
                round(_num(floats, "_Metallic", 0.0), 4),
                round(_num(floats, "_MetallicOffset", 0.0), 4),
            ],
            "scales": [
                round(_num(floats, "_NormalScale", 1.0), 4),
                round(_num(floats, "_DetailNormalScale", 1.0), 4),
                round(_num(floats, "_OcclusionStrength", 1.0), 4),
            ],
            "noiseTint": [round(nt[0], 5), round(nt[1], 5), round(nt[2], 5)],
            "noiseAlphaTint": [round(nat[0], 5), round(nat[1], 5), round(nat[2], 5)],
            "noise": [
                round(_num(floats, "_NoiseStrength", 0.9 if is_dyn else 0.0), 4),
                round(_num(floats, "_NoiseMin", 0.1 if is_dyn else 0.0), 4),
                round(_num(floats, "_NoiseEmissiveStrength", 0.2 if is_dyn else 0.0), 4),
                round(max(_num(floats, "_DistanceBlend", 1.0), 0.1), 4),
            ],
            "flowTop": [round(ftop[0], 5), round(ftop[1], 5), round(ftop[2], 5)],
            "flowBottom": [round(fbot[0], 5), round(fbot[1], 5), round(fbot[2], 5)],
            "flow": [
                round(_num(floats, "_FlowNormalTilling", 0.1 if is_dyn else 0.0), 4),
                round(_num(floats, "_FlowNoiseStrength", 0.1 if is_dyn else 0.0), 4),
                round(_num(floats, "_FlowColorOffset", 0.0), 4),
                round(_num(floats, "_FlowColorStrength", 0.1 if is_dyn else 0.0), 4),
                round(_num(floats, "_FlowColorEmissiveStrength", 0.0), 4),
                round(_num(floats, "_FlowRoughness", 0.1 if is_dyn else 0.0), 4),
            ],
        }

    is_grass_card = bool(shader and shader.lower() == "hgrp/foliage/grass cardmesh lod")
    if family == "grass" or is_grass_card:
        card = family == "cardMesh"
        ao_v = _rgba(colors, "_AoParams", (0.0, 0.0, 1.0, 0.0))
        dir_v = _rgba(colors, "_DirParams", (0.0, 0.0, 1.0, 0.0))
        out["foliage"] = {
            "kind": "grass",
            "bendUp": 0.0 if card else round(_num(floats, "_BendNormalUpward", 0.0), 4),
            "twoSidedNormal": int(not card and _num(floats, "_TwoSidedNormal", 0.0) > 0.0),
            "transmission": round(0.5 * _num(floats, "_Transmission", 0.2), 4),
            "ao": [round(ao_v[0], 4), round(ao_v[1], 4), round(1.0 - ao_v[2], 4)],
            "sunMask": [round(dir_v[0], 4), round(dir_v[1], 4), round(1.0 - dir_v[2], 4)],
            "maskDiff": 0.0 if card else round(_num(floats, "_MaskOnDiffuse", 0.0), 4),
            "maskTrans": 0.0 if card else round(_num(floats, "_MaskOnTransmission", 0.0), 4),
        }
    elif family in {"leaf", "mushroom"}:
        leaf_obj: dict[str, Any] = {
            "kind": "leaf",
            "twoSidedNormal": int(_num(floats, "_TwoSidedNormal", 0.0) > 0.0),
            "transmission": round(_num(floats, "_Transmission", 0.2), 4),
            "diffVertNormal": round(_num(floats, "_DiffuseUseVertexNormal", 0.0), 4),
        }
        if "_BLEND_COLOR" in keywords:
            bc = _rgba(colors, "_BlendColor", (1.0, 1.0, 1.0, 1.0))
            leaf_obj["blend"] = {
                "color": [
                    round(_srgb_to_linear(bc[0]), 5),
                    round(_srgb_to_linear(bc[1]), 5),
                    round(_srgb_to_linear(bc[2]), 5),
                    round(bc[3], 4),
                ],
                "normalAdd": round(_num(floats, "_BlendNormalAdd", 0.0), 4),
                "normalPower": round(_num(floats, "_BlendNormalPower", 1.0), 4),
                "vertNormal": round(_num(floats, "_BlendWithVertexNormal", 0.0), 4),
            }
        out["foliage"] = leaf_obj

    if family == "volumetricBeam":
        def _v4(name: str, default: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
            val = colors.get(name)
            if not isinstance(val, dict):
                return default
            if "x" in val:
                return (
                    float(val.get("x", default[0])),
                    float(val.get("y", default[1])),
                    float(val.get("z", default[2])),
                    float(val.get("w", default[3])),
                )
            return _rgba(colors, name, default)

        flat = _v4("_ColorFlat", (1.0, 1.0, 1.0, 1.0))
        cone = _v4("_ConeParams0", (1.0, 1.0, 1.0, 0.0))
        direction = _v4("_ConeParams1", (0.0, 0.0, 1.0, 0.0))
        falloff = _v4("_DistanceFallOff", (0.0, 1.0, 1.0, 0.0))
        plane = _v4("_AdditionalClippingPlaneWS", (0.0, 1.0, 0.0, 0.0))
        bmode = _num(floats, "_BlendMode", 0.0)
        bsrc = int(_num(floats, "_BlendSrcFactor", 1.0))
        bdst = int(_num(floats, "_BlendDstFactor", 1.0))
        additive = abs(bmode - 1.0) < 0.5 and bsrc == 1 and bdst == 1
        df0 = _num(floats, "_DistanceFadeStart", 0.0)
        df1 = _num(floats, "_DistanceFadeEnd", 1.0)
        ds0 = _num(floats, "_DistanceFadeStartSecond", 0.0)
        ds1 = _num(floats, "_DistanceFadeEndSecond", 0.0)
        out["beam"] = {
            "color": [
                round(_srgb_to_linear(flat[0]), 5),
                round(_srgb_to_linear(flat[1]), 5),
                round(_srgb_to_linear(flat[2]), 5),
                round(flat[3], 4),
            ],
            "cone": [round(v, 5) for v in cone],
            "dir": [round(v, 5) for v in direction],
            "falloff": [round(v, 4) for v in falloff],
            "alpha": [
                round(_num(floats, "_AlphaInside", 1.0), 4),
                round(_num(floats, "_AlphaOutside", 1.0), 4),
                round(_num(floats, "_AttenuationLerpLinearQuad", 0.5), 4),
                round(_num(floats, "_FresnelPow", 1.0), 4),
            ],
            "glare": [
                round(_num(floats, "_GlareFrontal", 0.5), 4),
                round(_num(floats, "_GlareBehind", 0.5), 4),
                round(_num(floats, "_ConeGeomProps", 0.0), 4),
                1 if additive else 0,
            ],
            "fade": [
                round(df0, 3),
                round(df1 if abs(df1 - df0) > 1e-4 else df0 + 1e-4, 3),
                round(ds0, 3),
                round(ds1 if abs(ds1 - ds0) > 1e-4 else ds0 + 1e-4, 3),
            ],
            "clip": [
                round(_num(floats, "_DistanceCamClipping", 0.5), 4),
                round(_num(floats, "_DepthBlendDistance", 2.0) if "VLB_DEPTH_BLEND" in keywords else 0.0, 4),
                round(_num(floats, "_DepthBlendCapOff", 0.0), 4),
                round(_num(floats, "_UseClippingPlane", 0.0), 4),
            ],
            "plane": [round(v, 5) for v in plane],
            "tilt": [
                round(_num(floats, "_TiltVectorX", 0.0), 5),
                round(_num(floats, "_TiltVectorY", 0.0), 5),
                round(max(_num(floats, "_ClippingPlaneTransition", 1.0), 1e-4), 4),
                1 if "VLB_USE_FOG" not in keywords else 0,
            ],
        }

    def _hdr_gamma_rgba(name: str, default: tuple[float, float, float, float]) -> list[float]:
        raw_c = _rgba(colors, name, default)
        return [
            round(_srgb_to_linear(raw_c[0]), 5),
            round(_srgb_to_linear(raw_c[1]), 5),
            round(_srgb_to_linear(raw_c[2]), 5),
            round(raw_c[3], 4),
        ]

    def _env_st(slot_name: str) -> list[float]:
        env = tex_envs.get(slot_name) or {}
        sc = env.get("m_Scale") or {}
        of = env.get("m_Offset") or {}
        return [
            round(float(sc.get("X", sc.get("x", 1.0))), 5),
            round(float(sc.get("Y", sc.get("y", 1.0))), 5),
            round(float(of.get("X", of.get("x", 0.0))), 5),
            round(float(of.get("Y", of.get("y", 0.0))), 5),
        ]

    def _uv_source(weights_prop: str, computed: tuple[bool, bool, bool, bool]) -> int:
        w = _rgba(colors, weights_prop, (1.0, 0.0, 0.0, 0.0))
        best_i = max(range(4), key=lambda k: w[k])
        if w[best_i] <= 0.0 or not computed[best_i]:
            return -1
        return best_i

    if family == "vfxDitherAlpha":
        no_lit_shader = bool(shader and shader.lower() == "hgrp/effect/vfxditheralphanolighting")
        lit_dither = not no_lit_shader and _num(floats, "_UseLighting", 0.0) != 0.0
        fx_kws = keywords & DITHER_EFFECT_KEYWORDS
        has_main2_fx = (
            bool(shader and shader.lower() == "hgrp/effect/vfxditheralpha")
            and "_USE_MAIN2" in keywords
            and not lit_dither
            and (_num(floats, "_UseMainTex2AsAlpha", 1.0) == 0.0 or _num(floats, "_MainTex2BlendMode", 0.0) != 0.0)
        )
        is_dither_fx = (bool(fx_kws) and not (fx_kws == {"_USE_MASK"} and lit_dither)) or has_main2_fx
        if not is_dither_fx and not (keywords - DITHER_LIT_KEYWORDS):
            tc = _rgba(colors, "_TintColor", (1.0, 1.0, 1.0, 1.0))
            ti = _num(floats, "_TintColorIntensity", 1.0)
            m2c = _rgba(colors, "_MainTex2Color", (1.0, 1.0, 1.0, 1.0)) if "_USE_MAIN2" in keywords else (1.0, 1.0, 1.0, 1.0)
            out["linearBaseColor"] = [
                round(_srgb_to_linear(tc[0]) * ti * _srgb_to_linear(m2c[0]), 5),
                round(_srgb_to_linear(tc[1]) * ti * _srgb_to_linear(m2c[1]), 5),
                round(_srgb_to_linear(tc[2]) * ti * _srgb_to_linear(m2c[2]), 5),
                round(tc[3] * _num(floats, "_TintColorAlpha", 1.0), 4),
            ]
            rgh = round(_num(floats, "_Roughness", 1.0), 4)
            out["RoughnessMin"] = rgh
            out["RoughnessMax"] = rgh
            out["Metallic"] = round(_num(floats, "_Metallic", 0.0), 4)
            out["NormalScale"] = round(_num(floats, "_NormalScale", 1.0), 4)
            out["BaseColorBrighterScale"] = 1.0
            out["BaseColorTintCover"] = 0.0
            if _num(floats, "_UseMainTexAsAlpha", 0.0) != 0.0:
                out["BaseColorTintCover"] = 1.0
            # Unlit solid dither surfaces share the effect stack's fog switch and post-exposure cancel
            # (effects.md: `_USE_FOG` keyword, `_IgnorePostExposure`).
            out["unfogged"] = 0 if "_USE_FOG" in keywords else 1
            out["ignorePostExposure"] = round(_num(floats, "_IgnorePostExposure", 0.0), 4)

    if family == "vfxRefract" and _supports_rgb_split(keywords, floats):
        normal = tex_fn(tex_envs, ("_RefractTex",)) or {}
        mask = tex_fn(tex_envs, ("_MaskTex",)) or {}
        if normal.get("rel") and mask.get("rel"):
            out["refraction"] = {
                "normal": normal["rel"], "mask": mask["rel"],
                "normalST": _env_st("_RefractTex"), "maskST": _env_st("_MaskTex"),
                "normalSpeed": _rgba(colors, "_RefractUVSpeed", (0, 0, 0, 0))[:2],
                "maskSpeed": _rgba(colors, "_MaskTexUVSpeed", (0, 0, 0, 0))[:2],
                "direction": _rgba(colors, "_RefractDir", (1, 1, 0, 0))[:2],
                "offset": _rgba(colors, "_RBOffset", (0, 0, 0, 0))[:2],
                "strength": _num(floats, "_Intensity", 1),
                "alpha": _num(floats, "_TintColorAlpha", 1),
                "split": _num(floats, "_RBIntensity", 1),
                "shift": _num(floats, "_GOffset", -1),
                "channels": [_rgba(colors, name, (1, 1, 1, 1))[:3] for name in
                             ("_RBMainColorMask", "_RBOffset1ColorMask", "_RBOffset2ColorMask")],
            }
            if _number(floats, "_UseNearCameraFade") == 1:
                out["refraction"]["near"] = [
                    _num(floats, "_NearCameraFadeDistance" + suffix, default)
                    for suffix, default in (("Start", 0), ("End", 1), ("Start2", 100), ("End2", 50))
                ]
    if family in {"vfxBase", "vfxAdvance", "vfxDitherAlpha"}:
        is_dither_stack = family == "vfxDitherAlpha" and bool(
            ((keywords & DITHER_EFFECT_KEYWORDS) and not ((keywords & DITHER_EFFECT_KEYWORDS) == {"_USE_MASK"} and _num(floats, "_UseLighting", 0.0) != 0.0))
            or (
                bool(shader and shader.lower() == "hgrp/effect/vfxditheralpha")
                and "_USE_MAIN2" in keywords
                and _num(floats, "_UseLighting", 0.0) == 0.0
                and (_num(floats, "_UseMainTex2AsAlpha", 1.0) == 0.0 or _num(floats, "_MainTex2BlendMode", 0.0) != 0.0)
            )
        )
        if family in {"vfxBase", "vfxAdvance"} or is_dither_stack:
            tc = _rgba(colors, "_TintColor", (1.0, 1.0, 1.0, 1.0))
            ti = _num(floats, "_TintColorIntensity", 1.0)
            ta = tc[3] * _num(floats, "_TintColorAlpha", 1.0)
            computed = (
                True,
                True,
                "_USE_POLARUV" in keywords and _num(floats, "_UsePolarUV", 0.0) != 0.0,
                "_USE_SCREENUV" in keywords and _num(floats, "_UseScreenUV", 0.0) != 0.0,
            )
            layers_out: list[dict[str, Any]] = []

            def _mk_layer(
                role: str,
                tex_slot: str,
                st_slot: str,
                spd_prop: str,
                rot_prop: str,
                wt_prop: str,
                red_alpha: bool,
                disturb_share: float,
                force_src: int | None = None,
            ) -> dict[str, Any]:
                t_ref = tex_fn(tex_envs, (tex_slot,))
                rel = t_ref.get("rel") if (t_ref and t_ref.get("rel")) else ""
                st_vals = _env_st(st_slot if st_slot in tex_envs else tex_slot)
                spd = _rgba(colors, spd_prop, (0.0, 0.0, 0.0, 0.0))
                rot = _rgba(colors, rot_prop, (1.0, 0.0, 0.0, 1.0))
                src_code = force_src if force_src is not None else _uv_source(wt_prop, computed)
                entry: dict[str, Any] = {
                    "role": role,
                    "st": st_vals,
                    "scroll": [round(spd[0], 5), round(spd[1], 5)],
                    "rot": [round(rot[0], 5), round(rot[1], 5)],
                    "src": src_code,
                    "red": 1 if red_alpha else 0,
                    "dist": round(disturb_share, 4),
                }
                if rel:
                    entry["rel"] = rel
                if abs(spd[2]) > 1e-5 or abs(spd[3]) > 1e-5:
                    entry["cscroll"] = [round(spd[2], 5), round(spd[3], 5)]
                return entry

            if family == "vfxBase":
                layers_out.append(_mk_layer(
                    "main", "_MainTex", "_MainTex", "_MainTexUVSpeed", "_MainTexUVRotateMat",
                    "_MainTexUVWeights", _num(floats, "_UseMainTexAsAlpha", 0.0) != 0.0,
                    _num(floats, "_MainTexUseDisturb", 0.0),
                ))
                for n in range(6):
                    if f"_SAMPLE_TEX{n}" not in keywords:
                        continue
                    r_idx = next((k for k in range(6) if _num(floats, f"_SampleTex{n}UseWeight{k}", 0.0) != 0.0), -1)
                    if r_idx < 0:
                        continue
                    role_tex = VFX_ROLE_TEXTURES[r_idx]
                    role_nm = VFX_ROLE_NAMES[r_idx]
                    f_src: int | None = None
                    spd_name = f"_SampleTex{n}UVSpeed"
                    if n == 5:
                        w5 = _rgba(colors, "_SampleTex5UVWeights", (1.0, 0.0, 0.0, 0.0))
                        f_src = 1 if w5[1] > w5[0] else 0
                        spd_name = "_SampleTex0UVSpeed"
                    layers_out.append(_mk_layer(
                        role_nm, f"_SampleTex{n}", role_tex, spd_name, f"_SampleTex{n}UVRotateMat",
                        f"_SampleTex{n}UVWeights", _num(floats, f"_UseSampleTex{n}AsAlpha", 0.0) != 0.0,
                        _num(floats, f"_SampleTex{n}UseDisturb", 0.0), force_src=f_src,
                    ))
            elif family == "vfxAdvance":
                layers_out.append(_mk_layer(
                    "main", "_MainTex", "_MainTex", "_MainTexUVSpeed", "_MainTexUVRotateMat",
                    "_MainTexUVWeights", _num(floats, "_UseMainTexAsAlpha", 0.0) != 0.0,
                    _num(floats, "_MainTexUseDisturb", 0.0),
                ))
                for slot_nm, kw_nm, role_nm, red_p, dist_p, anim_p, sfx in (
                    ("_DisturbTex1", "_USE_DISTURB", "disturb1", None, None, "_Disturb", "1"),
                    ("_MaskTex", "_USE_MASK", "mask", "_UseMaskTexAsAlpha", "_MaskTexUseDisturb", "_MaskTex", ""),
                    ("_BlendTex", "_USE_BLEND", "blend", None, "_BlendTexUseDisturb", "_BlendTex", ""),
                    ("_DissolveTex", "_USE_DISSOLVE", "dissolve", None, "_DissolveTexUseDisturb", "_Dissolve", ""),
                ):
                    if kw_nm not in keywords:
                        continue
                    layers_out.append(_mk_layer(
                        role_nm, slot_nm, slot_nm, f"{anim_p}UVSpeed{sfx}", f"{anim_p}UVRotateMat{sfx}",
                        f"{anim_p}UVWeights{sfx}", bool(red_p and _num(floats, red_p, 0.0) != 0.0),
                        _num(floats, dist_p, 0.0) if dist_p else 0.0,
                    ))
            else:
                # VFXDitherAlpha effect stack
                layers_out.append(_mk_layer(
                    "main", "_MainTex", "_MainTex", "_MainTexUVSpeed", "_MainTexUVRotateMat",
                    "_MainTexUVWeights", _num(floats, "_UseMainTexAsAlpha", 1.0) != 0.0,
                    _num(floats, "_MainTexUseDisturb", 1.0),
                ))
                for slot_nm, kw_nm, role_nm, red_def, dist_p, spd_p, rot_p, wt_p in (
                    ("_DisturbTex1", "_USE_DISTURB", "disturb1", None, None, "_DisturbUVSpeed1", "_DisturbUVRotateMat1", "_DisturbUVWeights1"),
                    ("_DissolveTex", "_USE_DISSOLVE", "dissolve", None, "_DissolveTexUseDisturb", "_DissolveUVSpeed", "_DissolveUVRotateMat", "_DissolveUVWeights"),
                    ("_MaskTex", "_USE_MASK", "mask", 1.0, "_MaskTexUseDisturb", "_MaskTexUVSpeed", "_MaskTexUVRotateMat", "_MaskTexUVWeights"),
                ):
                    if kw_nm not in keywords:
                        continue
                    layers_out.append(_mk_layer(
                        role_nm, slot_nm, slot_nm, spd_p, rot_p, wt_p,
                        bool(red_def is not None and _num(floats, "_UseMaskTexAsAlpha", red_def) != 0.0),
                        _num(floats, dist_p, 1.0) if dist_p else 0.0,
                    ))

            bmode_v = 0 if is_dither_stack else int(round(_num(floats, "_BlendMode", 0.0)))
            bt = _hdr_gamma_rgba("_BlendTint", (1.0, 1.0, 1.0, 0.0))
            distorted = (
                (_num(floats, "_UseDisturb", 0.0) != 0.0) if family == "vfxBase"
                else ("_USE_DISTURB" in keywords)
            )
            dissolving = (
                (_num(floats, "_UseDissolve", 0.0) != 0.0) if family == "vfxBase"
                else ("_USE_DISSOLVE" in keywords)
            )
            masked = (
                (_num(floats, "_UseMask", 0.0) != 0.0) if family == "vfxBase"
                else ("_USE_MASK" in keywords)
            )
            vfx_obj: dict[str, Any] = {
                "variant": "dither" if is_dither_stack else ("advance" if family == "vfxAdvance" else "base"),
                "tint": [
                    round(_srgb_to_linear(tc[0]) * ti, 5),
                    round(_srgb_to_linear(tc[1]) * ti, 5),
                    round(_srgb_to_linear(tc[2]) * ti, 5),
                    round(ta, 4),
                ],
                "blendMode": bmode_v,
                "layers": layers_out,
                "blendTint": [
                    bt[0], bt[1], bt[2], bt[3],
                    1 if (family == "vfxAdvance" and _num(floats, "_BlendDisableVertColor", 0.0) == 0.0) else 0,
                ],
                "masked": 1 if masked else 0,
                "maskAlphaOnly": 1 if is_dither_stack else 0,
                "vertColor": 1 if _num(floats, "_DisableVertColor", 0.0) == 0.0 else 0,
                "ignorePostExp": round(_num(floats, "_IgnorePostExposure", 1.0), 4),
                "unfogged": 0 if "_USE_FOG" in keywords else 1,
                "screenUv": (
                    (1 if _num(floats, "_ScreenUVUseDepth", 1.0) != 0.0 else 0)
                    | (2 if _num(floats, "_UsePosYAsScreenV", 0.0) != 0.0 else 0)
                    | (4 if _num(floats, "_LocalPivortSpace", 0.0) != 0.0 else 0)
                ),
            }
            if distorted:
                vfx_obj["disturb"] = [
                    round(_num(floats, "_DisturbUIntensity1", 0.0), 4),
                    round(_num(floats, "_DisturbVIntensity1", 0.0), 4),
                    round(_num(floats, "_DisturbUIntensity2", 0.0), 4),
                    round(_num(floats, "_DisturbVIntensity2", 0.0), 4),
                    round(_num(floats, "_Bi_Disturb", 0.0), 4),
                    1 if (family != "vfxBase" and _num(floats, "_DisturbTex1Normal", 0.0) != 0.0) else 0,
                ]
            if family == "vfxBase" and _num(floats, "_UseWeightTex", 0.0) != 0.0:
                wi = _num(floats, "_WeightTexIntensity", 1.0)
                vfx_obj["weight"] = [
                    round(wi * _num(floats, "_DisturbUseWeight", 0.0), 4),
                    round(wi * _num(floats, "_DissolveUseWeight", 0.0), 4),
                ]
            if dissolving:
                de = _hdr_gamma_rgba("_DissolveEmissiveColor", (0.0, 0.0, 0.0, 0.0))
                vfx_obj["dissolve"] = [
                    round(_num(floats, "_DissolveScheduleOffset", 0.0) * 2.02 - 1.01, 4),
                    round(_num(floats, "_DissolveEdgeSharp", 1.0), 4),
                    round(_num(floats, "_DissolveEmissiveEdge", 0.0), 4),
                    round(de[0] * ti, 5),
                    round(de[1] * ti, 5),
                    round(de[2] * ti, 5),
                ]
            if not is_dither_stack and "_USE_FRESNEL" in keywords:
                fc = _hdr_gamma_rgba("_FresnelColor", (1.0, 1.0, 1.0, 0.0))
                vfx_obj["fresnel"] = [
                    round(_num(floats, "_FresnelPower", 1.0), 4),
                    round(_num(floats, "_FresnelBias", 0.0), 4),
                    round(_num(floats, "_FresnelFlip", 0.0), 4),
                    round(_num(floats, "_FresnelAffectOpacity", 0.0), 4),
                    fc[0], fc[1], fc[2], fc[3],
                    1 if family == "vfxAdvance" else 0,
                ]
            if not is_dither_stack and "_USE_SOFTBLEND" in keywords:
                vfx_obj["soft"] = [
                    round(max(_num(floats, "_SoftDistance", 1.0), 1e-3), 4),
                    round(_num(floats, "_SoftBias", 0.0), 4),
                ]
            if _num(floats, "_UseNearCameraFade", 0.0) != 0.0:
                s0 = _num(floats, "_NearCameraFadeDistanceStart", 0.0)
                e0 = _num(floats, "_NearCameraFadeDistanceEnd", 1.0)
                s1 = _num(floats, "_NearCameraFadeDistanceStart2", 1e5)
                e1 = _num(floats, "_NearCameraFadeDistanceEnd2", 2e5)
                vfx_obj["near"] = [
                    round(s0, 3),
                    round(e0 if abs(e0 - s0) > 1e-4 else s0 + 1e-4, 3),
                    round(s1, 3),
                    round(e1 if abs(e1 - s1) > 1e-4 else s1 + 1e-4, 3),
                ]
            if not is_dither_stack:
                exp_i = _num(floats, "_ExpIntensity", 0.0)
                if exp_i != 0.0:
                    vfx_obj["brighten"] = [
                        round(_num(floats, "_ExpThreshold", 1.0), 4),
                        round(exp_i, 4),
                    ]
            if family == "vfxBase" and "_USE_ANIM_BREATHING" in keywords:
                vfx_obj["breathing"] = [
                    round(_num(floats, "_BreathingMinAlpha", 0.0), 4),
                    round(_num(floats, "_BreathingSpeed", 1.0), 4),
                    round(_num(floats, "_BreathingPower", 1.0), 4),
                ]
            if family == "vfxBase" and _num(floats, "_InParticle", 1.0) == 0.0:
                cp = _num(floats, "_VertCameraOffset", 0.0)
                if cp != 0.0:
                    vfx_obj["camPull"] = round(cp, 4)
            if is_dither_stack:
                ap = _num(floats, "_DitherAlphaExp", 1.0)
                if abs(ap - 1.0) > 1e-4:
                    vfx_obj["alphaPower"] = round(ap, 4)
            out["vfx"] = vfx_obj

    return out
