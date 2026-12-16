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
  (base and complete state bakes), water flow/caustic map selection, scene-state overlays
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
  height offset. The cabin light supplement and pod rings are presentation.
  Join each conveyor to a unique SplineObjectsDesc in its source container
  by name and checked horizontal position. Speed, emission rate and initial
  size and yaw ranges are stored. The steady occupancy estimate assumes
  speed in metres per second, with deterministic phase and range samples.
  Unsupported profiles keep the reviewed fallback in
  [`map_dijiang_interior.json`](../../scripts/game_data/contracts/map_dijiang_interior.json).
  The normal interior uses the base irradiance grid. The complete
  `under_construction` grid has the same cell keys with different lighting.
  Publish each grid separately, including the fine cells. Select a variant
  only when all its state names are active and the match is unique. Otherwise
  keep the base. Discard pending uploads on a state change.
  The `ship` bookmarks reposition the normal 3D camera, preserving scene
  state, filters and flight speed. Mount each cabin's console separately at
  `mainInteractiveSpawnInfo` through the same transform as the room.
  Cabin `npcAttractPointData` marks possible destinations. It does not assign
  engineers. Only authored unscoped ambient crew supplement the selected
  story layout in missions, without adding conversations.
  The camera minimap uses the atlas quarter-turn for positions and headings
  (right is Unity +Z and down is Unity +X). The shipped PNG already has
  that orientation. Apply no second rotation to the image.
  Each opening has a local preview switch. Group overlapping static and
  interactive leaves, keep the fixed frames and resolve the grow and clue
  doors through enabled template variants. Split moving machine batches by
  fixture so stopping one machine leaves its neighbour running.
  The manufacturing preview selects exactly one renderer ancestor branch
  (`VFX_Working` or `VFX_Shutdown`) and parks the rail in shutdown.
  Occupancy, switches, open grow covers and soft cabin fill are preview choices.
  Meeting-room equipment uses the ModelTable prefab transforms and
  renderer material slots at unambiguous WorldEntityRegistry poses.
  The portal bands share the active loop's local Z rotation, conditional
  on the exported whole-turn Euler curve. The shop's four housing and
  crate slots are separate from its base. For the flattened clue cards,
  `s_fx_gonggaoban_801.fbx##plane001` has an ambiguous submesh name.
  Match the clue prefabs by material and require one shared mesh PathID
  and one OBJ. The ECS draws retain their original poses and materials.
  Camera presets follow the art in `SpaceshipClueDataIndex2IdTable`
  order. Repeated cards do not establish a player's clue inventory.
  The upper deck and helm use the separate unsuffixed
  `s_fx_gonggaoban.fbx##plane001`. Its monitor_1101 draw joins the
  ship_monitor_01 prefab by material. Check the shared mesh against
  ship_monitor_03 and accept only a unique exported OBJ. The local
  half extent of 0.05 on each in-plane axis reproduces the monitor
  bounds under the paired ECS transforms. This is a conditional mesh
  identification. Keep each layer's original material, pose and state
  control, including for signs using the same ECS mesh path.
  The two `fangkuai` emitters in `clue_wall_2503` run at one tenth speed.
  Integrate the stepped X velocity through its half-cycle reversal. Random
  sampling of the extrema produces jumps. White panels belong to the
  `T_fx_UI_2520_UI` art. Ring mode 2 keeps the single-burst circles alive
  across lifetime wraps. The stone sheet selects a constant random frame
  per particle while smoke advances through the sheet over its lifetime.
  The teleport postmodel uses separate body slots, glyphs and display.
  `scene3d_rigid.py` checks OBJ vertex order against Animator geometry,
  binds unit-weight clusters and matches open-idle curves by path CRC.
  The stone and glyphs share a rig independent of the holographic rings.
  The authorized and activated references show mutually exclusive ring pairs.
  Match shouquan and yunzhuan geometry, triangle indices and UVs in the
  effect Animators before reusing the standby meshes. Follow the active
  material connections and A_campfire_using scale and rotation tracks.
  Switch both bands together on the fixture. The preview does not infer a
  trigger radius, transition, ground effect or live unlock state.
  The manufacturing gripper inherits the carriage travel. Both use linear
  interpolation of selected channels, conditional on the open-idle state.
  For exterior satellites validate the FBX Root and mesh pivot and the
  looping AnimationClip's pair of linear Z keys before rotating. Reflect
  the rate once and include the swept radius in streaming bounds. Only
  enabled Lit emissive animations drive warning lights. The sampled phase
  at entry and synchronization between objects remain conditional.
  Planet particle visibility includes both scaled polar sheets at sky
  distance. The local billboard follows the emitter rotation. Merge
  ParticleSystemRenderer and MeshRenderer draws by signed order and
  render queue, keeping the original emitter index for deterministic seeds.
  Single-slot PauseUntilReplaced bursts restart at the emitter duration.
  The polar mesh and raid glow use the OBJ `#@color` alpha at the perimeter.
  The glare uses the enabled mode-zero VFXBillBoard joined by serialized
  file and local GameObject ID. Its Euler offset follows camera rotation.
  Center the polar angle at half a turn, wrap its derivatives before UV
  rotation and tiling, and keep the planet effect's channel-specific HDR
  gain through premultiplication. A missing blend or distortion texture
  must defer the layer, as a white fallback can saturate it. Select the
  planetary surface mip from angular footprint and incidence while point
  sampling the cloud atlas. Dijiang's PlanetBillboard rotation and cloud
  speeds are both zero.
  The default Dijiang preview compresses the ray-traced planet's highlights
  before compositing the polar layers. This is a presentation choice.
  The planet and helm close-up stops expose the uncompressed 100% view
  and can dim or hide the planet independently of the effect.
  In `P_fxmap_base01_lv001_planetcorrode_01`, saved GameObject activity
  enables the `highlight (1)` billboard and disables the offset `holo`
  particle. Respect this state before collecting renderers and emitters.
  Renderer enablement and LOD membership alone admitted a second flare.
  Later scripted changes to this saved state remain unverified.
  In the preview, integrate the inner ring's flow and displaced red mask
  together at nine points per pixel. This reduces aliasing at oblique
  angles without changing the material's UV speeds or distortion strength.
  For the weekly raid and room consoles, `scene3d_model_effects.py` reads
  the root ModelView starting states through the native-gated decoder.
  The raid entity supplies the pose for `P_fxint_l_interactive_base01_dungenportal_801`.
  Its visible effects are animated mesh layers. Preserve coincident cards
  and signed renderer sorting order before queue and distance. Otherwise
  the bright backing obscures the portal interior. An invisible aperture
  writes stencil for the depth-independent tunnel and backdrop. The shaded
  HDR pass samples the composited scene for masked RGB refraction.
  The resting console effect attaches to a unique active `Effect` transform.
  This is a conditional preview of initial states. Trigger transitions,
  runtime timing and a pixel match to the client remain unverified.
  The conveyor bounds cover the entire vertical
  sweep so a cached visibility test cannot strand a moving crate offscreen.
  Standalone draw diagnostics from incomplete walks may guide visual checks.
  They cannot certify a session, a live save, or the native mount transform.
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
  `story_order.json` order and `possiblyUnused` are ignored, non-playback
  wrapper edges (`Preload*`, `Unload*`, `Stop*`, `Cancel*`, `Clear*`) and
  cross-mission `direction == "context"` shell rows are excluded, and variant
  sub-mission Quest DAGs (`<id>d<N>`) are ordered as contiguous blocks spliced
  at their parent quest host rather than interleaved by DAG depth. `TpForLs_<scriptId>_<uid>`
  teleport arrivals resolve condition bindings against `<scriptId>` rather than
  `subDataParentId`. Trigger, envelope and quest-anchor dialogue placements with
  an on-level `DialogTree` (`dialogType == 2`) refine their display pin to the
  authored stage actor centroid (preserving `triggerPosition` and `conditional`
  display-order boundaries). In 3D on non-terrain levels, `sampleGroundY`
  samples local floor-slab tops (never exterior chunk minimum Y) and indoor ship
  step framing clamps camera distance/height inside room bounds. Edges keep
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
  `conditional` stem-matched LOD meshes, with a pawn when no mesh is exported.
  A proxy's registry `segmentIdGlobal` is also its owning LevelScript key.
  Mission sub LevelData (`<level>_lv_data_sub_(mission_)?<mission>.json`)
  lists those keys, so `subDataMissions` joins placements with no extension
  row to the mission view, for example Perlica and Xaihi in `e1m10`. The
  dictionary child codec is unproved; the key is an exact u64 match inside
  the same level's file. Level defaults also live in mission sub data, so
  this neither hides nor adds free-roam placements. Free roam keeps a
  mission-tagged proxy only when an extension row gives it a dialogue with
  no mission, such as Akuiduo's `dlg_db01m1_2` default chat.
  Story triggers in a proxy's own LevelScript give `scriptScenes`. A step
  preview prefers that placement, so `e1m10` shows Perlica's bridge
  placement for `dlg_e1m10_6`/`_7`. Her first placement is the start of
  patrol 20003 in the same sub data; its yaw faces the first leg toward the
  bridge. The viewer draws the start pose, not the walk.
  Dialogue placement is in the DialogTree, not the proxy: rotate each
  `privateActors` local transform by `derivedData.rootRot` and add `rootPos`,
  admitting only on-level dialogue keys (markers, proxies, same-level
  `story_flow` steps within `worldBounds`) and preserving reviewed
  `speakerPreview` camera overrides.
  Perlica's `dlg_e1m10_4` actor lands exactly on proxy `e1m10002` and her
  `dlg_e1m10_5` actor on the last point of patrol 20003. Per-line
  `montageDesc` tags name the dialogue pose. Their tag IDs differ from the
  MontageNew records, so resolve each `(template, tag)` loop clip by name
  inside the character's own folder (or `virtual/` subfolder) as `conditional`.
  On Dijiang, join each complete atmospheric key through
  `AtmosphericNpcActiveSwitcherDataTable` and check its normal group against
  `AtmosphericNpcSwitcherDataTable`. Never merge these groups by distance.
  Before `e1m9` completion the normal group is 001, then 002 until
  `e12m5` completion, then 003. Evaluate the serialized predicates using
  Map Story Flow's conditional series-order preview. A selected mission
  is still processing. Side stories do not establish main story progress.
  The unscoped preview uses 003, consistent with the retained ring and
  lounge walk. Do not infer a live save or activate custom groups from it.
  For example, the recorded root for `npc_tpl_lady_efpolice_a_02` matches
  the v1d6 placement. Its introduction2 loop agrees with the face axes.
  The nearby v1d0 chesthugging2 placement belongs to a different group.
  Keep entity scale alone for Dijiang crew. Applying prefab variation
  displaces head mounts and disagrees with the unit-length body axes.
  Join EnvTalk by exact same-level cluster membership in
  `AtmosphericNpcClusterDataTable`. Follow `useMultipleEnvTalks` and preserve
  the alternatives. A cluster slot does not prove individual speaker identity.
  Keep direct proxy, lazy-destroy and mission-specific proxy extension
  bindings separate. Only show published conversations in scope. Match
  EnvTalk audio by line index and ID together because one ID can repeat for
  every line. A nearby marker and its excerpt are UI choices, independent
  of the runtime trigger distance, weights and cooldown.
  Retain the exact atmospheric placement's `templateDataId`
  and `defaultMontage`. Resolve a unique GameplayTag in the complete
  CommonForm MontageNew set and require a compatible template family,
  single AnimationClip by `clipInfo.name`, matching duration and a supported
  non-mirrored loop. Keep the result per proxy. Proximity, facing and shared
  templates do not assign a gesture. The camera matrices from the ring
  walkway and lounge grade captures project these proxies onto the figures
  seen thinking, whispering, kneeling and holding a pad. This checks the
  visible pose class without identifying the frame, live provider or phase.
  The kneeling pilot uses the authored bandage loop even though the scenery
  could suggest a repair animation.
  `npc_idle.py` uses the synchronized ACL body and transform buffers.
  RootT is a normalized centre of mass. Using bind hip height as a pivot
  and scale approximates the Avatar solve. Match targets by side before
  the Unity-to-viewer reflection. Keep wrist rotation, finger pivots and
  knee poles. Drive the upper chest, neck and clavicles with the unlocked
  Spine2 track when available. Use that same track for the shoulder origins
  in the arm solve. A pelvis-only estimate can put the seated wrist inside
  the minimum reach of the arm and separate the collar from the mounted head.
  Determine elbow side from the bind shoulder. The fistangry and pad count
  loops move a posed shoulder across the root plane while the same hand
  target remains active. Inferring side each frame flips the elbow pole.
  Solve forearm rotation relative to the posed upper arm. Rotating directly
  from bind to goal is unstable near a fully reversed forearm.
  For verified sit loops, use the Spine2 pivot to translate the lower torso
  while preserving RootQ. The seated centre of mass includes the raised legs.
  Using it directly for the hips lifts the lap through the hand targets.
  Measure both hand gaps separately. A penetration check alone accepts
  hovering fingers. For a steady hand close above the lap, npc_lap.py
  projects weighted hand vertices onto posed thigh triangles and feeds a
  constant vertical adjustment back to the arm solve. Record the preview
  offset per outfit and side. Use the smallest safe sampled adjustment across
  displayed LODs and leave raised hands alone. Preserve finger influences for
  seated, pointing, fingertip contact and fist loops. These are conditional
  preview choices. They do not establish the Avatar mass or contact solver.
  Inherit each thigh and calf solve on its twist descendants
  to keep weighted trousers with the limb. Elbow bend, lower torso, textile
  fill, phase and resampled matrix interpolation remain approximate.
  No automatic head oscillation or breathing is stacked on the sampled
  pose. Use a static reference for an unresolved atmospheric default.
  For a supported loop, sample the baked head and rigid attachment tracks
  on the same normalized clock as the body. Match the unlocked head mounts
  to the exported inverse bind pose. The face, hair, ears and eyewear move
  as one rigid group. A pad or spanner belongs to the dynamic entity of
  the matched montage. Check its accessory hash, GUID, local transform and
  per-LOD bindings before drawing. Entry and exit events, finger contact,
  gaze and face deformation remain unresolved.
  The Dijiang template pass uses the matching AvatarMesh slots and
  PrefabInfo material codes before falling back to stem candidates; duplicate
  `Material` object names across bundles disambiguate by matching their
  resolved base-texture stem against the material stem.
  CharacterNPR cloth and hair use the Lab recovered packed channels
  (metal, specular mask, shadow mask, smoothness) and split hair normals
  (RG diffuse, BA specular). Skin the OBJ tangent with the vertex (including
  when baking Y-up `posed/` OBJs from FBX clusters) and keep the exported
  handedness. Sort character draws by blend class and `m_CustomRenderQueue`
  (`2000` skin/face -> `2015` brow/iris -> `2450` cutout cloth/hair -> `2985`
  `*_hairt_*` child hair -> `3000` transparent cloth). Brow and iris draws
  with `_PreZStencilRefOption & 16` set stencil bit `16`; `_DRAW_UNDER_BROW`
  opaque hair tests `NOTEQUAL 16` and its `*_hairt_*` child pass tests
  `EQUAL 16` with `ZTest Less` and `_HairBrowMask` alpha gating so eyebrows
  and eyes remain visible under feathered bangs without forehead holes.
  Enabled `_MATCAP_ON` iris materials apply centered refraction parallax and
  spherical `_MatcapTex` reflections. Read `_Cull` before legacy `_CullMode`
  and preserve authored `_Cull` on actor hair; restrict front-face-culled
  `CharacterOutline` (`ZTest Less`) to closed single-sided (`_Cull == 2`,
  non-child, `CharacterOutline` not disabled) actor/major-NPC surfaces so
  double-sided (`_Cull == 0`) open jackets and linings never draw back-face
  outline blotches. Keep `_ALPHABLEND_ON` materials with `_SurfaceType == 1` or
  `_DstBlend >= 5` in `alphaBlend` even when `_ALPHATEST_ON` supplies a low-alpha
  depth-write discard threshold (sheer aprons, veils, and gradient stockings).
  Exclude `_hs_` head-shadow proxy meshes from actor draws,
  and evaluate non-advanced `_SILK_STOCKINGS` view-angle sheer edge tint and
  tangent-anisotropic specular lobes on clothed legs. For Y-up actor FBX rigs,
  evaluate `IK_Hand` wrist rotations, all 30 finger joints, outboard akimbo
  elbow poles, and up to 52 weighted sleeve, collar, cuff, elbow-corrective,
  twist, and coat/hair ACL helper tracks per template so off-shoulder jackets
  and folded sleeves deform without tearing. The regular cloth ramp uses GGX distribution
  and nonmetal roughness. Hair with a split normal and no stroke offset uses
  two strand lobes and alpha-weighted tints. Use linear ramp samples.
  The scene light drives the face SDF in the sampled Dijiang gameplay mode.
  The renderer axes follow the same head track as the geometry. Resolve
  skin rim, shadow LUT and view-shifted highlights independently. The
  highlight sampler yields to cloud shadows and triplanar masks.
  Iris variants can share a base map
  while supplying different tint, highlight and scattering colors.
  Keep forward CharacterNPR pixels out of the viewer's deferred scene AO,
  contact shadow and reflection composite while retaining their depth.
  For Dijiang modular skin and regular cloth with the required maps,
  apply the captured shared CharacterNPR lighting terms before local lights
  and fog. The generic indoor fill remains a fallback. Exposure and local
  lighting remain approximate. The
  walk lacks an authenticated draw-local copy of the bound character
  shadow texture, so the preview uses the unoccluded character endpoint and
  scene shadows. Rigid hair uses the head basis conditionally where the
  indirect renderer payload is unavailable.
  Apply diffuse and specular ramps only with enabled material slots.
  For modular accessories, follow visible PrefabInfo accessories to a unique
  matching accName and validate the per-LOD mesh and material path hashes.
  The frame and transparent lens can have different slots and share another
  body type's material family. Draw alpha-blended lenses after opaque parts.
  Unsupported rigs keep the original preview. Full-body retargeting and
  runtime controller state remain unresolved.
- **Meeting room introduction**. `map_story_anchors.json` pairs an otherwise
  unplaced exchange with a unique quest point and a registry speaker on the
  same level. For `misc_dlg_e1m10_2d7`, use the position of the enter-room
  objective and face the room's Seraph proxy. This is a conditional view
  with no assertion about trigger geometry, proxy activation or quest timing.
  A speaker match must respect both singular and plural marker mission IDs.
  The a1m10 bridge pin cannot establish a location for e1m10.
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
- For lighting comparisons, pair an unmoved outdoor reference with a repeat
  and a nearby shadow or indoor view. Compare deferred inputs and output
  separately from the HDR scene, bloom, grading strip and presentation.
  A draw belongs to the interval before the closing Present. Require matching
  shader bytes, call, views and draw-local payloads before using its values.
  Candidate binding shapes and frame-end texture contents alone cannot
  establish shader identity, scene activation or volume ownership.
- 3D scene: game HLOD streaming, terrain cliff weighting and `LAYER_C`
  parallax, shadow streaks on steep terrain, water shading (wave normal array
  and sector flow tiles unexported; animation, absorption, refraction; paddy
  `plane.fbx` pools), smooth `blendDistance` volume cross-fades, froxel
  local-light inscatter, sparse scene-state irradiance patches, reflection probes and
  the sky cubemap, noclip's three sharp cascades, mist-card wind, and the
  name-only asset-map misses.
- Dijiang interior: authenticate the corridor height and cabin light source
  natively and verify the conveyor speed units, emission timing and pod
  geometry against the SplineObjectsDesc consumer.
- Replace Story Flow spatial ordering with an authored or native order join
  where one exists. Recover humanoid controller state and body motion beyond the sampled NPC hand targets.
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
