# Map page recovery

## Purpose

Map publishes level/task navigation, exact and bounded spatial evidence, Story
links, and independently selectable 2D render layers plus a 3D scene viewer.
It does not turn proximity, shared script context, or available assets into
ownership.

Update badges summarize a map group; comparisons use only the selected
variant/file, keyed by entity ID and full script identity (with slotId), never
enumeration position.

## Inputs and recovery flow

1. Tables and registries establish level ids, regions, quests, missions, map
   art and exact authored points. Every level is recovered through the
   `WorldEntityRegistry` id encoding
   ([`build_map_recovery_data`](../../scripts/webui/map/build_map_recovery_data.py)).
2. Story/LevelScript recovery contributes only evidence-typed trigger, radio,
   reading-point and NPC-proxy links.
3. AnimeStudio maps and converted Mesh/Material/Texture2D outputs give asset
   identity. `recover_map_streaming_instances` streams installed
   `InitChunkData` for exact matrices; its level/HLOD/grid/cluster hash join
   gives exact HLOD Mesh identity, while its entity-name -> Mesh family join is
   a preview candidate. The 3D scene uses draw-ref columns, not names.
4. `build_map_recovery_data` publishes the index and per-level payloads; its
   preview phase ([`build_map_recovery_preview`](../../scripts/webui/map/build_map_recovery_preview.py))
   publishes minimap, terrain, HLOD/streaming surface, water and point layers
   as independent evidence.
5. Sidecars after the index: encounters, Story Flow, atlas enrichment, then the
   3D builders `build_map_scene3d`, `build_map_npc3d`, `build_map_prop3d`.

Dungeons: DungeonTable `sceneId` keeps every declared scene, even with no
points; normal/hard stages share a map only when stored scene IDs agree, and
undeclared IDs create no coordinate space. Scene IDs reusing one Streaming art
scene keep separate `regionKey`s (shared preview only). Projection takes the
scene the decoded LevelConfig names before a same-name sidecar; an undecodable
LevelConfig or a map resolving to no scene stops the streaming step.

## Primary generated outputs

`webui/data/map_recovery/{index.json,maps/<levelId>.json,render/**}` plus the
sidecars `encounters/`, `story_flow/`, `atlas/`, `scene3d/`, `npc3d/`,
`prop3d/`. Payload contracts are in [`../../webui/README.md`](../../webui/README.md);
panel, layer and inspector behavior in the header of
`webui/src/features/map_recovery/index.js`; 3D renderer coverage, shading
families and performance mechanics in the header of `scene3d.js` and the
docstrings of `build_map_scene3d.py`, `scene3d_materials.py`,
`scene3d_environment.py`, `scene3d_terrain.py` and `scene3d_irradiance.py`.

`scene3d/index.json` `levelMap` aliases (from
`LevelConfig.defaultState.exportedSceneConfigPath`) let regional levels and
shared-art dungeons open one Streaming scene (`?scene3d=<level>#map`) without
duplicate files. Coverage audits live under `reports/assets/map_recovery/`.

## Evidence boundary

General:

- Coordinates and matrices prove placement, not activation, visibility,
  interactivity, or prefab identity.
- Story-to-point links need an exact trigger/action/slot, NPC attachment, or
  authored pin join. Mission context, sibling actions, filename similarity and
  proximity are diagnostics only.
- `LevelMapMark.basicData.markInstId` plus an equal decoded position attaches
  map-mark template/default visibility to an existing registry node; a subset
  with a unique `LevelShortIdTable.sceneName` join may show scene evidence.
  Unmatched marks are counted, never plotted; no live visibility is claimed.
  The annotation needs a current JsonData corpus receipt the normal export
  does not rebuild: after a client refresh regenerate the VFS audit and its
  BuffData/SkillData/JsonData gates before rebuilding Map.
- Map01/Map02 and config-proven shared scenes stitch only through published
  region contracts. Dungeons and danger maps stay independent.
- Ambiguous AssetMap collisions and missing mesh/material/texture closures
  fail closed. A streaming sidecar failure stops the map phase rather than
  substituting sparse points. Presentation fallbacks are never labeled exact.

3D scene:

- InitChunkData draw-ref columns (components 68-74, beside draw infos 8-14)
  carry per-draw material and mesh StringPathHash, submesh, flags and LOD
  bounds ([`init_chunk_draws`](../../scripts/game_data/streaming/init_chunk_draws.py)).
  Framing and hash -> path are exact; the column role is `structuralOnly`
  until a native consumer is authenticated. Path -> exported object is exact
  through asset-map Container/PathID, `conditional` through a unique name.
  Renderer Mesh/Material identity therefore needs no runtime capture; prefab
  hierarchy and component state beyond the draws remain unrecovered.
- `exact`: InitChunkData/DynamicStreaming framing (paired `fb_init_*` +
  `fb_streaming_*` draws, `fb_main_*` prefab placements and `RootComp` control
  entities via [`dynamic_scene_controls.py`](../../scripts/game_data/dynamic_scene_controls.py)),
  exported prefab hierarchies ([`unity_prefab_acl.py`](../../scripts/game_data/unity_prefab_acl.py)),
  `HGEnvironmentVolume` shapes/priority/sceneStates
  ([`environment_volumes.py`](../../scripts/game_data/streaming/environment_volumes.py)),
  foliage grid framing ([`foliage_grids.py`](../../scripts/game_data/streaming/foliage_grids.py)),
  chunk lights ([`chunk_lights.py`](../../scripts/game_data/streaming/chunk_lights.py)),
  water-volume framing and binary FBX framing ([`fbx_binary.py`](../../scripts/game_data/fbx_binary.py)).
- `conditional`: shader names/families/render state, LOD bands, HLOD tiers
  (name label) and cluster swapping by decoded HLOD links, terrain channel
  meanings, cliff weighting and splat orientation, irradiance probe reading
  (base bake only), water flow/caustic map selection, scene-state overlays
  (`MapConfig.sceneStates` index `s` joined to `InitChunkData_*_<s+1>_0`; live
  `CalculateSceneStateMask` unobserved), art-stem LOD fallbacks when prefab
  graphs are absent, CloudCard shading (name-inferred, no shader source).
  These follow endfield-noclip/kitchensink, not a native consumer proved here.
- Not reproduced: local reflection probes and the sky reflection cubemap
  (neither resolves in the export, so covered stone renders darker), the
  authored wave normal array (stand-in texture), local-light shadow maps,
  cliff cone-map parallax, water animation/refraction.
- OMV Dijiang interior (`base01_lv001`): cabins mount at authored
  `LevelMountPoint` `CabinPos` slots (direct) with a `structuralOnly` corridor
  height offset; the cabin light supplement and the atrium conveyors' speed,
  yaw, scale, count and pod rings are presentation. Recipe and tiers:
  [`map_dijiang_interior.json`](../../scripts/game_data/contracts/map_dijiang_interior.json).
- `scene3d.js` code tagged `PRESENTATION ONLY` (NPC idle arm-drop/breathing,
  robot eye blink, drone bob, per-material VFX clamps and offsets) is
  hand-tuned and never evidence of recovered animation or effect parameters.

2D render layers, one grade at a time:

- The 2D static OBJ projection still uses its name-graded Mesh relation;
  generic family matches stay preview candidates, equal-ranked distinct
  candidates are omitted rather than chosen alphabetically, and material color
  needs one unambiguous Mesh -> Material -> base texture path plus UVs.
- HLOD exports without an exact instance matrix stay diagnostic. Map01/Map02
  clusters join `InitChunkData` by exact level, HLOD level, grid i/j and signed
  cluster hash, with no name or spatial fallback; a shared regional origin is
  used only within fit tolerance. Cluster color follows one generated
  material's `_BaseColorMap` PathID (unlit base color only); missing links fall
  back to the elevation palette.
- Streaming previews state their surface grade (exact HLOD-key geometry vs
  name-matched preview) in the task column; the matrix is exact, generic Mesh
  ownership is not. Older publications need regeneration to carry grades.
- Map01/Map02 minimaps use exact `UILevelMapLoadConfig` rectangles; the point
  layer samples exact surfaces on a world-space lattice without changing
  transforms. Levels without minimaps keep an exact registry/quest point layer;
  no image-registration transform is applied.
- Terrain `_H` previews are diagnostic grayscale only: no height decode,
  world-Y scale or no-data sentinel is proved
  ([`../game_data/world_terrain.md`](../game_data/world_terrain.md)).

Water:

- The minimap water mask needs both minimap water pixels and exact WaterData
  scene evidence; flowmaps alone are not coverage. `Config_water_Map02_0`
  holds settings only (no Mesh/renderer PPtr), so it is not a geometry source.
- One `map02_lv002` volume is joined end to end: its LevelData water-volume
  row's `meshPathHash` resolves uniquely to the `WaterSurface` Mesh, whose
  vertices match the four stored points about the pivot
  ([`map_water_surface_join.py`](../../scripts/game_data/map_water_surface_join.py));
  `map_water_getmesh_native` proves `Setup` reads ID/hash/pivot/height and
  that this row takes the `GetMesh` branch (conditional initial plane Y ≈
  293.3). A saved live receipt observed the Setup -> GetMesh -> UpdataMesh
  chain, so Map draws it under `authoredWaterSurfaces` as
  `validated_mesh_only`. Later height, motion and visibility are unknown; the
  receipt history and the pending setup-position profile are in
  [`map_water_live_capture.py`](../../scripts/game_data/map_water_live_capture.py).
  Other Map02 water volumes are outside this join.

Marker eligibility, slot action bindings and carrier identity domains are in
[`../game_data/story_carriers.md`](../game_data/story_carriers.md).

### Interactive devices and facility names

[`interactive_catalog.py`](../../scripts/webui/map/interactive_catalog.py)
projects exact `InteractiveTable.objectToTemplate` keys onto registry markers;
a unique inverse `InteractiveFacWrapperTable` -> `FactoryBuildingTable.name.id`
join gives the official facility name. Ambiguity or missing text never
manufactures a name; an undecodable table publishes a diagnostic and keeps the
existing classification. Device categories (plates, locks, switches, gas/water
mechanisms, terminals...) come from bounded identifier stems and are
`structuralOnly`; they change no coordinates, ownership or Story links. The
offline detailId legend uses exact names only (Map interactive legend skill).

Story deep links (`?map=<id>&mission=<id>`) apply once when `facets.missions`
holds the mission or an unnamed `<id>d<N>` stage; named sequel quests are not
merged. Registry previews address exact world/NPC keys or script ID + slot.

## Sidecars

- **Encounters** ([`build_map_encounters.py`](../../scripts/webui/map/build_map_encounters.py)):
  from Data's last LevelData, SpawnerConfig, AtmosphericNpcData and MapConfig
  publications, gated on catalog/shard identity, source signature and native
  provenance; stale families drop out with a visible diagnostic. Placement
  joins: LevelData `sceneId` + spawner host -> one SpawnerConfig `configId`;
  enemy-group pointers -> a unique same-level `world:<levelLogicId>`; NPC proxy
  `levelId` + stored position; MapConfig `levelStrIds` for scene states.
  Unresolved pointers stay unplaced; no centroid is invented. Patrols and
  routes describe configuration, not live activation or traversable paths. An
  alternate `--export-root` requires `--game-root`.
- **Atlas** ([`build_map_atlas_enrichment.py`](../../scripts/webui/map/build_map_atlas_enrichment.py),
  `endfield.webui.map-atlas.v1`): exact trigger footprints and
  Event -> Condition -> Action summaries; world documents/narrative components
  (`componentTypeRaw == 76` -> `ReadingPopUpTable` -> Story key, bound to the
  owning `world:<typeId>` marker, never collapsed onto a nearby trigger);
  item/chest/resource yields and icons; localized NPC identities.
- **Story Flow** ([`build_map_story_flow.py`](../../scripts/webui/map/build_map_story_flow.py)):
  every mission Story file gets one tier — `exact`, `script_envelope`,
  `quest_anchor`/`chained_anchor`, `cross_level`, `non_spatial`. Step order is
  a topological sort over game-data edges plus source order; manual
  `story_order.json` order and `possiblyUnused` are ignored. Edges keep
  `source`, `cross_level_bridge` and `presentation_order` distinct. Scene
  timelines, decor and `LoadLevelSequence` pre/post states are `conditional`
  static evaluation of `MapConfig.sceneStateConditions` and LevelScript
  actions (live mask execution unobserved). Spatial sub-progress and
  nearest-neighbour refinement order stops only for display inside a proven
  quest ordinal or unordered same-level run; they never establish mission
  order. Radio triggers are joined only through reachable LevelScript/
  MissionRuntimeAsset/LevelData carriers; unreferenced rows go to
  `unusedCandidates`.
- **3D scene switches**. DynamicStreaming entity and resource-group state
  indices refer to the published scene layers. The body checks for
  `BaseGameScene` state calculation, `DynamicStreamingScene.SyncSceneStates`
  and both `UpdateStateIndex` consumers in
  [the visibility validator](../../scripts/game_data/dynamic_visibility_runtime_native.py)
  support the state handoff independently of the wider mission and streaming
  checks. A matching index establishes layer membership only. Keep activation
  `conditional` until the runtime inputs and complete gate paths are verified.
  The viewer shares the selected indices across chunks, controls, lights and
  environment volumes. Local volumes take precedence over the layer's inferred
  weather or time of day. The drawer compares consecutive control masks after
  overrides and replacement groups, so its counts describe the preview.
- **3D lighting**. Screen-space ambient occlusion, contact shadows and
  reflections are viewer approximations. Their composite samples the geometry
  buffer through a framebuffer that shares only the HDR color texture.
  Disabling writes to the geometry attachment still causes WebGL feedback.
  Interleaved VFX draws must preserve the lit program's shadow comparison
  texture. Check a shaded scene with effects for rejected draws even if its
  opaque geometry looks complete.
- **NPC 3D** ([`build_map_npc3d.py`](../../scripts/webui/map/build_map_npc3d.py)):
  exact placement from `NpcProxyTable`/registry. The v2 sidecar joins marker
  missions and phases by same-level `npcProxyId` and keeps each dialogue's
  mission. `proxyInfoData.npcId` groups alternate placements. Choosing one
  for the current step and suppressing overlapping models are preview rules,
  with runtime activation unresolved. Meshes use template joins and
  `conditional` stem-matched static bind-pose LOD meshes; stylized pawns when
  no mesh is exported.
- **Props 3D** ([`build_map_prop3d.py`](../../scripts/webui/map/build_map_prop3d.py)):
  exact registry/LevelData transforms; `exact` ModelTable/asset-map and
  `FactoryUnitConfigAsset` sub-asset joins (turrets, pylons, rope winches);
  `conditional` art-stem LODs for FBX-hosted chests/ores/devices; enemies posed
  at `t = 0` from exported FBX graphs and ACL idle clips; `structuralOnly`
  procedural shapes for VFX-only collectibles. Zipline cables place at each
  pylon's pulley ring through its exact matrix.

## Focused refresh commands

```bat
python -m scripts.webui.map.build_map_recovery_data --with-preview
python -m scripts.webui.map.build_map_recovery_preview --level LEVEL
python -m scripts.webui.map.build_map_recovery_preview --refresh-exact-fallbacks-only
python -m scripts.webui.map.build_map_encounters
python -m scripts.webui.map.build_map_scene3d --level LEVEL [--level ...]
python -m scripts.webui.map.build_map_scene3d --published-levels
```

Previews checkpoint per scene and reuse matching outputs; `--no-render-cache`
forces a rerender. Use the canonical export when installed inputs changed.
Before 3D scene/material/map work, fast-forward `tools/endfield-kitchensink`
(see `AGENTS.md`). Mission Pipeline is a standalone workflow, not a page.

## Highest-value remaining gaps

- Authenticate the draw-ref column role against its native consumer, and move
  the 2D streaming projection onto the draw-ref join.
- 3D scene: game HLOD streaming, terrain cliff weighting and `LAYER_C`
  parallax, shadow streaks on steep terrain, water shading (wave normal array
  and sector flow tiles unexported; animation, absorption, refraction; paddy
  `plane.fbx` pools), smooth `blendDistance` volume cross-fades, froxel
  local-light inscatter, scene-state irradiance bakes, reflection probes and
  the sky cubemap, noclip's three sharp cascades, mist-card wind, and the
  name-only asset-map misses.
- Dijiang interior: authenticate the corridor height and cabin light source
  natively; recover conveyor speed/count/pod geometry from the
  SplineObjectsDesc consumer.
- Replace Story Flow spatial ordering with an authored or native order join
  where one exists; recover NPC idle clips to retire the procedural idle.
- Water surface height/visibility for `map02_lv002` (setup-position capture)
  and geometry for other volumes.
- Maintained behavior-level browser coverage for map navigation and layers.

## Stored configuration notes

- Atmospheric switchers: level selection, switcher group lists and groups are
  three native dictionaries; selected switchers must resolve, and unselected
  retained ones count as unindexed, not active.
- Contingency Contract MapMark visibility inherits Activity with no extra
  fields and refuses unknown/mistyped fields; stored visibility is not a
  visible marker.
