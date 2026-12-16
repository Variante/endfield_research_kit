from __future__ import annotations

import json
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
from scripts.game_data import sprite_crops
from scripts.game_data.fbx_normalize import FBX_CONTENT_SCHEMA, FBX_VARIANT_SCHEMA
from scripts.webui.assets.obj_geometry import obj_has_drawable_faces
from scripts.game_data.extraction.unity_overlay import asset_map_containers
from scripts.webui.assets.fbx_root import read_fbx_root_names, read_fbx_root_names_from_bytes
from scripts.game_data.unity_store import open_store_if_present
from scripts.webui.assets.fbx_cache import FbxMetadataCache, read_fbx_metadata
from scripts.common import (
    path_id_export_base_stem,
    path_id_export_path_id,
    rel_path,
    rel_requires_path_id_export_name,
)

ANIMATOR_FBX_PREFIX = "Unity/Animator/"
#: The converted-media type whose models are Unity store rows, not loose files.
STORED_MODEL_TYPE = "Animator"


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
    if enabled("_MATCAP_ON", "_UseMatcap") and "_EyeTintColor" in colors:
        npr["eye"] = vector("_EyeTintColor")
        npr["matcap"] = [*vector("_MatcapColor", "rgba"), scalar("_MatcapNormalScale", 1)]
        if enabled("_EYE_HIGHLIGHT", "_EyeHighLight"):
            npr["glint"] = vector("_EyeHighLightColor")
            npr["scatter"] = vector("_EyeScatteringColor")
    # A back-face shell would expose the inside of double-sided clothing.
    if (scalar("_Cull") == 2 and scalar("_EnableOutline") > 0.5 and scalar("_OutlineWidth") > 0
            and scalar("_IsChildMaterial") < 0.5
            and not any(str(name).lower() == "characteroutline" for name in disabled_passes)):
        npr["outline"] = [scalar("_OutlineWidth"), scalar("_OutlineOffsetZ"),
                          scalar("_OutlineColorBrightness", 0.5), scalar("_OutlineColorSaturation", 1)]
        if "_OUTLINE_MASK" in keywords and max(scalar("_EnableOutlineMask"), scalar("_UseOutlineMask")) > 0.5:
            npr["outlineMask"] = True
    return npr


def _material_blend(material_payload: dict, texture_refs: list[dict] | None = None) -> dict | None:
    """Preview appearance, including opaque tint and enabled avatar/emission.

    ``q`` render queue, ``src``/``dst`` Unity ``BlendMode`` enum values
    (1 One, 5 SrcAlpha, 10 OneMinusSrcAlpha...; ``dst`` 1 is additive, the
    usual light effect), ``zw`` depth write, ``clip`` alpha-test threshold,
    ``cull`` Unity ``CullMode`` and ``tint`` the base/effect colour as RGBA.
    ``avatar`` holds the three CharacterNPR customization colours; its base
    map is a channel mask, not an RGB albedo. ``emission`` is an enabled colour
    times brightness, with an optional resolved emission map. These are static
    preview inputs, not a reproduction of the game's lighting or bloom.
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
    if transparent:
        blend["src"] = int(floats.get("_SrcBlend", 5))
        blend["dst"] = int(floats.get("_DstBlend", 10))
        blend["zw"] = int(zwrite)
    tint = colors.get("_TintColor") or colors.get("_BaseColor") or colors.get("_Color")
    if isinstance(tint, dict):
        rgba = [round(float(tint.get(c, 1.0)), 4) for c in "rgba"]
        if transparent or rgba != [1.0, 1.0, 1.0, 1.0]:
            blend["tint"] = rgba

    avatar_colors = [colors.get(slot) for slot in (
        "_CustomizeBaseColor", "_CustomizeBaseTintColor", "_CustomizeAddTintColor",
    )]
    if "_CUSTOMIZE_AVATAR" in keywords and all(isinstance(color, dict) for color in avatar_colors):
        blend["avatar"] = [[round(float(color.get(c, 1.0)), 4) for c in "rgb"] for color in avatar_colors]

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

    if not transparent and clip is None and len(blend) == 1:
        return None
    cull = floats.get("_Cull", floats.get("_CullMode"))
    if cull is not None:
        blend["cull"] = int(cull)
    return blend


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
    for rel, relation in sorted(relations.items()):
        prefix = next((prefix for prefix in prefixes if rel.startswith(prefix)), None)
        if prefix is None:
            continue
        name = rel[len(prefix):]
        payload = json.loads(store.read_bytes("Material", name).decode("utf-8"))
        blend = _material_blend(payload, relation.get("textures", []))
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
    pending_stored_models = (
        sprite_store.rows(STORED_MODEL_TYPE) if sprite_store is not None and include_models else []
    )
    stored_model_names = {row.name for row in pending_stored_models}
    # Export names drop prefab paths. Keep each model's exact type/PathID
    # container memberships, including shared Mesh objects.
    model_containers = asset_map_containers(export_root, (STORED_MODEL_TYPE, "Mesh")) if include_models else {}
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

    def add_stored_models() -> None:
        total = len(pending_stored_models)
        started = last_progress = time.monotonic()
        if total >= 1000:
            print(f"[assets:models] scanning {total} stored models", flush=True)
        for completed, row in enumerate(pending_stored_models, 1):
            asset_rel = f"{ASSET_SOURCE_UNITY}/{STORED_MODEL_TYPE}/{row.name}"
            stored_sha_by_rel[asset_rel] = row.sha256
            add_asset_file(
                source=ASSET_SOURCE_UNITY,
                source_root=Path(ASSET_SOURCE_UNITY),
                path=Path(ASSET_SOURCE_UNITY, STORED_MODEL_TYPE, row.name),
                stored_row=row,
            )
            now = time.monotonic()
            if total >= 1000 and (completed == total or now - last_progress >= 15):
                hits = fbx_cache.hits if fbx_cache is not None else 0
                print(f"[assets:models] {completed}/{total}; persistent cache hits={hits}; {now-started:.1f}s", flush=True)
                last_progress = now
        pending_stored_models.clear()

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
                        fbx_data = sprite_store.read_bytes(STORED_MODEL_TYPE, stored_row.name) if stored_row is not None else path.read_bytes()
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
            unity_type = "Mesh" if asset_rel.startswith("Unity/Mesh/") else STORED_MODEL_TYPE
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
                and base_dir.relative_to(source_root).parts[0] >= STORED_MODEL_TYPE
            ):
                add_stored_models()
            stored_dir = models_here and base_dir == source_root / STORED_MODEL_TYPE
            for filename in filenames:
                if stored_dir and filename in stored_model_names:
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

    for source, _source_root in material_roots if include_models else ():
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
            blend = _material_blend(material_payload, resolved_texture_refs)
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
