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
import json
import math
from pathlib import Path
import re
import zlib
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
from scripts.game_data.streaming.init_chunk_draws import StringPathCatalog
from scripts.game_data.schemas.gameplay_config import decode_compact_gameplay_config_json
from scripts.game_data.unity_store import UnityObjectStore
from scripts.source_paths import ExportLayout
from scripts.webui.localization import HOTFIX_TABLE, localize
from scripts.webui.map.mission_conditions import eval_condition_node, mission_series_key, preview_mission_state
from scripts.webui.map.npc_idle import arm_groups, fbx_rig_info, publish_idle, publish_mounts, resolve_dialog_montages, resolve_montages
from scripts.game_data.dialog_tree import DialogTreeError, decode_dialog_tree, dialog_stage
from scripts.webui.map.scene3d_common import (
    ASSET_MAPS,
    clean_text as _clean_text,
    count_obj_submeshes as _count_obj_submeshes,
    count_obj_vertices as _count_obj_vertices,
    pid_hex as _pid_hex,
    scan_asset_map_containers,
    srgb_to_linear as _srgb_to_linear,
)

SCHEMA = "endfield.webui.map-npc3d.v2"
DEFAULT_OUTPUT = OUT_DIR / "map_recovery" / "npc3d"
POSED_POSE_VERSION = "bip001-relaxed-v2"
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
EXCLUDED_ACTOR_TOKENS = ("hairshadow", "eyeshadow", "shadowproxy", "_hs_", "vfx", "fx", "collider", "bound", "proxy", "outline", "weapon", "skill", "4x")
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


def _slot_material(part, code, lookup):
    """A PrefabInfo material code is the signed CRC32 of the case-sensitive stem."""
    if code is None:
        hashes = part.get("materialPathHashes") or []
        if len(hashes) != 1:
            return None
        path_hash = hashes[0]
    else:
        mapping = part.get("backupMaterialNameToPathHashes") or {}
        keys, values = mapping.get("m_Keys") or [], mapping.get("m_Values") or []
        if len(keys) != len(values) or keys.count(code) != 1:
            return None
        path_hash = values[keys.index(code)]
    path = Path(lookup(path_hash) or "")
    if path.suffix.lower() != ".mat":
        return None
    if code is not None and zlib.crc32(path.stem.encode()) != (code & 0xffffffff):
        return None
    return path.stem


class _NpcAssetCatalog:
    def __init__(self, layout: ExportLayout, posed_dir: Path | None = None) -> None:
        self.layout = layout
        self.accessory_cache: dict[str, list[list[Any]]] = {}
        self.avatar_slots = {}
        self.path_catalog: StringPathCatalog | None = None
        self.store = UnityObjectStore.for_export(layout.root)
        self.mesh_dir = layout.unity_type_dir("Mesh")
        self.posed_dir = posed_dir
        self.arm_rigs = {}
        self.fbx_rigs = {}
        self._posed_version_ok = False
        if posed_dir is not None:
            ver_file = posed_dir / ".pose_version"
            if ver_file.is_file() and ver_file.read_text(encoding="utf-8").strip() == POSED_POSE_VERSION:
                self._posed_version_ok = True
        # Index Mesh OBJs: stem_without_lod -> {lod: filename} and all candidate filenames per (stem, lod)
        self.lod_meshes: dict[str, dict[int, str]] = defaultdict(dict)
        self.lod_mesh_cands: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
        self._obj_vcount_cache: dict[str, int] = {}
        self._obj_pose_cache: dict[str, tuple[int, float, float, float]] = {}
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

        # Index NPC/Actor Material names in Unity.sqlite via public prefix globs.
        # Non-GPU materials take priority; GPU-only materials (e.g. M_npc_gentleman_cloth_efscholar_a_01_GPU_...)
        # are registered in a second pass under their stripped base name so authored cloths/hairs are not lost.
        # Duplicate Material object names across bundles (e.g. M_actor_chen_body_01 vs an unused bounda copy)
        # are disambiguated by matching each candidate's resolved base texture stem against the material stem.
        self.mat_docs_by_name: dict[str, str] = {}
        self.mat_family_index: dict[str, list[tuple[str, str]]] = defaultdict(list)
        mat_cands_by_name: dict[str, list[str]] = defaultdict(list)
        gpu_cands_by_name: dict[str, list[str]] = defaultdict(list)
        for glob_pat in ("M_npc_*", "M_actor_*", "MI_npc_*", "M_monster_*"):
            for row in self.store.rows("Material", glob_pat):
                obj_name = str(row.object_name)
                low = obj_name.lower()
                doc_s = str(row.name)
                if "_gpu_" in low:
                    base_low = re.sub(r"_gpu_[0-9a-f]+$", "", low)
                    if doc_s not in gpu_cands_by_name[base_low]:
                        gpu_cands_by_name[base_low].append(doc_s)
                    continue
                if doc_s not in mat_cands_by_name[low]:
                    mat_cands_by_name[low].append(doc_s)

        def _register_mat_doc(mat_low: str, chosen_doc: str) -> None:
            self.mat_docs_by_name[mat_low] = chosen_doc
            toks = [t for t in mat_low.split("_") if t not in {"m", "mi", "npc", "actor", "lod"}]
            if len(toks) >= 2:
                self.mat_family_index[f"{toks[0]}_{toks[1]}"].append((mat_low, chosen_doc))
                if len(toks) >= 3:
                    self.mat_family_index[f"{toks[0]}_{toks[2]}"].append((mat_low, chosen_doc))

        for low, cands in mat_cands_by_name.items():
            _register_mat_doc(low, self._select_best_mat_doc(low, cands))
        for base_low, cands_g in gpu_cands_by_name.items():
            if base_low in self.mat_docs_by_name:
                continue
            _register_mat_doc(base_low, self._select_best_mat_doc(base_low, cands_g))

        self.meshes: list[dict[str, Any]] = []
        self._mesh_idx: dict[str, int] = {}
        self._mesh_submeshes: dict[int, int] = {}
        self.materials: list[dict[str, Any]] = []
        self._mat_idx: dict[str, int] = {}

    def _select_best_mat_doc(self, mat_low: str, docs: list[str]) -> str:
        if len(docs) == 1:
            return docs[0]
        m_core = re.sub(r"_lod[0-9]*_", "_", re.sub(r"^(?:m|mi)_(?:lod_)?", "", mat_low))
        m_toks = [
            t for t in m_core.split("_")
            if t and t not in {"npc", "actor", "major", "monster", "common", "01", "02", "03", "04"}
        ]
        m_actor_slug = m_core.split("_")[1] if m_core.startswith("actor_") and "_" in m_core else ""

        def _rank(doc_name: str) -> tuple[int, int, int, int, str]:
            payload = self.store.read_json("Material", doc_name) or {}
            tex_envs = (payload.get("m_SavedProperties") or {}).get("m_TexEnvs") or {}
            t_stem = ""
            for slot in BASE_SLOTS:
                env = tex_envs.get(slot) or {}
                tex = env.get("m_Texture") or {}
                pid = tex.get("m_PathID")
                if tex.get("IsNull") or not pid:
                    continue
                fname = self.tex_by_pid.get(_pid_hex(int(pid)), "")
                if fname:
                    m = PID_FILE_RE.match(fname)
                    t_stem = m.group(1).lower() if m else fname.lower()
                    break
            if not t_stem:
                return (0, 0, 0, 0, doc_name)
            t_core = re.sub(r"_(?:d|bc|basecolor|albedo)$", "", re.sub(r"^t_", "", t_stem))
            t_toks = set(t_core.split("_"))
            exact = 1 if t_core == m_core else 0
            slug_match = (
                (1 if m_actor_slug in t_toks else (-1 if t_core.startswith("actor_") else 0))
                if m_actor_slug else 0
            )
            overlap = sum(1 for t in m_toks if t in t_toks)
            return (-1, -exact, -slug_match, -overlap, doc_name)

        return min(sorted(set(docs)), key=_rank)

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
        low_lbl = label.lower()
        is_iris = "iris" in low_lbl or ("eye" in low_lbl and "eyebrow" not in low_lbl and "eyelid" not in low_lbl)
        is_face_or_skin = any(t in low_lbl for t in ("face", "body", "skin", "brow", "eyelid")) and not is_iris
        is_hair = "hair" in low_lbl and not is_face_or_skin
        use_mg = "_METALLICSPECGLOSSMAP" in keywords or float(floats.get("_UseMetallicGlossMap") or 0.0) > 0.5
        split = "_SPECULAR_NORMALMAP" in keywords or float(floats.get("_UseSpecBumpMap") or 0) > 0.5
        face_sdf = "_SDFLIGHTMAP" in keywords and floats.get("_UseSDFLightmap", 1) > 0.5
        highlight = face_sdf and "_HIGHLIGHT_MAP" in keywords and floats.get("_FaceHighlightMap", 0) > 0.5
        shadow_lut = "_SHADOW_LUT_TEX" in keywords and floats.get("_UseShadowLutTex", 1) > 0.5
        use_iris_matcap = is_iris and ("_MATCAP_ON" in keywords or float(floats.get("_UseMatcap") or 0.0) > 0.5)
        use_outline_mask = (
            "_OUTLINE_MASK" in keywords
            and max(float(floats.get("_EnableOutlineMask") or 0.0), float(floats.get("_UseOutlineMask") or 0.0)) > 0.5
        )
        slot_pairs: tuple[tuple[str, tuple[str, ...]], ...] = (
            ("base", BASE_SLOTS),
            *((("mro", ("_MetallicGlossMap",)),) if use_mg else ()),
            *((("matcap", ("_MatcapTex",)),) if use_iris_matcap else ()),
            ("normal", ("_SplitNormalMap",) if split else NORMAL_SLOTS),
            *((("diffRamp", ("_DiffRampMap",)),) if "_DIFF_RAMP_ON" in keywords and floats.get("_UseDiffRampMap", 1) > 0.5 else ()),
            *((("specRamp", ("_SpecRampMap",)),) if "_SPEC_RAMP_ON" in keywords and floats.get("_UseSpecRampMap", 1) > 0.5 else ()),
            *((("faceSdf", ("_SDFLightmap",)), ("faceMask", ("_SDFMask",))) if face_sdf else ()),
            *((("faceHighlight", ("_HighlightMap",)),) if highlight else ()),
            *((("shadowLut", ("_ShadowLutTex",)),) if shadow_lut else ()),
            *((("hairBrowMask", ("_HairBrowMask",)),) if is_hair else ()),
            *((("outlineMask", ("_OutlineMask",)),) if use_outline_mask else ()),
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
            # The viewer linearizes baseColor on upload, exactly once.
            [round(float(bc.get(c, 1.0)), 5) for c in "rgba"]
            if isinstance(bc, dict)
            else [1.0, 1.0, 1.0, 1.0]
        )
        is_card_or_double = any(t in low_lbl for t in ("hair", "lash", "brow", "fur", "cloth", "ear", "tail", "beard"))
        has_alpha_blend = "_ALPHABLEND_ON" in keywords
        has_alpha_clip = (
            "_ALPHATEST_ON" in keywords
            or any(float(floats.get(f) or 0.0) >= 0.5 for f in ("_AlphaClip", "_AlphaTest", "_EnableAlphaTest"))
        )
        is_transparent_surface = (
            float(floats.get("_SurfaceType") or 0.0) > 0.5
            or float(floats.get("_DstBlend") or 0.0) >= 5.0
        )
        blend_mode = (
            "alphaBlend" if has_alpha_blend and (is_transparent_surface or "_ALPHATEST_ON" not in keywords)
            else "alphaTest" if has_alpha_clip else "opaque"
        )
        raw_queue = int(payload.get("m_CustomRenderQueue") or -1)
        queue_val = (
            raw_queue if raw_queue >= 0
            else (3000 if blend_mode == "alphaBlend" else (2450 if blend_mode == "alphaTest" else 2000))
        )
        z_write = float(floats.get("_ZWrite", 1.0 if blend_mode != "alphaBlend" else 0.0)) > 0.5
        is_child_mat = float(floats.get("_IsChildMaterial") or 0.0) > 0.5
        has_mg_tex = "mro" in textures
        cull_raw = floats.get("_Cull") if "_Cull" in floats else floats.get("_CullMode")
        authored_cull = int(round(float(cull_raw))) if isinstance(cull_raw, (int, float)) else None
        if is_hair and (is_child_mat or low_lbl.startswith(("m_actor_", "m_npc_major_"))) and authored_cull is not None:
            cull_val = authored_cull
        else:
            cull_val = 0 if is_card_or_double else (authored_cull if authored_cull is not None else 0)
        part_kind = 3 if is_iris else (1 if is_face_or_skin else (2 if is_hair else 0))
        raw_spec = float(floats.get("_Specular", 0.0 if is_face_or_skin else 0.75))
        raw_smooth = float(floats.get("_Smoothness", 0.5))
        # CharacterNPR samples replace these fallbacks when the packed map is ready.
        smooth_out = max(0.0, min(1.0, raw_smooth))
        metal_out = max(0.0, min(1.0, float(floats.get("_Metallic", 0.0))))
        sh_brt = max(0.25, min(0.9, float(floats.get("_ShadowColorBrightness", 0.58))))
        sh_sat = max(0.8, min(1.8, float(floats.get("_ShadowColorSaturation", 1.35 if is_face_or_skin else 1.15))))
        spec_scale = max(0.0, raw_spec)
        out: dict[str, Any] = {
            "name": label,
            "tier": tier,
            "look": "lit",
            "layout": 4,
            "blend": blend_mode,
            "queue": queue_val,
            "zWrite": z_write,
            "cull": cull_val,
            "RoughnessMin": 0.0,
            "RoughnessMax": round(smooth_out, 4),
            "Metallic": round(metal_out, 4),
            "OcclusionStrength": round(float(floats.get("_OcclusionStrength", 1.0)), 4) if has_mg_tex else 1.0,
            "baseColor": base_color,
            "nprShadow": [round(sh_brt, 3), round(sh_sat, 3), part_kind, round(spec_scale, 3)],
        }
        if "_cloth_" in low_lbl or "_colth_" in low_lbl:
            out["textile"] = True
        if "faceSdf" in textures and "faceMask" in textures:
            rim = colors.get("_SDFRimColor") or {}
            scales = [floats.get("_SkinRimOff"), floats.get("_SkinRimOffScale")]
            if all(isinstance(v, (int, float)) and math.isfinite(v)
                   for v in [rim.get(c) for c in "rgb"] + scales):
                out["skinRim"] = [round(_srgb_to_linear(rim[c]), 6) for c in "rgb"] + scales
            shift = colors.get("_HighlightMapVector") or {}
            if "faceHighlight" in textures and all(
                    isinstance(shift.get(c), (int, float)) and math.isfinite(shift[c]) for c in "rg"):
                # Vector in the renderer basis. Its second component can be negative.
                out["highlightShift"] = [shift["r"], shift["g"]]
        if "specRamp" in textures:
            if is_hair and split and floats.get("_StrokeOn") == 0:
                # Two lobes of the recovered Hair program, with no stroke texture shift.
                keys = ("_AnisotropyValue", "_AnisotropyValue2", "_AnisotropyRange2",
                        "_AnisotropyEdgeFade", "_AnisotropyDirX", "_AnisotropyIntensity", "_Anisotropy")
                color = colors.get("_AnisotropyColor2") or {}
                if (all(isinstance(floats.get(k), (int, float)) and math.isfinite(floats[k]) for k in keys)
                        and all(isinstance(color.get(c), (int, float)) and math.isfinite(color[c]) for c in "rgb")):
                    out["hairLobes"] = [floats[k] for k in keys]
                    out["hairSecondary"] = [round(_srgb_to_linear(color[c]), 6) for c in "rgb"]
            elif part_kind == 0 and floats.get("_UseAnisotropy") == 0:
                mode = floats.get("_SpecRampIridescentMode")
                if isinstance(mode, (int, float)) and 0 <= mode <= 1:
                    out["clothIridescence"] = mode
        if is_iris and isinstance(colors.get("_EyeTintColor"), dict):
            tint = colors["_EyeTintColor"]
            out["irisTint"] = [round(_srgb_to_linear(tint[c]), 6) for c in "rgb"]
            if "_EYE_HIGHLIGHT" in keywords and floats.get("_EyeHighLight", 1) > 0.5:
                # These two values are HDR shader colours, unlike the regular eye tint.
                for key, prop in (("irisHighlight", "_EyeHighLightColor"), ("irisScatter", "_EyeScatteringColor")):
                    if isinstance(colors.get(prop), dict):
                        out[key] = [round(colors[prop][c], 6) for c in "rgb"]
        if use_iris_matcap and "matcap" in textures:
            mc = colors.get("_MatcapColor") if isinstance(colors.get("_MatcapColor"), dict) else {}
            out["irisMatcap"] = [
                round(float(mc.get("r", 1.0)), 6),
                round(float(mc.get("g", 1.0)), 6),
                round(float(mc.get("b", 1.0)), 6),
                round(float(mc.get("a", 1.0)), 6),
                round(float(floats.get("_MatcapNormalScale", 1.0)), 4),
                round(float(floats.get("_ParallaxScale", 0.03)), 4),
            ]
        if (is_iris or "brow" in low_lbl) and (int(round(float(floats.get("_PreZStencilRefOption") or 0.0))) & 16):
            out["eyeBrowStencil"] = True
        if is_hair:
            brow_thresh = round(float(floats.get("_HairBrowMaskThreshold", 0.5)), 4)
            if is_child_mat:
                out["hairUnderBrowChild"] = brow_thresh
            elif "_DRAW_UNDER_BROW" in keywords and float(floats.get("_DrawUnderBrow") or 0.0) > 0.5:
                out["drawUnderBrow"] = brow_thresh
        disabled_passes = {str(p).strip().lower() for p in (payload.get("m_DisabledShaderPasses") or [])}
        outline_width = float(floats.get("_OutlineWidth") or 0.0)
        # Inverted-hull outlines require closed single-sided (Cull Back = 2) surfaces;
        # double-sided (Cull Off = 0) open jackets and cloth expose back-facing inner linings.
        if (
            cull_val == 2
            and low_lbl.startswith(("m_actor_", "m_npc_major_"))
            and "characteroutline" not in disabled_passes
            and not is_child_mat
            and float(floats.get("_EnableOutline") or 0.0) > 0.5
            and outline_width > 0.0
            and blend_mode != "alphaBlend"
        ):
            ol_off_z = floats["_OutlineOffsetZ"] if "_OutlineOffsetZ" in floats else floats.get("_OutlineZOffset", 0.0)
            ol_brt = floats["_OutlineColorBrightness"] if "_OutlineColorBrightness" in floats else floats.get("_OutlineBrightness", 0.5)
            ol_sat = floats["_OutlineColorSaturation"] if "_OutlineColorSaturation" in floats else floats.get("_OutlineSaturation", 1.4)
            out["outline"] = [
                round(outline_width, 4),
                round(float(ol_off_z), 4),
                round(float(ol_brt), 4),
                round(float(ol_sat), 4),
                1 if (use_outline_mask and "outlineMask" in textures) else 0,
                1 if float(floats.get("_OutlineAverageNormal", 1.0)) > 0.5 else 0,
            ]
        if (
            "_SILK_STOCKINGS" in keywords
            and float(floats.get("_SilkStockings", 1.0)) > 0.5
            and float(floats.get("_SilkStockingsAdvance", 0.0)) < 0.5
        ):
            sc_edge = colors.get("_SilkStockingsColor") if isinstance(colors.get("_SilkStockingsColor"), dict) else {}
            sc_dry = colors.get("_SilkStockingsDryColor") if isinstance(colors.get("_SilkStockingsDryColor"), dict) else {}
            out["silkStockings"] = [
                round(_srgb_to_linear(float(sc_edge.get("r", 0.0))), 6),
                round(_srgb_to_linear(float(sc_edge.get("g", 0.0))), 6),
                round(_srgb_to_linear(float(sc_edge.get("b", 0.0))), 6),
                round(float(sc_edge.get("a", 1.0)), 6),
                round(_srgb_to_linear(float(sc_dry.get("r", 1.0))), 6),
                round(_srgb_to_linear(float(sc_dry.get("g", 1.0))), 6),
                round(_srgb_to_linear(float(sc_dry.get("b", 1.0))), 6),
                round(float(floats.get("_SilkStockingsMinAffect", 0.05)), 4),
                round(float(floats.get("_SilkStockingsMaxAffect", 0.9)), 4),
                round(float(floats.get("_SilkStockingsAnisoDirection", 0.0)), 4),
                round(float(floats.get("_SilkStockingsSpecularFalloff", 0.8)), 4),
                round(float(floats.get("_SilkStockingsSpecularInt", 0.0)), 4),
                round(float(floats.get("_SilkStockingsSpecularValue", 2.0)), 4),
            ]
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
        if out["blend"] == "alphaTest" or (out["blend"] == "alphaBlend" and has_alpha_clip):
            default_clip = 0.35 if out["blend"] == "alphaTest" else 0.05
            clip_th = float(floats.get("_AlphaClipThreshold", floats.get("_Cutoff", default_clip)))
            if out["blend"] == "alphaTest" or clip_th > 0.0:
                out["clip"] = round(clip_th, 4)
        normal_scale = floats.get("_NormalScale", floats.get("_BumpScale"))
        if isinstance(normal_scale, (int, float)):
            out["NormalScale"] = round(float(normal_scale), 4)
        if split and "normal" in textures:
            out["specBumpScale"] = round(float(floats.get("_SpecBumpScale", 1.0)), 4)
        avatar_colors = [colors.get(s) for s in ("_CustomizeBaseColor", "_CustomizeBaseTintColor", "_CustomizeAddTintColor")]
        has_avatar_kw = "_CUSTOMIZE_AVATAR" in keywords or float(floats.get("_AvatarCustomizeEnable") or 0.0) >= 0.5
        if has_avatar_kw and all(isinstance(c, dict) for c in avatar_colors):
            out["avatar"] = [[round(float(c.get(ch, 1.0)), 4) for ch in "rgb"] for c in avatar_colors]
        elif has_avatar_kw and is_hair and isinstance(colors.get("_HairBaseTintColor"), dict):
            hbc = colors["_HairBaseTintColor"]
            hac = colors.get("_HairAddTintColor") if isinstance(colors.get("_HairAddTintColor"), dict) else hbc
            h_base = [round(float(hbc.get(ch, 0.64)), 4) for ch in "rgb"]
            h_add = [round(float(hac.get(ch, 0.48)), 4) for ch in "rgb"]
            # The hair shader mixes the two tints by base alpha, unlike ear masks.
            out["avatar"] = [h_base, h_base, h_add]
        if textures:
            out["textures"] = textures
        return out

    def _has_companion_cloth(self, low_stem: str) -> bool:
        m = re.match(r"^s_npc_([a-z0-9]+)_body_(.+)$", low_stem)
        if not m:
            return False
        bt, outfit = m.group(1), m.group(2)
        bt_alts = [bt]
        if bt == "genteleman":
            bt_alts.append("gentleman")
        elif bt == "gentleman":
            bt_alts.append("genteleman")
        for b in bt_alts:
            for ck in ("cloth", "colth"):
                if f"s_npc_{b}_{ck}_{outfit}" in self.lod_meshes:
                    return True
        return False

    def resolve_part_material(self, part_stem: str) -> int:
        low = part_stem.lower()
        key_Core = low[2:] if low.startswith("s_") else low
        cached = self._mat_idx.get(key_Core)
        if cached is not None:
            return cached

        doc_name: str | None = None
        mat_tier = "conditional"
        norm_core = key_Core.replace("_colth_", "_cloth_").replace("npc_genteleman_", "npc_gentleman_")
        is_skin_body = "_body_" in low and self._has_companion_cloth(low)
        cands: list[str] = [
            f"m_{key_Core}",
            f"m_{norm_core}",
            re.sub(r"_[0-9]{2}$", "_01", f"m_{norm_core}"),
        ]
        if is_skin_body:
            # Exposed skin mesh paired with a separate cloth mesh: use skin material, never cloth texture.
            # Body types without their own `common_a_01` share gendered skin materials (lady -> girl,
            # fatty/strong -> commonm, grand/kids -> commonf/commonm).
            m_bt = re.match(r"^npc_([a-z0-9]+)_body_(.+)$", norm_core)
            if m_bt:
                bt_s, out_s = m_bt.group(1), m_bt.group(2)
                bt_norm = {"grandm": "grand", "grandf": "grand", "fattym": "fatty", "strongm": "strong", "kidm": "kids", "kidf": "kids"}.get(bt_s, bt_s)
                if "ink" in out_s:
                    cands.extend([f"m_npc_{bt_s}_body_ink_a_01", f"m_npc_{bt_norm}_body_ink_a_01"])
                skin_map: dict[str, tuple[str, ...]] = {
                    "lady": ("m_npc_girl_body_common_a_01",),
                    "fatty": ("m_npc_fatty_body_commonm_a_01", "m_npc_gentleman_body_common_a_01"),
                    "fattym": ("m_npc_fatty_body_commonm_a_01", "m_npc_gentleman_body_common_a_01"),
                    "strong": ("m_npc_strong_body_commonm_a_01", "m_npc_gentleman_body_common_a_01"),
                    "strongm": ("m_npc_strong_body_commonm_a_01", "m_npc_gentleman_body_common_a_01"),
                    "grandm": ("m_npc_grand_body_commonm_a_01", "m_npc_gentleman_body_common_a_01"),
                    "grandf": ("m_npc_grand_body_commonf_a_01", "m_npc_girl_body_common_a_01"),
                    "grand": ("m_npc_grand_body_commonm_a_01", "m_npc_grand_body_commonf_a_01"),
                    "kidm": ("m_npc_kids_body_commonm_a_01", "m_npc_boy_body_common_a_01"),
                    "kidf": ("m_npc_kids_body_commonf_a_01", "m_npc_girl_body_common_a_01"),
                    "kids": ("m_npc_kids_body_commonf_a_01", "m_npc_kids_body_commonm_a_01"),
                }
                cands.extend([
                    f"m_npc_{bt_s}_body_common_a_01",
                    f"m_npc_{bt_norm}_body_common_a_01",
                    *skin_map.get(bt_s, ()),
                    *skin_map.get(bt_norm, ()),
                    "m_npc_girl_body_common_a_01" if bt_s in {"girl", "lady", "grandf", "kidf"} else "m_npc_gentleman_body_common_a_01",
                ])
        else:
            cands.extend([
                f"m_{norm_core.replace('_body_', '_cloth_')}",
                re.sub(r"_[0-9]{2}$", "_01", f"m_{norm_core.replace('_body_', '_cloth_')}"),
            ])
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
        if norm_core.startswith("npc_"):
            m_xbt = re.match(r"^npc_([a-z0-9]+)_([a-z0-9]+)_(.+)$", norm_core)
            if m_xbt:
                bt_x, pk_x, rest_x = m_xbt.groups()
                rest_parts = rest_x.split("_", 1)
                tok0 = rest_parts[0]
                tail_x = rest_parts[1] if len(rest_parts) > 1 else ""
                # kids/strong/fatty/grand append 'f'/'m' gender suffixes onto species/career tokens
                # (e.g. foxf -> fox, hsfarmerf -> hsfarmer, unionminerf -> unionminer, dogm -> dog).
                rest_variants: list[tuple[str, str]] = [(rest_x, "")]
                if len(tok0) >= 4 and tok0[-1] in {"f", "m"} and tok0 not in {"wolf", "calf", "chef", "staff", "efstaff", "common"}:
                    stripped_tok0 = tok0[:-1]
                    stripped_rest = f"{stripped_tok0}_{tail_x}" if tail_x else stripped_tok0
                    rest_variants.append((stripped_rest, tok0[-1]))
                if pk_x in {"ear", "tail", "hair", "horn", "face", "iris", "beard"}:
                    for rv, ghint in rest_variants:
                        alt_bts = ("girl", "lady", "gentleman", "boy") if ghint != "m" else ("girl", "gentleman", "lady", "boy")
                        for abt in (bt_x, *alt_bts):
                            cands.append(f"m_npc_{abt}_{pk_x}_{rv}")
                            cands.append(f"m_npc_{abt}_{pk_x}_{rv}_01")
                            cands.append(re.sub(r"_[0-9]{2}$", "_01", f"m_npc_{abt}_{pk_x}_{rv}"))
                elif pk_x == "cloth":
                    for rv, ghint in rest_variants:
                        rp = rv.split("_", 1)
                        career_x = rp[0]
                        rtail_x = rp[1] if len(rp) > 1 else ""
                        if rtail_x:
                            cands.append(f"m_npc_{bt_x}_{career_x}_cloth_{rtail_x}")
                        prefer_female = (ghint == "f") or (ghint == "" and bt_x in {"girl", "lady", "grandf", "kidf"})
                        cloth_alt_bts = (
                            ("girl", "lady", "gentleman", "boy")
                            if prefer_female
                            else ("gentleman", "boy", "girl", "lady")
                        )
                        for abt in (bt_x, *cloth_alt_bts):
                            cands.append(f"m_npc_{abt}_cloth_{rv}")
                            cands.append(re.sub(r"_[0-9]{2}$", "_01", f"m_npc_{abt}_cloth_{rv}"))
                            if rtail_x:
                                cands.append(f"m_npc_{abt}_{career_x}_cloth_{rtail_x}")
                                cands.append(re.sub(r"_[0-9]{2}$", "_01", f"m_npc_{abt}_{career_x}_cloth_{rtail_x}"))
        if "_iris" in norm_core and not norm_core.startswith("actor_"):
            cands.extend(["m_npc_girl_iris_common_a_01", "m_npc_gentleman_iris_common_a_01"])
        for cand in cands:
            if cand in self.mat_docs_by_name:
                doc_name = self.mat_docs_by_name[cand]
                break

        if doc_name is None and key_Core.startswith("npc_") and not is_skin_body:
            toks = key_Core.split("_")
            # e.g. npc_boy_body_efengineer_a_01 -> boy + efengineer, strictly matching part_kind
            # so iris/beard/hair/face never inherit backpack or cloth materials.
            if len(toks) >= 4:
                gender, part_kind, career = toks[1], toks[2], toks[3]
                if part_kind == "body":
                    allowed_parts = ("_cloth_", "_body_")
                else:
                    allowed_parts = (f"_{part_kind}_",)
                fam_cands = [
                    row for row in self.mat_family_index.get(f"{gender}_{career}", [])
                    if any(ap in row[0] for ap in allowed_parts)
                ]
                if not fam_cands and part_kind in {"hair", "face", "iris", "beard"}:
                    fam_cands = [
                        row for row in self.mat_family_index.get(f"{gender}_{part_kind}", [])
                        if "common" in row[0] and f"_{part_kind}_" in row[0]
                    ]
                if not fam_cands and part_kind in {"iris", "face", "beard"}:
                    fb_gender = "girl" if gender in {"girl", "lady", "grandf", "kidf"} else "gentleman"
                    fam_cands = [
                        row for row in self.mat_family_index.get(f"{fb_gender}_{part_kind}", [])
                        if "common" in row[0] and f"_{part_kind}_" in row[0]
                    ]
                if fam_cands:
                    doc_name = fam_cands[0][1]

        def _find_fallback_diffuse_tex(core_str: str) -> str | None:
            norm_c = core_str.replace("_colth_", "_cloth_").replace("npc_genteleman_", "npc_gentleman_")
            bases = [core_str, norm_c]
            if "_body_" in norm_c and not is_skin_body:
                bases.append(norm_c.replace("_body_", "_cloth_"))
            m_bt = re.match(r"^npc_([a-z0-9]+)_([a-z0-9]+)_(.+)$", norm_c)
            if m_bt:
                bt_cur, pk_cur, rest_cur = m_bt.groups()
                if is_skin_body:
                    bases.extend([f"npc_{bt_cur}_body_common_a_01", "npc_gentleman_body_common_a_01", "npc_girl_body_common_a_01"])
                swap_map = {
                    "lady": ("girl", "gentleman"),
                    "girl": ("lady", "gentleman"),
                    "gentleman": ("girl", "lady"),
                    "grand": ("gentleman", "girl"),
                    "grandm": ("gentleman", "girl"),
                    "grandf": ("lady", "girl"),
                    "fatty": ("gentleman", "girl"),
                    "fattym": ("gentleman", "girl"),
                    "strong": ("gentleman", "girl"),
                    "strongm": ("gentleman", "girl"),
                    "boy": ("gentleman", "girl"),
                    "kids": ("girl", "gentleman"),
                    "kidm": ("girl", "gentleman"),
                    "kidf": ("girl", "gentleman"),
                }
                # Animal ears/tails are mostly authored under `girl`; also strip trailing 'f'/'m' gender suffixes
                rest_opts = [rest_cur]
                rp_c = rest_cur.split("_", 1)
                if len(rp_c[0]) >= 4 and rp_c[0][-1] in {"f", "m"} and rp_c[0] not in {"wolf", "calf", "chef", "staff", "efstaff", "common"}:
                    rest_opts.append(f"{rp_c[0][:-1]}_{rp_c[1]}" if len(rp_c) > 1 else rp_c[0][:-1])
                alt_bts = ("girl", "gentleman", "lady") if pk_cur in {"ear", "tail"} else swap_map.get(bt_cur, ("girl", "gentleman"))
                for ro in rest_opts:
                    for abt in (bt_cur, *alt_bts):
                        bases.append(f"npc_{abt}_{pk_cur}_{ro}")
                        bases.append(f"npc_{abt}_{pk_cur}_{ro}_01")
                        if pk_cur == "body" and not is_skin_body:
                            bases.append(f"npc_{abt}_cloth_{ro}")
                if pk_cur in {"face", "iris", "hair"}:
                    for abt in (bt_cur, *alt_bts):
                        bases.append(f"npc_{abt}_{pk_cur}_common_a_01")
            seen_tc: set[str] = set()
            for b in bases:
                for cand in (
                    f"t_{b}_d",
                    f"t_{b}_01_d",
                    f"t_{re.sub(r'_[0-9]{2}$', '_01', b)}_d",
                    f"t_{re.sub(r'_[a-z]_[0-9]{2}$', '_a_01', b)}_d",
                ):
                    if cand in seen_tc:
                        continue
                    seen_tc.add(cand)
                    if cand in self.tex_by_stem:
                        return self.tex_by_stem[cand]
            return None

        if doc_name is not None:
            mat_row = self._read_mat_appearance(doc_name, f"M_{key_Core}", mat_tier)
            if "base" not in (mat_row.get("textures") or {}):
                fb_tex = _find_fallback_diffuse_tex(key_Core)
                if fb_tex:
                    mat_row.setdefault("textures", {})["base"] = {
                        "slot": "_BaseMap",
                        "rel": f"Unity/Texture2D/{fb_tex}",
                        "tier": "conditional",
                    }
                    mat_row["baseColor"] = [1.0, 1.0, 1.0, 1.0]
                else:
                    bc = mat_row.get("baseColor") or [0.78, 0.76, 0.73, 1.0]
                    if max(bc[0], bc[1], bc[2]) < 0.25:
                        mat_row["baseColor"] = [0.76, 0.74, 0.71, 1.0]
        else:
            # Direct diffuse texture fallback (including cross-body-type lady/girl/ear/tail sharing)
            tex_file = _find_fallback_diffuse_tex(key_Core)
            fb_low = key_Core.lower()
            fb_is_iris = "iris" in fb_low or ("eye" in fb_low and "eyebrow" not in fb_low and "eyelid" not in fb_low)
            fb_is_face_or_skin = any(t in fb_low for t in ("face", "body", "skin", "brow", "eyelid")) and not fb_is_iris
            fb_is_hair = "hair" in fb_low and not fb_is_face_or_skin
            fb_pk = 3 if fb_is_iris else (1 if fb_is_face_or_skin else (2 if fb_is_hair else 0))
            fb_double = any(t in fb_low for t in ("hair", "lash", "brow", "fur", "cloth", "ear", "tail", "beard"))
            mat_row = {
                "name": f"M_{key_Core}",
                "tier": "conditional" if tex_file else "structuralOnly",
                "look": "lit",
                "layout": 4,
                "blend": "opaque",
                "cull": 0 if fb_double else 2,
                "RoughnessMin": 0.0,
                "RoughnessMax": 0.88 if fb_is_iris else (0.18 if fb_is_face_or_skin else 0.45),
                "Metallic": 0.04,
                "baseColor": [1.0, 1.0, 1.0, 1.0] if tex_file else [0.78, 0.76, 0.73, 1.0],
                "nprShadow": [0.58, 1.35 if fb_is_face_or_skin else 1.15, fb_pk, 1.25 if fb_is_iris else (0.08 if fb_is_face_or_skin else 0.65)],
            }
            if tex_file:
                mat_row["textures"] = {"base": {"slot": "_BaseMap", "rel": f"Unity/Texture2D/{tex_file}", "tier": "conditional"}}
                tlow = tex_file.lower()
                if ("_ear_" in tlow or "_tail_" in tlow) and "angel" not in tlow and "dragon" not in tlow:
                    mat_row["avatar"] = [[0.72, 0.70, 0.68], [0.46, 0.44, 0.43], [0.58, 0.56, 0.55]]
                    mat_row["cull"] = 0
                    if "_tail_" in tlow:
                        mat_row["blend"] = "alphaTest"
                        mat_row["clip"] = 0.45
                elif "_hair_" in tlow and tlow.startswith("t_npc_"):
                    mat_row["baseColor"] = [0.36, 0.40, 0.46, 1.0]
                    mat_row["cull"] = 0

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

    def _obj_pose_stats(self, filename: str) -> tuple[int, float, float, float]:
        """Return `(vcount, y_center, z_min, z_max)` to distinguish standing bind-pose OBJs from baked cutscene poses."""
        cached = self._obj_pose_cache.get(filename)
        if cached is not None:
            return cached
        p = self.mesh_dir / filename
        cnt = 0
        ymin = 1e9
        ymax = -1e9
        zmin = 1e9
        zmax = -1e9
        try:
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if line.startswith("v "):
                        parts = line.split()
                        if len(parts) >= 4:
                            y = float(parts[2])
                            z = float(parts[3])
                            if y < ymin:
                                ymin = y
                            if y > ymax:
                                ymax = y
                            if z < zmin:
                                zmin = z
                            if z > zmax:
                                zmax = z
                            cnt += 1
        except OSError:
            pass
        res = (cnt, 0.5 * (ymin + ymax) if cnt else 0.0, zmin if cnt else 0.0, zmax if cnt else 0.0)
        self._obj_pose_cache[filename] = res
        self._obj_vcount_cache[filename] = cnt
        return res

    def _pick_best_modular_obj(self, resolved_stem: str, lod: int, fallback: str) -> str:
        cands = self.lod_mesh_cands.get(resolved_stem, {}).get(lod) or [fallback]
        if len(cands) == 1:
            return cands[0]

        def _score(fn: str) -> tuple[int, int, int, float]:
            vc, yc, _zmin, zmax = self._obj_pose_stats(fn)
            is_baked = 1 if "_baked_" in fn.lower() else 0
            # Sitting/leaning cutscene-baked meshes shift Y center by 0.3..0.6m or collapse Z near 0
            displaced = 1 if (abs(yc) > 0.14 or zmax < 0.30) else 0
            return (is_baked, displaced, -vc, abs(yc))

        return min(cands, key=_score)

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
        self.arm_rigs[safe_prefix] = arm_groups(posed_scene)
        yup_rig = fbx_rig_info(posed_scene, RELAXED_BIP001_POSE)
        if yup_rig is not None:
            self.fbx_rigs[safe_prefix] = yup_rig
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
                    mat_obj = self.materials[mat_idx]
                    if mat_obj.get("drawUnderBrow") is not None and m_name:
                        child_name = re.sub(r"_hair_", "_hairt_", m_name, count=1, flags=re.I)
                        if child_name != m_name and child_name.strip().lower() in self.mat_docs_by_name:
                            child_idx = self.resolve_exact_material(child_name, p_stem)
                            child_mat = self.materials[child_idx]
                            parent_brow = (mat_obj.get("textures") or {}).get("hairBrowMask")
                            if parent_brow and "hairBrowMask" not in (child_mat.get("textures") or {}):
                                child_mat.setdefault("textures", {})["hairBrowMask"] = parent_brow
                            draws.append([mesh_idx, sub_i, child_idx, lod_num, upper, lower])
        return (draws, True) if (posed_any and draws) else ([], False)

    def _resolve_lod_stem(self, raw_stem: str) -> str | None:
        low = raw_stem.lower()
        if low in self.lod_meshes:
            return low
        cands: list[str] = []
        if "genteleman" in low:
            cands.append(low.replace("genteleman", "gentleman"))
        elif "gentleman" in low:
            cands.append(low.replace("gentleman", "genteleman"))
        # Normalize P_npc_grand_<part>_<name>m_<tail> -> s_npc_grandm_<part>_<name>_<tail> (and f / fatty / strong)
        m_g = re.match(r"^s_npc_(grand|fatty|strong|kids)_([a-z0-9]+)_([a-z0-9]+?)([mf])_(.+)$", low)
        if m_g:
            bt_base, pk, nm, sex, tail = m_g.groups()
            bt_sex = f"kid{sex}" if bt_base == "kids" else f"{bt_base}{sex}"
            cands.append(f"s_npc_{bt_sex}_{pk}_{nm}_{tail}")
            cands.append(f"s_npc_{bt_sex}_{pk}_{nm}{sex}_{tail}")
        m_g2 = re.match(r"^s_npc_(grandm|grandf|fattym|strongm|kidm|kidf)_([a-z0-9]+)_(.+)$", low)
        if m_g2:
            bt_s, pk, rest = m_g2.groups()
            bt_base = "kids" if bt_s.startswith("kid") else bt_s[:-1]
            cands.append(f"s_npc_{bt_base}_{pk}_{rest}")
        for base in [low, *cands]:
            v01 = re.sub(r"_[0-9]{2}$", "_01", base)
            if v01 != base:
                cands.append(v01)
        for c in cands:
            if c in self.lod_meshes:
                return c
        return None

    def expand_modular_part_stems(self, renders: list[str], part_ids: list[str]) -> list[str]:
        """Combine PrefabInfo.renders + missing partNameIdList slots + companion cloth meshes."""
        out: list[str] = []
        seen: set[str] = set()
        covered_slots: set[str] = set()

        def _slot_of(stem_l: str) -> str:
            m = re.match(r"^s_npc_[a-z0-9]+_([a-z0-9]+)_", stem_l)
            return m.group(1) if m else ""

        def _add(raw_stem: str) -> None:
            resolved = self._resolve_lod_stem(raw_stem)
            if not resolved or resolved in seen:
                return
            seen.add(resolved)
            out.append(resolved)
            sl = _slot_of(resolved)
            if sl:
                covered_slots.add(sl)

        for r in renders:
            _add(r)

        # Fill in any missing slots (e.g. face/hair/ear/body) declared in partNameIdList but omitted from renders
        for p in part_ids:
            s_cand = ("S_" + p[2:]) if p.lower().startswith("p_") else p
            resolved = self._resolve_lod_stem(s_cand)
            if not resolved:
                continue
            sl = _slot_of(resolved)
            if sl and sl in covered_slots:
                continue
            _add(resolved)
            if sl == "face" and "iris" not in covered_slots:
                _add(resolved.replace("_face_", "_iris_"))

        # Expand companion clothing meshes (`cloth`, `colth`, `clothshadowless`) paired with modular `body` meshes
        for stem in list(out):
            m = re.match(r"^s_npc_([a-z0-9]+)_body_(.+)$", stem)
            if not m:
                continue
            bt, outfit = m.group(1), m.group(2)
            bt_alts = [bt]
            if bt == "genteleman":
                bt_alts.append("gentleman")
            elif bt == "gentleman":
                bt_alts.append("genteleman")
            for b in bt_alts:
                for ck in ("cloth", "colth", "clothshadowless"):
                    _add(f"s_npc_{b}_{ck}_{outfit}")

        # Guarantee no headless humanoid modular NPCs: if body/cloth/iris/hair is present
        # without a face mesh, derive face from iris or attach the body type's common face.
        if "face" not in covered_slots:
            npc_bt = ""
            iris_stem = ""
            for stem in out:
                m_bt = re.match(r"^s_npc_([a-z0-9]+)_([a-z0-9]+)_", stem)
                if m_bt and m_bt.group(1) not in {"animal", "major", "monster", "robot", "drone"}:
                    if not npc_bt:
                        npc_bt = m_bt.group(1)
                    if m_bt.group(2) == "iris" and not iris_stem:
                        iris_stem = stem
            if iris_stem:
                _add(iris_stem.replace("_iris_", "_face_"))
            if "face" not in covered_slots and npc_bt:
                bt_norm = {
                    "genteleman": "gentleman",
                    "grandm": "grand",
                    "grandf": "grand",
                    "fattym": "fatty",
                    "strongm": "strong",
                    "kidm": "kids",
                    "kidf": "kids",
                }.get(npc_bt, npc_bt)
                for fb_bt in (npc_bt, bt_norm, "girl" if bt_norm == "lady" else "gentleman"):
                    _add(f"s_npc_{fb_bt}_face_common_a_01")
                    if "face" in covered_slots:
                        break
            if "face" in covered_slots and "iris" not in covered_slots:
                face_stem = next((s for s in out if "_face_" in s), "")
                if face_stem:
                    _add(face_stem.replace("_face_", "_iris_"))
            if "face" in covered_slots and "hair" not in covered_slots and npc_bt:
                bt_norm = {"genteleman": "gentleman", "grandm": "grand", "fattym": "fatty", "strongm": "strong", "kidm": "kids", "kidf": "kids"}.get(npc_bt, npc_bt)
                for fb_bt in (npc_bt, bt_norm):
                    _add(f"s_npc_{fb_bt}_hair_common_a_01")
                    if "hair" in covered_slots:
                        break
        return out

    def asset_path(self, path_hash: int) -> str:
        if not path_hash:
            return ""
        if self.path_catalog is None:
            path = self.layout.raw / "ExtendData/Main/StringPathHash.bin"
            if not path.is_file():
                return ""
            self.path_catalog = StringPathCatalog(path.read_bytes(), source=str(path))
        return self.path_catalog.lookup(path_hash) or ""

    def avatar_parts(self, prefab):
        avatar = prefab.get("avatarMeshName") or ""
        renders, codes = prefab.get("renders") or [], prefab.get("materialCodes") or []
        if (not avatar.startswith("NPC/AvatarMesh/Pedestrain/") or len(renders) != len(codes)
                or len(set(renders)) != len(renders)):
            return {}
        if avatar not in self.avatar_slots:
            slots = defaultdict(list)
            name = "data_npc_avatarmesh_" + Path(avatar).name.lower()
            rows = self.store.rows_by_object_name("MonoBehaviour", name)
            if len(rows) == 1:
                doc = self.store.read_json("MonoBehaviour", rows[0].name) or {}
                for slot in doc.get("avatarSlotMeshDatas") or ():
                    slots[slot.get("name")].append(slot)
            self.avatar_slots[avatar] = slots
        by_mesh = defaultdict(list)
        for name in prefab.get("partNameIdList") or ():
            matches = self.avatar_slots[avatar].get(name)
            if not matches or len(matches) != 1:
                continue
            for lod in NPC_LOD_BANDS:
                for part in matches[0].get(f"partSubMeshsLOD{lod}") or ():
                    if not part.get("isRendererDisabled"):
                        by_mesh[part.get("meshName")].append(part)
        return {mesh: parts[0] for mesh, parts in by_mesh.items() if mesh and len(parts) == 1}

    def avatar_mesh_files(self, selections):
        """Resolve duplicate stems against the owning FBX, including omitted iris draws."""
        wanted = {}
        for parts in selections:
            for mesh, part in parts.items():
                container, _, obj = self.asset_path(part.get("meshPathHash")).casefold().partition("##")
                if container and obj == mesh.casefold():
                    wanted[container, obj] = part["meshPathHash"]
        if not wanted:
            return {}
        containers = {key[0] for key in wanted}
        files = {}
        for layer, filename in ASSET_MAPS:
            path = self.layout.asset_map_dir(layer) / filename
            if not path.is_file():
                continue
            for (kind, container), rows in scan_asset_map_containers(path, containers).items():
                if kind != "Mesh":
                    continue
                for mesh, pids in rows.items():
                    key = wanted.get((container, mesh))
                    match = LOD_STEM_RE.fullmatch(mesh)
                    if not key or not match:
                        continue
                    files.pop(key, None)
                    if len(pids) == 1:
                        suffix = "_p" + _pid_hex(next(iter(pids))) + ".obj"
                        for name in self.lod_mesh_cands.get(match[1], {}).get(int(match[2]), []):
                            if name.endswith(suffix):
                                files[key] = name
        return files

    def apply_avatar_slots(self, prefab, draws, parts, files):
        """Refine modular candidates in-place only on a verified mesh and material join."""
        code_by_render = dict(zip(prefab.get("renders") or [], prefab.get("materialCodes") or []))
        selected = {Path(self.meshes[d[0]]["rel"]).stem.rsplit("_p", 1)[0]: d for d in draws}
        for mesh, part in parts.items():
            match = LOD_STEM_RE.fullmatch(mesh)
            draw = selected.get(mesh)
            # A selected face can supply a separate iris even without a render
            # override. Only add the missing draw with a verified FBX PathID.
            if not match or (draw is None and "_iris_" not in mesh):
                continue
            if draw and (draw[1] or self.meshes[draw[0]]["submeshes"] > 1):
                continue
            path_hash = part.get("meshPathHash")
            if self.asset_path(path_hash).partition("##")[2].casefold() != mesh.casefold():
                continue
            # Unlisted slots retain the part's sole default path. A present
            # but unresolved code never takes this route.
            mat = _slot_material(part, code_by_render.get(match[1]), self.asset_path)
            if not mat or len(self.store.rows_by_object_name("Material", mat)) != 1:
                continue
            if path_hash in files:
                idx, count = self.intern_mesh(files[path_hash])
                if count != 1:
                    continue
                if draw is None:
                    lod = int(match[2])
                    draw = [idx, 0, None, lod, *NPC_LOD_BANDS[lod]]
                    draws.append(draw)
                else:
                    draw[0] = idx
            if draw is not None:
                draw[2] = self.resolve_exact_material(mat, match[1])
        draws.sort(key=lambda d: (self.materials[d[2]].get("blend") == "alphaBlend", self.materials[d[2]].get("queue", 2000)))

    def accessory_draws(self, name: str) -> list[list[Any]]:
        """Match modular attachment meshes and materials via the accessory's own path hashes."""
        if name in self.accessory_cache:
            return self.accessory_cache[name]
        draws: list[list[Any]] = []
        self.accessory_cache[name] = draws
        rows = self.store.rows_by_object_name("MonoBehaviour", name)
        if len(rows) != 1:
            return draws
        doc = self.store.read_json("MonoBehaviour", rows[0].name) or {}
        if doc.get("accName") != name:
            return draws
        lookup = self.asset_path
        assets = doc.get("meshAssets") or {}
        for lod, (upper, lower) in NPC_LOD_BANDS.items():
            for part in assets.get(f"partSubMeshsLOD{lod}") or ():
                mesh = (part.get("meshName") or "").lower()
                match = LOD_STEM_RE.fullmatch(mesh)
                if not match or int(match[2]) != lod or part.get("isRendererDisabled"):
                    continue
                path_ref = lookup(part.get("meshPathHash") or 0) or ""
                files = self.lod_mesh_cands.get(match[1], {}).get(lod, [])
                if len(files) != 1 or path_ref.lower().partition("##")[2] != mesh:
                    continue
                names = [Path(lookup(h) or "").stem for h in part.get("materialPathHashes") or ()]
                if not names or any(m.lower() not in self.mat_docs_by_name for m in names):
                    continue
                idx, count = self.intern_mesh(files[0])
                if len(names) != max(count, 1):
                    continue
                for sub, mat in enumerate(names):
                    draws.append([idx, sub, self.resolve_exact_material(mat, match[1]), lod, upper, lower])
        return draws

    def build_part_draws(self, part_stems: list[str]) -> list[list[Any]]:
        draws: list[list[Any]] = []
        for stem in part_stems:
            resolved = self._resolve_lod_stem(stem)
            if not resolved:
                continue
            lods = self.lod_meshes.get(resolved)
            if not lods:
                continue
            mat_idx = self.resolve_part_material(resolved)
            avail = sorted(lods.keys())
            if len(avail) == 1:
                best_fn = self._pick_best_modular_obj(resolved, avail[0], lods[avail[0]])
                mesh_idx, sub_cnt = self.intern_mesh(best_fn)
                for sub_i in range(max(1, sub_cnt)):
                    draws.append([mesh_idx, sub_i, mat_idx, 0, -1.0, 0.0004])
                continue
            for pos_idx, lod_num in enumerate(avail):
                best_fn = self._pick_best_modular_obj(resolved, lod_num, lods[lod_num])
                mesh_idx, sub_cnt = self.intern_mesh(best_fn)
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


def _bind_npc_marker(by_proxy: dict[str, dict[str, Any]], marker: dict[str, Any], marker_id: str) -> None:
    """Only an explicit same-level proxy can contribute missions and quest phases."""
    npc = by_proxy.get(marker.get("npcProxyId") or "")
    if npc is None:
        return
    if "markerId" not in npc or not marker.get("sourceType"):
        npc["markerId"] = marker_id
    for mission in marker.get("missions") or []:
        if mission and mission not in npc["missions"]:
            npc["missions"].append(mission)
    phases = list(marker.get("missionPhases") or [])
    if marker.get("missionId"):
        phases.extend({"missionId": marker["missionId"], "questId": q}
                      for q in marker.get("questIds") or [] if q)
    for phase in phases:
        if phase not in npc.setdefault("missionPhases", []):
            npc["missionPhases"].append(phase)


def _ambient_dialogues(entries, published):
    """Keep configured choices separate. No inference about play order or speakers."""
    result = []
    for talk, mission, cluster in entries:
        if not talk:
            continue
        key = f"env_{talk}"
        if key not in published:
            continue
        item = {"id": talk, "convHref": f"/data/lang/CN/conv/{quote(key, safe='')}.json"}
        if mission:
            item["missionId"] = mission
        if cluster:
            item["clusterId"] = cluster
        if item not in result:
            result.append(item)
    return result


def _cluster_talks(clusters, published):
    by_member = defaultdict(list)
    for key, row in clusters.items():
        if row.get("clusterId") != key or not row.get("levelId"):
            continue
        ids = row.get("envTalkIds") if row.get("useMultipleEnvTalks") else [row.get("envTalkId")]
        talks = _ambient_dialogues(((eid, "", key) for eid in (ids or ())), published)
        if talks:
            for proxy in row.get("npcIds") or ():
                by_member[row["levelId"], proxy].extend(talks)
    return by_member


_PLAYER_TEMPLATES = {"npc_chr_0002_endminm", "npc_chr_0003_endminf"}


def _dialog_stages(store, level_dialogs, level_bounds, resolve_identity, templates_out, stats):
    """DialogTree stage actors for each level's published on-level dialogue keys.

    The Endministrator is the player avatar and is left to the viewer's
    camera. Every other private actor is placed by ``rootPos + Ry * local``.
    """
    wanted = {asset for mapping in level_dialogs.values() for asset in mapping.values()}
    rows = {}
    for row in store.rows("TextAsset", "dlg_*"):
        name = str(row.object_name)
        if name in wanted:
            rows.setdefault(name, []).append(row)
    trees = {}
    for name, found in rows.items():
        if len(found) != 1:
            continue
        try:
            stage = dialog_stage(decode_dialog_tree(store.read_bytes("TextAsset", found[0].name)))
        except DialogTreeError:
            continue
        if stage and stage["actors"]:
            trees[name] = stage
    result: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for level, mapping in level_dialogs.items():
        bounds = level_bounds.get(level)
        for step_key, asset_name in sorted(mapping.items()):
            stage = trees.get(asset_name)
            if not stage:
                continue
            if bounds is not None:
                rx, _ry, rz = stage["root"]
                if not (bounds[0] <= rx <= bounds[1] and bounds[2] <= rz <= bounds[3]):
                    continue
            actors = []
            for actor in stage["actors"]:
                template = actor["template"]
                if template in _PLAYER_TEMPLATES:
                    continue
                npc_id, tpl_key, names, tier = resolve_identity(template)
                if not tpl_key:
                    continue
                tpl = templates_out.get(tpl_key) or {}
                scale = tpl.get("scale", 1.0)
                x, y, z = actor["world"]
                named = re.fullmatch(r"npc_chr_[0-9]+_(.+)", template)
                actors.append({
                    "template": tpl_key,
                    "npcId": named[1] if named else npc_id,
                    "name": names,
                    "tier": "direct" if tier == "exact" else tier,
                    "pos": [round(x, 3), round(y, 3), round(z, 3)],
                    "yaw": round(actor["yaw"], 2),
                    "m": _npc_world_matrix(x, y, z, actor["yaw"], scale, scale, scale,
                                           y_up=bool(tpl.get("yUp"))),
                    "_tags": stage["montages"].get(template, []),
                })
            if actors:
                result.setdefault(level, {})[step_key] = actors
                stats["dialogStageActors"] += len(actors)
    return result


def _dialog_pose_requests(layout, store, strings, level_stages):
    """Attach a resolved dialogue state loop per stage actor; return idle holders."""
    requests: dict[str, list[str]] = {}
    for actors in level_stages.values():
        for actor in actors:
            for tag in actor.get("_tags", ()):
                if tag not in requests.setdefault(actor["template"], []):
                    requests[actor["template"]].append(tag)
    resolved = resolve_dialog_montages(layout, store, strings, requests) if requests else {}
    holders: dict[str, list[dict[str, Any]]] = {}
    for actors in level_stages.values():
        for actor in actors:
            tags = actor.pop("_tags", ())
            choice = next((resolved[actor["template"], tag] for tag in tags
                           if (actor["template"], tag) in resolved), None)
            if not choice:
                continue
            actor["montage"] = {"clip": choice["clip"], "seconds": choice["seconds"],
                                "tag": choice["tag"], "evidence": "conditional"}
            holders.setdefault(actor["template"], []).append(
                {"clip": choice["clip"], "seconds": choice["seconds"], "target": actor["montage"]})
    return holders


def _proxy_segments(json_dir: Path) -> dict[str, int]:
    """Registry ``segmentIdGlobal`` per proxy; it is also the owning LevelScript key."""
    registry = read_json(json_dir / "GameplayConfig" / "WorldEntityRegistry.json") or {}
    result = {}
    for info in (registry.get("npcProxyBriefInfos") or {}).values():
        proxy = str((info or {}).get("proxyId") or "")
        seg = (info or {}).get("segmentIdGlobal")
        if proxy and isinstance(seg, int) and seg > 0:
            result[proxy] = seg
    return result


def _subdata_missions(json_dir: Path, proxy_levels: dict[str, str],
                      proxy_segments: dict[str, int]) -> dict[str, list[str]]:
    """Join proxies to mission-scoped sub LevelData by their registry segment.

    A proxy's ``npcProxyBriefInfos`` ``segmentIdGlobal`` is also the key of
    its owning LevelScript. Mission sub LevelData files
    (``<level>_lv_data_sub_(mission_)?<mission>.json``) carry those keys in
    their ``levelScriptBriefDataDict``. The current dictionary child codec is
    not proved, so the key is matched as an exact little-endian u64 in the
    same level's sub file, and the filename token must be a MissionRuntime ID.
    The placement belongs to that mission's sub data. Level default proxies
    also live in mission sub data, so this does not make a placement
    mission-only. Runtime loading and unloading remain unresolved.
    """
    segments: dict[str, dict[bytes, str]] = defaultdict(dict)
    for proxy, seg in proxy_segments.items():
        level = proxy_levels.get(proxy)
        if level:
            segments[level][seg.to_bytes(8, "little")] = proxy
    runtime_dir = json_dir / "MissionRuntimeAsset"
    mission_ids = {p.stem for p in runtime_dir.glob("*.json") if not p.stem.endswith("_meta")}
    result: dict[str, list[str]] = defaultdict(list)
    for level, needles in sorted(segments.items()):
        prefix = f"{level}_lv_data_sub_"
        for path in sorted((json_dir / "LevelData" / level).glob(f"{prefix}*.json")):
            # Same filename grammar as Story's mission_flow.parse_level_ref_name;
            # importing it would load the native-gated LevelScript codecs.
            token = path.stem[len(prefix):]
            token = re.sub(r"_v[0-9A-Za-z]+$", "", token.removeprefix("mission_").lstrip("_"))
            if token not in mission_ids:
                continue
            data = path.read_bytes()
            for needle, proxy in needles.items():
                if needle in data and token not in result[proxy]:
                    result[proxy].append(token)
    return dict(result)


def _crew_by_mission(conditions: dict, missions: list[str]) -> dict[str, str]:
    """Only infer main-story progress for a complete set of known predicates."""
    def supported(node):
        kind = str(node.get("$type", "")).split(",")[0].split(".")[-1]
        if kind == "SimpleConditionCheckMissionState":
            series = mission_series_key(node.get("missionId"))
            return (series and series[0] == "e" and node.get("compareOperator") in (0, 1)
                    and node.get("compareTarget") == 3)
        subs = node.get("subConditions")
        return (kind == "CombinedConditionRuntime" and node.get("conditionOperator") in (0, 1)
                and subs and all(supported(child) for child in subs))

    if not all(supported(node) for node in conditions.values()):
        return {}
    result = {}
    for mid in missions:
        key = mission_series_key(mid)
        if not key or key[0] != "e":
            continue
        matches = [group for group, node in conditions.items() if eval_condition_node(
            node, mission_state_fn=lambda target: preview_mission_state(mid, target),
            quest_state_fn=None, map_vars={}, global_vars={})]
        if len(matches) == 1:
            result[mid] = matches[0]
    return result


def _crew_groups(json_dir: Path, level: str, entries: list[dict]) -> tuple[dict[str, str], dict]:
    """Join whole placement keys to the normal switcher, without evaluating save state."""
    def table(name):
        source = f"GameplayConfig/AtmosphericNpc{name}DataTable.json"
        raw = (json_dir / source).read_bytes()
        decode_compact_gameplay_config_json(raw, source=source)
        return json.loads(raw)

    active = table("ActiveSwitcher")["dataTable"][level]
    config = table("Switcher")
    switch = f"{level}_normal"
    if switch not in config["level2SwitcherIds"][level]:
        raise ValueError(f"{level} missing normal switcher")
    expected = set(config["switcherId2GroupIds"][switch])
    groups = {}
    for row in active:
        if row["switcherId"] != switch:
            continue
        for group, keys in row["groupId2AtmosphericNpcs"].items():
            definition = config["groupConfigs"][group]
            if (group not in expected or definition["levelId"] != level
                    or definition["switcherId"] != switch or definition["switcherType"] != 0):
                raise ValueError(f"inconsistent crew group {group}")
            for key in keys:
                if key in groups:
                    raise ValueError(f"ambiguous crew placement {key}")
                groups[key] = group
    if set(groups.values()) != expected or not groups.keys() <= {e["key"] for e in entries}:
        raise ValueError(f"{level} incomplete crew placement join")
    return groups, {key: config["groupConfigs"][key]["condition"] for key in sorted(expected)}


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
    proxy_info = proxy_ex_raw.get("proxyInfoData", {}) if isinstance(proxy_ex_raw, dict) else {}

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
    cluster_table = read_json(layout.json_dir / "GameplayConfig" / "AtmosphericNpcClusterDataTable.json") or {}
    cluster_talks = _cluster_talks(cluster_table.get("dataTable", {}), published_convs)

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

        # 2. PrefabInfo.renders + partNameIdList + companion cloth meshes (modular NPCs)
        if not draws and (renders or part_ids):
            expanded_parts = asset_cat.expand_modular_part_stems(renders, part_ids)
            if expanded_parts:
                draws = asset_cat.build_part_draws(expanded_parts)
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
        if draws and not y_up:
            for acc in pdoc.get("accessories") or ():
                if acc.get("name") and not acc.get("bIsHidden"):
                    for draw in asset_cat.accessory_draws(acc["name"]):
                        if draw not in draws:
                            draws.append(draw)
        draws.sort(key=lambda d: (asset_cat.materials[d[2]].get("blend") == "alphaBlend", asset_cat.materials[d[2]].get("queue", 2000)))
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

    proxy_segments = _proxy_segments(layout.json_dir)
    sub_missions = _subdata_missions(layout.json_dir, {
        pid: str(r.get("levelId") or "") for pid, r in proxy_table.items() if isinstance(r, dict)},
        proxy_segments)
    stats["npcsSubDataScoped"] = len(sub_missions)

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
        dialogs: list[dict[str, str]] = []
        env_talk_ids: list[str] = [str(e) for e in (row.get("envTalkIds") or []) if e]
        env_entries = [(eid, "", "") for eid in env_talk_ids]

        for ex in proxy_ex_table.get(proxy_id, []):
            if not isinstance(ex, dict):
                continue
            mid = str(ex.get("missionId") or "").strip()
            if mid and mid not in missions:
                missions.append(mid)
            did = str(ex.get("dialogId") or "").strip()
            if did:
                dialog = {"id": did, "missionId": mid}
                if did in published_convs:
                    dialog["convHref"] = f"/data/lang/CN/conv/{quote(did)}.json"
                if dialog not in dialogs:
                    dialogs.append(dialog)
            etd = ex.get("envTalkData") or {}
            for eid in etd.get("envTalkIds") or []:
                if eid:
                    env_entries.append((str(eid), mid, ""))
                if eid and str(eid) not in env_talk_ids:
                    env_talk_ids.append(str(eid))

        env_bindings = _ambient_dialogues(env_entries, published_convs)
        retired = (row.get("lazyDestroyEnvTalkData") or {}).get("envTalkIds") or ()
        env_bindings.extend({**talk, "lazyDestroy": True} for talk in
                            _ambient_dialogues(((eid, "", "") for eid in retired), published_convs))
        interact_prompt: dict[str, str] = {}
        raw_dit = row.get("defaultInteractText")
        dit_key = str(raw_dit.get("key") or "") if isinstance(raw_dit, dict) else (str(raw_dit) if isinstance(raw_dit, str) else "")
        if dit_key:
            resolved_dit = text_key_lookup(dit_key)
            if resolved_dit and resolved_dit.get("zh") not in {"", "？？？", "???"}:
                interact_prompt = resolved_dit
        if not interact_prompt and dialogs:
            interact_prompt = text_key_lookup("lang_npc_talk") or {"zh": "交谈", "en": "Talk"}

        seen_proxy_per_level[level_id].add(proxy_id)
        stats["npcsTotal"] += 1
        stats["npcsWithModel" if tpl_key else "npcsCapsuleFallback"] += 1
        by_level[level_id].append({
            "id": f"npc:{proxy_id}",
            "proxyId": proxy_id,
            "entityId": (proxy_info.get(proxy_id) or {}).get("npcId") or proxy_id,
            "npcId": npc_id,
            "template": tpl_key,
            "tier": tier,
            "name": names,
            "pos": [round(px, 3), round(py, 3), round(pz, 3)],
            "yaw": round(yaw, 2),
            "m": _npc_world_matrix(px, py, pz, yaw, sx * tpl_scale, sy * tpl_scale, sz * tpl_scale, y_up=tpl_y_up),
            "missions": missions,
            **({"subDataMissions": sub_missions[proxy_id]} if proxy_id in sub_missions else {}),
            **({"dialogs": dialogs} if dialogs else {}),
            **({"envTalks": env_talk_ids} if env_talk_ids else {}),
            **({"envTalkBindings": env_bindings} if env_bindings else {}),
            **({"interactPrompt": interact_prompt} if interact_prompt else {}),
        })

    # 2. Enrich / supplement from published maps/<levelId>.json NPC markers (links markerId + mission pins)
    maps_dir = OUT_DIR / "map_recovery" / "maps"
    story_flow_dir = OUT_DIR / "map_recovery" / "story_flow"
    ship_missions = []
    crew_by_mission = {}
    level_dialogs: dict[str, dict[str, str]] = {}
    level_bounds: dict[str, tuple[float, float, float, float]] = {}
    if maps_dir.is_dir():
        for map_path in sorted(maps_dir.glob("*.json")):
            level_id = map_path.stem
            doc = read_json(map_path) or {}
            wb = (doc.get("mapConfig") or {}).get("worldBounds") or {}
            if all(isinstance(wb.get(k), (int, float)) for k in ("minX", "maxX", "minZ", "maxZ")):
                level_bounds[level_id] = (
                    float(wb["minX"]) - 64.0,
                    float(wb["maxX"]) + 64.0,
                    float(wb["minZ"]) - 64.0,
                    float(wb["maxZ"]) + 64.0,
                )
            dlg_map: dict[str, str] = {}
            if level_id == "base01_lv001":
                ship_missions = doc.get("missions") or []
            existing_rows = by_level[level_id]
            for row in existing_rows:
                for d in row.get("dialogs") or ():
                    did = str(d.get("id") or "")
                    if did.startswith(("dlg_", "misc_dlg_")):
                        dlg_map[did] = did.removeprefix("misc_")
            by_proxy = {r["proxyId"]: r for r in existing_rows}
            # Story triggers in a proxy's own LevelScript name the scenes that
            # script plays. A step preview may prefer that placement; this does
            # not prove where the actor stands when the scene starts.
            script_scenes: dict[str, list[str]] = defaultdict(list)
            for marker in doc.get("markers") or []:
                for sk in marker.get("sceneKeys") or ():
                    sk_s = str(sk or "")
                    if sk_s.startswith(("dlg_", "misc_dlg_")):
                        dlg_map[sk_s] = sk_s.removeprefix("misc_")
                parts = str(marker.get("identity") or "").split(":")
                if parts[0] == "story_trigger" and len(parts) > 1:
                    for key in marker.get("sceneKeys") or ():
                        if key and key not in script_scenes[parts[1]]:
                            script_scenes[parts[1]].append(key)
            sf_path = story_flow_dir / f"{level_id}.json"
            if sf_path.is_file():
                sf_doc = read_json(sf_path) or {}
                for m_entry in (sf_doc.get("missions") or {}).values():
                    if not isinstance(m_entry, dict):
                        continue
                    for step in m_entry.get("steps") or ():
                        if not isinstance(step, dict) or step.get("levelId") != level_id:
                            continue
                        skey = str(step.get("key") or "")
                        if skey.startswith(("dlg_", "misc_dlg_")):
                            dlg_map[skey] = skey.removeprefix("misc_")
            level_dialogs[level_id] = dlg_map
            for row in existing_rows:
                scenes = script_scenes.get(str(proxy_segments.get(row["proxyId"], "")))
                if scenes:
                    row["scriptScenes"] = scenes
            for marker in doc.get("markers") or []:
                if marker.get("kind") != "npc":
                    continue
                ident = str(marker.get("identity") or "")
                marker_node_id = f"m:{level_id}:{ident}"
                if marker.get("npcProxyId"):
                    _bind_npc_marker(by_proxy, marker, marker_node_id)
                    continue
                label = str(marker.get("label") or "").strip()
                pos = marker.get("position") or {}
                if not all(isinstance(pos.get(k), (int, float)) for k in ("x", "z")):
                    continue
                mx = float(pos["x"])
                my = float(pos.get("y") or 0.0)
                mz = float(pos["z"])
                m_missions = [str(m) for m in (marker.get("missions") or []) if m]

                if not label or (mx == my == mz == 0.0):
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

    # 3. Supplement ambient/environment NPCs from Json/AtmosphericNpcData/NpcAtmosphericDataTable*.json
    atmo_dir = layout.json_dir / "AtmosphericNpcData"
    sp_dir = layout.json_dir / "StringPool"
    if atmo_dir.is_dir() and sp_dir.is_dir():
        try:
            from scripts.game_data.atmospheric_npc_binary import _frame as _frame_atmo_npc
            from scripts.game_data.memorypack.npc_runtime import npc_runtime_decoder
            from scripts.game_data.string_pool import StringPool

            known_levels_lc = {lv.lower(): lv for lv in set(by_level.keys()) | ({p.stem for p in maps_dir.glob("*.json")} if maps_dir.is_dir() else set())}
            sp = StringPool(sp_dir)
            with npc_runtime_decoder(strings=sp) as decode_atmo:
                for atmo_path in sorted(atmo_dir.glob("NpcAtmosphericDataTable*.json")):
                    raw_lvl = atmo_path.stem.removeprefix("NpcAtmosphericDataTable")
                    level_id = known_levels_lc.get(raw_lvl.lower(), raw_lvl.lower())
                    if not level_id:
                        continue
                    try:
                        framed = _frame_atmo_npc(atmo_path.read_bytes(), decode_atmo)
                    except Exception:
                        continue
                    if framed.get("schemaStatus") != "named_exact":
                        continue
                    existing_rows = by_level[level_id]
                    lvl_tok = f"_{level_id.lower()}_"
                    entries = framed.get("entries") or []
                    crew_groups = None
                    if level_id == "base01_lv001":
                        try:
                            crew_groups, conditions = _crew_groups(layout.json_dir, level_id, entries)
                            crew_by_mission = _crew_by_mission(conditions, ship_missions)
                        except (OSError, KeyError, ValueError) as exc:
                            print(f"build_map_npc3d: skipping {level_id} crew ({exc})", file=sys.stderr)
                            continue
                    for ent in entries:
                        akey = str(ent.get("key") or "").strip()
                        if not akey or (crew_groups is not None and akey not in crew_groups):
                            continue
                        flds = ((ent.get("levelEntityData") or {}).get("fields") or {})
                        pos_d = flds.get("position") or {}
                        if not all(isinstance(pos_d.get(k), (int, float)) for k in ("x", "y", "z")):
                            continue
                        ax, ay, az = float(pos_d["x"]), float(pos_d["y"]), float(pos_d["z"])
                        if ax == 0.0 and ay == 0.0 and az == 0.0:
                            continue
                        # Distinct switcher groups can reuse the same spot with different actors or actions.
                        if crew_groups is None and any(math.hypot(r["pos"][0] - ax, r["pos"][2] - az) < 0.4 and abs(r["pos"][1] - ay) < 0.6 for r in existing_rows):
                            continue
                        rot_d = flds.get("rotation") or {}
                        yaw = float(rot_d.get("y") or 0.0) if isinstance(rot_d, dict) else 0.0
                        scl_d = flds.get("scale") or {}
                        sx = float(scl_d.get("x") or 1.0) if isinstance(scl_d, dict) else 1.0
                        sy = float(scl_d.get("y") or 1.0) if isinstance(scl_d, dict) else 1.0
                        sz = float(scl_d.get("z") or 1.0) if isinstance(scl_d, dict) else 1.0
                        npc_data = ent["npcRuntimeProxyData"]["levelNpcData"]
                        authored = npc_data.get("templateDataId")
                        akey_l = akey.lower()
                        tpl_guess = authored or (akey[:akey_l.find(lvl_tok)] if lvl_tok in akey_l else akey)
                        tpl_key = ensure_template(tpl_guess)
                        npc_id, resolved_tpl, names, tier = resolve_npc_identity(tpl_guess)
                        if not tpl_key:
                            tpl_key = resolved_tpl
                        if not names or not names.get("zh"):
                            names = {"zh": "环境船员" if level_id.startswith("base") else "环境NPC", "en": "Crew" if level_id.startswith("base") else "Ambient NPC"}
                        tpl_row = templates_out.get(tpl_key) if tpl_key else None
                        # Dijiang CB2 body bases and head mount positions agree with the
                        # entity scale alone. The prefab variation would scale the pose twice.
                        tpl_scale = tpl_row["scale"] if tpl_row and crew_groups is None else 1.0
                        tpl_y_up = bool(tpl_row.get("yUp")) if tpl_row else False
                        stats["npcsTotal"] += 1
                        stats["npcsFromAtmospheric"] += 1
                        env_bindings = cluster_talks.get((level_id, akey))
                        stats["npcsWithModel" if tpl_key else "npcsCapsuleFallback"] += 1
                        existing_rows.append({
                            "id": f"atmo:{akey}",
                            "proxyId": akey,
                            "npcId": npc_id or tpl_guess,
                            "template": tpl_key,
                            "tier": "direct" if authored and tpl_key == authored else "conditional",
                            "ambient": True,
                            **({"envTalkBindings": env_bindings} if env_bindings else {}),
                            **({"crewGroup": crew_groups[akey]} if crew_groups is not None else {}),
                            **({"defaultMontage": npc_data["defaultMontage"],
                                "montageMask": npc_data.get("defaultMontageMaskType")}
                               if level_id == "base01_lv001" and authored and tpl_key == authored
                               and npc_data.get("defaultMontage") and not npc_data.get("overrideMontageState") else {}),
                            "name": names,
                            "pos": [round(ax, 3), round(ay, 3), round(az, 3)],
                            "yaw": round(yaw, 2),
                            "m": _npc_world_matrix(ax, ay, az, yaw, sx * tpl_scale, sy * tpl_scale, sz * tpl_scale, y_up=tpl_y_up),
                            "missions": [],
                        })
        except Exception as exc:
            # A failed exit check invalidates every row from the same read.
            for rows in by_level.values():
                rows[:] = [r for r in rows if not r.get("ambient")]
            print(f"build_map_npc3d: skipping AtmosphericNpcData ({exc})", file=sys.stderr)

    output.mkdir(parents=True, exist_ok=True)
    if posed_dir.is_dir():
        (posed_dir / ".pose_version").write_text(POSED_POSE_VERSION + "\n", encoding="utf-8")
    stages = _dialog_stages(asset_cat.store, level_dialogs, level_bounds, resolve_npc_identity,
                            templates_out, stats)
    aboard = by_level.get("base01_lv001", [])
    dialog_holders = _dialog_pose_requests(layout, asset_cat.store, sp, stages.get("base01_lv001", {}))
    for actors in stages.values():
        for actor in (a for rows in actors.values() for a in rows):
            actor.pop("_tags", None)
    ship_stage_actors = [a for rows in (stages.get("base01_lv001") or {}).values() for a in rows]
    aboard_all = [*aboard, *ship_stage_actors]
    avatars = {}
    for key in sorted({n["template"] for n in aboard_all if n.get("template")}):
        tpl = templates_out.get(key)
        if tpl and not tpl.get("yUp") and key in prefab_files:
            prefab = read_json(prefab_files[key]) or {}
            avatars[key] = (prefab, asset_cat.avatar_parts(prefab))
    mesh_files = asset_cat.avatar_mesh_files(parts for _, parts in avatars.values())
    for key, (prefab, parts) in avatars.items():
        asset_cat.apply_avatar_slots(prefab, templates_out[key]["draws"], parts, mesh_files)
    mount_sources = {}
    if any(n.get("defaultMontage") for n in aboard):
        mount_sources = resolve_montages(layout, asset_cat.store, aboard, sp)
    idle = publish_idle(layout, asset_cat, templates_out, aboard_all, mount_sources, dialog_holders)
    mounts = publish_mounts(asset_cat, aboard, mount_sources)
    used_templates: set[str] = set()
    levels_summary: dict[str, dict[str, Any]] = {}
    for level_id in sorted(by_level):
        npcs = by_level[level_id]
        if not npcs:
            continue
        for r in npcs:
            if r.get("template"):
                used_templates.add(r["template"])
        level_stages = stages.get(level_id) or {}
        for actors in level_stages.values():
            used_templates.update(a["template"] for a in actors)
        level_missions = sorted({m for r in npcs for m in (r.get("missions") or [])})
        write_canonical_json(output / f"{level_id}.json", {
            "schema": SCHEMA,
            "levelId": level_id,
            **({"crewByMission": crew_by_mission} if level_id == "base01_lv001" else {}),
            **({"dialogStages": dict(sorted(level_stages.items()))} if level_stages else {}),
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
        "idle": idle,
        "mounts": mounts,
        "schema": SCHEMA,
        "coordinateSystem": "exported OBJ frame (Unity X negated); column-major S * T(pos) * Ry(yaw) * Rx(-90 deg) * Scale * S",
        "evidence": {
            "crewGroup": "Dijiang normal groups by AtmosphericNpcActiveSwitcherDataTable placement key and AtmosphericNpcSwitcherDataTable group. Preview selection is conditional.",
            "placement": "exact from Json/GameplayConfig/NpcProxyTable.json (position, rotation, scale) and WorldEntityRegistry npcProxyBriefInfos",
            "missionBinding": "direct mission IDs from NpcProxyExDataTable and same-level NPC markers joined by npcProxyId; placement selection is conditional, not runtime activation",
            "templateJoin": "exact via NpcInfoTable / NpcTemplateGroupTable / NpcTable; conditional when stripped from scoped proxyId",
            "meshesAndMaterials": "conditional: PrefabInfo renders / Actor parts joined by stem to exported S_npc_* / S_actor_* LOD0-LOD3 OBJs and M_npc_* / M_actor_* materials; conditional pose. Dijiang ambient defaults use a unique CommonForm MontageNew tag and clipInfo match to the placement. ACL RootT/RootQ and IK are retargeted approximately. Neither runtime activation nor full humanoid playback is established",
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
