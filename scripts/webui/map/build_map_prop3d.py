#!/usr/bin/env python3
"""Publish Map-owned 3D world-object, item, chest, resource, device, and enemy sidecars.

Reconstructs 3D world placements and multi-LOD HGRP PBR draw tables per gameplay
level from:
* ``webui/data/map_recovery/maps/<levelId>.json`` and ``atlas/<levelId>.json``
  (placed chests, collectibles, gathering nodes, devices, travel infrastructure,
  zipline polylines, world documents, scenery doodads, and enemies, together with
  localized item yields and sprite icons);
* ``Json/GameplayConfig/WorldEntityRegistry.json`` (exact world ``position`` and
  3-axis Euler ``rotation`` for ``world:<logicId>`` and ``script:<scriptId>:<slotId>``);
* ``webui/data/data_inspector/datasets/level-data`` when present (exact per-entity
  ``scale``, ``modelScale``, and ``factoryMines`` ore/quartz resource veins);
* ``webui/data/data_inspector/datasets/interactive-data`` + ``ModelTable.json`` +
  ``StreamingAssets`` / ``Persistent`` asset maps + ``Unity/Mesh/*.obj`` +
  ``Material`` / ``Texture2D`` HGRP PBR surface properties.

Outputs under ``webui/data/map_recovery/prop3d/``:
* ``index.json``: shared mesh table, HGRP PBR material table, template LOD draw
  table + procedural fallback shape metadata, and per-level counts;
* ``<levelId>.json``: placed 3D prop/item/enemy instances with precomputed
  exported-OBJ-frame column-major 4x4 matrices (``det3 > 0``), localized titles,
  item/mark ``iconHref`` sprites, mission scope tags, and 3D zipline ``ropes``.

    python -m scripts.webui.map.build_map_prop3d
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import math
from pathlib import Path
import re
from typing import Any

if __package__ in {None, ""}:
    raise SystemExit("Run this maintained entry point as: python -m scripts.webui.map.build_map_prop3d")

from scripts.common import EXPORT_LAYOUT, OUT_DIR, read_json, write_canonical_json
from scripts.game_data.fbx_binary import (
    deform_obj_with_skin_clusters,
    extract_fbx_mesh_bindings,
    extract_fbx_posed_scene,
)
from scripts.game_data.streaming.init_chunk_draws import scan_asset_map_shaders
from scripts.game_data.unity_prefab_acl import resolve_acl_clip_pose0
from scripts.game_data.unity_store import UnityObjectStore
from scripts.source_paths import ExportLayout
from scripts.webui.localization import HOTFIX_TABLE, localize
from scripts.webui.map.scene3d_common import ASSET_MAPS, clean_text as _clean_text, pid_hex as _pid_hex, scan_asset_map_containers
from scripts.webui.map.scene3d_rigid import attach_beacon_rings, attach_motion, fixture_bindings
from scripts.webui.map.scene3d_materials import CUTOUT_FAMILIES, classify, extract_surface_layers, resolve_emissive_color

SCHEMA = "endfield.webui.map-prop3d.v1"
DEFAULT_OUTPUT = OUT_DIR / "map_recovery" / "prop3d"
MAPS_DIR = OUT_DIR / "map_recovery" / "maps"
ATLAS_DIR = OUT_DIR / "map_recovery" / "atlas"
DATASETS_DIR = OUT_DIR / "data_inspector" / "datasets"
ASSETS_RELATIONS_PATH = OUT_DIR / "assets" / "relations.json"

PID_FILE_RE = re.compile(r"^(.*)_p([0-9A-F]{16})\.(obj|png)$", re.IGNORECASE)
MAT_REL_RE = re.compile(r"^Unity/Material/(.+)_p[0-9A-F]{16}\.json$", re.IGNORECASE)
LOD_STEM_RE = re.compile(r"^(.*)_lod([0-3])$", re.IGNORECASE)
SHARD_PIECE_RE = re.compile(r"_p0[1-9](?:_lod[0-3])?$", re.IGNORECASE)
ENEMY_ID_RE = re.compile(r"^eny_(\d+)_([a-z0-9_]+)$", re.IGNORECASE)
WRDG_CHEST_RE = re.compile(r"^int_trchest_wrdg\d*_area(\d+)_(\d+)$", re.IGNORECASE)
PRIMITIVE_HELPER_RE = re.compile(
    r"^(?:mesh|object\d*|plane\d*|quad\d*|cube\d*|sphere\d*|cylinder\d*|capsule\d*)$",
    re.IGNORECASE,
)
VAT_MATERIAL_RE = re.compile(
    r"^(m_[a-z0-9_+]+?)_(?:variant_)?(?:build|bat|farm|interactive)_[a-z0-9_+]+_vat$",
    re.IGNORECASE,
)
VARIANT_TAIL_RE = re.compile(r"^(.*)_([0-9]{2}[a-z]?)$", re.IGNORECASE)
_IDENTITY_M16: tuple[float, ...] = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)

BASE_SLOTS = ("_BaseColorMap", "_BaseMap", "_MainTex")
MRO_SLOTS = ("_MROMap",)
NORMAL_SLOTS = ("_NormalMap", "_BumpMap")
EMISSIVE_SLOTS = ("_EmissiveMap", "_EmissionMap")

EXCLUDED_MESH_TOKENS = (
    "_col1_",
    "_col2_",
    "_collider",
    "_ucx",
    "_ubx",
    "_usp",
    "_um0",
    "shadowproxy",
    "_shadow",
    "_gpu_",
    "_simplified",
    "_bound",
    "transform2",
    "_decal",
    "_vfx",
)

EXCLUDED_MAT_TOKENS = (
    "_gpu_",
    "_vfx",
    "_outline",
    "_shadow",
    "_decal",
)

SKIP_MARKER_KINDS = frozenset({
    "npc",
    "mission_pin",
    "trigger",
    "waypoint",
    "spawn",
    "empty_slot",
    "script_target_candidate",
    "script_target",
})

INVISIBLE_EMPTY_DETAILS = frozenset({
    "int_empty",
    "int_empty_interact",
    "int_snapshot_empty",
    "int_system_snapshot",
    "int_invisible_collider",
    "int_dungeon_spot",
    "int_battle_common",
    "int_mission_beacon",
    "int_mission_beacon_v2",
})

ALWAYS_INVISIBLE_3D_DETAILS = frozenset({
    "int_empty",
    "int_empty_interact",
    "int_snapshot_empty",
    "int_system_snapshot",
    "int_invisible_collider",
    "travel_pole_middle",
    "int_dungeon_spot",
    "int_battle_common",
    "int_mission_beacon",
    "int_mission_beacon_v2",
    "int_challenge_start_point_once",
    "int_challenge_start_point",
    "int_rune_checkpoint",
    "int_kickable_ball_spawner",
    "int_water_volume_floater",
    "int_drawing_puzzle",
})

INVISIBLE_3D_PREFIXES = (
    "int_empty_",
    "int_invisible_",
    "int_system_snapshot",
    "travel_pole_middle",
    "int_dungeon_spot",
    "int_mission_beacon",
    "int_challenge_start_point",
    "int_rune_checkpoint",
    "int_kickable_ball_spawner",
    "int_water_volume_floater",
    "int_stain",
    "int_footprint",
    "int_scannable_trace",
)

# Squared screen-size bands (s = size / (dist * tan(fov/2)), fov = 60 deg):
PROP_LOD_BANDS: dict[int, tuple[float, float]] = {
    0: (-1.0, 0.018),
    1: (0.018, 0.0040),
    2: (0.0040, 0.0009),
    3: (0.0009, 0.00018),
}

# Verified FBX-hosted treasure chest & supply box pairings where PostModel prefabs
# store the skin Material in ASSET_MAPS and bind the shared chest FBX mesh
# `s_interactive_treasurechest_1_001_04` (`08` quest, `09` common/low silver,
# `10` high/gorgeous gold, `11` normal/bubble teal, `13` locked brass).
CHEST_PAIRING_RULES: tuple[tuple[str, str, str], ...] = (
    ("int_trchest_common_quest", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_08"),
    ("int_trchest_common_low", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_09"),
    ("int_trchest_common_high", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_10"),
    ("int_trchest_common_gorgeous", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_10"),
    ("int_trchest_gold", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_10"),
    ("int_trchest_advanced", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_10"),
    ("int_trchest_common_normal", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_11"),
    ("int_trchest_bubble", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_11"),
    ("int_trchest_lock", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_13"),
    ("int_trchest_equip", "s_anm_com_machine+1_002_02", "m_anm_com_machine+1_002_02"),
    ("int_trchest_supplybox_01", "s_anm_map02_supplybox+1_001_01", "m_anm_map02_supplybox+1_001_01"),
    ("int_trchest_supplybox_02", "s_anm_map02_supplybox+1_001_01", "m_anm_map02_supplybox+1_001_01"),
    ("int_trchest_supplybox_03", "s_anm_map02_supplybox+1_001_02", "m_anm_map02_supplybox+1_001_02"),
    ("int_trchest_supplybox", "s_anm_map02_supplybox+1_001_01", "m_anm_map02_supplybox+1_001_01"),
    ("int_doodad_supplybox_corp", "s_anm_map02_supplybox+1_001_01", "m_anm_map02_supplybox+1_001_05"),
    ("int_doodad_supplybox_meat", "s_anm_map02_supplybox+1_001_01", "m_anm_map02_supplybox+1_001_06"),
    ("int_doodad_supplybox_drink", "s_anm_map02_supplybox+1_001_01", "m_anm_map02_supplybox+1_001_07"),
    ("int_trchest_common", "s_interactive_treasurechest_1_001_04", "m_interactive_treasurechest+1_001_09"),
    ("int_narrative_common_btomb01", "s_iprop_indie_tombstone+1_001_03", "m_prop_indie_tombstone+1_001_02"),
    ("int_narrative_scene_btombs01", "s_iprop_indie_tombstone+1_001_03", "m_prop_indie_tombstone+1_001_02"),
    ("int_narrative_common_btomb02", "s_iprop_indie_tombstone+1_001_04", "m_prop_indie_tombstone+1_001_02"),
    ("int_narrative_scene_btombs02", "s_iprop_indie_tombstone+1_001_04", "m_prop_indie_tombstone+1_001_02"),
)

# Conditional art-family stem rules when a template's PostModel prefab stores its
# render mesh inside an art FBX rather than directly inside the prefab container.
ART_FAMILY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("int_trchest", ("s_interactive_treasurechest_1_001_04", "s_prop_map02_treasurechest+1_001_01")),
    ("originium_mine", ("s_anm_com_ore+1_001_01", "s_iprop_com_sourcerocks+1_001_01")),
    ("int_doodad_ore_cluster_originium", ("s_anm_com_ore+1_001_01", "s_iprop_com_sourcerocks+1_001_01")),
    ("iron_mine", ("s_anm_com_ore+2_001_01",)),
    ("int_doodad_ore_cluster_iron", ("s_anm_com_ore+2_001_01",)),
    ("copper_mine", ("s_item_widget_copper_01", "s_anm_com_ore+2_001_01")),
    ("int_doodad_ore_cluster_copper", ("s_item_widget_copper_01", "s_anm_com_ore+2_001_01")),
    ("quartz_mine", ("s_anm_com_ore+3_001_01", "s_anm_com_ore+2_001_01")),
    ("amethyst_mine", ("s_anm_com_ore+3_001_01",)),
    ("int_doodad_ore_cluster_quartz", ("s_anm_com_ore+3_001_01", "s_anm_com_ore+2_001_01")),
    ("int_doodad_ore", ("s_anm_com_ore+1_001_01", "s_anm_com_ore+2_001_01")),
    ("sourcerock", ("s_iprop_com_sourcerocks+1_001_01", "s_crock_cine_sourcerocks_1_001_01")),
    ("bbflower", ("a_crop_bbflower_1_postmodel_dynamic",)),
    ("spmushroom", ("s_igreen_map02_dreammushroom+1_001_01",)),
    ("int_doodad_grass_2", ("a_crop_grass_2_postmodel_dynamic", "a_crop_grass_1_postmodel_dynamic")),
    ("int_doodad_grass_spc_2", ("s_gather_hshyazhen+1_002_01", "a_crop_grass_2_postmodel_dynamic")),
    ("int_doodad_grass", ("a_crop_grass_1_postmodel_dynamic",)),
    ("moss", ("a_crop_moss_1_postmodel_dynamic",)),
    ("int_doodad_mushroom_2_1", ("s_gather_mushroom2+1_001_01",)),
    ("int_doodad_mushroom_2_2", ("s_gather_mushroom2+1_002_01", "s_gather_mushroom2+1_001_01")),
    ("int_doodad_mushroom_2_3", ("s_igreen_map02_talosjun+1_001_01",)),
    ("jumpmushroom", ("s_anm_map02_jumpmushroom+1_001_01",)),
    ("int_doodad_mushroom", ("a_mushroom+1_001_01_variant_dynamic", "s_gather_mushroom2+1_001_01")),
    ("int_doodad_flower_spc", ("s_gather_tygather+2_002_01",)),
    ("int_doodad_flower_1", ("s_gather_tygather+1_001_01",)),
    ("int_doodad_flower_2", ("s_gather_tygather+1_002_01",)),
    ("int_doodad_flower", ("s_bush_map02_cityflower+1_001_01", "s_gather_tygather+1_001_01")),
    ("int_rope_port__bottom_ver2", ("s_iprop_com_rope+1_001_04",)),
    ("int_rope_port_bottom_ver2", ("s_iprop_com_rope+1_001_04",)),
    ("int_rope_port_ver2", ("s_iprop_com_rope+1_001_01",)),
    ("int_rope_port_bottom", ("s_anm_com_machine+1_001_03",)),
    ("int_rope_port", ("s_anm_com_machine+1_001_02",)),
    ("int_doodad_artificial", ("s_iprop_com_box+1_002_02", "s_prop_map01_woodenbox+1_001_01")),
    ("int_doodad_grade", ("s_iprop_com_box+1_002_02", "s_prop_map01_woodenbox+1_001_01")),
    ("int_xirang_battleturret_part02", ("s_iprop_map02_battleturret+1_001_03", "s_iprop_map02_battleturret+1_001_01a")),
    ("int_xirang_battleturret", ("s_iprop_map02_battleturret+1_001_01a",)),
    ("int_campfire", ("s_interactive_campfire+1_003_01", "s_interactive_campfire_1_001_01")),
    ("woodenbox", ("s_prop_map01_woodenbox+1_001_01", "s_prop_map01_woodenbox+1_001_02")),
    ("breakablebox", ("s_interactive_breakablebox+1_001",)),
    ("shards_box", ("s_interactive_breakablebox+1_001",)),
    ("int_shards", ("s_interactive_breakablebox+1_001", "s_prop_map01_woodenbox+1_001_01")),
    ("sphub", ("a_sphub+1_001_01_dynamic",)),
    ("protocol_core", ("a_sphub+1_001_01_dynamic",)),
    ("powerpole", ("a_powerpole+3_001_01_dynamic",)),
    ("power_pole", ("a_powerpole+3_001_01_dynamic",)),
    ("miner", ("a_miner+1_001_01_dynamic",)),
    ("int_laser", ("a_laser+1_001_01_dynamic",)),
    ("int_uav_laser", ("a_laser+1_001_01_dynamic",)),
    ("int_switch", ("s_anm_map02_gunswitch+1_002_01a",)),
    ("terminal", ("s_iprop_com_terminal+1_001_01", "s_iprop_com_terminal+1_002_01")),
    ("monitor", ("s_prop_dung02_rdg005monitor+1_001_01",)),
    ("audiotape", ("s_interactive_audiotape+1_001_xs01",)),
    ("btomb01", ("s_iprop_indie_tombstone+1_001_03",)),
    ("btombs01", ("s_iprop_indie_tombstone+1_001_03",)),
    ("btomb02", ("s_iprop_indie_tombstone+1_001_04",)),
    ("btombs02", ("s_iprop_indie_tombstone+1_001_04",)),
    ("int_narrative", ("s_iprop_com_narrative+1_001_01", "s_iprop_com_narrative+1_002_01")),
)


def _color(colors: dict[str, Any], name: str) -> list[float] | None:
    value = colors.get(name)
    if not isinstance(value, dict):
        return None
    return [round(float(value.get(ch, 0.0)), 4) for ch in "rgba"]


def _is_usable_mesh_stem(stem: str) -> bool:
    low = stem.lower()
    if low.startswith(("s_fx_", "fx_", "vfx_")):
        return False
    if PRIMITIVE_HELPER_RE.match(low):
        return False
    if any(tok in low for tok in EXCLUDED_MESH_TOKENS):
        return False
    if SHARD_PIECE_RE.search(low):
        return False
    return True


def _is_vfx_or_helper_material(name: str) -> bool:
    low = name.lower()
    if low.startswith(("m_fx", "m_vfx", "fx_", "vfx_", "m_wurenji")):
        return True
    if any(tok in low for tok in EXCLUDED_MAT_TOKENS):
        return True
    return False


def _prop_world_matrix(
    x: float,
    y: float,
    z: float,
    rx_deg: float = 0.0,
    ry_deg: float = 0.0,
    rz_deg: float = 0.0,
    sx: float = 1.0,
    sy: float = 1.0,
    sz: float = 1.0,
    z_up: bool = False,
) -> list[float]:
    """Column-major exported-OBJ-frame 4x4 matrix ``S * M * S`` (`det3 > 0`).

    Unity applies ``T(pos) * Ry(ry) * Rx(rx) * Rz(rz) * Scale(sx, sy, sz)``.
    Skinned monster FBX meshes (`z_up=True`) have local `+Z` = up and `-Y` =
    forward, so ``Rx(-90 deg)`` precedes ``Scale`` just like ``build_map_npc3d``.
    """
    rx = math.radians(float(rx_deg))
    ry = math.radians(float(ry_deg))
    rz = math.radians(float(rz_deg))
    cx, s_x = math.cos(rx), math.sin(rx)
    cy, s_y = math.cos(ry), math.sin(ry)
    cz, s_z = math.cos(rz), math.sin(rz)

    def xform(ux: float, uy: float, uz: float) -> tuple[float, float, float]:
        if z_up:
            ux, uy, uz = ux, uz, -uy
        ux, uy, uz = ux * sx, uy * sy, uz * sz
        # Rz
        x1 = cz * ux - s_z * uy
        y1 = s_z * ux + cz * uy
        z1 = uz
        # Rx
        x2 = x1
        y2 = cx * y1 - s_x * z1
        z2 = s_x * y1 + cx * z1
        # Ry (Unity left-handed: +Y yaw rotates +Z toward +X)
        x3 = cy * x2 + s_y * z2
        y3 = y2
        z3 = -s_y * x2 + cy * z2
        return x3, y3, z3

    c0 = xform(1.0, 0.0, 0.0)
    c1 = xform(0.0, 1.0, 0.0)
    c2 = xform(0.0, 0.0, 1.0)
    m = [
        c0[0], c0[1], c0[2], 0.0,
        c1[0], c1[1], c1[2], 0.0,
        c2[0], c2[1], c2[2], 0.0,
        float(x), float(y), float(z), 1.0,
    ]
    for col in range(4):
        for row in range(4):
            if (row == 0) != (col == 0):
                m[col * 4 + row] = -m[col * 4 + row]
    return [round(v, 5) for v in m]


def _mul_m16(a: list[float] | tuple[float, ...], b: list[float] | tuple[float, ...]) -> list[float]:
    """Column-major 4x4 matrix multiply ``a * b``."""
    out = [0.0] * 16
    for col in range(4):
        b0, b1, b2, b3 = b[col * 4 : col * 4 + 4]
        for row in range(4):
            out[col * 4 + row] = round(
                a[row] * b0 + a[4 + row] * b1 + a[8 + row] * b2 + a[12 + row] * b3,
                5,
            )
    return out


def _is_identity_m16(m: list[float] | tuple[float, ...]) -> bool:
    return all(abs(m[i] - _IDENTITY_M16[i]) <= 1e-4 for i in range(16))


def _unit_local_matrix_obj(local_tf: dict[str, Any] | None) -> list[float]:
    """Convert ``FactoryUnitConfigAsset.localTransform`` into exported-OBJ-frame ``S * M * S``."""
    if not isinstance(local_tf, dict):
        return list(_IDENTITY_M16)
    pos = local_tf.get("position") or {}
    px = float(pos.get("x") or 0.0)
    py = float(pos.get("y") or 0.0)
    pz = float(pos.get("z") or 0.0)
    raw_sc = local_tf.get("scale")
    sc = float(raw_sc) if isinstance(raw_sc, (int, float)) and float(raw_sc) > 0.0 else 1.0
    rot_node = local_tf.get("rotation") or {}
    if isinstance(rot_node.get("value"), dict):
        rot_node = rot_node["value"]
    qx = float(rot_node.get("x") or 0.0)
    qy = float(rot_node.get("y") or 0.0)
    qz = float(rot_node.get("z") or 0.0)
    qw = float(rot_node.get("w") if rot_node.get("w") is not None else 1.0)
    nrm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if nrm > 1e-6:
        qx, qy, qz, qw = qx / nrm, qy / nrm, qz / nrm, qw / nrm
    else:
        qx, qy, qz, qw = 0.0, 0.0, 0.0, 1.0
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    m = [
        (1.0 - 2.0 * (yy + zz)) * sc, 2.0 * (xy + wz) * sc, 2.0 * (xz - wy) * sc, 0.0,
        2.0 * (xy - wz) * sc, (1.0 - 2.0 * (xx + zz)) * sc, 2.0 * (yz + wx) * sc, 0.0,
        2.0 * (xz + wy) * sc, 2.0 * (yz - wx) * sc, (1.0 - 2.0 * (xx + yy)) * sc, 0.0,
        px, py, pz, 1.0,
    ]
    for col in range(4):
        for row in range(4):
            if (row == 0) != (col == 0):
                m[col * 4 + row] = -m[col * 4 + row]
    return [round(v, 5) for v in m]


def _fallback_shape_and_tint(detail_id: str, kind: str, sub_kind: str) -> tuple[str, list[float], float]:
    """Return ``(shape, rgba_tint, nominal_size_m)`` for procedural fallback & tinting."""
    low = detail_id.lower()
    if "trchest_gold" in low or "gorgeous" in low:
        return "chest", [0.96, 0.74, 0.18, 1.0], 1.25
    if "trchest_high" in low or "trchest_advanced" in low:
        return "chest", [0.92, 0.48, 0.16, 1.0], 1.2
    if "trchest_bubble" in low or "aether" in low:
        return "chest", [0.36, 0.78, 0.96, 1.0], 1.2
    if "trchest" in low:
        return "chest", [0.84, 0.68, 0.32, 1.0], 1.15
    if "goldcoin" in low or "collection_common" in low or "collection_coin" in low or sub_kind == "currency":
        return "crystal", [0.98, 0.86, 0.32, 1.0], 1.1
    if "ore" in low or "_mine" in low or "sourcerock" in low or "quartz" in low or "copper" in low or "iron" in low:
        if "originium" in low:
            return "ore", [0.95, 0.58, 0.14, 1.0], 1.8
        if "quartz" in low or "amethyst" in low:
            return "ore", [0.68, 0.44, 0.94, 1.0], 1.8
        if "copper" in low:
            return "ore", [0.86, 0.48, 0.26, 1.0], 1.6
        return "ore", [0.54, 0.64, 0.74, 1.0], 1.7
    if any(t in low for t in ("flower", "grass", "moss", "mushroom", "plant", "insect", "butterfly")) or (kind == "scenery" and sub_kind == "doodad"):
        return "plant", [0.34, 0.82, 0.44, 1.0], 1.1
    if "woodenbox" in low or "breakablebox" in low or "shards" in low or sub_kind in {"crate", "shards"}:
        return "crate", [0.74, 0.54, 0.34, 1.0], 1.15
    if "rope" in low or "travel_pole" in low or "campfire" in low or "teleport" in low or "sphub" in low or "power" in low:
        return "pylon", [0.26, 0.72, 0.94, 1.0], 2.2
    if kind == "travel" or "jumpmachine" in low or "accelerate" in low or "lifter" in low:
        return "pad", [0.24, 0.84, 0.78, 1.0], 1.8
    if kind == "enemy" or low.startswith("eny_"):
        return "enemy", [0.92, 0.26, 0.24, 1.0], 1.8
    if kind == "narrative" or "narrative" in low or "reading" in low:
        return "doc", [0.76, 0.44, 0.92, 1.0], 1.2
    return "device", [0.86, 0.62, 0.24, 1.0], 1.4


def _prop_category(detail_id: str, kind: str, sub_kind: str) -> str:
    """Coarse 3D filter bucket: ``chest_item``, ``resource``, ``device_travel``, ``enemy``, ``lore``."""
    low = detail_id.lower()
    if kind == "enemy" or low.startswith("eny_"):
        return "enemy"
    if "trchest" in low or sub_kind in {"chest", "currency", "crate", "shards"} or "goldcoin" in low or "collection_common" in low or "collection_coin" in low:
        return "chest_item"
    if kind == "scenery" or sub_kind == "gathering" or "ore" in low or "_mine" in low or any(t in low for t in ("flower", "grass", "moss", "mushroom", "plant")):
        return "resource"
    if kind == "narrative" or "narrative" in low or sub_kind in {"reading_terminal", "scan_trace"}:
        return "lore"
    return "device_travel"


def _stem_match_score(part_core: str, mat_name_low: str) -> int:
    """Score how closely a container Material name matches a mesh stem (`0` = unrelated)."""
    mcore = re.sub(r"^(?:m|mi)_", "", mat_name_low)
    if mcore == part_core:
        return 100
    p_base = VARIANT_TAIL_RE.sub(r"\1", part_core)
    m_base = VARIANT_TAIL_RE.sub(r"\1", mcore)
    if p_base == m_base:
        return 75
    p_toks = [t for t in re.split(r"[_+]", p_base) if t and not t.isdigit()]
    m_toks = [t for t in re.split(r"[_+]", m_base) if t and not t.isdigit()]
    shared = sum(1 for t in p_toks if t in m_toks and len(t) >= 3)
    return shared * 15 if shared >= 2 else 0


def _door_variant_models(fields: dict[str, Any]):
    """Only enabled, explicit template overrides supply a distinct door model."""
    for row in fields.get("templateVariant") or ():
        key = row.get("key")
        override = (row.get("value") or {}).get("modelId") or {}
        if key and override.get("enabled") is True and override.get("value"):
            yield key, override["value"]


class _PropAssetCatalog:
    def __init__(self, layout: ExportLayout, out_dir: Path | None = None) -> None:
        self.layout = layout
        self.out_dir = out_dir or DEFAULT_OUTPUT
        self.posed_dir = self.out_dir / "posed"
        self._acl_cache_path = (
            OUT_DIR / "_build" / "prop3d_acl_poses.json"
            if self.out_dir == DEFAULT_OUTPUT
            else self.out_dir / "_prop3d_acl_poses.json"
        )
        self.store = UnityObjectStore.for_export(layout.root)
        self.beacon = fixture_bindings(layout, self.store)
        self.mesh_dir = layout.unity_type_dir("Mesh")

        # Index Mesh OBJs by PathID, exact stem, and LOD-stripped stem
        self.mesh_by_pid: dict[str, str] = {}
        self.lod_meshes: dict[str, dict[int, str]] = defaultdict(dict)
        self.lod_mesh_candidates: dict[tuple[str, int], list[str]] = defaultdict(list)
        self._lod_mesh_bytes: dict[tuple[str, int], int] = {}
        self._obj_vcount_zbounds_cache: dict[str, tuple[int, float, float]] = {}
        self.monster_stems: dict[str, list[str]] = defaultdict(list)
        if self.mesh_dir.is_dir():
            for path in sorted(self.mesh_dir.iterdir(), key=lambda p: p.name):
                m = PID_FILE_RE.match(path.name)
                if not m or m.group(3).lower() != "obj":
                    continue
                stem = m.group(1)
                pid_hex = m.group(2).upper()
                self.mesh_by_pid.setdefault(pid_hex, path.name)
                if not _is_usable_mesh_stem(stem):
                    continue
                lm = LOD_STEM_RE.match(stem)
                if lm:
                    base_stem = lm.group(1).lower()
                    lod = int(lm.group(2))
                else:
                    base_stem = stem.lower()
                    lod = 0
                self.lod_mesh_candidates[(base_stem, lod)].append(path.name)
                fsize = path.stat().st_size
                if fsize > self._lod_mesh_bytes.get((base_stem, lod), -1):
                    self._lod_mesh_bytes[(base_stem, lod)] = fsize
                    self.lod_meshes[base_stem][lod] = path.name
                if base_stem.startswith("s_monster_") and "_plane_" not in base_stem:
                    toks = base_stem.split("_")
                    for tok in toks[2:]:
                        if len(tok) >= 3 and not tok.isdigit():
                            if base_stem not in self.monster_stems[tok]:
                                self.monster_stems[tok].append(base_stem)

        # Index Texture2D PNGs by PathID, exact stem, and variant-family diffuse count
        self.tex_by_pid: dict[str, str] = {}
        self.tex_by_stem: dict[str, str] = {}
        self.diffuse_stems_by_family: dict[str, list[str]] = defaultdict(list)
        tex_dir = layout.unity_type_dir("Texture2D")
        if tex_dir.is_dir():
            for path in sorted(tex_dir.iterdir(), key=lambda p: p.name):
                m = PID_FILE_RE.match(path.name)
                if not m or m.group(3).lower() != "png":
                    continue
                tstem = m.group(1).lower()
                self.tex_by_pid.setdefault(m.group(2).upper(), path.name)
                self.tex_by_stem.setdefault(tstem, path.name)
                if tstem.startswith("t_") and tstem.endswith("_d"):
                    core_d = tstem[2:-2]
                    fam_d = VARIANT_TAIL_RE.sub(r"\1", core_d)
                    if core_d not in self.diffuse_stems_by_family[fam_d]:
                        self.diffuse_stems_by_family[fam_d].append(core_d)

        # Load published Assets mesh->material relations when available
        self.mesh_rel_materials: dict[str, list[tuple[str, str]]] = {}
        if ASSETS_RELATIONS_PATH.is_file():
            rel_doc = read_json(ASSETS_RELATIONS_PATH) or {}
            rels = rel_doc.get("relations", rel_doc)
            if isinstance(rels, dict):
                for rel_key, rel_val in rels.items():
                    if not str(rel_key).startswith("Unity/Mesh/") or not isinstance(rel_val, dict):
                        continue
                    pairs: list[tuple[str, str]] = []
                    for m_entry in rel_val.get("materials") or []:
                        if not isinstance(m_entry, dict):
                            continue
                        m_name = str(m_entry.get("name") or "").strip()
                        m_rel = str(m_entry.get("rel") or "").strip()
                        if _is_vfx_or_helper_material(m_name):
                            continue
                        mm = MAT_REL_RE.match(m_rel)
                        doc_file = m_rel.rsplit("/", 1)[-1] if mm else ""
                        if m_name and doc_file:
                            pairs.append((m_name, doc_file))
                    if pairs:
                        self.mesh_rel_materials[str(rel_key)] = pairs

        # Load ModelTable + InteractiveData modelId mapping (`$type`/`$value` and `typeName`/`fields`)
        mt_doc = read_json(layout.json_dir / "GameplayConfig" / "ModelTable.json") or {}
        self.model_table: dict[str, dict[str, Any]] = mt_doc.get("data") or {}
        self.model_table_ci: dict[str, str] = {k.lower(): k for k in self.model_table}
        self.interactive_model_ids: dict[str, tuple[str, float]] = {}
        self.known_interactive_ids: set[str] = set()
        door_variants: dict[str, set[tuple[str, float]]] = defaultdict(set)
        idata_dir = DATASETS_DIR / "interactive-data"
        if idata_dir.is_dir():
            for shard in sorted(idata_dir.glob("records.*.json")):
                doc = read_json(shard) or {}
                recs = doc.get("records", doc)
                it = recs.values() if isinstance(recs, dict) else recs
                for rec in it:
                    fields = (rec.get("payload") or {}).get("fields") or {}
                    did = str(fields.get("id") or fields.get("name") or "").strip()
                    if not did:
                        continue
                    self.known_interactive_ids.add(did)
                    for comp in fields.get("componentList") or []:
                        ctype = str(comp.get("$type") or comp.get("typeName") or "")
                        if "InteractiveModelComponentData" in ctype:
                            cf = comp.get("$value") or comp.get("fields") or {}
                            mid = str(cf.get("modelId") or "").strip()
                            raw_ms = cf.get("modelScale")
                            if isinstance(raw_ms, dict):
                                mscale = float(raw_ms.get("value") or 1.0)
                            else:
                                mscale = float(raw_ms or 1.0)
                            if mid:
                                self.interactive_model_ids[did] = (mid, mscale if mscale > 0 else 1.0)
                            break

                    if did == "int_system_spaceship_room_door":
                        scale = self.interactive_model_ids.get(did, ("", 1.0))[1]
                        for key, model in _door_variant_models(fields):
                            if model in self.model_table:
                                door_variants[key].add((model, scale))
        for key, choices in door_variants.items():
            if len(choices) == 1 and key not in self.known_interactive_ids:
                self.interactive_model_ids[key] = next(iter(choices))
                self.known_interactive_ids.add(key)

        # Discover FactoryUnitConfigAsset & FacBuildingRendererMono MonoScript PathIDs dynamically
        self._fac_unit_script_pids: set[int] = {
            int(ms.path_id)
            for ms in self.store.rows("MonoScript", "*FactoryUnitConfigAsset*")
            if str(ms.object_name) == "FactoryUnitConfigAsset"
        }
        self._fac_renderer_script_pids: set[int] = {
            int(ms.path_id)
            for ms in self.store.rows("MonoScript", "*FacBuildingRendererMono*")
            if str(ms.object_name) == "FacBuildingRendererMono"
        }
        self.mb_rows_by_obj_name: dict[str, list[Any]] = defaultdict(list)
        for spid in sorted(self._fac_unit_script_pids):
            for row in self.store.iter_rows_by_script_path_id(spid, "MonoBehaviour"):
                oname = str(row.object_name or "").strip().lower()
                if oname:
                    self.mb_rows_by_obj_name[oname].append(row)

        # Load Factory building & wrapper tables for multi-part turrets, pylons, pedestals, and machines
        self.fac_wrapper_to_building: dict[str, str] = {}
        ifwt = read_json(layout.table_dir / "InteractiveFacWrapperTable.json") or {}
        if isinstance(ifwt, dict):
            for fac_id, frow in ifwt.items():
                if isinstance(frow, dict) and frow.get("interactiveTemplateId"):
                    self.fac_wrapper_to_building[str(frow["interactiveTemplateId"]).strip().lower()] = str(fac_id).strip()

        self.fac_render_spec: dict[str, tuple[str, str]] = {}
        fbrt = read_json(layout.table_dir / "FactoryBuildingRendererTemplateTable.json") or {}
        if isinstance(fbrt, dict):
            for rk, rrow in fbrt.items():
                if not isinstance(rrow, dict):
                    continue
                m_render = str(rrow.get("machineRenderId") or "").strip()
                base_u = str(rrow.get("nonLogisticBaseUnit") or rrow.get("logisticBaseUnit") or "").strip()
                if not m_render:
                    continue
                self.fac_render_spec[str(rk).strip().lower()] = (m_render, base_u)
                m_id = str(rrow.get("machineId") or "").strip().lower()
                if m_id:
                    is_primary = str(rrow.get("machineModeType") or "") == "normal" and int(rrow.get("machineLevel") or 0) == 0
                    if is_primary or m_id not in self.fac_render_spec:
                        self.fac_render_spec[m_id] = (m_render, base_u)

        fbt = read_json(layout.table_dir / "FactoryBuildingTable.json") or {}
        if isinstance(fbt, dict):
            for bid, brow in fbt.items():
                if not isinstance(brow, dict):
                    continue
                rmap = brow.get("rendererTemplateMap") or {}
                def_k = str(brow.get("defaultRendererTemplate") or "normal__0")
                spec = rmap.get(def_k) or (next(iter(rmap.values()), None) if isinstance(rmap, dict) else None)
                if isinstance(spec, dict) and spec.get("machineRenderId"):
                    m_render = str(spec["machineRenderId"]).strip()
                    base_u = str(spec.get("nonLogisticBaseUnit") or spec.get("logisticBaseUnit") or "").strip()
                    self.fac_render_spec[str(bid).strip().lower()] = (m_render, base_u)

        # Scan ASSET_MAPS once for all ModelTable prefab + _ecs.prefab containers + shaders
        targets: set[str] = set()
        self.containers_by_model_id: dict[str, list[str]] = defaultdict(list)
        for mid, row in self.model_table.items():
            raw_path = str(row.get("path") or "").strip().casefold().replace("\\", "/")
            if not raw_path:
                continue
            targets.add(raw_path)
            self.containers_by_model_id[mid].append(raw_path)
            if raw_path.endswith("_postmodel.prefab"):
                stem = raw_path.rsplit("/", 1)[-1].replace("_postmodel.prefab", "")
                for sub in ("gameplay/interactives/postmodels", "gameplay/actors/postmodels/enemies"):
                    ecs = f"assets/beyond/ecspostmodelgen/dynamicassets/{sub}/{stem}_postmodel_ecs.prefab"
                    targets.add(ecs)
                    self.containers_by_model_id[mid].append(ecs)

        self.container_assets: dict[str, dict[str, dict[str, set[int]]]] = defaultdict(lambda: defaultdict(dict))
        self._shaders: dict[int, set[str]] = defaultdict(set)
        for layer, name in ASSET_MAPS:
            am_path = layout.asset_map_dir(layer) / name
            if not am_path.is_file():
                continue
            for (asset_kind, cont), rows in scan_asset_map_containers(am_path, targets).items():
                dest = self.container_assets[cont][asset_kind]
                for obj_name, pids in rows.items():
                    dest.setdefault(obj_name, set()).update(pids)
            for pid, names in scan_asset_map_shaders(am_path).items():
                self._shaders[int(pid)].update(names)

        # Index all non-VFX Material documents in Unity.sqlite (covers M_gather_*, M_imod_*, *_vat, etc.)
        self.mat_docs_by_name: dict[str, str] = {}
        self.mat_docs_vat_by_stem: dict[str, str] = {}
        for row in self.store.rows("Material", "*"):
            obj_name = str(row.object_name)
            low = obj_name.lower()
            if _is_vfx_or_helper_material(low):
                continue
            self.mat_docs_by_name.setdefault(low, str(row.name))
            vm = VAT_MATERIAL_RE.match(low)
            if vm:
                self.mat_docs_vat_by_stem.setdefault(vm.group(1).lower(), str(row.name))

        # Index Animator FBX hierarchies in Unity.sqlite (e.g. `eny_0080_reaper_postmodel_p*.fbx`)
        self.anim_fbx_by_obj_name: dict[str, str] = {}
        for row in self.store.rows("Animator", "*.fbx"):
            oname_low = str(row.object_name or "").strip().lower()
            rname = str(row.name or "")
            if oname_low and rname.lower().endswith(".fbx"):
                if oname_low not in self.anim_fbx_by_obj_name:
                    self.anim_fbx_by_obj_name[oname_low] = rname

        # Index monster idle / fightidle ACL clips for skeletal deformation of enemy FBX templates
        self.monster_acl_clips: dict[str, str] = {}
        for row in self.store.rows("AnimationClip", "A_monster_*idle*"):
            cname = str(row.object_name or "").strip()
            if cname:
                self.monster_acl_clips.setdefault(cname.lower(), cname)
        self._acl_pose_cache: dict[str, dict[int, dict[str, Any]]] = {}
        self._acl_checked_clips: set[str] = set()

        self.meshes: list[dict[str, Any]] = []
        self._mesh_idx: dict[str, int] = {}
        self._mesh_bounds: dict[int, tuple[float, bool, int]] = {}
        self.materials: list[dict[str, Any]] = []
        self._mat_idx: dict[str, int] = {}
        self._parsed_mat_cache: dict[str, dict[str, Any] | None] = {}
        self.templates: dict[str, dict[str, Any]] = {}

    def _find_monster_idle_clip(
        self,
        model_id_low: str,
        part_stems: list[str] | tuple[str, ...] = (),
    ) -> str | None:
        if not self.monster_acl_clips:
            return None
        slugs: list[str] = []
        clean_mid = re.sub(r"_postmodel$", "", model_id_low.strip().lower())
        em = ENEMY_ID_RE.match(clean_mid)
        raw_slug = em.group(2) if em else clean_mid.removeprefix("eny_")
        if raw_slug:
            slugs.append(raw_slug)
            no_var = re.sub(r"_(?:chrdg|wrdg|sp|ex|b|c|\d+)$", "", raw_slug)
            if no_var and no_var not in slugs:
                slugs.append(no_var)
            no_digits = re.sub(r"\d+$", "", no_var or raw_slug)
            if no_digits and no_digits not in slugs:
                slugs.append(no_digits)
        for pst in part_stems:
            pm = re.match(r"^s_monster_(?:(?:boss|elite|enemy)_)?([a-z0-9]+)", pst.lower())
            if pm and pm.group(1) not in slugs:
                slugs.append(pm.group(1))
        for s in slugs:
            for pat in (
                f"a_monster_{s}_idle",
                f"a_monster_{s}_01_idle",
                f"a_monster_enemy_{s}_idle",
                f"a_monster_elite_{s}_idle",
                f"a_monster_boss_{s}_idle",
                f"a_monster_boss_{s}_01_idle",
                f"a_monster_{s}_fightidle",
                f"a_monster_{s}_01_fightidle",
                f"a_monster_enemy_{s}_fightidle",
                f"a_monster_elite_{s}_fightidle",
                f"a_monster_boss_{s}_fightidle",
                f"a_monster_boss_{s}_01_fightidle",
            ):
                hit = self.monster_acl_clips.get(pat)
                if hit:
                    return hit
        return None

    def prewarm_enemy_acl_clips(self, enemy_detail_ids: set[str]) -> None:
        if not enemy_detail_ids or not self.monster_acl_clips:
            return
        wanted_clips: set[str] = set()
        for did in sorted(enemy_detail_ids):
            mid, _ = self._resolve_model_id(did)
            cand_key = (mid or did).lower()
            if cand_key not in self.anim_fbx_by_obj_name and f"{cand_key}_postmodel" not in self.anim_fbx_by_obj_name:
                continue
            clip = self._find_monster_idle_clip(cand_key)
            if clip and clip.lower() not in self._acl_checked_clips:
                wanted_clips.add(clip)
                self._acl_checked_clips.add(clip.lower())
        if wanted_clips:
            decoded = resolve_acl_clip_pose0(self.layout, wanted_clips, self._acl_cache_path)
            self._acl_pose_cache.update(decoded)

    def _get_acl_pose(self, clip_name: str) -> dict[int, dict[str, Any]] | None:
        clow = clip_name.strip().lower()
        if clow not in self._acl_checked_clips:
            self._acl_checked_clips.add(clow)
            decoded = resolve_acl_clip_pose0(self.layout, [clip_name], self._acl_cache_path)
            self._acl_pose_cache.update(decoded)
        return self._acl_pose_cache.get(clow)

    def _shader_name(self, payload: dict[str, Any]) -> str | None:
        pid = (payload.get("m_Shader") or {}).get("m_PathID")
        names = self._shaders.get(int(pid), set()) if pid else set()
        return next(iter(names)) if len(names) == 1 else None

    def _inspect_mesh_bounds(
        self,
        filename: str,
        custom_path: Path | None = None,
        force_y_up: bool = False,
    ) -> tuple[float, bool, int]:
        """Return ``(max_extent_m, is_z_up, submesh_count)`` from exported OBJ."""
        path = custom_path if custom_path is not None else (self.mesh_dir / filename)
        low = filename.lower()
        force_z_up = False if force_y_up else low.startswith("s_monster_")
        if not path.is_file():
            return 1.4, force_z_up, 1
        min_x = min_y = min_z = float("inf")
        max_x = max_y = max_z = float("-inf")
        count = 0
        group_has_faces: list[bool] = []
        any_faces = False
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if line.startswith("v "):
                        parts = line.split()
                        if len(parts) >= 4:
                            vx, vy, vz = float(parts[1]), float(parts[2]), float(parts[3])
                            if vx < min_x: min_x = vx
                            if vx > max_x: max_x = vx
                            if vy < min_y: min_y = vy
                            if vy > max_y: max_y = vy
                            if vz < min_z: min_z = vz
                            if vz > max_z: max_z = vz
                            count += 1
                    elif line.startswith("g "):
                        group_has_faces.append(False)
                    elif line.startswith("f "):
                        any_faces = True
                        if group_has_faces:
                            group_has_faces[-1] = True
        except OSError:
            return 1.4, force_z_up, 1
        sub_cnt = sum(1 for has_f in group_has_faces if has_f)
        if sub_cnt == 0:
            sub_cnt = 1 if any_faces else 1
        if count == 0:
            return 1.4, force_z_up, sub_cnt
        top_reach = max_z if force_z_up else max_y
        ext = max(max_x - min_x, max_y - min_y, max_z - min_z, top_reach, 0.4)
        return round(ext, 3), force_z_up, sub_cnt

    def intern_mesh(
        self,
        filename: str,
        tier: str,
        *,
        custom_rel: str | None = None,
        custom_path: Path | None = None,
        force_y_up: bool = False,
    ) -> tuple[int, float, bool, int]:
        rel = custom_rel or f"Unity/Mesh/{filename}"
        idx = self._mesh_idx.get(rel)
        if idx is None:
            idx = len(self.meshes)
            self._mesh_idx[rel] = idx
            ext, z_up, sub_cnt = self._inspect_mesh_bounds(filename, custom_path=custom_path, force_y_up=force_y_up)
            self._mesh_bounds[idx] = (ext, z_up, sub_cnt)
            self.meshes.append({"rel": rel, "tier": tier, "size": ext, "zUp": z_up, "submeshes": sub_cnt})
        ext, z_up, sub_cnt = self._mesh_bounds[idx]
        return idx, ext, z_up, sub_cnt

    def _texture_slot(self, tex_envs: dict[str, Any], slots: tuple[str, ...]) -> dict[str, Any] | None:
        for slot in slots:
            env = tex_envs.get(slot) or {}
            tex = env.get("m_Texture") or {}
            pid = tex.get("m_PathID")
            if tex.get("IsNull") or not pid:
                continue
            fname = self.tex_by_pid.get(_pid_hex(int(pid)))
            if not fname:
                continue
            scale = env.get("m_Scale") or {}
            offset = env.get("m_Offset") or {}
            out: dict[str, Any] = {"slot": slot, "rel": f"Unity/Texture2D/{fname}", "tier": "direct"}
            st = [
                float(scale.get("X", 1.0)),
                float(scale.get("Y", 1.0)),
                float(offset.get("X", 0.0)),
                float(offset.get("Y", 0.0)),
            ]
            if st != [1.0, 1.0, 0.0, 0.0]:
                out["st"] = [round(v, 5) for v in st]
            return out
        return None

    def _parallax(
        self,
        payload: dict[str, Any],
        tex_envs: dict[str, Any],
        floats: dict[str, Any],
        colors: dict[str, Any],
    ) -> dict[str, Any] | None:
        keywords = set(payload.get("m_ValidKeywords") or [])
        if "_PARALLAX_MAP" not in keywords:
            return None

        def number(name: str, default: float) -> float:
            val = floats.get(name)
            return float(val) if isinstance(val, (int, float)) else default

        intensity = number("_ParallaxIntensity", 1.0)
        bright = _color(colors, "_ParallaxColor") or [0.0, 0.0, 0.0, 1.0]
        dark = _color(colors, "_ParallaxColorDark") or [0.0, 0.0, 0.0, 1.0]
        out: dict[str, Any] = {
            "bright": [round(v * intensity, 4) for v in bright[:3]],
            "dark": [round(v * intensity, 4) for v in dark[:3]],
            "fresnelPower": float(int(number("_ParallaxFresnelStrength", 1.0))),
            "pulseMinimum": round(number("_ParallaxMinBrightness", 0.0), 4),
            "maskChannel": int(number("_ParallaxMaskChannel", 0.0)),
            "tilling": round(number("_ParallaxTilling", 1.0), 4),
            "noiseTilling": round(number("_ParallaxNoiseMapTilling", 1.0), 4),
            "depth": round(number("_ParallaxStrength", 0.0), 4),
            "worldSpace": "_PARALLAX_MAP_WORLDSPACE" in keywords,
        }
        for key, slot in (("pattern", "_ParallaxMap"), ("noise", "_ParallaxNoiseMap")):
            tex = self._texture_slot(tex_envs, (slot,))
            if tex:
                tex.pop("st", None)
                out[key] = tex
        return out

    def _material_from_doc(self, doc_name: str, label: str, tier: str) -> dict[str, Any] | None:
        cache_k = f"{doc_name}|{label}|{tier}"
        if cache_k in self._parsed_mat_cache:
            cached = self._parsed_mat_cache[cache_k]
            return dict(cached) if cached is not None else None

        try:
            payload = self.store.read_json("Material", doc_name) or {}
        except KeyError:
            payload = {}
        if not payload:
            self._parsed_mat_cache[cache_k] = None
            return None
        shader = self._shader_name(payload)
        classified = classify(payload, shader)
        family = str(classified.get("family") or "")
        # Reject pure VFX / decal / volumetric / water shaders so solid props never render as particle or decal boxes
        if family.startswith("vfx") or family in {"decal", "volumetricBeam", "water", "waterProxy", "waterDecal"}:
            self._parsed_mat_cache[cache_k] = None
            return None

        saved = payload.get("m_SavedProperties") or {}
        tex_envs = saved.get("m_TexEnvs") or {}
        floats = saved.get("m_Floats") or {}
        colors = saved.get("m_Colors") or {}
        keywords = set(payload.get("m_ValidKeywords") or [])
        keywords.update(str(payload.get("m_ShaderKeywords") or "").split())

        textures: dict[str, Any] = {}
        mro_slots = ("_MetallicGlossMap", "_MROMap") if family == "characterNpr" else MRO_SLOTS
        for key, slots in (
            ("base", BASE_SLOTS),
            ("mro", mro_slots),
            ("normal", NORMAL_SLOTS),
            ("emissive", EMISSIVE_SLOTS),
        ):
            tex = self._texture_slot(tex_envs, slots)
            if tex:
                textures[key] = tex

        out: dict[str, Any] = {
            "name": label,
            "tier": tier,
            "shader": shader,
            **classified,
        }
        if out.get("look") == "hidden":
            out["look"] = "lit"

        # Fix false alphaTest on solid surfaces:
        # 1. HGRP/LitEffect chests/props serialize _ALPHATEST_ON + _DitherTransparentAlpha for runtime
        #    dissolve fade-out when opened; closed world instances are opaque.
        # 2. _TWO_BASEMAP (layout != 0) packs Metallic or Height/EmissiveMask into base.a, never cutout alpha.
        # 3. CharacterNPR body/cloth materials store non-cutout masks in base.a unless hair/fur/leaf cards.
        is_char_npr = bool(shader and "CharacterNPR" in shader)
        low_lbl = label.lower()
        is_cutout_card = (
            family in CUTOUT_FAMILIES
            or any(tok in low_lbl for tok in ("cardmesh", "foliage", "grass", "crop", "bush", "flower", "gather_", "vine", "leaf", "hair", "fur"))
        )
        # Preserve genuine AlphaTest cutout cards on HGRP/LitEffect (e.g. TP Point
        # floating characters M_interactive_campfire+1_003_03, leaf cards M_igreen_*)
        # where layout == 0 (RGBA _BaseColorMap), _EnableAlphaTest == 1, queue == 2450,
        # and _UseDissolve == 0 (not a runtime chest dissolve).
        is_genuine_lit_cutout = (
            out.get("layout", 0) == 0
            and float(floats.get("_EnableAlphaTest") or 0.0) >= 0.5
            and int(payload.get("m_CustomRenderQueue") or 0) == 2450
            and float(floats.get("_UseDissolve") or 0.0) < 0.5
            and "treasurechest" not in low_lbl
            and not is_char_npr
        )
        if out.get("blend") == "alphaTest" and not is_cutout_card and not is_genuine_lit_cutout:
            if (
                family == "litEffect"
                or floats.get("_DitherTransparentAlpha") == 1
                or (out.get("layout", 0) != 0 and out.get("clipChannel", 0) == 0)
                or is_char_npr
            ):
                out["blend"] = "opaque"
                out.pop("clip", None)
                out.pop("clipChannel", None)

        # Foliage `_M` / `_NRO` maps pack RG tangent normal + B roughness + A translucency mask (not DXT5nm and not AO)
        norm_rel_low = str((textures.get("normal") or {}).get("rel") or "").lower()
        is_foliage_packed_nm = (
            family in {"leaf", "grass", "cardMesh", "foliageGlow"}
            or (is_cutout_card and ("_m_p" in norm_rel_low or "_nro_p" in norm_rel_low))
        )
        if is_foliage_packed_nm and not isinstance(floats.get("_BaseTextureMapCount"), (int, float)):
            out["layout"] = 2

        if textures:
            out["textures"] = textures

        avatar_colors = [colors.get(s) for s in ("_CustomizeBaseColor", "_CustomizeBaseTintColor", "_CustomizeAddTintColor")]
        if "_CUSTOMIZE_AVATAR" in keywords and all(isinstance(c, dict) for c in avatar_colors):
            out["avatar"] = [[round(float(c.get(ch, 1.0)), 4) for ch in "rgb"] for c in avatar_colors]

        bc = _color(colors, "_BaseColor") or _color(colors, "_Color")
        if bc and family != "hlod":
            out["baseColor"] = bc
        em = resolve_emissive_color(payload, family)
        if em:
            out["emissiveColor"] = em
        for k in (
            "_BaseColorBrighterScale",
            "_BaseColorTintCover",
            "_Metallic",
            "_RoughnessMin",
            "_RoughnessMax",
            "_NormalScale",
            "_OcclusionStrength",
        ):
            if isinstance(floats.get(k), (int, float)):
                out[k.lstrip("_")] = round(float(floats[k]), 4)
        if is_foliage_packed_nm and "OcclusionStrength" not in out:
            out["OcclusionStrength"] = 0.0
        if is_char_npr and "mro" not in textures:
            out["RoughnessMin"] = 0.56
            out["RoughnessMax"] = 0.84
            out["Metallic"] = 0.06
        if floats.get("_Cull") == 0:
            out["cull"] = 0

        parallax = self._parallax(payload, tex_envs, floats, colors)
        if parallax:
            out["parallax"] = parallax

        out.update(extract_surface_layers(payload, shader, family, self._texture_slot))

        self._parsed_mat_cache[cache_k] = out
        return dict(out)

    def _fallback_material_from_textures(self, core_stem: str, fallback_tint: list[float]) -> dict[str, Any]:
        """Build a conditional PBR material directly from matching `T_<stem>_{D,MRO,NRO,N,E}` textures."""
        cands = [core_stem]
        fam = VARIANT_TAIL_RE.sub(r"\1", core_stem)
        # Only fall back across size variants (e.g. tyketosis+1_001_02 -> _01) when the
        # entire family owns a single shared diffuse texture!
        fam_diffuses = self.diffuse_stems_by_family.get(fam, [])
        if core_stem not in fam_diffuses and len(fam_diffuses) == 1:
            cands.append(fam_diffuses[0])

        chosen_core = next(
            (c for c in cands if f"t_{c}_d" in self.tex_by_stem or f"t_{c}_b" in self.tex_by_stem),
            None,
        )
        is_plant = any(tok in core_stem for tok in ("crop_", "gather_", "bush_", "grass_", "flower", "igreen_", "mushroom"))
        textures: dict[str, Any] = {}
        layout = 0
        if chosen_core:
            d_file = self.tex_by_stem.get(f"t_{chosen_core}_d") or self.tex_by_stem.get(f"t_{chosen_core}_b")
            if d_file:
                textures["base"] = {"slot": "_BaseColorMap", "rel": f"Unity/Texture2D/{d_file}", "tier": "conditional"}
            nro_file = self.tex_by_stem.get(f"t_{chosen_core}_nro")
            m_pack_file = self.tex_by_stem.get(f"t_{chosen_core}_m") if is_plant else None
            mro_file = self.tex_by_stem.get(f"t_{chosen_core}_mro")
            n_file = self.tex_by_stem.get(f"t_{chosen_core}_n")
            if nro_file:
                layout = 1
                textures["normal"] = {"slot": "_NormalMap", "rel": f"Unity/Texture2D/{nro_file}", "tier": "conditional"}
            elif m_pack_file:
                layout = 2
                textures["normal"] = {"slot": "_NormalMap", "rel": f"Unity/Texture2D/{m_pack_file}", "tier": "conditional"}
            else:
                if mro_file:
                    textures["mro"] = {"slot": "_MROMap", "rel": f"Unity/Texture2D/{mro_file}", "tier": "conditional"}
                if n_file:
                    textures["normal"] = {"slot": "_NormalMap", "rel": f"Unity/Texture2D/{n_file}", "tier": "conditional"}

        mat_row: dict[str, Any] = {
            "name": f"M_{core_stem}",
            "tier": "conditional" if textures else "structuralOnly",
            "look": "lit",
            "layout": layout,
            "blend": "alphaTest" if (textures and is_plant) else "opaque",
            "cull": 0 if is_plant else 2,
            "RoughnessMin": 0.45 if layout == 0 else 0.0,
            "RoughnessMax": 0.82 if layout == 0 else 1.0,
            "Metallic": 0.06,
            "baseColor": [1.0, 1.0, 1.0, 1.0] if textures else fallback_tint,
        }
        if is_plant and layout == 2:
            mat_row["OcclusionStrength"] = 0.0
        if mat_row["blend"] == "alphaTest":
            mat_row["clip"] = 0.5
        if textures:
            mat_row["textures"] = textures
        return mat_row

    def resolve_material_for_submesh(
        self,
        part_stem: str,
        lod0_filename: str,
        submesh_idx: int,
        submesh_count: int,
        part_count: int,
        container_mat_pids: set[int] | None,
        explicit_mat_name: str | None,
        fallback_tint: list[float],
    ) -> int:
        cache_key = (
            f"{part_stem.lower()}|sub{submesh_idx}/{submesh_count}|p{part_count}|"
            f"{explicit_mat_name or ''}|{','.join(str(p) for p in sorted(container_mat_pids or ()))}"
        )
        cached = self._mat_idx.get(cache_key)
        if cached is not None:
            return cached

        low = part_stem.lower()
        core = re.sub(r"^(?:s|a|p)_", "", low)
        core_no_dyn = re.sub(r"_(?:variant_)?dynamic$", "", core)
        sub_letter = chr(ord("a") + submesh_idx) if submesh_count > 1 and submesh_idx < 8 else ""
        mat_row: dict[str, Any] | None = None

        # 0. Explicit verified chest/supplybox skin material
        if explicit_mat_name:
            doc_n = self.mat_docs_by_name.get(explicit_mat_name.lower())
            if doc_n:
                mat_row = self._material_from_doc(doc_n, explicit_mat_name, "conditional")

        # 1. Published Assets relations.json mesh->material join
        if mat_row is None and lod0_filename:
            rel_pairs = self.mesh_rel_materials.get(f"Unity/Mesh/{lod0_filename}") or []
            cand_rel_mat: dict[str, Any] | None = None
            if len(rel_pairs) == 1 and submesh_count == 1:
                m_name, doc_n = rel_pairs[0]
                cand_rel_mat = self._material_from_doc(doc_n, m_name, "conditional")
            elif submesh_idx < len(rel_pairs) and len(rel_pairs) == submesh_count:
                m_name, doc_n = rel_pairs[submesh_idx]
                cand_rel_mat = self._material_from_doc(doc_n, m_name, "conditional")
            if cand_rel_mat and (cand_rel_mat.get("textures") or {}).get("base"):
                mat_row = cand_rel_mat

        # 2. Container Material PathIDs from ASSET_MAPS, matched to this mesh stem!
        solid_candidates: list[tuple[int, str, dict[str, Any]]] = []
        if (mat_row is None or not (mat_row.get("textures") or {}).get("base")) and container_mat_pids:
            for pid in sorted(container_mat_pids):
                for r in self.store.rows_by_path_id(pid):
                    if r.type != "Material":
                        continue
                    rname = str(r.object_name)
                    if _is_vfx_or_helper_material(rname):
                        continue
                    parsed = self._material_from_doc(str(r.name), rname, "exact")
                    if parsed is None:
                        continue
                    has_tex = bool((parsed.get("textures") or {}).get("base"))
                    score = _stem_match_score(core_no_dyn, rname.lower())
                    if sub_letter and rname.lower().endswith(sub_letter):
                        score += 20
                    if has_tex:
                        score += 5
                    solid_candidates.append((score, rname.lower(), parsed))
            if solid_candidates:
                solid_candidates.sort(key=lambda item: (-item[0], item[1]))
                best_score, _, best_parsed = solid_candidates[0]
                # Accept strong stem match, or single-mesh prefab with a single solid container material
                if best_score >= 30:
                    mat_row = best_parsed
                elif part_count == 1 and len(solid_candidates) == 1:
                    mat_row = best_parsed
                elif part_count == 1 and submesh_count > 1 and submesh_idx < len(solid_candidates):
                    ordered = sorted(solid_candidates, key=lambda item: item[1])
                    mat_row = ordered[submesh_idx][2]

        # 3. Stem-matched Material in Unity.sqlite (including ECS *_vat materials)
        if mat_row is None:
            cands: list[str] = []
            if sub_letter:
                cands.extend([f"m_{core}{sub_letter}", f"m_{core_no_dyn}{sub_letter}"])
                if VARIANT_TAIL_RE.match(core_no_dyn):
                    cands.append(f"m_{core_no_dyn}{sub_letter}")
            cands.extend([
                f"m_{core}",
                f"m_{core_no_dyn}",
                re.sub(r"([0-9]{2})[a-d]$", r"\1", f"m_{core_no_dyn}"),
                f"m_iprop_com_{core_no_dyn}",
                f"m_iprop_com_{core_no_dyn}_01",
                f"m_interactive_{core_no_dyn}",
                f"m_interactive_{core_no_dyn}_01",
                f"m_anm_com_{core_no_dyn}",
            ])
            if core_no_dyn == "interactive_treasurechest_1_001_04":
                cands.insert(0, "m_interactive_treasurechest+1_001_09")
            if "hshyazhen" in core_no_dyn:
                cands.insert(0, f"m_{core_no_dyn.replace('hshyazhen', 'hshjincao')}")
            if core.startswith("monster_"):
                slug = core[len("monster_"):]
                cands.extend([
                    f"m_monster_enemy_{slug}",
                    f"m_monster_elite_{slug}",
                    f"m_monster_boss_{slug}",
                ])
            # Single-atlas species & _01 base-material fallback when variant material lacks textures
            fam = VARIANT_TAIL_RE.sub(r"\1", core_no_dyn)
            if len(self.diffuse_stems_by_family.get(fam, [])) == 1:
                only_core = self.diffuse_stems_by_family[fam][0]
                cands.append(f"m_{only_core}")
            cands.append(re.sub(r"_[0-9]{2}[a-d]?$", "_01", f"m_{core_no_dyn}"))

            for cand in cands:
                doc_n = self.mat_docs_by_name.get(cand) or self.mat_docs_vat_by_stem.get(cand)
                if doc_n:
                    parsed = self._material_from_doc(doc_n, cand, "conditional")
                    if parsed and (parsed.get("textures") or {}).get("base"):
                        mat_row = parsed
                        break
                    if parsed and mat_row is None:
                        mat_row = parsed

        # 3b. If stem matching yielded no base texture, prefer any textured container Material
        #     (e.g. S_gather_hshyazhen+1_002_01 bound to M_gather_hshjincao+1_002_01 in prefab)
        if (mat_row is None or not (mat_row.get("textures") or {}).get("base")) and solid_candidates:
            for _, _, cand_parsed in solid_candidates:
                if (cand_parsed.get("textures") or {}).get("base"):
                    mat_row = cand_parsed
                    break

        # 4. Direct Texture2D PBR fallback if no Material had a resolved base texture
        if mat_row is None or not (mat_row.get("textures") or {}).get("base"):
            tex_fb = self._fallback_material_from_textures(core_no_dyn, fallback_tint)
            if (tex_fb.get("textures") or {}).get("base") or mat_row is None:
                mat_row = tex_fb

        idx = len(self.materials)
        self._mat_idx[cache_key] = idx
        self.materials.append(mat_row)
        return idx

    def _model_id_has_container_assets(self, model_id: str) -> bool:
        for cont in self.containers_by_model_id.get(model_id, ()):
            c_assets = self.container_assets.get(cont)
            if not c_assets:
                continue
            if any(_is_usable_mesh_stem(m) for m in c_assets.get("Mesh", {})):
                return True
            if any(a.lower().startswith("p_") for a in c_assets.get("Animator", {})):
                return True
            if self._fac_renderer_script_pids:
                for pids in c_assets.get("MonoBehaviour", {}).values():
                    for pid in pids:
                        for r in self.store.rows_by_path_id(pid):
                            if r.script_path_id is not None and int(r.script_path_id) in self._fac_renderer_script_pids:
                                return True
        return False

    def _resolve_model_id(self, detail_id: str) -> tuple[str | None, float]:
        base_mid: str | None = None
        base_sc = 1.0
        low = detail_id.lower()
        if detail_id in self.interactive_model_ids:
            mid, sc = self.interactive_model_ids[detail_id]
            mt_sc = float((self.model_table.get(mid) or {}).get("scaleFactor") or 1.0)
            base_mid = mid
            base_sc = sc * (mt_sc if mt_sc > 0 else 1.0)
        else:
            wm = WRDG_CHEST_RE.match(low)
            extra_cands: list[str] = []
            if low == "int_campfire_v2_smaller":
                extra_cands.append("int_campfire_smaller")
            if wm:
                extra_cands.append(f"int_trchest_wrdgarea{int(wm.group(1))}_{int(wm.group(2)):02d}_postmodel")
            if low == "int_trchest_equip":
                extra_cands.append("int_trchest_equipment_postmodel")
            elif low == "int_rope_port_ver2":
                extra_cands.append("int_rope_port_top_ver2_postmodel")
            elif low in {"int_rope_port__bottom_ver2", "int_rope_port_bottom_ver2"}:
                extra_cands.append("int_rope_port_bottom_ver2_postmodel")
            for cand in (*extra_cands, detail_id, f"{detail_id}_postmodel", f"{detail_id}_1"):
                real_k = self.model_table_ci.get(cand.lower())
                if real_k:
                    mt_sc = float((self.model_table[real_k] or {}).get("scaleFactor") or 1.0)
                    base_mid = real_k
                    base_sc = mt_sc if mt_sc > 0 else 1.0
                    break

        if base_mid and self._model_id_has_container_assets(base_mid):
            return base_mid, base_sc

        # Multi-state Doodad/Core fallback (`int_doodad_core_plant_rabbithole` / `_2` -> `_2_4_postmodel` / `_4_postmodel`)
        stem = re.sub(r"_postmodel$", "", (base_mid or detail_id), flags=re.IGNORECASE)
        stem_no_idx = re.sub(r"_[1-4]$", "", stem)
        for cand_stem in dict.fromkeys((stem, stem_no_idx)):
            for suffix in (
                "_4_postmodel",
                "_3_postmodel",
                "_2_4_postmodel",
                "_3_4_postmodel",
                "_1_postmodel",
                "_shell_1_postmodel",
                "_top_postmodel",
                "_bottom_postmodel",
            ):
                sib = self.model_table_ci.get(f"{cand_stem}{suffix}".lower())
                if sib and self._model_id_has_container_assets(sib):
                    sib_sc = float((self.model_table.get(sib) or {}).get("scaleFactor") or 1.0)
                    return sib, (base_sc if base_mid else (sib_sc if sib_sc > 0 else 1.0))
        return base_mid, base_sc

    def _intern_material_by_pid(self, mat_pid: int) -> int | None:
        cache_key = f"pid:{mat_pid}"
        cached = self._mat_idx.get(cache_key)
        if cached is not None:
            return cached
        for r in self.store.rows_by_path_id(mat_pid):
            if r.type != "Material":
                continue
            rname = str(r.object_name)
            if _is_vfx_or_helper_material(rname):
                continue
            parsed = self._material_from_doc(str(r.name), rname, "exact")
            if parsed is not None:
                idx = len(self.materials)
                self._mat_idx[cache_key] = idx
                self.materials.append(parsed)
                return idx
        return None

    def _find_factory_unit_doc(self, unit_name: str) -> dict[str, Any] | None:
        for row in self.mb_rows_by_obj_name.get(unit_name.lower(), ()):
            try:
                doc = self.store.read_json("MonoBehaviour", str(row.name)) or {}
            except KeyError:
                continue
            spid = int(((doc.get("m_Script") or {}).get("m_PathID")) or 0)
            if not self._fac_unit_script_pids or spid in self._fac_unit_script_pids:
                return doc
        return None

    def _resolve_factory_unit_draws(
        self,
        detail_id: str,
        model_id: str | None,
        fallback_tint: list[float],
    ) -> tuple[list[list[Any]], float]:
        """Resolve multi-part factory buildings, turrets, pedestals, and zipline pylons via ``FactoryUnitConfigAsset``."""
        cand_ids: list[str] = []
        if model_id and model_id in self.containers_by_model_id and self._fac_renderer_script_pids:
            for cont in self.containers_by_model_id[model_id]:
                c_assets = self.container_assets.get(cont)
                if not c_assets:
                    continue
                for pids in c_assets.get("MonoBehaviour", {}).values():
                    for pid in sorted(pids):
                        for r in self.store.rows_by_path_id(pid):
                            if r.type != "MonoBehaviour":
                                continue
                            if r.script_path_id is not None and int(r.script_path_id) not in self._fac_renderer_script_pids:
                                continue
                            try:
                                doc = self.store.read_json("MonoBehaviour", str(r.name)) or {}
                            except KeyError:
                                continue
                            spid = int(((doc.get("m_Script") or {}).get("m_PathID")) or 0)
                            if spid in self._fac_renderer_script_pids:
                                rtid = str(doc.get("buildingRenderTemplateId") or "").strip()
                                if rtid:
                                    cand_ids.append(rtid)

        low_id = detail_id.lower()
        if low_id in self.fac_wrapper_to_building:
            cand_ids.append(self.fac_wrapper_to_building[low_id])
        if low_id.startswith("int_fac_"):
            cand_ids.append(low_id[len("int_fac_"):])
        if low_id in {"int_simple_travel_pole", "int_simple_travel_pole_wrdg"}:
            cand_ids.append("travel_pole_2")
        elif low_id == "int_base_core":
            cand_ids.append("hub_sp_1")
        cand_ids.append(low_id)

        unit_names: list[str] = []
        for cid in cand_ids:
            clow = cid.lower()
            spec = self.fac_render_spec.get(clow)
            if spec:
                m_render, base_u = spec
                if base_u and self._find_factory_unit_doc(base_u):
                    unit_names.append(base_u)
                if m_render and self._find_factory_unit_doc(m_render):
                    unit_names.append(m_render)
                if unit_names:
                    break
            elif self._find_factory_unit_doc(clow):
                unit_names.append(clow)
                break

        if not unit_names:
            return [], 0.0

        draws: list[list[Any]] = []
        max_size = 1.4
        visited_pids: set[int] = set()

        def walk_unit(doc: dict[str, Any], parent_m16: list[float]) -> None:
            nonlocal max_size
            cur_m16 = _mul_m16(parent_m16, _unit_local_matrix_obj(doc.get("localTransform")))
            is_id = _is_identity_m16(cur_m16)
            lod_settings = doc.get("lodSettings") or {}
            keys = lod_settings.get("_keyData") or []
            vals = lod_settings.get("_valueData") or []
            by_slot: dict[int, dict[int, tuple[str, list[int]]]] = defaultdict(dict)
            if isinstance(keys, list) and isinstance(vals, list):
                for k_lod, v_lod in zip(keys, vals):
                    if not isinstance(k_lod, int) or k_lod < 0 or k_lod > 3 or not isinstance(v_lod, dict):
                        continue
                    r_arr = v_lod.get("m_rendererDataArr") or []
                    for r_idx, r_entry in enumerate(r_arr):
                        if not isinstance(r_entry, dict):
                            continue
                        mpid = int(((r_entry.get("m_mesh") or {}).get("m_PathID")) or 0)
                        if not mpid:
                            continue
                        fname = self.mesh_by_pid.get(_pid_hex(mpid))
                        if not fname:
                            continue
                        m_stem = PID_FILE_RE.match(fname).group(1) if PID_FILE_RE.match(fname) else fname
                        if not _is_usable_mesh_stem(m_stem):
                            continue
                        mat_pids = [
                            int((m_ref or {}).get("m_PathID") or 0)
                            for m_ref in (r_entry.get("m_materials") or [])
                            if isinstance(m_ref, dict)
                        ]
                        by_slot[r_idx][k_lod] = (fname, mat_pids)

            for r_idx in sorted(by_slot):
                lod_map = by_slot[r_idx]
                avail_lods = sorted(lod_map.keys())
                if not avail_lods:
                    continue
                lod0_fname, lod0_mat_pids = lod_map[avail_lods[0]]
                m0_match = PID_FILE_RE.match(lod0_fname)
                raw_stem = m0_match.group(1) if m0_match else lod0_fname
                lm = LOD_STEM_RE.match(raw_stem)
                part_stem = lm.group(1).lower() if lm else raw_stem.lower()
                _, _, _, lod0_sub_cnt = self.intern_mesh(lod0_fname, "exact")
                sub_mat_indices: list[int] = []
                for sub_i in range(max(1, lod0_sub_cnt)):
                    mat_idx: int | None = None
                    if sub_i < len(lod0_mat_pids) and lod0_mat_pids[sub_i]:
                        mat_idx = self._intern_material_by_pid(lod0_mat_pids[sub_i])
                    if mat_idx is None and lod0_mat_pids and lod0_mat_pids[0]:
                        mat_idx = self._intern_material_by_pid(lod0_mat_pids[0])
                    if mat_idx is None:
                        mat_idx = self.resolve_material_for_submesh(
                            part_stem,
                            lod0_fname,
                            sub_i,
                            lod0_sub_cnt,
                            max(1, len(by_slot)),
                            None,
                            None,
                            fallback_tint,
                        )
                    sub_mat_indices.append(mat_idx)

                for idx_pos, lod in enumerate(avail_lods):
                    fname, _ = lod_map[lod]
                    mesh_idx, m_ext, _, sub_cnt = self.intern_mesh(fname, "exact")
                    reach = m_ext + abs(cur_m16[13])
                    if reach > max_size:
                        max_size = reach
                    max_sq = -1.0 if idx_pos == 0 else PROP_LOD_BANDS.get(lod, (0.018, 0.0002))[0]
                    if idx_pos == len(avail_lods) - 1:
                        min_sq = 0.00004
                    else:
                        next_lod = avail_lods[idx_pos + 1]
                        min_sq = PROP_LOD_BANDS.get(next_lod, (0.004, 0.0002))[0]
                    for sub_i in range(max(1, sub_cnt)):
                        mat_idx = sub_mat_indices[min(sub_i, len(sub_mat_indices) - 1)]
                        row_draw: list[Any] = [mesh_idx, sub_i, mat_idx, lod, max_sq, min_sq]
                        if not is_id:
                            row_draw.append(cur_m16)
                        draws.append(row_draw)

            for child_ref in doc.get("subAssets") or []:
                cpid = int((child_ref or {}).get("m_PathID") or 0)
                if not cpid or cpid in visited_pids:
                    continue
                visited_pids.add(cpid)
                for crow in self.store.rows_by_path_id(cpid):
                    if crow.type != "MonoBehaviour":
                        continue
                    try:
                        cdoc = self.store.read_json("MonoBehaviour", str(crow.name)) or {}
                    except KeyError:
                        continue
                    walk_unit(cdoc, cur_m16)
                    break

        seen_u: set[str] = set()
        for uname in unit_names:
            ulow = uname.lower()
            if ulow in seen_u:
                continue
            seen_u.add(ulow)
            udoc = self._find_factory_unit_doc(uname)
            if udoc is not None:
                walk_unit(udoc, list(_IDENTITY_M16))

        return draws, round(max_size, 3)

    def _obj_vcount_zbounds(self, fname: str) -> tuple[int, float, float]:
        cached = self._obj_vcount_zbounds_cache.get(fname)
        if cached is not None:
            return cached
        path = self.mesh_dir / fname
        vcnt = 0
        min_z = float("inf")
        max_z = float("-inf")
        if path.is_file():
            try:
                with path.open("r", encoding="utf-8", errors="ignore") as fh:
                    for line in fh:
                        if line.startswith("v "):
                            parts = line.split()
                            if len(parts) >= 4:
                                vz = float(parts[3])
                                if vz < min_z:
                                    min_z = vz
                                if vz > max_z:
                                    max_z = vz
                                vcnt += 1
            except OSError:
                pass
        if vcnt == 0:
            min_z = max_z = 0.0
        res = (vcnt, min_z, max_z)
        self._obj_vcount_zbounds_cache[fname] = res
        return res

    def _pick_matching_lod_obj(
        self,
        part_stem: str,
        lod: int,
        target_vcnt: int,
        target_bounds: tuple[float, float, float, float, float, float] | None,
    ) -> str | None:
        cands = self.lod_mesh_candidates.get((part_stem, lod))
        if not cands:
            return self.lod_meshes.get(part_stem, {}).get(lod)
        if len(cands) == 1 or target_vcnt <= 0:
            return self.lod_meshes.get(part_stem, {}).get(lod) or cands[0]
        tz0 = float(target_bounds[4]) if target_bounds else 0.0
        tz1 = float(target_bounds[5]) if target_bounds else 0.0
        exact_vc = [fn for fn in cands if self._obj_vcount_zbounds(fn)[0] == target_vcnt]
        pool = exact_vc or cands
        best_fname = pool[0]
        best_err = float("inf")
        for fn in pool:
            vc, z0, z1 = self._obj_vcount_zbounds(fn)
            err = abs(vc - target_vcnt) * 2.0 + (abs(z0 - tz0) + abs(z1 - tz1) if target_bounds else 0.0)
            if err < best_err:
                best_err = err
                best_fname = fn
        return best_fname

    def _resolve_animator_fbx_parts(
        self,
        model_id: str | None,
        extra_anim_names: list[str] | None = None,
        *,
        pose_enemy: bool = False,
    ) -> tuple[dict[str, dict[int, str]], dict[str, list[str]], dict[tuple[str, int], tuple[str, Path]]]:
        """Resolve multi-part meshes, submesh materials, and optional ACL-skinned OBJs from an Animator FBX."""
        cand_obj_names: list[str] = []
        if model_id:
            ml = model_id.lower()
            cand_obj_names.append(ml)
            if not ml.endswith("_postmodel"):
                cand_obj_names.append(f"{ml}_postmodel")
        for aname in extra_anim_names or ():
            alow = aname.lower()
            if alow not in cand_obj_names:
                cand_obj_names.append(alow)
        for obj_low in cand_obj_names:
            fbx_row_name = self.anim_fbx_by_obj_name.get(obj_low)
            if not fbx_row_name:
                continue
            try:
                raw_fbx = self.store.read_bytes("Animator", fbx_row_name)
            except KeyError:
                continue
            bindings = extract_fbx_mesh_bindings(raw_fbx)
            if not bindings:
                continue
            part_lods_out: dict[str, dict[int, str]] = {}
            part_mats_out: dict[str, list[str]] = {}
            for b in bindings:
                mname = str(b.get("name") or "").strip()
                if not mname or not _is_usable_mesh_stem(mname):
                    continue
                if "_plane_" in mname.lower() or b.get("hasLimbParent"):
                    continue
                tx, ty, tz = b.get("translation") or (0.0, 0.0, 0.0)
                if abs(tx) + abs(ty) + abs(tz) > 0.25:
                    continue
                raw_mats = [str(x).strip() for x in (b.get("materials") or []) if str(x).strip()]
                if raw_mats and all(_is_vfx_or_helper_material(mx) for mx in raw_mats):
                    continue
                solid_mats = [mx for mx in raw_mats if not _is_vfx_or_helper_material(mx)]
                lm = LOD_STEM_RE.match(mname)
                p_stem = lm.group(1).lower() if lm else mname.lower()
                lod = int(lm.group(2)) if lm else 0
                fname = self._pick_matching_lod_obj(
                    p_stem,
                    lod,
                    int(b.get("vertexCount") or 0),
                    b.get("bounds"),
                )
                if not fname:
                    continue
                part_lods_out.setdefault(p_stem, {})[lod] = fname
                if solid_mats and (lod == 0 or p_stem not in part_mats_out):
                    part_mats_out[p_stem] = solid_mats
            if not part_lods_out:
                continue

            posed_lods_out: dict[tuple[str, int], tuple[str, Path]] = {}
            if pose_enemy:
                clip_name = self._find_monster_idle_clip(obj_low, list(part_lods_out.keys()))
                pose_map = self._get_acl_pose(clip_name) if clip_name else None
                if pose_map:
                    posed_scene = extract_fbx_posed_scene(
                        raw_fbx,
                        use_anim_frame0=False,
                        acl_pose_by_crc=pose_map,
                    )
                    if int(posed_scene.get("matchedBoneCount") or 0) >= 4:
                        fbx_mesh_by_name = {
                            str(m.get("name") or "").strip().lower(): m
                            for m in (posed_scene.get("meshes") or [])
                            if m.get("skinClusters")
                        }
                        safe_prefix = re.sub(r"[^a-z0-9_+.-]+", "_", obj_low.removesuffix("_postmodel"))
                        cand_posed: dict[tuple[str, int], tuple[str, Path, tuple[float, ...]]] = {}
                        all_lod0_ok = True
                        for p_stem, lmap in part_lods_out.items():
                            first_lod = min(lmap.keys())
                            for lod, fname in lmap.items():
                                lookup_n = f"{p_stem}_lod{lod}" if f"_lod{lod}" in fname.lower() else p_stem
                                ment = fbx_mesh_by_name.get(lookup_n) or fbx_mesh_by_name.get(p_stem)
                                if not ment:
                                    if lod == first_lod:
                                        all_lod0_ok = False
                                    continue
                                posed_fname = f"{safe_prefix}__{Path(fname).stem.lower()}.obj"
                                dst_path = self.posed_dir / posed_fname
                                bnds = deform_obj_with_skin_clusters(
                                    self.mesh_dir / fname,
                                    dst_path,
                                    ment["worldMatrix"],
                                    ment["skinClusters"],
                                    to_root_space=True,
                                    expected_vertex_count=int(ment.get("vertexCount") or 0),
                                )
                                if bnds is None or not all(math.isfinite(v) for v in bnds):
                                    if lod == first_lod:
                                        all_lod0_ok = False
                                    continue
                                cand_posed[(p_stem, lod)] = (
                                    f"data/map_recovery/prop3d/posed/{posed_fname}",
                                    dst_path,
                                    bnds,
                                )
                        if all_lod0_ok and cand_posed:
                            overall_max_y = max(item[2][3] for item in cand_posed.values())
                            stowed_parts: set[str] = set()
                            if overall_max_y > 30.0:
                                for p_stem, lmap in list(part_lods_out.items()):
                                    fl = min(lmap.keys())
                                    b0 = cand_posed[(p_stem, fl)][2]
                                    # Drop phase-specific props stowed deep inside abyssal chasm in idle (e.g. Reaper chopper_01)
                                    if b0[2] < -20.0 and b0[3] < overall_max_y * 0.1:
                                        stowed_parts.add(p_stem)
                            for st_p in stowed_parts:
                                part_lods_out.pop(st_p, None)
                                part_mats_out.pop(st_p, None)
                            for p_stem in list(part_lods_out.keys()):
                                valid_lods = {
                                    lod: fn
                                    for lod, fn in part_lods_out[p_stem].items()
                                    if (p_stem, lod) in cand_posed
                                }
                                if valid_lods:
                                    part_lods_out[p_stem] = valid_lods
                                    for lod in valid_lods:
                                        rel_s, dst_p, _ = cand_posed[(p_stem, lod)]
                                        posed_lods_out[(p_stem, lod)] = (rel_s, dst_p)

            return part_lods_out, part_mats_out, posed_lods_out
        return {}, {}, {}

    def resolve_template(self, detail_id: str, kind: str, sub_kind: str) -> str:
        tpl_key = f"{detail_id}|{kind}|{sub_kind}"
        if tpl_key in self.templates:
            return tpl_key

        shape, tint, nom_size = _fallback_shape_and_tint(detail_id, kind, sub_kind)
        cat = _prop_category(detail_id, kind, sub_kind)
        model_id, model_scale = self._resolve_model_id(detail_id)

        part_lods: dict[str, dict[int, str]] = {}
        fbx_part_mats: dict[str, list[str]] = {}
        posed_part_lods: dict[tuple[str, int], tuple[str, Path]] = {}
        container_mat_pids: set[int] = set()
        explicit_mat_name: str | None = None
        mesh_tier = "unresolved"
        low_id = detail_id.lower()
        is_enemy_tpl = kind == "enemy" or low_id.startswith("eny_")

        # This postmodel shares its Animator across scales. Keep the separate
        # glyph and terminal meshes, and the FBX slot order on the body.
        if model_id in ("int_campfire_smaller", "int_campfire_postmodel_v2"):
            for fname, (slots, _) in self.beacon.items():
                stem, _, suffix = fname.lower().rpartition("_lod")
                if stem and slots and suffix.partition("_")[0].isdigit():
                    part_lods.setdefault(stem, {})[int(suffix.partition("_")[0])] = fname
                    fbx_part_mats[stem] = slots
                    mesh_tier = "conditional"

        # 0. Verified chest & supplybox mesh+material pairings
        if not WRDG_CHEST_RE.match(low_id) and "e1m4_rock" not in low_id:
            for needle, chest_mesh_stem, chest_mat_name in CHEST_PAIRING_RULES:
                if low_id == needle or low_id.startswith(f"{needle}_"):
                    if chest_mesh_stem in self.lod_meshes:
                        part_lods[chest_mesh_stem] = dict(self.lod_meshes[chest_mesh_stem])
                        explicit_mat_name = chest_mat_name
                        mesh_tier = "conditional"
                    break

        # 0b. Exact multi-part FactoryUnitConfigAsset buildings, turrets, pedestals, and zipline pylons
        fac_draws: list[list[Any]] = []
        fac_max_size = 0.0
        if not part_lods:
            fac_draws, fac_max_size = self._resolve_factory_unit_draws(detail_id, model_id, tint)
            if fac_draws:
                mesh_tier = "exact"

        # 0c. Exact Animator FBX hierarchy for multi-part bosses & enemies (`eny_*_postmodel.fbx`)
        if not fac_draws and not part_lods and is_enemy_tpl:
            cont_anims: list[str] = []
            if model_id and model_id in self.containers_by_model_id:
                for cont in self.containers_by_model_id[model_id]:
                    c_assets = self.container_assets.get(cont)
                    if c_assets:
                        cont_anims.extend(c_assets.get("Animator", {}).keys())
                        for mat_name, pids in c_assets.get("Material", {}).items():
                            if not _is_vfx_or_helper_material(mat_name):
                                container_mat_pids.update(pids)
            fbx_lods, fbx_mats, fbx_posed = self._resolve_animator_fbx_parts(
                model_id or detail_id,
                cont_anims,
                pose_enemy=True,
            )
            if fbx_lods:
                part_lods.update(fbx_lods)
                fbx_part_mats.update(fbx_mats)
                posed_part_lods.update(fbx_posed)
                mesh_tier = "exact"

        # 1. Check ASSET_MAPS container hits for ModelTable path & _ecs.prefab
        if not fac_draws and not part_lods and model_id and model_id in self.containers_by_model_id:
            anim_stems: list[str] = []
            raw_anim_names: list[str] = []
            derived_stems: list[str] = []
            for cont in self.containers_by_model_id[model_id]:
                c_assets = self.container_assets.get(cont)
                if not c_assets:
                    continue
                for anim_name in c_assets.get("Animator", {}):
                    raw_anim_names.append(anim_name)
                    alow = anim_name.lower()
                    if alow.startswith("p_"):
                        acore = alow[2:]
                        anim_stems.extend([f"s_{acore}", f"a_{acore}"])
                for mat_name, pids in c_assets.get("Material", {}).items():
                    if _is_vfx_or_helper_material(mat_name):
                        continue
                    container_mat_pids.update(pids)
                    mlow = mat_name.lower()
                    if mlow.startswith("m_"):
                        core = mlow[2:]
                        derived_stems.extend([f"s_{core}", f"a_{core}"])
                for mesh_name, pids in c_assets.get("Mesh", {}).items():
                    if _is_usable_mesh_stem(mesh_name):
                        for pid in sorted(pids):
                            fname = self.mesh_by_pid.get(_pid_hex(int(pid)))
                            if fname:
                                lm = LOD_STEM_RE.match(mesh_name)
                                p_stem = lm.group(1).lower() if lm else mesh_name.lower()
                                lod = int(lm.group(2)) if lm else 0
                                part_lods.setdefault(p_stem, {}).setdefault(lod, fname)
                                mesh_tier = "exact"
                    else:
                        clean_col = re.split(r"_col\d|_collider|_shadow", mesh_name.lower())[0]
                        if clean_col and _is_usable_mesh_stem(clean_col):
                            derived_stems.append(clean_col)
            if not part_lods:
                fbx_lods, fbx_mats, fbx_posed = self._resolve_animator_fbx_parts(
                    model_id,
                    raw_anim_names,
                    pose_enemy=is_enemy_tpl,
                )
                if fbx_lods:
                    part_lods.update(fbx_lods)
                    fbx_part_mats.update(fbx_mats)
                    posed_part_lods.update(fbx_posed)
                    mesh_tier = "exact"
            if not part_lods and anim_stems:
                for astem in anim_stems:
                    if astem in self.lod_meshes:
                        part_lods[astem] = dict(self.lod_meshes[astem])
                        mesh_tier = "conditional"
            if not part_lods and derived_stems:
                for dstem in derived_stems:
                    if dstem in self.lod_meshes:
                        part_lods[dstem] = dict(self.lod_meshes[dstem])
                        mesh_tier = "conditional"
                        break

        # 2. Enemy slug family (`eny_0029_lbmob` -> `s_monster_*_lbmob_*`)
        if not fac_draws and not part_lods and is_enemy_tpl:
            em = ENEMY_ID_RE.match(low_id)
            slug = em.group(2) if em else low_id.replace("eny_", "")
            slug_base = re.sub(r"\d+$", "", slug)
            for cand_slug in (slug, slug_base):
                stems = [s for s in self.monster_stems.get(cand_slug, []) if "_plane_" not in s]
                if stems:
                    primary = sorted(
                        stems,
                        key=lambda s: ("_weapon" in s or "_wpn" in s or "_darts" in s or "_spear" in s, len(s), s),
                    )
                    for pst in primary:
                        part_lods[pst] = dict(self.lod_meshes[pst])
                    mesh_tier = "conditional"
                    break

        # 3. Conditional art-family rules for chests, ores, crops, mushrooms, ropes, campfires, boxes, terminals
        if not fac_draws and not part_lods:
            for needle, stems in ART_FAMILY_RULES:
                if needle in low_id:
                    for st in stems:
                        if st in self.lod_meshes:
                            part_lods[st] = dict(self.lod_meshes[st])
                            mesh_tier = "conditional"
                            break
                    if part_lods:
                        break

        draws: list[list[Any]] = list(fac_draws)
        max_size = max(nom_size, fac_max_size)
        z_up = False
        part_count = len(part_lods)
        for part_stem, lod_map in sorted(part_lods.items()):
            if not lod_map:
                continue
            avail_lods = sorted(lod_map.keys())
            lod0_fname = lod_map[avail_lods[0]]
            lod0_posed = posed_part_lods.get((part_stem, avail_lods[0]))
            if lod0_posed:
                _, _, _, lod0_sub_cnt = self.intern_mesh(
                    lod0_fname,
                    mesh_tier,
                    custom_rel=lod0_posed[0],
                    custom_path=lod0_posed[1],
                    force_y_up=True,
                )
            else:
                _, _, _, lod0_sub_cnt = self.intern_mesh(lod0_fname, mesh_tier)
            fbx_mats_for_part = fbx_part_mats.get(part_stem) or []
            sub_mat_indices = [
                self.resolve_material_for_submesh(
                    part_stem,
                    lod0_fname,
                    sub_i,
                    lod0_sub_cnt,
                    part_count,
                    container_mat_pids,
                    (
                        fbx_mats_for_part[min(sub_i, len(fbx_mats_for_part) - 1)]
                        if fbx_mats_for_part
                        else explicit_mat_name
                    ),
                    tint,
                )
                for sub_i in range(max(1, lod0_sub_cnt))
            ]
            for idx_pos, lod in enumerate(avail_lods):
                fname = lod_map[lod]
                cur_posed = posed_part_lods.get((part_stem, lod))
                if cur_posed:
                    mesh_idx, m_ext, m_zup, sub_cnt = self.intern_mesh(
                        fname,
                        mesh_tier,
                        custom_rel=cur_posed[0],
                        custom_path=cur_posed[1],
                        force_y_up=True,
                    )
                else:
                    mesh_idx, m_ext, m_zup, sub_cnt = self.intern_mesh(fname, mesh_tier)
                if m_ext > max_size:
                    max_size = m_ext
                if m_zup:
                    z_up = True
                max_sq = -1.0 if idx_pos == 0 else PROP_LOD_BANDS.get(lod, (0.018, 0.0002))[0]
                if idx_pos == len(avail_lods) - 1:
                    min_sq = PROP_LOD_BANDS[3][1]
                else:
                    next_lod = avail_lods[idx_pos + 1]
                    min_sq = PROP_LOD_BANDS.get(next_lod, (0.004, 0.0002))[0]
                for sub_i in range(max(1, sub_cnt)):
                    mat_idx = sub_mat_indices[min(sub_i, len(sub_mat_indices) - 1)]
                    draws.append([mesh_idx, sub_i, mat_idx, lod, max_sq, min_sq])

        # Binary-exact rotating VFX rings from int_campfire_postmodel_v2.prefab ->
        # P_interactive_campfire_effect/shouquan (A_campfire_working: shouquan1/shouquan2
        # at pos=(0,1.22,0), euler=(-90,0,0->-360) and (-90,0,90->-270) over 40s,
        # scales (3.9823, 3.9823, 2.5) and (3.9823, 3.9823, 1.5473)).
        # The independent stone and character motion comes from the Animator.
        if draws and detail_id.lower().startswith("int_campfire"):
            tp_vfx_specs = (
                (
                    "Plane016_pCE56C8D76E3E4095.obj",
                    "M_fx_campfire_116",
                    "T_fx_UI_119_UI_p4FED2749307B63AC.png",
                    [2.0, 1.0, -0.5, 0.0],
                    [1.0, 0.864, 0.391, 0.55],
                    3100,
                    [3.9823, 0.0, 0.0, 0.0, 0.0, 0.0, -3.9823, 0.0, 0.0, 2.5, 0.0, 0.0, 0.0, 1.22, 0.0, 1.0],
                ),
                (
                    "Plane021_p967B8FD4FC4651A6.obj",
                    "M_fx_campfire_115",
                    "T_fx_flow_150_M_pEB928D5F629F6AF8.png",
                    [30.0, 0.7, 0.0, 0.11],
                    [1.0, 0.836, 0.443, 0.50],
                    3101,
                    [0.0, 0.0, 3.9823, 0.0, 3.9823, 0.0, 0.0, 0.0, 0.0, 1.5473, 0.0, 0.0, 0.0, 1.22, 0.0, 1.0],
                ),
            )
            for vmesh_name, vmat_name, vtex_name, vst, vcol, vqueue, vlm in tp_vfx_specs:
                if not (self.mesh_dir / vmesh_name).is_file():
                    continue
                vm_idx, _, _, _ = self.intern_mesh(vmesh_name, "exact")
                vmat_key = f"tp_vfx:{vmat_name}"
                vmat_idx = self._mat_idx.get(vmat_key)
                if vmat_idx is None:
                    vmat_idx = len(self.materials)
                    self._mat_idx[vmat_key] = vmat_idx
                    vmat_doc: dict[str, Any] = {
                        "name": vmat_name,
                        "tier": "exact",
                        "look": "unlit",
                        "layout": 0,
                        "blend": "additive",
                        "cull": 0,
                        "queue": vqueue,
                        "baseColor": vcol,
                    }
                    if (self.layout.unity_type_dir("Texture2D") / vtex_name).is_file():
                        vmat_doc["textures"] = {
                            "base": {"slot": "_MainTex", "rel": f"Unity/Texture2D/{vtex_name}", "tier": "exact", "st": vst},
                        }
                    self.materials.append(vmat_doc)
                draws.append([vm_idx, 0, vmat_idx, 0, -1.0, PROP_LOD_BANDS[3][1], vlm])

        self.templates[tpl_key] = {
            "detailId": detail_id,
            "modelId": model_id,
            "modelScale": round(model_scale, 4),
            "category": cat,
            "shape": shape,
            "tint": tint,
            "size": round(max_size * model_scale, 3),
            "zUp": z_up,
            "tier": mesh_tier if draws else "structuralOnly",
            "draws": draws,
        }
        return tpl_key


def _load_registry_transforms(layout: ExportLayout) -> tuple[dict[str, tuple[float, float, float]], dict[str, tuple[float, float, float]]]:
    """Return ``(world_rot_by_logic_id, script_rot_by_script_slot)`` in degrees."""
    reg = read_json(layout.json_dir / "GameplayConfig" / "WorldEntityRegistry.json") or {}
    world_rot: dict[str, tuple[float, float, float]] = {}
    for lid, row in (reg.get("worldEntityBriefInfos") or {}).items():
        rot = row.get("rotation") or {}
        world_rot[str(lid)] = (
            float(rot.get("x") or 0.0),
            float(rot.get("y") or 0.0),
            float(rot.get("z") or 0.0),
        )
    script_rot: dict[str, tuple[float, float, float]] = {}
    s_ids = reg.get("m_scriptEntityIdList") or []
    s_infos = reg.get("m_scriptEntityBriefInfo") or []
    if isinstance(s_ids, list) and isinstance(s_infos, list):
        for k_row, info_row in zip(s_ids, s_infos):
            if not isinstance(k_row, dict) or not isinstance(info_row, dict):
                continue
            sid = k_row.get("scriptIdGlobal")
            slot_id = k_row.get("slotId")
            rot = info_row.get("rotation") or {}
            if sid is not None and slot_id is not None:
                script_rot[f"{sid}:{slot_id}"] = (
                    float(rot.get("x") or 0.0),
                    float(rot.get("y") or 0.0),
                    float(rot.get("z") or 0.0),
                )
    return world_rot, script_rot


def _load_leveldata_extras(
    item_names: dict[str, dict[str, str]],
    item_icons: dict[str, str],
) -> tuple[
    dict[str, tuple[float, float, float]],
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
]:
    """Extract per-entity scales, ``factoryMines`` veins, and authored ``airWalls`` boundaries from ``level-data``."""
    scales_by_logic: dict[str, tuple[float, float, float]] = {}
    mines_by_level: dict[str, list[dict[str, Any]]] = defaultdict(list)
    airwalls_by_level: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_airwalls: dict[str, set[tuple[Any, ...]]] = defaultdict(set)
    ld_dir = DATASETS_DIR / "level-data"
    idx_path = ld_dir / "index.json"
    if not idx_path.is_file():
        return scales_by_logic, mines_by_level, airwalls_by_level

    idx_doc = read_json(idx_path) or {}
    shards = sorted({str(c.get("shard")) for c in (idx_doc.get("catalog") or []) if c.get("shard")})
    level_id_re = re.compile(r"(?:^|/)([a-z0-9]+_[a-z0-9_]+?)_lv_data", re.IGNORECASE)
    for sh_name in shards:
        sh_path = ld_dir / sh_name
        if not sh_path.is_file():
            continue
        doc = read_json(sh_path) or {}
        recs = doc.get("records", doc)
        it = recs.values() if isinstance(recs, dict) else recs
        for rec in it:
            rid = str(rec.get("id") or "")
            m = level_id_re.search(rid)
            lvl = m.group(1).lower() if m else ""
            fields = (rec.get("payload") or {}).get("fields") or {}
            for coll in ("interactives", "enemies"):
                rows = ((fields.get(coll) or {}).get("value") or {}).get("rows") or []
                for row in rows:
                    lid = str(row.get("levelLogicId") or "")
                    sc = row.get("scale") or {}
                    ms = float(row.get("modelScale") or 0.0)
                    mul = ms if ms > 0.05 else 1.0
                    sx = float(sc.get("x") or 1.0) * mul
                    sy = float(sc.get("y") or 1.0) * mul
                    sz = float(sc.get("z") or 1.0) * mul
                    if lid and (abs(sx - 1.0) > 1e-3 or abs(sy - 1.0) > 1e-3 or abs(sz - 1.0) > 1e-3):
                        scales_by_logic[lid] = (sx, sy, sz)
            if lvl:
                fmines = ((fields.get("factoryMines") or {}).get("value") or {}).get("rows") or []
                for idx_m, mrow in enumerate(fmines):
                    trans = mrow.get("trans") or {}
                    vox = trans.get("voxelPosition") or {}
                    vx, vy, vz = vox.get("x"), vox.get("y"), vox.get("z")
                    if vx is None or vz is None:
                        continue
                    item_id = str(mrow.get("itemId") or "")
                    proto_id = str(mrow.get("protoId") or "originium_mine_01")
                    logic_id = str(mrow.get("logicMineDataId") or f"{lvl}_mine_{idx_m}")
                    iname = item_names.get(item_id) or {"zh": proto_id, "en": proto_id}
                    mines_by_level[lvl].append({
                        "id": f"mine:{logic_id}",
                        "detailId": proto_id,
                        "itemId": item_id,
                        "name": iname,
                        "icon": item_icons.get(item_id, ""),
                        "pos": [round(float(vx), 3), round(float(vy or 0.0), 3), round(float(vz), 3)],
                    })

                aw_rows = ((fields.get("airWalls") or {}).get("value") or {}).get("rows") or []
                for aw in aw_rows:
                    if not isinstance(aw, dict):
                        continue
                    gid = str(aw.get("groupId") or "")
                    def_on = bool(aw.get("defaultOn"))
                    radio = str(aw.get("pushBackRadioId") or "").strip()
                    script_id = str(aw.get("scriptId") or "").strip()
                    m_ids: set[str] = set()
                    mdata = ((aw.get("checkData") or {}).get("missionData")) or {}
                    if isinstance(mdata, dict):
                        for rkey in ("downReason", "riseReason"):
                            for mr in ((mdata.get(rkey) or {}).get("rows")) or []:
                                if isinstance(mr, dict) and mr.get("id"):
                                    raw_mid = str(mr["id"]).strip()
                                    m_ids.add(raw_mid.split("_q#", 1)[0] if "_q#" in raw_mid else raw_mid)
                    p_walls = ((aw.get("polyLineWalls") or {}).get("rows")) or []
                    for pw in p_walls:
                        if not isinstance(pw, dict):
                            continue
                        raw_pts = ((pw.get("posList") or {}).get("rows")) or []
                        pts_clean: list[list[float]] = []
                        for pt in raw_pts:
                            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                                pts_clean.append([round(float(pt[0]), 2), round(float(pt[1]), 2)])
                        if len(pts_clean) < 2:
                            continue
                        dedup_key = (gid, tuple((p[0], p[1]) for p in pts_clean))
                        if dedup_key in seen_airwalls[lvl]:
                            continue
                        seen_airwalls[lvl].add(dedup_key)
                        hr = pw.get("heightRange") or [0.0, 20.0]
                        vhr = pw.get("visualHeightRange") or hr
                        y_min = round(float(hr[0]), 2) if len(hr) >= 1 else 0.0
                        y_max = round(float(hr[1]), 2) if len(hr) >= 2 else y_min + 20.0
                        vy_min = round(float(vhr[0]), 2) if len(vhr) >= 1 else y_min
                        vy_max = round(float(vhr[1]), 2) if len(vhr) >= 2 else y_max
                        entry: dict[str, Any] = {
                            "id": gid or f"aw_{len(airwalls_by_level[lvl])}",
                            "defaultOn": def_on,
                            "y": [y_min, y_max],
                            "vy": [vy_min, vy_max],
                            "pts": pts_clean,
                        }
                        if radio:
                            entry["radio"] = radio
                        if script_id:
                            entry["scriptId"] = script_id
                        if m_ids:
                            entry["missions"] = sorted(m_ids)
                        airwalls_by_level[lvl].append(entry)
    return scales_by_logic, mines_by_level, airwalls_by_level


_GENERIC_PROP_LABELS = frozenset({
    "场景物件",
    "可交互物",
    "宝箱",
    "Scenery",
    "Interactable",
    "Treasure Chest",
    "Chest",
})

_NON_ACTION_PROMPT_TOKENS = (
    "_toast",
    "_disconnected",
    "_cooldown",
    "_resist",
    "_fail",
    "_error",
    "_poweroff",
    "_locked",
    "_lock",
    "selectable_floor",
    "_hint",
    "_desc",
    "_title",
    "_tips",
    "_tip",
)

# Exact DoodadGeneralTable key aliases for `int_doodad_*` detailIds whose naming
# differs slightly from `picks_<suffix>` (e.g. `int_doodad_flower_1` -> `picks_moss_1`).
_DOODAD_TABLE_ALIASES: dict[str, str] = {
    "int_doodad_ore_cluster_originium": "picks_originium_ore_cluster_1",
    "int_doodad_ore_cluster_iron": "picks_iron_ore_cluster_1",
    "int_doodad_ore_cluster_copper": "picks_copper_ore_cluster_1",
    "int_doodad_ore_cluster_quartz": "picks_quartz_sand_cluster_1",
    "int_doodad_ore_cluster_sp_metal": "picks_sp_metal_ore_cluster_1",
    "int_doodad_flower_1": "picks_moss_1",
    "int_doodad_flower_2": "picks_moss_2",
    "int_doodad_flower_3": "picks_moss_3",
    "int_doodad_flower_spc_1": "picks_moss_spc_1",
    "int_doodad_flower_spc_2": "picks_moss_spc_2",
    "int_doodad_supplybox_corp": "picks_food_corp_1",
    "int_doodad_supplybox_meat": "picks_food_meat_1",
    "int_doodad_supplybox_drink": "picks_food_drink_1",
    "int_doodad_core_recycle": "picks_recycle_1",
    "int_doodad_tundra_tree": "picks_tundra_tree_1",
}

# Structural bilingual refinements for generic `场景物件` / `可交互物` / `宝箱` families
# (prefix or exact detailId match, ordered most-specific first).
_PROP_LABEL_REFINEMENTS: tuple[tuple[str, str, str], ...] = (
    # Chest tiers
    ("int_trchest_common_gorgeous", "珍贵储藏箱", "Luxurious Chest"),
    ("int_trchest_common_high", "高级储藏箱", "Advanced Chest"),
    ("int_trchest_common_normal", "中级储藏箱", "Standard Chest"),
    ("int_trchest_common_low", "普通储藏箱", "Common Chest"),
    ("int_trchest_common_quest", "任务储藏箱", "Mission Chest"),
    ("int_trchest_bubble", "泡泡储藏箱", "Bubble Chest"),
    ("int_trchest_lock", "上锁储藏箱", "Locked Chest"),
    ("int_trchest_equip", "装备补给箱", "Equipment Supply Box"),
    ("int_trchest_supplybox", "物资补给箱", "Supply Box"),
    ("int_trchest_wrdg", "周常补给箱", "Weekly Supply Chest"),
    ("int_trchest_gold", "高级储藏箱", "Gold Chest"),
    ("int_trchest_advanced", "高级储藏箱", "Advanced Chest"),
    ("int_trchest_common", "普通储藏箱", "Common Chest"),
    # Doodad families not directly named in DoodadGeneralTable
    ("int_doodad_core_mine_originium", "源石核心矿脉", "Originium Core Vein"),
    ("int_doodad_core_mine_iron", "蓝铁核心矿脉", "Ferrium Core Vein"),
    ("int_doodad_core_mine_copper", "赤铜核心矿脉", "Copper Core Vein"),
    ("int_doodad_core_mine_quartz", "紫晶核心矿脉", "Amethyst Core Vein"),
    ("int_doodad_core_mine", "核心矿脉", "Core Ore Vein"),
    ("int_doodad_spcstone", "稀有矿簇", "Rare Ore Cluster"),
    ("int_doodad_grade", "品质采集点", "Graded Gathering Node"),
    ("int_doodad_artificial", "可击碎物资箱", "Breakable Crate"),
    ("int_doodad_food", "食材补给箱", "Food Supply Crate"),
    ("int_doodad_plant_mission", "任务采集点", "Mission Gathering Node"),
    # Generic interactable mechanisms & puzzles
    ("int_weekraid_oil_container", "易燃油桶", "Flammable Oil Barrel"),
    ("int_weekraid_ore", "周常矿脉", "Weekly Raid Ore Vein"),
    ("int_destructible_flammable", "易燃障碍物", "Flammable Destructible"),
    ("int_dung02_floor", "机关移动地板", "Moving Floor Platform"),
    ("int_stageboard_waypoint", "巡航移动踏板", "Moving Waypoint Platform"),
    ("int_movingplat", "移动平台", "Moving Platform"),
    ("int_unstable_platform", "不稳定平台", "Unstable Platform"),
    ("int_kite_platform", "风筝滑翔平台", "Kite Platform"),
    ("int_breakfloor", "易碎地板", "Fragile Floor"),
    ("int_challenge_anim_floor", "挑战机关地板", "Challenge Floor"),
    ("int_jump_mushroom", "弹跳蘑菇", "Bounce Mushroom"),
    ("int_spore_mushroom_flame", "烈焰孢子菇", "Flame Spore Mushroom"),
    ("int_dungeon_exit", "协议空间出口", "Protocol Space Exit"),
    ("int_blackbox_entry", "黑盒模拟入口", "Blackbox Simulation Entry"),
    ("int_blight_miasma_safe_zone", "瘴气安全区", "Miasma Safe Zone"),
    ("int_portal_", "传送门", "Portal"),
    ("int_box_for_box_game", "机关推箱", "Puzzle Box"),
    ("int_painting_scroll", "画卷机关", "Scroll Mechanism"),
    ("int_seesaw", "跷跷板机关", "Seesaw Mechanism"),
    ("int_telescopic", "伸缩机关", "Telescopic Platform"),
    ("int_pressure_switch", "压力开关", "Pressure Switch"),
    ("int_lsm_controlled_swich", "联动开关", "Linked Switch"),
    ("int_swordlightcube", "剑光方块机关", "Swordlight Cube"),
    ("int_matrix_element", "矩阵机关模块", "Matrix Element"),
    ("int_maze_cube", "迷宫方块", "Maze Cube"),
    ("int_mazemarker", "迷宫标记", "Maze Marker"),
    ("int_sweet_pie_illusion_wall", "幻象墙壁", "Illusion Wall"),
    ("int_kickable_ball_receiver", "球体接收器", "Ball Receiver"),
    ("int_new_e_virtual_node", "电力虚拟节点", "Virtual Power Node"),
    ("int_balloon_", "气球靶标", "Balloon Target"),
    ("int_activity_snap_shot", "活动拍照点", "Activity Photo Point"),
    ("int_rock_map02_ice", "冰岩障碍", "Ice Rock Barrier"),
)


def _load_item_lookup(
    layout: ExportLayout,
) -> tuple[
    dict[str, dict[str, str]],
    dict[str, str],
    dict[str, dict[str, str]],
    dict[str, dict[str, Any]],
    dict[str, dict[str, str]],
]:
    hotfixes = read_json(layout.table_dir / HOTFIX_TABLE) or {}
    cn_raw = read_json(layout.table_dir / "I18nTextTable_CN.json") or {}
    en_raw = read_json(layout.table_dir / "I18nTextTable_EN.json") or {}
    cn = {str(k): _clean_text(v) for k, v in (localize(cn_raw, hotfixes, "CN") or {}).items() if v}
    en = {str(k): _clean_text(v) for k, v in (localize(en_raw, hotfixes, "EN") or {}).items() if v}

    text_tbl = read_json(layout.table_dir / "TextTable.json") or {}

    def _resolve_text_key(tkey: str) -> dict[str, str]:
        row = text_tbl.get(tkey) if isinstance(text_tbl, dict) else None
        if not isinstance(row, dict):
            return {}
        tid = str(row.get("id") or "")
        zh_t = cn.get(tid) or _clean_text(row.get("text") or "")
        en_t = en.get(tid) or zh_t
        if not zh_t and not en_t:
            return {}
        return {"zh": zh_t or en_t, "en": en_t or zh_t}

    tex_dir = layout.unity_type_dir("Texture2D")
    icon_by_stem: dict[str, str] = {}
    if tex_dir.is_dir():
        for p in sorted(tex_dir.iterdir(), key=lambda x: x.name):
            m = PID_FILE_RE.match(p.name)
            if m and m.group(3).lower() == "png":
                icon_by_stem.setdefault(m.group(1).lower(), f"/export_full/game/Unity/Texture2D/{p.name}")

    names: dict[str, dict[str, str]] = {}
    icons: dict[str, str] = {}
    item_tbl = read_json(layout.table_dir / "ItemTable.json") or {}
    for iid, row in item_tbl.items() if isinstance(item_tbl, dict) else []:
        if not isinstance(row, dict):
            continue
        nnode = row.get("name") or {}
        nid = str(nnode.get("id") or "") if isinstance(nnode, dict) else ""
        zh_t = cn.get(nid) or _clean_text(nnode.get("text") if isinstance(nnode, dict) else "")
        en_t = en.get(nid) or zh_t
        if zh_t or en_t:
            names[str(iid)] = {"zh": zh_t or str(iid), "en": en_t or zh_t or str(iid)}
        icon_id = str(row.get("iconId") or "").strip().lower()
        if icon_id and icon_id in icon_by_stem:
            icons[str(iid)] = icon_by_stem[icon_id]

    # Exact DoodadGeneralTable labels + pickable/breakable flags
    doodad_info: dict[str, dict[str, Any]] = {}
    doodad_tbl = read_json(layout.table_dir / "DoodadGeneralTable.json") or {}
    if isinstance(doodad_tbl, dict):
        for did, row in doodad_tbl.items():
            if not isinstance(row, dict):
                continue
            lnode = row.get("label") or {}
            lid = str(lnode.get("id") or "") if isinstance(lnode, dict) else ""
            zh_t = cn.get(lid) or _clean_text(lnode.get("text") if isinstance(lnode, dict) else "")
            en_t = en.get(lid) or zh_t
            if zh_t or en_t:
                doodad_info[str(did).lower()] = {
                    "name": {"zh": zh_t or en_t, "en": en_t or zh_t},
                    "pickable": bool(row.get("isPickable")),
                    "breakable": bool(row.get("isBreakable")),
                }

    # Exact per-template interaction prompts from decoded interactive-data ClickTrigger components
    template_prompts: dict[str, dict[str, str]] = {}

    def _walk_lang_keys(obj: Any, out: list[str]) -> None:
        if isinstance(obj, str):
            if obj.startswith("lang_") and isinstance(text_tbl, dict) and obj in text_tbl:
                out.append(obj)
        elif isinstance(obj, dict):
            for v in obj.values():
                _walk_lang_keys(v, out)
        elif isinstance(obj, list):
            for v in obj:
                _walk_lang_keys(v, out)

    idata_dir = DATASETS_DIR / "interactive-data"
    if idata_dir.is_dir():
        for shard in sorted(idata_dir.glob("records.*.json")):
            doc = read_json(shard) or {}
            recs = doc.get("records", doc)
            it = recs.values() if isinstance(recs, dict) else recs
            for rec in it:
                fields = (rec.get("payload") or {}).get("fields") or {}
                tid = str(fields.get("id") or fields.get("name") or "").strip()
                if not tid:
                    continue
                keys: list[str] = []
                for comp in fields.get("componentList") or []:
                    ctype = str(comp.get("$type") or comp.get("typeName") or "")
                    if "ClickTrigger" in ctype:
                        _walk_lang_keys(comp.get("$value") or comp.get("fields"), keys)
                if not keys:
                    _walk_lang_keys(fields, keys)
                if not keys:
                    continue
                zh_opts: list[str] = []
                en_opts: list[str] = []
                for k in dict.fromkeys(keys):
                    kl = k.lower()
                    if any(tok in kl for tok in _NON_ACTION_PROMPT_TOKENS):
                        continue
                    loc = _resolve_text_key(k)
                    if not loc:
                        continue
                    zt, et = loc["zh"].strip(), loc["en"].strip()
                    if not zt or "{0}" in zt or len(zt) > 18 or zt in {"？？？", "???"}:
                        continue
                    if zt not in zh_opts:
                        zh_opts.append(zt)
                    if et and et not in en_opts:
                        en_opts.append(et)
                    if len(zh_opts) >= 3:
                        break
                if zh_opts:
                    template_prompts[tid] = {
                        "zh": " / ".join(zh_opts),
                        "en": " / ".join(en_opts[:3]) if en_opts else " / ".join(zh_opts),
                    }

    common_prompts: dict[str, dict[str, str]] = {
        "gather": _resolve_text_key("lang_int_collection_common_option") or {"zh": "采集", "en": "Gather"},
        "open": _resolve_text_key("lang_int_trchest_common_option") or {"zh": "打开", "en": "Open"},
        "check": _resolve_text_key("lang_int_interact_general_check") or {"zh": "查看", "en": "Examine"},
        "use": _resolve_text_key("lang_int_collection_eswitch_option") or {"zh": "使用", "en": "Use"},
        "mine": {"zh": "开采", "en": "Mine"},
        "break": {"zh": "击碎", "en": "Break"},
    }
    return names, icons, template_prompts, doodad_info, common_prompts


def _resolve_doodad_entry(detail_id: str, doodad_info: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    dl = detail_id.lower()
    alias = _DOODAD_TABLE_ALIASES.get(dl)
    if alias and alias in doodad_info:
        return doodad_info[alias]
    if dl.startswith("int_doodad_"):
        suffix = dl[len("int_doodad_"):]
        for cand in (f"picks_{suffix}", f"pick_{suffix}", f"picks_{suffix}_1"):
            if cand in doodad_info:
                return doodad_info[cand]
    return None


def _refine_prop_label_and_prompt(
    detail_id: str,
    template_id: str,
    zh_lbl: str,
    en_lbl: str,
    has_narrative_payload: bool,
    template_prompts: dict[str, dict[str, str]],
    doodad_info: dict[str, dict[str, Any]],
    common_prompts: dict[str, dict[str, str]],
) -> tuple[str, str, dict[str, str] | None]:
    dl = detail_id.lower()
    if zh_lbl == "营火传送点" or dl.startswith("int_campfire"):
        zh_lbl = "协议传送点"
        en_lbl = "TP Point"
    is_generic = (not zh_lbl) or (zh_lbl in _GENERIC_PROP_LABELS) or (zh_lbl == detail_id)

    # 1. Exact DoodadGeneralTable label & interaction action (pickable / breakable)
    doodad = _resolve_doodad_entry(detail_id, doodad_info)
    prompt: dict[str, str] | None = None
    if doodad:
        if is_generic:
            zh_lbl = doodad["name"]["zh"]
            en_lbl = doodad["name"]["en"]
            is_generic = False
        if doodad.get("pickable"):
            prompt = common_prompts["gather"]
        elif doodad.get("breakable"):
            prompt = common_prompts["mine"] if "ore" in dl or "mine" in dl or "stone" in dl else common_prompts["break"]

    # 2. Structural bilingual refinement for remaining generic labels (chest tiers, doodads, devices)
    if is_generic:
        for prefix, r_zh, r_en in _PROP_LABEL_REFINEMENTS:
            if dl == prefix or dl.startswith(prefix):
                zh_lbl = r_zh
                en_lbl = r_en
                break

    # 3. Exact template interaction prompt from decoded interactive-data ClickTrigger components
    if prompt is None:
        prompt = template_prompts.get(detail_id) or (template_prompts.get(template_id) if template_id else None)
    if prompt is None and dl.startswith("int_trchest"):
        prompt = common_prompts["open"]
    elif prompt is None and has_narrative_payload:
        prompt = common_prompts["check"]

    return zh_lbl, en_lbl, prompt


def build_prop3d(layout: ExportLayout, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    catalog = _PropAssetCatalog(layout, out_dir)
    world_rot, script_rot = _load_registry_transforms(layout)
    item_names, item_icons, template_prompts, doodad_info, common_prompts = _load_item_lookup(layout)
    scales_by_logic, mines_by_level, airwalls_by_level = _load_leveldata_extras(item_names, item_icons)

    levels_summary: dict[str, dict[str, Any]] = {}
    tier_counts: Counter[str] = Counter()
    cat_counts: Counter[str] = Counter()

    loaded_maps: list[tuple[str, dict[str, Any]]] = []
    placed_enemy_ids: set[str] = set()
    for map_path in sorted(MAPS_DIR.glob("*.json")):
        mdoc = read_json(map_path) or {}
        loaded_maps.append((map_path.stem, mdoc))
        for mk in mdoc.get("markers") or []:
            did = str(mk.get("detailId") or mk.get("templateId") or "").strip()
            if did and (str(mk.get("kind") or "") == "enemy" or did.lower().startswith("eny_")):
                placed_enemy_ids.add(did)
    catalog.prewarm_enemy_acl_clips(placed_enemy_ids)

    for level_id, map_doc in loaded_maps:
        atlas_doc = read_json(ATLAS_DIR / f"{level_id}.json") or {}
        atlas_nodes: dict[str, Any] = atlas_doc.get("nodes") or {}

        props: list[dict[str, Any]] = []
        seen_mine_coords: set[tuple[int, int]] = set()
        poles_by_script: dict[str, list[tuple[int, list[float], list[float], float]]] = defaultdict(list)
        rope_tops: list[list[float]] = []
        rope_bottoms: list[list[float]] = []

        for mk in map_doc.get("markers") or []:
            kind = str(mk.get("kind") or "")
            if kind in SKIP_MARKER_KINDS:
                continue
            sub_kind = str(mk.get("subKind") or kind)
            detail_id = str(mk.get("detailId") or mk.get("templateId") or "").strip()
            if not detail_id:
                continue

            identity = str(mk.get("identity") or "")
            if identity.startswith("mission_area:"):
                continue
            atlas_info = atlas_nodes.get(identity) or {}
            has_narrative_payload = bool(
                mk.get("storyCount")
                or mk.get("documentTitle")
                or atlas_info.get("documents")
                or atlas_info.get("stories")
            )
            d_low = detail_id.lower()
            if detail_id in ALWAYS_INVISIBLE_3D_DETAILS or d_low.startswith(INVISIBLE_3D_PREFIXES):
                if not has_narrative_payload:
                    continue
                # Narrative-only invisible triggers/stains/spots stay on 2D pins/story overlay, never fake 3D boxes
                if d_low.startswith(("int_invisible_", "int_empty", "int_system_snapshot", "travel_pole_middle")):
                    continue
            if detail_id in INVISIBLE_EMPTY_DETAILS and not has_narrative_payload:
                continue
            if detail_id in {"int_narrative_empty", "int_narrative_scene_empty"} and not has_narrative_payload:
                continue

            pos = mk.get("position") or {}
            px, pz = pos.get("x"), pos.get("z")
            if px is None or pz is None:
                continue
            fx = float(px)
            fy = float(pos.get("y") or 0.0)
            fz = float(pz)

            if d_low.startswith("int_rope_port"):
                pt_xyz = [round(fx, 3), round(fy, 3), round(fz, 3)]
                if "bottom" in d_low:
                    rope_bottoms.append(pt_xyz)
                else:
                    rope_tops.append(pt_xyz)

            # Exact rotation + scale from WorldEntityRegistry + LevelData
            rx = ry = rz = 0.0
            sx = sy = sz = 1.0
            if identity.startswith("world:"):
                lid = identity[6:]
                rx, ry, rz = world_rot.get(lid, (0.0, 0.0, 0.0))
                sx, sy, sz = scales_by_logic.get(lid, (1.0, 1.0, 1.0))
            elif identity.startswith("script:"):
                rx, ry, rz = script_rot.get(identity[7:], (0.0, 0.0, 0.0))

            tpl_key = catalog.resolve_template(detail_id, kind, sub_kind)
            tpl = catalog.templates[tpl_key]
            # Skip non-collectible, non-story interactives that have neither InteractiveModelComponentData nor any 3D mesh
            if (
                not tpl["draws"]
                and str(tpl["category"]) not in {"chest_item", "resource"}
                and not has_narrative_payload
                and detail_id in catalog.known_interactive_ids
                and detail_id not in catalog.interactive_model_ids
            ):
                continue
            msc = float(tpl.get("modelScale") or 1.0)
            mat = _prop_world_matrix(
                fx, fy, fz,
                rx, ry, rz,
                sx * msc, sy * msc, sz * msc,
                z_up=bool(tpl.get("zUp")),
            )

            # Transform local pulley ring `(0, pulley_y, 0)` through the pylon's exact 4x4 matrix
            # so ceiling-mounted upside-down pylons (e.g. script:8700040013:40005) and tilted pylons
            # place the zipline trajectory at the actual world pulley ring.
            if "travel_pole" in detail_id.lower() and identity.startswith("script:"):
                sparts = identity.split(":")
                if len(sparts) >= 3 and sparts[2].isdigit():
                    pulley_local_y = 6.05 if "simple_travel_pole" in detail_id.lower() else round(
                        float(tpl.get("size") or 6.792) * (6.05 / 6.792), 3
                    )
                    p_vx = mat[4] * pulley_local_y + mat[12]
                    p_vy = mat[5] * pulley_local_y + mat[13]
                    p_vz = mat[6] * pulley_local_y + mat[14]
                    poles_by_script[sparts[1]].append((
                        int(sparts[2]),
                        [round(fx, 3), round(fy, 3), round(fz, 3)],
                        [round(-p_vx, 3), round(p_vy, 3), round(p_vz, 3)],
                        round(float(mat[5]), 4),
                    ))

            # Localized display label + exact/refined interaction prompt + item/mark icon sprite
            zh_lbl = (
                (atlas_info.get("title") or {}).get("zh")
                or ((mk.get("interactive") or {}).get("labels") or {}).get("zh")
                or str(mk.get("documentTitle") or mk.get("label") or detail_id)
            )
            en_lbl = (
                (atlas_info.get("title") or {}).get("en")
                or ((mk.get("interactive") or {}).get("labels") or {}).get("en")
                or zh_lbl
            )
            tpl_id_meta = str((mk.get("interactive") or {}).get("templateId") or "")
            zh_lbl, en_lbl, interact_prompt = _refine_prop_label_and_prompt(
                detail_id,
                tpl_id_meta,
                zh_lbl,
                en_lbl,
                has_narrative_payload,
                template_prompts,
                doodad_info,
                common_prompts,
            )
            icon_href = str(atlas_info.get("iconHref") or "")
            if not icon_href:
                items = atlas_info.get("items") or []
                if items and isinstance(items[0], dict):
                    icon_href = str(items[0].get("iconHref") or "")

            missions = sorted({
                *(str(m) for m in (mk.get("missions") or []) if m),
                *(str(m) for m in (mk.get("missionContexts") or []) if m),
            })

            cat = str(tpl["category"])
            if cat == "resource":
                seen_mine_coords.add((round(fx / 6.0), round(fz / 6.0)))

            prop_row: dict[str, Any] = {
                "id": f"m:{level_id}:{identity}",
                "identity": identity,
                "detailId": detail_id,
                "kind": kind,
                "subKind": sub_kind,
                "cat": cat,
                "tpl": tpl_key,
                "pos": [round(fx, 3), round(fy, 3), round(fz, 3)],
                "m": mat,
                "name": {"zh": zh_lbl, "en": en_lbl},
            }
            if interact_prompt:
                prop_row["interactPrompt"] = interact_prompt
            if icon_href:
                prop_row["icon"] = icon_href
            if missions:
                prop_row["missions"] = missions
            if has_narrative_payload:
                prop_row["hasStory"] = True
            props.append(prop_row)
            tier_counts[str(tpl["tier"])] += 1
            cat_counts[cat] += 1

        # Append LevelData factoryMines veins not already covered by a registry ore marker
        for mine in mines_by_level.get(level_id.lower(), []):
            mx, my, mz = mine["pos"]
            if (round(mx / 6.0), round(mz / 6.0)) in seen_mine_coords:
                continue
            tpl_key = catalog.resolve_template(mine["detailId"], "collectible", "gathering")
            tpl = catalog.templates[tpl_key]
            msc = float(tpl.get("modelScale") or 1.0)
            mat = _prop_world_matrix(mx, my, mz, 0.0, 0.0, 0.0, msc, msc, msc, z_up=bool(tpl.get("zUp")))
            prop_row = {
                "id": f"m:{level_id}:{mine['id']}",
                "identity": mine["id"],
                "detailId": mine["detailId"],
                "kind": "collectible",
                "subKind": "gathering",
                "cat": "resource",
                "tpl": tpl_key,
                "pos": mine["pos"],
                "m": mat,
                "name": mine["name"],
                "extraLevelData": True,
            }
            if mine.get("icon"):
                prop_row["icon"] = mine["icon"]
            props.append(prop_row)
            tier_counts[str(tpl["tier"])] += 1
            cat_counts["resource"] += 1

        # Cliff climbing ropes (`int_rope_port*`) from atlas polylines + vertically aligned top/bottom world anchors
        ropes: list[dict[str, Any]] = []
        seen_rope_keys: set[tuple[int, int, int, int]] = set()
        for pl in atlas_doc.get("polylines") or []:
            a = pl.get("from") or {}
            b = pl.get("to") or {}
            if a.get("x") is not None and b.get("x") is not None:
                pa = [round(float(a["x"]), 3), round(float(a.get("y") or 0.0), 3), round(float(a["z"]), 3)]
                pb = [round(float(b["x"]), 3), round(float(b.get("y") or 0.0), 3), round(float(b["z"]), 3)]
                if pb[1] > pa[1]:
                    pa, pb = pb, pa
                rkey = (round(pa[0]), round(pa[2]), round(pb[0]), round(pb[2]))
                seen_rope_keys.add(rkey)
                ropes.append({
                    "a": pa,
                    "b": pb,
                    "dist": pl.get("distanceMeters"),
                })
        used_bottoms: set[int] = set()
        for rt in rope_tops:
            best_bi = -1
            best_score = 999.0
            for bi, rb in enumerate(rope_bottoms):
                if bi in used_bottoms:
                    continue
                dy = rt[1] - rb[1]
                hdist = math.hypot(rt[0] - rb[0], rt[2] - rb[2])
                if 1.5 <= dy <= 85.0 and hdist <= 4.5:
                    sc_d = hdist + dy * 0.02
                    if sc_d < best_score:
                        best_score = sc_d
                        best_bi = bi
            if best_bi >= 0:
                used_bottoms.add(best_bi)
                rb = rope_bottoms[best_bi]
                rkey = (round(rt[0]), round(rt[2]), round(rb[0]), round(rb[2]))
                if rkey not in seen_rope_keys:
                    seen_rope_keys.add(rkey)
                    ropes.append({
                        "a": rt,
                        "b": rb,
                        "dist": round(math.sqrt((rt[0] - rb[0]) ** 2 + (rt[1] - rb[1]) ** 2 + (rt[2] - rb[2]) ** 2), 1),
                    })

        # Zipline cables (`travel_pole*`) between intra-script pylon chains
        ziplines: list[dict[str, Any]] = []
        for sid, p_list in sorted(poles_by_script.items()):
            ordered_poles = sorted(p_list, key=lambda item: item[0])
            for (_, p0, pa0, up0), (_, p1, pb1, up1) in zip(ordered_poles, ordered_poles[1:]):
                dist = math.hypot(p1[0] - p0[0], p1[2] - p0[2])
                if 4.0 <= dist <= 260.0:
                    ziplines.append({
                        "a": p0,
                        "b": p1,
                        "pa": pa0,
                        "pb": pb1,
                        "upA": up0,
                        "upB": up1,
                        "dist": round(dist, 1),
                        "scriptId": sid,
                    })

        raw_wb = (
            (map_doc.get("mapConfig") or {}).get("worldBounds")
            or (map_doc.get("minimap") or {}).get("worldBounds")
            or (map_doc.get("renderBackground") or {}).get("worldBounds")
            or map_doc.get("worldBounds")
        )
        wb_clean: dict[str, float] | None = None
        if isinstance(raw_wb, dict) and all(k in raw_wb for k in ("minX", "maxX", "minZ", "maxZ")):
            wb_clean = {k: round(float(raw_wb[k]), 2) for k in ("minX", "maxX", "minZ", "maxZ")}
        lvl_airwalls = airwalls_by_level.get(level_id.lower(), [])
        has_bounds = bool(wb_clean or lvl_airwalls)

        if not props and not ropes and not ziplines and not has_bounds:
            continue

        lvl_cat_counts = Counter(p["cat"] for p in props)
        levels_summary[level_id] = {
            "count": len(props),
            "ropes": len(ropes),
            "ziplines": len(ziplines),
            "airWalls": len(lvl_airwalls),
            "categories": dict(sorted(lvl_cat_counts.items())),
        }
        level_payload: dict[str, Any] = {
            "schema": SCHEMA,
            "levelId": level_id,
            "count": len(props),
            "props": props,
            "ropes": ropes,
            "ziplines": ziplines,
        }
        if has_bounds:
            level_payload["boundaries"] = {
                "worldBounds": wb_clean,
                "airWalls": lvl_airwalls,
            }
        write_canonical_json(out_dir / f"{level_id}.json", level_payload)

    attach_motion(catalog.meshes, catalog.beacon)
    attach_beacon_rings(catalog)
    index_payload = {
        "schema": SCHEMA,
        "evidence": {
            "transforms": "exact (WorldEntityRegistry position+rotation + LevelData scale/factoryMines)",
            "prefabContainerMeshes": "exact when ASSET_MAPS lists Mesh+Material PathIDs under ModelTable prefab",
            "artFamilyMeshes": "conditional (art-stem LOD0-LOD3 match for FBX-hosted chests, ores, crops, ropes, devices, and monsters)",
            "proceduralShapes": "structuralOnly stylized 3D fallback geometry for VFX-only collectibles and unloaded meshes",
            "tierCounts": dict(sorted(tier_counts.items())),
            "categoryCounts": dict(sorted(cat_counts.items())),
        },
        "meshes": catalog.meshes,
        "materials": catalog.materials,
        "templates": catalog.templates,
        "levels": levels_summary,
    }
    write_canonical_json(out_dir / "index.json", index_payload)
    return index_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-root", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    layout = ExportLayout(args.export_root) if args.export_root else EXPORT_LAYOUT
    summary = build_prop3d(layout, args.output_dir)
    total_props = sum(v["count"] for v in summary["levels"].values())
    print(
        f"Published {total_props} 3D world props/items across {len(summary['levels'])} levels "
        f"({len(summary['templates'])} templates, {len(summary['meshes'])} meshes, {len(summary['materials'])} materials)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
