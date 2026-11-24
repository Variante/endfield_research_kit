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

import re
from typing import Any

FAMILIES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), family)
    for pattern, family in (
        (r"^HGRP/Lit$", "lit"),
        (r"^HGRP/LitTransparent$", "litTransparent"),
        (r"^HGRP/LitEffect$", "litEffect"),
        (r"^Hidden/HGRP/LitEffectBlend$", "litEffect"),
        (r"^HGRP/LitForward$", "litForward"),
        (r"^HGRP/Foliage/Leaf$", "leaf"),
        (r"^HGRP/Foliage/Trunk$", "trunk"),
        (r"^HGRP/Foliage/Grass$", "grass"),
        (r"^HGRP/Foliage/Glow$", "foliageGlow"),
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
        (r"^HGRP/Effect/VFXRefract", "vfxRefract"),
        (r"^HGRP/Effect/VFXDitherAlpha", "vfxDitherAlpha"),
        (r"^HGRP/Effect/VFXSmoke_SixWay$", "vfxSmokeSixWay"),
        (r"FakeVolumeFog", "vfxFakeVolumeFog"),
        (r"^Hidden/VLB_", "volumetricBeam"),
        (r"terrain", "terrain"),
        (r"hlod", "hlod"),
        (r"^HGRP/MattePainting$", "mattePainting"),
        (r"^HGRP/Erosion$", "erosion"),
    )
)

# Families drawn through the lit route (noclip draws LitEffect "as Lit").
LIT_FAMILIES = frozenset({"lit", "litTransparent", "litEffect", "litForward", "leaf", "trunk", "grass",
                          "foliageGlow", "cardMesh", "terrain", "hlod", "erosion", "decal"})
MIST_FAMILIES = frozenset({"fogSimple", "cloudCard"})
UNLIT_FAMILIES = frozenset({"mattePainting"})
# Foliage cards are cut out by base alpha in the game's foliage shaders.
CUTOUT_FAMILIES = frozenset({"leaf", "grass", "cardMesh"})
TWO_SIDED_FAMILIES = frozenset({"leaf", "grass", "cardMesh"})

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
    # _BaseTextureMapCount picks the Lit texture layout; absent, `_TWO_BASEMAP` means 2, else 0.
    count = _number(floats, "_BaseTextureMapCount")
    out["layout"] = int(count) if count is not None else (2 if "_TWO_BASEMAP" in keywords else 0)
    if family in LIT_FAMILIES or shader is None:
        # an unresolved shader keeps the lit preview rather than vanishing
        out["look"] = "lit"
    elif family in MIST_FAMILIES:
        out["look"] = "mist"
        for key, default in (("_BaseAlphaIntensity", 1.0), ("_DistanceFadeStart", 0.0),
                             ("_DistanceFadeEnd", 0.0), ("_NearCameraFadeDistanceStart", 0.0),
                             ("_NearCameraFadeDistanceEnd", 0.0), ("_TopFadeContract", 1.0),
                             ("_TopFadeOffset", 0.0), ("_FogNoiseIntensity", 0.0)):
            value = _number(floats, key)
            out[key.lstrip("_")] = round(value if value is not None else default, 4)
    elif family in UNLIT_FAMILIES:
        out["look"] = "unlit"
    else:
        out["look"] = "hidden"
    # Emission (noclip surfaces/lit.ts + mesh.wgsl): `_EMISSIVE_MAP` scales
    # `_EmissiveColor` by the emissive map's R; `_EMISSIVE_MASK` by a channel
    # picked by `_EmissiveMaskChannel` (1 base alpha; two-basemap 2/3 = normal
    # map B/A, MRO 3 = MRO alpha), remapped saturate((c - 0.05) / 0.9). Any
    # other material, or a mask channel of 0, does not emit.
    mask_channel = _number(floats, "_EmissiveMaskChannel") or 0
    if "_EMISSIVE_MAP" in keywords:
        out["emission"] = "map"
    elif "_EMISSIVE_MASK" in keywords and mask_channel > 0:
        out["emission"] = "mask"
        out["emissiveMaskChannel"] = int(mask_channel)
    if "emission" in out:
        affect = _number(floats, "_AlbedoAffectEmissive")
        out["albedoAffectEmissive"] = round(affect if affect is not None else 1.0, 4)
    return out
