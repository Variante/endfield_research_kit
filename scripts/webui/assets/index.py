from __future__ import annotations

import json
import math
import hashlib
import os
import re
import struct
import time
from collections import Counter, defaultdict
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.source_paths import (
    ASSET_SOURCE_UNITY,
    ExportLayout,
    _asset_source_family,
    prune_nested_source_dirs,
    resolve_asset_source_roots,
    resolve_material_source_roots,
)
from scripts.game_data import sprite_crops, texture_samplers
from scripts.game_data.fbx_normalize import FBX_CONTENT_SCHEMA, FBX_VARIANT_SCHEMA
from scripts.webui.assets.obj_geometry import obj_has_drawable_faces
from scripts.game_data.extraction.unity_overlay import asset_map_containers
from scripts.webui.assets.fbx_root import read_fbx_root_names, read_fbx_root_names_from_bytes
from scripts.game_data.unity_store import open_store_if_present
from scripts.game_data.bundle_preload_materials import animator_preload_materials
from scripts.game_data.shader_passes import ShaderRoles
from scripts.webui.assets.fbx_cache import FbxMetadataCache, read_fbx_metadata
from scripts.webui.assets.obj_submesh_materials import apply_obj_submesh_materials
from scripts.common import (
    path_id_export_base_stem,
    path_id_export_path_id,
    rel_path,
    rel_requires_path_id_export_name,
)

ANIMATOR_FBX_PREFIX = "Unity/Animator/"
#: The converted-media types whose models are Unity store rows, not loose
#: files: Animator roots, and prefab-root GameObjects that carry no Animator.
STORED_MODEL_TYPES = ("Animator", "GameObject")


def _animator_fbx_scene_root(asset_rel: str, path: Path, stem: str, data: bytes | None = None) -> str:
    """Name the scene an Animator FBX belongs to when its file name does not.

    AnimeStudio names an Animator export after the GameObject carrying the
    Animator, which in cutscenes is a generic ``Actor``/``offset`` object. The
    first FBX root names the timeline or prefab that owns it. ``data`` is the
    file's bytes when it is a Unity store row rather than a loose file.
    """
    if not asset_rel.startswith(ANIMATOR_FBX_PREFIX) or path.suffix.lower() != ".fbx":
        return ""
    try:
        roots = read_fbx_root_names(path) if data is None else read_fbx_root_names_from_bytes(data)
    except (OSError, ValueError, struct.error):
        return ""
    root = roots[0] if roots else ""
    return root if root and root.lower() != stem.lower() else ""


ASSET_KIND_BY_EXT = {
    ".obj": "model",
    ".fbx": "model",
    ".gltf": "model",
    ".glb": "model",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".bmp": "image",
    ".gif": "image",
    ".tga": "image",
    ".tif": "image",
    ".tiff": "image",
}
VIDEO_EXTENSIONS = {
    ".mp4",
    ".webm",
    ".mov",
    ".avi",
    ".m4v",
    ".ogv",
    ".usm",
}
ASSET_HASH_HEADER_BYTES = 4096
ASSET_HASH_CHUNK_SIZE = 1024 * 1024

ASSET_SINGLE_PREFIX_RE = re.compile(r"^[A-Za-z]_")
ASSET_LOD_SUFFIX_RE = re.compile(r"(?:[_-])lod\d+$", re.IGNORECASE)
MATERIAL_TEXTURE_SUFFIXES = (
    "_basemap",
    "_bumpmap",
    "_normalmap",
    "_emissionmap",
    "_metallicglossmap",
    "_maskmap",
    "_occlusionmap",
    "_detailmap",
    "_specglossmap",
)
IMAGE_CATEGORY_PREFIXES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("pic_",), "character"),
    (("icon_round",), "icon_round"),
    (("icon_",), "icon"),
    (("item_topic",), "item_topic"),
    (("item_potential",), "item_potential"),
    (("item_",), "item"),
    (("business_card",), "business_card"),
    (("sns_",), "sns"),
    (("bg_", "background", "activity_bg"), "background"),
    (("logo",), "logo"),
    (("loading",), "loading"),
    (("tutorial",), "tutorial"),
    (("cg_",), "cg"),
    (("splash",), "splash"),
    (("chr_",), "chr_thumb"),
    (("title",), "title"),
    (("tips",), "tips"),
    (("achv_", "achievement_", "achievement-"), "achievement"),
    (("wpn_", "weapon_", "weapon-"), "weapon"),
    (("activity_",), "activity"),
    (("prts_",), "prts"),
    (("dung", "slu__dung"), "dungeon"),
    (("slu__map",), "map"),
    (("slu__ld",), "level"),
    (("slu__",), "snapshot"),
    (("dlg_",), "dialog"),
    (("gacha",), "gacha"),
    (("image_", "img_", "img-"), "image"),
    (("deco_", "deco-", "line_", "line-"), "decoration"),
    (("btn_", "btn-"), "button"),
    (("common_", "common-"), "common_ui"),
    (("uisprite",), "ui_sprite"),
    (("emoji_", "emoji-"), "emoji"),
    (("guide_", "guide-"), "guide"),
    (("tech_", "tech-"), "tech"),
    (("eny_", "eny-", "enemy_", "enemy-"), "enemy"),
    (("wiki_", "wiki-"), "wiki"),
    (("shop_", "shop-", "monthlypass"), "shop"),
    (("map_", "map-"), "map"),
    (("collection_", "collection-"), "collection"),
    (("document_", "document-"), "document"),
    (("seasonal_", "seasonal-"), "seasonal"),
    (("textfactorycommonui",), "factory_ui"),
    (("dwr_", "dwr-"), "dwr"),
    (("facskill_", "facskill-"), "factory_skill"),
    (("aibark_", "aibark-"), "aibark"),
    (("reception_", "reception-"), "reception"),
    (("racing_", "racing-"), "racing"),
    (("remotecomm_", "remotecomm-"), "remotecomm"),
    (("potential_", "potential-"), "item_potential"),
    (("boss_", "boss-"), "boss"),
    (("snapshot_", "snapshot-"), "snapshot"),
    (("poster_", "poster-"), "poster"),
    (("adventure_", "adventure-"), "adventure"),
    (("mail_", "mail-"), "mail"),
    (("chapter_", "chapter-"), "chapter"),
    (("cover_", "cover-"), "cover"),
    (("reading_", "reading-"), "reading"),
    (("text_", "text-"), "text"),
    (("ui_", "ui-"), "ui"),
    (("prgs_", "prgs-"), "progress"),
    (("decal_", "decal-"), "decal"),
)


def _image_category_name_candidates(name: str) -> list[str]:
    lower = (name or "").lower()
    candidates = [lower] if lower else []
    stripped = _strip_asset_prefix(lower)
    if stripped and stripped != lower:
        candidates.append(stripped)
    return candidates


def _has_name_token(name: str, token: str) -> bool:
    return bool(re.search(rf"(?:^|[_-]){re.escape(token)}(?:$|[_-])", name))


def classify_image_name(name: str) -> str:
    if not name:
        return "other"
    for lower in _image_category_name_candidates(name):
        for prefixes, category in IMAGE_CATEGORY_PREFIXES:
            if lower.startswith(prefixes):
                return category
        if _has_name_token(lower, "boss"):
            return "boss"
        if _has_name_token(lower, "enemy"):
            return "enemy"
        if lower.startswith("map02") or lower.startswith("map03"):
            return "map"
    return "other"


def is_material_like_texture_name(name: str) -> bool:
    if not name:
        return False
    lower = name.lower()
    if len(lower) > 2 and lower[0] == "t" and lower[1] == "_":
        return True
    if lower.startswith("terrain"):
        return True
    if len(lower) >= 2 and lower[1] == "_" and lower[0] in {"h", "m", "l"}:
        return True
    if lower.startswith("layer"):
        return True
    if lower.startswith("mask"):
        return True
    if lower.startswith("splatindexmap") or lower.startswith("etchlist"):
        return True
    return lower.endswith(MATERIAL_TEXTURE_SUFFIXES)


def _strip_asset_prefix(name: str) -> str:
    return ASSET_SINGLE_PREFIX_RE.sub("", name, count=1)


def _normalize_model_base(stem: str) -> str:
    return ASSET_LOD_SUFFIX_RE.sub("", _strip_asset_prefix(stem)).lower()


def _normalize_material_base(stem: str) -> str:
    return _strip_asset_prefix(stem).lower()


def _logical_export_stem(rel: str, stem: str) -> tuple[str, str] | None:
    base_stem = path_id_export_base_stem(stem)
    path_id = path_id_export_path_id(stem)
    if rel_requires_path_id_export_name(rel):
        if not base_stem:
            return None
        return base_stem, path_id
    return base_stem or stem, path_id


def _split_source_name(name: str) -> tuple[str, int | None]:
    match = re.match(r"^(.*?)(\d+)?$", name)
    if not match:
        return name, None
    prefix, suffix = match.groups()
    return prefix, int(suffix) if suffix else None


def _choose_preferred_rel(candidates: list[str], source: str) -> str:
    if not candidates:
        return ""
    source_prefix = f"{source}/" if source else ""
    for rel_path in candidates:
        if source_prefix and rel_path.startswith(source_prefix):
            return rel_path

    source_family = _asset_source_family(source)
    for rel_path in candidates:
        rel_source = rel_path.split("/", 1)[0]
        if _asset_source_family(rel_source) == source_family:
            return rel_path

    src_prefix, src_num = _split_source_name(source_family)

    def affinity(rel_path: str) -> tuple[int, int, str]:
        rel_source = _asset_source_family(rel_path.split("/", 1)[0])
        rel_prefix, rel_num = _split_source_name(rel_source)
        if rel_source == source_family:
            return (0, 0, rel_path)
        if rel_prefix == src_prefix:
            if src_num is not None and rel_num is not None:
                return (1, abs(rel_num - src_num), rel_path)
            if src_num is None and rel_num is None:
                return (1, 0, rel_path)
            return (2, 9999, rel_path)
        return (3, 0, rel_path)

    return min(candidates, key=affinity)


def _normalize_path_id_hex(value: Any) -> str:
    if value in (None, "", 0, "0"):
        return ""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return ""
        try:
            number = int(raw, 16) if raw.lower().startswith("0x") else int(raw, 10)
        except ValueError:
            try:
                number = int(raw, 16)
            except ValueError:
                return ""
    else:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return ""
    if number == 0:
        return ""
    return f"{number & ((1 << 64) - 1):016X}"


def _extract_material_texture_refs(material_payload: dict) -> list[dict]:
    tex_envs = ((material_payload.get("m_SavedProperties") or {}).get("m_TexEnvs") or {})
    out: list[dict] = []
    for slot, tex_env in sorted(tex_envs.items()):
        texture = (tex_env or {}).get("m_Texture") or {}
        if texture.get("IsNull"):
            continue
        texture_name = str(texture.get("Name") or "").strip()
        path_id = _normalize_path_id_hex(texture.get("m_PathID", texture.get("PathID")))
        if not texture_name and not path_id:
            continue
        ref = {"slot": slot}
        if texture_name:
            ref["name"] = texture_name
        if path_id:
            ref["pid"] = path_id
        out.append(ref)
    return out


def _character_appearance(keywords: set[str], saved: dict, disabled_passes: list[str]) -> dict:
    """Saved CharacterNPR switches and operands for an enabled diffuse ramp.

    Texture references stay in the same Material's slot list. The viewer also
    requires a resolved map before enabling each term. These are static
    candidates, without renderer overrides or the Overview light buffers.
    """
    floats = saved.get("m_Floats") or {}
    colors = saved.get("m_Colors") or {}
    tex_envs = saved.get("m_TexEnvs") or {}

    def scalar(key: str, default: float = 0.0) -> float:
        return round(float(floats.get(key, default)), 5)

    def vector(key: str, channels: str = "rgb", default: float = 1.0) -> list[float]:
        color = colors.get(key) or {}
        return [round(float(color.get(c, default)), 5) for c in channels]

    def enabled(keyword: str, prop: str) -> bool:
        return keyword in keywords and scalar(prop, 1) > 0.5

    npr = {
        "shadow": [scalar("_ShadowColorBrightness", 0.55), scalar("_ShadowColorSaturation", 1)],
        "specular": scalar("_Specular"),
        "mask": "_METALLICSPECGLOSSMAP" in keywords,
        "normal": "_NORMALMAP" in keywords,
    }
    if enabled("_SHADOW_LUT_TEX", "_UseShadowLutTex"):
        npr["lut"] = True
    if enabled("_SPEC_RAMP_ON", "_UseSpecRampMap"):
        npr["specRamp"] = scalar("_SpecRampIridescentMode")
    if enabled("_SDFLIGHTMAP", "_UseSDFLightmap"):
        npr["face"] = [*vector("_SDFRimColor"), scalar("_SkinRimOff"), scalar("_SkinRimOffScale")]
        if enabled("_HIGHLIGHT_MAP", "_FaceHighlightMap"):
            npr["highlight"] = vector("_HighlightMapVector", "rg", 0)
    if enabled("_SPECULAR_NORMALMAP", "_UseSpecBumpMap"):
        npr["split"] = scalar("_SpecBumpScale", 1)
        if scalar("_Anisotropy") > 0:
            npr["strands"] = [scalar(key) for key in (
                "_AnisotropyValue", "_AnisotropyValue2", "_AnisotropyRange2",
                "_AnisotropyEdgeFade", "_AnisotropyDirX", "_AnisotropyIntensity", "_Anisotropy",
            )]
            npr["secondary"] = vector("_AnisotropyColor2", default=0)
            if enabled("_STROKE_ON", "_StrokeOn"):
                env = tex_envs.get("_StrokeMap") or {}
                npr["stroke"] = [scalar("_StrokeScale")] + [
                    round(float((env.get(prop) or {}).get(axis, default)), 5)
                    for prop, default in (("m_Scale", 1), ("m_Offset", 0)) for axis in "XY"
                ]
    if enabled("_SPECULAR_LINE", "_SpecularLine"):
        # CharacterNPR_Hair strand lines (retail ForwardLit): [_UseLineMap, _LineAmount,
        # _LineValue, _LineRange, _LineIntensity, _LineSaturation] + _LineMap ST.
        env = tex_envs.get("_LineMap") or {}
        npr["line"] = [scalar(key, default) for key, default in (
            ("_UseLineMap", 0), ("_LineAmount", 300), ("_LineValue", 0), ("_LineRange", 0),
            ("_LineIntensity", 0), ("_LineSaturation", 1),
        )] + [round(float((env.get(prop) or {}).get(axis, default)), 5)
              for prop, default in (("m_Scale", 1), ("m_Offset", 0)) for axis in "XY"]
    if enabled("_ANISOTROPY_SPECULAR_ON", "_UseAnisotropy"):
        # Retail anisotropic GGX: main lobe stretched by DirectionMain x G,
        # a second lobe at half vector + V x OffsetAdditional tinted by
        # ColorAdditional; G also blends the F0 scale toward IntensityMultiplier.
        npr["aniso"] = [scalar(key, default) for key, default in (
            ("_AnisotropyUseGeometryTangent", 1), ("_AnisotropyDirectionMain", 0),
            ("_AnisotropyIntensityMultiplier", 1), ("_AnisotropyDirectionAdditional", 0),
            ("_AnisotropyOffsetAdditional", 0),
        )]
        npr["anisoColor"] = vector("_AnisotropyColorAdditional", default=0.2)
    if enabled("_MATCAP_ON", "_UseMatcap") and "_EyeTintColor" in colors:
        npr["eye"] = vector("_EyeTintColor")
        npr["matcap"] = [*vector("_MatcapColor", "rgba"), scalar("_MatcapNormalScale", 1)]
        if enabled("_EYE_HIGHLIGHT", "_EyeHighLight"):
            npr["glint"] = vector("_EyeHighLightColor")
            npr["scatter"] = vector("_EyeScatteringColor")
    # CharacterOutline is its own Cull Front pass, independent of the
    # material's _Cull, so double-sided clothing is outlined too.
    if (scalar("_EnableOutline") > 0.5 and scalar("_OutlineWidth") > 0
            and scalar("_IsChildMaterial") < 0.5
            and not any(str(name).lower() == "characteroutline" for name in disabled_passes)):
        npr["outline"] = [scalar("_OutlineWidth"), scalar("_OutlineOffsetZ"),
                          scalar("_OutlineColorBrightness", 0.5), scalar("_OutlineColorSaturation", 1)]
        if "_OUTLINE_MASK" in keywords and max(scalar("_EnableOutlineMask"), scalar("_UseOutlineMask")) > 0.5:
            npr["outlineMask"] = True
        # Retail outline PS: _OutlineTintEnable swaps the brightness/saturation
        # recoloured albedo for _OutlineTintColor before lighting.
        if scalar("_OutlineTintEnable") > 0.5:
            npr["outlineTint"] = vector("_OutlineTintColor")
    return npr


def _character_puppet(keywords: set[str], floats: dict, colors: dict, tex_envs: dict,
                      texture_refs: list[dict] | None) -> dict | None:
    """HGRP/CharacterNPR ``_PUPPET`` surface override (ForwardLit DXBC).

    The puppet code exists only under ``_PUPPET``; the
    ``_PUPPET_PROCEDURAL_DCURVE``-only variant compiles without it. Mask m =
    smoothstep(Down - s, Down + s, uv1.y) x (1 - smoothstep(Top - s, Top + s,
    uv1.y)) with ``_PuppetUV2AreaMask``, else the MetallicGloss map G (band
    bounds read from UnityPerMaterial by use; Down < Top in the retail
    materials). albedo = lerp(base x ``_BaseColor``, c, m); metallic lerps to
    the puppet metallic and roughness (1 - P.a) to the puppet roughness.

    Pattern mode: p = ``_PuppetPatternMap``.r at uv1 x ST (scroll at t = 0),
    c = lerp(``_PuppetBaseColor``, ``_PuppetPatternTintColor``, sat(p / E)),
    then lerp to ``_PuppetPatternTintEdgeColor`` by sat((p - E) / (1 - E))
    unless E = 1, or the pattern rgb with ``_PuppetPatternMapUseRGB``;
    metallic target ``_PuppetMetallic`` x (1 - p), roughness target
    lerp(``_PuppetRoughness``, 0.8, p).

    DCurve mode: a procedural cosine-warped line field on uv1 x
    ``_PuppetPDCurveUVScaleSpeed``.xy, v = min(1, 0.1 / |sin(x4 + y4)|) at
    t = 0, c = lerp(``_PuppetPDCurveBaseColor``, Light.rgb, sat(v / E) x
    Light.a) then lerp to Edge.rgb by sat((v - E) / (1 - E)) x Edge.a.
    The variant's half-weight secondary colour term has no identified consumer
    and is not reproduced.

    ``p`` = [mode (1 pattern, 2 dcurve), smooth, top, down (area mask off:
    -1), metallic, roughness, edge location, useRGB]; colours ``base``,
    ``tint`` (pattern tint or dcurve light, rgba), ``edge`` (rgba); ``st``
    pattern ST or dcurve UV scale; ``pattern`` texture rel.
    """
    if "_PUPPET" not in keywords:
        return None

    def color(key: str, default: tuple) -> list[float]:
        value = colors.get(key) or {}
        return [round(float(value.get(c, d)), 5) for c, d in zip("rgba", default)]

    def scalar(key: str, default: float) -> float:
        return round(float(floats.get(key, default)), 5)

    dcurve = "_PUPPET_PROCEDURAL_DCURVE" in keywords
    area = scalar("_PuppetUV2AreaMask", 0) > 0.5
    entry: dict = {"p": [
        2 if dcurve else 1,
        scalar("_PuppetMaskSmooth", 0.1),
        scalar("_PuppetMaskLocationTop", 0.5),
        scalar("_PuppetMaskLocationDown", 0.1) if area else -1,
        scalar("_PuppetMetallic", 0), scalar("_PuppetRoughness", 1),
        scalar("_PuppetPDCurveEdgeLocation", 0.3) if dcurve else scalar("_PuppetPatternTintEdgeLocation", 1),
        0 if dcurve else (1 if scalar("_PuppetPatternMapUseRGB", 0) > 0.5 else 0),
    ]}
    if dcurve:
        entry["base"] = color("_PuppetPDCurveBaseColor", (0.39, 0.58, 0.7, 1))
        entry["tint"] = color("_PuppetPDCurveLightColor", (0.57, 0.3, 0.83, 0.5))
        entry["edge"] = color("_PuppetPDCurveEdgeColor", (0.45, 0.38, 0.73, 0.5))
        scale = colors.get("_PuppetPDCurveUVScaleSpeed") or {}
        entry["st"] = [round(float(scale.get("r", 120)), 5), round(float(scale.get("g", 12)), 5), 0.0, 0.0]
    else:
        entry["base"] = color("_PuppetBaseColor", (0.5, 0.65, 0.8, 1))
        entry["tint"] = color("_PuppetPatternTintColor", (0.4, 0.2, 0.94, 1))
        entry["edge"] = color("_PuppetPatternTintEdgeColor", (0, 0, 0, 0))
        env = tex_envs.get("_PuppetPatternMap") or {}
        scale, offset = env.get("m_Scale") or {}, env.get("m_Offset") or {}
        entry["st"] = [round(float(scale.get("X", 1)), 6), round(float(scale.get("Y", 1)), 6),
                       round(float(offset.get("X", 0)), 6), round(float(offset.get("Y", 0)), 6)]
        rel = next((ref["rel"] for ref in texture_refs or []
                    if ref.get("slot") == "_PuppetPatternMap" and ref.get("rel")), None)
        # The declared default is "black": p = 0, so c = _PuppetBaseColor.
        if rel:
            entry["pattern"] = rel
    return entry


_CHARACTER_NPR_LIT_SHADERS = frozenset((
    "HGRP_CharacterNPR", "HGRP_CharacterNPR_Hair", "HGRP_CharacterNPR_Skin", "HGRP_CharacterNPR_LiquidAg",
))


def _character_clearcoat(keywords: set[str], floats: dict, colors: dict, texture_refs: list | None) -> dict | None:
    """CharacterNPR _CLEARCOAT: a second GGX layer over the base lobe.

    Retail ForwardLit: coat F0 = _ClearCoatColor x lerp(0.04, 1, _ClearCoatMetallic),
    Fc = Schlick(V.H) x _ClearCoatMask.r; direct diffuse x lerp(1, 1-Fc, mask),
    base specular x (1-Fc)^2 plus coat GGX at roughness 1-_ClearCoatSmoothness on
    the vertex (_ClearCoatNormalMode 0) or mapped normal, and a coat probe
    reflection x env BRDF x mask added to indirect specular.
    """
    if "_CLEARCOAT" not in keywords or float(floats.get("_ClearCoat", 1)) <= 0.5:
        return None
    c = colors.get("_ClearCoatColor") or {}
    out = {
        "p": [round(float(floats.get(k, d)), 4) for k, d in (
            ("_ClearCoatSmoothness", 0.95), ("_ClearCoatMetallic", 0), ("_ClearCoatNormalMode", 0))],
        "color": [round(float(c.get(k, 1)), 4) for k in "rgb"],
    }
    mask = next((ref["rel"] for ref in texture_refs or []
                 if ref.get("slot") == "_ClearCoatMask" and ref.get("rel")), None)
    if mask:
        out["mask"] = mask
    return out


def _character_silk(keywords: set[str], floats: dict, colors: dict, texture_refs: list | None) -> dict | None:
    """CharacterNPR _SILK_STOCKINGS at the dry state (retail ForwardLit DXBC).

    Wetness comes from runtime per-object weather data, so the viewer keeps it
    at zero: albedo = lerp(albedo x _SilkStockingsDryColor, _SilkStockingsColor,
    lerp(_MinAffect, _MaxAffect, min(1, (1.05 - N.V)^(2 x base alpha)))), and an
    extra tangent-frame GGX lobe at H = normalize(L + V x _SpecularValue) scaled by
    _SpecularInt x _SpecularMinAtMinWetness (x mask R with _SilkStockingsAdvance).
    Anisotropy is -lerp(_AnisoDirection, 0.5, base alpha / 2), or mask G x 2 - 1
    with Advance, times 1 - saturate(_SpecularFalloff x base alpha).
    """
    if "_SILK_STOCKINGS" not in keywords or float(floats.get("_SilkStockings", 1)) <= 0.5:
        return None
    f = lambda name, d=0.0: round(float(floats.get(name, d)), 4)
    rgb = lambda name, d: [round(float((colors.get(name) or {}).get(k, d)), 4) for k in "rgb"]
    out = {
        "p": [f("_SilkStockingsMinAffect", .05), f("_SilkStockingsMaxAffect", .9),
              round(f("_SilkStockingsSpecularInt", 5) * f("_SilkStockingsSpecularMinAtMinWetness", 0), 4),
              f("_SilkStockingsAnisoDirection"), f("_SilkStockingsSpecularValue"),
              f("_SilkStockingsSpecularFalloff"), f("_SilkStockingsAdvance")],
        "dry": rgb("_SilkStockingsDryColor", 1), "color": rgb("_SilkStockingsColor", 0),
    }
    mask = next((ref["rel"] for ref in texture_refs or []
                 if ref.get("slot") == "_SilkStockingsMask" and ref.get("rel")), None)
    if mask:
        out["mask"] = mask
    return out


def _character_fur(keywords: set[str], floats: dict, colors: dict, tex_envs: dict,
                   texture_refs: list | None) -> dict | None:
    """CharacterNPR _CHARACTER_FUR shells (retail PreGBuffer + ForwardLit DXBC).

    The FBX bakes the shells as coincident copies with the layer in uv1.x. The
    vertex stage pushes layer l along lerp(N, (1 - g) N + g (0,-1,0),
    (0.5 - 0.5 N.y) l) by _FurLengthIntensity x 0.01 x l x _FurDirMap.a (metres),
    g = _FurGravityStrength. The depth prepass dithers coverage
    clamp((1 - l^3) + N.V - _FurEdgeFade, 0, 1) x smoothstep(t - .25, t + .25,
    _FurMap.r x _FurDirMap.b), t = lerp(_FurCutoffStart, _FurCutoffEnd, l) (sqrt-
    blended by _FurSharpen), on the base-ST uv shifted by the direction-map flow
    and a per-layer jitter, then x _FurMap_ST.x + _FurMap_ST.zw; ForwardLit
    draws only what passed. ForwardLit tints albedo by lerp(1, _FurColor,
    saturate(_FurColorEnable x l / 2)) and occludes by lerp(_FurAO, 1, l).
    Runtime interaction terms (per-object contact data) stay at rest.

    ``p`` = [length, gravity, cutStart, cutEnd, sharpen, edgeFade, dirEnable,
    flow, noise, ao, colorEnable]; the cbuffer slot shared by the jitter weight
    is read as _FurNoise (its toggle) rather than _FurTTIntensity.
    """
    if "_CHARACTER_FUR" not in keywords or float(floats.get("_UseCharacterFur", 1)) <= 0.5:
        return None
    rels = {ref.get("slot"): ref.get("rel") for ref in texture_refs or [] if ref.get("rel")}
    if not rels.get("_FurMap"):
        return None
    f = lambda name, d=0.0: round(float(floats.get(name, d)), 4)
    env = tex_envs.get("_FurMap") or {}
    scale, offset = env.get("m_Scale") or {}, env.get("m_Offset") or {}
    out = {
        "p": [f("_FurLengthIntensity", 1), f("_FurGravityStrength"), f("_FurCutoffStart"),
              f("_FurCutoffEnd", 1), f("_FurSharpen"), f("_FurEdgeFade"), f("_FurDirMapEnable"),
              f("_FurFlowBaseStrength", .005), f("_FurNoise"), f("_FurAO", 1), f("_FurColorEnable")],
        "color": [round(float((colors.get("_FurColor") or {}).get(k, 1)), 4) for k in "rgb"],
        "noise": rels["_FurMap"],
        "st": [round(float(scale.get("X", 1)), 6), round(float(offset.get("X", 0)), 6),
               round(float(offset.get("Y", 0)), 6)],
    }
    if rels.get("_FurDirMap"):
        out["dir"] = rels["_FurDirMap"]
    return out


def _character_uv2_color(keywords: set[str], floats: dict, colors: dict, texture_refs: list | None) -> dict | None:
    """CharacterNPR _UV2_COLOR fur/feather cards (retail ForwardLit DXBC).

    _ExtraAlphaMask is sampled on vertex uv1 (TEXCOORD4). Coverage becomes
    mask.a x smoothstep(_ViewFade - 0.2, _ViewFade, |N.V|) x _BaseColor.a, so the
    base map alpha is no longer the alpha-test input, and the albedo is scaled by
    lerp(_ExtraRootTintColor, 1, mask.g) x lerp(_ExtraDepthTintColor, 1, mask.b).
    The alpha-test prepass body is not exported; it is assumed to clip the same
    surface alpha the ForwardLit pass blends with.
    """
    if "_UV2_COLOR" not in keywords or float(floats.get("_UseUV2Color", 1)) <= 0.5:
        return None
    mask = next((ref["rel"] for ref in texture_refs or []
                 if ref.get("slot") == "_ExtraAlphaMask" and ref.get("rel")), None)
    if not mask:
        return None
    tint = lambda name: [round(float((colors.get(name) or {}).get(k, 1)), 4) for k in "rgb"]
    return {"p": [round(float(floats.get("_ViewFade", 0)), 4)], "root": tint("_ExtraRootTintColor"),
            "depth": tint("_ExtraDepthTintColor"), "mask": mask}


def _character_parallax(keywords: set[str], floats: dict, colors: dict, tex_envs: dict,
                        texture_refs: list[dict] | None) -> dict | None:
    """HGRP/CharacterNPR ``_PARALLAX_MAP`` inner glow (retail ForwardLit DXBC).

    The shader ray-marches ``_ParallaxTex.x`` (UV0 through ``_ParallaxTex_ST``)
    along the tangent-space view ray: ``min(_ParallaxMarchNum, 20)`` layers,
    step ``V.xy / max(V.z, 0.001) * -_ParallaxScale / n``, linear refinement
    between the last two samples. The refined height times the gamma
    ``[HDR] _ParallaxColor``, the base alpha and the premultiply factor
    ``1 - _AlphaPremultiply + alpha * _AlphaPremultiply`` is added to the
    indirect term before lighting; the base UV is not offset.
    ``p`` = [march count, scale, use interpolated normal, premultiply,
    _BaseColor alpha]; ``color`` gamma rgb; ``tex`` rel with ``st``.
    """
    if "_PARALLAX_MAP" not in keywords:
        return None
    rel = next((ref["rel"] for ref in texture_refs or []
                if ref.get("slot") == "_ParallaxTex" and ref.get("rel")), None)
    color = colors.get("_ParallaxColor") or {}
    rgb = [round(float(color.get(c, 0.0)), 5) for c in "rgb"]
    if not rel or max(rgb) <= 0:
        return None
    env = tex_envs.get("_ParallaxTex") or {}
    st = [round(float((env.get(prop) or {}).get(axis, default)), 5)
          for prop, default in (("m_Scale", 1), ("m_Offset", 0)) for axis in "XY"]
    base = colors.get("_BaseColor") or {}
    p = [round(float(floats.get(key, default)), 5) for key, default in (
        ("_ParallaxMarchNum", 3), ("_ParallaxScale", 0.5), ("_ParallaxUseNormal", 0), ("_AlphaPremultiply", 0))]
    p.append(round(float(base.get("a", 1.0)), 5))
    return {"p": p, "color": rgb, "tex": rel, "st": st}


def _character_matcap_env(keywords: set[str], floats: dict, colors: dict,
                          texture_refs: list[dict] | None) -> dict | None:
    """CharacterNPR ``_MATCAP_ENV_REFLECTION_ON`` environment reflection.

    Retail ForwardLit DXBC replaces the reflection-probe radiance with
    ``_MatcapTex`` sampled at ``normalize(view-space N).xy * 0.5 + 0.5``,
    times ``_MatcapColor`` (HDR), then applies the usual multi-scatter
    environment BRDF, environment intensity and specular occlusion. Eye
    materials (``_EyeTintColor``) use ``_MATCAP_ON`` instead and are excluded.
    Publishes ``color`` (raw HDR rgb) and ``tex`` (the matcap rel).
    """
    if "_MATCAP_ENV_REFLECTION_ON" not in keywords or float(floats.get("_UseMatcap", 1)) <= 0.5:
        return None
    if "_EyeTintColor" in colors:
        return None
    rel = next((ref["rel"] for ref in texture_refs or []
                if ref.get("slot") == "_MatcapTex" and ref.get("rel")), None)
    if not rel:
        return None
    color = colors.get("_MatcapColor") or {}
    return {"color": [round(float(color.get(c, 1.0)), 5) for c in "rgb"], "tex": rel}


def _stylized_fresnel(keywords: set[str], floats: dict, colors: dict, tex_envs: dict,
                      texture_refs: list[dict] | None) -> dict | None:
    """HGRP/CharacterNPR(_Hair/_Skin) ``_STYLIZED_FRESNEL`` (ForwardLit DXBC).

    n = saturate((noise.r, or .a with NoiseUseColor, - 0.5) x Contrast + 0.5)
    on uv0/uv1 x ST (scroll at t = 0; the noise map defaults to white);
    col = Color.rgb x (NoiseUseColor ? noise.rgb x n : 1);
    f = clamp((Invert ? NdotV : 1 - NdotV) + Bias + n x NoiseBiasScale, 1e-4, 1),
    using the normal-mapped normal only with UseNormalMap;
    f = saturate(Amount x (f^Pow - Hardness) / max(1 - Hardness, 1e-3)) x n.
    The albedo lerps to col by f, and Color.a x f x col is added to emission.
    The shadowed lighting term weights f by ``_StylizedFresnelShadow``
    (1 in almost every material); the viewer applies the lit-term weight.
    The polar UV set (2) is not published.

    ``p`` = [pow, hardness, bias, amount, invert, useNormalMap,
    noiseBiasScale, contrast, uvSet, noiseUseColor, shadow]; ``color`` gamma
    rgba (HDR); ``noise`` texture rel with ``st``.
    """
    if "_STYLIZED_FRESNEL" not in keywords:
        return None

    def scalar(key: str, default: float) -> float:
        return round(float(floats.get(key, default)), 5)

    uv_set = scalar("_StylizedUVSet", 0)
    if uv_set > 1.5:
        return None
    value = colors.get("_StylizedFresnelColor") or {}
    entry: dict = {
        "p": [scalar("_StylizedFresnelPow", 2), scalar("_StylizedFresnelHardness", 0),
              scalar("_StylizedFresnelBias", 0), scalar("_StylizedFresnelAmount", 2),
              1 if scalar("_StylizedFresnelInvert", 0) > 0.5 else 0,
              1 if scalar("_StylizedFresnelUseNormalMap", 0) > 0.5 else 0,
              scalar("_StylizedNoiseBiasScale", 0), scalar("_StylizedNoiseContrast", 1),
              uv_set, 1 if scalar("_StylizedFresnelNoiseUseColor", 0) > 0.5 else 0,
              scalar("_StylizedFresnelShadow", 1)],
        "color": [round(float(value.get(c, 0)), 5) for c in "rgba"],
    }
    rel = next((ref["rel"] for ref in texture_refs or []
                if ref.get("slot") == "_StylizedFresnelNoiseMap" and ref.get("rel")), None)
    if rel:
        env = tex_envs.get("_StylizedFresnelNoiseMap") or {}
        scale, offset = env.get("m_Scale") or {}, env.get("m_Offset") or {}
        entry["noise"] = rel
        entry["st"] = [round(float(scale.get("X", 1)), 6), round(float(scale.get("Y", 1)), 6),
                       round(float(offset.get("X", 0)), 6), round(float(offset.get("Y", 0)), 6)]
    return entry


def _character_vfx_special(keywords: set[str], floats: dict, colors: dict, tex_envs: dict,
                           texture_refs: list[dict] | None) -> dict | None:
    """HGRP/CharacterNPR family ``_CHARACTER_VFX_SPECIAL`` (ForwardLit DXBC).

    blend = ``_VFXSpecialBlendTex`` (default black) at the blend UV set x ST;
    main = ``_VFXSpecialMainTex`` (default white) at the main UV set displaced
    by ``_VFXSpecialBlendTexRForDisturb`` x blend.r, x ST, replaced by
    (1, 1, 1, main.r) with ``_UseVFXMainTexAsAlpha``; vfx = main x
    (``_VFXColor``.rgb x Intensity, ``_VFXColor``.a x ``_VFXColorAlpha``).
    e = blend.r - (``_SpecialDissolveScheduleOffset`` x 2.02 - 1.01);
    edge = sat(-e); a = sat(e) x vfx.a.
    c = blend.rgb x sat(BlendTint.a x (ColorAlpha' x main.a + blend.a)) x
    BlendTint.rgb + vfx.rgb; c = lerp(c, Fresnel.rgb x edge x Intensity, edge);
    f = sat(Bias + NdotV)^Power, f = lerp(1 - f, f, Flip);
    c = lerp(c, Fresnel.rgb, Fresnel.a x f); emission += c x a x
    lerp(1, f, ``_VFXFresnelAffectOpacity``). With ``_VFXAlphaAffectTotalMat``
    the surface alpha is multiplied by a. Rendered at time 0 (the
    ``_VFXSpecialParam`` scroll is dropped); the polar and screen UV sets
    are not published.

    ``p`` = [main uv1, blend uv1, main R as alpha, intensity, colour alpha,
    dissolve offset, blend R disturb, fresnel uses normal map, alpha affects
    material]; ``fres`` = [bias, affect opacity, power, flip]; gamma colours.
    """
    if "_CHARACTER_VFX_SPECIAL" not in keywords:
        return None

    def scalar(key: str, default: float) -> float:
        return round(float(floats.get(key, default)), 5)

    def color(key: str, default: tuple) -> list[float]:
        value = colors.get(key) or {}
        return [round(float(value.get(c, d)), 5) for c, d in zip("rgba", default)]

    def st(slot: str) -> list[float]:
        env = tex_envs.get(slot) or {}
        scale, offset = env.get("m_Scale") or {}, env.get("m_Offset") or {}
        return [round(float(scale.get("X", 1)), 6), round(float(scale.get("Y", 1)), 6),
                round(float(offset.get("X", 0)), 6), round(float(offset.get("Y", 0)), 6)]

    main_set = scalar("_VFXMainUVSet", 0)
    blend_set = scalar("_VFXBlendUVSet", 0) if scalar("_UseBlendUVSet", 0) > 0.5 else main_set
    if main_set > 1.5 or blend_set > 1.5:
        return None
    refs = {ref.get("slot"): ref["rel"] for ref in texture_refs or [] if ref.get("rel")}
    entry: dict = {
        "p": [1 if main_set > 0.5 else 0, 1 if blend_set > 0.5 else 0,
              1 if scalar("_UseVFXMainTexAsAlpha", 0) > 0.5 else 0,
              scalar("_VFXColorIntensity", 1), scalar("_VFXColorAlpha", 1),
              scalar("_SpecialDissolveScheduleOffset", 0), scalar("_VFXSpecialBlendTexRForDisturb", 1),
              1 if scalar("_VFXFresnelUseNormalMap", 0) > 0.5 else 0,
              1 if scalar("_VFXAlphaAffectTotalMat", 0) > 0.5 else 0],
        "fres": [scalar("_VFXFresnelBias", 0), scalar("_VFXFresnelAffectOpacity", 1),
                 scalar("_VFXFresnelPower", 1), scalar("_VFXFresnelFlip", 0.001)],
        "color": color("_VFXColor", (1, 1, 1, 1)),
        "blendTint": color("_VFXBlendTint", (1, 1, 1, 1)),
        "fresColor": color("_VFXFresnelColor", (1, 1, 1, 1)),
        "mainSt": st("_VFXSpecialMainTex"),
        "blendSt": st("_VFXSpecialBlendTex"),
    }
    if refs.get("_VFXSpecialMainTex"):
        entry["main"] = refs["_VFXSpecialMainTex"]
    if refs.get("_VFXSpecialBlendTex"):
        entry["blend"] = refs["_VFXSpecialBlendTex"]
    return entry


def _character_proxy_lod(floats: dict, colors: dict) -> dict | None:
    """HGRP/CharacterNPR_ProxyLod ForwardLit colour (crowd LOD proxies).

    The retail fragment (DXBC, ``HG_ENABLE_MV``) samples no texture besides
    the VAT used by the vertex stage: albedo = lerp(``_BaseColor``,
    ``_TintColor``, uv0.y ^ ``_TintSplit``); rim = ``_FresnelColor`` x
    (1 - N.V) ^ (``_FresnelPower`` x (1 - 1.5 saturate(uv0.y - 0.5))) x
    smoothstep(saturate(4 (uv0.y - ``_FresnelRootFade``))); out = (albedo +
    rim) x (0.75 + 0.25 shadow), with no N.L term. Recognised by its
    property set, since material rows carry no shader name here.
    """
    base, tint, fres = (colors.get(k) for k in ("_BaseColor", "_TintColor", "_FresnelColor"))
    if not ("_TintSplit" in floats and "_FresnelRootFade" in floats
            and all(isinstance(c, dict) for c in (base, tint, fres))):
        return None
    rgba = lambda c: [round(float(c.get(k, 1.0)), 4) for k in "rgba"]
    return {
        "base": rgba(base), "tint": rgba(tint), "fres": rgba(fres)[:3],
        "p": [round(float(floats.get("_TintSplit", 1.0)), 4), round(float(floats.get("_FresnelPower", 5.0)), 4),
              round(float(floats.get("_FresnelRootFade", 0.3)), 4)],
    }


_EROSION_MAPS = (
    ("nro", "_BaseNormalMap"), ("mix", "_MetalMixMap"), ("noise", "_NoisePatternMap"),
    ("detail", "_DetailNormalMap"), ("ramp", "_FlowRampMap"),
)
_EROSION_PARAMS = (
    ("_BaseNormalTilling", 1), ("_NormalScale", 1), ("_DetailNormalTilling", 1), ("_DetailNormalScale", 1),
    ("_NoisePatternMapTilling", 1), ("_NoiseStrength", 0.9), ("_NoiseMin", 0.1), ("_NoiseEmissiveStrength", 0.2),
    ("_Roughness", 1), ("_DetailRoughnessCover", 0), ("_Metallic", 0), ("_MetallicOffset", 0),
    ("_FlowNormalTilling", 0.1), ("_FlowNoiseStrength", 0.1), ("_FlowSpeedOffset", 0), ("_FlowColorOffset", 0),
    ("_FlowColorStrength", 0.1), ("_FlowColorEmissiveStrength", 0), ("_FlowRoughness", 0.1),
    ("_OcclusionStrength", 1), ("_DistanceBlend", 1000),
)
_EROSION_COLORS = (
    ("base", "_BaseColor"), ("metal", "_MetallicColor"), ("tint", "_NoisePatternTintColor"),
    ("edge", "_NoisePatternAlphaTintColor"), ("top", "_FlowTopColor"), ("bottom", "_FlowBottomColor"),
)


def _erosion(floats: dict, colors: dict, texture_refs: list[dict] | None) -> dict | None:
    """HGRP/Erosion surface inputs (the material's exact ``m_Shader`` link).

    Retail ``Erosion`` pass (deferred, vulkan/d3d11 ``HG_ENABLE_MV``) with
    UnityPerMaterial slots assigned by use; each matches its property's
    inspector label and the colours appear in declaration order:
    metal = saturate(1 - mix.x); POM-march ``noise.x`` as height
    (``_NoiseStrength`` offset scale, 20 steps, +0.42 bias), then
    noiseCol = noise(uv' x ``_NoisePatternMapTilling``).rgb x
    ``_NoisePatternTintColor`` x nro.w x max(N.V, ``_NoiseMin``) x distance
    fade; ramp = ``_FlowRampMap``(objY x ``_FlowNormalTilling`` + mix.y x
    ``_FlowNoiseStrength`` + ``_FlowSpeedOffset``) x lerp(bottom, top,
    1 - smoothstep(0, objY, ``_FlowColorOffset``)); albedo (GBuffer RT4) =
    lerp(``_BaseColor`` + noiseCol + edge x metal, ``_MetallicColor``, metal)
    + ramp x ``_FlowColorStrength`` x mix.z; emission (RT0) = noiseCol x
    ``_NoiseEmissiveStrength`` + ramp x ``_FlowColorEmissiveStrength`` x
    (1 - mix.z); metallic = ``_Metallic`` x (metal - ``_MetallicOffset``);
    AO = lerp(1, mix.y, ``_OcclusionStrength``); roughness =
    saturate(lerp(lerp(``_Roughness`` x mix.w, detail.a,
    ``_DetailRoughnessCover``), 0.01, metal) - |ramp| x ``_FlowRoughness``);
    normal = base (BC5 RG) x ``_NormalScale`` + detail (xA, G) x
    ``_DetailNormalScale`` with tangent Y flattened by metal. Object blend
    (scene depth) and the light-facing translucency need a scene and are not
    published.
    """
    rels = {ref.get("slot"): ref.get("rel") for ref in texture_refs or [] if ref.get("rel")}
    maps = {key: rels.get(slot) for key, slot in _EROSION_MAPS}
    if not maps["nro"] or not maps["mix"]:
        return None

    def color(key: str) -> list[float]:
        value = colors.get(key) or {}
        return [round(float(value.get(c, 1.0)), 5) for c in "rgb"]

    out: dict = {key: rel for key, rel in maps.items() if rel}
    out["p"] = [round(float(floats.get(key, default)), 5) for key, default in _EROSION_PARAMS]
    out.update({key: color(prop) for key, prop in _EROSION_COLORS})
    return out


_EROSION_DYNAMIC_MAPS = _EROSION_MAPS + (("lut", "_ColorLUTMap"), ("matcap", "_MatcapNormalMap"))
_EROSION_DYNAMIC_PARAMS = (
    ("_BaseNormalTilling", 1), ("_NormalScale", 1), ("_DetailNormalTilling", 1), ("_DetailNormalScale", 1),
    ("_NoisePatternMapTilling", 1), ("_NoiseStrength", 0.9), ("_NoiseMin", 0.1), ("_NoiseEmissiveStrength", 0.2),
    ("_NoiseColorMode", 0), ("_DistanceBlend", 1000), ("_Roughness", 1), ("_DetailRoughnessCover", 0),
    ("_Metallic", 0), ("_MetallicOffset", 0), ("_OcclusionStrength", 1), ("_MatcapNormalStrength", 0),
    ("_MatcapNormalAreaOffset", 0), ("_MatcapNormalTilling", 1), ("_FlowNormalTilling", 0.1), ("_FlowNoiseStrength", 0.1),
    ("_FlowSpeedOffset", 0), ("_FlowColorOffset", 0), ("_FlowColorStrength", 0.1), ("_FlowRoughness", 0.1),
    ("_FlowRoughnessOffset", 0), ("_RippleWidth", 0), ("_RippleNoiseStrength", 0), ("_RippleColorOffset", 0),
    ("_RingRatio", 0), ("_DetailNormalSpeed", 0), ("_RippleSpeed", 0),
)
_EROSION_DYNAMIC_COLORS = (
    ("base", "_BaseColor"), ("tint", "_NoisePatternTintColor"), ("top", "_FlowTopColor"),
    ("bottom", "_FlowBottomColor"), ("rtop", "_RippleTopColor"), ("rbot", "_RippleBottomColor"),
)


def _erosion_dynamic(floats: dict, colors: dict, texture_refs: list[dict] | None) -> dict | None:
    """HGRP/ErosionDynamic surface inputs (exact ``m_Shader`` link), ``dyn`` 1.

    A separate program from HGRP/Erosion. UnityPerMaterial slots assigned by
    use and declaration order: albedo (GBuffer RT4) = ``_ColorLUTMap``(1 -
    mix.x) x ``_BaseColor`` + noiseCol x saturate((mix.x - 0.2)^3) + ripple
    colour x mix.z + flow ramp x ``_FlowColorStrength`` x nro.w; emission (RT0)
    = noiseCol x ``_NoiseEmissiveStrength`` x the same weight x 10; metallic =
    ``_Metallic`` x saturate(1 - mix.x + ``_MetallicOffset``); AO =
    lerp(1, mix.y, ``_OcclusionStrength``); normal = base (xyz, XY x
    ``_NormalScale`` x mix.x) + matcap normal (view-normal UV x
    ``_MatcapNormalTilling``) + detail normal x ``_DetailNormalScale`` x 5.
    Ripples ring the three ``_RippleConfig`` object-space centres (radius in w).
    Time-driven terms are drawn at time 0; the world-space scan glow around
    ``_CoreWorldPosition``, vertex animation and VFX dissolve are not published.
    """
    rels = {ref.get("slot"): ref.get("rel") for ref in texture_refs or [] if ref.get("rel")}
    maps = {key: rels.get(slot) for key, slot in _EROSION_DYNAMIC_MAPS}
    if not maps["nro"] or not maps["mix"] or not maps["lut"]:
        return None

    def color(key: str, default: float = 1.0) -> list[float]:
        value = colors.get(key) or {}
        return [round(float(value.get(c, default)), 5) for c in "rgb"]

    out: dict = {"dyn": 1, **{key: rel for key, rel in maps.items() if rel}}
    out["p"] = [round(float(floats.get(key, default)), 5) for key, default in _EROSION_DYNAMIC_PARAMS]
    out.update({key: color(prop) for key, prop in _EROSION_DYNAMIC_COLORS})
    out["ripple"] = [
        [round(float((colors.get(f"_RippleConfig{i}") or {}).get(c, 0.0)), 5) for c in "rgba"] for i in range(3)
    ]
    return out


def _lit_parallax(floats: dict, colors: dict, tex_envs: dict, keywords: set[str],
                  texture_refs: list[dict] | None) -> dict | None:
    """LitEffect/LitFactoryBuilding ``_PARALLAX_MAP`` glow inputs.

    The retail pixel program ray-marches ``_ParallaxMap.x`` as a height field
    in tangent space, samples ``_ParallaxNoiseMap.y`` at the hit UV and adds
    ``lerp(_ParallaxColorDark, _ParallaxColor, noise) * mask^2 *
    NdotV^floor(_ParallaxFresnelStrength) * _ParallaxIntensity`` to emission.
    ``p`` = [strength, march count, tilling, noise tilling, fresnel, mask
    channel, UV1 selector, intensity]. The world-space variant and the
    character-position/animation brightness terms are not published.
    """
    if "_PARALLAX_MAP" not in keywords or "_PARALLAX_MAP_WORLDSPACE" in keywords:
        return None
    if floats.get("_ParallaxMappingType", 0) != 0 or "_ParallaxColor" not in colors:
        return None
    rels = {ref.get("slot"): ref.get("rel") for ref in texture_refs or [] if ref.get("rel")}
    height, noise = rels.get("_ParallaxMap"), rels.get("_ParallaxNoiseMap")
    if not height or not noise:
        return None

    def color(key: str) -> list[float]:
        value = colors.get(key) or {}
        return [round(float(value.get(c, 0.0)), 5) for c in "rgb"]

    bright, dark = color("_ParallaxColor"), color("_ParallaxColorDark")
    intensity = float(floats.get("_ParallaxIntensity", 1))
    if intensity <= 0 or not any(bright + dark):
        return None
    out = {
        "p": [round(float(floats.get(key, default)), 5) for key, default in (
            ("_ParallaxStrength", 0), ("_ParallaxMarchNum", 2), ("_ParallaxTilling", 1),
            ("_ParallaxNoiseMapTilling", 1), ("_ParallaxFresnelStrength", 1),
            ("_ParallaxMaskChannel", 0), ("_ParallaxMapUVType", 0), ("_ParallaxIntensity", 1),
        )],
        "color": bright, "dark": dark, "height": height, "noise": noise,
    }
    if floats.get("_UseParallaxMask", 0) > 0.5:
        mask = rels.get("_ParallaxMaskMap")
        if not mask:
            return None
        out["mask"] = mask
    return out


_VFX2_SAMPLES = (
    # (texture slot, UV-vector prefix, UV-vector suffix)
    ("_MainTex", "_MainTex", ""),
    ("_MaskTex", "_MaskTex", ""),
    ("_BlendTex", "_BlendTex", ""),
    ("_DisturbTex1", "_Disturb", "1"),
    ("_NormalMap", "_NormalMap", ""),
)


def _vfx2_sample_tex_chain(floats: dict, keywords: set, sample, num, vec) -> dict | None:
    """VFXBaseV2 generic ``_SAMPLE_TEX0..5`` chain, or None.

    Retail fragment (vulkan/d3d11 programs of HGRP/Effect/VFXBaseV2): each
    compiled ``_SampleTexN`` is sampled in order at its own UV plus the running
    disturb offset times ``_SampleTexNUseDisturb``, turned into ``(1, 1, 1, r)``
    under ``_UseSampleTexNAsAlpha``, and added into one-hot accumulators
    ``_SampleTexNUseWeightK`` (K 0 Disturb1, 1 Disturb2, 2 Weight, 3 Mask,
    4 Blend, 5 Dissolve; tex5 has no switches and is the dissolve map).
    Accumulators start at ``1 - _UseDisturb``, ``1 - _UseDisturb *
    _UseDisturb2``, ``1 - _UseWeightTex``, ``1 - _UseMask``, 0, 0. After the
    Disturb1/2 texture ``d = acc.x * (_Bi_Disturb + 1) - _Bi_Disturb`` gives
    ``(d * U, d * V)`` or, under ``_DisturbTexNNormal``, ``(acc.wy * d-scaled
    w * 2 - 1) * U``; a Weight texture scales the offset by ``lerp(1, W.x,
    _WeightTexIntensity * _DisturbUseWeight)``. ``_MainTex`` is sampled at
    ``uv + offset * _MainTexUseDisturb``; ``res = tint * main * M``;
    ``rgb += B.rgb * saturate((res.a + B.a) * _BlendTint.a) * _BlendTint.rgb``;
    ``_UseDissolve``: ``v = D.x - lerp(-1, (_DissolveScheduleOffset + custom.z)
    * 2.02 - 1.01, lerp(1, W.x, _WeightTexIntensity * _DissolveUseWeight))``,
    ``a *= saturate(v * _DissolveEdgeSharp)``, ``e = saturate((_DissolveEmissiveEdge
    - v) * sharp)``, ``rgb = lerp(rgb, _DissolveEmissiveColor.rgb * e *
    _TintColorIntensity, e)``. Particle custom data is taken as zero.
    """
    textures = []
    for n in range(6):
        if f"_SAMPLE_TEX{n}" not in keywords:
            continue
        # A compiled slot without a texture still samples its declared "white"
        # default (rel ""), so it still feeds its accumulators (e.g. the mask).
        uv = sample(f"_SampleTex{n}", f"_SampleTex{n}", "")
        k =[num(f"_SampleTex{n}UseWeight{w}") for w in range(6)]
        if n == 5:
            k = [0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
        textures.append({**uv, "a": num(f"_UseSampleTex{n}AsAlpha"), "ud": num(f"_SampleTex{n}UseDisturb"), "k": k})
    if not textures:
        return None
    return {
        "t": textures,
        "d": [num("_UseDisturb"), num("_UseDisturb2"), num("_Bi_Disturb"),
              num("_DisturbUIntensity1"), num("_DisturbVIntensity1"), num("_DisturbTex1Normal"),
              num("_DisturbUIntensity2"), num("_DisturbVIntensity2"), num("_DisturbTex2Normal"),
              num("_MainTexUseDisturb")],
        "w": [num("_UseWeightTex"), num("_WeightTexIntensity", 1.0), num("_DisturbUseWeight"),
              num("_DissolveUseWeight"), num("_UseMask")],
        "bt": vec("_BlendTint", (1, 1, 1, 1)),
        "dis": [num("_UseDissolve"), num("_DissolveScheduleOffset"), num("_DissolveEdgeSharp", 1.0),
                num("_DissolveEmissiveEdge")] + vec("_DissolveEmissiveColor", (0, 0, 0, 0)),
    }


def _vfx_decal(floats: dict, colors: dict, tex_envs: dict, keywords: set,
               texture_refs: list[dict] | None) -> dict | None:
    """HGRP/Effect/VFXDecal inputs as a ``vfx2`` preview entry, or None.

    The retail fragment (``HGRP_Effect_VFXDecal`` VFXDecal pass, d3d11
    ``_USE_MASK`` variant) unprojects scene depth into the decal's object
    space, clips to the unit cube and takes ``uv = obj.xz + 0.5``; main and
    mask are sampled at ``rotate(uv - 0.5, *UVRotate degrees) + 0.5`` then
    ``_ST`` (each optionally red-as-alpha), ``rgb = _DecalBaseColor * mask *
    main`` with alpha scaled by ``_TintColorAlpha``, faded by height
    (``_HeightFade``/``_HeightFadeOffset``) and edges (``_EdgeFadeX/Z``), and
    written premultiplied (One, OneMinusSrcAlpha). That is the ``vfx2``
    fixed-slot chain with tint intensity 1, so the decal is published in its
    shape plus ``decal: 1``; the viewer lays the projection box onto its own
    floor (object y = 0, where the height fade is 1) and feeds that floor's
    ``obj.xz + 0.5`` as uv0. Static time-zero preview: UV scrolling,
    dissolve, crack parallax, normal blend, fog and the edge fades (1 at
    their zero defaults) are not drawn; screen-UV samples are left at the
    mesh UV.
    """
    if "_DecalBaseColor" not in colors or "_UseMainTexAsAlpha" not in floats:
        return None
    rels = {ref.get("slot"): ref.get("rel") for ref in texture_refs or [] if ref.get("rel")}
    if not rels.get("_MainTex"):
        return None

    def num(key: str, default: float = 0.0) -> float:
        value = floats.get(key, default)
        return round(float(value), 4) if isinstance(value, (int, float)) else default

    def sample(slot: str, prefix: str) -> dict:
        env = tex_envs.get(slot) if isinstance(tex_envs, dict) else None
        scale = (env or {}).get("m_Scale") or {}
        offset = (env or {}).get("m_Offset") or {}
        uv = {
            "rel": rels.get(slot) or "",
            "st": [round(float(scale.get("X", 1)), 5), round(float(scale.get("Y", 1)), 5),
                   round(float(offset.get("X", 0)), 5), round(float(offset.get("Y", 0)), 5)],
        }
        angle = math.radians(num(f"{prefix}UVRotate"))
        if angle:
            c, s = round(math.cos(angle), 5), round(math.sin(angle), 5)
            uv["rot"] = [c, s, -s, c]
        if int(num(f"{prefix}SwitchUV")) == 2 and "_USE_POLARUV" in keywords:
            uv["w"] = [0.0, 0.0, 1.0, 0.0]
        return uv

    tint = colors.get("_DecalBaseColor") or {}
    out = {
        "decal": 1,
        "mode": int(num("_BlendMode")),
        "tint": [round(float(tint.get(c, 1.0)), 5) for c in "rgba"],
        "ti": 1.0,
        "ta": num("_TintColorAlpha", 1.0),
        "pa": num("_ProcedureAlpha", 1.0),
        "mainA": num("_UseMainTexAsAlpha"),
        "main": sample("_MainTex", "_MainTex"),
    }
    if num("_UseMask") > 0 and "_USE_MASK" in keywords and rels.get("_MaskTex"):
        out["mask"] = {**sample("_MaskTex", "_MaskTex"), "a": num("_UseMaskTexAsAlpha")}
    if num("_UseParallax") > 0 and "_USE_PARALLAX" in keywords and rels.get("_DepthTex"):
        # _USE_PARALLAX: 31-step relief march of _DepthTex.x (white = surface)
        # at the main uv, step -_ParallaxScale * V.xy / V.z / 30 in the decal's
        # tangent frame, linear refinement between the last two layers. Main
        # and _CrackMask read at the marched uv; the mask does not. Colour adds
        # lerp(_CrackColor * cm, noise * _CrackNoiseColor * _CrackNoiseIntensity, cm)
        # with noise = _CrackNoiseTex(uv0 * ST + offset); alpha is unchanged.
        crack = colors.get("_CrackColor") or {}
        noise = colors.get("_CrackNoiseColor") or {}
        out["par"] = {
            "s": num("_ParallaxScale", 0.2),
            "depth": rels["_DepthTex"],
            "crack": rels.get("_CrackMask") or "",
            "noise": {**sample("_CrackNoiseTex", "_CrackNoiseTex"), "rot": [1, 0, 0, 1]} if rels.get("_CrackNoiseTex") else None,
            "cc": [round(float(crack.get(c, 0.0)), 5) for c in "rgb"],
            "nc": [round(float(noise.get(c, 0.0)), 5) for c in "rgb"],
            "ni": num("_CrackNoiseIntensity", 1.0),
        }
    return out


def _vfx_base_v2(floats: dict, colors: dict, tex_envs: dict, keywords: set,
                 texture_refs: list[dict] | None) -> dict | None:
    """Static inputs of the HGRP VFX mesh fragment (CharacterNPR_VFX/VFXBaseV2), or None.

    Routing follows the DXBC-verified recoveries in the Reconstruction Lab
    (``EndfieldCharacterNPRVFXGameLike.shader`` ForwardOnly, checked for
    _USE_MASK/_USE_BLEND/_USE_DISTURB): per-sample UV = rotate(uv - 0.5) by
    ``*UVRotateMat`` (stored as colour m00,m01,m10,m11) + 0.5, then ``_ST``;
    UV source = ``uv0 * W.x + uv1 * W.y + screen * W.w`` from ``*UVWeights``
    (W.z is the PolarUV set ``((atan2(u - .5, v - .5) + pi) / 2pi, 2 * |uv - .5|)``;
    W.w is the ScreenUV set: aspect-corrected NDC, optionally scaled by the
    pivot's view depth under ``_ScreenUVUseDepth``; published as ``scr``);
    Disturb1 ``d = tex.r * (_Bi_Disturb + 1) - _Bi_Disturb`` scaled by the U/V
    intensities and gated per sample; red-as-alpha carriers; ``tinted = main *
    (_TintColor.rgb * _TintColorIntensity, _TintColor.a * _TintColorAlpha)``;
    ``res = tinted * mask``; ``res.rgb += blend.rgb * saturate((tinted.a *
    mask.a + blend.a) * _BlendTint.a) * _BlendTint.rgb``; then each height band
    (``_HEIGHT_COLOR_GRADIENT``, object-space Y): ``g = |smoothstep-band(y,
    down, top, smooth) - invert|``, ``res = lerp(res, color, g * (affectColor
    x3, affectAlpha))``; then ``_EMISSION`` adds ``_EmissionTex(uv0 * ST).rgb *
    _EmissionColor.rgb`` (no alpha); fresnel ``p = saturate(bias + N.V) ^
    power``, ``f = lerp(1 - p, p, flip)``, ``rgb = lerp(rgb, _FresnelColor.rgb,
    f * _FresnelColor.a)``, ``a *= lerp(1, f, _FresnelAffectOpacity)``, where
    ``_NORMAL_MAP`` perturbs N with ``_NormalMap`` (``x *= a``, xy scaled by
    ``_NormalScale``; published as ``nrm``); ``_ExpIntensity`` adds
    ``max(rgb - _ExpThreshold, 0) * _ExpIntensity``; ``A =
    saturate(res.a * _ProcedureAlpha)``; output premultiplied ``(rgb * A, A *
    saturate(1 - _BlendMode))`` so ``_BlendMode`` 1 is additive. Only the
    time-zero frame is published (UV scroll speeds are dropped) and vertex
    colour is taken as white: a static preview of a mesh effect, not its
    animated runtime state. ``depthOnly`` marks ``_ColorMask`` 0 materials that
    never draw colour. Recognised by the shader's property set.
    """
    required = ("_TintColorIntensity", "_UseMainTexAsAlpha", "_UseMaskTexAsAlpha", "_BlendMode")
    if not all(key in floats for key in required) or not isinstance(colors.get("_MainTexUVRotateMat"), dict):
        return None
    if "_EnableCharacterVFX" in floats:
        # CharacterNPR surfaces (iris, cloth) carry the same property names
        # but shade through the character lighting, not this fragment.
        return None
    rels = {ref.get("slot"): ref.get("rel") for ref in texture_refs or [] if ref.get("rel")}

    def num(key: str, default: float = 0.0) -> float:
        value = floats.get(key, default)
        return round(float(value), 4) if isinstance(value, (int, float)) else default

    def vec(key: str, default: tuple) -> list[float]:
        value = colors.get(key)
        if not isinstance(value, dict):
            return list(default)
        return [round(float(value.get(c, d)), 5) for c, d in zip("rgba", default)]

    def enabled(flag: str, keyword: str) -> bool:
        return num(flag) > 0 and (not keywords or keyword in keywords)

    polar_on = enabled("_UsePolarUV", "_USE_POLARUV")
    screen_on = enabled("_UseScreenUV", "_USE_SCREENUV")

    def sample(slot: str, prefix: str, suffix: str) -> dict:
        env = tex_envs.get(slot) if isinstance(tex_envs, dict) else None
        scale = (env or {}).get("m_Scale") or {}
        offset = (env or {}).get("m_Offset") or {}
        uv = {
            "rel": rels.get(slot) or "",
            "st": [round(float(scale.get("X", 1)), 5), round(float(scale.get("Y", 1)), 5),
                   round(float(offset.get("X", 0)), 5), round(float(offset.get("Y", 0)), 5)],
        }
        rot = vec(f"{prefix}UVRotateMat{suffix}", (1, 0, 0, 1))
        if rot != [1, 0, 0, 1]:
            uv["rot"] = rot
        weights = vec(f"{prefix}UVWeights{suffix}", (1, 0, 0, 0))
        # The polar and screen terms exist only under their feature switches
        # (VFXBaseV2 tests _UsePolarUV/_UseScreenUV; CharacterNPR_VFX has no polar set).
        if not polar_on:
            weights[2] = 0.0
        if not screen_on:
            weights[3] = 0.0
        if weights != [1, 0, 0, 0]:
            uv["w"] = weights
        return uv

    samples = {slot: sample(slot, prefix, suffix) for slot, prefix, suffix in _VFX2_SAMPLES}
    tint = vec("_TintColor", (1, 1, 1, 1))
    out: dict = {
        "mode": int(num("_BlendMode")),
        "tint": tint,
        "ti": num("_TintColorIntensity", 1.0),
        "ta": num("_TintColorAlpha", 1.0),
        "pa": num("_ProcedureAlpha", 1.0),
        "mainA": num("_UseMainTexAsAlpha"),
        "main": samples["_MainTex"],
    }
    if enabled("_UseMask", "_USE_MASK") and samples["_MaskTex"]["rel"]:
        out["mask"] = {**samples["_MaskTex"], "a": num("_UseMaskTexAsAlpha")}
    if enabled("_UseBlend", "_USE_BLEND") and samples["_BlendTex"]["rel"]:
        out["blend"] = {**samples["_BlendTex"], "a": num("_UseBlendTexAsAlpha"),
                        "tint": vec("_BlendTint", (1, 1, 1, 1))}
    if enabled("_UseDisturb", "_USE_DISTURB") and samples["_DisturbTex1"]["rel"]:
        out["dist"] = {**samples["_DisturbTex1"], "n": num("_DisturbTex1Normal"), "bi": num("_Bi_Disturb"),
                       "i": [num("_DisturbUIntensity1"), num("_DisturbVIntensity1")],
                       "use": [num("_MainTexUseDisturb"), num("_BlendTexUseDisturb"), num("_MaskTexUseDisturb")]}
    if num("_ExpIntensity") > 0 and "_BrightType" in floats:
        # Only VFXBaseV2 (which declares _BrightType) boosts over-threshold colour;
        # CharacterNPR_VFX declares _ExpIntensity but no fragment reads it.
        out["exp"] = [num("_ExpThreshold", 1.0), num("_ExpIntensity")]
    if enabled("_UseLighting", "_USE_LIGHTING"):
        # Retail _USE_LIGHTING multiplies the boosted, exposed colour by SH ambient plus
        # the shadowed sun and clustered lights, all on the normal bent toward world up
        # by _RotateNormalToWorldUp; alpha is untouched and _SubsurfaceIntensity unread.
        out["lit"] = num("_RotateNormalToWorldUp", 1.0)
    if enabled("_UseFresnel", "_USE_FRESNEL"):
        out["fres"] = vec("_FresnelColor", (1, 1, 1, 1)) + [
            num("_FresnelBias"), num("_FresnelPower", 1.0), num("_FresnelFlip"), num("_FresnelAffectOpacity", 1.0)]
        # _NORMAL_MAP only perturbs the fresnel normal (the plain variant never samples it).
        if enabled("_EnableNormalMap", "_NORMAL_MAP") and samples["_NormalMap"]["rel"]:
            out["nrm"] = {**samples["_NormalMap"], "s": num("_NormalScale", 1.0)}
    if enabled("_UseHeightColorGradient", "_HEIGHT_COLOR_GRADIENT"):
        # Two object-space height bands applied after the blend layer:
        # [down, top, smooth, affectColor, affectAlpha, invert, r, g, b, a].
        out["hg"] = [
            [num(f"_HeightColorGradientLocationDown{n}"), num(f"_HeightColorGradientLocationTop{n}"),
             num(f"_HeightColorGradientSmooth{n}", 0.3), num(f"_HeightColorGradientAffectColor{n}"),
             num(f"_HeightColorGradientAffectAlpha{n}"), num(f"_HeightColorGradientInvert{n}")]
            + vec(f"_HeightColorGradientColor{n}", (0, 0, 0, 0))
            for n in ("", "2")
        ]
    if enabled("_UseEmission", "_EMISSION") and rels.get("_EmissionTex"):
        env = tex_envs.get("_EmissionTex") if isinstance(tex_envs, dict) else None
        scale = (env or {}).get("m_Scale") or {}
        offset = (env or {}).get("m_Offset") or {}
        out["emis"] = {"rel": rels["_EmissionTex"],
                       "st": [round(float(scale.get("X", 1)), 5), round(float(scale.get("Y", 1)), 5),
                              round(float(offset.get("X", 0)), 5), round(float(offset.get("Y", 0)), 5)],
                       "color": vec("_EmissionColor", (1, 1, 1, 1))}
    stex = _vfx2_sample_tex_chain(floats, keywords, sample, num, vec)
    if stex:
        # _SAMPLE_TEXn variants replace the fixed mask/blend/disturb slots.
        out.pop("mask", None)
        out.pop("blend", None)
        out.pop("dist", None)
        out["stex"] = stex
    if any((s.get("w") or [0, 0, 0, 0])[3] for s in [*samples.values(), *(stex or {}).get("t", [])]):
        # UVWeights.w is the screen-UV weight (_USE_SCREENUV variants).
        out["scr"] = [num("_UsePosYAsScreenV"), num("_ScreenUVUseDepth", 1.0), num("_LocalPivortSpace")]
    if "_ColorMask" in floats and num("_ColorMask", 15) == 0:
        out["depthOnly"] = 1
    voff = _vfx2_vertex_offset(floats, colors, tex_envs, keywords, rels, num, enabled)
    if voff:
        out["voff"] = voff
    return out


def _vfx2_vertex_offset(floats: dict, colors: dict, tex_envs: dict, keywords: set, rels: dict,
                        num, enabled) -> dict | None:
    """VFXBaseV2 vertex stage: _USE_VERTOFFSET(+MASK) and _VertCameraOffset (retail DXBC).

    Every ForwardOnly vertex variant pushes the world position toward the camera by
    ``normalize(cam - p) * (min(_VertCameraOffset, max(0, |cam - p| - 1)) + 0.001)``.
    Under _USE_VERTOFFSET it also adds ``dir * k * t * w``: dir is the world normal
    (_OffsetSwitchDir 2), _OffsetDir.xyz as a world axis (1) or as an object axis (0);
    ``k = _OffsetDir.w * customY + _OffsetIntensity``; ``t = _OffsetTex.x * (1 +
    _Bi_Offset) - _Bi_Offset`` on ``lerp(uv0, uv1, _OffsetUVSet) * ST`` plus
    ``_OffsetSpeed`` (xy x time, zw x customY); ``w = lerp(1, vertex alpha,
    _UseVertexColorAlphaAsVertOffsetWeight)``. _USE_VERTOFFSETMASK scales the
    offset by ``lerp(1, _OffsetMaskTex.x, _OffsetMaskPower x 0.2)`` on the same uv
    through the mask's own ST and speed. The static preview publishes time 0,
    customY 0 and white vertex colour, so the speeds and _OffsetDir.w drop out.

    ``p`` = [on, biDirectional, dirMode, uvSet, intensity, maskPower x 0.2,
    cameraOffset]; ``dir`` = _OffsetDir.xyz; ``st``/``mst`` = [sx, sy, ox, oy].
    """
    def st(slot: str) -> list[float]:
        env = tex_envs.get(slot) if isinstance(tex_envs, dict) else None
        scale = (env or {}).get("m_Scale") or {}
        offset = (env or {}).get("m_Offset") or {}
        return [round(float(scale.get("X", 1)), 5), round(float(scale.get("Y", 1)), 5),
                round(float(offset.get("X", 0)), 5), round(float(offset.get("Y", 0)), 5)]

    cam = num("_VertCameraOffset")
    on = enabled("_UseVertexOffset", "_USE_VERTOFFSET") and num("_OffsetIntensity") != 0
    if not on and cam <= 0:
        return None
    out: dict = {"p": [1 if on else 0, num("_Bi_Offset"), num("_OffsetSwitchDir"), num("_OffsetUVSet"),
                       num("_OffsetIntensity") if on else 0, 0, max(cam, 0)]}
    if on:
        d = colors.get("_OffsetDir") if isinstance(colors.get("_OffsetDir"), dict) else {}
        out["dir"] = [round(float(d.get(c, 0)), 5) for c in "rgb"]
        out["st"] = st("_OffsetTex")
        if rels.get("_OffsetTex"):
            out["tex"] = rels["_OffsetTex"]
        if enabled("_UseVertexOffsetMask", "_USE_VERTOFFSETMASK") and rels.get("_OffsetMaskTex"):
            out["p"][5] = round(num("_OffsetMaskPower") * 0.2, 5)
            out["mask"] = rels["_OffsetMaskTex"]
            out["mst"] = st("_OffsetMaskTex")
    return out


def _vfx_ice(floats: dict, colors: dict, tex_envs: dict, keywords: set,
             texture_refs: list[dict] | None) -> dict | None:
    """Static inputs of the ``HGRP/Effect/VFXIce`` ForwardOnly fragment, or None.

    Read from the exported d3d11 fragment programs (``_USE_FRESNEL`` and
    ``_USE_DISSOLVE _USE_FRESNEL`` variants): main and ``_NREMap`` are sampled
    at ``uv * _TilingOffset.xy + zw`` (the material ``_MainTex`` scale is not
    used); the tangent normal is ``NRE.xy * 2 - 1`` (components under 0.012
    dropped) lerped from +Z by ``_NormalScale``; ``p = pow(saturate(
    _FresnelBias + N.V), _FresnelPower)``, ``f = lerp(1 - p, p, _FresnelFlip)``;
    ``rgb = lerp(main.rgb * _TintColor.rgb, _FresnelColor.rgb, f *
    _FresnelColor.a) + _EmmissiveColor.rgb * NRE.a`` clamped to [0, 1000];
    ``fa = lerp(1, f, _FresnelAffectOpacity)``; ``a = lerp(fa, saturate(
    _DissolveScheduleOffset + fa * src), _UseDissolve) * _TintColorAlpha``
    where ``src`` is ``_DissolveTex.r`` under ``_USE_DISSOLVE`` and main alpha
    otherwise. ``_TintColor.a`` is not read. The world-space ``_DissolveDir``
    term, the ``_UVSet`` world-UV mode and the ice-grow/parallax variants are
    not published: this is the time-zero object-space preview. Recognised by
    the shader's property set (``_UseIceGrow`` + ``_EmmissiveColor``).
    """
    if "_UseIceGrow" not in floats or not isinstance(colors.get("_EmmissiveColor"), dict):
        return None
    rels = {ref.get("slot"): ref.get("rel") for ref in texture_refs or [] if ref.get("rel")}

    def num(key: str, default: float = 0.0) -> float:
        value = floats.get(key, default)
        return round(float(value), 4) if isinstance(value, (int, float)) else default

    def vec(key: str, default: tuple) -> list[float]:
        value = colors.get(key)
        if not isinstance(value, dict):
            return list(default)
        return [round(float(value.get(c, d)), 5) for c, d in zip("rgba", default)]

    def env_st(slot: str) -> list[float]:
        env = (tex_envs.get(slot) if isinstance(tex_envs, dict) else None) or {}
        scale = env.get("m_Scale") or {}
        offset = env.get("m_Offset") or {}
        return [round(float(scale.get("X", 1)), 5), round(float(scale.get("Y", 1)), 5),
                round(float(offset.get("X", 0)), 5), round(float(offset.get("Y", 0)), 5)]

    st = vec("_TilingOffset", (1, 1, 0, 0))
    out: dict = {
        "main": {"rel": rels.get("_MainTex") or "", "st": st},
        "tint": vec("_TintColor", (1, 1, 1, 1)),
        "ta": num("_TintColorAlpha", 1.0),
        "em": vec("_EmmissiveColor", (0, 0, 0, 1))[:3],
        "ns": num("_NormalScale", 1.0),
    }
    if rels.get("_NREMap"):
        out["nre"] = {"rel": rels["_NREMap"], "st": st}
    if num("_UseDissolve") > 0:
        # Every variant lerps by _UseDissolve; only _USE_DISSOLVE swaps the
        # main alpha for the dissolve texture's red channel.
        dissolve: dict = {"off": num("_DissolveScheduleOffset")}
        if (not keywords or "_USE_DISSOLVE" in keywords) and rels.get("_DissolveTex"):
            dissolve.update(rel=rels["_DissolveTex"], st=env_st("_DissolveTex"))
        out["dis"] = dissolve
    if num("_UseFresnel") > 0 and (not keywords or "_USE_FRESNEL" in keywords):
        out["fres"] = vec("_FresnelColor", (1, 1, 1, 1)) + [
            num("_FresnelBias"), num("_FresnelPower", 1.0), num("_FresnelFlip"), num("_FresnelAffectOpacity")]
    return out


def _tri_channel_mask(keywords, floats, colors, texture_refs, texture_st) -> dict | None:
    """HGRP Lit ``_TRI_CHANNEL_MASK`` recolouring in its default (Off) texture mode.

    The retail pixel program samples ``_MaskMap`` at
    ``lerp(uv0, uv1, _MaskUVSet) * _MaskMap_ST``; with
    ``_UseMaskRUVSetAndTilingScale`` its R channel is resampled at
    ``lerp(uv0, uv1, _MaskRUVSet) * _MaskRTilingScale`` (no ST). Each channel
    weight is ``saturate((mask + _MaskXOffset) * (1 + _MaskXScale) - _MaskXScale / 2)``
    times ``_MaskAlbedoX.a``. Channels apply B, then G, then R, lerping the base
    albedo to ``_MaskAlbedoX.rgb``, the absolute roughness (``_RoughnessMin..Max``
    over MRO) to ``_MaskRoghnessX`` and metallic to ``_MaskMetallicX``.
    The Legacy and GWithNormal modes add per-channel textures and normals and
    are not published.
    """
    if "_TRI_CHANNEL_MASK" not in keywords or not floats.get("_EnableTriChannelMask", 1):
        return None
    if int(floats.get("_SwitchTriChannelTexture", 0)) != 0:
        return None
    uv_set = floats.get("_MaskUVSet", 0)
    r_override = bool(floats.get("_UseMaskRUVSetAndTilingScale", 0))
    r_uv = floats.get("_MaskRUVSet", 0)
    if uv_set not in (0, 1) or (r_override and r_uv not in (0, 1)):
        return None
    mask_rel = next((ref["rel"] for ref in texture_refs or []
                     if ref.get("slot") == "_MaskMap" and ref.get("rel")), None)
    if not mask_rel:
        return None
    defaults = {"R": (1, 0, 0, 1), "G": (0, 1, 0, 1), "B": (0, 0, 1, 1)}
    colours = []
    for ch in "RGB":
        col = colors.get(f"_MaskAlbedo{ch}") or {}
        colours.append([round(float(col.get(c, d)), 5) for c, d in zip("rgba", defaults[ch])])
    tri = {
        "textureRel": mask_rel,
        "st": texture_st("_MaskMap"),
        "scale": [round(float(floats.get(f"_Mask{ch}Scale", 0)), 4) for ch in "RGB"],
        "offset": [round(float(floats.get(f"_Mask{ch}Offset", 0)), 4) for ch in "RGB"],
        "colors": colours,
        "rough": [round(float(floats.get(f"_MaskRoghness{ch}", 0.25)), 4) for ch in "RGB"],
        "metal": [round(float(floats.get(f"_MaskMetallic{ch}", 0)), 4) for ch in "RGB"],
    }
    if uv_set == 1:
        tri["uv1"] = 1
    if r_override:
        tri["r"] = [int(r_uv), round(float(floats.get("_MaskRTilingScale", 1)), 4)]
    return tri


def _macro_normal(keywords, floats, colors, texture_refs) -> dict | None:
    """HGRP Lit ``_MACRO_NORMAL_MAP``: a mesh-wide normal + AO map on uv0.

    The retail pixel program samples ``_MacroNormalMap`` at raw uv0 (no ST)
    and reorients it under the tiled NRO normal (``base + (0,0,1)`` against
    ``(-xy * _MacroNormalMapScale, z)``); occlusion is multiplied by
    ``lerp(1, macro.w, _MacroNormalMapAOStrength)``. Both terms are scaled by
    a view-depth fade when ``_UseMacroNormalMapFallOff`` is on; that fade is
    zero below ``_MacroNormalMapFallOffDstParam.x`` metres, so a close-up
    preview has no macro contribution and those materials are not published.
    """
    if "_MACRO_NORMAL_MAP" not in keywords:
        return None
    if floats.get("_UseMacroNormalMapFallOff"):
        fall = colors.get("_MacroNormalMapFallOffDstParam") or {}
        if float(fall.get("r", 0)) > 0:
            return None
    rel = next((ref["rel"] for ref in texture_refs or []
                if ref.get("slot") == "_MacroNormalMap" and ref.get("rel")), None)
    if not rel:
        return None
    return {
        "textureRel": rel,
        "scale": round(float(floats.get("_MacroNormalMapScale", 1)), 4),
        "ao": round(float(floats.get("_MacroNormalMapAOStrength", 0)), 4),
    }


def _fake_volume(keywords, floats, colors, texture_refs) -> dict | None:
    """HGRP Lit ``_FAKE_VOLUME`` with the cone-step crack layer (``_FAKE_CRACK_CSM``).

    Decoded from the retail HGBuffer pixel programs. The view ray is refracted
    through the normal-mapped surface (``eta = _FakeVolumeIoR``) and taken into
    the tangent frame as ``t`` (world ``(x, z, y)`` and world XZ coordinates for
    UV set 2). The crack layer starts at ``(uv + _FakeCrackDepth * t.xy / |t.z|)
    * _FakeCrackLayerTiling`` and cone-step marches ``min(5, trunc(steps))``
    times over ``_FakeVolumeMask`` (x height, y cone ratio) along
    ``normalize(t.x, t.y, -t.z / _FakeCrackHeightScale)``; ``crack = mask.x``
    at the hit. With ``_FAKE_REFRACTION`` a linear parallax search over
    ``mask.z`` (``_FakeRefraction*``) gives ``h`` and
    ``refr = lerp(ScatterAlbedo, RefractionTint * h, exp(-Extinction * Depth *
    (1 - h) / |t.z|))``, blended under the crack by ``1 - crack``. The albedo
    target is ``albedo * (vol * (1 - a) * saturate(N.V) ^ _FakeVolumeFresnelStrength
    + _FakeVolumeBaseColor.rgb * _FakeVolumeBaseColor.a + a)``, ``a`` being the
    base (or NRO by ``_AlphaMaskChannel``) alpha times ``_BaseColor.a``.

    The dust variant (``_FAKE_DUST_LAYER`` + ``_FAKE_REFRACTION`` without
    ``_FAKE_CRACK_CSM``, the only dust combination shipped) finds the crack
    with the same linear parallax search over ``mask.x`` (``_FakeCrack*``)
    instead of cone steps (``csm`` false), samples
    ``dust = mask.w`` at ``(uv + _FakeDustDepth * t.xy / |t.z|) *
    _FakeDustLayerTiling`` (plus ``_FakeDustFlowSpeed * time``, zero on every
    shipped material) and composes ``vol = crackTint * crack + (1 - crack) *
    (dustTint * dust + (1 - dust) * refr)``.
    """
    kw = set(keywords)
    if not {"_FAKE_VOLUME", "_FAKE_CRACK_LAYER"} <= kw:
        return None
    csm = "_FAKE_CRACK_CSM" in kw
    dust = "_FAKE_DUST_LAYER" in kw
    if csm == dust or (dust and "_FAKE_REFRACTION" not in kw):
        return None
    rel = next((ref["rel"] for ref in texture_refs or []
                if ref.get("slot") == "_FakeVolumeMask" and ref.get("rel")), None)
    if not rel:
        return None

    def num(prop, default):
        return round(float(floats.get(prop, default)), 4)

    def col(prop, default=1.0):
        value = colors.get(prop) or {}
        return [round(float(value.get(c, default)), 4) for c in "rgba"]

    base = colors.get("_BaseColor") or {}
    out = {
        "mask": rel,
        "p": [num("_FakeVolumeIoR", 0.5), num("_FakeVolumeFresnelStrength", 1), num("_AlphaMaskChannel", 0),
              round(float(base.get("a", 1)), 4)],
        "crack": [num("_FakeCrackHeightScale", 0.1), num("_FakeCrackDepth", 0), num("_FakeCrackMarchSteps", 1),
                  num("_FakeCrackLayerTiling", 1), num("_FakeCrackUVSet", 0)],
        "crackTint": col("_FakeCrackTint"),
        "base": col("_FakeVolumeBaseColor", 0.0),
    }
    if "_FAKE_REFRACTION" in keywords:
        out["refr"] = [num("_FakeRefractionHeightScale", 0.1), num("_FakeRefractionDepth", 0),
                       num("_FakeRefractionMarchSteps", 1), num("_FakeRefractionLayerTiling", 1),
                       num("_FakeRefractionUVSet", 0)]
        out["refrTint"] = col("_FakeRefractionTint")
        out["scatterAlbedo"] = col("_FakeVolumeScatterAlbedo")
        out["extinction"] = col("_FakeVolumeScatterExtinction", 0.0)
    if dust:
        out["csm"] = False
        out["dust"] = [num("_FakeDustDepth", 0), num("_FakeDustLayerTiling", 1), num("_FakeDustUVSet", 0)]
        out["dustTint"] = col("_FakeDustTint")
    return out


def _interior_parallax(keywords, floats, colors, texture_refs) -> dict | None:
    """HGRP Lit ``_INTERIOR_PARALLAX`` with ``InteriorParallaxMode`` 1.

    The retail HGBuffer pixel program refracts the view ray through the
    normal-mapped surface (``eta = _InteriorMappingIoR``), takes it into the
    tangent frame as ``t``, samples ``_InteriorParallaxMap`` at
    ``uv * _InteriorMappingTillingScale - t.xy / (t.z + 0.42) * _InteriorRoomDepth``
    (uv0 or uv1 by ``_InteriorUVSet``, LOD ``_InteriorTextureRoughness * 10``),
    fogs it with ``lerp(room.rgb, _InteriorDepthColor.rgb, (1 - room.a) *
    saturate(5 * _InteriorDepthColor.a * depth))`` and writes the albedo target
    as ``lerp(albedo * room, albedo, alpha)``; alpha is base or NRO alpha by
    ``_AlphaMaskChannel`` times ``_BaseColor.a``. The cube-map mode 0 is not
    published.
    """
    if "_INTERIOR_PARALLAX" not in keywords or float(floats.get("InteriorParallaxMode", 0)) != 1:
        return None
    rel = next((ref["rel"] for ref in texture_refs or []
                if ref.get("slot") == "_InteriorParallaxMap" and ref.get("rel")), None)
    uv_set = int(float(floats.get("_InteriorUVSet", 0)))
    if not rel or uv_set not in (0, 1):
        return None
    base = colors.get("_BaseColor") or {}
    depth = colors.get("_InteriorDepthColor") or {}
    return {
        "map": rel,
        "p": [round(float(floats.get(prop, default)), 4) for prop, default in (
            ("_InteriorMappingIoR", 1), ("_InteriorUVSet", 0), ("_AlphaMaskChannel", 0),
        )] + [round(float(base.get("a", 1)), 4)] + [round(float(floats.get(prop, default)), 4) for prop, default in (
            ("_InteriorMappingTillingScale", 1), ("_InteriorRoomDepth", 0.5), ("_InteriorTextureRoughness", 0),
        )],
        "depthColor": [round(float(depth.get(c, 1)), 4) for c in "rgba"],
    }


def _material_blend(
    material_payload: dict, texture_refs: list[dict] | None = None, shader_role: str | None = None,
    shader_name: str | None = None,
) -> dict | None:
    """Preview appearance, including opaque tint and enabled avatar/emission.

    ``q`` render queue, ``src``/``dst`` Unity ``BlendMode`` enum values
    (1 One, 5 SrcAlpha, 10 OneMinusSrcAlpha...; ``dst`` 1 is additive, the
    usual light effect), ``zw`` depth write, ``clip`` alpha-test threshold,
    ``cull`` Unity ``CullMode`` and ``tint`` the base/effect colour as RGBA.
    ``avatar`` holds the three CharacterNPR customization colours; its base
    map is a channel mask, not an RGB albedo. ``emission`` is an enabled colour
    times brightness, with an optional resolved emission map. These are static
    preview inputs, not a reproduction of the game's lighting or bloom.
    ``pass`` (from `scripts.game_data.shader_passes`) marks shaders with no
    colour pass in the camera view: ``depth``, ``distortion``, ``decal`` or
    ``volume``. The viewer does not draw such materials.
    """
    saved = material_payload.get("m_SavedProperties") or {}
    floats = saved.get("m_Floats") or {}
    colors = saved.get("m_Colors") or {}
    if not isinstance(floats, dict) or not isinstance(colors, dict):
        return None
    queue = material_payload.get("m_CustomRenderQueue")
    queue = queue if isinstance(queue, int) and queue >= 0 else None
    # Some opaque HGRP materials retain transparent surface and blend values.
    # Prefer a matching geometry queue, RenderType and enabled depth write
    # together. Alpha-tested survivors also need to occlude later draws.
    tags = material_payload.get("m_StringTagMap") or {}
    zwrite = floats.get("_ZWrite", floats.get("_Zwrite", 0))
    opaque_pass = (
        queue is not None and queue <= 2500
        and isinstance(tags, dict) and tags.get("RenderType") in ("Opaque", "TransparentCutout")
        and zwrite == 1 and not floats.get("_DisableZWrite")
    )
    transparent = (queue or 0) > 2500 or (
        not opaque_pass and floats.get("_SurfaceType", floats.get("_Surface")) == 1.0
    )
    keywords = set(material_payload.get("m_ValidKeywords") or [])
    keywords.update(str(material_payload.get("m_ShaderKeywords") or "").split())
    # Opaque character hair also uses queue 2450. Its saved threshold is
    # inactive when the switches are off and no cutout variant is selected.
    alpha_flags = (floats.get("_AlphaClip"), floats.get("_AlphaTest"), floats.get("_EnableAlphaTest"))
    cutout = "_ALPHATEST_ON" in keywords or (
        isinstance(tags, dict) and tags.get("RenderType") == "TransparentCutout"
    )
    clip = None
    if 1.0 in alpha_flags:
        clip = floats.get("_AlphaClipThreshold", floats.get("_Cutoff", 0.5))
    elif queue is not None and 2450 <= queue < 2500 and (cutout or 0.0 not in alpha_flags):
        clip = floats.get("_Cutoff", floats.get("_AlphaClipThreshold", 0.5))
    blend: dict = {"q": queue}
    if clip is not None:
        blend["clip"] = round(float(clip), 4)
    if "_TWO_BASEMAP" in keywords and float(floats.get("_AlphaMaskChannel", 0) or 0) > 0.5:
        # HGRP Lit / LitEffect / LitTransparent _TWO_BASEMAP variants read
        # coverage as lerp(base.a, NRO.a, _AlphaMaskChannel) * _BaseColor.a
        # (DepthOnly clip, ForwardLit alpha); NRO is the _NormalMap slot.
        blend["alphaNro"] = 1
    if transparent:
        blend["src"] = int(floats.get("_SrcBlend", 5))
        blend["dst"] = int(floats.get("_DstBlend", 10))
        blend["zw"] = int(zwrite)
    tint = colors.get("_TintColor") or colors.get("_BaseColor") or colors.get("_Color")
    if isinstance(tint, dict):
        rgba = [round(float(tint.get(c, 1.0)), 4) for c in "rgba"]
        if transparent or rgba != [1.0, 1.0, 1.0, 1.0]:
            blend["tint"] = rgba

    vfx2 = _vfx_base_v2(floats, colors, saved.get("m_TexEnvs") or {}, keywords, texture_refs)
    if vfx2 is None and shader_role == "decal" and (shader_name or "").startswith("HGRP_Effect_VFXDecal"):
        vfx2 = _vfx_decal(floats, colors, saved.get("m_TexEnvs") or {}, keywords, texture_refs)
    if vfx2 is not None:
        blend["vfx2"] = vfx2
    ice = _vfx_ice(floats, colors, saved.get("m_TexEnvs") or {}, keywords, texture_refs)
    if ice is not None:
        blend["ice"] = ice
    parallax = _lit_parallax(floats, colors, saved.get("m_TexEnvs") or {}, keywords, texture_refs)
    if parallax is not None and shader_name == "HGRP_Lit":
        # HGRP_Lit reads the mask as lerp(lerp(A0, A1, saturate(ch)), A2,
        # saturate(ch - 1)): with _TWO_BASEMAP A0..A2 are base alpha and
        # _NormalMap B/A (MRO packed there), otherwise base alpha, base alpha
        # and _MROMap A. Map that onto the viewer's LitEffect channel switch.
        channel = parallax["p"][5]
        if "_TWO_BASEMAP" in keywords:
            parallax["p"][5] = 0.0 if channel < 0.5 else 1.0 if channel < 1.5 else 2.0
        else:
            parallax["p"][5] = 0.0 if channel < 1.5 else 3.0
    if parallax is not None:
        blend["parallax"] = parallax
    proxy = _character_proxy_lod(floats, colors)
    if proxy is not None:
        blend["proxy"] = proxy
    if shader_name in ("HGRP_CharacterNPR", "HGRP_CharacterNPR_Skin"):
        puppet = _character_puppet(keywords, floats, colors, saved.get("m_TexEnvs") or {}, texture_refs)
        if puppet is not None:
            blend["puppet"] = puppet
    if shader_name in ("HGRP_CharacterNPR", "HGRP_CharacterNPR_Hair", "HGRP_CharacterNPR_Skin"):
        fresnel = _stylized_fresnel(keywords, floats, colors, saved.get("m_TexEnvs") or {}, texture_refs)
        if fresnel is not None:
            blend["stylized"] = fresnel
    if shader_name in ("HGRP_CharacterNPR", "HGRP_CharacterNPR_Hair", "HGRP_CharacterNPR_Skin"):
        special = _character_vfx_special(keywords, floats, colors, saved.get("m_TexEnvs") or {}, texture_refs)
        if special is not None:
            blend["vfxSpecial"] = special
    if shader_name == "HGRP_CharacterNPR":
        cpx = _character_parallax(keywords, floats, colors, saved.get("m_TexEnvs") or {}, texture_refs)
        if cpx is not None:
            blend["characterParallax"] = cpx
    if shader_name == "HGRP_CharacterNPR":
        coat = _character_clearcoat(keywords, floats, colors, texture_refs)
        if coat is not None:
            blend["clearcoat"] = coat
        silk = _character_silk(keywords, floats, colors, texture_refs)
        if silk is not None:
            blend["silk"] = silk
        fur = _character_fur(keywords, floats, colors, saved.get("m_TexEnvs") or {}, texture_refs)
        if fur is not None:
            blend["fur"] = fur
        uv2 = _character_uv2_color(keywords, floats, colors, texture_refs)
        if uv2 is not None:
            blend["uv2Color"] = uv2
    if shader_name in ("HGRP_CharacterNPR", "HGRP_CharacterNPR_Hair"):
        matcap = _character_matcap_env(keywords, floats, colors, texture_refs)
        if matcap is not None:
            blend["matcapEnv"] = matcap
    # HGRP_Foliage_TreeFoliageCardMeshLod _CROSS_CARD_VIEW_CULLING (DepthOnly
    # prepass; HGBuffer then draws depth-equal): the alpha threshold rises to
    # 1.01 as a card turns edge-on, lerp(1.01, _Cutoff, smoothstep(f - 1, 1 - f,
    # |camera forward . N| - _CrossCardViewCullingThreshold)), f = FadeValue.
    if (
        shader_name == "HGRP_Foliage_TreeFoliageCardMeshLod"
        and "_CROSS_CARD_VIEW_CULLING" in keywords and "clip" in blend
    ):
        blend["crossCard"] = [
            round(float(floats.get("_CrossCardViewCullingThreshold", 0.1)), 4),
            round(float(floats.get("_CrossCardViewCullingFadeValue", 0.8)), 4),
        ]
    # HGRP Lit _FAKEGLINT: procedural hashed sparkles added to the albedo
    # target, o4 += _GlintColor.rgb * _GlintColor.a * glint (cbuffer slots
    # 36.xyz strength/scale/threshold, 37.yzw fade/uv channel/layer blend,
    # 38.x inverse, 39 colour in the decoded HGBuffer pass).
    if shader_name == "HGRP_Lit" and "_FAKEGLINT" in keywords:
        gc = colors.get("_GlintColor") or {}
        blend["glint"] = {
            "p": [round(float(floats.get(prop, default)), 4) for prop, default in (
                ("_GlintStrength", 1), ("_GlintScale", 6), ("_GlintThreshold", 0.98), ("_GlintFadeDistance", 5),
                ("_GlintUVChannel", 0), ("_GlintApplyLayerBlend", 0), ("_GlintApplyLayerBlendInverse", 0),
            )],
            "color": [round(float(gc.get(c, 1)), 4) for c in "rgba"],
        }
    if shader_name == "HGRP_Lit":
        fake_volume = _fake_volume(keywords, floats, colors, texture_refs)
        if fake_volume is not None:
            blend["fakeVolume"] = fake_volume
    # HGRP Lit/LitTransparent/LitFactoryBuilding _MATCAP: the emission target
    # adds _MatcapMap at view-space N.xy * 0.5 + 0.5 times _MatcapMapStrength
    # (Lit also scales by a global exposure term when _MatCapIgnorePostExposure).
    if shader_name in ("HGRP_Lit", "HGRP_LitTransparent", "HGRP_Factory_LitFactoryBuilding") and "_MATCAP" in keywords:
        rel = next((ref["rel"] for ref in texture_refs or []
                    if ref.get("slot") == "_MatcapMap" and ref.get("rel")), None)
        strength = float(floats.get("_MatcapMapStrength", 0.2))
        if rel and strength > 0:
            blend["litMatcap"] = {"tex": rel, "s": round(strength, 4)}
    if shader_name in ("HGRP_Erosion", "HGRP_ErosionDynamic"):
        erosion =(_erosion if shader_name == "HGRP_Erosion" else _erosion_dynamic)(floats, colors, texture_refs)
        if erosion is not None:
            blend["erosion"] = erosion

    # HGRP character overlay shadow (hair/eye/eye-white/cloth shadow decals),
    # recognised by ``_ShadowOverIris`` + ``_UseGrayAsAlpha``. Its colour pass
    # is ``Blend Zero SrcColor`` (multiply), ZWrite Off, ZTest LEqual, with
    # rgb = lerp(tex.rgb, 1, gray), a = lerp(tex.a, tex.r, gray) and
    # out = 1 + a * _BaseColor.a^2 * (rgb * _BaseColor.rgb - 1). The stencil
    # ref ``over`` (ReadMask 20) selects skin/cloth/hair (4) or eye pixels
    # (20); ``hair`` 1 drops it on hair pixels (no DISABLE_DRAW_UNDER_HAIR).
    # Only HGRP_CharacterNPR_OverlayShadow has that pass: opaque CharacterNPR
    # materials can keep the two floats as stale saved properties.
    if (
        shader_name in (None, "HGRP_CharacterNPR_OverlayShadow")
        and "_ShadowOverIris" in floats and "_UseGrayAsAlpha" in floats
    ):
        blend["q"] = queue if queue is not None and queue > 2500 else 2900
        blend.update(src=0, dst=3, zw=0)
        blend["tint"] = [round(float((colors.get("_BaseColor") or {}).get(c, 1.0)), 4) for c in "rgba"]
        blend["overlay"] = {
            "gray": round(float(floats.get("_UseGrayAsAlpha", 1.0)), 4),
            "over": int(floats.get("_ShadowOverIris", 4)),
            "hair": 0 if float(floats.get("_DisableDrawUnderHair", 0)) > 0.5
            or "DISABLE_DRAW_UNDER_HAIR" in keywords else 1,
        }

    avatar_colors = [colors.get(slot) for slot in (
        "_CustomizeBaseColor", "_CustomizeBaseTintColor", "_CustomizeAddTintColor",
    )]
    if "_CUSTOMIZE_AVATAR" in keywords and all(isinstance(color, dict) for color in avatar_colors):
        blend["avatar"] = [[round(float(color.get(c, 1.0)), 4) for c in "rgb"] for color in avatar_colors]
    # HGRP/CharacterNPR ForwardLit ``_CHARACTER_FUR_DYE`` fragment (DXBC):
    # colour = lerp(A, screen(A, dye), _FurDyeIntensity), with A = base map x
    # ``_BaseColor`` and dye = ``_FurDyeMap`` at UV0 x its own ST. Published
    # only when ``_BaseColor`` is black (A = 0, colour = dye x intensity),
    # the one case the viewer reproduces exactly.
    base_color = colors.get("_BaseColor") or {}
    if ("_CHARACTER_FUR_DYE" in keywords and float(floats.get("_FurDyeEnable", 0)) > 0.5
            and all(float(base_color.get(c, 1.0)) == 0.0 for c in "rgb")):
        blend["furDye"] = round(min(max(float(floats.get("_FurDyeIntensity", 1.0)), 0.0), 1.0), 4)

    emission_color = colors.get("_EmissionColor")
    if "_EMISSION" in keywords and isinstance(emission_color, dict):
        brightness = float(floats.get("_EmissionBrightness", 1.0))
        rgb = [round(float(emission_color.get(c, 0.0)) * brightness, 4) for c in "rgb"]
        emission_map = (saved.get("m_TexEnvs") or {}).get("_EmissionMap") or {}
        texture = emission_map.get("m_Texture") or {}
        has_map = not texture.get("IsNull", False) and bool(
            texture.get("Name") or _normalize_path_id_hex(texture.get("m_PathID", texture.get("PathID")))
        )
        resolved_map = next((ref.get("rel") for ref in texture_refs or [] if ref.get("slot") == "_EmissionMap"), None)
        # An unavailable authored map must not become a solid emission colour.
        if any(rgb) and (not has_map or resolved_map or texture_refs is None):
            blend["emission"] = {"color": rgb}
            if resolved_map:
                blend["emission"]["textureRel"] = resolved_map
    elif "_EMISSIVE_NOMAP" in keywords and not keywords.intersection({"_EMISSIVE_MAP", "_EMISSIVE_MASK",
                                                                      "_EMISSIVE_ANIM_SWEEP", "_EMISSIVE_ANIM"}):
        # Static, untextured emission. The optional rim uses the same
        # view-angle approximation as the no-map foliage Fresnel term.
        base = colors.get("_EmissiveColor") or {}
        rim = colors.get("_EmissiveFresnelColor") or {}
        rgb = [round(float(base.get(c, 0)), 4) for c in "rgb"]
        rim_rgb = [round(float(rim.get(c, 0)), 4) for c in "rgb"]
        use_rim = (floats.get("_EmissiveNoMapUseFresnel") == 1 and any(rim_rgb)
                   and not floats.get("_EmissiveFresnelVertexG"))
        if floats.get("_EnableEmissiveMap") == 1 and (any(rgb) or use_rim):
            em_entry = {"color": rgb, "hgrp": 1, "noMap": 1,
                        "albedoAffect": round(float(floats.get("_AlbedoAffectEmissive", 1)), 4)}
            if use_rim:
                em_entry["rim"] = rim_rgb
                em_entry["fresnel"] = [round(float(floats.get(k, d)), 4) for k, d in (
                    ("_EmissiveFresnelBias", 0), ("_EmissiveFresnelPower", 1),
                    ("_EmissiveFresnelUseVertexNormal", 0))]
            blend["emission"] = em_entry
    elif ("_EMISSIVE_MAP" in keywords or "_EMISSIVE_MASK" in keywords) and isinstance(colors.get("_EmissiveColor"), dict):
        def emissive_rgb(suffix: str = "", scale: float = 1.0) -> list[float]:
            # Each channel has its own resting intensity outside the sweep.
            color = colors.get("_EmissiveColor" + suffix) or {}
            if "_EMISSIVE_ANIM_SWEEP" in keywords:
                scale *= 1.0 - min(max(float(color.get("a", 0.0)), 0.0), 1.0)
            return [round(float(color.get(c, 0.0)) * scale, 4) for c in "rgb"]

        rgb = emissive_rgb()
        if "_EMISSIVE_MAP" in keywords:
            em_map = (saved.get("m_TexEnvs") or {}).get("_EmissiveMap") or {}
            texture = em_map.get("m_Texture") or {}
            has_map = not texture.get("IsNull", False) and bool(
                texture.get("Name") or _normalize_path_id_hex(texture.get("m_PathID", texture.get("PathID")))
            )
            resolved_map = next((ref.get("rel") for ref in texture_refs or [] if ref.get("slot") == "_EmissiveMap"), None)
            em_type = float(floats.get("_EmissiveType", 0.0))
            channels = [emissive_rgb(ch, em_type) for ch in "GBA"] if em_type else []
            has_channels = any(any(channel) for channel in channels)
            if (any(rgb) or has_channels) and has_map and (resolved_map or texture_refs is None):
                em_entry: dict = {"color": rgb, "hgrp": 1}
                if has_channels:
                    em_entry["channels"] = channels
                if resolved_map:
                    em_entry["textureRel"] = resolved_map
                affect = float(floats.get("_AlbedoAffectEmissive", 1.0))
                if abs(affect - 1.0) > 1e-4:
                    em_entry["albedoAffect"] = round(affect, 4)
                blend["emission"] = em_entry
        else:
            mask_ch = int(floats.get("_EmissiveMaskChannel", 0) or 0)
            if any(rgb) and mask_ch > 0:
                em_entry = {"color": rgb, "hgrp": 1, "maskCh": mask_ch}
                affect = float(floats.get("_AlbedoAffectEmissive", 1.0))
                if abs(affect - 1.0) > 1e-4:
                    em_entry["albedoAffect"] = round(affect, 4)
                blend["emission"] = em_entry

    tex_envs = saved.get("m_TexEnvs") or {}
    if "_DIFF_RAMP_ON" in keywords and floats.get("_UseDiffRampMap", 1) > 0.5:
        blend["npr"] = _character_appearance(keywords, saved, material_payload.get("m_DisabledShaderPasses") or [])
        if shader_name == "HGRP_CharacterNPR_Hair":
            # The retail Hair ForwardLit reads _MetallicGlossMap R as the strand
            # tangent blend toward the authored tangent, never as metal; its lit
            # albedo is base * 0.96 whatever the Metal channel holds.
            blend["npr"]["hair"] = True
    has_pbr_tex = any(
        slot in tex_envs
        for slot in ("_MROMap", "_MetallicGlossMap", "_DiffRampMap", "_NormalMap", "_BumpMap", "_BaseColorMap")
    ) or any(
        (ref.get("slot") in {"_MROMap", "_MetallicGlossMap", "_DiffRampMap", "_NormalMap", "_BumpMap", "_BaseColorMap"})
        for ref in (texture_refs or [])
    )
    if has_pbr_tex:
        pbr: dict = {}
        for key, prop, default in (
            ("m", "_Metallic", None),
            ("s", "_Smoothness", None),
            ("r0", "_RoughnessMin", 0.0),
            ("r1", "_RoughnessMax", 1.0),
            ("ao", "_OcclusionStrength", 1.0),
            ("br", "_BaseColorBrighterScale", 1.0),
            ("tc", "_BaseColorTintCover", 0.0),
        ):
            if prop in floats:
                val = round(float(floats[prop]), 4)
                if default is None or abs(val - default) > 1e-4:
                    pbr[key] = val
        ns_raw = floats.get("_NormalScale", floats.get("_BumpScale"))
        if ns_raw is not None:
            ns = round(float(ns_raw), 4)
            if abs(ns - 1.0) > 1e-4:
                pbr["ns"] = ns
        if shader_name in _CHARACTER_NPR_LIT_SHADERS:
            # Retail reads _MetallicGlossMap raw (R metal, G specular scale,
            # B occlusion, A smoothness) only under _METALLICSPECGLOSSMAP;
            # otherwise _Metallic, _Specular and _Smoothness apply.
            pbr["mg"] = int("_METALLICSPECGLOSSMAP" in keywords
                            and float(floats.get("_UseMetallicGlossMap", 1)) > 0.5)
            if "_Specular" in floats:
                pbr["sp"] = round(float(floats["_Specular"]), 4)
        if "_BaseTextureMapCount" in floats:
            pbr["cnt"] = int(floats["_BaseTextureMapCount"])
        elif "_TWO_BASEMAP" in keywords:
            pbr["cnt"] = 2
        # Lit samples MRO with the normal transform. UV selectors come from
        # the material, not the FBX layer's texture semantic.
        if "_BaseColorMap" in tex_envs and not any(
            ref.get("slot") == "_BaseMap" and ref.get("rel") for ref in texture_refs or []
        ):
            def texture_st(slot: str) -> list[float]:
                env = tex_envs.get(slot) or {}
                scale = env.get("m_Scale") or {}
                offset = env.get("m_Offset") or {}
                return [round(float(pair.get(axis, default)), 6)
                        for pair, default in ((scale, 1.0), (offset, 0.0)) for axis in "XY"]

            uv_sets = [0, 0, 0]
            for channel, key, slot, uv_set in (
                (0, "baseSt", "_BaseColorMap", "_BaseUVSet"),
                (1, "normalSt", "_NormalMap", "_BasePbrMapUVSet"),
                (2, "emissionSt", "_EmissiveMap", "_EmissiveUVSet"),
            ):
                if slot not in tex_envs or floats.get(uv_set, 0) not in (0, 1):
                    continue
                if key == "emissionSt" and not blend.get("emission", {}).get("textureRel"):
                    continue
                st = texture_st(slot)
                uv_sets[channel] = int(floats.get(uv_set, 0))
                if st != [1, 1, 0, 0]:
                    pbr[key] = st
            if any(uv_sets):
                pbr["uvSets"] = uv_sets

            scatter = colors.get("_SubsurfaceColor")
            if ("_SUBSURFACE" in keywords and floats.get("_EnableSubsurface") == 1
                    and not floats.get("_UseSubsurfaceProfile") and isinstance(scatter, dict)):
                indirect = float(floats.get("_SubsurfaceIndirect", 0))
                if indirect > 0:
                    pbr["scatter"] = [round(float(scatter.get(c, 0)) * indirect, 5) for c in "rgb"]

            if "_DETAIL_MAP" in keywords and floats.get("_DetailUVSet", 0) in (0, 1):
                detail_rel = next((ref["rel"] for ref in texture_refs or []
                                   if ref.get("slot") == "_DetailMap" and ref.get("rel")), None)
                if detail_rel:
                    detail = {
                        "textureRel": detail_rel,
                        "st": texture_st("_DetailMap"),
                        "params": [round(float(floats.get(prop, default)), 4) for prop, default in (
                            ("_DetailMode", 1), ("_DetailMaskMode", 0),
                            ("_DetailNormalIntensity", 1), ("_DetailPBRIntensity", 0),
                        )],
                    }
                    if floats.get("_DetailUVSet") == 1:
                        detail["uv1"] = 1
                    if detail["params"][0] < 1:
                        overlay = colors.get("_DetailOverlayColor") or {}
                        detail["overlay"] = [round(float(overlay.get(c, 0)), 4) for c in "rgba"]
                        detail["brightness"] = round(float(floats.get("_DetailBaseColorBrighterScale", 1)), 4)
                    blend["detail"] = detail

            tri = _tri_channel_mask(keywords, floats, colors, texture_refs, texture_st)
            if tri:
                blend["tri"] = tri
            macro = _macro_normal(keywords, floats, colors, texture_refs)
            if macro:
                blend["macro"] = macro
            interior = _interior_parallax(keywords, floats, colors, texture_refs)
            if interior:
                blend["interior"] = interior
        if pbr:
            blend["pbr"] = pbr

    if "_PARALLAX_MAP" not in keywords:
        l_src = -1
        if "_LAYERBLEND_TOP" in keywords:
            l_src = 0
        elif (
            "_LAYERBLEND_MASK" in keywords
            and "_LAYERBLEND_NOISEBLEND" not in keywords
            and "_LAYERBLEND_MASK_PARALLAX_PBR" not in keywords
        ):
            mtype = float(floats.get("_LayerBlendMaskType", 0.0) or 0.0)
            if mtype < 0.5:
                m_env = (tex_envs.get("_LayerBlendMaskMap") or {}).get("m_Texture") or {}
                has_m = not m_env.get("IsNull", False) and bool(
                    m_env.get("Name") or _normalize_path_id_hex(m_env.get("m_PathID", m_env.get("PathID")))
                )
                l_src = 1 if has_m else 5
            else:
                l_src = min(max(int(round(mtype)), 1), 4) + 1
        if l_src >= 0:
            l_base_rel = next((ref.get("rel") for ref in texture_refs or [] if ref.get("slot") == "_Layer1BaseMap"), None)
            l_bump_rel = next((ref.get("rel") for ref in texture_refs or [] if ref.get("slot") == "_Layer1BumpMap"), None)
            l_mask_rel = next((ref.get("rel") for ref in texture_refs or [] if ref.get("slot") == "_LayerBlendMaskMap"), None)
            if (l_base_rel and l_bump_rel and (l_src != 1 or l_mask_rel)) or (
                texture_refs is None and "_Layer1BaseMap" in tex_envs and "_Layer1BumpMap" in tex_envs
            ):
                lt = colors.get("_Layer1TintColor") if isinstance(colors.get("_Layer1TintColor"), dict) else {}
                lbr = float(floats.get("_Layer1ColorBrighterScale", 1.0) or 1.0)
                loff = colors.get("_Layer1Offset") if isinstance(colors.get("_Layer1Offset"), dict) else {}
                til = float(floats.get("_Layer1Tilling", 1.0) or 1.0)
                ht_on = float(floats.get("_LayerBlendHeight", 0.0) or 0.0) != 0.0
                lay_entry: dict = {
                    "src": l_src,
                    "st": [
                        round(til, 4),
                        round(til, 4),
                        round(float(loff.get("r", 0.0)), 4),
                        round(float(loff.get("g", 0.0)), 4),
                    ],
                    "top": [
                        round(float(floats.get("_TopBlendWithBumpMap", 0.0) or 0.0), 4),
                        round(float(floats.get("_TopBlendThreshold", 0.5) if "_TopBlendThreshold" in floats else 0.5), 4),
                        round(max(float(floats.get("_TopBlendSmoothness", 0.5) if "_TopBlendSmoothness" in floats else 0.5), 1e-4), 4),
                    ],
                    "ht": round(float(floats.get("_LayerBlendHeightTransition", 1.0) if "_LayerBlendHeightTransition" in floats else 1.0), 4) if ht_on else 0.0,
                    "tint": [
                        round(float(lt.get("r", 1.0)), 4),
                        round(float(lt.get("g", 1.0)), 4),
                        round(float(lt.get("b", 1.0)), 4),
                        round(lbr, 4),
                    ],
                    "ns": round(float(floats.get("_Layer1BumpScale", 1.0) if "_Layer1BumpScale" in floats else 1.0), 4),
                }
                if l_base_rel:
                    lay_entry["baseRel"] = l_base_rel
                if l_bump_rel:
                    lay_entry["bumpRel"] = l_bump_rel
                if l_src == 1 and l_mask_rel:
                    lay_entry["maskRel"] = l_mask_rel
                blend["layer"] = lay_entry

    # HGRP/Effect/VFXCharacterOutline: an inverted-hull shell pushed out in
    # clip space along the projected normal (retail vertex program: offset =
    # 10 * _OutlineWidth * (pi/8 / halfFov) * min(_OutlineFarWidth,
    # w * halfFov * 4.58366) * 0.005, at least clamp(w, 0, 16pi/halfFov)
    # pixels; view depth pushed back 0.1 * _OutlineOffsetZ). Its fragment is
    # the flat _TintColor * _TintColorIntensity with alpha
    # saturate(_TintColor.a * _TintColorAlpha); it samples no texture.
    if "_OutlineFarWidth" in floats and "_TintColorIntensity" in floats and "_OutlineColorBrightness" not in floats:
        blend["outline"] = {
            "w": round(float(floats.get("_OutlineWidth", 0.05)), 4),
            "z": round(float(floats.get("_OutlineOffsetZ", 0.0)), 4),
            "far": round(float(floats.get("_OutlineFarWidth", 100.0)), 4),
            "i": round(float(floats.get("_TintColorIntensity", 1.0)), 4),
            "a": round(float(floats.get("_TintColorAlpha", 1.0)), 4),
        }
    if shader_role:
        blend["pass"] = shader_role
    if shader_role == "dither":
        # VFXDitherAlpha DepthOnly fragment: keep the pixel when
        # pow(alpha, _DitherAlphaExp) beats interleaved-gradient noise (Add,
        # mode 0) or when noise * pow(alpha, exp) * 0.2 - _DitherAlphaEdge > 0
        # (Multiply, mode 1); the ZTest Equal colour pass then shades it opaque.
        blend["dither"] = [
            round(float(floats.get("_DitherAlphaExp", 1.0)), 4),
            int(floats.get("_DitherAlphaMode", 0.0) or 0),
            round(float(floats.get("_DitherAlphaEdge", 0.04)), 4),
        ]
    if shader_name == "HGRP_Foliage_TreeFoliageCardMeshLod" and "_BLEND_COLOR" in keywords:
        # Retail HGBuffer under _BLEND_COLOR writes the raw _BaseColorMap texel
        # as albedo (o4.xyz = t0.rgb); the plain variant's
        # lerp(saturate(_BaseColor * texel * BrighterScale), _BaseColor,
        # TintCover) is gone, so the material tint never reaches the card.
        blend.pop("tint", None)
        for key in ("br", "tc"):
            (blend.get("pbr") or {}).pop(key, None)
    if not transparent and clip is None and len(blend) == 1:
        return None
    cull = floats.get("_Cull", floats.get("_CullMode"))
    if cull is not None:
        blend["cull"] = int(cull)
    vlb = _volumetric_light_beam(floats, colors)
    if vlb is not None:
        # Hidden/VLB_HGRP_SinglePass: Blend [_BlendSrcFactor] [_BlendDstFactor],
        # ZWrite Off, Cull Front (its unit cone carries outside and inside sheets).
        blend.update({"q": queue or 3000, "src": int(floats.get("_BlendSrcFactor", 1)),
                      "dst": int(floats.get("_BlendDstFactor", 1)), "zw": 0, "cull": 1, "vlb": vlb})
        blend.pop("tint", None)
    if shader_name == "HGRP_Effect_VFXFakeVolumeFog":
        fvf = _fake_volume_fog(floats, colors)
        # ForwardOnly: Blend One OneMinusSrcAlpha, ZWrite Off, ZTest Off, Cull Front.
        blend.update({"q": queue or 3000, "src": 1, "dst": 10, "zw": 0, "cull": 0, "fvf": fvf})
        blend.pop("tint", None)
    return blend


def _fake_volume_fog(floats: dict, colors: dict) -> dict:
    """Static inputs of HGRP/Effect/VFXFakeVolumeFog for the viewer.

    The retail fragment (no-keyword DXBC) reconstructs the scene point from
    depth, carries it into the renderer's object space and marches back to
    the camera through the unit cube: path ``L`` (world units),
    ``a = (1 - exp2(-_FogExponent * L)) * _FogDensity * _FogColor.a``, times
    ``saturate(1 - |cross(p, dir)| / _CubEdgeFade)``, the height falloff
    ``1 - saturate(_HeightFalloff * (p.y - _HeightOffset))``, the vertical
    smoothstep when ``_VerticalFalloffMin < _VerticalFalloffMax``,
    ``_TintColorAlpha`` and ``lerp(saturate(L / _NearFadeDistance), 1,
    _canWalkIn)``. Output is ``_FogColor.rgb * a`` premultiplied. The cbuffer
    has no member names; slots were matched by use and by the material census.
    Not reproduced: the game-camera distance fades (``_FogDepthStart`` /
    ``_FogDepthEnd``, ``_FogIntensityFadeDistance``, ``_nearDisplay``), which
    have no meaning at an orbit preview's distance, ``_USE_NOISE3D`` (a
    Texture3D alpha disturbance) and ``_USE_FOG``.
    """
    def f(name: str, default: float) -> float:
        return round(float(floats.get(name, default)), 5)

    color = colors.get("_FogColor")
    rgba = [round(float(color.get(c, 1.0)), 4) for c in "rgba"] if isinstance(color, dict) else [1.0, 1.0, 1.0, 1.0]
    return {
        "c": rgba,
        # exponent, density, tint alpha, cube edge fade
        "a": [f("_FogExponent", 0.005), f("_FogDensity", 1.0), f("_TintColorAlpha", 1.0), f("_CubEdgeFade", 0.5)],
        # height offset, height falloff, vertical min, vertical max
        "h": [f("_HeightOffset", 0.5), f("_HeightFalloff", 1.0), f("_VerticalFalloffMin", 1.0), f("_VerticalFalloffMax", 1.0)],
        # near fade distance, can walk in
        "n": [f("_NearFadeDistance", 0.001), f("_canWalkIn", 0.0)],
    }


def _volumetric_light_beam(floats: dict, colors: dict) -> dict | None:
    """Static inputs of Hidden/VLB_HGRP_SinglePass, or None.

    Recognised by ``_ConeParams0`` + ``_DistanceFallOff`` + ``_ColorFlat``.
    The retail vertex program places the unit cone mesh (see the viewer's
    ``placeVlbCone``); its fragment multiplies a cone-normal fresnel
    (``pow(smoothstep(...), lerp(_FresnelPow, min(_FresnelPow, 1.5 *
    (1 - glare)), |dot(view, axis)|))``), the linear/quadratic length
    attenuation over ``_DistanceFallOff.xy`` mixed by
    ``_AttenuationLerpLinearQuad``, the inside/outside alpha, and outputs
    ``_ColorFlat.rgb * lerp(1, colorA * alpha, _BlendMode) * lerp(1, att,
    _BlendMode)``. Depth-blend, clipping-plane, camera and distance fades
    depend on scene depth and camera distance and are left at 1.
    """
    cone = colors.get("_ConeParams0")
    fall = colors.get("_DistanceFallOff")
    color = colors.get("_ColorFlat")
    if not all(isinstance(x, dict) for x in (cone, fall, color)):
        return None
    vec = lambda c: [round(float(c.get(k, 0.0)), 6) for k in "rgba"]
    fwd = colors.get("_ConeParams1") or {"r": 0, "g": 0, "b": 1, "a": 0}
    num = lambda key, default: round(float(floats.get(key, default)), 6)
    return {
        "bm": num("_BlendMode", 1), "fp": num("_FresnelPow", 1), "lq": num("_AttenuationLerpLinearQuad", 0.5),
        "al": [num("_GlareFrontal", 0.5), num("_GlareBehind", 0.5), num("_AlphaOutside", 1), num("_AlphaInside", 1)],
        "c": vec(color), "cone": vec(cone), "fwd": vec(fwd), "fall": vec(fall),
        "apex": num("_ConeGeomProps", 0), "tilt": [num("_TiltVectorX", 0), num("_TiltVectorY", 0)],
    }


def apply_texture_samplers(relations: dict, *, export_root: Path) -> int:
    """Attach each exported Texture2D's retail wrap/filter to its relation.

    ``sampler`` is ``[wrapU, wrapV, filterMode]`` from
    :mod:`scripts.game_data.texture_samplers` and is published only when it
    differs from Repeat with bilinear/trilinear filtering, the viewer default.
    A record that is not current for the selected export removes every
    sampler (fail closed) instead of keeping settings of another export.
    """
    settings, reason = texture_samplers.load(ExportLayout(export_root))
    if not settings:
        print(f"Texture samplers: {reason}; publishing none")
    prefix = f"{ASSET_SOURCE_UNITY}/"
    changed = 0
    for rel, relation in relations.items():
        if not rel.startswith(prefix + "Texture2D/"):
            continue
        value = settings.get(rel[len(prefix):])
        sampler = None
        if value is not None:
            wrap_u, wrap_v, _wrap_w, filter_mode = value[:4]
            if wrap_u or wrap_v or filter_mode == 0:
                sampler = [wrap_u, wrap_v, filter_mode]
        changed += int(relation.get("sampler") != sampler)
        if sampler is None:
            relation.pop("sampler", None)
        else:
            relation["sampler"] = sampler
    return changed


def refresh_material_appearance(relations: dict, *, export_root: Path) -> int:
    """Reproject appearance for existing Material links from the selected store.

    Preserve the published texture/model joins and every other relation. Missing
    material documents abort publication instead of retaining old appearance.
    """
    prefixes = [f"{source}/Material/" for source, _ in resolve_material_source_roots(export_root)]
    store = open_store_if_present(export_root)
    if store is None:
        raise ValueError("Material appearance refresh requires the selected Unity store")
    changed = 0
    roles = {source: ShaderRoles(root / "Shader") for source, root in resolve_material_source_roots(export_root)}
    for rel, relation in sorted(relations.items()):
        prefix = next((prefix for prefix in prefixes if rel.startswith(prefix)), None)
        if prefix is None:
            continue
        name = rel[len(prefix):]
        payload = json.loads(store.read_bytes("Material", name).decode("utf-8"))
        source_roles = roles[prefix.split("/", 1)[0]]
        blend = _material_blend(payload, relation.get("textures", []), source_roles.material_role(payload),
                                source_roles.material_shader(payload))
        changed += int(relation.get("blend") != blend)
        if blend is None:
            relation.pop("blend", None)
        else:
            relation["blend"] = blend
    return changed


def _append_unique(items: list[dict], candidate: dict) -> None:
    if candidate not in items:
        items.append(candidate)


def _label_text(labels: dict[str, str], fallback: Path) -> str:
    return ", ".join(f"{source}:{label}" for source, label in labels.items()) or str(fallback)


def _browser_asset_kind_for_suffix(
    suffix: str,
    *,
    include_regular_assets: bool = True,
    include_media: bool = True,
) -> str:
    if include_regular_assets and suffix in ASSET_KIND_BY_EXT:
        return ASSET_KIND_BY_EXT[suffix]
    if include_media and suffix in VIDEO_EXTENSIONS:
        return "video"
    return ""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(ASSET_HASH_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _files_equal(left: Path, right: Path) -> bool:
    """Compare exported bytes with bounded memory, including large video/FBX files."""
    with left.open("rb") as a, right.open("rb") as b:
        while True:
            chunk = a.read(ASSET_HASH_CHUNK_SIZE)
            if chunk != b.read(ASSET_HASH_CHUNK_SIZE):
                return False
            if not chunk:
                return True


def _header_signature(path: Path) -> str:
    try:
        with path.open("rb") as fh:
            return fh.read(ASSET_HASH_HEADER_BYTES).hex()
    except OSError:
        return ""


def _image_dimensions(path: Path) -> tuple[int, int] | None:
    """Read image dimensions without adding a runtime imaging dependency.

    The asset index is also used by the compact Gameplay sidecar to choose
    between exported Sprite/Texture2D variants.  File size is only a proxy
    for resolution, so keep the real pixel dimensions when the common image
    headers expose them.
    """
    try:
        with path.open("rb") as fh:
            header = fh.read(32)
            if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) >= 24:
                width, height = struct.unpack(">II", header[16:24])
                return (width, height) if width and height else None
            if header[:6] in {b"GIF87a", b"GIF89a"} and len(header) >= 10:
                width, height = struct.unpack("<HH", header[6:10])
                return (width, height) if width and height else None
            if header[:2] == b"BM" and len(header) >= 26:
                width, height = struct.unpack("<ii", header[18:26])
                width, height = abs(width), abs(height)
                return (width, height) if width and height else None
            if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
                chunk = header[12:16]
                if chunk == b"VP8X" and len(header) >= 30:
                    width = 1 + int.from_bytes(header[24:27], "little")
                    height = 1 + int.from_bytes(header[27:30], "little")
                    return (width, height) if width and height else None
                if chunk == b"VP8L" and len(header) >= 25 and header[20] == 0x2F:
                    packed = int.from_bytes(header[21:25], "little")
                    width = 1 + (packed & 0x3FFF)
                    height = 1 + ((packed >> 14) & 0x3FFF)
                    return (width, height) if width and height else None
                if chunk == b"VP8 " and len(header) >= 30 and header[23:26] == b"\x9d\x01\x2a":
                    width = int.from_bytes(header[26:28], "little") & 0x3FFF
                    height = int.from_bytes(header[28:30], "little") & 0x3FFF
                    return (width, height) if width and height else None

            if header[:2] == b"\xff\xd8":
                # JPEG stores dimensions in one of the SOF marker segments.
                fh.seek(2)
                sof_markers = {
                    *range(0xC0, 0xC4),
                    *range(0xC5, 0xC8),
                    *range(0xC9, 0xCC),
                    *range(0xCD, 0xD0),
                }
                while True:
                    byte = fh.read(1)
                    if not byte:
                        break
                    if byte != b"\xFF":
                        continue
                    marker_byte = fh.read(1)
                    while marker_byte == b"\xFF":
                        marker_byte = fh.read(1)
                    if not marker_byte:
                        break
                    marker = marker_byte[0]
                    if marker in {0xD8, 0xD9}:
                        continue
                    length_bytes = fh.read(2)
                    if len(length_bytes) != 2:
                        break
                    length = int.from_bytes(length_bytes, "big")
                    if length < 2:
                        break
                    if marker in sof_markers:
                        payload = fh.read(length - 2)
                        if len(payload) >= 5:
                            height = int.from_bytes(payload[1:3], "big")
                            width = int.from_bytes(payload[3:5], "big")
                            return (width, height) if width and height else None
                    else:
                        fh.seek(length - 2, os.SEEK_CUR)

            if path.suffix.lower() == ".tga" and len(header) >= 16:
                width, height = struct.unpack("<HH", header[12:16])
                return (width, height) if width and height else None
    except (OSError, struct.error, ValueError):
        return None
    return None


def _add_stored_duplicate_hashes(entries: list[dict], sha_by_rel: dict[str, str]) -> None:
    """Mark store-held entries whose recorded SHA256 another stored entry shares (``h``)."""
    counts = Counter(sha_by_rel.values())
    for entry in entries:
        sha = sha_by_rel.get(str(entry.get("r") or ""))
        if sha and counts[sha] > 1:
            entry["h"] = sha


def _add_duplicate_candidate_hashes(entries: list[dict], paths_by_rel: dict[str, Path]) -> None:
    """Mark same-size, same-header candidates with their SHA256 (``h``)."""
    coarse_counts: Counter[tuple[str, str, int]] = Counter()
    for entry in entries:
        rel = str(entry.get("r") or "")
        key = (str(entry.get("k") or ""), Path(rel).suffix.lower(), int(entry.get("s") or 0))
        coarse_counts[key] += 1

    header_counts: Counter[tuple[str, str, int, str]] = Counter()
    header_keys: dict[str, tuple[str, str, int, str]] = {}
    for entry in entries:
        rel = str(entry.get("r") or "")
        coarse_key = (str(entry.get("k") or ""), Path(rel).suffix.lower(), int(entry.get("s") or 0))
        if coarse_counts[coarse_key] <= 1:
            continue
        path = paths_by_rel.get(rel)
        if not path:
            continue
        key = (*coarse_key, _header_signature(path))
        header_keys[rel] = key
        header_counts[key] += 1

    for entry in entries:
        rel = str(entry.get("r") or "")
        key = header_keys.get(rel)
        if not key or header_counts[key] <= 1:
            continue
        path = paths_by_rel.get(rel)
        if path:
            entry["h"] = _file_sha256(path)


    # Converted-file equality does not establish original Unity object equality.
    content_groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for entry in entries:
        rel = str(entry.get("r") or "")
        if entry.get("h") and rel in paths_by_rel:
            key = (str(entry.get("k") or ""), Path(rel).suffix.lower(), entry["h"])
            content_groups[key].append(entry)
    for (_, _, digest), group in content_groups.items():
        if len(group) < 2:
            continue
        reference = paths_by_rel[group[0]["r"]]
        if all(_files_equal(reference, paths_by_rel[entry["r"]]) for entry in group[1:]):
            for entry in group:
                entry["d"] = digest


def _add_sprite_crop_hashes(
    entries: list[dict],
    crops_by_rel: dict[str, "sprite_crops.SpriteCrop"],
    paths_by_rel: dict[str, Path],
) -> None:
    """Give Sprite images that show the same pixels the same ``h``.

    A Sprite has no file: its pixels follow from its texture's content and its
    crop. A Sprite that is its whole texture unchanged shares the texture's
    SHA-256 (as its former PNG did, byte for byte); other Sprites share a
    digest of texture content and crop. Textures are hashed only for a
    candidate group, as in :func:`_add_duplicate_candidate_hashes`.
    """
    by_rel = {str(entry.get("r") or ""): entry for entry in entries}
    texture_hashes: dict[str, str] = {}

    def texture_hash(rel: str) -> str:
        known = by_rel[rel].get("h")
        if known:
            return str(known)
        if rel not in texture_hashes:
            texture_hashes[rel] = _file_sha256(paths_by_rel[rel])
        return texture_hashes[rel]

    coarse: dict[tuple[int, str], list[tuple[str, str]]] = defaultdict(list)
    for rel, crop in crops_by_rel.items():
        texture_rel = str(by_rel[rel]["crop"])
        if crop.is_whole_texture:
            digest = texture_hash(texture_rel)
            by_rel[rel]["h"] = digest
            by_rel[texture_rel]["h"] = digest
            continue
        coarse[(int(by_rel[texture_rel].get("s") or 0), crop.geometry_key())].append((rel, texture_rel))
    for (_size, geometry), members in coarse.items():
        if len(members) < 2:
            continue
        fine: dict[str, list[str]] = defaultdict(list)
        for rel, texture_rel in members:
            fine[texture_hash(texture_rel)].append(rel)
        for digest, rels in fine.items():
            if len(rels) < 2:
                continue
            shared = hashlib.sha256(f"sprite-crop:{digest}:{geometry}".encode("utf-8")).hexdigest()
            for rel in rels:
                by_rel[rel]["h"] = shared


@dataclass(frozen=True)
class AssetScanResult:
    """One filesystem scan and every value derived from it."""

    asset_entries: list[dict]
    video_entries: list[dict]
    counts: dict[str, int]
    video_counts: dict[str, int]
    asset_root_labels: dict[str, str]
    media_root_labels: dict[str, str]
    relations: dict[str, dict]
    materials: int
    texture_links: int
    preview_models: int
    image_categories: dict[str, int]
    material_like_images: int

    def payloads(self, *, root: Path, export_root: Path) -> tuple[dict, dict]:
        """Build the browser asset payload and in-memory Story video payload."""
        generated = int(time.time())
        asset_payload = {
            "generated": generated,
            "root": rel_path(export_root, root),
            "sourceRoots": self.asset_root_labels,
            "counts": {
                "total": self.counts["total"],
                "image": self.counts["image"],
                "model": self.counts["model"],
                "video": self.counts["video"],
            },
            "entries": self.asset_entries,
            "relations": self.relations,
            "imageCategories": self.image_categories,
            "materialLikeImages": self.material_like_images,
            "fbxContentSchema": FBX_CONTENT_SCHEMA,
            "fbxVariantSchema": FBX_VARIANT_SCHEMA,
        }
        video_payload = {
            "generated": generated,
            "root": rel_path(export_root, root),
            "sourceRoots": self.media_root_labels,
            "counts": {
                "total": self.video_counts["total"],
                "video": self.video_counts["video"],
            },
            "entries": self.video_entries,
        }
        return asset_payload, video_payload


def scan_exported_media_assets(
    *,
    root: Path,
    export_root: Path,
    build_fbx_content: bool = True,
    include_models: bool = True,
) -> AssetScanResult:
    """Scan exported media once and derive image/model/video indexes from it.

    ``include_models=False`` is the image/video projection: no model entry,
    model container or Material relation is built, so no model is opened. An
    image or video entry is the same either way -- duplicate marking groups by
    kind, and relations are kept apart from the entries -- which is what lets
    a publication that shows only images and videos skip the model corpus.
    """
    build_fbx_content = build_fbx_content and include_models
    cache = FbxMetadataCache(root / 'webui/data/_build/assets/fbx_metadata.sqlite') if build_fbx_content else nullcontext(None)
    with cache as fbx_cache:
        return _scan_exported_media_assets(root=root, export_root=export_root,
            build_fbx_content=build_fbx_content, fbx_cache=fbx_cache, include_models=include_models)


def _scan_exported_media_assets(*, root, export_root, build_fbx_content, fbx_cache, include_models=True):
    asset_entries: list[dict] = []
    video_entries: list[dict] = []
    counts = defaultdict(int)
    video_counts = defaultdict(int)
    image_category_counts = defaultdict(int)
    material_like_image_count = 0
    image_rels_by_stem: dict[str, list[str]] = defaultdict(list)
    image_rels_by_pid: dict[str, list[str]] = defaultdict(list)
    model_rels_by_source_base: dict[tuple[str, str], list[str]] = defaultdict(list)
    model_rels_by_base: dict[str, list[str]] = defaultdict(list)
    obj_rels_by_source_base: dict[tuple[str, str], list[str]] = defaultdict(list)
    obj_rels_by_base: dict[str, list[str]] = defaultdict(list)
    asset_paths_by_rel: dict[str, Path] = {}

    asset_roots = resolve_asset_source_roots(export_root)
    # Unity object documents are rows of the export's Unity store and are
    # browsed on the Data page, not listed here. Material rows are still read
    # for the Material -> texture relations; material_roots names the logical
    # root their ``Unity/Material/<name>`` refs belong to.
    material_roots = resolve_material_source_roots(export_root)
    unity_store = open_store_if_present(export_root) if material_roots and include_models else None
    media_root_labels = {source: rel_path(path, root) for source, path in asset_roots}
    asset_root_labels = {
        source: rel_path(path, root)
        for source, path in [*asset_roots, *material_roots]
    }
    # Sprite images are crops of exported textures, listed from their crop
    # documents at the place their folder takes in the sorted walk.
    sprite_crops_by_rel: dict[str, sprite_crops.SpriteCrop] = {}
    unresolved_sprite_count = 0
    sprite_store = open_store_if_present(export_root)
    texture_dir = ExportLayout(export_root).unity_type_dir(sprite_crops.TEXTURE_TYPE)
    pending_sprites = (
        list(sprite_crops.iter_sprite_crops(sprite_store)) if sprite_store is not None else []
    )
    # Animator FBX exports are Unity store rows (their meshes are stored once
    # across files); they are listed at the place their folder takes in the walk.
    pending_stored_models = [
        row
        for type_name in STORED_MODEL_TYPES
        for row in (sprite_store.rows(type_name) if sprite_store is not None and include_models else [])
    ]
    stored_model_names = {(row.type, row.name) for row in pending_stored_models}
    # Export names drop prefab paths. Keep each model's exact type/PathID
    # container memberships, including shared Mesh objects.
    model_containers = asset_map_containers(export_root, (*STORED_MODEL_TYPES, "Mesh")) if include_models else {}
    stored_sha_by_rel: dict[str, str] = {}
    fbx_fingerprints: dict[tuple[str, str], tuple[str, str, str]] = {}

    def add_image_entry(entry: dict, asset_rel: str, stem: str, path_id: str, dimensions: tuple[int, int] | None) -> None:
        nonlocal material_like_image_count
        if path_id:
            entry["pid"] = path_id
        if dimensions:
            # `h` is already reserved for duplicate-content SHA-256.
            entry["iw"], entry["ih"] = dimensions
        image_category = classify_image_name(stem)
        image_category_counts[image_category] += 1
        if image_category != "other":
            entry["ic"] = image_category
        if is_material_like_texture_name(stem):
            entry["mt"] = 1
            material_like_image_count += 1
        asset_entries.append(entry)
        image_rels_by_stem[stem.lower()].append(asset_rel)
        if path_id:
            image_rels_by_pid[path_id.upper()].append(asset_rel)
        counts["total"] += 1
        counts["image"] += 1

    def add_sprite_crops() -> None:
        nonlocal unresolved_sprite_count
        for crop in pending_sprites:
            if not (texture_dir / crop.texture_file).is_file():
                unresolved_sprite_count += 1
                continue
            asset_rel = f"{ASSET_SOURCE_UNITY}/{sprite_crops.SPRITE_TYPE}/{crop.image_name}"
            logical = _logical_export_stem(asset_rel, Path(crop.image_name).stem)
            if logical is None:
                continue
            stem, path_id = logical
            entry = {
                "k": "image",
                "r": asset_rel,
                "crop": f"{ASSET_SOURCE_UNITY}/{sprite_crops.TEXTURE_TYPE}/{crop.texture_file}",
            }
            add_image_entry(entry, asset_rel, stem, path_id, (crop.width, crop.height))
            sprite_crops_by_rel[asset_rel] = crop
        pending_sprites.clear()

    def add_stored_models(up_to: str | None = None) -> None:
        """List the pending store models whose type folder sorts at or before ``up_to``."""
        batch = [row for row in pending_stored_models if up_to is None or row.type <= up_to]
        if not batch:
            return
        total = len(batch)
        started = last_progress = time.monotonic()
        if total >= 1000:
            print(f"[assets:models] scanning {total} stored models", flush=True)
        for completed, row in enumerate(batch, 1):
            asset_rel = f"{ASSET_SOURCE_UNITY}/{row.type}/{row.name}"
            stored_sha_by_rel[asset_rel] = row.sha256
            add_asset_file(
                source=ASSET_SOURCE_UNITY,
                source_root=Path(ASSET_SOURCE_UNITY),
                path=Path(ASSET_SOURCE_UNITY, row.type, row.name),
                stored_row=row,
            )
            now = time.monotonic()
            if total >= 1000 and (completed == total or now - last_progress >= 15):
                hits = fbx_cache.hits if fbx_cache is not None else 0
                print(f"[assets:models] {completed}/{total}; persistent cache hits={hits}; {now-started:.1f}s", flush=True)
                last_progress = now
        listed = {id(row) for row in batch}
        pending_stored_models[:] = [row for row in pending_stored_models if id(row) not in listed]

    def add_asset_file(
        *,
        source: str,
        source_root: Path,
        path: Path,
        include_regular_assets: bool = True,
        include_media: bool = True,
        stored_row: Any = None,
    ) -> None:
        suffix = path.suffix.lower()
        kind = _browser_asset_kind_for_suffix(
            suffix,
            include_regular_assets=include_regular_assets,
            include_media=include_media,
        )
        if not kind or (kind == "model" and not include_models):
            return

        rel_suffix = path.relative_to(source_root).as_posix()
        asset_rel = f"{source}/{rel_suffix}" if rel_suffix else source
        logical = _logical_export_stem(asset_rel, path.stem)
        if logical is None:
            return
        stem, path_id = logical
        size = stored_row.size if stored_row is not None else path.stat().st_size
        entry = {
            "k": kind,
            "r": asset_rel,
            "s": size,
        }
        if stored_row is None:
            asset_paths_by_rel[asset_rel] = path
        if kind == "image":
            add_image_entry(entry, asset_rel, stem, path_id, _image_dimensions(path))
            return
        if path_id:
            entry["pid"] = path_id
        asset_entries.append(entry)

        if kind == "model":
            if suffix == ".obj":
                entry["nd"] = not obj_has_drawable_faces(path)
            fbx_data = None
            metadata = None
            if suffix == ".fbx":
                cache_key = (stored_row.sha256.lower(), stem) if stored_row is not None and build_fbx_content else None
                if cache_key is not None:
                    metadata = fbx_fingerprints.get(cache_key)
                    if metadata is None:
                        metadata = fbx_cache.get(*cache_key)
                if metadata is None:
                    try:
                        fbx_data = sprite_store.read_bytes(stored_row.type, stored_row.name) if stored_row is not None else path.read_bytes()
                    except OSError:
                        pass
                    if fbx_data is not None and build_fbx_content:
                        # Loose files cannot use timestamps; a changed stored
                        # digest likewise misses the earlier cached result.
                        cache_key = (hashlib.sha256(fbx_data).hexdigest(), stem)
                        metadata = fbx_fingerprints.get(cache_key)
                        if metadata is None:
                            metadata = fbx_cache.get(*cache_key)
                        if metadata is None:
                            metadata = read_fbx_metadata(fbx_data, stem)
                            fbx_cache.put(*cache_key, metadata)
                if metadata is not None:
                    fbx_fingerprints[cache_key] = metadata
                    fingerprint, variant, _scene_root = metadata
                    if fingerprint:
                        entry["fc"] = fingerprint
                        entry["fv"] = variant
            if metadata is not None:
                candidate = metadata[2]
                scene_root = candidate if asset_rel.startswith(ANIMATOR_FBX_PREFIX) and candidate.lower() != stem.lower() else ''
            else:
                scene_root = _animator_fbx_scene_root(asset_rel, path, stem, fbx_data)
            if scene_root:
                entry["fr"] = scene_root
            unity_type = "Mesh" if asset_rel.startswith("Unity/Mesh/") else (stored_row.type if stored_row is not None else "Animator")
            containers = model_containers.get((unity_type, path_id.upper()), []) if path_id else []
            if len(containers) == 1:
                entry["c"] = containers[0]
            elif containers:
                entry["cs"] = containers
            model_base = _normalize_model_base(stem)
            source_family = _asset_source_family(source).lower()
            entry["_mb"] = model_base
            model_rels_by_source_base[(source_family, model_base)].append(asset_rel)
            model_rels_by_base[model_base].append(asset_rel)
            if suffix == ".obj":
                obj_rels_by_source_base[(source_family, model_base)].append(asset_rel)
                obj_rels_by_base[model_base].append(asset_rel)
        elif kind == "video":
            video_entry = {
                "k": "video",
                "r": asset_rel,
                "s": size,
            }
            video_entries.append(video_entry)
            video_counts["total"] += 1
            video_counts["video"] += 1

        counts["total"] += 1
        counts[kind] += 1

    print(f"\nScanning exported media assets from {_label_text(media_root_labels, export_root)}...")
    for source, source_root in asset_roots:
        sprites_here = source == ASSET_SOURCE_UNITY and bool(pending_sprites)
        models_here = source == ASSET_SOURCE_UNITY and bool(pending_stored_models)
        for dirpath, dirnames, filenames in os.walk(source_root):
            prune_nested_source_dirs(source, source_root, dirpath, dirnames)
            dirnames.sort()
            filenames.sort()
            base_dir = Path(dirpath)
            if sprites_here and base_dir == source_root:
                # The crop documents are the Sprite images; a loose folder is stale.
                dirnames[:] = [name for name in dirnames if name != sprite_crops.SPRITE_TYPE]
            elif pending_sprites and sprites_here and base_dir.relative_to(source_root).parts[0] > sprite_crops.SPRITE_TYPE:
                add_sprite_crops()
            if (
                pending_stored_models
                and models_here
                and base_dir != source_root
            ):
                add_stored_models(base_dir.relative_to(source_root).parts[0])
            stored_dir = (
                base_dir.relative_to(source_root).parts[0]
                if models_here and len(base_dir.relative_to(source_root).parts) == 1
                else None
            )
            for filename in filenames:
                if stored_dir and (stored_dir, filename) in stored_model_names:
                    # The store row is the published copy; a loose one is stale.
                    continue
                add_asset_file(
                    source=source,
                    source_root=source_root,
                    path=base_dir / filename,
                )
        if models_here:
            add_stored_models()
        if sprites_here:
            add_sprite_crops()
    if unresolved_sprite_count:
        print(f"  skipped {unresolved_sprite_count} Sprite crop(s) whose texture is not exported")

    relations: dict[str, dict] = {}
    material_count = 0
    texture_link_count = 0
    preview_proxy_count = 0

    for entry in asset_entries:
        if entry.get("k") != "model":
            continue

        model_base = str(entry.pop("_mb", "") or "")
        model_rel = str(entry.get("r") or "")
        if not model_base or Path(model_rel).suffix.lower() == ".obj":
            continue

        source = model_rel.split("/", 1)[0]
        preview_rel = _choose_preferred_rel(
            obj_rels_by_source_base.get((_asset_source_family(source).lower(), model_base))
            or obj_rels_by_base.get(model_base)
            or [],
            source,
        )
        if preview_rel:
            entry["p"] = preview_rel
            preview_proxy_count += 1

    # Same-name Materials leave the viewer's name join ambiguous. Animator FBX
    # whose prefab bundle preloads one of them record it as "bound", so a
    # mesh group named after it takes that exact Material
    # (bundle_preload_materials); unique names keep the name join.
    bound_model_count = 0
    preload_materials: dict[str, list[str]] = {}
    if unity_store is not None:
        def material_key(material_name: str) -> str:
            stem = Path(material_name).stem
            return (path_id_export_base_stem(stem) or stem).lower()

        same_name_count: dict[str, int] = defaultdict(int)
        for material_name in unity_store.names("Material", "*.json"):
            same_name_count[material_key(material_name)] += 1
        preload_materials = animator_preload_materials(export_root, unity_store)
        for model_name, material_names in preload_materials.items():
            bound = [
                f"{ASSET_SOURCE_UNITY}/Material/{material_name}"
                for material_name in material_names
                if same_name_count[material_key(material_name)] > 1
            ]
            if bound:
                relations[f"{ASSET_SOURCE_UNITY}/Animator/{model_name}"] = {"bound": bound}
                bound_model_count += 1
        print(f"  {bound_model_count} Animator FBX bind same-name Materials through their prefab bundle")

    for source, _source_root in material_roots if include_models else ():
        shader_roles = ShaderRoles(_source_root / "Shader")
        material_rows = [] if unity_store is None else unity_store.rows("Material", "*.json")
        for material_row in sorted(material_rows, key=lambda item: item.name):
            try:
                material_payload = json.loads(unity_store.read_bytes("Material", material_row.name).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue

            texture_refs = _extract_material_texture_refs(material_payload)
            if not texture_refs and not _material_blend(material_payload):
                continue

            material_count += 1
            material_rel = f"{source}/Material/{material_row.name}"
            logical = _logical_export_stem(material_rel, Path(material_row.name).stem)
            if logical is None:
                continue
            material_name, _path_id = logical
            material_ref = {
                "name": material_name,
                "rel": material_rel,
            }

            material_base = _normalize_material_base(material_name)
            source_family = _asset_source_family(source).lower()
            model_rels = (
                model_rels_by_source_base.get((source_family, material_base))
                or model_rels_by_base.get(material_base)
                or []
            )

            resolved_texture_refs: list[dict] = []
            for ref in texture_refs:
                texture_name = str(ref.get("name") or "").strip()
                texture_pid = str(ref.get("pid") or "").strip().upper()
                image_rel = ""
                if texture_name:
                    image_rel = _choose_preferred_rel(image_rels_by_stem.get(texture_name.lower(), []), source)
                if not image_rel and texture_pid:
                    image_rel = _choose_preferred_rel(image_rels_by_pid.get(texture_pid, []), source)
                resolved_ref = {
                    "slot": ref["slot"],
                    "name": texture_name or f"pid:{texture_pid}",
                }
                if texture_pid:
                    resolved_ref["pid"] = texture_pid
                if image_rel:
                    resolved_ref["rel"] = image_rel
                resolved_texture_refs.append(resolved_ref)
                if image_rel:
                    texture_link_count += 1

            material_relations = relations.setdefault(material_rel, {})
            blend = _material_blend(material_payload, resolved_texture_refs, shader_roles.material_role(material_payload),
                                    shader_roles.material_shader(material_payload))
            if blend:
                material_relations["blend"] = blend
            material_textures = material_relations.setdefault("textures", [])
            for texture_ref in resolved_texture_refs:
                _append_unique(material_textures, texture_ref)

            for model_rel in model_rels:
                model_relations = relations.setdefault(model_rel, {})
                materials = model_relations.setdefault("materials", [])
                textures = model_relations.setdefault("textures", [])
                _append_unique(materials, material_ref)
                for texture_ref in resolved_texture_refs:
                    _append_unique(textures, texture_ref)

            for texture_ref in resolved_texture_refs:
                image_rel = texture_ref.get("rel")
                if not image_rel:
                    continue

                image_relations = relations.setdefault(image_rel, {})
                back_materials = image_relations.setdefault("referencedByMaterials", [])
                _append_unique(back_materials, {
                    "name": material_name,
                    "rel": material_rel,
                    "slot": texture_ref["slot"],
                })

                if model_rels:
                    back_models = image_relations.setdefault("referencedByModels", [])
                    for model_rel in model_rels:
                        _append_unique(back_models, {
                            "name": Path(model_rel).stem,
                            "rel": model_rel,
                        })

    if include_models and unity_store is not None:
        apply_obj_submesh_materials(relations, export_root=export_root, cohorts=preload_materials)

    _add_duplicate_candidate_hashes(asset_entries, asset_paths_by_rel)
    _add_stored_duplicate_hashes(asset_entries, stored_sha_by_rel)
    # Pose-insensitive resource groups retain a pose-preserving variant key
    # and full-file hashes; resource grouping is not byte equality.
    fingerprint_counts = Counter(entry["fc"] for entry in asset_entries if entry.get("fc"))
    for entry in asset_entries:
        if entry.get("fc") and fingerprint_counts[entry["fc"]] < 2:
            del entry["fc"]
            entry.pop("fv", None)
        elif entry.get("fc") and not entry.get("h"):
            rel = entry["r"]
            entry["h"] = stored_sha_by_rel[rel] if rel in stored_sha_by_rel else _file_sha256(asset_paths_by_rel[rel])
    _add_sprite_crop_hashes(asset_entries, sprite_crops_by_rel, asset_paths_by_rel)
    _add_duplicate_candidate_hashes(video_entries, asset_paths_by_rel)
    apply_texture_samplers(relations, export_root=export_root)

    count_keys = ("total", "image", "model", "video")
    return AssetScanResult(
        asset_entries=asset_entries,
        video_entries=video_entries,
        counts={key: int(counts[key]) for key in count_keys},
        video_counts={key: int(video_counts[key]) for key in ("total", "video")},
        asset_root_labels=asset_root_labels,
        media_root_labels=media_root_labels,
        relations=relations,
        materials=material_count,
        texture_links=texture_link_count,
        preview_models=preview_proxy_count,
        image_categories=dict(sorted(image_category_counts.items())),
        material_like_images=material_like_image_count,
    )
