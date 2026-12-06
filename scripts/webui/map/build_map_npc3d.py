#!/usr/bin/env python3
"""Publish Map-owned 3D NPC placement and LOD model sidecars for scene3d.

Resolves authored NPC placements per gameplay level from:
* ``Json/GameplayConfig/NpcProxyTable.json`` (exact world ``position``, ``rotation``,
  ``scale``, ``levelId``, and ``envTalkIds``);
* ``Json/GameplayConfig/NpcProxyExDataTable.json`` (exact ``missionId``, ``dialogId``,
  and per-mission ``envTalkIds``);
* ``webui/data/map_recovery/maps/<levelId>.json`` ``kind == "npc"`` markers
  (``WorldEntityRegistry`` ``npcProxyBriefInfos`` and mission map pins).

Joins each NPC identity through ``NpcInfoTable``, ``NpcTemplateGroupTable``,
``NpcTable``, and ``NpcPrefabCorrespondingCharTable`` to
``Json/NPC/PrefabInfo/<templateId>.json`` and the exported ``Unity/Mesh/S_npc_*``
and ``Unity/Mesh/S_actor_*`` LOD0-LOD3 meshes plus ``Material`` / ``Texture2D``
surface bindings.

Outputs under ``webui/data/map_recovery/npc3d/``:
* ``index.json``: shared mesh table, material table, template LOD draw table, and
  per-level counts;
* ``<levelId>.json``: placed NPC instances with precomputed exported-OBJ-frame
  column-major 4x4 matrices (``S * T(pos) * Ry(yaw) * Rx(-90 deg) * Scale * S``).

    python -m scripts.webui.map.build_map_npc3d
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import math
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import quote

if __package__ in {None, ""}:
    raise SystemExit("Run this maintained entry point as: python -m scripts.webui.map.build_map_npc3d")

from scripts.common import EXPORT_LAYOUT, OUT_DIR, read_json, write_canonical_json
from scripts.game_data.fbx_binary import (
    deform_obj_with_skin_clusters,
    extract_fbx_mesh_bindings,
    extract_fbx_posed_scene,
)
from scripts.game_data.unity_store import UnityObjectStore
from scripts.source_paths import ExportLayout
from scripts.webui.localization import HOTFIX_TABLE, localize
from scripts.webui.map.scene3d_common import (
    clean_text as _clean_text,
    count_obj_submeshes as _count_obj_submeshes,
    count_obj_vertices as _count_obj_vertices,
    pid_hex as _pid_hex,
    srgb_to_linear as _srgb_to_linear,
)

SCHEMA = "endfield.webui.map-npc3d.v1"
DEFAULT_OUTPUT = OUT_DIR / "map_recovery" / "npc3d"
POSED_POSE_VERSION = "bip001-relaxed-v1"
RELAXED_BIP001_POSE: dict[str, tuple[float, float, float]] = {
    "Bip001_L_Clavicle": (0.0, 5.0, 0.0),
    "Bip001_R_Clavicle": (0.0, -5.0, 0.0),
    "Bip001_L_UpperArm": (0.0, 68.0, -6.0),
    "Bip001_R_UpperArm": (0.0, -68.0, -6.0),
    "Bip001_L_Forearm": (0.0, 4.0, -14.0),
    "Bip001_R_Forearm": (0.0, -4.0, -14.0),
}
PID_FILE_RE = re.compile(r"^(.*)_p([0-9A-F]{16})\.(obj|png)$", re.IGNORECASE)
LOD_STEM_RE = re.compile(r"^(.*)_lod([0-3])$", re.IGNORECASE)
MISSION_PREFIX_RE = re.compile(r"^([a-z]+\d+m\d+(?:d\d+)?)", re.IGNORECASE)
ACTOR_MESH_PART_RE = re.compile(
    r"^s_(?:actor|npc_major|npc)_([a-z0-9_]+?)_((?:body|cloth|clothshadowless|face|hair|iris|eye|eyebrow|eyelid|brow|lash|fur|furcard|acc|hat|coat|skirt|shoe|tail|ear|horn|glasses|mask|cape|wing)[a-z0-9_]*?)_lod([0-3])$",
    re.IGNORECASE,
)
ANIMAL_MESH_RE = re.compile(r"^s_npc_animal_([a-z0-9]+?)_(.+?)_lod([0-3])$", re.IGNORECASE)
MONSTER_BOSS_MESH_RE = re.compile(r"^s_monster_boss_([a-z0-9]+?)_(.+?)_lod([0-3])$", re.IGNORECASE)
EXCLUDED_ACTOR_TOKENS = ("hairshadow", "eyeshadow", "shadowproxy", "vfx", "fx", "collider", "bound", "proxy", "outline", "weapon", "skill", "4x")
ACTOR_SLUG_ALIASES: dict[str, str] = {
    "adaxier": "ardashir",
    "georege": "giovanni",
    "laotuoshou": "livstockhs",
    "livstock_hs": "livstockhs",
    "livstock": "livstockhs",
}

# Squared screen-size bands (s = size / (dist * tan(fov/2)), size ~ 1.8 m, fov = 60 deg):
# lod0 < ~20 m, lod1 20..42 m, lod2 42..85 m, lod3 85..150 m (culled beyond 150 m).
NPC_LOD_BANDS: dict[int, tuple[float, float]] = {
    0: (-1.0, 0.024),
    1: (0.024, 0.0055),
    2: (0.0055, 0.0013),
    3: (0.0013, 0.0004),
}

BASE_SLOTS = ("_BaseColorMap", "_BaseMap", "_MainTex")
NORMAL_SLOTS = ("_NormalMap", "_BumpMap", "_SplitNormalMap")
EMISSIVE_SLOTS = ("_EmissiveMap", "_EmissionMap")


def _npc_world_matrix(
    x: float,
    y: float,
    z: float,
    yaw_deg: float,
    sx: float = 1.0,
    sy: float = 1.0,
    sz: float = 1.0,
    y_up: bool = False,
) -> list[float]:
    """Column-major world matrix in exported-OBJ frame (conjugated by ``S = diag(-1, 1, 1)``).

    Static exported character/NPC OBJs have local +Z = up, local -Y = forward (``y_up=False``).
    FBX-posed OBJs deformed with ``to_root_space=True`` have local +Y = up, local +Z = forward (``y_up=True``).
    ``det3(S * M * S) > 0`` preserves counter-clockwise face winding.
    """
    rad = math.radians(float(yaw_deg))
    c = math.cos(rad)
    s = math.sin(rad)
    if y_up:
        # In Unity world space, M = T(x,y,z) * Ry(yaw) * diag(sx, sy, sz)
        m = [
            c * sx, 0.0, -s * sx, 0.0,
            0.0, sy, 0.0, 0.0,
            s * sz, 0.0, c * sz, 0.0,
            x, y, z, 1.0,
        ]
    else:
        # In Unity world space, M = T(x,y,z) * Ry(yaw) * Rx(-90 deg) * diag(sx, sy, sz)
        m = [
            c * sx, 0.0, -s * sx, 0.0,
            -s * sy, 0.0, -c * sy, 0.0,
            0.0, sz, 0.0, 0.0,
            x, y, z, 1.0,
        ]
    # Conjugate by S = diag(-1, 1, 1): negate (row==0) ^ (col==0)
    for col in range(4):
        for row in range(4):
            if (row == 0) != (col == 0):
                m[col * 4 + row] = -m[col * 4 + row]
    return [round(v, 5) for v in m]


def _load_i18n(table_dir: Path, lang: str, hotfixes: dict[str, Any]) -> dict[str, str]:
    raw = read_json(table_dir / f"I18nTextTable_{lang}.json") or {}
    loc = localize(raw, hotfixes, lang) if isinstance(raw, dict) else {}
    return {str(k): _clean_text(v) for k, v in loc.items() if v}


def _resolve_i18n_node(node: Any, cn: dict[str, str], en: dict[str, str]) -> dict[str, str]:
    if isinstance(node, str) and node.strip():
        t = _clean_text(node)
        return {"zh": t, "en": t}
    if not isinstance(node, dict):
        return {}
    direct = _clean_text(node.get("text") or "")
    tid = node.get("id")
    if tid in (None, "", 0, "0"):
        return {"zh": direct, "en": direct} if direct else {}
    key = str(tid)
    zh = cn.get(key) or direct
    en_txt = en.get(key) or zh
    out: dict[str, str] = {}
    if zh:
        out["zh"] = zh
    if en_txt:
        out["en"] = en_txt
    return out


class _NpcAssetCatalog:
    def __init__(self, layout: ExportLayout, posed_dir: Path | None = None) -> None:
        self.layout = layout
        self.store = UnityObjectStore.for_export(layout.root)
        self.mesh_dir = layout.unity_type_dir("Mesh")
        self.posed_dir = posed_dir
        self._posed_version_ok = False
        if posed_dir is not None:
            ver_file = posed_dir / ".pose_version"
            if ver_file.is_file() and ver_file.read_text(encoding="utf-8").strip() == POSED_POSE_VERSION:
                self._posed_version_ok = True
        # Index Mesh OBJs: stem_without_lod -> {lod: filename} and all candidate filenames per (stem, lod)
        self.lod_meshes: dict[str, dict[int, str]] = defaultdict(dict)
        self.lod_mesh_cands: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
        self._obj_vcount_cache: dict[str, int] = {}
        self.actor_parts: dict[str, dict[str, dict[int, str]]] = defaultdict(lambda: defaultdict(dict))
        self.actor_part_prefix: dict[tuple[str, str], str] = {}
        self.animal_parts: dict[str, dict[str, dict[int, str]]] = defaultdict(lambda: defaultdict(dict))
        self.boss_parts: dict[str, dict[str, dict[int, str]]] = defaultdict(lambda: defaultdict(dict))
        if self.mesh_dir.is_dir():
            for path in sorted(self.mesh_dir.iterdir(), key=lambda p: p.name):
                m = PID_FILE_RE.match(path.name)
                if not m or m.group(3).lower() != "obj":
                    continue
                stem = m.group(1)
                low = stem.lower()
                if "_gpu_" in low or "_simplified" in low:
                    continue
                lm = LOD_STEM_RE.match(stem)
                if lm:
                    part_stem = lm.group(1).lower()
                    lod = int(lm.group(2))
                    self.lod_meshes[part_stem].setdefault(lod, path.name)
                    self.lod_mesh_cands[part_stem][lod].append(path.name)
                    am = ACTOR_MESH_PART_RE.match(stem)
                    if am:
                        actor_slug = am.group(1).lower()
                        part_key = am.group(2).lower()
                        # Ignore generic modular body-type prefixes (gentleman/lady/girl/boy/etc.) which use PrefabInfo.renders
                        if actor_slug not in {"gentleman", "genteleman", "lady", "girl", "boy", "fatty", "fattym", "strong", "strongm", "grand", "grandf", "grandm", "kids", "kidm", "general", "common", "prop", "shared"}:
                            if not any(tok in part_key for tok in EXCLUDED_ACTOR_TOKENS) and part_key != "hs_01":
                                # Prefer s_actor_ over s_npc_major_ over s_npc_ when same slug+part exists
                                pfx = part_stem[: -(len(part_key) + 1)]
                                cur_pfx = self.actor_part_prefix.get((actor_slug, part_key))
                                if cur_pfx is None or (pfx.startswith("s_actor_") and not cur_pfx.startswith("s_actor_")):
                                    self.actor_part_prefix[(actor_slug, part_key)] = pfx
                                    self.actor_parts[actor_slug][part_key] = {}
                                if self.actor_part_prefix.get((actor_slug, part_key)) == pfx:
                                    self.actor_parts[actor_slug][part_key].setdefault(lod, path.name)
                    anm = ANIMAL_MESH_RE.match(stem)
                    if anm:
                        aslg = anm.group(1).lower()
                        if not any(tok in part_stem for tok in EXCLUDED_ACTOR_TOKENS):
                            self.animal_parts[aslg][part_stem].setdefault(lod, path.name)
                    bm = MONSTER_BOSS_MESH_RE.match(stem)
                    if bm:
                        bslg = bm.group(1).lower()
                        if not any(tok in part_stem for tok in EXCLUDED_ACTOR_TOKENS):
                            self.boss_parts[bslg][part_stem].setdefault(lod, path.name)
                else:
                    self.lod_meshes[low].setdefault(0, path.name)

        # Index Animator FBXs for exact bindings and relaxed standing pose baking
        self.anim_fbx_by_name: dict[str, str] = {}
        for glob_pat in ("chr_*_postmodel*.fbx", "P_npc_major_*.fbx"):
            for row in self.store.rows("Animator", glob_pat):
                oname = str(row.object_name or "").strip().lower()
                rname = str(row.name or "")
                if oname and rname.lower().endswith(".fbx") and oname not in self.anim_fbx_by_name:
                    self.anim_fbx_by_name[oname] = rname

        # Index Texture2D PNGs by PathID and by casefolded stem
        self.tex_by_pid: dict[str, str] = {}
        self.tex_by_stem: dict[str, str] = {}
        tex_dir = layout.unity_type_dir("Texture2D")
        if tex_dir.is_dir():
            for path in sorted(tex_dir.iterdir(), key=lambda p: p.name):
                m = PID_FILE_RE.match(path.name)
                if not m or m.group(3).lower() != "png":
                    continue
                self.tex_by_pid.setdefault(m.group(2).upper(), path.name)
                self.tex_by_stem.setdefault(m.group(1).lower(), path.name)

        # Index NPC/Actor Material names in Unity.sqlite via public prefix globs
        self.mat_docs_by_name: dict[str, str] = {}
        self.mat_family_index: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for glob_pat in ("M_npc_*", "M_actor_*", "MI_npc_*", "M_monster_*"):
            for row in self.store.rows("Material", glob_pat):
                obj_name = str(row.object_name)
                if "_GPU_" in obj_name:
                    continue
                low = obj_name.lower()
                self.mat_docs_by_name.setdefault(low, str(row.name))
                toks = [t for t in low.split("_") if t not in {"m", "mi", "npc", "actor", "lod"}]
                if len(toks) >= 2:
                    self.mat_family_index[f"{toks[0]}_{toks[1]}"].append((low, str(row.name)))
                    if len(toks) >= 3:
                        self.mat_family_index[f"{toks[0]}_{toks[2]}"].append((low, str(row.name)))

        self.meshes: list[dict[str, Any]] = []
        self._mesh_idx: dict[str, int] = {}
        self._mesh_submeshes: dict[int, int] = {}
        self.materials: list[dict[str, Any]] = []
        self._mat_idx: dict[str, int] = {}

    def _count_submeshes(self, filename: str, custom_path: Path | None = None) -> int:
        return _count_obj_submeshes(custom_path if custom_path is not None else (self.mesh_dir / filename))

    def intern_mesh(self, filename: str, tier: str = "conditional", rel_override: str | None = None, custom_path: Path | None = None) -> tuple[int, int]:
        rel = rel_override if rel_override is not None else f"Unity/Mesh/{filename}"
        idx = self._mesh_idx.get(rel)
        if idx is not None:
            return idx, self._mesh_submeshes.get(idx, 1)
        idx = len(self.meshes)
        sub_cnt = self._count_submeshes(filename, custom_path=custom_path)
        self._mesh_idx[rel] = idx
        self._mesh_submeshes[idx] = sub_cnt
        self.meshes.append({"rel": rel, "tier": tier, "submeshes": sub_cnt})
        return idx, sub_cnt

    def _read_mat_appearance(self, doc_name: str, label: str, tier: str) -> dict[str, Any]:
        payload = self.store.read_json("Material", doc_name) or {}
        saved = payload.get("m_SavedProperties") or {}
        tex_envs = saved.get("m_TexEnvs") or {}
        floats = saved.get("m_Floats") or {}
        colors = saved.get("m_Colors") or {}
        keywords = set(payload.get("m_ValidKeywords") or [])
        keywords.update(str(payload.get("m_ShaderKeywords") or "").split())

        textures: dict[str, Any] = {}
        use_mg = "_METALLICSPECGLOSSMAP" in keywords or float(floats.get("_UseMetallicGlossMap") or 0.0) > 0.5
        slot_pairs: tuple[tuple[str, tuple[str, ...]], ...] = (
            ("base", BASE_SLOTS),
            *((("mro", ("_MetallicGlossMap",)),) if use_mg else ()),
            ("normal", NORMAL_SLOTS),
            ("emissive", EMISSIVE_SLOTS),
        )
        for out_key, slots in slot_pairs:
            for slot in slots:
                env = tex_envs.get(slot) or {}
                tex = env.get("m_Texture") or {}
                pid = tex.get("m_PathID")
                if tex.get("IsNull") or not pid:
                    continue
                fname = self.tex_by_pid.get(_pid_hex(int(pid)))
                if fname:
                    scale = env.get("m_Scale") or {}
                    offset = env.get("m_Offset") or {}
                    t_entry: dict[str, Any] = {"slot": slot, "rel": f"Unity/Texture2D/{fname}", "tier": "direct"}
                    st = [
                        float(scale.get("X", 1.0)),
                        float(scale.get("Y", 1.0)),
                        float(offset.get("X", 0.0)),
                        float(offset.get("Y", 0.0)),
                    ]
                    if st != [1.0, 1.0, 0.0, 0.0]:
                        t_entry["st"] = [round(v, 5) for v in st]
                    textures[out_key] = t_entry
                    break
        bc = colors.get("_BaseColor") or colors.get("_Color")
        base_color = (
            [round(_srgb_to_linear(float(bc.get(c, 1.0))), 4) for c in "rgb"] + [round(float(bc.get("a", 1.0)), 4)]
            if isinstance(bc, dict)
            else [1.0, 1.0, 1.0, 1.0]
        )
        low_lbl = label.lower()
        is_card_or_double = any(t in low_lbl for t in ("hair", "lash", "brow", "fur", "cloth"))
        has_alpha_clip = (
            "_ALPHATEST_ON" in keywords
            or any(float(floats.get(f) or 0.0) >= 0.5 for f in ("_AlphaClip", "_AlphaTest", "_EnableAlphaTest"))
        )
        has_mg_tex = "mro" in textures
        cull_raw = floats.get("_CullMode") if "_CullMode" in floats else floats.get("_Cull")
        cull_val = 0 if is_card_or_double else (int(round(float(cull_raw))) if cull_raw is not None else 0)
        is_iris = "iris" in low_lbl or ("eye" in low_lbl and "eyebrow" not in low_lbl and "eyelid" not in low_lbl)
        is_face_or_skin = any(t in low_lbl for t in ("face", "body", "skin", "brow", "eyelid")) and not is_iris
        is_hair = "hair" in low_lbl and not is_face_or_skin
        part_kind = 3 if is_iris else (1 if is_face_or_skin else (2 if is_hair else 0))
        raw_spec = float(floats.get("_Specular", 0.0 if is_face_or_skin else 0.75))
        raw_smooth = float(floats.get("_Smoothness", 0.5))
        if has_mg_tex:
            smooth_out = max(0.05, min(1.0, raw_smooth))
            # In CharacterNPR with _METALLICSPECGLOSSMAP, _MetallicGlossMap.r is the metalness mask;
            # the scalar _Metallic is often stored as 0.0 as the unmapped fallback.
            raw_met = float(floats.get("_Metallic", 0.0))
            metal_out = raw_met if raw_met > 0.05 else 1.0
        else:
            if is_iris:
                smooth_out = 0.88
            elif is_face_or_skin and raw_spec < 0.05:
                smooth_out = 0.18
            else:
                smooth_out = max(0.12, min(0.55, raw_smooth))
            metal_out = max(0.0, min(1.0, float(floats.get("_Metallic", 0.0))))
        sh_brt = max(0.25, min(0.9, float(floats.get("_ShadowColorBrightness", 0.58))))
        sh_sat = max(0.8, min(1.8, float(floats.get("_ShadowColorSaturation", 1.35 if is_face_or_skin else 1.15))))
        if is_iris:
            spec_scale = 1.25
        elif is_face_or_skin and raw_spec < 0.05:
            spec_scale = 0.08
        elif is_hair:
            spec_scale = 0.55
        else:
            spec_scale = max(0.25, min(1.2, raw_spec if raw_spec > 0.01 else 0.75))
        out: dict[str, Any] = {
            "name": label,
            "tier": tier,
            "look": "lit",
            "layout": 4,
            "blend": "alphaTest" if has_alpha_clip else "opaque",
            "cull": cull_val,
            "RoughnessMin": 0.0,
            "RoughnessMax": round(smooth_out, 4),
            "Metallic": round(metal_out, 4),
            "OcclusionStrength": round(float(floats.get("_OcclusionStrength", 1.0)), 4) if has_mg_tex else 1.0,
            "baseColor": base_color,
            "nprShadow": [round(sh_brt, 3), round(sh_sat, 3), part_kind, round(spec_scale, 3)],
        }
        if ("_EMISSION" in keywords or float(floats.get("_UseEmission") or 0.0) > 0.5) and "emissive" in textures:
            em_c = colors.get("_EmissionColor") or colors.get("_EmissiveColor")
            if isinstance(em_c, dict):
                brt = float(floats.get("_EmissionBrightness", 1.0))
                er = _srgb_to_linear(float(em_c.get("r", 0.0))) * brt
                eg = _srgb_to_linear(float(em_c.get("g", 0.0))) * brt
                eb = _srgb_to_linear(float(em_c.get("b", 0.0))) * brt
                if er > 0.0 or eg > 0.0 or eb > 0.0:
                    out["emission"] = "map"
                    out["emissiveColor"] = [round(er, 5), round(eg, 5), round(eb, 5), 1.0]
        if out["blend"] == "alphaTest":
            out["clip"] = round(float(floats.get("_AlphaClipThreshold", floats.get("_Cutoff", 0.35))), 4)
        if isinstance(floats.get("_NormalScale"), (int, float)):
            out["NormalScale"] = round(float(floats["_NormalScale"]), 4)
        avatar_colors = [colors.get(s) for s in ("_CustomizeBaseColor", "_CustomizeBaseTintColor", "_CustomizeAddTintColor")]
        if "_CUSTOMIZE_AVATAR" in keywords and all(isinstance(c, dict) for c in avatar_colors):
            out["avatar"] = [[round(float(c.get(ch, 1.0)), 4) for ch in "rgb"] for c in avatar_colors]
        if textures:
            out["textures"] = textures
        return out

    def resolve_part_material(self, part_stem: str) -> int:
        low = part_stem.lower()
        key_Core = low[2:] if low.startswith("s_") else low
        cached = self._mat_idx.get(key_Core)
        if cached is not None:
            return cached

        doc_name: str | None = None
        mat_tier = "conditional"
        cands = [
            f"m_{key_Core}",
            f"m_{key_Core.replace('_body_', '_cloth_')}",
            re.sub(r"_[0-9]{2}$", "_01", f"m_{key_Core}"),
            re.sub(r"_[0-9]{2}$", "_01", f"m_{key_Core.replace('_body_', '_cloth_')}"),
        ]
        if key_Core.startswith("actor_") or key_Core.startswith("npc_major_"):
            # Map eyebrow_l_01 / eyebrow_r_01 / eyebrow_01 -> brow_01 / face_01; fur/furcard/clothshadowless -> fur_01 / cloth_01 / hair_01
            pfx_a = "m_actor_" if key_Core.startswith("actor_") else "m_npc_major_"
            rest_full = key_Core[len("actor_") :] if key_Core.startswith("actor_") else key_Core[len("npc_major_") :]
            parts_a = rest_full.split("_")
            if len(parts_a) >= 2:
                slug_a = parts_a[0]
                rest_a = "_".join(parts_a[1:])
                if "eyebrow" in rest_a or "brow" in rest_a or "eyelid" in rest_a:
                    cands.extend([f"{pfx_a}{slug_a}_brow_01", f"{pfx_a}{slug_a}_face_01"])
                elif "fur" in rest_a or "tail" in rest_a:
                    cands.extend([f"{pfx_a}{slug_a}_fur_01", f"{pfx_a}{slug_a}_hair_01", f"{pfx_a}{slug_a}_cloth_01"])
                elif "clothshadowless" in rest_a:
                    cands.extend([f"{pfx_a}{slug_a}_cloth_01", f"{pfx_a}{slug_a}_cloth_02"])
                elif "eye" in rest_a:
                    cands.extend([f"{pfx_a}{slug_a}_iris_01", f"{pfx_a}{slug_a}_face_01"])
                if pfx_a == "m_npc_major_":
                    cands.extend([f"m_npc_{slug_a}_{rest_a}", f"m_actor_{slug_a}_{rest_a}"])
        for cand in cands:
            if cand in self.mat_docs_by_name:
                doc_name = self.mat_docs_by_name[cand]
                break

        if doc_name is None and key_Core.startswith("npc_"):
            toks = key_Core.split("_")
            # e.g. npc_boy_body_efengineer_a_01 -> boy + efengineer, or boy + hair
            if len(toks) >= 4:
                gender, part_kind, career = toks[1], toks[2], toks[3]
                fam_cands = self.mat_family_index.get(f"{gender}_{career}", [])
                if not fam_cands and part_kind in {"hair", "face", "iris", "body"}:
                    fam_cands = [
                        row for row in self.mat_family_index.get(f"{gender}_{part_kind}", [])
                        if "common" in row[0]
                    ]
                if fam_cands:
                    doc_name = fam_cands[0][1]

        if doc_name is not None:
            mat_row = self._read_mat_appearance(doc_name, f"M_{key_Core}", mat_tier)
        else:
            # Direct diffuse texture fallback
            tex_cands = [
                f"t_{key_Core}_d",
                f"t_{key_Core.replace('_body_', '_cloth_')}_d",
            ]
            tex_file = next((self.tex_by_stem[tc] for tc in tex_cands if tc in self.tex_by_stem), None)
            mat_row = {
                "name": f"M_{key_Core}",
                "tier": "conditional" if tex_file else "structuralOnly",
                "look": "lit",
                "layout": 0,
                "blend": "opaque",
                "RoughnessMin": 0.58,
                "RoughnessMax": 0.85,
                "Metallic": 0.04,
                "baseColor": [1.0, 1.0, 1.0, 1.0] if tex_file else [0.78, 0.76, 0.73, 1.0],
            }
            if tex_file:
                mat_row["textures"] = {"base": {"slot": "_BaseMap", "rel": f"Unity/Texture2D/{tex_file}", "tier": "conditional"}}

        idx = len(self.materials)
        self._mat_idx[key_Core] = idx
        self.materials.append(mat_row)
        return idx

    def resolve_exact_material(self, mat_name: str, fallback_stem: str) -> int:
        low = mat_name.strip().lower()
        if low:
            cache_k = f"exact:{low}"
            cached = self._mat_idx.get(cache_k)
            if cached is not None:
                return cached
            doc_name = self.mat_docs_by_name.get(low)
            if doc_name is not None:
                mat_row = self._read_mat_appearance(doc_name, mat_name.strip(), "exact")
                idx = len(self.materials)
                self._mat_idx[cache_k] = idx
                self.materials.append(mat_row)
                return idx
        return self.resolve_part_material(fallback_stem)

    def _obj_vertex_count(self, filename: str) -> int:
        cached = self._obj_vcount_cache.get(filename)
        if cached is not None:
            return cached
        cnt = _count_obj_vertices(self.mesh_dir / filename)
        self._obj_vcount_cache[filename] = cnt
        return cnt

    def _pick_matching_lod_obj(self, part_stem: str, lod: int, expected_vcount: int) -> str | None:
        cands = self.lod_mesh_cands.get(part_stem, {}).get(lod)
        if not cands:
            return None
        if len(cands) == 1 or expected_vcount <= 0:
            return cands[0]
        for fn in cands:
            if self._obj_vertex_count(fn) == expected_vcount:
                return fn
        return cands[0]

    def build_fbx_posed_draws(self, fbx_key: str, safe_prefix: str) -> tuple[list[list[Any]], bool]:
        """Extract exact FBX mesh-to-material bindings and bake relaxed standing pose OBJs."""
        fbx_row_name = self.anim_fbx_by_name.get(fbx_key.lower())
        if not fbx_row_name or self.posed_dir is None:
            return [], False
        try:
            raw_fbx = self.store.read_bytes("Animator", fbx_row_name)
        except KeyError:
            return [], False
        bindings = extract_fbx_mesh_bindings(raw_fbx)
        if not bindings:
            return [], False
        part_lods: dict[str, dict[int, str]] = {}
        part_mats: dict[str, list[str]] = {}
        for b in bindings:
            mname = str(b.get("name") or "").strip()
            low_m = mname.lower()
            if not mname or any(tok in low_m for tok in EXCLUDED_ACTOR_TOKENS):
                continue
            lm = LOD_STEM_RE.match(mname)
            if not lm:
                continue
            p_stem = lm.group(1).lower()
            lod = int(lm.group(2))
            fname = self._pick_matching_lod_obj(p_stem, lod, int(b.get("vertexCount") or 0))
            if not fname:
                continue
            part_lods.setdefault(p_stem, {})[lod] = fname
            raw_mats = [str(x).strip() for x in (b.get("materials") or []) if str(x).strip()]
            if raw_mats and (lod == 0 or p_stem not in part_mats):
                part_mats[p_stem] = raw_mats
        if not part_lods:
            return [], False

        posed_scene = extract_fbx_posed_scene(
            raw_fbx,
            use_anim_frame0=False,
            bone_local_rot_deg=RELAXED_BIP001_POSE,
        )
        if int(posed_scene.get("matchedBoneCount") or 0) < 2:
            return [], False
        fbx_mesh_by_name = {
            str(m.get("name") or "").strip().lower(): m
            for m in (posed_scene.get("meshes") or [])
            if m.get("skinClusters")
        }
        self.posed_dir.mkdir(parents=True, exist_ok=True)
        safe_pfx = re.sub(r"[^a-z0-9_+.-]+", "_", safe_prefix.lower())
        draws: list[list[Any]] = []
        posed_any = False
        for p_stem in sorted(part_lods):
            lmap = part_lods[p_stem]
            avail = sorted(lmap.keys())
            mat_names = part_mats.get(p_stem) or []
            for pos_idx, lod_num in enumerate(avail):
                fname = lmap[lod_num]
                lookup_n = f"{p_stem}_lod{lod_num}"
                ment = fbx_mesh_by_name.get(lookup_n) or fbx_mesh_by_name.get(p_stem)
                if not ment:
                    continue
                posed_fname = f"{safe_pfx}__{Path(fname).stem.lower()}.obj"
                dst_path = self.posed_dir / posed_fname
                if not (self._posed_version_ok and dst_path.is_file() and dst_path.stat().st_size > 16):
                    bnds = deform_obj_with_skin_clusters(
                        self.mesh_dir / fname,
                        dst_path,
                        ment["worldMatrix"],
                        ment["skinClusters"],
                        to_root_space=True,
                        expected_vertex_count=int(ment.get("vertexCount") or 0),
                    )
                    if bnds is None or not all(math.isfinite(v) for v in bnds):
                        continue
                posed_any = True
                rel_s = f"data/map_recovery/npc3d/posed/{posed_fname}"
                mesh_idx, sub_cnt = self.intern_mesh(fname, tier="exact", rel_override=rel_s, custom_path=dst_path)
                upper = -1.0 if pos_idx == 0 else NPC_LOD_BANDS.get(lod_num, (0.024, 0.0004))[0]
                if len(avail) == 1:
                    lower = 0.0004
                elif pos_idx + 1 < len(avail):
                    lower = NPC_LOD_BANDS.get(avail[pos_idx + 1], (0.0055, 0.0004))[0]
                else:
                    lower = 0.0004
                for sub_i in range(max(1, sub_cnt)):
                    m_name = mat_names[sub_i] if sub_i < len(mat_names) else (mat_names[0] if mat_names else "")
                    mat_idx = self.resolve_exact_material(m_name, p_stem) if m_name else self.resolve_part_material(p_stem)
                    draws.append([mesh_idx, sub_i, mat_idx, lod_num, upper, lower])
        return (draws, True) if (posed_any and draws) else ([], False)

    def build_part_draws(self, part_stems: list[str]) -> list[list[Any]]:
        draws: list[list[Any]] = []
        for stem in part_stems:
            lods = self.lod_meshes.get(stem.lower())
            if not lods:
                continue
            mat_idx = self.resolve_part_material(stem)
            avail = sorted(lods.keys())
            if len(avail) == 1:
                mesh_idx, sub_cnt = self.intern_mesh(lods[avail[0]])
                for sub_i in range(max(1, sub_cnt)):
                    draws.append([mesh_idx, sub_i, mat_idx, 0, -1.0, 0.0004])
                continue
            for pos_idx, lod_num in enumerate(avail):
                mesh_idx, sub_cnt = self.intern_mesh(lods[lod_num])
                upper = -1.0 if pos_idx == 0 else NPC_LOD_BANDS.get(lod_num, (0.024, 0.0004))[0]
                if pos_idx + 1 < len(avail):
                    next_lod = avail[pos_idx + 1]
                    lower = NPC_LOD_BANDS.get(next_lod, (0.0055, 0.0004))[0]
                else:
                    lower = 0.0004
                for sub_i in range(max(1, sub_cnt)):
                    draws.append([mesh_idx, sub_i, mat_idx, lod_num, upper, lower])
        return draws

    def build_actor_draws(self, actor_slug: str) -> list[list[Any]]:
        raw_slug = actor_slug.lower()
        slug = ACTOR_SLUG_ALIASES.get(raw_slug, raw_slug)
        parts_map = self.actor_parts.get(slug)
        if not parts_map:
            # Try stripping suffix like endminmink -> endminm or andrewhq -> andrew
            for known in sorted(self.actor_parts, key=len, reverse=True):
                if slug.startswith(known) and len(known) >= 4:
                    parts_map = self.actor_parts[known]
                    slug = known
                    break
        if parts_map:
            stems = [
                f"{self.actor_part_prefix.get((slug, part_key), f's_actor_{slug}')}_{part_key}"
                for part_key in sorted(parts_map)
            ]
            return self.build_part_draws(stems)
        # Try s_npc_animal_<slug>_* (e.g. livstockhs, bat, rabbit)
        anim_map = self.animal_parts.get(slug)
        if not anim_map:
            for known in sorted(self.animal_parts, key=len, reverse=True):
                if (slug.startswith(known) or known in slug) and len(known) >= 3:
                    anim_map = self.animal_parts[known]
                    break
        if anim_map:
            return self.build_part_draws(sorted(anim_map.keys()))
        # Try s_monster_boss_<slug>_* (e.g. ruanyi)
        boss_map = self.boss_parts.get(slug)
        if boss_map:
            return self.build_part_draws(sorted(boss_map.keys()))
        return []


def build_npc3d(layout: ExportLayout = EXPORT_LAYOUT, output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    table_dir = layout.root / "game" / "Table"
    hotfixes = read_json(table_dir / HOTFIX_TABLE) or {}
    i18n_cn = _load_i18n(table_dir, "CN", hotfixes)
    i18n_en = _load_i18n(table_dir, "EN", hotfixes)
    text_table = read_json(table_dir / "TextTable.json") or {}

    def text_key_lookup(tkey: str) -> dict[str, str]:
        if not tkey or tkey not in text_table:
            return {}
        return _resolve_i18n_node(text_table[tkey], i18n_cn, i18n_en)

    npc_info = read_json(table_dir / "NpcInfoTable.json") or {}
    npc_tpl_grp = read_json(table_dir / "NpcTemplateGroupTable.json") or {}
    npc_table = read_json(table_dir / "NpcTable.json") or {}
    char_table = read_json(table_dir / "CharacterTable.json") or {}
    npc_char_map = read_json(table_dir / "NpcPrefabCorrespondingCharTable.json") or {}

    proxy_raw = read_json(layout.json_dir / "GameplayConfig" / "NpcProxyTable.json") or {}
    proxy_table: dict[str, dict[str, Any]] = proxy_raw.get("dataTable", {}) if isinstance(proxy_raw, dict) else {}
    proxy_ex_raw = read_json(layout.json_dir / "GameplayConfig" / "NpcProxyExDataTable.json") or {}
    proxy_ex_table: dict[str, list[dict[str, Any]]] = proxy_ex_raw.get("data", {}) if isinstance(proxy_ex_raw, dict) else {}

    prefab_dir = layout.json_dir / "NPC" / "PrefabInfo"
    prefab_files: dict[str, Path] = {}
    prefab_by_slug: dict[str, str] = {}
    if prefab_dir.is_dir():
        for p in sorted(prefab_dir.glob("*.json")):
            if p.name.lower() != "manifest.json":
                stem_l = p.stem.lower()
                prefab_files[stem_l] = p
                # Index named special NPCs (e.g. npc_spl_andrew_01 -> andrew, npc_gentleman_rfg_giovanni -> giovanni)
                m_spl = re.match(r"^npc_spl_([a-z0-9]+?)(?:_\d+)?$", stem_l)
                if m_spl:
                    prefab_by_slug.setdefault(m_spl.group(1), p.stem)
                else:
                    last_tok = stem_l.rsplit("_", 1)[-1]
                    if len(last_tok) >= 4 and last_tok.isalpha() and last_tok not in {"common", "male", "female", "body", "face", "hair"}:
                        prefab_by_slug.setdefault(last_tok, p.stem)

    conv_dir = OUT_DIR / "lang" / "CN" / "conv"
    published_convs: set[str] = {p.stem for p in conv_dir.glob("*.json")} if conv_dir.is_dir() else set()

    # Load Characters catalog primary names as additional localized fallback
    char_names: dict[str, str] = {}
    char_idx_path = OUT_DIR / "lang" / "CN" / "characters" / "index.json"
    if char_idx_path.is_file():
        cidx = read_json(char_idx_path) or {}
        for rec in cidx.get("records", []):
            pname = _clean_text(rec.get("primaryName") or "")
            if pname:
                char_names[str(rec.get("id") or "").lower()] = pname
                for alias in rec.get("aliases") or []:
                    char_names.setdefault(str(alias).lower(), pname)

    posed_dir = output / "posed"
    asset_cat = _NpcAssetCatalog(layout, posed_dir=posed_dir)
    templates_out: dict[str, dict[str, Any]] = {}
    stats: Counter = Counter()

    def ensure_template(tpl_id: str) -> str | None:
        if not tpl_id:
            return None
        key = tpl_id.lower()
        if key in templates_out:
            return key if templates_out[key]["draws"] else None
        pfile = prefab_files.get(key)
        pdoc = (read_json(pfile) or {}) if pfile else {}
        scale = round(float(pdoc.get("scale") or 1.0), 4)
        renders = [str(r) for r in (pdoc.get("renders") or []) if r]
        part_ids = [str(p) for p in (pdoc.get("partNameIdList") or []) if p]
        avatar_mesh = str(pdoc.get("avatarMeshName") or "")
        char_id = str(pdoc.get("correspondingCharId") or "")
        draws: list[list[Any]] = []
        tier = "conditional"
        y_up = False

        # 1. Try exact Animator FBX (chr_*_postmodel or P_npc_major_*) for exact materials + relaxed standing pose
        fbx_cands: list[str] = []
        if char_id:
            fbx_cands.append(f"{char_id.lower()}_postmodel")
        for pid in part_ids:
            fbx_cands.append(pid.lower())
        m_spl = re.match(r"^npc_spl_([a-z0-9_]+?)(?:_(\d+))?$", key)
        if m_spl:
            raw_s = m_spl.group(1)
            al_s = ACTOR_SLUG_ALIASES.get(raw_s, raw_s)
            fbx_cands.extend([f"p_npc_major_{al_s}_01", f"p_npc_major_{al_s}hq_01", f"p_npc_major_{raw_s}_01"])
        for fc in fbx_cands:
            if fc in asset_cat.anim_fbx_by_name:
                draws, y_up = asset_cat.build_fbx_posed_draws(fc, key)
                if draws:
                    tier = "exact"
                    break

        # 2. PrefabInfo.renders (modular NPCs)
        if not draws and renders:
            draws = asset_cat.build_part_draws(renders)
        # 3. partNameIdList direct mesh stems
        if not draws and part_ids:
            s_parts = ["S_" + p[2:] if p.lower().startswith("p_") else p for p in part_ids]
            draws = asset_cat.build_part_draws(s_parts)
        # 4. Actor / Major NPC / Animal / Boss slug fallback
        if not draws:
            slug_cands: list[str] = []
            if "/Actor/" in avatar_mesh:
                slug_cands.append(avatar_mesh.rsplit("/", 1)[-1])
            elif "/Object/" in avatar_mesh:
                slug_cands.append(avatar_mesh.rsplit("/", 1)[-1])
            if char_id.startswith("chr_"):
                parts = char_id.split("_", 2)
                if len(parts) == 3:
                    slug_cands.append(parts[2])
            if m_spl:
                slug_cands.append(m_spl.group(1))
            m_obj = re.match(r"^npc_obj_([a-z0-9_]+?)(?:_\d+)?$", key)
            if m_obj:
                slug_cands.append(m_obj.group(1))
            for sc in slug_cands:
                draws = asset_cat.build_actor_draws(sc)
                if draws:
                    break
        templates_out[key] = {
            "id": tpl_id,
            "scale": scale if scale > 0 else 1.0,
            "tier": tier,
            **({"yUp": True} if y_up else {}),
            "draws": draws,
        }
        return key if draws else None

    def resolve_npc_identity(raw_id: str, override_name_key: str = "") -> tuple[str, str | None, dict[str, str], str]:
        cands = [raw_id]
        if "_" in raw_id:
            parts = raw_id.split("_")
            for k in range(len(parts) - 1, 0, -1):
                cands.append("_".join(parts[:k]))
        stripped_m = MISSION_PREFIX_RE.sub("", cands[-1]).lstrip("_")
        if stripped_m and stripped_m not in cands:
            cands.append(stripped_m)

        npc_id = raw_id
        tpl_id = ""
        tier = "exact"
        for idx_c, c in enumerate(cands):
            if c in npc_info and npc_info[c].get("templateId"):
                npc_id = c
                tpl_id = str(npc_info[c]["templateId"])
                tier = "exact" if idx_c <= 1 else "conditional"
                break
            if c in npc_tpl_grp and npc_tpl_grp[c].get("templateId"):
                npc_id = c
                tpl_id = str(npc_tpl_grp[c]["templateId"])
                tier = "exact" if idx_c <= 1 else "conditional"
                break
            if c in npc_table and npc_table[c].get("dataKey"):
                npc_id = c
                tpl_id = str(npc_table[c]["dataKey"])
                tier = "exact" if idx_c <= 1 else "conditional"
                break
            if c.lower() in prefab_files:
                npc_id = c
                tpl_id = c
                tier = "conditional"
                break
            if f"npc_{c}".lower() in prefab_files:
                npc_id = c
                tpl_id = f"npc_{c}"
                tier = "conditional"
                break
            slug_hit = prefab_by_slug.get(c.lower())
            if slug_hit:
                npc_id = c
                tpl_id = slug_hit
                tier = "conditional"
                break

        names: dict[str, str] = {}
        if override_name_key:
            names = text_key_lookup(override_name_key)
        if not names:
            for c in (npc_id, *cands):
                if c in npc_table and isinstance(npc_table[c], dict):
                    names = _resolve_i18n_node(npc_table[c].get("name"), i18n_cn, i18n_en)
                    if names:
                        break
                if c in npc_tpl_grp and isinstance(npc_tpl_grp[c], dict):
                    nkey = str(npc_tpl_grp[c].get("name") or "")
                    names = text_key_lookup(nkey)
                    if names:
                        break
        if not names and tpl_id in npc_char_map:
            cid = str(npc_char_map[tpl_id].get("correspondingCharId") or "")
            if cid in char_table:
                names = _resolve_i18n_node(char_table[cid].get("name"), i18n_cn, i18n_en)
                if cid in char_table and char_table[cid].get("engName") and "zh" in names:
                    names["en"] = _clean_text(char_table[cid]["engName"]) or names.get("en", names["zh"])
        if not names:
            for c in (npc_id, tpl_id, *cands):
                cn_hit = char_names.get(str(c).lower())
                if cn_hit:
                    names = {"zh": cn_hit, "en": cn_hit}
                    break
        if not names:
            names = {"zh": npc_id, "en": npc_id}

        tpl_key = ensure_template(tpl_id) if tpl_id else None
        return npc_id, tpl_key, names, tier

    # Group placements by gameplay levelId
    by_level: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_proxy_per_level: dict[str, set[str]] = defaultdict(set)

    # 1. Exact NpcProxyTable rows
    for proxy_id, row in sorted(proxy_table.items()):
        if not isinstance(row, dict):
            continue
        level_id = str(row.get("levelId") or "").strip()
        pos = row.get("position") or {}
        if not level_id or not all(isinstance(pos.get(k), (int, float)) for k in ("x", "y", "z")):
            continue
        px, py, pz = float(pos["x"]), float(pos["y"]), float(pos["z"])
        if px == 0.0 and py == 0.0 and pz == 0.0 and not row.get("forceLoad"):
            # Unplaced pool proxies at (0,0,0) (e.g. dynamic runner pools)
            stats["skippedOriginPoolProxies"] += 1
            continue
        rot = row.get("rotation") or {}
        yaw = float(rot.get("y") or 0.0)
        sc = row.get("scale") or {}
        sx = float(sc.get("x") or 1.0)
        sy = float(sc.get("y") or 1.0)
        sz = float(sc.get("z") or 1.0)
        override_key = ""
        if row.get("ifOverrideNpcName") and isinstance(row.get("overrideNpcNameId"), dict):
            override_key = str(row["overrideNpcNameId"].get("key") or "")

        npc_id, tpl_key, names, tier = resolve_npc_identity(proxy_id, override_key)
        tpl_row = templates_out.get(tpl_key) if tpl_key else None
        tpl_scale = tpl_row["scale"] if tpl_row else 1.0
        tpl_y_up = bool(tpl_row.get("yUp")) if tpl_row else False

        missions: list[str] = []
        dialog_ids: list[str] = []
        env_talk_ids: list[str] = [str(e) for e in (row.get("envTalkIds") or []) if e]

        mp_match = MISSION_PREFIX_RE.match(proxy_id)
        if mp_match:
            missions.append(mp_match.group(1).lower())
        for ex in proxy_ex_table.get(proxy_id, []):
            if not isinstance(ex, dict):
                continue
            mid = str(ex.get("missionId") or "").strip()
            if mid and mid not in missions:
                missions.append(mid)
            did = str(ex.get("dialogId") or "").strip()
            if did and did not in dialog_ids:
                dialog_ids.append(did)
            etd = ex.get("envTalkData") or {}
            for eid in etd.get("envTalkIds") or []:
                if eid and str(eid) not in env_talk_ids:
                    env_talk_ids.append(str(eid))

        conv_key = next((d for d in (*dialog_ids, *env_talk_ids) if d in published_convs), "")
        conv_href = f"/data/lang/CN/conv/{quote(conv_key)}.json" if conv_key else ""

        seen_proxy_per_level[level_id].add(proxy_id)
        stats["npcsTotal"] += 1
        stats["npcsWithModel" if tpl_key else "npcsCapsuleFallback"] += 1
        by_level[level_id].append({
            "id": f"npc:{proxy_id}",
            "proxyId": proxy_id,
            "npcId": npc_id,
            "template": tpl_key,
            "tier": tier,
            "name": names,
            "pos": [round(px, 3), round(py, 3), round(pz, 3)],
            "yaw": round(yaw, 2),
            "m": _npc_world_matrix(px, py, pz, yaw, sx * tpl_scale, sy * tpl_scale, sz * tpl_scale, y_up=tpl_y_up),
            "missions": missions,
            **({"dialogs": dialog_ids} if dialog_ids else {}),
            **({"envTalks": env_talk_ids} if env_talk_ids else {}),
            **({"convHref": conv_href} if conv_href else {}),
        })

    # 2. Enrich / supplement from published maps/<levelId>.json NPC markers (links markerId + mission pins)
    maps_dir = OUT_DIR / "map_recovery" / "maps"
    if maps_dir.is_dir():
        for map_path in sorted(maps_dir.glob("*.json")):
            level_id = map_path.stem
            doc = read_json(map_path) or {}
            existing_rows = by_level[level_id]
            by_proxy = {r["proxyId"]: r for r in existing_rows}
            for marker in doc.get("markers") or []:
                if marker.get("kind") != "npc":
                    continue
                ident = str(marker.get("identity") or "")
                marker_node_id = f"m:{level_id}:{ident}"
                label = str(marker.get("label") or "").strip()
                pos = marker.get("position") or {}
                if not all(isinstance(pos.get(k), (int, float)) for k in ("x", "z")):
                    continue
                mx = float(pos["x"])
                my = float(pos.get("y") or 0.0)
                mz = float(pos["z"])
                m_missions = [str(m) for m in (marker.get("missions") or []) if m]

                # Match to existing NpcProxyTable row by proxyId or close position (< 1.5 m)
                matched = by_proxy.get(ident.removeprefix("npc:")) or by_proxy.get(label)
                if matched is None:
                    for r in existing_rows:
                        if math.hypot(r["pos"][0] - mx, r["pos"][2] - mz) < 1.5:
                            matched = r
                            break
                if matched is not None:
                    matched.setdefault("markerId", marker_node_id)
                    for mm in m_missions:
                        if mm not in matched["missions"]:
                            matched["missions"].append(mm)
                    continue

                if not label:
                    continue
                npc_id, tpl_key, names, tier = resolve_npc_identity(label)
                tpl_row = templates_out.get(tpl_key) if tpl_key else None
                tpl_scale = tpl_row["scale"] if tpl_row else 1.0
                tpl_y_up = bool(tpl_row.get("yUp")) if tpl_row else False
                rot = marker.get("rotation") or {}
                yaw = float(rot.get("y") or 0.0) if isinstance(rot, dict) else 0.0
                stats["npcsTotal"] += 1
                stats["npcsFromMapMarkers"] += 1
                stats["npcsWithModel" if tpl_key else "npcsCapsuleFallback"] += 1
                existing_rows.append({
                    "id": marker_node_id,
                    "markerId": marker_node_id,
                    "proxyId": ident,
                    "npcId": npc_id,
                    "template": tpl_key,
                    "tier": "conditional",
                    "name": names,
                    "pos": [round(mx, 3), round(my, 3), round(mz, 3)],
                    "yaw": round(yaw, 2),
                    "m": _npc_world_matrix(mx, my, mz, yaw, tpl_scale, tpl_scale, tpl_scale, y_up=tpl_y_up),
                    "missions": m_missions,
                })

    output.mkdir(parents=True, exist_ok=True)
    if posed_dir.is_dir():
        (posed_dir / ".pose_version").write_text(POSED_POSE_VERSION + "\n", encoding="utf-8")
    used_templates: set[str] = set()
    levels_summary: dict[str, dict[str, Any]] = {}
    for level_id in sorted(by_level):
        npcs = by_level[level_id]
        if not npcs:
            continue
        for r in npcs:
            if r.get("template"):
                used_templates.add(r["template"])
        level_missions = sorted({m for r in npcs for m in (r.get("missions") or [])})
        write_canonical_json(output / f"{level_id}.json", {
            "schema": SCHEMA,
            "levelId": level_id,
            "npcs": npcs,
        })
        levels_summary[level_id] = {
            "count": len(npcs),
            "withModel": sum(1 for r in npcs if r.get("template")),
            "missions": level_missions,
        }

    compact_templates = {
        k: v for k, v in sorted(templates_out.items())
        if k in used_templates and v.get("draws")
    }
    index_doc = {
        "schema": SCHEMA,
        "coordinateSystem": "exported OBJ frame (Unity X negated); column-major S * T(pos) * Ry(yaw) * Rx(-90 deg) * Scale * S",
        "evidence": {
            "placement": "exact from Json/GameplayConfig/NpcProxyTable.json (position, rotation, scale) and WorldEntityRegistry npcProxyBriefInfos",
            "missionBinding": "exact from NpcProxyExDataTable.json and map markers; conditional when inferred from mission-prefixed proxyId",
            "templateJoin": "exact via NpcInfoTable / NpcTemplateGroupTable / NpcTable; conditional when stripped from scoped proxyId",
            "meshesAndMaterials": "conditional: PrefabInfo renders / Actor parts joined by stem to exported S_npc_* / S_actor_* LOD0-LOD3 OBJs and M_npc_* / M_actor_* materials; static bind-pose preview without runtime skeletal animation",
        },
        "stats": dict(sorted(stats.items())),
        "levels": levels_summary,
        "meshes": asset_cat.meshes,
        "materials": asset_cat.materials,
        "templates": compact_templates,
    }
    write_canonical_json(output / "index.json", index_doc)
    return {
        "levels": len(levels_summary),
        "npcs": stats["npcsTotal"],
        "npcsWithModel": stats["npcsWithModel"],
        "templates": len(compact_templates),
        "meshes": len(asset_cat.meshes),
        "materials": len(asset_cat.materials),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--export-root", type=Path, help="export root (default: configured)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    layout = ExportLayout(args.export_root) if args.export_root else EXPORT_LAYOUT
    summary = build_npc3d(layout, args.output)
    print(
        f"build_map_npc3d: {summary['levels']} levels, {summary['npcs']} NPCs "
        f"({summary['npcsWithModel']} with 3D LOD models across {summary['templates']} templates, "
        f"{summary['meshes']} meshes, {summary['materials']} materials)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
