"""Publish chunk-streamed 3D scene data for the Map page's scene viewer.

For each level this joins the static renderer draws of every exported
``InitChunkData`` chunk (``scripts.game_data.streaming.init_chunk_draws``) to
exported meshes, materials and textures:

* draw ref mesh/material hash -> stored path through the installed
  StringPathHash catalog (``exact`` hash lookup);
* stored path -> exported object. A mesh path ``<container>##<sub-asset>`` or
  a material ``.mat`` container that the StreamingAssets/Persistent asset maps
  list with one PathID is ``exact``; when the maps do not list the container,
  the sub-asset (or ``.mat`` file) name is matched to exactly one exported
  object name and is ``conditional`` on that name being unique;
* Material -> Texture2D through the material's ``m_TexEnvs`` PathID, matched to
  exactly one exported ``<name>_p<PathID>.png`` (``direct``).

* Material -> shader name, family and render state through
  ``scripts.webui.map.scene3d_materials`` (``conditional``; see that module).

The draw-ref column role is ``structuralOnly`` (see the reader). Every LOD of
a draw is published with its squared screen-size band, and shadow-only draws
(render flag ``0x400``) are dropped. The viewer picks a LOD with Unity's
LODGroup metric as endfield-noclip does (``conditional``, see the reader).
Each entity also carries its AABB (components 0..5), its distance-LOD flag
(component 58) and, for ``HLOD<tier>_..._Cluster_`` entities, its HLOD tier
(``conditional`` on the name). An entity the game repeats in every cell it
overlaps is published once, in the cell holding its AABB centre.

Matrices are published in the exported OBJ frame: AnimeStudio negates X when
writing a Mesh, so each Unity object-to-world matrix ``M`` is published as
``S M S`` with ``S = diag(-1, 1, 1)``; AABB centres are mirrored the same way.

Schema v2 draw rows are ``[mesh, submesh, material, lod, maxSq, minSq]`` with
``maxSq = -1`` for an unbounded top band; instances are
``{id, n, m, d, b: [cx, cy, cz, ex, ey, ez], dl?, h?}``.

Outputs, under ``webui/data/map_recovery/scene3d/<level>/``: ``index.json``
(chunk list, mesh table, material table, evidence counts) and
``chunks/<key>.json`` (entity instances). ``scene3d/index.json`` lists the
published levels. Nothing here reads another page's output.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
import re
import shutil
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    raise SystemExit("Run this maintained entry point as: python -m scripts.webui.map.build_map_scene3d")

from dataclasses import replace as dc_replace
from scripts.common import OUT_DIR, write_canonical_json
from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.dynamic_streaming import (
    _bounded_vector as dyn_bounded_vector,
    _field_span as dyn_field_span,
    _root_layout as dyn_root_layout,
    _table_layout as dyn_table_layout,
    _u32 as dyn_u32,
    _vector as dyn_vector,
)
from scripts.game_data.dynamic_scene_controls import index_level_dynamic_controls
from scripts.game_data.fbx_binary import extract_fbx_posed_scene, mat4_inv, mat4_mul
from scripts.game_data.unity_prefab_acl import (
    col_mat4_mul,
    resolve_dynamic_prefab_bundles,
)
from scripts.game_data.streaming.foliage_grids import (
    FOLIAGE_GRASS,
    FOLIAGE_TREE,
    has_foliage_grids,
    read_foliage_grids,
)
from scripts.game_data.streaming.init_chunk_draws import (
    EntityDraws,
    StringPathCatalog,
    decode_init_chunk,
    iter_entity_draws,
    iter_paired_entity_draws,
    scan_asset_map,
    scan_asset_map_shaders,
    split_mesh_path,
)
from scripts.game_data.unity_store import UnityObjectStore
from scripts.source_paths import ExportLayout
from scripts.game_data.streaming.chunk_lights import (
    ChunkLight,
    pack_viewer_light,
    read_chunk_lights,
)
from scripts.game_data.streaming.chunk_properties import (
    WATER_CONFIG_KEY,
    WATER_MESH_KEY,
    asset_properties,
    hlod_links,
    iter_water_surfaces,
)
from scripts.webui.map.map_recovery_sources import authored_streaming_scene
from scripts.webui.map.scene3d_common import pid_hex as _pid_hex
from scripts.webui.map.scene3d_rigid import attach_motion, fixture_bindings, portal_spin, satellite_spin
from scripts.webui.map.scene3d_model_effects import camera_billboards, clue_plane, meeting_models, monitor_plane, ship_effects
from scripts.webui.map.scene3d_terrain import build_terrain, scan_terrain_containers
from scripts.webui.map.scene3d_irradiance import build_irradiance
from scripts.webui.map.scene3d_environment import environment_candidates
from scripts.webui.map.scene3d_materials import (
    LIT_UV_SET_FAMILIES,
    classify,
    extract_surface_layers,
    resolve_emissive_color,
)

SCHEMA = "endfield.map-scene3d.v2"
FOLIAGE_SCHEMA = "endfield.map-foliage.v1"
PARTICLES_SCHEMA = "endfield.map-scene3d-particles.v1"
# A dungeon of ~190 cells: small enough for a page run, dense enough to stream.
DEFAULT_LEVEL = "dung02_dg002"
DEFAULT_OUTPUT = OUT_DIR / "map_recovery" / "scene3d"
CHUNK_RE = re.compile(r"^InitChunkData_(?:(-?\d+)_(-?\d+)|Global)_(\d+)_(\d+)\.bytes$")
STREAMING_CHUNK_RE = re.compile(r"^StreamingChunkData_(?:(-?\d+)_(-?\d+)|Global)_(\d+)_(\d+)\.bytes$")
PID_FILE_RE = re.compile(r"^(.*)_p([0-9A-F]{16})\.(obj|png)$")
BASE_SLOTS = ("_BaseColorMap", "_BaseMap", "_MainTex", "_CloudMap")
SLUDGE_BASE_SLOTS = ("_BaseColorMap", "_BaseMap", "_MainTex", "_MainTex3", "_CloudMap")
MRO_SLOTS = ("_MROMap",)
NORMAL_SLOTS = ("_NormalMap", "_BumpMap")
EMISSIVE_SLOTS = ("_EmissiveMap", "_EmissionMap")
CHUNK_SIZE = 128.0
HLOD_RE = re.compile(r"^HLOD(\d+)_\d+_\d+_Cluster_")
ASSET_MAPS = (
    ("StreamingAssets", "endfield_streamingassets_assets.json"),
    ("Persistent", "endfield_persistent_assets.json"),
)


def _file_index(folder: Path, suffix: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Exported ``<name>_p<PID>.<ext>`` files keyed by PathID and by casefolded name."""
    by_pid: dict[str, list[str]] = defaultdict(list)
    by_name: dict[str, list[str]] = defaultdict(list)
    for path in folder.iterdir():
        match = PID_FILE_RE.match(path.name)
        if not match or match.group(3) != suffix:
            continue
        by_pid[match.group(2)].append(path.name)
        by_name[match.group(1).casefold()].append(path.name)
    return by_pid, by_name


def _mirror(matrix: tuple[float, ...]) -> list[float]:
    """Column-major ``S M S`` with ``S = diag(-1, 1, 1)``."""
    out = list(matrix)
    for column in range(4):
        for row in range(4):
            if (row == 0) != (column == 0):
                out[column * 4 + row] = -out[column * 4 + row]
    return [round(value, 6) for value in out]


def _color(colors: dict, name: str) -> list[float] | None:
    value = colors.get(name)
    if not isinstance(value, dict):
        return None
    return [round(float(value.get(channel, 0.0)), 4) for channel in "rgba"]


class _Resolver:
    def __init__(self, layout: ExportLayout) -> None:
        self.layout = layout
        self.store = UnityObjectStore.for_export(layout.root)
        self.mesh_by_pid, self.mesh_by_name = _file_index(layout.unity_type_dir("Mesh"), "obj")
        self.tex_by_pid, _ = _file_index(layout.unity_type_dir("Texture2D"), "png")
        self.asset_rows: dict[tuple[str, str], dict[str, set[int]]] = {}
        self._all_scanned = False
        self._shaders: dict[int, set[str]] | None = None
        self.terrain_containers: dict[str, int] | None = None
        self._mesh_cache: dict[str, dict[str, Any]] = {}
        self._material_cache: dict[str, dict[str, Any]] = {}
        self._mat_doc_by_pid: dict[int, tuple[str, str]] | None = None

    def material_by_pid_or_name(self, mat_pid: int, mat_name: str) -> dict[str, Any] | None:
        """Resolve a Material directly by ``Unity.sqlite`` PathID (falling back to ``mat_name``)."""
        if self._mat_doc_by_pid is None:
            self._mat_doc_by_pid = {
                int(row.path_id): (str(row.name), str(row.object_name or row.name))
                for row in self.store.rows("Material", "*")
            }
        if mat_pid and mat_pid in self._mat_doc_by_pid:
            cache_key = f"pid:{mat_pid}"
            if cache_key in self._material_cache:
                return self._material_cache[cache_key]
            doc_file, obj_name = self._mat_doc_by_pid[mat_pid]
            payload = self.store.read_json("Material", doc_file)
            shader = self.shader(payload)
            classified = classify(payload, shader)
            family = str(classified.get("family") or "")
            out = {
                "name": obj_name,
                "tier": "direct",
                "path": cache_key,
                "shader": shader,
                **classified,
                **self._appearance(payload, family, shader),
                **extract_surface_layers(payload, shader, family, self._texture),
            }
            if classified.get("look") == "mist":
                out["mistCard"] = self._mist_card(payload)
            self._material_cache[cache_key] = out
            return out
        if mat_name:
            return self.material(mat_name)
        return None

    def preload_all(self) -> None:
        """Scan the asset maps once across all scenes so multi-level builds do not repeat mmap scans."""
        if self._all_scanned:
            return
        for layer, name in ASSET_MAPS:
            path = self.layout.asset_map_dir(layer) / name
            if not path.is_file():
                continue
            for key, rows in scan_asset_map(path, None).items():
                target = self.asset_rows.setdefault(key, {})
                for row_name, ids in rows.items():
                    target.setdefault(row_name, set()).update(ids)
        self._all_scanned = True
        self.terrain_containers = scan_terrain_containers(self.layout, ASSET_MAPS)

    def shader(self, payload: dict) -> str | None:
        """Shader name for a Material's ``m_Shader`` PathID (``conditional``)."""
        if self._shaders is None:
            self._shaders = {}
            for layer, name in ASSET_MAPS:
                path = self.layout.asset_map_dir(layer) / name
                if path.is_file():
                    for pid, names in scan_asset_map_shaders(path).items():
                        self._shaders.setdefault(pid, set()).update(names)
        pid = (payload.get("m_Shader") or {}).get("m_PathID")
        names = self._shaders.get(int(pid), set()) if pid else set()
        return next(iter(names)) if len(names) == 1 else None

    def scan(self, containers: set[str]) -> None:
        if self._all_scanned or not containers:
            return
        for layer, name in ASSET_MAPS:
            path = self.layout.asset_map_dir(layer) / name
            if not path.is_file():
                continue
            for key, rows in scan_asset_map(path, containers).items():
                target = self.asset_rows.setdefault(key, {})
                for row_name, ids in rows.items():
                    target.setdefault(row_name, set()).update(ids)

    def mesh(self, path: str) -> dict[str, Any]:
        cached = self._mesh_cache.get(path)
        if cached is not None:
            return cached
        container, sub_asset = split_mesh_path(path)
        name = sub_asset or Path(container).stem
        rows = self.asset_rows.get(("Mesh", container), {})
        ids = rows.get(name.casefold(), set()) if sub_asset else set().union(*rows.values()) if len(rows) == 1 else set()
        files = sorted({file for pid in ids for file in self.mesh_by_pid.get(_pid_hex(pid), ())})
        if len(files) == 1:
            out: dict[str, Any] = {"rel": f"Unity/Mesh/{files[0]}", "tier": "exact", "path": path}
        elif not rows or not ids:
            candidates = self.mesh_by_name.get(name.casefold(), [])
            if len(candidates) == 1:
                out = {"rel": f"Unity/Mesh/{candidates[0]}", "tier": "conditional", "path": path}
            else:
                out = {"tier": "unresolved", "path": path, "reason": f"name-matches:{len(candidates)}"}
        else:
            out = {"tier": "unresolved", "path": path, "reason": f"asset-map-objects:{len(files)}"}
        self._mesh_cache[path] = out
        return out

    def material(self, path: str) -> dict[str, Any]:
        if path.startswith("pid:"):
            try:
                by_pid = self.material_by_pid_or_name(int(path[4:]), "")
                if by_pid is not None:
                    return by_pid
            except ValueError:
                pass
        cached = self._material_cache.get(path)
        if cached is not None:
            return cached
        name = Path(path).stem
        rows = self.asset_rows.get(("Material", path.casefold()), {})
        ids = set().union(*rows.values()) if rows else set()
        documents = [
            row for pid in ids for row in self.store.rows_by_path_id(pid) if row.type == "Material"
        ]
        tier = "exact"
        payload: dict[str, Any] | None = None
        if len(documents) != 1:
            if len(documents) > 1:
                cands = [(row, self.store.read_json("Material", row.name)) for row in documents]
                spids = {(p.get("m_Shader") or {}).get("m_PathID") for _r, p in cands}
                if len(spids) == 1 and None not in spids:
                    cands.sort(key=lambda item: (item[0].mtime_ns, item[0].path_id), reverse=True)
                    documents = [cands[0][0]]
                    payload = cands[0][1]
                    tier = "conditional"
            if len(documents) != 1:
                if ids:
                    out = {"tier": "unresolved", "path": path, "reason": f"asset-map-documents:{len(documents)}"}
                    self._material_cache[path] = out
                    return out
                documents = self.store.rows_by_object_name("Material", name)
                tier = "conditional"
                if len(documents) > 1:
                    cands = [(row, self.store.read_json("Material", row.name)) for row in documents]
                    spids = {(p.get("m_Shader") or {}).get("m_PathID") for _r, p in cands}
                    if len(spids) == 1 and None not in spids:
                        cands.sort(key=lambda item: (item[0].mtime_ns, item[0].path_id), reverse=True)
                        documents = [cands[0][0]]
                        payload = cands[0][1]
                if len(documents) != 1:
                    out = {"tier": "unresolved", "path": path, "reason": f"name-matches:{len(documents)}"}
                    self._material_cache[path] = out
                    return out
        if payload is None:
            payload = self.store.read_json("Material", documents[0].name)
        shader = self.shader(payload)
        classified = classify(payload, shader)
        family = str(classified.get("family") or "")
        out = {"name": name, "tier": tier, "path": path, "shader": shader,
               **classified, **self._appearance(payload, family, shader),
               **extract_surface_layers(payload, shader, family, self._texture)}
        if classified.get("look") == "mist":
            out["mistCard"] = self._mist_card(payload)
        self._material_cache[path] = out
        return out

    def _mist_card(self, payload: dict) -> dict[str, Any]:
        """Mist-card detail after endfield-noclip mist-card.ts describeMistCard.

        The noise texture breaks the main texture's red up and drives the wind
        gusts; lit cards blend the indirect colour towards the sun-lit base
        colour by _LightFactor; the Fresnel term fades cards seen edge-on.
        Defaults are noclip's. Soft blending against the scene depth is not
        reproduced by the viewer.
        """
        saved = payload.get("m_SavedProperties") or {}
        floats = saved.get("m_Floats") or {}
        colors = saved.get("m_Colors") or {}
        keywords = set(payload.get("m_ValidKeywords") or [])

        def f(key: str, default: float) -> float:
            value = floats.get(key)
            return round(float(value), 5) if isinstance(value, (int, float)) else default

        separate = f("_UseSeparateScale", 0) != 0
        scale = f("_WindScale", 1)
        out: dict[str, Any] = {
            "useWind": f("_UseWind", 0),
            "wind": [f("_WindNoiseIntensity", 0), f("_WindNoiseContrast", 0),
                     round(scale * (f("_WindScaleX", 1) if separate else 1), 5),
                     round(scale * (f("_WindScaleY", 1) if separate else 1), 5),
                     f("_WindSpeed", 0)],
            "windDir": [f("_WindDirX", 1), f("_WindDirY", 0)],
            "lit": "_USE_LIGHTING" in keywords and f("_UseLighting", 0) != 0,
            "lightFactor": f("_LightFactor", 0),
            "indirect": (_color(colors, "_IndirectColor") or [0, 0, 0, 1])[:3],
        }
        cloud = (saved.get("m_TexEnvs") or {}).get("_CloudMap")
        if cloud is not None:
            # HGRP/CloudCard (skybox cloud cylinders): _CloudMap alpha is the
            # card coverage and red its brightness; the shadow/highlight
            # colours tint that ramp. Name-inferred (no shader source and no
            # noclip port), so the evidence row says conditional.
            out["cloud"] = {
                "shadows": (_color(colors, "_ShadowsColor") or [1, 1, 1, 1])[:3],
                "highlights": (_color(colors, "_HighlightsColor") or [1, 1, 1, 1])[:3],
            }
        if f("_UseFresnel", 0) != 0:
            out["fresnel"] = [f("_FresnelIntensity", 0), f("_FresnelContract", 1), f("_FlipFresnel", 0)]
        noise = self._texture(saved.get("m_TexEnvs") or {}, ("_NoiseTex",))
        if noise and noise.get("rel"):
            out["noise"] = noise
        return out

    def _texture(self, tex_envs: dict, slots: tuple[str, ...]) -> dict[str, Any] | None:
        for slot in slots:
            env = tex_envs.get(slot) or {}
            texture = env.get("m_Texture") or {}
            pid = texture.get("m_PathID")
            if texture.get("IsNull") or not pid:
                continue
            files = self.tex_by_pid.get(_pid_hex(int(pid)), [])
            if len(files) != 1:
                return {"slot": slot, "tier": "unresolved", "reason": f"texture-files:{len(files)}"}
            scale = env.get("m_Scale") or {}
            offset = env.get("m_Offset") or {}
            out: dict[str, Any] = {"slot": slot, "rel": f"Unity/Texture2D/{files[0]}", "tier": "direct"}
            st = [float(scale.get("X", 1.0)), float(scale.get("Y", 1.0)),
                  float(offset.get("X", 0.0)), float(offset.get("Y", 0.0))]
            if st != [1.0, 1.0, 0.0, 0.0]:
                out["st"] = [round(value, 5) for value in st]
            return out
        return None

    def _appearance(self, payload: dict, family: str = "", shader: str | None = None) -> dict[str, Any]:
        saved = payload.get("m_SavedProperties") or {}
        tex_envs = saved.get("m_TexEnvs") or {}
        floats = saved.get("m_Floats") or {}
        colors = saved.get("m_Colors") or {}
        out: dict[str, Any] = {}
        textures = {}
        is_hlod = family == "hlod"
        is_sludge = bool(family == "erosion" and shader and "sludge" in shader.lower())
        base_slots = SLUDGE_BASE_SLOTS if is_sludge else BASE_SLOTS
        mro_slots = ("_MetallicGlossMap", "_MROMap") if family == "characterNpr" else MRO_SLOTS
        uv_set_props = {
            "base": "_BaseUVSet",
            "mro": "_BasePbrMapUVSet",
            "normal": "_BasePbrMapUVSet",
            "emissive": "_EmissiveUVSet",
        }
        for key, slots in (("base", base_slots), ("mro", mro_slots), ("normal", NORMAL_SLOTS),
                           ("emissive", EMISSIVE_SLOTS)):
            # surfaces/lit.ts: HGRP/LitHLOD _NormalMap is object/baked HLOD data, not tangent-space normal
            if is_hlod and key == "normal":
                continue
            texture = self._texture(tex_envs, slots)
            if texture:
                if family in LIT_UV_SET_FAMILIES:
                    uv_val = floats.get(uv_set_props[key])
                    if isinstance(uv_val, (int, float)) and float(uv_val) >= 0.5:
                        texture["uv1"] = 1
                textures[key] = texture
        if textures:
            out["textures"] = textures
        # surfaces/lit.ts: HGRP/LitHLOD ignores _BaseColor (uses baked atlas albedo with tint [1, 1, 1])
        if not is_hlod:
            base_color = _color(colors, "_BaseColor") or _color(colors, "_Color")
            if base_color:
                out["baseColor"] = base_color
        emissive = resolve_emissive_color(payload, family)
        if emissive:
            out["emissiveColor"] = emissive
        for key in ("_BaseColorBrighterScale", "_BaseColorTintCover", "_Metallic", "_RoughnessMin",
                    "_RoughnessMax", "_NormalScale", "_OcclusionStrength"):
            if is_hlod and key == "_BaseColorTintCover":
                continue
            if isinstance(floats.get(key), (int, float)):
                out[key.lstrip("_")] = round(float(floats[key]), 4)
        parallax = self._parallax(payload, tex_envs, floats, colors)
        if parallax:
            out["parallax"] = parallax
        return out

    def _parallax(self, payload: dict, tex_envs: dict, floats: dict, colors: dict) -> dict[str, Any] | None:
        """``_PARALLAX_MAP`` originium glow parameters (endfield-noclip ``parallaxGlowOf``).

        Follows noclip's packages/extractor/src/game/materials/surfaces/lit-overlays.ts
        and docs/game-data/materials.md "Lit layers": the pattern map's green
        channel blends ``_ParallaxColorDark`` -> HDR ``_ParallaxColor`` (both
        scaled by ``_ParallaxIntensity``), emitted as colour * mask^2 *
        (N.V)^floor(_ParallaxFresnelStrength) * pulse. ``_PARALLAX_MAP_WORLDSPACE``
        is not reproduced. Both pattern maps ignore the material ``_ST``.
        """
        keywords = set(payload.get("m_ValidKeywords") or [])
        if "_PARALLAX_MAP" not in keywords:
            return None

        def number(name: str, default: float) -> float:
            value = floats.get(name)
            return float(value) if isinstance(value, (int, float)) else default

        intensity = number("_ParallaxIntensity", 1.0)
        bright = _color(colors, "_ParallaxColor") or [0.0, 0.0, 0.0, 1.0]
        dark = _color(colors, "_ParallaxColorDark") or [0.0, 0.0, 0.0, 1.0]
        out: dict[str, Any] = {
            "bright": [round(value * intensity, 4) for value in bright[:3]],
            "dark": [round(value * intensity, 4) for value in dark[:3]],
            "fresnelPower": float(int(number("_ParallaxFresnelStrength", 1.0))),
            "pulseMinimum": round(number("_ParallaxMinBrightness", 0.0), 4),
            "maskChannel": int(number("_ParallaxMaskChannel", 0.0)),
            "tilling": round(number("_ParallaxTilling", 1.0), 4),
            "noiseTilling": round(number("_ParallaxNoiseMapTilling", 1.0), 4),
            "depth": round(number("_ParallaxStrength", 0.0), 4),
            "worldSpace": "_PARALLAX_MAP_WORLDSPACE" in keywords,
        }
        for key, slot in (("pattern", "_ParallaxMap"), ("noise", "_ParallaxNoiseMap")):
            texture = self._texture(tex_envs, (slot,))
            if texture:
                texture.pop("st", None)
                out[key] = texture
        return out


def _level_chunks(layout: ExportLayout, level: str) -> list[tuple[str, Path, int | None, int | None]]:
    folder = layout.raw / "Streaming" / "PC" / level / "Streaming"
    out = []
    for path in sorted(folder.glob("InitChunkData_*.bytes")):
        match = CHUNK_RE.match(path.name)
        if not match:
            raise SystemExit(f"build_map_scene3d: unexpected chunk name {path}")
        x, z, state, area = match.groups()
        if (state, area) != ("0", "0"):
            continue  # alternate scene states are published separately under states/<index>/chunks/
        key = "global" if x is None else f"{x}_{z}"
        out.append((key, path, None if x is None else int(x), None if z is None else int(z)))
    return out


def _level_state_chunks(layout: ExportLayout, level: str) -> dict[int, list[tuple[str, Path, int | None, int | None]]]:
    """Group non-base ``InitChunkData_*_<fileState>_0.bytes`` by ``stateIndex = fileState - 1``."""
    folder = layout.raw / "Streaming" / "PC" / level / "Streaming"
    if not folder.is_dir():
        return {}
    by_state: dict[int, list[tuple[str, Path, int | None, int | None]]] = defaultdict(list)
    for path in sorted(folder.glob("InitChunkData_*.bytes")):
        match = CHUNK_RE.match(path.name)
        if not match:
            continue
        x, z, state, area = match.groups()
        file_state = int(state)
        if file_state <= 0 or area != "0":
            continue
        state_index = file_state - 1
        key = "global" if x is None else f"{x}_{z}"
        by_state[state_index].append((key, path, None if x is None else int(x), None if z is None else int(z)))
    return dict(sorted(by_state.items()))


def _simplify_condition(cond: Any) -> dict[str, Any] | None:
    if not isinstance(cond, dict):
        return None
    ctype = str(cond.get("$type") or "").split(",", 1)[0].rsplit(".", 1)[-1]
    if ctype == "SimpleConditionCheckQuestState":
        return {
            "kind": "questState",
            "questId": str(cond.get("questId") or ""),
            "op": int(cond.get("compareOperator") or 0),
            "target": int(cond.get("compareTarget") or 0),
        }
    if ctype == "SimpleConditionCheckMissionState":
        return {
            "kind": "missionState",
            "missionId": str(cond.get("missionId") or ""),
            "op": int(cond.get("compareOperator") or 0),
            "target": int(cond.get("compareTarget") or 0),
        }
    if ctype == "SimpleConditionCheckMapVar":
        return {
            "kind": "mapVar",
            "mapId": str(cond.get("belongMapId") or ""),
            "varName": str(cond.get("mapVarName") or ""),
            "op": int(cond.get("compareOperator") or 0),
            "target": int(cond.get("compareTarget") or 0),
        }
    if ctype == "SimpleConditionCheckGlobalVar":
        return {
            "kind": "globalVar",
            "varName": str(cond.get("globalVarName") or ""),
            "op": int(cond.get("compareOperator") or 0),
            "target": int(cond.get("compareTarget") or 0),
        }
    if ctype == "CombinedConditionRuntime":
        subs = [s for raw in (cond.get("subConditions") or []) if (s := _simplify_condition(raw)) is not None]
        return {
            "kind": "combined",
            "logic": "or" if int(cond.get("conditionOperator") or 0) == 1 else "and",
            "reverse": bool(cond.get("reverse")),
            "subs": subs,
        }
    return {"kind": ctype or "unknown"}


def _read_map_config_states(layout: ExportLayout, level: str) -> tuple[dict[int, str], dict[str, dict[str, Any]]]:
    """Read ``Json/MapConfig/<level>.json`` ``sceneStates`` and ``sceneStateConditions``."""
    import json

    mc_dir = layout.json_dir / "MapConfig"
    if not mc_dir.is_dir():
        return {}, {}
    target = mc_dir / f"{level}.json"
    if not target.is_file():
        matches = [p for p in mc_dir.glob("*.json") if p.stem.casefold() == level.casefold()]
        if not matches:
            return {}, {}
        target = matches[0]
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    raw_states = doc.get("sceneStates")
    names_by_idx: dict[int, str] = {}
    if isinstance(raw_states, dict):
        for name, val in raw_states.items():
            if isinstance(name, str) and name and isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                names_by_idx[val] = name
    cond_by_name: dict[str, dict[str, Any]] = {}
    for row in doc.get("sceneStateConditions") or []:
        if not isinstance(row, dict):
            continue
        sname = str(row.get("stateName") or "").strip()
        parsed = _simplify_condition(row.get("condition"))
        if sname and parsed:
            cond_by_name[sname] = parsed
    return names_by_idx, cond_by_name


def _lod_row(draw) -> tuple[float, float]:
    """``(maxSq, minSq)`` of a draw's band, ``maxSq = -1`` when unbounded."""
    upper = draw.lod_max_sq
    upper = -1.0 if upper == float("inf") or upper > 1e30 else round(upper, 6)
    return upper, round(draw.lod_min_sq, 6)


def _cell(value: float) -> int:
    return int(value // CHUNK_SIZE)


WATER_CONFIG_FIELDS = ("absorptionTint", "absorptionTint2", "scatterTint", "flowBaseColor", "foamColorG")
WATER_CONFIG_SCALARS = ("envLightIntensity", "specular", "roughness", "absorptionScale", "scatterScale",
                        "safeFullAbsorpDistance", "waterIOR", "useFlowMap", "FlowmapOption", "foamOpacity",
                        "foamShapeOffset", "foamFadeDistance", "causticTilling", "causticOpacity",
                        "causticDistort", "causticSpeed", "causticStartDepth", "causticEndDepth",
                        "normalTilling", "normalScale", "largeWaveNormalTilling", "largeWaveNormalScale",
                        "flowSpeed", "flowFullCycle", "largeWaveFlowSpeed", "flowFullCycleLarge",
                        "largeWaveInvDir", "distanceFade", "distanceNormalMinStrength", "foamRoughness")
# Stand-in for the game's wave normal array (Global_Water_Config.normalMapArray,
# a 2-layer Texture2DArray that is not in the export): the one exported water
# wave normal texture from sceneassets/com/water/textures.
WAVE_NORMAL_STAND_IN = "T_water_normal02_WN_p"


def _water_global(resolver: "_Resolver", level: str) -> dict[str, Any] | None:
    """The level's Global_Water_Config: flow map placement and the caustic map.

    Picked as the one Global_Water_Config whose sector paths name the level
    folder (``.../LunaScenes/<level>/ReleaseData/WaterData/...``); after
    endfield-noclip water.md the global flow map covers
    ``uv = (world.xz - sceneCenterOffset) / mapSize + 0.5``. The per-sector
    flow tiles (waterSectorTexture0) are not exported, so only the global map
    is published.
    """
    needle = f"/{level}/"
    found = []
    for row in resolver.store.rows_by_object_name("MonoBehaviour", "Global_Water_Config"):
        payload = resolver.store.read_json("MonoBehaviour", row.name)
        if any(needle in str(p) for p in payload.get("sectorDataPaths") or []):
            found.append(payload)
    if len(found) != 1:
        return None
    payload = found[0]
    centre = payload.get("sceneCenterOffset") or {}
    out: dict[str, Any] = {
        "center": [float(centre.get("x", 0.0)), float(centre.get("y", 0.0))],
        "mapSize": float(payload.get("mapSize") or 0.0),
    }
    for key in ("flowMap", "causticMap"):
        pid = (payload.get(key) or {}).get("m_PathID")
        files = resolver.tex_by_pid.get(_pid_hex(int(pid)), []) if pid else []
        if len(files) == 1:
            out[key] = f"Unity/Texture2D/{files[0]}"
    wave = sorted(p.name for p in resolver.layout.unity_type_dir("Texture2D").glob(WAVE_NORMAL_STAND_IN + "*.png"))
    if len(wave) == 1:
        out["waveNormal"] = f"Unity/Texture2D/{wave[0]}"
    return out


def _water_configs(store: UnityObjectStore, names: set[str]) -> dict[str, dict[str, Any]]:
    """Selected WaterConfig MonoBehaviour fields, keyed by config basename (name-joined)."""
    out: dict[str, dict[str, Any]] = {}
    for name in sorted(names):
        stem = name.rsplit(".", 1)[0]
        rows = store.rows_by_object_name("MonoBehaviour", stem)
        if len(rows) != 1:
            continue
        payload = store.read_json("MonoBehaviour", rows[0].name)
        config: dict[str, Any] = {}
        for key in WATER_CONFIG_FIELDS:
            value = payload.get(key)
            if isinstance(value, dict):
                config[key] = [round(float(value.get(c, 0.0)), 4) for c in "rgb"]
        for key in WATER_CONFIG_SCALARS:
            value = payload.get(key)
            if isinstance(value, (int, float)):
                config[key] = round(float(value), 4)
        flow_dir = payload.get("flowDirectionVector2")
        if isinstance(flow_dir, dict):
            config["flowDirectionVector2"] = [round(float(flow_dir.get(c, 0.0)), 4) for c in "xy"]
        out[name] = config
    return out


def _water_surfaces(layout: ExportLayout, catalog: StringPathCatalog, level: str,
                    stats: Counter) -> list[dict[str, Any]]:
    """Global-chunk water surfaces bound to their mesh and WaterConfig paths."""
    folder = layout.raw / "Streaming" / "PC" / level / "Streaming"
    init_path = folder / "InitChunkData_Global_0_0.bytes"
    streaming_path = folder / "StreamingChunkData_Global_0_0.bytes"
    if not (init_path.is_file() and streaming_path.is_file()):
        return []
    surfaces = list(iter_water_surfaces(decode_init_chunk(init_path.read_bytes())))
    if not surfaces:
        return []
    bound = asset_properties(decode_init_chunk(streaming_path.read_bytes()), {WATER_MESH_KEY, WATER_CONFIG_KEY})
    rows = []
    for surface in surfaces:
        props = bound.get(surface.id, {})
        mesh = catalog.lookup(props[WATER_MESH_KEY]) if WATER_MESH_KEY in props else None
        config = catalog.lookup(props[WATER_CONFIG_KEY]) if WATER_CONFIG_KEY in props else None
        stats["waterSurfaces"] += 1
        stats["waterMeshUnbound" if mesh is None else "waterMeshBound"] += 1
        b = surface.bounds
        rows.append({
            "id": surface.id, "name": surface.name, "mesh": mesh, "matrix": surface.matrix,
            "b": [round(-b[0], 3), round(b[1], 3), round(b[2], 3), round(b[3], 3), round(b[4], 3), round(b[5], 3)]
            if b else None,
            "config": config.rsplit("/", 1)[-1] if config else None,
        })
    return rows


def _hlod_links(layout: ExportLayout, level: str, stats: Counter) -> dict[int, Any]:
    """Every base-state (0_0) HLODInfo link of the level's StreamingChunkData files (noclip hlodLink)."""
    folder = layout.raw / "Streaming" / "PC" / level / "Streaming"
    links: dict[int, Any] = {}
    for path in sorted(folder.glob("StreamingChunkData_*.bytes")):
        match = STREAMING_CHUNK_RE.match(path.name)
        if not match or match.groups()[2:] != ("0", "0"):
            continue
        for entity_id, link in hlod_links(decode_init_chunk(path.read_bytes())).items():
            if links.setdefault(entity_id, link) != link:
                stats["hlodDuplicateMismatches"] += 1
    stats["hlodLinks"] = len(links)
    stats["hlodClusters"] = sum(1 for link in links.values() if link.child_count)
    return links


DYN_MODEL_GRID_FIELD = 7
DYN_MODEL_STRIDE = 104
DYN_EFFECT_GRID_FIELD = 8
DYN_EFFECT_STRIDE = 144
DYN_PREFAB_LOD_BANDS: dict[int, tuple[float, float]] = {
    0: (-1.0, 0.020),
    1: (0.020, 0.004),
    2: (0.004, 0.0008),
    3: (0.0008, 0.00018),
    4: (0.00018, 0.00004),
    5: (0.00004, 0.00001),
}


def _unity_trs_matrix(
    px: float, py: float, pz: float,
    rx_deg: float, ry_deg: float, rz_deg: float,
    sx: float, sy: float, sz: float,
) -> tuple[float, ...]:
    """Column-major Unity object-to-world TRS matrix (``Ry * Rx * Rz * S``)."""
    rx = math.radians(rx_deg)
    ry = math.radians(ry_deg)
    rz = math.radians(rz_deg)
    cx, s_x = math.cos(rx), math.sin(rx)
    cy, s_y = math.cos(ry), math.sin(ry)
    cz, s_z = math.cos(rz), math.sin(rz)

    def xform(vx: float, vy: float, vz: float) -> tuple[float, float, float]:
        vx *= sx
        vy *= sy
        vz *= sz
        x1 = cz * vx - s_z * vy
        y1 = s_z * vx + cz * vy
        z1 = vz
        x2 = x1
        y2 = cx * y1 - s_x * z1
        z2 = s_x * y1 + cx * z1
        x3 = cy * x2 + s_y * z2
        y3 = y2
        z3 = -s_y * x2 + cy * z2
        return x3, y3, z3

    c0 = xform(1.0, 0.0, 0.0)
    c1 = xform(0.0, 1.0, 0.0)
    c2 = xform(0.0, 0.0, 1.0)
    return (
        c0[0], c0[1], c0[2], 0.0,
        c1[0], c1[1], c1[2], 0.0,
        c2[0], c2[1], c2[2], 0.0,
        px, py, pz, 1.0,
    )


def _inspect_obj_aabb_and_submeshes(obj_path: Path) -> tuple[tuple[float, float, float, float, float, float] | None, int]:
    """Read exported OBJ vertex AABB ``(minX, maxX, minY, maxY, minZ, maxZ)`` and face-bearing group count."""
    if not obj_path.is_file():
        return None, 0
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    v_cnt = 0
    group_faces: list[bool] = []
    any_faces = False
    try:
        with obj_path.open("r", encoding="utf-8", errors="ignore") as fh:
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
                        v_cnt += 1
                elif line.startswith("g "):
                    group_faces.append(False)
                elif line.startswith("f "):
                    any_faces = True
                    if group_faces:
                        group_faces[-1] = True
    except OSError:
        return None, 0
    if v_cnt == 0 or not any_faces:
        return None, 0
    sub_cnt = sum(1 for has_f in group_faces if has_f) or 1
    return (min_x, max_x, min_y, max_y, min_z, max_z), sub_cnt


FB_INIT_RE = re.compile(r"^fb_init_(\d+)_(-?\d+)\.bytes$")


def _clean_dyn_label(names: list[str]) -> str:
    if not names:
        return ""
    cleaned_primary: list[str] = []
    cleaned_fallback: list[str] = []
    for raw in names:
        s = str(raw or "").strip()
        if not s:
            continue
        is_prefab = bool(re.match(r"^P_", s, flags=re.IGNORECASE))
        s = re.sub(r"_ECSMerged.*$", "", s, flags=re.IGNORECASE)
        s = re.sub(r"#.*$", "", s)
        s = re.sub(r"\s*\(\d+\)$", "", s)
        s = re.sub(r"^(?:P|S|A)_(?:igroup_|iprop_|anm_|build_|prop_|rock_|module_)?", "", s, flags=re.IGNORECASE)
        s = s.strip(" _")
        if not s:
            continue
        low = s.lower()
        if low.startswith(("midlight", "pointlight", "spotlight", "fx_", "vfx_", "fxmap_", "fxint_", "fxui_")) or low in ("cube", "quad", "plane"):
            cleaned_fallback.append(s)
        else:
            # Weight authored prefab stems higher when naming a mixed prefab+ECS group
            cleaned_primary.extend([s] * (3 if is_prefab else 1))
    pool = cleaned_primary or cleaned_fallback
    if not pool:
        return ""
    top_name, _ = Counter(pool).most_common(1)[0]
    return top_name[:42]


def _finalize_dynamic_controls(
    raw_controls: list[dict[str, Any]],
    instance_lists: list[list[dict[str, Any]]],
    env_volumes: list[dict[str, Any]] | None = None,
    lights: list[dict[str, Any]] | None = None,
    particles: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Compact ``dynamicControls`` to groups with >= 1 published instance/volume and remap ``['dc']``."""
    if not raw_controls:
        return []
    acc_names: dict[int, list[str]] = defaultdict(list)
    acc_pos: dict[int, list[tuple[float, float, float]]] = defaultdict(list)
    acc_cnt: Counter = Counter()

    for insts in instance_lists:
        for inst in insts:
            dc_idx = inst.get("dc")
            if not isinstance(dc_idx, int) or dc_idx < 0 or dc_idx >= len(raw_controls):
                continue
            acc_cnt[dc_idx] += 1
            if inst.get("n"):
                acc_names[dc_idx].append(str(inst["n"]))
            ib = inst.get("b")
            if isinstance(ib, list) and len(ib) >= 3:
                acc_pos[dc_idx].append((-float(ib[0]), float(ib[1]), float(ib[2])))
            elif isinstance(inst.get("m"), list) and len(inst["m"]) >= 15:
                im = inst["m"]
                acc_pos[dc_idx].append((-float(im[12]), float(im[13]), float(im[14])))

    for vol in env_volumes or ():
        dc_idx = vol.get("dc")
        if not isinstance(dc_idx, int) or dc_idx < 0 or dc_idx >= len(raw_controls):
            continue
        acc_cnt[dc_idx] += 1
        if vol.get("name"):
            acc_names[dc_idx].append(str(vol["name"]))
        vc = (vol.get("shape") or {}).get("center")
        if isinstance(vc, list) and len(vc) >= 3:
            acc_pos[dc_idx].append((float(vc[0]), float(vc[1]), float(vc[2])))

    for lgt in lights or ():
        dc_idx = lgt.get("dc")
        if not isinstance(dc_idx, int) or dc_idx < 0 or dc_idx >= len(raw_controls):
            continue
        acc_cnt[dc_idx] += 1
        lp = lgt.get("p")
        if isinstance(lp, list) and len(lp) >= 3:
            acc_pos[dc_idx].append((-float(lp[0]), float(lp[1]), float(lp[2])))

    for pem in particles or ():
        dc_idx = pem.get("dc")
        if not isinstance(dc_idx, int) or dc_idx < 0 or dc_idx >= len(raw_controls):
            continue
        acc_cnt[dc_idx] += 1
        if pem.get("n"):
            acc_names[dc_idx].append(str(pem["n"]))
        um = pem.get("uMat")
        if isinstance(um, list) and len(um) >= 12:
            acc_pos[dc_idx].append((float(um[9]), float(um[10]), float(um[11])))

    remap: dict[int, int] = {}
    published_controls: list[dict[str, Any]] = []
    for old_idx, ctrl in enumerate(raw_controls):
        cnt = acc_cnt.get(old_idx, 0)
        if cnt <= 0:
            continue
        new_idx = len(published_controls)
        remap[old_idx] = new_idx
        pts = acc_pos.get(old_idx, [])
        pos = (
            [
                round(sum(p[0] for p in pts) / len(pts), 2),
                round(sum(p[1] for p in pts) / len(pts), 2),
                round(sum(p[2] for p in pts) / len(pts), 2),
            ]
            if pts
            else None
        )
        out_ctrl = dict(ctrl)
        out_ctrl["count"] = cnt
        if not ctrl.get("preserveLabel"):
            lbl = _clean_dyn_label(acc_names.get(old_idx, []))
            if lbl:
                out_ctrl["label"] = lbl
        else:
            out_ctrl.pop("preserveLabel", None)
        if pos is not None:
            out_ctrl["pos"] = pos
        published_controls.append(out_ctrl)

    # Wire mutual exclusion across multi-variant sky pyramid stage controls and overlapping mission-state variants
    pyramid_ids = [
        str(c["id"]) for c in published_controls
        if c.get("kind") == "script" and "pyramid" in str(c.get("label") or "").lower()
    ]
    if len(pyramid_ids) >= 2:
        for c in published_controls:
            cid = str(c["id"])
            if cid in pyramid_ids:
                prev_ex = list(c.get("exclusiveWith") or [])
                for oid in pyramid_ids:
                    if oid != cid and oid not in prev_ex:
                        prev_ex.append(oid)
                c["exclusiveWith"] = prev_ex

    # Group sibling mission:* controls at nearly identical positions (< 2m) testing mutually exclusive states of the same mission/quest
    def _single_mission_cond(ctrl: dict[str, Any]) -> dict[str, Any] | None:
        gates = ctrl.get("gates") or []
        if len(gates) == 1 and isinstance(gates[0], dict) and gates[0].get("loadWhen", True):
            conds = gates[0].get("conditions") or []
            if len(conds) == 1 and isinstance(conds[0], dict) and conds[0].get("same", True):
                return conds[0]
        conds_legacy = ctrl.get("conditions") or []
        if len(conds_legacy) == 1 and isinstance(conds_legacy[0], dict) and conds_legacy[0].get("equal", True):
            return conds_legacy[0]
        return None

    mission_ctrls = [c for c in published_controls if c.get("kind") == "mission" and isinstance(c.get("pos"), list)]
    for i_m, ca in enumerate(mission_ctrls):
        ca_cond = _single_mission_cond(ca)
        if not ca_cond:
            continue
        pa = ca["pos"]
        for cb in mission_ctrls[i_m + 1 :]:
            cb_cond = _single_mission_cond(cb)
            if not cb_cond:
                continue
            pb = cb["pos"]
            if math.hypot(pa[0] - pb[0], pa[1] - pb[1], pa[2] - pb[2]) > 2.0:
                continue
            same_subj = (
                bool(ca_cond.get("id"))
                and ca_cond.get("id") == cb_cond.get("id")
                and bool(ca_cond.get("isQuest")) == bool(cb_cond.get("isQuest"))
            )
            if same_subj and ca_cond.get("state") != cb_cond.get("state"):
                for src_c, dst_c in ((ca, cb), (cb, ca)):
                    ex_list = list(src_c.get("exclusiveWith") or [])
                    if dst_c["id"] not in ex_list:
                        ex_list.append(dst_c["id"])
                    src_c["exclusiveWith"] = ex_list

    for insts in instance_lists:
        for inst in insts:
            dc_idx = inst.get("dc")
            if dc_idx is not None:
                mapped = remap.get(dc_idx)
                if mapped is None:
                    inst.pop("dc", None)
                else:
                    inst["dc"] = mapped

    for vol in env_volumes or ():
        dc_idx = vol.get("dc")
        if dc_idx is not None:
            mapped = remap.get(dc_idx)
            if mapped is None:
                vol.pop("dc", None)
            else:
                vol["dc"] = mapped

    for lgt in lights or ():
        dc_idx = lgt.get("dc")
        if dc_idx is not None:
            mapped = remap.get(dc_idx)
            if mapped is None:
                lgt.pop("dc", None)
            else:
                lgt["dc"] = mapped

    for pem in particles or ():
        dc_idx = pem.get("dc")
        if dc_idx is not None:
            mapped = remap.get(dc_idx)
            if mapped is None:
                pem.pop("dc", None)
            else:
                pem["dc"] = mapped

    return published_controls


_DIJIANG_RECIPE_PATH = CONTRACTS_DIR / "map_dijiang_interior.json"
_DIJIANG_RECIPE_SCHEMA = "endfield.map-dijiang-interior-recipe.v2"


def _load_dijiang_recipe() -> dict[str, Any] | None:
    """Load the reviewed OMV Dijiang interior recipe (cabin mounts, light supplement, conveyors).

    Placement constants live in ``scripts/game_data/contracts/map_dijiang_interior.json``,
    whose ``evidenceBoundary`` separates direct table/spline reads from presentation
    choices. A missing file or different schema disables the Dijiang supplements.
    """
    try:
        doc = json.loads(_DIJIANG_RECIPE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != _DIJIANG_RECIPE_SCHEMA:
        return None
    return doc


def _conveyor_profiles(store: UnityObjectStore, recipe: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Only accept unique spline descriptions from the reviewed source container."""
    profiles = defaultdict(list)
    for row in store.iter_rows_by_source_file(recipe["sourceContainer"], "MonoBehaviour"):
        desc = (store.read_json("MonoBehaviour", row.name) or {}).get("desc")
        if isinstance(desc, dict) and desc.get("name") and desc.get("lodGroups"):
            profiles[desc["name"]].append(desc)
    return {name: rows[0] for name, rows in profiles.items() if len(rows) == 1}


def _conveyor_distribution(rail, profile):
    """Approximate steady occupancy assuming simulateSpeed is travel in metres/sec."""
    fallback = (rail["speed"], rail["count"], rail["scale"], rail["scale"], rail["yawDeg"], rail["yawDeg"])
    matrix = profile.get("objectToWorld") or {}
    if any(abs(matrix.get(field, math.inf) - rail[key]) > 0.01 for field, key in (("e03", "x"), ("e23", "z"))):
        return fallback
    speed = profile.get("simulateSpeed", 0)
    rate = profile.get("emissionRateOverTime", 0)
    size, angle = profile.get("startSize") or {}, profile.get("startRotationY") or {}

    def limits(field):
        high = field["m_ConstantMax"]
        return (field["m_ConstantMin"] if field["m_Mode"] == 3 else high, high)

    if not (speed > 0 and rate > 0 and profile.get("prewarm") and profile.get("emissionType") == 0
            and all(x.get("m_Mode") in (0, 3) and "m_ConstantMax" in x and "m_ConstantMin" in x
                    for x in (size, angle))):
        return fallback
    occupancy = abs(rail["yEnd"] - rail["yStart"]) * rate / speed
    if not 0 < occupancy <= 128:
        return fallback
    return speed, max(1, round(occupancy)), *limits(size), *limits(angle)


def _dijiang_cabin_mounts(layout: ExportLayout, level: str, recipe: dict[str, Any] | None) -> list[tuple[str, dict[str, Any], list[float]]]:
    """Return ``(cabin_name, cabinSpawnInfo, mount_matrix)`` for every mounted spaceship cabin.

    direct: ``LevelMountPoint/<level>.json`` CabinPos slots, ``SpaceshipCabinData`` spawn
    infos, ``SpaceshipEmptyRoomTable`` and ``SpaceshipBuildTypeTable`` room types.
    structuralOnly: the build-type to cabin mapping and the vertical seat (recipe
    ``corridorFloorY`` minus the cabin's first world waypoint y).
    """
    if not recipe:
        return []
    cfg = recipe.get("cabinMount") or {}
    lmp_path = layout.json_dir / "LevelMountPoint" / f"{level}.json"
    scd_path = layout.json_dir / "SpaceshipCabinData.json"
    if not lmp_path.is_file() or not scd_path.is_file():
        return []
    lmp_doc = json.loads(lmp_path.read_text(encoding="utf-8"))
    scd_doc = json.loads(scd_path.read_text(encoding="utf-8"))
    empty_rooms = json.loads((layout.table_dir / "SpaceshipEmptyRoomTable.json").read_text(encoding="utf-8"))
    build_types = json.loads((layout.table_dir / "SpaceshipBuildTypeTable.json").read_text(encoding="utf-8"))
    cabin_pos_map = (((lmp_doc.get("subRootByType") or {}).get("CabinPos") or {}).get("children")) or {}
    cabin_spawns = scd_doc.get("cabinSpawnInfos") or {}
    type_to_cabin = {int(k): str(v) for k, v in (cfg.get("buildTypeToCabin") or {}).items()}
    corridor_floor_y = float(cfg.get("corridorFloorY") or 0.0)
    fallback_wp_y = float(cfg.get("fallbackFirstWayPointY") or 0.0)
    mounts: list[tuple[str, dict[str, Any], list[float]]] = []
    for room_id, room_row in sorted(empty_rooms.items()):
        if not isinstance(room_row, dict) or room_id not in cabin_pos_map:
            continue
        bt_key = str(room_row.get("roomType") or "")
        tlist = (build_types.get(bt_key) or {}).get("typeList") or []
        if not tlist:
            continue
        cabin_name = type_to_cabin.get(int(tlist[0].get("type") or 0))
        if not cabin_name or cabin_name not in cabin_spawns:
            continue
        cinfo = cabin_spawns[cabin_name]
        mp = (cabin_pos_map[room_id] or {}).get("mountPoint") or {}
        mpos = mp.get("position") or {}
        mrot = mp.get("rotation") or {}
        wp0_y = float((((cinfo.get("worldWayPointData") or [{}])[0].get("position") or {}).get("y")) or fallback_wp_y)
        mount_mat = _unity_trs_matrix(
            float(mpos.get("x") or 0.0),
            corridor_floor_y - wp0_y,
            float(mpos.get("z") or 0.0),
            float(mrot.get("x") or 0.0),
            float(mrot.get("y") or 0.0),
            float(mrot.get("z") or 0.0),
            1.0, 1.0, 1.0,
        )
        mounts.append((cabin_name, cinfo, mount_mat))
    return mounts


def _cabin_crew_points(mounts):
    """World-space attraction points, independent of runtime staffing decisions."""
    rooms = []
    for cabin, info, matrix in mounts:
        points = []
        for point in info.get("npcAttractPointData") or ():
            pos, rot = point["position"], point["rotation"]
            xyz = [matrix[12+i] + sum(matrix[4*j+i] * pos[k] for j, k in enumerate("xyz")) for i in range(3)]
            yaw = math.atan2(matrix[8], matrix[10]) + 2 * math.atan2(rot["y"], rot["w"])
            points.append([round(v, 5) for v in (*xyz, yaw)])
        if points:
            rooms.append({"cabin": cabin, "points": points})
    return rooms


def _collect_level_lights_and_shadow_casters(
    layout: ExportLayout,
    resolver: _Resolver,
    catalog: StringPathCatalog,
    level: str,
    meshes: list[dict[str, Any]],
    mesh_index: dict[str, int],
    materials: list[dict[str, Any]],
    material_index: dict[str, int],
    dyn_ecs_ctrl: dict[int, int] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Decode deduplicated local lights and architectural 0x400 shadow-only blockers for ``level``."""
    sdir = layout.raw / "Streaming" / "PC" / level / "Streaming"
    base_lights: dict[int, ChunkLight] = {}
    state_lights: dict[int, tuple[ChunkLight, list[int]]] = {}
    shadow_entities: dict[int, EntityDraws] = {}

    if sdir.is_dir():
        for path in sorted(sdir.glob("InitChunkData_*.bytes")):
            m = CHUNK_RE.match(path.name)
            if not m:
                continue
            slot = int(m.group(3))
            try:
                data = decode_init_chunk(path.read_bytes())
            except Exception:
                continue
            try:
                chunk_lgts = read_chunk_lights(data)
            except Exception:
                chunk_lgts = []
            if slot == 0:
                for lgt in chunk_lgts:
                    base_lights.setdefault(lgt.id, lgt)
                # Collect architectural shadow-only blockers (e.g. Dijiang base01 roof plane, cave caps)
                try:
                    for ent in iter_entity_draws(data):
                        if ent.entity_id in shadow_entities or not ent.draws or ent.bounds is None:
                            continue
                        if not all(d.shadow_only for d in ent.draws):
                            continue
                        _cx, _cy, _cz, ex, ey, ez = ent.bounds
                        if max(ex, ey, ez) >= 8.0:
                            shadow_entities[ent.entity_id] = ent
                except Exception:
                    pass
            else:
                state_idx = slot - 1
                for lgt in chunk_lgts:
                    if lgt.id in base_lights:
                        continue
                    prev = state_lights.get(lgt.id)
                    if prev is None:
                        state_lights[lgt.id] = (lgt, [state_idx])
                    else:
                        prev[1].append(state_idx)

    dyn_lights: dict[int, tuple[ChunkLight, int | None]] = {}
    ddir = layout.raw / "DynamicStreaming" / "PC" / "Scene" / level
    if ddir.is_dir():
        for path in sorted(ddir.glob("fb_init_*.bytes")):
            try:
                data = decode_init_chunk(path.read_bytes())
                for lgt in read_chunk_lights(data):
                    if lgt.id in base_lights or lgt.id in state_lights:
                        continue
                    dc = (dyn_ecs_ctrl or {}).get(lgt.id)
                    dyn_lights.setdefault(lgt.id, (lgt, dc))
            except Exception:
                continue

    packed_lights: list[dict[str, Any]] = []
    for lid in sorted(base_lights):
        pk = pack_viewer_light(base_lights[lid])
        if pk is not None:
            packed_lights.append(pk)
    for lid in sorted(state_lights):
        if lid in base_lights:
            continue
        lgt, sts = state_lights[lid]
        pk = pack_viewer_light(lgt, states=sts)
        if pk is not None:
            packed_lights.append(pk)
    for lid in sorted(dyn_lights):
        if lid in base_lights or lid in state_lights:
            continue
        lgt, dc = dyn_lights[lid]
        pk = pack_viewer_light(lgt, dc=dc)
        if pk is not None:
            packed_lights.append(pk)

    # Supplement interior lighting for mounted OMV Dijiang modular cabins (which sit
    # outside base01_lv001's baked irradiance volume and corridor lights). Presentation-only
    # fill lights from the reviewed recipe; retail mounted-cabin lighting is unresolved.
    dijiang = _load_dijiang_recipe()
    light_cfg = (dijiang or {}).get("cabinLightSupplement") or {}
    light_specs = light_cfg.get("cabins") or {}
    next_cabin_lid = int(light_cfg.get("idBase") or 0)
    for cabin_name, _cinfo, m_mat in _dijiang_cabin_mounts(layout, level, dijiang):
        spec = light_specs.get(cabin_name)
        if not spec:
            continue
        rgb = [float(v) for v in spec.get("color") or []]
        for lx, ly, lz in spec.get("localPoints") or []:
            ux = m_mat[0] * lx + m_mat[4] * ly + m_mat[8] * lz + m_mat[12]
            uy = m_mat[1] * lx + m_mat[5] * ly + m_mat[9] * lz + m_mat[13]
            uz = m_mat[2] * lx + m_mat[6] * ly + m_mat[10] * lz + m_mat[14]
            next_cabin_lid += 1
            packed_lights.append({
                "id": next_cabin_lid,
                "k": int(light_cfg.get("kind") or 1),
                "p": [round(-ux, 3), round(uy, 3), round(uz, 3)],
                "d": [float(v) for v in light_cfg.get("direction") or [0.0, -1.0, 0.0]],
                "c": rgb,
                "r": float(light_cfg.get("range") or 0.0),
                "sr": float(light_cfg["softRadius"]),
                "sp": float(light_cfg["specular"]),
                "vs": float(light_cfg["volumetricScatter"]),
                "df": [float(v) for v in light_cfg.get("distanceFade") or []],
            })

    # Cap architectural shadow-only blockers to the 256 largest footprints so dense caves stay compact
    shadow_casters: list[dict[str, Any]] = []
    if shadow_entities:
        ranked = sorted(
            shadow_entities.values(),
            key=lambda e: max(e.bounds[3], e.bounds[4], e.bounds[5]) if e.bounds else 0.0,
            reverse=True,
        )[:256]
        new_meshes: set[str] = set()
        new_mats: set[str] = set()
        for ent in ranked:
            for d in ent.draws:
                if d.lod != 0:
                    continue
                mp = catalog.lookup(d.mesh_hash)
                matp = catalog.lookup(d.material_hash)
                if mp and matp:
                    new_meshes.add(mp)
                    new_mats.add(matp)
        scan_need = (
            {split_mesh_path(p)[0] for p in new_meshes if p not in mesh_index}
            | {p.casefold() for p in new_mats if p not in material_index}
        ) - set(key for _t, key in resolver.asset_rows)
        if scan_need:
            resolver.scan(scan_need)
        for mp in sorted(new_meshes):
            if mp not in mesh_index:
                mesh_index[mp] = len(meshes)
                meshes.append(resolver.mesh(mp))
        for matp in sorted(new_mats):
            if matp not in material_index:
                material_index[matp] = len(materials)
                materials.append(resolver.material(matp))
        for ent in ranked:
            s_draws = []
            for d in ent.draws:
                if d.lod != 0:
                    continue
                mp = catalog.lookup(d.mesh_hash)
                matp = catalog.lookup(d.material_hash)
                if not mp or not matp:
                    continue
                if "rel" not in meshes[mesh_index[mp]]:
                    continue
                upper, lower = _lod_row(d)
                s_draws.append([mesh_index[mp], d.submesh, material_index[matp], d.lod, upper, lower])
            if not s_draws or ent.bounds is None:
                continue
            cx, cy, cz, ex, ey, ez = ent.bounds
            shadow_casters.append({
                "id": ent.entity_id,
                "n": ent.name,
                "m": _mirror(ent.matrix),
                "d": s_draws,
                "b": [round(v, 3) for v in (-cx, cy, cz, ex, ey, ez)],
            })

    return packed_lights, shadow_casters


def _collect_dynamic_ecs_entities(
    layout: ExportLayout,
    level: str,
    stats: Counter,
    dyn_index: dict[str, Any] | None = None,
) -> tuple[dict[str, tuple[Path, int, int, list[EntityDraws]]], dict[int, int]]:
    """Decode paired ``DynamicStreaming/PC/Scene/<level>/fb_init_*`` + ``fb_streaming_*`` ECS draws."""
    ddir = layout.raw / "DynamicStreaming" / "PC" / "Scene" / level
    out: dict[str, tuple[Path, int, int, list[EntityDraws]]] = {}
    ctrl_by_eid: dict[int, int] = {}
    if not ddir.is_dir():
        return out, ctrl_by_eid
    ecs_ctrl = (dyn_index or {}).get("ecsGroupControl") or {}
    ecs_standin = (dyn_index or {}).get("ecsStandInGroups") or set()
    for f_idx, ipath in enumerate(sorted(ddir.glob("fb_init_*.bytes"))):
        spath = ddir / ipath.name.replace("fb_init_", "fb_streaming_", 1)
        if not spath.is_file():
            continue
        m_init = FB_INIT_RE.match(ipath.name)
        scene_idx = int(m_init.group(1)) if m_init else -1
        chunk_num = int(m_init.group(2)) if m_init else -1
        try:
            d_init = decode_init_chunk(ipath.read_bytes())
            d_stream = decode_init_chunk(spath.read_bytes())
            rows = list(iter_paired_entity_draws(d_init, d_stream))
        except (OSError, ValueError):
            continue
        for ent in rows:
            g_key = (scene_idx, chunk_num, ent.group)
            if g_key in ecs_standin:
                stats["dynamicEcsStandInSkipped"] += 1
                continue
            cx, cz = (ent.bounds[0], ent.bounds[2]) if ent.bounds is not None else (ent.matrix[12], ent.matrix[14])
            cell_x, cell_z = _cell(cx), _cell(cz)
            key = f"{cell_x}_{cell_z}"
            dyn_eid = (1 << 40) | ((f_idx & 0xFFFF) << 24) | (ent.entity_id & 0xFFFFFF)
            rebound = dc_replace(ent, entity_id=dyn_eid)
            c_idx = ecs_ctrl.get(g_key)
            if c_idx is not None:
                ctrl_by_eid[dyn_eid] = c_idx
            if key not in out:
                out[key] = (ipath, cell_x, cell_z, [])
            out[key][3].append(rebound)
            stats["dynamicEcsEntities"] += 1
    return out, ctrl_by_eid


def _meeting_models_in_scene(dyn_prefabs: dict) -> list[str]:
    return sorted({row["n"] for *_, rows in dyn_prefabs.values() for row in rows
                   if row["n"] in ("int_system_spaceship_credit_shop", "int_system_spaceship_visit_portal")})


def _collect_dynamic_prefab_instances(
    layout: ExportLayout,
    resolver: _Resolver,
    catalog: StringPathCatalog,
    level: str,
    meshes: list[dict[str, Any]],
    mesh_index: dict[str, int],
    materials: list[dict[str, Any]],
    material_index: dict[str, int],
    stats: Counter,
    dyn_index: dict[str, Any] | None = None,
) -> tuple[dict[str, tuple[Path, int, int, list[dict[str, Any]]]], list[dict[str, Any]]]:
    """Decode ``fb_main_*.bytes`` ``FBDynamicSceneModel`` (slot 7) and ``FBDynamicSceneEffect`` (slot 8) placements."""
    ddir = layout.raw / "DynamicStreaming" / "PC" / "Scene" / level
    out: dict[str, tuple[Path, int, int, list[dict[str, Any]]]] = {}
    particles_out: list[dict[str, Any]] = []
    if not ddir.is_dir():
        return out, particles_out
    obj_dir = layout.unity_type_dir("Mesh")
    mod_ctrl = (dyn_index or {}).get("modelControl") or {}
    mod_standin = (dyn_index or {}).get("modelStandIn") or set()
    eff_ctrl = (dyn_index or {}).get("effectControl") or {}
    eff_standin = (dyn_index or {}).get("effectStandIn") or set()

    # (mpath, c_idx, px, py, pz, rx, ry, rz, sx, sy, sz, prefab_path, is_effect, dis_val, mount_mat)
    prefab_records: list[tuple[Path, int | None, float, float, float, float, float, float, float, float, float, str, bool, float, tuple[float, ...] | None]] = []
    prefab_containers: set[str] = set()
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
            except ValueError:
                continue

            # 1) FBDynamicSceneModel (slot 7, stride 104)
            try:
                m_body, m_cnt, _ = dyn_bounded_vector(raw, tbl, DYN_MODEL_GRID_FIELD, DYN_MODEL_STRIDE)
            except ValueError:
                m_body, m_cnt = 0, 0
            for r_idx in range(m_cnt):
                m_key = (mpath.name, grid_id, r_idx)
                if m_key in mod_standin:
                    stats["dynamicPrefabStandInSkipped"] += 1
                    continue
                c_idx = mod_ctrl.get(m_key)
                off = m_body + r_idx * DYN_MODEL_STRIDE
                px, py, pz, rx, ry, rz, sx, sy, sz = struct.unpack_from("<9f", raw, off + 16)
                path_hash = struct.unpack_from("<Q", raw, off + 64)[0]
                prefab_path = catalog.lookup(path_hash)
                if not prefab_path:
                    continue
                p_low = prefab_path.lower()
                if "_envvolume" in p_low or p_low.endswith("decal.prefab"):
                    continue
                prefab_containers.add(prefab_path.casefold())
                prefab_records.append((mpath, c_idx, px, py, pz, rx, ry, rz, sx, sy, sz, prefab_path, False, 0.0, None))

            # 2) FBDynamicSceneEffect (slot 8, stride 144)
            try:
                e_body, e_cnt, _ = dyn_bounded_vector(raw, tbl, DYN_EFFECT_GRID_FIELD, DYN_EFFECT_STRIDE)
            except ValueError:
                e_body, e_cnt = 0, 0
            for r_idx in range(e_cnt):
                e_key = (mpath.name, grid_id, r_idx)
                if e_key in eff_standin:
                    stats["dynamicEffectStandInSkipped"] += 1
                    continue
                c_idx = eff_ctrl.get(e_key)
                off = e_body + r_idx * DYN_EFFECT_STRIDE
                dis_val = struct.unpack_from("<f", raw, off + 8)[0]
                px, py, pz, rx, ry, rz, sx, sy, sz = struct.unpack_from("<9f", raw, off + 12)
                path_hash = struct.unpack_from("<Q", raw, off + 48)[0]
                prefab_path = catalog.lookup(path_hash)
                if not prefab_path:
                    continue
                p_low = prefab_path.lower()
                if "_envvolume" in p_low or p_low.endswith("decal.prefab"):
                    continue
                prefab_containers.add(prefab_path.casefold())
                prefab_records.append((mpath, c_idx, px, py, pz, rx, ry, rz, sx, sy, sz, prefab_path, True, dis_val, None))

    # Mount OMV Dijiang modular cabins (ManufacturingStation, GrowCabin) from Extra/SpaceshipCabins
    # at the exact authored `LevelMountPoint/<level>.json` `CabinPos` slots.
    dijiang = _load_dijiang_recipe()
    mounts = _dijiang_cabin_mounts(layout, level, dijiang)
    consoles = []
    if mounts:
        models = json.loads((layout.json_dir / "GameplayConfig/ModelTable.json").read_bytes())["data"]
        console = (models.get("int_room_console") or {}).get("path")
    for _cabin_name, cinfo, mount_mat in mounts:
        # InteractiveData int_system_cabin_console references int_room_console.
        # This fixture is spawned separately from the streamed room shell.
        spawn = cinfo.get("mainInteractiveSpawnInfo") or {}
        if console and spawn.get("interactiveTemplateId") == "int_system_cabin_console":
            trs = [spawn[field][k] for field in ("spawnPosition", "spawnRotation") for k in "xyz"]
            consoles.append(col_mat4_mul(mount_mat, _unity_trs_matrix(*trs, 1, 1, 1)))
            prefab_containers.add(console.casefold())
            prefab_records.append((layout.json_dir / "SpaceshipCabinData.json", None, *trs,
                                   1.0, 1.0, 1.0, console, False, 0.0, mount_mat))
        dyn_uid = str(cinfo.get("dynamicSceneUniqueId") or "").strip()
        if not dyn_uid:
            continue
        cdir = layout.raw / "DynamicStreaming" / "PC" / "Extra" / Path(dyn_uid)
        if not cdir.is_dir():
            continue
        for mpath in sorted(cdir.glob("fb_main_*.bytes")):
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
                except ValueError:
                    continue
                try:
                    m_body, m_cnt, _ = dyn_bounded_vector(raw, tbl, DYN_MODEL_GRID_FIELD, DYN_MODEL_STRIDE)
                except ValueError:
                    m_body, m_cnt = 0, 0
                for r_idx in range(m_cnt):
                    off = m_body + r_idx * DYN_MODEL_STRIDE
                    px, py, pz, rx, ry, rz, sx, sy, sz = struct.unpack_from("<9f", raw, off + 16)
                    path_hash = struct.unpack_from("<Q", raw, off + 64)[0]
                    prefab_path = catalog.lookup(path_hash)
                    if not prefab_path:
                        continue
                    p_low = prefab_path.lower()
                    if "_envvolume" in p_low or p_low.endswith("decal.prefab"):
                        continue
                    prefab_containers.add(prefab_path.casefold())
                    prefab_records.append((mpath, None, px, py, pz, rx, ry, rz, sx, sy, sz, prefab_path, False, 0.0, mount_mat))
                try:
                    e_body, e_cnt, _ = dyn_bounded_vector(raw, tbl, DYN_EFFECT_GRID_FIELD, DYN_EFFECT_STRIDE)
                except ValueError:
                    e_body, e_cnt = 0, 0
                for r_idx in range(e_cnt):
                    off = e_body + r_idx * DYN_EFFECT_STRIDE
                    dis_val = struct.unpack_from("<f", raw, off + 8)[0]
                    px, py, pz, rx, ry, rz, sx, sy, sz = struct.unpack_from("<9f", raw, off + 12)
                    path_hash = struct.unpack_from("<Q", raw, off + 48)[0]
                    prefab_path = catalog.lookup(path_hash)
                    if not prefab_path:
                        continue
                    p_low = prefab_path.lower()
                    if "_envvolume" in p_low or p_low.endswith("decal.prefab"):
                        continue
                    prefab_containers.add(prefab_path.casefold())
                    prefab_records.append((mpath, None, px, py, pz, rx, ry, rz, sx, sy, sz, prefab_path, True, dis_val, mount_mat))

    cache = OUT_DIR / "_build" / "dyn_prefab_hierarchies.json"
    if level == "base01_lv001":
        planes = {"s_fx_gonggaoban_801.fbx##plane001": clue_plane,
                  "s_fx_gonggaoban.fbx##plane001": monitor_plane}
        for path, idx in mesh_index.items():
            resolve_plane = planes.get(path.rsplit("/", 1)[-1])
            if resolve_plane and "rel" not in meshes[idx]:
                plane = resolve_plane(layout, cache, resolver, path, {m.get("name") for m in materials})
                if plane:
                    meshes[idx] = plane
        attached = ship_effects(layout, cache, consoles, _unity_trs_matrix)
        attached.extend(meeting_models(layout, _unity_trs_matrix))
        for path, transform in attached:
            prefab_containers.add(path.casefold())
            prefab_records.append((layout.json_dir / "Interactive/ModelViewStateControllerData",
                                   None, 0, 0, 0, 0, 0, 0, 1, 1, 1, path, True, 0.0, transform))
    if prefab_containers:
        resolver.scan(prefab_containers - set(key for _type, key in resolver.asset_rows))
    effects = {path.casefold() for *_, path, effect, _distance, _mount in prefab_records if effect}
    machines = {path for path in prefab_containers if Path(path).stem == "spaceshipmanufacturemachinepostmodel"}
    prefab_bundles = resolve_dynamic_prefab_bundles(
        layout,
        prefab_containers,
        cache,
        ordered_effects=effects,
        require_ancestors=machines,
        # This ambient effect uses the saved hierarchy. Interactive prefabs
        # can instead have their branches switched by a ModelView controller.
        require_saved_activity={path for path in effects
                                if Path(path).stem == "p_fxmap_base01_lv001_planetcorrode_01"},
    )
    sign_speed = portal_spin(resolver.store) if level == "base01_lv001" else None
    satellite_speed = satellite_spin(resolver.store) if level == "base01_lv001" else None
    billboards = camera_billboards(resolver.store, [
        node for path in effects for node in prefab_bundles.get(path, {}).get("nodes", ())
    ]) if level == "base01_lv001" else {}
    sibling_dir_mats: dict[str, list[dict[str, Any]]] = {}
    for pk_s, pv_s in prefab_bundles.items():
        pdir_s = pk_s.rsplit("/", 1)[0] if "/" in pk_s else ""
        if not pdir_s or pdir_s in sibling_dir_mats:
            continue
        for nd_s in pv_s.get("nodes") or ():
            ms_s = nd_s.get("materials") or []
            if ms_s:
                sibling_dir_mats[pdir_s] = ms_s
                break

    dyn_seq = 0
    bad_mesh_toks = (
        "cube", "sphere", "capsule", "cylinder", "quad", "plane",
        "_col", "_collider", "shadow", "_proxy", "_ucx", "_ubx", "_usp", "_bound", "_decal", "_vfx",
    )
    bad_collider_toks = (
        "_col", "_collider", "shadowproxy", "_proxy", "_ucx", "_ubx", "_usp", "_bound", "_decal",
        "airwall", "navmesh", "occlusion",
    )
    lod_strip_re = re.compile(r"^(.*)_lod([0-4])$", re.IGNORECASE)

    def _emit_prefab_inst(
        mpath_in: Path,
        c_idx_in: int | None,
        inst_name: str,
        u_world_mat: list[float] | tuple[float, ...],
        aabb_in: tuple[float, float, float, float, float, float],
        draws_in: list[list[Any]],
        is_horizon: bool = False,
        sorting_order: int = 0,
        billboard: list[float] | None = None,
        machine_state: str | None = None,
        spin_z: float | None = None,
        vertical_rail: tuple[float, float, float] | None = None,
    ) -> None:
        nonlocal dyn_seq
        matrix = _mirror(tuple(u_world_mat))
        ox0, ox1, oy0, oy1, oz0, oz1 = aabb_in
        w_lo = [float("inf")] * 3
        w_hi = [float("-inf")] * 3
        for vx in (ox0, ox1):
            for vy in (oy0, oy1):
                for vz in (oz0, oz1):
                    wx = matrix[0] * vx + matrix[4] * vy + matrix[8] * vz + matrix[12]
                    wy = matrix[1] * vx + matrix[5] * vy + matrix[9] * vz + matrix[13]
                    wz = matrix[2] * vx + matrix[6] * vy + matrix[10] * vz + matrix[14]
                    if wx < w_lo[0]: w_lo[0] = wx
                    if wx > w_hi[0]: w_hi[0] = wx
                    if wy < w_lo[1]: w_lo[1] = wy
                    if wy > w_hi[1]: w_hi[1] = wy
                    if wz < w_lo[2]: w_lo[2] = wz
                    if wz > w_hi[2]: w_hi[2] = wz
        ex = max(0.1, (w_hi[0] - w_lo[0]) * 0.5)
        ey = max(0.1, (w_hi[1] - w_lo[1]) * 0.5)
        ez = max(0.1, (w_hi[2] - w_lo[2]) * 0.5)
        cx_w = (w_lo[0] + w_hi[0]) * 0.5
        cy_w = (w_lo[1] + w_hi[1]) * 0.5
        cz_w = (w_lo[2] + w_hi[2]) * 0.5
        if vertical_rail:
            # Chunk, group and instance culling all use this box. Cover the
            # full swept mesh while keeping the initial phase in the transform.
            start, end, speed = vertical_rail
            if start == end or speed <= 0:
                raise ValueError(f"invalid conveyor rail for {inst_name}")
            cy_w += (start + end) * 0.5 - matrix[13]
            ey += abs(end - start) * 0.5
        b_arr = [round(cx_w, 3), round(cy_w, 3), round(cz_w, 3), round(ex, 3), round(ey, 3), round(ez, 3)]
        dyn_seq += 1
        inst_row: dict[str, Any] = {
            "id": (1 << 42) | dyn_seq,
            "n": inst_name,
            "m": matrix,
            "d": draws_in,
            "b": b_arr,
        }
        if satellite_speed and inst_name.lower() == "p_anm_com_satellite+1_001_01":
            # The prefab has a single mesh aligned with Root. Expand the XY
            # bounds for all angles, retaining the offset along the shaft.
            radius = math.hypot(max(abs(ox0), abs(ox1)), max(abs(oy0), abs(oy1)))
            inst_row["b"] = [matrix[12+i] + matrix[8+i] * (oz0+oz1)/2 for i in range(3)] + [
                radius * math.hypot(matrix[i], matrix[4+i]) + abs(matrix[8+i]) * (oz1-oz0)/2
                for i in range(3)]
            for mesh_idx, *_ in draws_in:
                meshes[mesh_idx]["rigidSpinZ"] = satellite_speed
        if spin_z:
            inst_row["spinZ"] = spin_z
            # Both partial arcs sweep the whole circumference about local Z.
            radius = math.hypot(abs(cx_w - matrix[12]) + ex, abs(cz_w - matrix[14]) + ez)
            inst_row["b"] = [matrix[12], cy_w, matrix[14], radius, ey, radius]
        if machine_state:
            inst_row["machineState"] = machine_state
        if billboard is not None:
            inst_row["cameraBillboard"] = billboard
        if sorting_order:
            inst_row["sortingOrder"] = sorting_order
        if c_idx_in is not None:
            inst_row["dc"] = c_idx_in
        if vertical_rail:
            inst_row["verticalRail"] = list(vertical_rail)
        if is_horizon or max(ex, ey, ez) >= 65.0:
            key = "global"
            cell_x, cell_z = None, None
        else:
            cell_x, cell_z = _cell(-cx_w), _cell(cz_w)
            key = f"{cell_x}_{cell_z}"
        if key not in out:
            out[key] = (mpath_in, cell_x, cell_z, [])  # type: ignore[assignment]
        out[key][3].append(inst_row)
        stats["dynamicPrefabInstances"] += 1

    def _mul_m4(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
        res = [0.0] * 16
        for col in range(4):
            b0, b1, b2, b3 = b[col * 4], b[col * 4 + 1], b[col * 4 + 2], b[col * 4 + 3]
            res[col * 4] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3
            res[col * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3
            res[col * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3
            res[col * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3
        return tuple(res)

    for mpath, c_idx, px, py, pz, rx, ry, rz, sx, sy, sz, prefab_path, is_effect, dis_val, mount_mat in prefab_records:
        p_case = prefab_path.casefold()
        p_low = prefab_path.lower()
        u_root = _unity_trs_matrix(px, py, pz, rx, ry, rz, sx, sy, sz)
        if mount_mat is not None:
            u_root = _mul_m4(mount_mat, u_root)
        bundle_info = prefab_bundles.get(p_case) or {}
        hier_nodes = bundle_info.get("nodes") or []
        ps_nodes = bundle_info.get("particles") or []

        # Emit ParticleSystem emitters from this prefab placement
        for ps_node in ps_nodes:
            mat_refs = ps_node.get("materials") or []
            if not mat_refs:
                continue
            m_ref0 = mat_refs[0]
            ref_pid = int(m_ref0.get("pid") or 0)
            ref_name = str(m_ref0.get("name") or "")
            m_doc = resolver.material_by_pid_or_name(ref_pid, ref_name)
            if not m_doc:
                continue
            fam = str(m_doc.get("family") or "")
            if (
                m_doc.get("tier") == "unresolved"
                or m_doc.get("look") == "hidden"
                or fam in {"decal", "water", "waterProxy", "waterDecal"}
            ):
                continue
            m_idx_key = str(m_doc.get("path") or ref_name or f"pid:{ref_pid}")
            if m_idx_key not in material_index:
                material_index[m_idx_key] = len(materials)
                materials.append(m_doc)
            mat_i = material_index[m_idx_key]

            rmode = int(ps_node.get("rm") or 0)
            mesh_ids: list[int] = []
            mesh_extents: list[list[float]] = []
            if rmode == 4:
                for m_ref_p in ps_node.get("meshes") or []:
                    mpid_p = int(m_ref_p.get("pid") or 0)
                    mname_p = str(m_ref_p.get("name") or "")
                    mfiles_p = resolver.mesh_by_pid.get(_pid_hex(mpid_p), []) if mpid_p else []
                    if not mfiles_p and mname_p:
                        mfiles_p = resolver.mesh_by_name.get(mname_p.casefold(), [])
                    if not mfiles_p:
                        continue
                    mfile_p = mfiles_p[0]
                    aabb_p, sub_cnt_p = _inspect_obj_aabb_and_submeshes(obj_dir / mfile_p)
                    if aabb_p is None or sub_cnt_p <= 0:
                        continue
                    m_key_p = f"{prefab_path}##{Path(mfile_p).stem}"
                    if m_key_p not in mesh_index:
                        mesh_index[m_key_p] = len(meshes)
                        meshes.append({"rel": f"Unity/Mesh/{mfile_p}", "tier": "direct" if mpid_p else "conditional", "path": m_key_p})
                    mesh_ids.append(mesh_index[m_key_p])
                    bx = max(abs(aabb_p[0]), abs(aabb_p[1])) * 2.0
                    by = max(abs(aabb_p[2]), abs(aabb_p[3])) * 2.0
                    bz = max(abs(aabb_p[4]), abs(aabb_p[5])) * 2.0
                    mesh_extents.append([round(bx, 4), round(by, 4), round(bz, 4)])
                if not mesh_ids:
                    continue

            u_full = col_mat4_mul(u_root, ps_node["localMatrix"])
            lsx = math.hypot(u_full[0], u_full[1], u_full[2]) or 1.0
            lsy = math.hypot(u_full[4], u_full[5], u_full[6]) or 1.0
            lsz = math.hypot(u_full[8], u_full[9], u_full[10]) or 1.0
            r0 = (u_full[0] / lsx, u_full[1] / lsx, u_full[2] / lsx)
            r1 = (u_full[4] / lsy, u_full[5] / lsy, u_full[6] / lsy)
            r2 = (u_full[8] / lsz, u_full[9] / lsz, u_full[10] / lsz)
            tx_u, ty_u, tz_u = u_full[12], u_full[13], u_full[14]

            scaling_mode = int(ps_node.get("scaling") or 0)
            loc_s = ps_node.get("localScale") or [1.0, 1.0, 1.0]
            if scaling_mode == 1:
                es = [round(float(loc_s[0]), 5), round(float(loc_s[1]), 5), round(float(loc_s[2]), 5)]
                u_sim = [
                    r0[0] * es[0], r0[1] * es[0], r0[2] * es[0],
                    r1[0] * es[1], r1[1] * es[1], r1[2] * es[1],
                    r2[0] * es[2], r2[1] * es[2], r2[2] * es[2],
                    tx_u, ty_u, tz_u,
                ]
                ss_mul = [1.0, 1.0, 1.0]
            elif scaling_mode == 2:
                es = [1.0, 1.0, 1.0]
                u_sim = [
                    r0[0], r0[1], r0[2],
                    r1[0], r1[1], r1[2],
                    r2[0], r2[1], r2[2],
                    tx_u, ty_u, tz_u,
                ]
                ss_mul = [round(lsx, 5), round(lsy, 5), round(lsz, 5)]
            else:
                es = [round(lsx, 5), round(lsy, 5), round(lsz, 5)]
                u_sim = [
                    u_full[0], u_full[1], u_full[2],
                    u_full[4], u_full[5], u_full[6],
                    u_full[8], u_full[9], u_full[10],
                    tx_u, ty_u, tz_u,
                ]
                ss_mul = [1.0, 1.0, 1.0]

            em_row: dict[str, Any] = {
                "n": f"{Path(prefab_path).stem}:{ps_node.get('name', 'ps')}",
                "uMat": [round(v, 5) for v in u_sim],
                "uRot": [round(v, 5) for v in (*r0, *r1, *r2)],
                "es": es,
                "mat": mat_i,
                "rm": rmode,
                "align": ps_node["align"],
                "lenScale": ps_node["lenScale"],
                "velScale": ps_node["velScale"],
                "freeStretch": ps_node["freeStretch"],
                "pivot": ps_node["pivot"],
                "minSz": ps_node["minSz"],
                "maxSz": ps_node["maxSz"],
                "loop": ps_node["loop"],
                "ring": ps_node["ring"],
                "dur": ps_node["dur"],
                "maxP": ps_node["maxP"],
                "rate": ps_node["rate"],
                "bursts": ps_node["bursts"],
                "life": ps_node["life"],
                "speed": ps_node["speed"],
                "size3D": ps_node["size3D"],
                "size": ps_node["size"],
                "rot3D": ps_node["rot3D"],
                "rot": ps_node["rot"],
                "grav": ps_node["grav"],
                "startColor": ps_node["startColor"],
                "shape": ps_node["shape"],
            }
            if ss_mul != [1.0, 1.0, 1.0]:
                em_row["ss"] = ss_mul
            if is_effect:
                em_row["fx"] = 1
                if ps_node.get("sortingOrder"):
                    em_row["sortingOrder"] = ps_node["sortingOrder"]
            if dis_val > 1.0 and math.isfinite(dis_val):
                em_row["dis"] = round(dis_val, 2)
            if c_idx is not None:
                em_row["dc"] = c_idx
            if mesh_ids:
                em_row["meshes"] = mesh_ids
                em_row["meshSizes"] = mesh_extents
            for opt_k in ("simulationSpeed", "frameOL", "velOL", "colOL", "sizeOL", "sizeOL3D", "rotOL", "uvSheet", "custom1"):
                if opt_k in ps_node:
                    em_row[opt_k] = ps_node[opt_k]
            particles_out.append(em_row)
            stats["dynamicParticleEmitters"] += 1

        # 0. Exact serialized GameObject/Transform/MeshRenderer/LODGroup hierarchy when available
        if hier_nodes:
            grouped_nodes: dict[tuple[tuple[float, ...], str, str | None], list[dict[str, Any]]] = defaultdict(list)
            for hnode in hier_nodes:
                mname_raw = str(hnode.get("meshName") or "")
                lm = lod_strip_re.match(mname_raw)
                bstem = lm.group(1).lower() if lm else mname_raw.lower()
                lmat_t = tuple(round(float(v), 4) for v in (hnode.get("localMatrix") or ()))
                # Effect cards can intentionally share geometry and placement
                # with different materials. Only pair actual LOD suffixes.
                group = f"{bstem}#{len(grouped_nodes)}" if is_effect and not lm else bstem
                # Preserve the two mutually exclusive prefab branches even
                # where they share geometry. The machine itself is common.
                state = None
                if p_case in machines:
                    state = next((name for name in hnode.get("ancestors", ())
                                  if name in ("VFX_Working", "VFX_Shutdown")), None)
                grouped_nodes[(lmat_t, group, state)].append(hnode)

            emitted_any = False
            for (_lmat_key, bstem, machine_state), gnodes in grouped_nodes.items():
                if any(tok in bstem for tok in bad_collider_toks):
                    continue
                gnodes.sort(key=lambda n: int(n.get("lod") or 0))
                draws_h: list[list[Any]] = []
                first_aabb: tuple[float, float, float, float, float, float] | None = None
                is_horizon = "farmod_" in bstem or "hugedistant" in bstem or "skypyramid" in bstem or "pyramid" in p_low
                for pos_i, hnode in enumerate(gnodes):
                    mpid = int(hnode.get("meshPid") or 0)
                    mname_h = str(hnode.get("meshName") or "")
                    mfiles = resolver.mesh_by_pid.get(_pid_hex(mpid), []) if mpid else []
                    if not mfiles and mname_h:
                        mfiles = resolver.mesh_by_name.get(mname_h.casefold(), [])
                    if not mfiles:
                        continue
                    mfile = mfiles[0]
                    aabb_h, sub_cnt = _inspect_obj_aabb_and_submeshes(obj_dir / mfile)
                    if aabb_h is None or sub_cnt <= 0:
                        continue
                    sub_mats: list[int] = []
                    any_vfx_look = False
                    for m_ref in hnode.get("materials") or []:
                        ref_pid = int(m_ref.get("pid") or 0)
                        ref_name = str(m_ref.get("name") or "")
                        m_doc = resolver.material_by_pid_or_name(ref_pid, ref_name)
                        if not m_doc:
                            continue
                        fam = str(m_doc.get("family") or "")
                        if (
                            m_doc.get("tier") == "unresolved"
                            or m_doc.get("look") == "hidden"
                            or fam in {"decal", "water", "waterProxy", "waterDecal"}
                        ):
                            continue
                        if m_doc.get("look") == "vfx" or fam.startswith("vfx"):
                            any_vfx_look = True
                        m_idx_key = str(m_doc.get("path") or ref_name or f"pid:{ref_pid}")
                        if m_idx_key not in material_index:
                            material_index[m_idx_key] = len(materials)
                            materials.append(m_doc)
                        sub_mats.append(material_index[m_idx_key])
                    if not sub_mats:
                        continue
                    if not any_vfx_look and any(tok in bstem for tok in bad_mesh_toks):
                        continue
                    if first_aabb is None:
                        first_aabb = aabb_h
                    m_key = f"{prefab_path}##{Path(mfile).stem}"
                    if m_key not in mesh_index:
                        mesh_index[m_key] = len(meshes)
                        meshes.append({"rel": f"Unity/Mesh/{mfile}", "tier": "direct" if mpid else "conditional", "path": m_key})
                    m_idx = mesh_index[m_key]
                    lod_i = int(hnode.get("lod") or 0)
                    upper = -1.0 if pos_i == 0 else float(hnode.get("upper") or 0.02)
                    lower = 0.000001 if pos_i == len(gnodes) - 1 else float(hnode.get("lower") or 0.0001)
                    for sub_i in range(sub_cnt):
                        mat_i = sub_mats[min(sub_i, len(sub_mats) - 1)]
                        draws_h.append([m_idx, sub_i, mat_i, lod_i, upper, lower])
                        stats["drawsPublished"] += 1
                        stats["dynamicPrefabDraws"] += 1
                if draws_h and first_aabb is not None:
                    u_world = col_mat4_mul(u_root, gnodes[0]["localMatrix"])
                    # The nested band shares the parent's pivot and local axis.
                    band = (sign_speed and p_case.endswith("/int_system_spaceship_visit_portal.prefab")
                            and gnodes[0].get("name") in ("huan_01", "huan_02"))
                    _emit_prefab_inst(
                        mpath,
                        c_idx,
                        Path(prefab_path).stem,
                        u_world,
                        first_aabb,
                        draws_h,
                        is_horizon=is_horizon,
                        sorting_order=int(gnodes[0].get("sortingOrder") or 0) if is_effect or machine_state else 0,
                        machine_state=machine_state,
                        spin_z=sign_speed if band else None,
                        billboard=billboards.get((gnodes[0].get("sourceFile"), gnodes[0].get("gameObject"))),
                    )
                    emitted_any = True
            if emitted_any or ps_nodes:
                continue

        if is_effect or "/effects/" in p_low or "fxmap_" in p_low or "decal" in p_low:
            continue

        stem = Path(prefab_path).stem.lower()
        if stem.endswith("_postmodel"):
            stem = stem[:-10]
        core = re.sub(r"^p_(?:igroup_|iprop_|anm_|build_|prop_)?", "", stem)
        chosen_art_stem = ""
        lod_files: dict[int, str] = {}
        # 1. Direct container Mesh lookup in asset maps (when prefab bundles a single art stem)
        cont_meshes = resolver.asset_rows.get(("Mesh", p_case), {})
        if cont_meshes:
            by_base: dict[str, dict[int, str]] = defaultdict(dict)
            for mname, pids in cont_meshes.items():
                if any(tok in mname for tok in bad_mesh_toks):
                    continue
                files = sorted({f for pid in pids for f in resolver.mesh_by_pid.get(_pid_hex(pid), ())})
                if len(files) != 1:
                    continue
                lm = re.match(r"^(.*)_lod([0-3])$", mname, re.IGNORECASE)
                bstem = lm.group(1).lower() if lm else mname.lower()
                lod_n = int(lm.group(2)) if lm else 0
                by_base[bstem].setdefault(lod_n, files[0])
            if len(by_base) == 1:
                chosen_art_stem, lod_files = next(iter(by_base.items()))

        # 2. Stem convention lookup (`s_build_<core>`, `s_iprop_<core>`, ...)
        if not lod_files:
            cand_arts = [
                f"s_build_{core}",
                f"s_iprop_{core}",
                f"s_anm_{core}",
                f"s_prop_{core}",
                f"s_{core}",
                f"a_{core}",
            ]
            if core.startswith("mod_map01_"):
                cand_arts.append(f"s_module_{core[10:]}")
            for cand_art in cand_arts:
                found: dict[int, str] = {}
                for lod in range(4):
                    cands = resolver.mesh_by_name.get(f"{cand_art}_lod{lod}", [])
                    if not cands and lod == 0:
                        cands = resolver.mesh_by_name.get(cand_art, [])
                    if len(cands) == 1:
                        found[lod] = cands[0]
                if found:
                    chosen_art_stem = cand_art
                    lod_files = found
                    break
        if not lod_files:
            continue

        avail_lods = sorted(lod_files.keys())
        first_obj = obj_dir / lod_files[avail_lods[0]]
        aabb_obj, lod0_sub_cnt = _inspect_obj_aabb_and_submeshes(first_obj)
        if aabb_obj is None or lod0_sub_cnt <= 0:
            continue

        # Resolve per-submesh Material (`M_<art_core>` and `_02` for multi-submesh monuments, plus container mats)
        art_core = chosen_art_stem[2:] if chosen_art_stem.startswith(("s_", "a_")) else core
        cont_mat_names = sorted(
            mname for mname in resolver.asset_rows.get(("Material", p_case), {})
            if not any(tok in mname for tok in ("_vfx", "_decal", "_shadow", "_outline", "_gpu_"))
        )
        sub_mat_ids: list[int] = []
        for sub_i in range(lod0_sub_cnt):
            mat_candidates: list[str] = []
            if sub_i > 0 and re.search(r"_01$", art_core):
                mat_candidates.append(f"M_{art_core[:-3]}_{sub_i + 1:02d}")
            if sub_i < len(cont_mat_names):
                mat_candidates.append(cont_mat_names[sub_i])
            mat_candidates.extend([
                f"M_{art_core}",
                f"M_prop_{core}",
                f"M_iprop_{core}",
                f"M_build_{core}",
            ])
            mat_candidates.extend(cont_mat_names)
            resolved_m_idx: int | None = None
            for mc in mat_candidates:
                m_key = mc
                if m_key in material_index:
                    existing_m = materials[material_index[m_key]]
                    if existing_m.get("tier") != "unresolved" and existing_m.get("look") != "hidden":
                        resolved_m_idx = material_index[m_key]
                        break
                    continue
                m_doc = resolver.material(mc)
                fam = str(m_doc.get("family") or "")
                if (
                    m_doc.get("tier") != "unresolved"
                    and m_doc.get("look") != "hidden"
                    and not fam.startswith("vfx")
                    and fam != "decal"
                ):
                    resolved_m_idx = len(materials)
                    material_index[m_key] = resolved_m_idx
                    materials.append(m_doc)
                    break
            if resolved_m_idx is None:
                sib_refs = sibling_dir_mats.get(p_case.rsplit("/", 1)[0] if "/" in p_case else "")
                if sib_refs:
                    s_ref = sib_refs[min(sub_i, len(sib_refs) - 1)]
                    s_pid = int(s_ref.get("pid") or 0)
                    s_name = str(s_ref.get("name") or "")
                    m_doc = resolver.material_by_pid_or_name(s_pid, s_name)
                    if m_doc:
                        fam = str(m_doc.get("family") or "")
                        if (
                            m_doc.get("tier") != "unresolved"
                            and m_doc.get("look") != "hidden"
                            and not fam.startswith("vfx")
                            and fam != "decal"
                        ):
                            m_idx_key = str(m_doc.get("path") or s_name or f"pid:{s_pid}")
                            if m_idx_key not in material_index:
                                material_index[m_idx_key] = len(materials)
                                materials.append(m_doc)
                            resolved_m_idx = material_index[m_idx_key]
            if resolved_m_idx is not None:
                sub_mat_ids.append(resolved_m_idx)
        if not sub_mat_ids:
            continue

        draws: list[list[Any]] = []
        for pos_i, lod in enumerate(avail_lods):
            mfile = lod_files[lod]
            _, sub_cnt = _inspect_obj_aabb_and_submeshes(obj_dir / mfile)
            if sub_cnt <= 0:
                continue
            m_key = f"{prefab_path}##{Path(mfile).stem}"
            if m_key not in mesh_index:
                mesh_index[m_key] = len(meshes)
                meshes.append({"rel": f"Unity/Mesh/{mfile}", "tier": "conditional", "path": m_key})
            m_idx = mesh_index[m_key]
            upper = -1.0 if pos_i == 0 else DYN_PREFAB_LOD_BANDS.get(lod, (0.02, 0.0001))[0]
            if pos_i == len(avail_lods) - 1:
                lower = 0.00001
            else:
                next_lod = avail_lods[pos_i + 1]
                lower = DYN_PREFAB_LOD_BANDS.get(next_lod, (0.004, 0.0001))[0]
            for sub_i in range(sub_cnt):
                mat_i = sub_mat_ids[min(sub_i, len(sub_mat_ids) - 1)]
                draws.append([m_idx, sub_i, mat_i, lod, upper, lower])
                stats["drawsPublished"] += 1
                stats["dynamicPrefabDraws"] += 1
        if not draws:
            continue

        _emit_prefab_inst(mpath, c_idx, Path(prefab_path).stem, u_root, aabb_obj, draws)

    # Mount OMV Dijiang central atrium logistics conveyors from the reviewed recipe
    # (`map_dijiang_interior.json` `atriumConveyors`): rail x/z and y span are direct
    # SplineObjectsDesc reads. Keep the old preview if a descriptor cannot be verified.
    conv = ((dijiang or {}).get("atriumConveyors") or {}) if (dijiang or {}).get("level") == level else {}
    if conv:
        fields = list(conv.get("railFields") or [])
        profiles = _conveyor_profiles(resolver.store, conv)
        spline_rails = []
        for row in conv.get("rails") or []:
            r = dict(zip(fields, row))
            spline_rails.append((
                str(r["name"]), str(r["mesh"]), (float(r["x"]), 0.0, float(r["z"])),
                float(r["yStart"]), float(r["yEnd"]),
                *_conveyor_distribution(r, profiles.get(r["name"], {})), bool(r["isPod"]),
            ))
        mesh_folder = str(conv.get("meshFolder") or "")
        cm = conv.get("crateMaterial") or {}
        crate_name = str(cm.get("name") or "")
        crate_mat_id: int | None = None
        for mi_k, m_row in enumerate(materials):
            if m_row.get("name") == crate_name:
                crate_mat_id = mi_k
                break
        if crate_mat_id is None:
            m_key_zmd = str(cm.get("path") or crate_name)
            if m_key_zmd not in material_index:
                material_index[m_key_zmd] = len(materials)
                materials.append({
                    "name": crate_name,
                    "path": m_key_zmd,
                    "look": "lit",
                    "family": "lit",
                    "layout": 1,
                    "blend": "opaque",
                    "cull": 2,
                    "zWrite": True,
                    "queue": 2000,
                    "tier": "direct",
                    "baseColor": [1.0, 1.0, 1.0, 1.0],
                    "Metallic": 0.0,
                    "RoughnessMin": 0.0,
                    "RoughnessMax": 1.0,
                    "NormalScale": 1.0,
                    "OcclusionStrength": 1.0,
                    "textures": {
                        role: {"rel": str(t["rel"]), "slot": str(t["slot"]), "tier": "direct"}
                        for role, t in (cm.get("textures") or {}).items()
                    },
                })
            crate_mat_id = material_index[m_key_zmd]
        ring_cfg = conv.get("podRing") or {}
        ring_textures = [str(t) for t in ring_cfg.get("textures") or []]
        atrium_mpath = ddir / str(conv.get("draw") or "")
        ring_file = str(ring_cfg.get("mesh") or "")
        has_ring_mesh = bool(ring_file) and (obj_dir / ring_file).is_file()
        aabb_r, sub_cnt_r = _inspect_obj_aabb_and_submeshes(obj_dir / ring_file) if has_ring_mesh else ((0, 0, 0, 0, 0, 0), 0)
        r_mesh_idx = -1
        if has_ring_mesh and sub_cnt_r > 0:
            r_key = f"{mesh_folder}/{ring_file}##{Path(ring_file).stem}"
            if r_key not in mesh_index:
                mesh_index[r_key] = len(meshes)
                meshes.append({"rel": f"Unity/Mesh/{ring_file}", "tier": "direct", "path": r_key})
            r_mesh_idx = mesh_index[r_key]

        pod_idx = 0
        for r_i, (rname, mfile, (px, _py, pz), y0, y1, speed, cnt, size0, size1, yaw0, yaw1, is_pod) in enumerate(spline_rails):
            m_disk = obj_dir / mfile
            if not m_disk.is_file():
                continue
            aabb_z, sub_cnt_z = _inspect_obj_aabb_and_submeshes(m_disk)
            if sub_cnt_z <= 0:
                continue
            m_key_z = f"{mesh_folder}/{mfile}##{Path(mfile).stem}"
            if m_key_z not in mesh_index:
                mesh_index[m_key_z] = len(meshes)
                meshes.append({"rel": f"Unity/Mesh/{mfile}", "tier": "direct", "path": m_key_z})
            m_idx_z = mesh_index[m_key_z]
            draws_z = [[m_idx_z, sub_i, crate_mat_id, 0, -1.0, 0.00001] for sub_i in range(sub_cnt_z)]
            rm_idx = -1
            r_tex_ok = bool(ring_textures)
            if is_pod and r_mesh_idx >= 0 and r_tex_ok:
                rm_name = f"M_dijiang_pod_ring_{pod_idx}"
                r_tex = ring_textures[min(pod_idx, len(ring_textures) - 1)] if ring_textures else ""
                if rm_name not in material_index:
                    material_index[rm_name] = len(materials)
                    materials.append({
                        "name": rm_name,
                        "path": f"synthetic:{rm_name}",
                        "look": "vfx",
                        "family": "vfxBase",
                        "layout": 0,
                        "blend": "premultiplied",
                        "blendFactors": [1, 10],
                        "cull": 0,
                        "zWrite": False,
                        "queue": 3005,
                        "tier": "direct",
                        "textures": {"base": {"rel": r_tex, "slot": "_MainTex", "tier": "direct"}},
                        "vfx": {
                            "variant": "base",
                            "blendMode": 0,
                            "tint": [1.25, 1.25, 1.25, 0.90],
                            "blendTint": [1.0, 1.0, 1.0, 0.0, 0],
                            "unfogged": 1,
                            "vertColor": 0,
                            "masked": 0,
                            "maskAlphaOnly": 0,
                            "screenUv": 0,
                            "ignorePostExp": 1.0,
                            "layers": [{"role": "main", "rel": r_tex, "src": 0, "red": 0, "dist": 0.0, "rot": [0.0, 1.0], "scroll": [0.08 * (1 if pod_idx == 0 else -1), 0.0], "st": [1.0, 1.0, 0.0, 0.0]}],
                        },
                    })
                rm_idx = material_index[rm_name]
                pod_idx += 1

            # Place `cnt` evenly spaced instances along the exact 60-70m vertical spline;
            # shader uses initial m[3].y directly as starting spline position (no mid-air pop!).
            for k_i in range(cnt):
                # Stable samples within the serialized ranges. Offset each lane
                # independently so rails do not wrap in lockstep.
                sc = size0 + (size1 - size0) * ((k_i * 0.618034 + r_i * 0.37) % 1)
                yaw = math.radians(yaw0 + (yaw1 - yaw0) * ((k_i * 0.414214 + r_i * 0.61) % 1))
                cs, sn = math.cos(yaw) * sc, math.sin(yaw) * sc
                frac = (k_i + (0.18 + r_i * 0.618034) % 1) / cnt
                py_init = y0 + (y1 - y0) * (frac % 1.0)
                u_mat_z = [cs, 0.0, -sn, 0.0, 0.0, sc, 0.0, 0.0, sn, 0.0, cs, 0.0, px, py_init, pz, 1.0]
                rail = (y0, y1, speed)
                _emit_prefab_inst(atrium_mpath, None, f"DijiangSpline_{rname}_{k_i}", u_mat_z, aabb_z, draws_z,
                                  vertical_rail=rail)
                stats["drawsPublished"] += len(draws_z)
                stats["dynamicPrefabDraws"] += len(draws_z)
                if is_pod and rm_idx >= 0:
                    draws_r = [[r_mesh_idx, sub_i, rm_idx, 0, -1.0, 0.00001] for sub_i in range(sub_cnt_r)]
                    r_rad, r_h = float(ring_cfg.get("radius") or 0.0), float(ring_cfg.get("height") or 0.0)
                    u_mat_r = [r_rad, 0.0, 0.0, 0.0, 0.0, 0.0, -r_rad, 0.0, 0.0, r_h, 0.0, 0.0, px, py_init, pz, 1.0]
                    _emit_prefab_inst(atrium_mpath, None, f"DijiangSplineRing_{rname}_{k_i}", u_mat_r, aabb_r, draws_r,
                                      vertical_rail=rail)
                    stats["drawsPublished"] += len(draws_r)
                    stats["dynamicPrefabDraws"] += len(draws_r)

    return out, particles_out


def _deform_and_write_skinned_obj(
    src_obj: Path,
    dst_obj: Path,
    mesh_world: list[float],
    skin_clusters: list[dict[str, Any]],
) -> tuple[float, float, float, float, float, float] | None:
    """Apply FBX linear-blend skinning ``Transform_k * M_bone_k * inv(M_mesh)`` to ``src_obj``."""
    try:
        lines = src_obj.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    verts: list[tuple[float, float, float]] = []
    for line in lines:
        if line.startswith("v "):
            pts = line.split()
            if len(pts) >= 4:
                verts.append((float(pts[1]), float(pts[2]), float(pts[3])))
    if not verts:
        return None

    inv_mesh = mat4_inv(mesh_world)
    cluster_mats: list[list[float]] = []
    vert_influences: list[list[tuple[int, float]]] = [[] for _ in range(len(verts))]
    for c_i, cl in enumerate(skin_clusters):
        sm = mat4_mul(mat4_mul(cl["transform"], cl["boneWorld"]), inv_mesh)
        cluster_mats.append(sm)
        idxs = cl.get("indexes") or []
        wts = cl.get("weights") or []
        for vi, wt in zip(idxs, wts):
            if 0 <= int(vi) < len(verts) and float(wt) > 1e-6:
                vert_influences[int(vi)].append((c_i, float(wt)))

    deformed_v: list[tuple[float, float, float]] = []
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for vi, (vx, vy, vz) in enumerate(verts):
        infs = vert_influences[vi]
        if not infs:
            nx, ny, nz = vx, vy, vz
        else:
            w_sum = sum(w for _, w in infs) or 1.0
            nx = ny = nz = 0.0
            for ci, w in infs:
                wn = w / w_sum
                sm = cluster_mats[ci]
                nx += wn * (vx * sm[0] + vy * sm[4] + vz * sm[8] + sm[12])
                ny += wn * (vx * sm[1] + vy * sm[5] + vz * sm[9] + sm[13])
                nz += wn * (vx * sm[2] + vy * sm[6] + vz * sm[10] + sm[14])
        deformed_v.append((nx, ny, nz))
        if nx < lo[0]: lo[0] = nx
        if nx > hi[0]: hi[0] = nx
        if ny < lo[1]: lo[1] = ny
        if ny > hi[1]: hi[1] = ny
        if nz < lo[2]: lo[2] = nz
        if nz > hi[2]: hi[2] = nz

    # Deform vertex normals consistently using the dominant cluster of each face vertex (or average if 1-to-1)
    # Note: OBJ `vn` count may match `v` count (AnimeStudio exports 1 `vn` per `v`!).
    vn_count = sum(1 for line in lines if line.startswith("vn "))
    vn_matches_v = vn_count == len(verts)

    dst_obj.parent.mkdir(parents=True, exist_ok=True)
    out_lines: list[str] = []
    v_cursor = 0
    vn_cursor = 0
    for line in lines:
        if line.startswith("v "):
            px, py, pz = deformed_v[v_cursor]
            v_cursor += 1
            out_lines.append(f"v {px:.5f} {py:.5f} {pz:.5f}")
        elif vn_matches_v and line.startswith("vn "):
            pts = line.split()
            if len(pts) >= 4:
                nx0, ny0, nz0 = float(pts[1]), float(pts[2]), float(pts[3])
                infs = vert_influences[vn_cursor]
                if infs:
                    rx = ry = rz = 0.0
                    for ci, w in infs:
                        sm = cluster_mats[ci]
                        rx += w * (nx0 * sm[0] + ny0 * sm[4] + nz0 * sm[8])
                        ry += w * (nx0 * sm[1] + ny0 * sm[5] + nz0 * sm[9])
                        rz += w * (nx0 * sm[2] + ny0 * sm[6] + nz0 * sm[10])
                    nlen = math.hypot(rx, ry, rz) or 1.0
                    out_lines.append(f"vn {rx / nlen:.5f} {ry / nlen:.5f} {rz / nlen:.5f}")
                else:
                    out_lines.append(line)
            else:
                out_lines.append(line)
            vn_cursor += 1
        else:
            out_lines.append(line)
    dst_obj.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])


def _collect_levelseq_prestate_instances(
    layout: ExportLayout,
    resolver: _Resolver,
    level: str,
    level_out: Path,
    meshes: list[dict[str, Any]],
    mesh_index: dict[str, int],
    materials: list[dict[str, Any]],
    material_index: dict[str, int],
    stats: Counter,
    dyn_index: dict[str, Any] | None = None,
) -> dict[str, tuple[Path, int, int, list[dict[str, Any]]]]:
    """Publish frame-0 pre-collapse ``LoadLevelSequenceAction`` actors paired with post-event ``ShowSceneDecoration``."""
    import json

    out: dict[str, tuple[Path, int, int, list[dict[str, Any]]]] = {}
    if dyn_index is None:
        return out
    ls_dir = OUT_DIR / "data_inspector" / "datasets" / "levelscript-data"
    idx_file = ls_dir / "index.json"
    if not idx_file.is_file():
        return out

    try:
        idx_doc = json.loads(idx_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    shards = sorted({
        str(c.get("shard"))
        for c in (idx_doc.get("catalog") or [])
        if isinstance(c, dict) and c.get("shard") and level.lower() in str(c.get("id") or c.get("path") or "").lower()
    })
    if not shards:
        shards = sorted({str(c.get("shard")) for c in (idx_doc.get("catalog") or []) if isinstance(c, dict) and c.get("shard")})

    seq_pairs: list[tuple[str, list[str], Path]] = []
    seen_seqs: set[str] = set()
    ls_re = re.compile(rf"LevelScriptData/{re.escape(level)}/([^/]+)\.json$", re.IGNORECASE)
    for sh_name in shards:
        sh_path = ls_dir / sh_name
        if not sh_path.is_file():
            continue
        try:
            sdoc = json.loads(sh_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        recs = sdoc.get("records", sdoc)
        it = recs.values() if isinstance(recs, dict) else recs
        for rec in it:
            src = str((rec.get("source") or {}).get("path") or rec.get("id") or "")
            if not ls_re.search(src):
                continue
            fields = (rec.get("payload") or {}).get("fields") or {}
            action_list = (
                (((fields.get("actionMap") or {}).get("dataMap") or {}).get("actionList"))
                or [(r.get("value") or {}) for r in ((fields.get("actionMap") or {}).get("rows") or []) if isinstance(r, dict)]
            )
            load_seqs: list[str] = []
            show_uids: list[str] = []
            for act in action_list:
                if not isinstance(act, dict):
                    continue
                aw = str(act.get("wrapperName") or act.get("typeName") or "").rsplit(".", 1)[-1].removesuffix("ForMemoryPack")
                af = act.get("fields") or ((act.get("value") or {}).get("fields") if isinstance(act.get("value"), dict) else None) or {}
                if "LoadLevelSequence" in aw:
                    v = af.get("levelSeqId")
                    sv = v if isinstance(v, str) else (v.get("value") if isinstance(v, dict) else None)
                    if isinstance(sv, str) and sv.strip():
                        load_seqs.append(sv.strip())
                elif aw.endswith(("ShowSceneDecorationNew", "ShowSceneDecorationWithHandle", "ForceShowDecorationWithHandle")):
                    u = af.get("targetDynamicEntity")
                    uv = u if isinstance(u, int) else (u.get("value") if isinstance(u, dict) else None)
                    vis = af.get("visible")
                    vv = vis if isinstance(vis, bool) else (vis.get("value") if isinstance(vis, dict) else None)
                    if uv is not None and vv is True:
                        show_uids.append(str(uv))
            if load_seqs and show_uids:
                for sq in load_seqs:
                    if sq.lower() not in seen_seqs:
                        seen_seqs.add(sq.lower())
                        seq_pairs.append((sq, sorted(set(show_uids)), sh_path))

    if not seq_pairs:
        return out

    anim_fbx_map: dict[str, str] = {}
    for sq, _, _ in seq_pairs:
        actor_key = f"{sq}_Actor"
        for r in resolver.store.rows_by_object_name("Animator", actor_key):
            if str(r.name).lower().endswith(".fbx"):
                anim_fbx_map[sq.lower()] = str(r.name)
                break

    obj_dir = layout.unity_type_dir("Mesh")
    controls_list: list[dict[str, Any]] = dyn_index["controls"]
    bad_toks = ("_col", "_collider", "shadow", "_proxy", "_ucx", "_ubx", "_usp", "_bound", "_decal", "_vfx", "smoke", "circle")
    seq_inst_seq = 0

    for sq, post_uids, src_sh_path in seq_pairs:
        fbx_name = anim_fbx_map.get(sq.lower())
        if not fbx_name:
            continue
        try:
            raw_fbx = resolver.store.read_bytes("Animator", fbx_name)
        except KeyError:
            continue
        posed = extract_fbx_posed_scene(raw_fbx, use_anim_frame0=True)
        fbx_meshes = posed.get("meshes") or []
        if not fbx_meshes:
            continue

        # Group LOD0..5 meshes that belong to the same stem + worldMatrix
        grouped: dict[tuple[str, tuple[float, ...]], dict[int, dict[str, Any]]] = defaultdict(dict)
        for m in fbx_meshes:
            mname = str(m.get("name") or "").strip()
            if not mname or any(t in mname.lower() for t in bad_toks):
                continue
            raw_mats = [str(x).strip() for x in (m.get("materials") or []) if str(x).strip()]
            if not raw_mats or all(mx.lower().startswith(("m_fx", "m_vfx", "fx_")) or any(t in mx.lower() for t in ("_vfx", "_decal", "_shadow", "_outline", "_gpu_")) for mx in raw_mats):
                continue
            lm = re.match(r"^(.*)_lod([0-5])$", mname, re.IGNORECASE)
            bstem = lm.group(1).lower() if lm else mname.lower()
            lod_n = int(lm.group(2)) if lm else 0
            wm_sig = tuple(round(float(v), 2) for v in (m.get("worldMatrix") or ()))
            grouped[(bstem, wm_sig)][lod_n] = m

        if not grouped:
            continue

        c_idx = len(controls_list)
        excl_ids = [f"script:{u}" for u in post_uids]
        short_sq = re.sub(r"^levelseq_(?:[a-z0-9]+_)?", "", sq, flags=re.IGNORECASE) or sq
        controls_list.append({
            "id": f"seq:{sq}",
            "kind": "seq",
            "seqId": sq,
            "label": f"{short_sq} (初始态)",
            "preserveLabel": True,
            "defaultOn": 1,
            "scriptDefault": 1,
            "exclusiveWith": excl_ids,
        })
        for existing_c in controls_list:
            if existing_c.get("kind") == "script" and existing_c.get("uid") in post_uids:
                existing_c["replaces"] = f"seq:{sq}"
                siblings = [f"script:{u}" for u in post_uids if u != existing_c.get("uid")]
                if siblings:
                    existing_c["pairedWith"] = siblings

        for (bstem, _wm_sig), lod_entries in grouped.items():
            avail_lods = sorted(lod_entries.keys())
            m0 = lod_entries[avail_lods[0]]
            if not all(math.isfinite(float(v)) for v in m0["worldMatrix"]):
                continue
            matrix = [round(float(v), 6) for v in m0["worldMatrix"]]
            raw_mats = [
                mx for mx in (m0.get("materials") or [])
                if not mx.lower().startswith(("m_fx", "m_vfx", "fx_"))
            ]
            sub_mat_ids: list[int] = []
            for mc in raw_mats:
                if mc in material_index:
                    m_doc_ex = materials[material_index[mc]]
                    if m_doc_ex.get("tier") != "unresolved" and m_doc_ex.get("look") != "hidden":
                        sub_mat_ids.append(material_index[mc])
                    continue
                m_doc = resolver.material(mc)
                fam = str(m_doc.get("family") or "")
                if m_doc.get("tier") != "unresolved" and m_doc.get("look") != "hidden" and not fam.startswith("vfx") and fam != "decal":
                    m_i = len(materials)
                    material_index[mc] = m_i
                    materials.append(m_doc)
                    sub_mat_ids.append(m_i)
            if not sub_mat_ids:
                continue

            draws: list[list[Any]] = []
            lod0_aabb: tuple[float, float, float, float, float, float] | None = None
            for pos_i, lod in enumerate(avail_lods):
                ment = lod_entries[lod]
                m_Lookup_name = str(ment["name"]).lower()
                cand_files = resolver.mesh_by_name.get(m_Lookup_name, [])
                if not cand_files:
                    continue
                target_vc = int(ment.get("vertexCount") or 0)
                chosen_mfile = cand_files[0]
                if len(cand_files) > 1 and target_vc > 0:
                    for cf in cand_files:
                        try:
                            vc_check = sum(1 for ln in (obj_dir / cf).open("r", encoding="utf-8", errors="ignore") if ln.startswith("v "))
                        except OSError:
                            vc_check = -1
                        if vc_check == target_vc:
                            chosen_mfile = cf
                            break

                src_obj_path = obj_dir / chosen_mfile
                clusters = ment.get("skinClusters") or []
                if clusters:
                    posed_fname = f"{sq.lower()}__{Path(chosen_mfile).stem.lower()}.obj"
                    posed_path = level_out / "posed" / posed_fname
                    aabb_cur = _deform_and_write_skinned_obj(src_obj_path, posed_path, ment["worldMatrix"], clusters)
                    if aabb_cur is None:
                        continue
                    _, sub_cnt = _inspect_obj_aabb_and_submeshes(posed_path)
                    rel_str = f"data/map_recovery/scene3d/{level}/posed/{posed_fname}"
                    m_key = f"seq:{sq}##{posed_fname}"
                else:
                    aabb_cur, sub_cnt = _inspect_obj_aabb_and_submeshes(src_obj_path)
                    if aabb_cur is None:
                        continue
                    rel_str = f"Unity/Mesh/{chosen_mfile}"
                    m_key = f"seq:{sq}##{Path(chosen_mfile).stem}"

                if sub_cnt <= 0:
                    continue
                if lod0_aabb is None:
                    lod0_aabb = aabb_cur
                if m_key not in mesh_index:
                    mesh_index[m_key] = len(meshes)
                    meshes.append({"rel": rel_str, "tier": "exact", "path": m_key})
                m_idx = mesh_index[m_key]
                upper = -1.0 if pos_i == 0 else DYN_PREFAB_LOD_BANDS.get(lod, (0.02, 0.0001))[0]
                if pos_i == len(avail_lods) - 1:
                    lower = 0.00001
                else:
                    next_lod = avail_lods[pos_i + 1]
                    lower = DYN_PREFAB_LOD_BANDS.get(next_lod, (0.004, 0.0001))[0]
                for sub_i in range(sub_cnt):
                    mat_i = sub_mat_ids[min(sub_i, len(sub_mat_ids) - 1)]
                    draws.append([m_idx, sub_i, mat_i, lod, upper, lower])
                    stats["drawsPublished"] += 1
                    stats["dynamicSeqPreDraws"] += 1

            if not draws or lod0_aabb is None:
                continue

            ox0, ox1, oy0, oy1, oz0, oz1 = lod0_aabb
            w_lo = [float("inf")] * 3
            w_hi = [float("-inf")] * 3
            for vx in (ox0, ox1):
                for vy in (oy0, oy1):
                    for vz in (oz0, oz1):
                        wx = matrix[0] * vx + matrix[4] * vy + matrix[8] * vz + matrix[12]
                        wy = matrix[1] * vx + matrix[5] * vy + matrix[9] * vz + matrix[13]
                        wz = matrix[2] * vx + matrix[6] * vy + matrix[10] * vz + matrix[14]
                        if wx < w_lo[0]: w_lo[0] = wx
                        if wx > w_hi[0]: w_hi[0] = wx
                        if wy < w_lo[1]: w_lo[1] = wy
                        if wy > w_hi[1]: w_hi[1] = wy
                        if wz < w_lo[2]: w_lo[2] = wz
                        if wz > w_hi[2]: w_hi[2] = wz
            if not all(math.isfinite(v) for v in (*w_lo, *w_hi)):
                continue
            b_arr = [
                round((w_lo[0] + w_hi[0]) * 0.5, 3),
                round((w_lo[1] + w_hi[1]) * 0.5, 3),
                round((w_lo[2] + w_hi[2]) * 0.5, 3),
                round(max(0.1, (w_hi[0] - w_lo[0]) * 0.5), 3),
                round(max(0.1, (w_hi[1] - w_lo[1]) * 0.5), 3),
                round(max(0.1, (w_hi[2] - w_lo[2]) * 0.5), 3),
            ]
            seq_inst_seq += 1
            inst_row = {
                "id": (1 << 43) | seq_inst_seq,
                "n": f"{sq}::{bstem}",
                "m": matrix,
                "d": draws,
                "b": b_arr,
                "dc": c_idx,
            }
            cell_x, cell_z = _cell(-b_arr[0]), _cell(b_arr[2])
            ckey = f"{cell_x}_{cell_z}"
            if ckey not in out:
                out[ckey] = (src_sh_path, cell_x, cell_z, [])
            out[ckey][3].append(inst_row)
            stats["dynamicSeqPreInstances"] += 1

    return out


DYN_CONTROLS_EVIDENCE = (
    "exact framing: DynamicStreaming fb_main_* RootComp -> DataIndex -> IdComp / ScriptControlComp / "
    "MissionControlComp / GlobalVarControlComp / MapVarControlComp / SettlementControlComp / "
    "FactoryRegionControlComp / PoiControlComp / ErosionRootComp / SludgeComp / ResourceComp / "
    "LodGridResource / ResourceGroupWithStateDesc decoded after dynamic_*_native.json and "
    "endfield-kitchensink dynamic-scene.ts; lod > 0 stand-in groups skipped"
)


def build_level(layout: ExportLayout, resolver: _Resolver, catalog: StringPathCatalog, level: str,
                output: Path) -> dict[str, Any]:
    chunks = list(_level_chunks(layout, level))
    if not chunks:
        raise SystemExit(f"build_map_scene3d: no InitChunkData for {level}")
    stats: Counter = Counter()
    dyn_index = index_level_dynamic_controls(layout.raw / "DynamicStreaming" / "PC" / "Scene" / level)
    dyn_ecs, dyn_ecs_ctrl = _collect_dynamic_ecs_entities(layout, level, stats, dyn_index)
    known_chunk_keys = {key for key, _path, _x, _z in chunks}
    for dkey, (dpath, dx, dz, _drows) in sorted(dyn_ecs.items()):
        if dkey not in known_chunk_keys:
            chunks.append((dkey, dpath, dx, dz))
            known_chunk_keys.add(dkey)
    entities_by_chunk: dict[str, list[EntityDraws]] = {}
    mesh_paths: set[str] = set()
    material_paths: set[str] = set()
    homes: dict[int, list[str]] = defaultdict(list)
    for key, path, _x, _z in chunks:
        rows = list(iter_entity_draws(decode_init_chunk(path.read_bytes()))) if path.name.startswith("InitChunkData_") else []
        if key in dyn_ecs:
            rows.extend(dyn_ecs[key][3])
        entities_by_chunk[key] = rows
        for entity in rows:
            homes[entity.entity_id].append(key)
            for draw in entity.draws:
                stats["draws"] += 1
                if draw.shadow_only:
                    stats["drawsSkippedShadowOnly"] += 1
                    continue
                mesh = catalog.lookup(draw.mesh_hash)
                material = catalog.lookup(draw.material_hash)
                if mesh is None or material is None:
                    stats["drawsHashUnresolved"] += 1
                    continue
                mesh_paths.add(mesh)
                material_paths.add(material)
    # An entity the game lists in every cell it overlaps is published once: in
    # the cell holding its AABB centre when that cell lists it, else the first.
    home_of: dict[int, str] = {}
    for entity_id, keys in homes.items():
        home_of[entity_id] = keys[0]
    for key, _path, _x, _z in chunks:
        for entity in entities_by_chunk[key]:
            keys = homes[entity.entity_id]
            if len(set(keys)) > 1 and entity.bounds is not None:
                centre = f"{_cell(entity.bounds[0])}_{_cell(entity.bounds[2])}"
                if centre in keys:
                    home_of[entity.entity_id] = centre
    stats["entitiesRepeatedAcrossCells"] = sum(1 for keys in homes.values() if len(set(keys)) > 1)
    water = _water_surfaces(layout, catalog, level, stats)
    mesh_paths.update(row["mesh"] for row in water if row["mesh"])
    resolver.scan({split_mesh_path(path)[0] for path in mesh_paths} | {path.casefold() for path in material_paths}
                  - set(key for _type, key in resolver.asset_rows))
    mesh_index: dict[str, int] = {}
    meshes: list[dict[str, Any]] = []
    for path in sorted(mesh_paths):
        mesh_index[path] = len(meshes)
        meshes.append(resolver.mesh(path))
    material_index: dict[str, int] = {}
    materials: list[dict[str, Any]] = []
    for path in sorted(material_paths):
        material_index[path] = len(materials)
        materials.append(resolver.material(path))
    level_out = output / level
    dyn_prefabs, level_particles = _collect_dynamic_prefab_instances(
        layout, resolver, catalog, level, meshes, mesh_index, materials, material_index, stats, dyn_index,
    )
    dyn_seq_pre = _collect_levelseq_prestate_instances(
        layout, resolver, level, level_out, meshes, mesh_index, materials, material_index, stats, dyn_index,
    )
    for skey, (spath, sx_cell, sz_cell, srows) in dyn_seq_pre.items():
        if skey in dyn_prefabs:
            dyn_prefabs[skey][3].extend(srows)
        else:
            dyn_prefabs[skey] = (spath, sx_cell, sz_cell, list(srows))
    for pkey, (ppath, px_cell, pz_cell, _prows) in sorted(dyn_prefabs.items()):
        if pkey not in known_chunk_keys:
            chunks.append((pkey, ppath, px_cell, pz_cell))
            known_chunk_keys.add(pkey)
            entities_by_chunk.setdefault(pkey, [])
    chunk_rows = []
    published: set[int] = set()
    links = _hlod_links(layout, level, stats)
    cluster_rows: dict[int, dict[str, Any]] = {}
    published_children: Counter = Counter()
    pending: list[tuple[Path, dict[str, Any]]] = []
    for key, path, x, z in chunks:
        instances = []
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        for entity in entities_by_chunk[key]:
            if home_of.get(entity.entity_id) != key or entity.entity_id in published:
                continue
            published.add(entity.entity_id)
            draws = []
            for draw in entity.draws:
                if draw.shadow_only:
                    continue
                mesh = catalog.lookup(draw.mesh_hash)
                material = catalog.lookup(draw.material_hash)
                if mesh is None or material is None:
                    continue
                mesh_row = meshes[mesh_index[mesh]]
                if "rel" not in mesh_row:
                    stats["drawsMeshUnresolved"] += 1
                    continue
                material_row = materials[material_index[material]]
                stats["drawsPublished"] += 1
                stats[f"drawsLook:{material_row.get('look', 'unresolved')}"] += 1
                stats[f"meshTier:{mesh_row['tier']}"] += 1
                stats[f"materialTier:{material_row['tier']}"] += 1
                upper, lower = _lod_row(draw)
                draws.append([mesh_index[mesh], draw.submesh, material_index[material], draw.lod, upper, lower])
            if not draws:
                continue
            matrix = _mirror(entity.matrix)
            row: dict[str, Any] = {"id": entity.entity_id, "n": entity.name, "m": matrix, "d": draws}
            if entity.entity_id in dyn_ecs_ctrl:
                row["dc"] = dyn_ecs_ctrl[entity.entity_id]
            if entity.bounds is not None:
                cx, cy, cz, ex, ey, ez = entity.bounds
                row["b"] = [round(value, 3) for value in (-cx, cy, cz, ex, ey, ez)]
                points = ((-cx - ex, cy - ey, cz - ez), (-cx + ex, cy + ey, cz + ez))
            else:
                points = ((matrix[12], matrix[13], matrix[14]),)
            for point in points:
                for axis in range(3):
                    lo[axis] = min(lo[axis], point[axis])
                    hi[axis] = max(hi[axis], point[axis])
            if entity.distance_lod:
                row["dl"] = 1
                stats["entitiesDistanceLod"] += 1
            match = HLOD_RE.match(entity.name or "")
            if match:
                row["h"] = int(match.group(1))
                stats[f"entitiesHlod{match.group(1)}"] += 1
            link = links.get(entity.entity_id)
            if link is not None:
                if link.parent is not None:
                    row["hp"] = link.parent
                    published_children[link.parent] += 1
                if link.child_count:
                    cluster_rows[entity.entity_id] = row
            instances.append(row)
        if key in dyn_prefabs:
            for prow in dyn_prefabs[key][3]:
                pb = prow["b"]
                for pt in ((pb[0] - pb[3], pb[1] - pb[4], pb[2] - pb[5]), (pb[0] + pb[3], pb[1] + pb[4], pb[2] + pb[5])):
                    for axis in range(3):
                        lo[axis] = min(lo[axis], pt[axis])
                        hi[axis] = max(hi[axis], pt[axis])
                instances.append(prow)
        if not instances:
            continue
        pending.append((level_out / "chunks" / f"{key}.json", {"schema": SCHEMA, "level": level,
                                                                "chunk": key, "instances": instances}))
        chunk_rows.append({
            "key": key, "x": x, "z": z, "instances": len(instances),
            "draws": sum(len(row["d"]) for row in instances),
            "bounds": [[round(v, 2) for v in lo], [round(v, 2) for v in hi]],
            "source": path.name,
        })
    # A cluster hides once every child is loaded; children that publish no draw
    # never load in the viewer, so "hc" counts the published children only.
    for entity_id, row in cluster_rows.items():
        row["hc"] = published_children.get(entity_id, 0)
        if row["hc"] != links[entity_id].child_count:
            stats["hlodClustersWithUnpublishedChildren"] += 1
    stats["hlodChildrenPublished"] = sum(published_children.values())
    level_lights, shadow_casters = _collect_level_lights_and_shadow_casters(
        layout, resolver, catalog, level, meshes, mesh_index, materials, material_index, dyn_ecs_ctrl
    )
    environment = environment_candidates(
        resolver.store,
        level,
        layout=layout,
        catalog=catalog,
        tex_by_pid=resolver.tex_by_pid,
        dyn_index=dyn_index,
    )
    dyn_controls = _finalize_dynamic_controls(
        dyn_index["controls"],
        [payload["instances"] for _p, payload in pending],
        env_volumes=(environment or {}).get("volumes"),
        lights=level_lights,
        particles=level_particles,
    )
    if dyn_controls:
        stats["dynamicControlGroups"] = len(dyn_controls)
    if level_lights:
        stats["localLights"] = len(level_lights)
    if shadow_casters:
        stats["shadowOnlyCasters"] = len(shadow_casters)
    lights_path = level_out / "lights.json"
    if level_lights or shadow_casters:
        write_canonical_json(lights_path, {
            "schema": SCHEMA,
            "level": level,
            "lights": level_lights,
            "shadowCasters": shadow_casters,
        })
    elif lights_path.is_file():
        lights_path.unlink()
    particles_path = level_out / "particles.json"
    if level_particles:
        write_canonical_json(particles_path, {
            "schema": PARTICLES_SCHEMA,
            "level": level,
            "emitters": level_particles,
        })
    elif particles_path.is_file():
        particles_path.unlink()
    for out_path, payload in pending:
        write_canonical_json(out_path, payload)
    index = {
        "schema": SCHEMA,
        "level": level,
        "chunkSize": CHUNK_SIZE,
        "coordinateSystem": "exported OBJ frame (Unity X negated); matrices column-major S*M*S",
        "evidence": {
            "drawRefColumns": "structuralOnly",
            "hashToPath": "exact",
            "meshPathToObject": "exact via asset map Container+Name+PathID; conditional via unique exported name",
            "materialPathToObject": "exact via asset map Container+PathID; conditional via unique exported name",
            "materialTextures": "direct via m_TexEnvs PathID to one exported Texture2D",
            "materialShader": "conditional: m_Shader PathID unique among asset-map Shader rows (FileID unchecked)",
            "materialFamily": "conditional: shader-name regex after endfield-noclip material-classify.ts",
            "cloudCard": "conditional: HGRP/CloudCard _CloudMap alpha = coverage, red ramps _ShadowsColor -> _HighlightsColor (name-inferred, no shader source)",
            "lodBands": "conditional: squared screen-size bands read with Unity's LODGroup metric (noclip)",
            "hlodTier": "conditional: HLOD<tier>_ entity name (a label only)",
            "hlodLinks": ("exact framing: StreamingChunkData key 0xff000000 coded Int4 = HLODInfo (entity, parent cluster, child count, index) after endfield-noclip streaming-chunk-data.ts hlodLink; conditional: the viewer applies noclip's rule (a cluster hides once every child is loaded, a child hides while its parent is loaded and a sibling is not) with cell streaming and a distance ring standing in for the game's HLOD streaming; 'hc' counts published children only"),
            "parallaxGlow": "conditional: _PARALLAX_MAP keyword and _Parallax* properties read directly; the viewer "
                            "draws noclip's glow without the noise raymarch and with a time-averaged pulse",
            "shading": "approximate HGRP lit preview after endfield-noclip's default profile; not the game's "
                       "environment volumes, GI or post-processing",
            **({"dynamicControls": DYN_CONTROLS_EVIDENCE} if dyn_controls else {}),
        },
        "stats": dict(sorted(stats.items())),
        "chunks": chunk_rows,
        "meshes": meshes,
        "materials": materials,
        **({"dynamicControls": dyn_controls} if dyn_controls else {}),
    }
    if water:
        index["water"] = [{
            "id": row["id"], "n": row["name"], "mesh": mesh_index.get(row["mesh"], -1) if row["mesh"] else -1,
            "m": _mirror(row["matrix"]), "b": row["b"], "config": row["config"],
            **({"plane": 1} if (row["mesh"] or "").lower().endswith("/plane.fbx##plane")
               or (row["mesh"] or "").lower() == "plane.fbx##plane" else {}),
        } for row in water]
        index["waterConfigs"] = _water_configs(resolver.store, {row["config"] for row in water if row["config"]})
        water_global = _water_global(resolver, level)
        if water_global:
            index["waterGlobal"] = water_global
            index["evidence"]["waterFlow"] = (
                "conditional: Global_Water_Config picked by its sector paths naming the level; global flow map "
                "at (world.xz - sceneCenterOffset) / mapSize + 0.5 and caustic map after endfield-noclip "
                "water.md / water.wgsl; the viewer draws foam (flow b x foamOpacity, no wave-alpha shape) and "
                "caustics on the water body (no scene depth, so no thickness gating), frozen at time 0; "
                "sector flow tiles are not exported")
            if water_global.get("waveNormal"):
                index["evidence"]["waterWaves"] = (
                    "conditional stand-in: Global_Water_Config.normalMapArray is not exported, so both wave "
                    "layers sample T_water_normal02_WN (rg tangent normal); tiling, strengths, flow phases, "
                    "distance fade and roughness follow WaterConfig and endfield-noclip water.wgsl "
                    "(wave_taps, wave_normal, reoriented blend), frozen at time 0")
        index["evidence"]["water"] = ("conditional: InitChunkData component 30 read with endfield-noclip's "
                                      "water.md layout; mesh and WaterConfig from the entity's StreamingChunkData "
                                      "Asset properties 0xff000000/0xff010000 (exact framing); WaterConfig "
                                      "tints joined by unique MonoBehaviour name (conditional); plane.fbx has no "
                                      "exported mesh and is drawn as a 0.1 m quad (its bounds equal scale x "
                                      "0.05); the viewer draws a flat sky-reflecting "
                                      "surface, not the game's water shader")
    if environment:
        index["environment"] = environment
        index["evidence"]["environment"] = (
            "exact framing: InitChunkData/StreamingChunkData tag-1 HGEnvironmentVolume (0x4000) and "
            "DynamicStreaming FBDynamicSceneModel prefab HGEnvironmentVolume placements, priority, "
            "sceneStates and dynamicControls; conditional: Env_<level>_* HGEnvironmentPhase lightConfig, "
            "atmosphereConfig, skyConfig, starConfig, cloudConfig, celestialConfig and colorGradingConfig "
            "evaluated after endfield-kitchensink derive.ts / atmosphere-shader.ts / celestial-shader.ts / tonemap-shader.ts"
        )
    terrain = build_terrain(layout, resolver.store, level, level_out, ASSET_MAPS, resolver.terrain_containers)
    if terrain:
        index["terrain"] = terrain
        index["evidence"]["terrain"] = ("conditional: TRET H/A pages read with endfield-noclip's terrain.md "
                                        "channel meanings and HGTerrainSurfacesData placement; one quadtree level")
    irradiance = build_irradiance(layout.root, level, level_out)
    if irradiance:
        index["irradiance"] = irradiance
        index["evidence"]["irradiance"] = ("conditional: raw/IrradianceVolume v3 cells and 16-byte L1 probes read "
                                           "after endfield-noclip irradiance.ts / irradiance.md; the coarsest "
                                           "level (8 m probes) is one static grid and levels 1/0 (2 m / 0.5 m) are "
                                           "per-cell blocks the viewer copies into camera-centred clipmaps; separate "
                                           "base and complete state bakes, no sparse patches or lookup jitter; the viewer "
                                           "blends with the phase sky SH as frame.wgsl ambient_irradiance does")
    scene_states = _build_scene_states(
        layout=layout,
        resolver=resolver,
        catalog=catalog,
        level=level,
        level_out=level_out,
        meshes=meshes,
        mesh_index=mesh_index,
        materials=materials,
        material_index=material_index,
    )
    if scene_states:
        index["sceneStates"] = scene_states
        index["evidence"]["sceneStates"] = (
            "conditional: Json/MapConfig/<level>.json sceneStates index s joined to "
            "InitChunkData_*_<s+1>_0.bytes (witnessed by MapConfig index range and VLB_<state> entity names); "
            "sceneStateConditions are stored MapConfig conditions; runtime CalculateSceneStateMask / "
            "SyncSceneStates activation unobserved"
        )
    foliage = _build_foliage_grids(
        layout=layout,
        resolver=resolver,
        catalog=catalog,
        level=level,
        level_out=level_out,
        meshes=meshes,
        mesh_index=mesh_index,
        materials=materials,
        material_index=material_index,
    )
    if foliage:
        index["foliage"] = foliage
        index["evidence"]["foliage"] = (
            "exact framing: InitChunkData/StreamingChunkData ProxyEntityType 7 (GrassGrid) and 9 (TreeGrid) "
            "decoded after endfield-kitchensink foliage-grids.ts; conditional: LOD bands and sparsity follow "
            "Unity LODGroup / HGRenderFlags"
        )
    if level_lights or shadow_casters:
        index["lights"] = {
            "file": "lights.json",
            "count": len(level_lights),
            "shadowCasters": len(shadow_casters),
        }
        index["evidence"]["lights"] = (
            "exact framing: InitChunkData/DynamicStreaming ECS light columns (42 + 63) and 236/448-byte core/settings "
            "property blobs decoded after endfield-kitchensink chunk-lights.ts; conditional: point/spot/tube/box "
            "attenuation and 0x400 architectural shadow-only blockers"
        )
    if level_particles:
        index["particles"] = {
            "file": "particles.json",
            "count": len(level_particles),
        }
        index["evidence"]["particles"] = (
            "exact framing: DynamicStreaming FBDynamicSceneEffect (slot 8, stride 144) and FBDynamicSceneModel "
            "(slot 7, stride 104) prefab ParticleSystem + ParticleSystemRenderer hierarchies; conditional: "
            "deterministic closed-form emission, shape, velocity, LUT curve/gradient evaluation and HGRP/Effect/* "
            "stack shading after endfield-kitchensink particles.md / effects.md"
        )
    if level == "base01_lv001":
        attach_motion(meshes, fixture_bindings(layout, resolver.store, machine=True))
        index["meetingModels"] = _meeting_models_in_scene(dyn_prefabs)
        index["crewRooms"] = _cabin_crew_points(_dijiang_cabin_mounts(layout, level, _load_dijiang_recipe()))
        index["evidence"]["modelEffects"] = "conditional: ModelView starting state on the raid entry and mounted consoles, runtime transitions unresolved"
        index["evidence"]["crewRooms"] = "conditional: mounted SpaceshipCabinData NPC attraction points, occupancy unresolved"
    write_canonical_json(level_out / "index.json", index)
    return {
        "level": level,
        "chunks": len(chunk_rows),
        "draws": stats["drawsPublished"],
        **({"sceneStates": len(scene_states)} if scene_states else {}),
        **({"foliageInstances": foliage["instances"]} if foliage else {}),
    }


def _foliage_worker(pair: tuple[str, str]) -> list[Any]:
    """Decode GrassGrid/TreeGrid proxies for one ``(InitChunkData, StreamingChunkData)`` file pair."""
    init_path_str, stream_path_str = pair
    init_data = decode_init_chunk(Path(init_path_str).read_bytes())
    if not has_foliage_grids(init_data):
        return []
    stream_data = decode_init_chunk(Path(stream_path_str).read_bytes())
    return read_foliage_grids(init_data, stream_data)


def _mirror_and_split_cluster_matrices(raw_le_f32: bytes, count: int) -> list[tuple[bool, bytes, int]]:
    """Mirror ``count`` column-major 4x4 matrices into exported-OBJ frame (``S*M*S``) and split by winding."""
    pos_buf = bytearray()
    neg_buf = bytearray()
    pos_n = 0
    neg_n = 0
    for idx in range(count):
        vals = list(struct.unpack_from("<16f", raw_le_f32, idx * 64))
        vals[1] = -vals[1]
        vals[2] = -vals[2]
        vals[3] = -vals[3]
        vals[4] = -vals[4]
        vals[8] = -vals[8]
        vals[12] = -vals[12]
        det3 = (
            vals[0] * (vals[5] * vals[10] - vals[6] * vals[9])
            - vals[4] * (vals[1] * vals[10] - vals[2] * vals[9])
            + vals[8] * (vals[1] * vals[6] - vals[2] * vals[5])
        )
        packed = struct.pack("<16f", *vals)
        if det3 < 0.0:
            neg_buf.extend(packed)
            neg_n += 1
        else:
            pos_buf.extend(packed)
            pos_n += 1
    out: list[tuple[bool, bytes, int]] = []
    if pos_n:
        out.append((False, bytes(pos_buf), pos_n))
    if neg_n:
        out.append((True, bytes(neg_buf), neg_n))
    return out


def _build_foliage_grids(
    *,
    layout: ExportLayout,
    resolver: _Resolver,
    catalog: StringPathCatalog,
    level: str,
    level_out: Path,
    meshes: list[dict[str, Any]],
    mesh_index: dict[str, int],
    materials: list[dict[str, Any]],
    material_index: dict[str, int],
    executor: ProcessPoolExecutor | None = None,
) -> dict[str, Any] | None:
    """Publish binary cell-streamed ``GrassGrid_*`` and ``TreeGrid_*`` foliage under ``<level>/foliage/``."""
    folder = layout.raw / "Streaming" / "PC" / level / "Streaming"
    fol_out = level_out / "foliage"
    if fol_out.is_dir():
        shutil.rmtree(fol_out)
    if not folder.is_dir():
        return None

    pairs: list[tuple[str, str]] = []
    for ipath in sorted(folder.glob("InitChunkData_*.bytes")):
        match = CHUNK_RE.match(ipath.name)
        if not match or match.groups()[2:] != ("0", "0"):
            continue
        spath = folder / ipath.name.replace("InitChunkData_", "StreamingChunkData_", 1)
        if spath.is_file():
            pairs.append((str(ipath), str(spath)))
    if not pairs:
        return None

    grids_by_id: dict[int, Any] = {}
    if executor is not None and len(pairs) > 8:
        results = executor.map(_foliage_worker, pairs, chunksize=8)
    elif len(pairs) > 24:
        with ProcessPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_foliage_worker, pairs, chunksize=8))
    else:
        results = (_foliage_worker(p) for p in pairs)

    for grid_list in results:
        for grid in grid_list:
            grids_by_id.setdefault(grid.entity_id, grid)
    if not grids_by_id:
        return None

    new_meshes: set[str] = set()
    new_mats: set[str] = set()
    for grid in grids_by_id.values():
        for cl in grid.clusters:
            for d in cl.draws:
                if d.flags & 0x400:
                    continue
                mp = catalog.lookup(d.mesh_hash)
                mtp = catalog.lookup(d.material_hash)
                if mp is None or mtp is None:
                    continue
                if mp not in mesh_index:
                    new_meshes.add(mp)
                if mtp not in material_index:
                    new_mats.add(mtp)

    if new_meshes or new_mats:
        needed = (
            {split_mesh_path(p)[0] for p in new_meshes}
            | {p.casefold() for p in new_mats}
        ) - set(key for _type, key in resolver.asset_rows)
        resolver.scan(needed)
        for mp in sorted(new_meshes):
            mesh_index[mp] = len(meshes)
            meshes.append(resolver.mesh(mp))
        for mtp in sorted(new_mats):
            material_index[mtp] = len(materials)
            materials.append(resolver.material(mtp))

    chains: list[list[list[Any]]] = []
    chain_types: list[int] = []
    chain_map: dict[tuple[int, tuple[tuple[Any, ...], ...]], int] = {}
    cells: dict[tuple[int, int], list[tuple[int, float, float, float, float, float, float, bytes, int, int]]] = defaultdict(list)
    fstats: Counter = Counter()

    for grid in sorted(grids_by_id.values(), key=lambda g: g.entity_id):
        fstats["grids"] += 1
        fstats["grassGrids" if grid.grid_type == FOLIAGE_GRASS else "treeGrids"] += 1
        for cl in grid.clusters:
            chain_rows: list[tuple[Any, ...]] = []
            min_sparsity = 1.0
            for d in cl.draws:
                if d.flags & 0x400:
                    continue
                mp = catalog.lookup(d.mesh_hash)
                mtp = catalog.lookup(d.material_hash)
                if mp is None or mtp is None:
                    continue
                mrow = meshes[mesh_index[mp]]
                matrow = materials[material_index[mtp]]
                if "rel" not in mrow or matrow.get("look") == "hidden":
                    continue
                upper, lower = _lod_row(d)
                sp = round(max(0.05, min(1.0, float(d.sparsity))), 4)
                min_sparsity = min(min_sparsity, sp)
                chain_rows.append((mesh_index[mp], int(d.submesh), material_index[mtp], int(d.lod), upper, lower, sp))
            if not chain_rows:
                continue
            ckey = (int(grid.grid_type), tuple(chain_rows))
            cidx = chain_map.get(ckey)
            if cidx is None:
                cidx = len(chains)
                chain_map[ckey] = cidx
                chains.append([list(r) for r in chain_rows])
                chain_types.append(int(grid.grid_type))

            cx, cy, cz, ex, ey, ez = cl.bounds
            radius = math.hypot(ex, ey, ez)
            cell_key = (_cell(cx), _cell(cz))
            for mirrored, mat_bytes, sub_cnt in _mirror_and_split_cluster_matrices(cl.matrices_le_f32, cl.instance_count):
                chain_word = cidx | (0x80000000 if mirrored else 0)
                cells[cell_key].append((
                    chain_word,
                    -cx,
                    cy,
                    cz,
                    radius,
                    cl.renderer_half_size,
                    min_sparsity,
                    mat_bytes,
                    sub_cnt,
                    int(grid.grid_type),
                ))
                fstats["clusters"] += 1
                fstats["instances"] += sub_cnt
                if grid.grid_type == FOLIAGE_GRASS:
                    fstats["grassInstances"] += sub_cnt
                else:
                    fstats["treeInstances"] += sub_cnt

    if not cells:
        return None

    fol_out.mkdir(parents=True, exist_ok=True)
    chunk_rows: list[dict[str, Any]] = []
    for (cell_x, cell_z), entries in sorted(cells.items()):
        total_inst = sum(e[8] for e in entries)
        has_trees = any(e[9] == FOLIAGE_TREE for e in entries)
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        header = b"EFOL" + struct.pack("<III", 1, len(entries), total_inst)
        cluster_table = bytearray(len(entries) * 36)
        inst_blob = bytearray()
        cur_inst = 0
        for idx_e, (cword, vcx, vcy, vcz, rad, hsize, msp, mbytes, icnt, _gt) in enumerate(entries):
            struct.pack_into(
                "<IIIffffff",
                cluster_table,
                idx_e * 36,
                cword,
                cur_inst,
                icnt,
                vcx,
                vcy,
                vcz,
                rad,
                hsize,
                msp,
            )
            inst_blob.extend(mbytes)
            cur_inst += icnt
            lo[0] = min(lo[0], vcx - rad)
            lo[1] = min(lo[1], vcy - rad)
            lo[2] = min(lo[2], vcz - rad)
            hi[0] = max(hi[0], vcx + rad)
            hi[1] = max(hi[1], vcy + rad)
            hi[2] = max(hi[2], vcz + rad)

        key = f"{cell_x}_{cell_z}"
        (fol_out / f"{key}.bin").write_bytes(header + cluster_table + inst_blob)
        chunk_rows.append({
            "key": key,
            "x": cell_x,
            "z": cell_z,
            "clusters": len(entries),
            "instances": total_inst,
            "trees": 1 if has_trees else 0,
            "bounds": [[round(v, 2) for v in lo], [round(v, 2) for v in hi]],
        })

    write_canonical_json(
        fol_out / "index.json",
        {
            "schema": FOLIAGE_SCHEMA,
            "level": level,
            "chains": chains,
            "chainTypes": chain_types,
            "chunks": chunk_rows,
            "stats": dict(sorted(fstats.items())),
        },
    )
    return {
        "grids": fstats["grids"],
        "grassGrids": fstats["grassGrids"],
        "treeGrids": fstats["treeGrids"],
        "clusters": fstats["clusters"],
        "instances": fstats["instances"],
        "chunks": len(chunk_rows),
        "chains": len(chains),
    }


def _hlod_links_for_file_state(layout: ExportLayout, level: str, file_state_str: str) -> dict[int, Any]:
    folder = layout.raw / "Streaming" / "PC" / level / "Streaming"
    links: dict[int, Any] = {}
    if not folder.is_dir():
        return links
    for path in sorted(folder.glob("StreamingChunkData_*.bytes")):
        match = STREAMING_CHUNK_RE.match(path.name)
        if not match or match.groups()[2:] != (file_state_str, "0"):
            continue
        for entity_id, link in hlod_links(decode_init_chunk(path.read_bytes())).items():
            links.setdefault(entity_id, link)
    return links


def _build_scene_states(
    *,
    layout: ExportLayout,
    resolver: _Resolver,
    catalog: StringPathCatalog,
    level: str,
    level_out: Path,
    meshes: list[dict[str, Any]],
    mesh_index: dict[str, int],
    materials: list[dict[str, Any]],
    material_index: dict[str, int],
) -> list[dict[str, Any]]:
    """Build per-sceneState 3D chunk overlays and MapConfig condition metadata."""
    import shutil

    names_by_idx, cond_by_name = _read_map_config_states(layout, level)
    chunks_by_state = _level_state_chunks(layout, level)
    all_state_indices = sorted(set(names_by_idx.keys()) | set(chunks_by_state.keys()))
    states_root = level_out / "states"
    if states_root.is_dir():
        shutil.rmtree(states_root)
    if not all_state_indices:
        return []

    # Pre-collect all mesh/material paths across state chunks so resolver scans once
    decoded_by_state: dict[int, dict[str, list[Any]]] = {}
    new_mesh_paths: set[str] = set()
    new_mat_paths: set[str] = set()
    for s_idx in all_state_indices:
        schunks = chunks_by_state.get(s_idx) or []
        per_chunk: dict[str, list[Any]] = {}
        for key, path, _x, _z in schunks:
            rows = list(iter_entity_draws(decode_init_chunk(path.read_bytes())))
            if not rows:
                continue
            per_chunk[key] = rows
            for entity in rows:
                for draw in entity.draws:
                    if draw.shadow_only:
                        continue
                    mp = catalog.lookup(draw.mesh_hash)
                    matp = catalog.lookup(draw.material_hash)
                    if mp is None or matp is None:
                        continue
                    if mp not in mesh_index:
                        new_mesh_paths.add(mp)
                    if matp not in material_index:
                        new_mat_paths.add(matp)
        decoded_by_state[s_idx] = per_chunk

    if new_mesh_paths or new_mat_paths:
        needed_containers = (
            {split_mesh_path(p)[0] for p in new_mesh_paths}
            | {p.casefold() for p in new_mat_paths}
        ) - set(key for _type, key in resolver.asset_rows)
        resolver.scan(needed_containers)
        for mp in sorted(new_mesh_paths):
            mesh_index[mp] = len(meshes)
            meshes.append(resolver.mesh(mp))
        for matp in sorted(new_mat_paths):
            material_index[matp] = len(materials)
            materials.append(resolver.material(matp))

    out_states: list[dict[str, Any]] = []
    for s_idx in all_state_indices:
        sname = names_by_idx.get(s_idx, f"state_{s_idx}")
        schunks = chunks_by_state.get(s_idx) or []
        per_chunk = decoded_by_state.get(s_idx) or {}
        homes: dict[int, list[str]] = defaultdict(list)
        for key, rows in per_chunk.items():
            for entity in rows:
                homes[entity.entity_id].append(key)
        home_of: dict[int, str] = {eid: keys[0] for eid, keys in homes.items()}
        for key, rows in per_chunk.items():
            for entity in rows:
                keys = homes[entity.entity_id]
                if len(set(keys)) > 1 and entity.bounds is not None:
                    centre = f"{_cell(entity.bounds[0])}_{_cell(entity.bounds[2])}"
                    if centre in keys:
                        home_of[entity.entity_id] = centre

        links = _hlod_links_for_file_state(layout, level, str(s_idx + 1)) if per_chunk else {}
        published: set[int] = set()
        cluster_rows: dict[int, dict[str, Any]] = {}
        published_children: Counter = Counter()
        pending_writes: list[tuple[Path, dict[str, Any]]] = []
        state_chunk_rows: list[dict[str, Any]] = []
        total_draws = 0
        total_instances = 0

        for key, path, x, z in schunks:
            rows = per_chunk.get(key)
            if not rows:
                continue
            instances = []
            lo = [float("inf")] * 3
            hi = [float("-inf")] * 3
            for entity in rows:
                if home_of.get(entity.entity_id) != key or entity.entity_id in published:
                    continue
                published.add(entity.entity_id)
                draws = []
                for draw in entity.draws:
                    if draw.shadow_only:
                        continue
                    mp = catalog.lookup(draw.mesh_hash)
                    matp = catalog.lookup(draw.material_hash)
                    if mp is None or matp is None:
                        continue
                    m_row = meshes[mesh_index[mp]]
                    if "rel" not in m_row:
                        continue
                    upper, lower = _lod_row(draw)
                    draws.append([mesh_index[mp], draw.submesh, material_index[matp], draw.lod, upper, lower])
                if not draws:
                    continue
                matrix = _mirror(entity.matrix)
                row_obj: dict[str, Any] = {"id": entity.entity_id, "n": entity.name, "m": matrix, "d": draws, "st": s_idx}
                if entity.bounds is not None:
                    cx, cy, cz, ex, ey, ez = entity.bounds
                    row_obj["b"] = [round(v, 3) for v in (-cx, cy, cz, ex, ey, ez)]
                    pts = ((-cx - ex, cy - ey, cz - ez), (-cx + ex, cy + ey, cz + ez))
                else:
                    pts = ((matrix[12], matrix[13], matrix[14]),)
                for pt in pts:
                    for axis in range(3):
                        lo[axis] = min(lo[axis], pt[axis])
                        hi[axis] = max(hi[axis], pt[axis])
                if entity.distance_lod:
                    row_obj["dl"] = 1
                m_hlod = HLOD_RE.match(entity.name or "")
                if m_hlod:
                    row_obj["h"] = int(m_hlod.group(1))
                link = links.get(entity.entity_id)
                if link is not None:
                    if link.parent is not None:
                        row_obj["hp"] = link.parent
                        published_children[link.parent] += 1
                    if link.child_count:
                        cluster_rows[entity.entity_id] = row_obj
                instances.append(row_obj)
            if not instances:
                continue
            chunk_draws = sum(len(r["d"]) for r in instances)
            total_draws += chunk_draws
            total_instances += len(instances)
            pending_writes.append((
                states_root / str(s_idx) / "chunks" / f"{key}.json",
                {
                    "schema": SCHEMA,
                    "level": level,
                    "sceneStateIndex": s_idx,
                    "sceneStateName": sname,
                    "chunk": key,
                    "instances": instances,
                },
            ))
            state_chunk_rows.append({
                "key": key,
                "x": x,
                "z": z,
                "instances": len(instances),
                "draws": chunk_draws,
                "bounds": [[round(v, 2) for v in lo], [round(v, 2) for v in hi]],
                "source": path.name,
            })

        for eid, crow in cluster_rows.items():
            crow["hc"] = published_children.get(eid, 0)
        for out_path, payload in pending_writes:
            write_canonical_json(out_path, payload)

        state_meta: dict[str, Any] = {
            "index": s_idx,
            "fileState": s_idx + 1,
            "name": sname,
            "instances": total_instances,
            "draws": total_draws,
            "chunks": state_chunk_rows,
        }
        if sname in cond_by_name:
            state_meta["condition"] = cond_by_name[sname]
        out_states.append(state_meta)

    return out_states


def update_level_scene_states(
    layout: ExportLayout,
    resolver: _Resolver,
    catalog: StringPathCatalog,
    level: str,
    output: Path,
) -> dict[str, Any] | None:
    """Refresh only ``sceneStates`` and ``states/<idx>/chunks/`` on an already-published scene."""
    import json

    idx_path = output / level / "index.json"
    if not idx_path.is_file():
        return None
    doc = json.loads(idx_path.read_text(encoding="utf-8"))
    if doc.get("schema") != SCHEMA:
        return None
    meshes: list[dict[str, Any]] = list(doc.get("meshes") or [])
    materials: list[dict[str, Any]] = list(doc.get("materials") or [])
    mesh_index = {str(r["path"]): i for i, r in enumerate(meshes) if isinstance(r, dict) and r.get("path")}
    material_index = {str(r["path"]): i for i, r in enumerate(materials) if isinstance(r, dict) and r.get("path")}
    scene_states = _build_scene_states(
        layout=layout,
        resolver=resolver,
        catalog=catalog,
        level=level,
        level_out=output / level,
        meshes=meshes,
        mesh_index=mesh_index,
        materials=materials,
        material_index=material_index,
    )
    doc["meshes"] = meshes
    doc["materials"] = materials
    if scene_states:
        doc["sceneStates"] = scene_states
        doc.setdefault("evidence", {})["sceneStates"] = (
            "conditional: Json/MapConfig/<level>.json sceneStates index s joined to "
            "InitChunkData_*_<s+1>_0.bytes (witnessed by MapConfig index range and VLB_<state> entity names); "
            "sceneStateConditions are stored MapConfig conditions; runtime CalculateSceneStateMask / "
            "SyncSceneStates activation unobserved"
        )
    else:
        doc.pop("sceneStates", None)
        (doc.get("evidence") or {}).pop("sceneStates", None)
    write_canonical_json(idx_path, doc)
    return {
        "level": level,
        "chunks": len(doc.get("chunks") or []),
        "draws": int((doc.get("stats") or {}).get("drawsPublished", 0)),
        **({"sceneStates": len(scene_states)} if scene_states else {}),
    }


def update_level_foliage_and_materials(
    layout: ExportLayout,
    resolver: _Resolver,
    catalog: StringPathCatalog,
    level: str,
    output: Path,
    executor: ProcessPoolExecutor | None = None,
) -> dict[str, Any] | None:
    """Refresh all material surface properties in-place and publish ``foliage/`` on an already-published scene."""
    import json

    idx_path = output / level / "index.json"
    if not idx_path.is_file():
        return None
    doc = json.loads(idx_path.read_text(encoding="utf-8"))
    if doc.get("schema") != SCHEMA:
        return None
    meshes: list[dict[str, Any]] = list(doc.get("meshes") or [])
    old_materials: list[dict[str, Any]] = list(doc.get("materials") or [])
    mat_paths = {str(m["path"]).casefold() for m in old_materials if isinstance(m, dict) and m.get("path")}
    needed = mat_paths - set(key for _type, key in resolver.asset_rows)
    if needed:
        resolver.scan(needed)

    materials: list[dict[str, Any]] = []
    for m in old_materials:
        if isinstance(m, dict) and m.get("path"):
            materials.append(resolver.material(str(m["path"])))
        else:
            materials.append(m)

    mesh_index = {str(r["path"]): i for i, r in enumerate(meshes) if isinstance(r, dict) and r.get("path")}
    material_index = {str(r["path"]): i for i, r in enumerate(materials) if isinstance(r, dict) and r.get("path")}

    foliage = _build_foliage_grids(
        layout=layout,
        resolver=resolver,
        catalog=catalog,
        level=level,
        level_out=output / level,
        meshes=meshes,
        mesh_index=mesh_index,
        materials=materials,
        material_index=material_index,
        executor=executor,
    )
    doc["meshes"] = meshes
    doc["materials"] = materials
    if foliage:
        doc["foliage"] = foliage
        doc.setdefault("evidence", {})["foliage"] = (
            "exact framing: InitChunkData/StreamingChunkData ProxyEntityType 7 (GrassGrid) and 9 (TreeGrid) "
            "decoded after endfield-kitchensink foliage-grids.ts; conditional: LOD bands and sparsity follow "
            "Unity LODGroup / HGRenderFlags"
        )
    else:
        doc.pop("foliage", None)
        (doc.get("evidence") or {}).pop("foliage", None)
    write_canonical_json(idx_path, doc)
    scene_states = doc.get("sceneStates") or []
    return {
        "level": level,
        "chunks": len(doc.get("chunks") or []),
        "draws": int((doc.get("stats") or {}).get("drawsPublished", 0)),
        **({"sceneStates": len(scene_states)} if scene_states else {}),
        **({"foliageInstances": foliage["instances"]} if foliage else {}),
    }


def update_level_dynamic_and_materials(
    layout: ExportLayout,
    resolver: _Resolver,
    catalog: StringPathCatalog,
    level: str,
    output: Path,
) -> dict[str, Any] | None:
    """Refresh all material surface properties in-place and inject DynamicStreaming on a published scene."""
    import json

    level_out = output / level
    idx_path = level_out / "index.json"
    if not idx_path.is_file():
        return None
    doc = json.loads(idx_path.read_text(encoding="utf-8"))
    if doc.get("schema") != SCHEMA:
        return None

    meshes: list[dict[str, Any]] = list(doc.get("meshes") or [])
    old_materials: list[dict[str, Any]] = list(doc.get("materials") or [])
    dyn_stats: Counter = Counter()
    dyn_index = index_level_dynamic_controls(layout.raw / "DynamicStreaming" / "PC" / "Scene" / level)
    dyn_ecs, dyn_ecs_ctrl = _collect_dynamic_ecs_entities(layout, level, dyn_stats, dyn_index)

    new_mesh_paths: set[str] = set()
    new_mat_paths: set[str] = set()
    for _dpath, _dx, _dz, drows in dyn_ecs.values():
        for ent in drows:
            for draw in ent.draws:
                if draw.shadow_only:
                    continue
                mp = catalog.lookup(draw.mesh_hash)
                matp = catalog.lookup(draw.material_hash)
                if mp is None or matp is None:
                    continue
                new_mesh_paths.add(mp)
                new_mat_paths.add(matp)

    scan_targets = (
        {str(m["path"]).casefold() for m in old_materials if isinstance(m, dict) and m.get("path")}
        | {split_mesh_path(p)[0] for p in new_mesh_paths}
        | {p.casefold() for p in new_mat_paths}
    ) - set(key for _type, key in resolver.asset_rows)
    if scan_targets:
        resolver.scan(scan_targets)

    # Refresh all existing material slots in-place so chunk & foliage material indices remain valid
    materials: list[dict[str, Any]] = []
    for m in old_materials:
        if isinstance(m, dict) and m.get("path"):
            materials.append(resolver.material(str(m["path"])))
        else:
            materials.append(m)

    mesh_index = {str(r["path"]): i for i, r in enumerate(meshes) if isinstance(r, dict) and r.get("path")}
    material_index = {str(r["path"]): i for i, r in enumerate(materials) if isinstance(r, dict) and r.get("path")}

    for mp in sorted(new_mesh_paths):
        if mp not in mesh_index:
            mesh_index[mp] = len(meshes)
            meshes.append(resolver.mesh(mp))
    for matp in sorted(new_mat_paths):
        if matp not in material_index:
            material_index[matp] = len(materials)
            materials.append(resolver.material(matp))

    dyn_prefabs, level_particles = _collect_dynamic_prefab_instances(
        layout, resolver, catalog, level, meshes, mesh_index, materials, material_index, dyn_stats, dyn_index,
    )
    dyn_seq_pre = _collect_levelseq_prestate_instances(
        layout, resolver, level, level_out, meshes, mesh_index, materials, material_index, dyn_stats, dyn_index,
    )
    for skey, (spath, sx_cell, sz_cell, srows) in dyn_seq_pre.items():
        if skey in dyn_prefabs:
            dyn_prefabs[skey][3].extend(srows)
        else:
            dyn_prefabs[skey] = (spath, sx_cell, sz_cell, list(srows))

    chunk_rows: list[dict[str, Any]] = list(doc.get("chunks") or [])
    chunk_by_key: dict[str, dict[str, Any]] = {str(c["key"]): dict(c) for c in chunk_rows if c.get("key")}
    touched_keys = set(dyn_ecs.keys()) | set(dyn_prefabs.keys())
    # Also strip any previously injected `id >= (1 << 40)` dynamic instances if a chunk previously had them
    prev_stats = dict(doc.get("stats") or {})
    had_prev_dyn = bool(
        prev_stats.get("dynamicEcsEntities")
        or prev_stats.get("dynamicPrefabInstances")
        or prev_stats.get("dynamicSeqPreInstances")
    )
    if had_prev_dyn:
        touched_keys.update(chunk_by_key.keys())

    dyn_ecs_draws = 0
    pending_writes: list[tuple[Path, dict[str, Any]]] = []
    for key in sorted(touched_keys):
        cpath = level_out / "chunks" / f"{key}.json"
        existing_insts: list[dict[str, Any]] = []
        had_dyn_in_file = False
        if cpath.is_file():
            cdoc = json.loads(cpath.read_text(encoding="utf-8"))
            for inst in cdoc.get("instances") or []:
                if int(inst.get("id") or 0) >= (1 << 40):
                    had_dyn_in_file = True
                else:
                    existing_insts.append(inst)

        added_insts: list[dict[str, Any]] = []
        if key in dyn_ecs:
            _dpath, dx, dz, drows = dyn_ecs[key]
            seen_dyn: set[int] = set()
            for ent in drows:
                if ent.entity_id in seen_dyn:
                    continue
                seen_dyn.add(ent.entity_id)
                draws = []
                for draw in ent.draws:
                    if draw.shadow_only:
                        continue
                    mp = catalog.lookup(draw.mesh_hash)
                    matp = catalog.lookup(draw.material_hash)
                    if mp is None or matp is None:
                        continue
                    m_row = meshes[mesh_index[mp]]
                    if "rel" not in m_row:
                        continue
                    upper, lower = _lod_row(draw)
                    draws.append([mesh_index[mp], draw.submesh, material_index[matp], draw.lod, upper, lower])
                    dyn_ecs_draws += 1
                if not draws:
                    continue
                matrix = _mirror(ent.matrix)
                row_obj: dict[str, Any] = {"id": ent.entity_id, "n": ent.name, "m": matrix, "d": draws}
                if ent.entity_id in dyn_ecs_ctrl:
                    row_obj["dc"] = dyn_ecs_ctrl[ent.entity_id]
                if ent.bounds is not None:
                    cx, cy, cz, ex, ey, ez = ent.bounds
                    row_obj["b"] = [round(v, 3) for v in (-cx, cy, cz, ex, ey, ez)]
                if ent.distance_lod:
                    row_obj["dl"] = 1
                added_insts.append(row_obj)
        if key in dyn_prefabs:
            added_insts.extend(dyn_prefabs[key][3])

        if not had_dyn_in_file and not added_insts:
            continue

        merged_insts = existing_insts + added_insts
        if not merged_insts:
            if cpath.is_file():
                cpath.unlink()
            chunk_by_key.pop(key, None)
            continue

        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        for inst in merged_insts:
            ib = inst.get("b")
            if isinstance(ib, list) and len(ib) == 6:
                pts = ((ib[0] - ib[3], ib[1] - ib[4], ib[2] - ib[5]), (ib[0] + ib[3], ib[1] + ib[4], ib[2] + ib[5]))
            else:
                im = inst["m"]
                pts = ((im[12], im[13], im[14]),)
            for pt in pts:
                for axis in range(3):
                    lo[axis] = min(lo[axis], pt[axis])
                    hi[axis] = max(hi[axis], pt[axis])

        pending_writes.append((cpath, {
            "schema": SCHEMA,
            "level": level,
            "chunk": key,
            "instances": merged_insts,
        }))
        if key in chunk_by_key:
            crow = chunk_by_key[key]
            crow["instances"] = len(merged_insts)
            crow["draws"] = sum(len(r["d"]) for r in merged_insts)
            crow["bounds"] = [[round(v, 2) for v in lo], [round(v, 2) for v in hi]]
        else:
            src_info = dyn_ecs.get(key) or dyn_prefabs.get(key)
            src_path, cx_i, cz_i = src_info[0], src_info[1], src_info[2]
            chunk_by_key[key] = {
                "key": key,
                "x": cx_i,
                "z": cz_i,
                "instances": len(merged_insts),
                "draws": sum(len(r["d"]) for r in merged_insts),
                "bounds": [[round(v, 2) for v in lo], [round(v, 2) for v in hi]],
                "source": src_path.name,
            }

    level_lights, shadow_casters = _collect_level_lights_and_shadow_casters(
        layout, resolver, catalog, level, meshes, mesh_index, materials, material_index, dyn_ecs_ctrl
    )
    environment = environment_candidates(
        resolver.store,
        level,
        layout=layout,
        catalog=catalog,
        tex_by_pid=resolver.tex_by_pid,
        dyn_index=dyn_index,
    )
    dyn_controls = _finalize_dynamic_controls(
        dyn_index["controls"],
        [payload["instances"] for _p, payload in pending_writes],
        env_volumes=(environment or {}).get("volumes"),
        lights=level_lights,
        particles=level_particles,
    )
    lights_path = level_out / "lights.json"
    if level_lights or shadow_casters:
        write_canonical_json(lights_path, {
            "schema": SCHEMA,
            "level": level,
            "lights": level_lights,
            "shadowCasters": shadow_casters,
        })
    elif lights_path.is_file():
        lights_path.unlink()
    particles_path = level_out / "particles.json"
    if level_particles:
        write_canonical_json(particles_path, {
            "schema": PARTICLES_SCHEMA,
            "level": level,
            "emitters": level_particles,
        })
    elif particles_path.is_file():
        particles_path.unlink()
    for out_cpath, cpayload in pending_writes:
        write_canonical_json(out_cpath, cpayload)

    ordered_chunks = [chunk_by_key[c["key"]] for c in chunk_rows if c.get("key") in chunk_by_key]
    existing_order = {c["key"] for c in ordered_chunks}
    for k in sorted(chunk_by_key):
        if k not in existing_order:
            ordered_chunks.append(chunk_by_key[k])

    total_draws = sum(int(c.get("draws") or 0) for c in ordered_chunks)
    new_stats = {
        k: v for k, v in prev_stats.items()
        if not k.startswith(("dynamic", "materialTier:", "localLights", "shadowOnlyCasters"))
    }
    new_stats["drawsPublished"] = total_draws
    for m in materials:
        if isinstance(m, dict):
            new_stats[f"materialTier:{m.get('tier', 'unresolved')}"] = (
                new_stats.get(f"materialTier:{m.get('tier', 'unresolved')}", 0) + 1
            )
    if dyn_stats.get("dynamicEcsEntities"):
        new_stats["dynamicEcsEntities"] = dyn_stats["dynamicEcsEntities"]
    if dyn_stats.get("dynamicEcsStandInSkipped"):
        new_stats["dynamicEcsStandInSkipped"] = dyn_stats["dynamicEcsStandInSkipped"]
    if dyn_ecs_draws:
        new_stats["dynamicEcsDraws"] = dyn_ecs_draws
    if dyn_stats.get("dynamicPrefabInstances"):
        new_stats["dynamicPrefabInstances"] = dyn_stats["dynamicPrefabInstances"]
        new_stats["dynamicPrefabDraws"] = dyn_stats["dynamicPrefabDraws"]
    if dyn_stats.get("dynamicPrefabStandInSkipped"):
        new_stats["dynamicPrefabStandInSkipped"] = dyn_stats["dynamicPrefabStandInSkipped"]
    if dyn_stats.get("dynamicEffectStandInSkipped"):
        new_stats["dynamicEffectStandInSkipped"] = dyn_stats["dynamicEffectStandInSkipped"]
    if dyn_stats.get("dynamicParticleEmitters"):
        new_stats["dynamicParticleEmitters"] = dyn_stats["dynamicParticleEmitters"]
    if dyn_controls:
        new_stats["dynamicControlGroups"] = len(dyn_controls)
    if level_lights:
        new_stats["localLights"] = len(level_lights)
    if shadow_casters:
        new_stats["shadowOnlyCasters"] = len(shadow_casters)

    if level == "base01_lv001":
        doc["meetingModels"] = _meeting_models_in_scene(dyn_prefabs)
    doc["chunks"] = ordered_chunks
    doc["meshes"] = meshes
    doc["materials"] = materials
    doc["stats"] = dict(sorted(new_stats.items()))
    ev_dict = doc.setdefault("evidence", {})
    if level_lights or shadow_casters:
        doc["lights"] = {
            "file": "lights.json",
            "count": len(level_lights),
            "shadowCasters": len(shadow_casters),
        }
        ev_dict["lights"] = (
            "exact framing: InitChunkData/DynamicStreaming ECS light columns (42 + 63) and 236/448-byte core/settings "
            "property blobs decoded after endfield-kitchensink chunk-lights.ts; conditional: point/spot/tube/box "
            "attenuation and 0x400 architectural shadow-only blockers"
        )
    else:
        doc.pop("lights", None)
        ev_dict.pop("lights", None)
    if level_particles:
        doc["particles"] = {
            "file": "particles.json",
            "count": len(level_particles),
        }
        ev_dict["particles"] = (
            "exact framing: DynamicStreaming FBDynamicSceneEffect (slot 8, stride 144) and FBDynamicSceneModel "
            "(slot 7, stride 104) prefab ParticleSystem + ParticleSystemRenderer hierarchies; conditional: "
            "deterministic closed-form emission, shape, velocity, LUT curve/gradient evaluation and HGRP/Effect/* "
            "stack shading after endfield-kitchensink particles.md / effects.md"
        )
    else:
        doc.pop("particles", None)
        ev_dict.pop("particles", None)
    if environment:
        doc["environment"] = environment
        ev_dict["environment"] = (
            "exact framing: InitChunkData/StreamingChunkData tag-1 HGEnvironmentVolume (0x4000) and "
            "DynamicStreaming FBDynamicSceneModel prefab HGEnvironmentVolume placements, priority, "
            "sceneStates and dynamicControls; conditional: Env_<level>_* HGEnvironmentPhase lightConfig, "
            "atmosphereConfig, skyConfig, starConfig, cloudConfig, celestialConfig and colorGradingConfig "
            "evaluated after endfield-kitchensink derive.ts / atmosphere-shader.ts / celestial-shader.ts / tonemap-shader.ts"
        )
    else:
        doc.pop("environment", None)
        ev_dict.pop("environment", None)
    if dyn_controls:
        doc["dynamicControls"] = dyn_controls
        ev_dict["dynamicControls"] = DYN_CONTROLS_EVIDENCE
    else:
        doc.pop("dynamicControls", None)
        ev_dict.pop("dynamicControls", None)
    write_canonical_json(idx_path, doc)

    scene_states = doc.get("sceneStates") or []
    foliage = doc.get("foliage") or {}
    return {
        "level": level,
        "chunks": len(ordered_chunks),
        "draws": total_draws,
        **({"sceneStates": len(scene_states)} if scene_states else {}),
        **({"foliageInstances": foliage["instances"]} if isinstance(foliage, dict) and foliage.get("instances") else {}),
        "dynEcs": int(dyn_stats.get("dynamicEcsEntities", 0)),
        "dynPrefab": int(dyn_stats.get("dynamicPrefabInstances", 0)),
    }


def _discover_streaming_scenes(layout: ExportLayout) -> list[str]:
    pc = layout.raw / "Streaming" / "PC"
    if not pc.is_dir():
        return []
    return sorted(folder.parent.name for folder in pc.glob("*/Streaming") if folder.is_dir())


_MAPS_META_CACHE: dict[Path, dict[str, dict[str, Any]]] = {}


def _published_maps_meta(maps_dir: Path) -> dict[str, dict[str, Any]]:
    import json

    cached = _MAPS_META_CACHE.get(maps_dir)
    if cached is not None:
        return cached
    meta: dict[str, dict[str, Any]] = {}
    if maps_dir.is_dir():
        for map_path in sorted(maps_dir.glob("*.json")):
            try:
                doc = json.loads(map_path.read_text(encoding="utf-8"))
                row: dict[str, Any] = {}
                wb = ((doc.get("mapConfig") or {}).get("worldBounds")
                      or (doc.get("minimap") or {}).get("worldBounds"))
                if isinstance(wb, dict) and all(k in wb for k in ("minX", "maxX", "minZ", "maxZ")):
                    row["worldBounds"] = {
                        k: round(float(wb[k]), 3) for k in ("minX", "maxX", "minZ", "maxZ")
                    }
                if isinstance(doc.get("label"), str) and doc["label"]:
                    row["label"] = doc["label"]
                meta[map_path.stem] = row
            except (OSError, ValueError, KeyError):
                pass
    _MAPS_META_CACHE[maps_dir] = meta
    return meta


def _build_level_map(layout: ExportLayout, published_scenes: set[str], output: Path) -> dict[str, dict[str, Any]]:
    """Map authored gameplay levelIds (e.g. map01_lv001) to published 3D Streaming scenes."""
    level_cfg_dir = layout.json_dir / "LevelConfig"
    maps_dir = output.parent / "maps"
    maps_meta = _published_maps_meta(maps_dir)
    out: dict[str, dict[str, Any]] = {}
    candidate_ids: set[str] = set(maps_meta)
    if level_cfg_dir.is_dir():
        candidate_ids.update(p.stem for p in level_cfg_dir.glob("*.json"))
    candidate_ids.update(published_scenes)
    for lid in sorted(candidate_ids):
        auth = authored_streaming_scene(lid, level_config_root=level_cfg_dir) if level_cfg_dir.is_dir() else None
        scene = auth["sceneId"] if auth else (lid if lid in published_scenes else None)
        if not scene or scene not in published_scenes:
            continue
        entry: dict[str, Any] = {
            "scene": scene,
            "method": auth["method"] if auth else "direct_streaming_scene",
        }
        if auth and auth.get("source"):
            entry["source"] = auth["source"]
        if lid in maps_meta:
            entry.update(maps_meta[lid])
        out[lid] = entry
    return out


def main(argv: list[str] | None = None) -> int:
    import json

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--level", action="append", default=[], help="streaming level id (repeatable)")
    parser.add_argument("--published-levels", action="store_true",
                        help=f"rebuild the levels scene3d/index.json already lists ({DEFAULT_LEVEL} when none)")
    parser.add_argument("--all-scenes", action="store_true",
                        help="build every exported Streaming/PC/<scene>/Streaming 3D scene")
    parser.add_argument("--scene-states-only", action="store_true",
                        help="refresh dynamic sceneStates overlays on already-published scenes")
    parser.add_argument("--foliage-and-materials-only", action="store_true",
                        help="refresh HGRP surface materials in-place and publish GrassGrid/TreeGrid foliage")
    parser.add_argument("--dynamic-and-materials-only", action="store_true",
                        help="refresh HGRP surface materials in-place and inject DynamicStreaming entities/prefabs")
    parser.add_argument("--skip-existing", action="store_true",
                        help="reuse already-published <scene>/index.json summaries when resuming")
    parser.add_argument("--export-root", type=Path, help="export root (default: configured)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    layout = ExportLayout(args.export_root) if args.export_root else ExportLayout.configured()
    catalog_path = layout.raw / "ExtendData" / "Main" / "StringPathHash.bin"
    if not catalog_path.is_file():
        raise SystemExit(f"build_map_scene3d: missing StringPathHash catalog {catalog_path}")
    levels = list(args.level)
    if args.all_scenes:
        levels += _discover_streaming_scenes(layout)
    if args.published_levels or ((args.scene_states_only or args.foliage_and_materials_only or args.dynamic_and_materials_only) and not levels):
        listed = args.output / "index.json"
        if listed.is_file():
            levels += [row["level"] for row in json.loads(listed.read_text(encoding="utf-8")).get("levels", [])]
        levels = levels or [DEFAULT_LEVEL]
    if not levels:
        parser.error("name a --level, --published-levels, --scene-states-only, --foliage-and-materials-only, --dynamic-and-materials-only, or --all-scenes")
    ordered_levels = list(dict.fromkeys(levels))
    if args.dynamic_and_materials_only:
        catalog = StringPathCatalog(catalog_path.read_bytes(), source=str(catalog_path))
        resolver = _Resolver(layout)
        if len(ordered_levels) > 1:
            print(f"build_map_scene3d: preloading asset maps once for {len(ordered_levels)} scenes...",
                  file=sys.stderr, flush=True)
            resolver.preload_all()
        updated_rows: list[dict[str, Any]] = []
        for idx_num, level in enumerate(ordered_levels, 1):
            summary = update_level_dynamic_and_materials(layout, resolver, catalog, level, args.output)
            if summary:
                decs = summary.pop("dynEcs", 0)
                dpre = summary.pop("dynPrefab", 0)
                updated_rows.append(summary)
                print(
                    f"build_map_scene3d: [{idx_num}/{len(ordered_levels)}] {level}: "
                    f"materials refreshed, dynEcs={decs}, dynPrefab={dpre}, draws={summary['draws']}",
                    file=sys.stderr,
                    flush=True,
                )
        _write_catalog_index(layout, args.output, updated_rows)
        return 0
    if args.foliage_and_materials_only:
        catalog = StringPathCatalog(catalog_path.read_bytes(), source=str(catalog_path))
        resolver = _Resolver(layout)
        if len(ordered_levels) > 1:
            print(f"build_map_scene3d: preloading asset maps once for {len(ordered_levels)} scenes...",
                  file=sys.stderr, flush=True)
            resolver.preload_all()
        updated_rows: list[dict[str, Any]] = []
        with ProcessPoolExecutor(max_workers=8) as pool:
            for idx_num, level in enumerate(ordered_levels, 1):
                summary = update_level_foliage_and_materials(
                    layout, resolver, catalog, level, args.output, executor=pool
                )
                if summary:
                    updated_rows.append(summary)
                    fol_n = summary.get("foliageInstances", 0)
                    print(
                        f"build_map_scene3d: [{idx_num}/{len(ordered_levels)}] {level}: "
                        f"materials refreshed, foliage={fol_n} instances",
                        file=sys.stderr,
                        flush=True,
                    )
        _write_catalog_index(layout, args.output, updated_rows)
        return 0
    if args.scene_states_only:
        catalog = StringPathCatalog(catalog_path.read_bytes(), source=str(catalog_path))
        resolver = _Resolver(layout)
        published_states: list[dict[str, Any]] = []
        stateful_count = 0
        for level in ordered_levels:
            names_by_idx, _ = _read_map_config_states(layout, level)
            chunks_by_state = _level_state_chunks(layout, level)
            if not names_by_idx and not chunks_by_state:
                continue
            summary = update_level_scene_states(layout, resolver, catalog, level, args.output)
            if summary:
                stateful_count += 1
                published_states.append(summary)
                print(
                    f"build_map_scene3d: [scene-states] {level}: {summary.get('sceneStates', 0)} states updated",
                    file=sys.stderr,
                    flush=True,
                )
        _write_catalog_index(layout, args.output, published_states)
        print(f"build_map_scene3d: refreshed sceneStates across {stateful_count} scenes", file=sys.stderr, flush=True)
        return 0
    to_build: list[str] = []
    published: list[dict[str, Any]] = []
    for level in ordered_levels:
        existing_idx = args.output / level / "index.json"
        if args.skip_existing and existing_idx.is_file():
            try:
                doc = json.loads(existing_idx.read_text(encoding="utf-8"))
                if doc.get("schema") == SCHEMA:
                    summary = {
                        "level": level,
                        "chunks": len(doc.get("chunks") or []),
                        "draws": int((doc.get("stats") or {}).get("drawsPublished", 0)),
                    }
                    print(f"build_map_scene3d: {level}: skipped existing ({summary['chunks']} chunks, {summary['draws']} draws)",
                          file=sys.stderr, flush=True)
                    published.append(summary)
                    continue
            except (OSError, ValueError):
                pass
        to_build.append(level)
    if to_build:
        catalog = StringPathCatalog(catalog_path.read_bytes(), source=str(catalog_path))
        resolver = _Resolver(layout)
        if len(to_build) > 1:
            print(f"build_map_scene3d: preloading asset maps once for {len(to_build)} scenes...",
                  file=sys.stderr, flush=True)
            resolver.preload_all()
        for idx_num, level in enumerate(to_build, 1):
            summary = build_level(layout, resolver, catalog, level, args.output)
            print(f"build_map_scene3d: [{idx_num}/{len(to_build)}] {summary['level']}: "
                  f"{summary['chunks']} chunks, {summary['draws']} draws",
                  file=sys.stderr, flush=True)
            published.append(summary)
            # Incrementally update scene3d/index.json every scene so completed scenes are immediately live!
            _write_catalog_index(layout, args.output, published)
    else:
        _write_catalog_index(layout, args.output, published)
    return 0


def _write_catalog_index(layout: ExportLayout, output: Path, published: list[dict[str, Any]]) -> None:
    import json

    levels_path = output / "index.json"
    existing = []
    if levels_path.is_file():
        existing = [row for row in json.loads(levels_path.read_text(encoding="utf-8")).get("levels", [])
                    if row.get("level") not in {row["level"] for row in published}]
    merged_levels = sorted(existing + published, key=lambda row: row["level"])
    published_set = {row["level"] for row in merged_levels}
    level_map = _build_level_map(layout, published_set, output)
    write_canonical_json(levels_path, {
        "schema": SCHEMA,
        "levels": merged_levels,
        "levelMap": level_map,
    })


if __name__ == "__main__":
    raise SystemExit(main())
