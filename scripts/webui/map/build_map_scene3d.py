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
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    raise SystemExit("Run this maintained entry point as: python -m scripts.webui.map.build_map_scene3d")

from scripts.common import OUT_DIR, write_canonical_json
from scripts.game_data.streaming.init_chunk_draws import (
    StringPathCatalog,
    decode_init_chunk,
    iter_entity_draws,
    scan_asset_map,
    scan_asset_map_shaders,
    split_mesh_path,
)
from scripts.game_data.unity_store import UnityObjectStore
from scripts.source_paths import ExportLayout
from scripts.game_data.streaming.chunk_properties import (
    WATER_CONFIG_KEY,
    WATER_MESH_KEY,
    asset_properties,
    hlod_links,
    iter_water_surfaces,
)
from scripts.webui.map.scene3d_terrain import build_terrain
from scripts.webui.map.scene3d_irradiance import build_irradiance
from scripts.webui.map.scene3d_environment import environment_candidates
from scripts.webui.map.scene3d_materials import classify

SCHEMA = "endfield.map-scene3d.v2"
# A dungeon of ~190 cells: small enough for a page run, dense enough to stream.
DEFAULT_LEVEL = "dung02_dg002"
DEFAULT_OUTPUT = OUT_DIR / "map_recovery" / "scene3d"
CHUNK_RE = re.compile(r"^InitChunkData_(?:(-?\d+)_(-?\d+)|Global)_(\d+)_(\d+)\.bytes$")
PID_FILE_RE = re.compile(r"^(.*)_p([0-9A-F]{16})\.(obj|png)$")
BASE_SLOTS = ("_BaseColorMap", "_BaseMap", "_MainTex", "_CloudMap")
MRO_SLOTS = ("_MROMap",)
NORMAL_SLOTS = ("_NormalMap", "_BumpMap")
EMISSIVE_SLOTS = ("_EmissiveMap", "_EmissionMap")
CHUNK_SIZE = 128.0
HLOD_RE = re.compile(r"^HLOD(\d+)_\d+_\d+_Cluster_")
ASSET_MAPS = (
    ("StreamingAssets", "endfield_streamingassets_assets.json"),
    ("Persistent", "endfield_persistent_assets.json"),
)


def _pid_hex(value: int) -> str:
    return f"{value & ((1 << 64) - 1):016X}"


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
        self._shaders: dict[int, set[str]] | None = None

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
        for layer, name in ASSET_MAPS:
            path = self.layout.asset_map_dir(layer) / name
            if not path.is_file():
                continue
            for key, rows in scan_asset_map(path, containers).items():
                target = self.asset_rows.setdefault(key, {})
                for row_name, ids in rows.items():
                    target.setdefault(row_name, set()).update(ids)

    def mesh(self, path: str) -> dict[str, Any]:
        container, sub_asset = split_mesh_path(path)
        name = sub_asset or Path(container).stem
        rows = self.asset_rows.get(("Mesh", container), {})
        ids = rows.get(name.casefold(), set()) if sub_asset else set().union(*rows.values()) if len(rows) == 1 else set()
        files = sorted({file for pid in ids for file in self.mesh_by_pid.get(_pid_hex(pid), ())})
        if len(files) == 1:
            return {"rel": f"Unity/Mesh/{files[0]}", "tier": "exact", "path": path}
        if not rows or not ids:
            candidates = self.mesh_by_name.get(name.casefold(), [])
            if len(candidates) == 1:
                return {"rel": f"Unity/Mesh/{candidates[0]}", "tier": "conditional", "path": path}
            return {"tier": "unresolved", "path": path, "reason": f"name-matches:{len(candidates)}"}
        return {"tier": "unresolved", "path": path, "reason": f"asset-map-objects:{len(files)}"}

    def material(self, path: str) -> dict[str, Any]:
        name = Path(path).stem
        rows = self.asset_rows.get(("Material", path.casefold()), {})
        ids = set().union(*rows.values()) if rows else set()
        documents = [
            row for pid in ids for row in self.store.rows_by_path_id(pid) if row.type == "Material"
        ]
        tier = "exact"
        if len(documents) != 1:
            if ids:
                return {"tier": "unresolved", "path": path, "reason": f"asset-map-documents:{len(documents)}"}
            documents = self.store.rows_by_object_name("Material", name)
            tier = "conditional"
            if len(documents) != 1:
                return {"tier": "unresolved", "path": path, "reason": f"name-matches:{len(documents)}"}
        payload = self.store.read_json("Material", documents[0].name)
        shader = self.shader(payload)
        classified = classify(payload, shader)
        out = {"name": name, "tier": tier, "path": path, "shader": shader,
               **classified, **self._appearance(payload)}
        if classified.get("look") == "mist":
            out["mistCard"] = self._mist_card(payload)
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

    def _appearance(self, payload: dict) -> dict[str, Any]:
        saved = payload.get("m_SavedProperties") or {}
        tex_envs = saved.get("m_TexEnvs") or {}
        floats = saved.get("m_Floats") or {}
        colors = saved.get("m_Colors") or {}
        out: dict[str, Any] = {}
        textures = {}
        for key, slots in (("base", BASE_SLOTS), ("mro", MRO_SLOTS), ("normal", NORMAL_SLOTS),
                           ("emissive", EMISSIVE_SLOTS)):
            texture = self._texture(tex_envs, slots)
            if texture:
                textures[key] = texture
        if textures:
            out["textures"] = textures
        base_color = _color(colors, "_BaseColor") or _color(colors, "_Color")
        if base_color:
            out["baseColor"] = base_color
        emissive = _color(colors, "_EmissiveColor") or _color(colors, "_EmissionColor")
        if emissive and any(emissive[:3]):
            out["emissiveColor"] = emissive
        for key in ("_BaseColorBrighterScale", "_BaseColorTintCover", "_Metallic", "_RoughnessMin",
                    "_RoughnessMax", "_NormalScale", "_OcclusionStrength"):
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
            continue  # alternate scene states are not part of the base scene
        key = "global" if x is None else f"{x}_{z}"
        out.append((key, path, None if x is None else int(x), None if z is None else int(z)))
    return out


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
    """Every HLODInfo link of the level's StreamingChunkData files (noclip hlodLink)."""
    folder = layout.raw / "Streaming" / "PC" / level / "Streaming"
    links: dict[int, Any] = {}
    for path in sorted(folder.glob("StreamingChunkData_*.bytes")):
        for entity_id, link in hlod_links(decode_init_chunk(path.read_bytes())).items():
            if links.setdefault(entity_id, link) != link:
                raise SystemExit(f"build_map_scene3d: {path.name}: entity {entity_id} has two HLOD links")
    stats["hlodLinks"] = len(links)
    stats["hlodClusters"] = sum(1 for link in links.values() if link.child_count)
    return links


def build_level(layout: ExportLayout, resolver: _Resolver, catalog: StringPathCatalog, level: str,
                output: Path) -> dict[str, Any]:
    chunks = _level_chunks(layout, level)
    if not chunks:
        raise SystemExit(f"build_map_scene3d: no InitChunkData for {level}")
    entities_by_chunk = {}
    mesh_paths: set[str] = set()
    material_paths: set[str] = set()
    stats: Counter = Counter()
    homes: dict[int, list[str]] = defaultdict(list)
    for key, path, _x, _z in chunks:
        rows = list(iter_entity_draws(decode_init_chunk(path.read_bytes())))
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
    chunk_rows = []
    level_out = output / level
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
        },
        "stats": dict(sorted(stats.items())),
        "chunks": chunk_rows,
        "meshes": meshes,
        "materials": materials,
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
    environment = environment_candidates(resolver.store, level)
    if environment:
        index["environment"] = environment
        index["evidence"]["environment"] = ("conditional: Env_<level>_* environment phases joined by name only "
                                            "(volume placement and priority are in undecoded StreamingChunkData); "
                                            "the viewer applies the default phase's atmosphere fog and two-layer "
                                            "height fog after endfield-noclip fog.wgsl, with the volumetric-fog "
                                            "range integrated along each ray instead of froxels (no froxel "
                                            "shadowing, local lights or directional inscatter); the viewer's sun "
                                            "stands in for the phase's; rainConfig wetness follows noclip "
                                            "rain_wet_surface with every surface open to the sky (no rain "
                                            "occlusion map) and no standing water")
    terrain = build_terrain(layout, resolver.store, level, level_out, ASSET_MAPS)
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
                                           "per-cell blocks the viewer copies into camera-centred clipmaps; base "
                                           "bake only (scene states not applied), no lookup jitter; the viewer "
                                           "blends with the phase sky SH as frame.wgsl ambient_irradiance does")
    write_canonical_json(level_out / "index.json", index)
    return {"level": level, "chunks": len(chunk_rows), "draws": stats["drawsPublished"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--level", action="append", default=[], help="streaming level id (repeatable)")
    parser.add_argument("--published-levels", action="store_true",
                        help=f"rebuild the levels scene3d/index.json already lists ({DEFAULT_LEVEL} when none)")
    parser.add_argument("--export-root", type=Path, help="export root (default: configured)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    layout = ExportLayout(args.export_root) if args.export_root else ExportLayout.configured()
    catalog_path = layout.raw / "ExtendData" / "Main" / "StringPathHash.bin"
    if not catalog_path.is_file():
        raise SystemExit(f"build_map_scene3d: missing StringPathHash catalog {catalog_path}")
    catalog = StringPathCatalog(catalog_path.read_bytes(), source=str(catalog_path))
    levels = list(args.level)
    if args.published_levels:
        listed = args.output / "index.json"
        if listed.is_file():
            import json

            levels += [row["level"] for row in json.loads(listed.read_text(encoding="utf-8")).get("levels", [])]
        levels = levels or [DEFAULT_LEVEL]
    if not levels:
        parser.error("name a --level or pass --published-levels")
    resolver = _Resolver(layout)
    published = []
    for level in dict.fromkeys(levels):
        summary = build_level(layout, resolver, catalog, level, args.output)
        print(f"build_map_scene3d: {summary['level']}: {summary['chunks']} chunks, {summary['draws']} draws",
              file=sys.stderr)
        published.append(summary)
    levels_path = args.output / "index.json"
    existing = []
    if levels_path.is_file():
        import json

        existing = [row for row in json.loads(levels_path.read_text(encoding="utf-8")).get("levels", [])
                    if row.get("level") not in {row["level"] for row in published}]
    write_canonical_json(levels_path, {"schema": SCHEMA, "levels": sorted(existing + published,
                                                                         key=lambda row: row["level"])})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
