# Map page recovery

## Purpose

Map publishes level/task navigation, exact and bounded spatial evidence, Story
links, and independently selectable render layers. It does not turn proximity,
shared script context, or available assets into ownership.

Update badges in the navigation summarize a map group, while the detail
comparison uses only the selected physical variant/file. Sibling variants keep
their own badges and comparisons. Registry changes are keyed by entity ID and
full script identity (including slotId), rather than enumeration position;
inserting or reordering an entity cannot create changes in its neighbors.

## Inputs and recovery flow

The floating control panel retains its position, resized dimensions, collapse
state and body scroll across map switches and filter renders within the page.

1. Tables and registries establish level ids, regions, quests, missions, map
   art, and exact authored points. Every level is recovered the same way
   through the `WorldEntityRegistry` id encoding
   ([`build_map_recovery_data`](../../scripts/webui/map/build_map_recovery_data.py)).
2. Story/LevelScript recovery contributes only evidence-typed trigger, radio,
   reading-point, and NPC-proxy links.
3. AnimeStudio maps and converted Mesh/Material/Texture2D outputs provide asset
   identity. `recover_map_streaming_instances` streams installed
   `InitChunkData` and recovers exact matrices. Its level/HLOD/grid/cluster
   hash join gives exact HLOD Mesh identity; its generic entity-name to Mesh
   family join is a preview candidate. The 3D scene task
   (`build_map_scene3d`) does not use names: it reads each entity's
   InitChunkData draw-ref columns (see Evidence boundary).
4. `scripts.webui.map.build_map_recovery_data` publishes the index and
   per-level payloads; its preview phase
   ([`build_map_recovery_preview`](../../scripts/webui/map/build_map_recovery_preview.py))
   publishes minimap, terrain, HLOD/streaming surface, water, and point layers
   as independent evidence.

DungeonTable's exact `sceneId` references retain every declared dungeon scene
in the Map publication, including scenes without recovered registry or Story
points. Point counts do not determine whether a dungeon has a map. Each scene
keeps its own payload and streaming source; normal/hard stages share a map only
when their stored scene IDs agree. Undeclared scene IDs create no synthetic
coordinate space, and empty point arrays remain empty.
Distinct standalone dungeon scene IDs also keep separate `regionKey` values when their
LevelConfigs reuse the same Streaming art scene. That source-art relation can
reuse a preview, but never stitches their tasks, markers, or map selection.
Standalone projection selects the Streaming scene explicitly named by
LevelConfig before a same-name sidecar: another level may use that name for a
different art scene. Missing declared art stays unavailable rather than using
the colliding sidecar. Map01/Map02 member sidecars retain their separate exact
HLOD key/member-suffix partition.
Scene selection reads the decoded LevelConfig (through the export's StringPool),
not its bytes; an undecodable LevelConfig, or published maps resolving to no
scene at all, stops the streaming-instance step with the failing map named.

## Primary generated outputs

`webui/data/map_recovery/{index.json,maps/<levelId>.json,render/**}`; the
payload contract is in [`../../webui/README.md`](../../webui/README.md) and the
panel, layer, and inspector behavior in the header comment of
`webui/src/features/map_recovery/index.js`. A 2D / 3D switch on the page
keeps the 2D map as the default; the 3D scene viewer (`scene3d.js`,
`?scene3d=<level>#map`, the URL form of the 3D state) reads
`webui/data/map_recovery/scene3d/{index.json,<level>/index.json,<level>/chunks/<x_z|global>.json}`
and streams 128 m cells with per-renderer LOD bands, HLOD clusters swapped
by the level's HLODInfo links (StreamingChunkData key `0xff000000` coded
Int4, `chunk_properties.hlod_links`, after noclip `hlodLink`; instance keys
`hp` parent cluster id, `hc` published child count; dung02 31895 links,
1132 clusters; a cluster hides once every child is loaded and a child hides
while its parent is loaded and a sibling is not, with the viewer's cell
streaming plus an HLOD0 ring standing in for the game's HLOD streaming), shader
families, a 128 m terrain heightfield tier plus the 64 m leaf tier swapped in within 256 m of the camera, each with baked linear albedo and the baked `N` page (world normal, roughness, occlusion)
(`<level>/terrain/`, `scene3d_terrain.py` over `terrain/pages.py`); leaf tiles
also carry the close-up material layers after noclip terrain.wgsl
`detail_surface`: `_S` control and `_T` tint cores (`<key>_s.png`, `<key>_t.png`),
per-8 m-cell layer ordinals from `terrain/splatindexmap.tga` (row `cells`; the
exported PNG is vertically flipped, checked against `sectorSplatInfo`, 244/256
tiles), and the `Layers/LAYER_{D,N}_<t>` BC7 mip chains (512 down,
`terrain/layers/*.bin.gz`, uploaded raw through `EXT_texture_compression_bptc`;
triplanar, height-blended, tint, puddles, faded out 96-144 m; no deformation).
Leaf tile JSON `cliff` carries the `_C` cliff-index core (noclip
`_CliffIndexAtlas`, 34 x 34 R8G8 with a 1-texel border, unpacked by noclip;
32 x 32 layer ordinals x 4 over 2 m texels, rows +Z, in 99.7 % of dung02
texels one of the 8 m cell's four ordinals, the one `_S` favours): on faces
steeper than ~37 deg (|n.xz| 0.6-0.85 ramp) the blend collapses onto that layer
so top-down 0.5 m splat weights stop streaking down cliffs; native weighting
and the `LAYER_C` cone-map parallax stay unproven/undrawn (`conditional`).
Dark streaks on shaded cliffs in screenshots are sun-shadow-map leaks, not
texture stretch (albedo mode shows the triplanar layers clean),
the default phase's `rainConfig` wetness on every lit and terrain surface
(index `environment.phases[].rain`, after noclip environment/wetness.ts and
frame.wgsl `rain_wet_surface`: porosity darkening and smoother roughness
within 100 m, far wetness beyond; no rain occlusion map, so everything counts
as open sky; standing water stays off because the Wuling ripple threshold is
0), the
Global chunk's water surfaces (InitChunkData component 30 plus the
entity's StreamingChunkData mesh/WaterConfig Asset properties,
`streaming/chunk_properties.py`; `index.water`/`waterConfigs`, drawn as flat
sky-reflecting tinted surfaces; `index.waterGlobal` adds the level's
Global_Water_Config flow map and caustic map (picked by sector paths naming
the level, conditional), which the viewer uses for flow-map foam and
caustics on the water body after noclip water.wgsl, frozen at time 0; paddy
configs have zero foam/caustic opacity; wave normals follow noclip's two-layer
wave_taps/reoriented blend with WaterConfig tiling/strength/distance fade, but
both layers sample the one exported stand-in `T_water_normal02_WN` because the
config's `normalMapArray` Texture2DArray is not exported (rechecked
2026-11-25: dung02's PathID 0x22C6CC24A6ACA7D0 resolves to no Texture2D and
the export has no Texture2DArray class), evidence
`waterWaves` conditional) and an
endfield-noclip-style environment (details in the
`build_map_scene3d.py`, `scene3d_materials.py` and `scene3d.js` headers);
shader names, families, LOD bands and HLOD tiers are `conditional`. The sun
is noclip's default profile; diffuse ambient is the level's baked irradiance
volume (`scene3d_irradiance.py` + `scripts/game_data/irradiance_cells.py`:
`raw/IrradianceVolume/PC/<level>/v3` cells and L1 probes read after noclip
`irradiance.md`; the coarsest level, 8 m probes, as one static grid
`<level>/irradiance.bin.gz`, plus levels 1/0, 2 m / 0.5 m probes, as per-cell
blocks `<level>/iv/<ivLevel>_<x>_<y>_<z>.bin.gz` that the viewer copies into
camera-centred clipmaps of 4x2x4 / 2x1x2 cells, where present probes replace
the coarser level; base bake) blended with `_IVDefaultSH` from the
phase (`customIVDefaultSH` or `skyAmbientSH` x `skyDirectIntensity`) as noclip
`ambient_irradiance` does, falling back to ShadeSH9 of the phase's
`skyAmbientSH` x `indirectDiffuseFactor` without a volume; specular is a
sky-SH reflection term along noclip's roughness-bent vector, weighted by Karis'
analytic environment BRDF x Lagarde specular occlusion x
`indirectSpecularFactor` and scaled by noclip's `reflection_normalisation`
(local irradiance against the sky-SH luminance); diffuse ambient uses noclip's
multi-bounce occlusion fit on the map occlusion scaled by the material's
`_OcclusionStrength` (`mix(1, map, strength)`, noclip mesh.wgsl; `exact` float,
without it two-basemap stone with strength 0 lost all ambient and rendered black) (no reflection probes: the dung02 asset maps list
no `reflectionprobedata`, and the phase's `skyConfig.reflectionMap` cubemap
PathID is absent from both asset maps; the export has no Cubemap class), with a two-layer sun shadow map
(80 m sharp + 800 m far, reduced from noclip's cascades; casters are
selected per layer against that layer's light frustum, so objects outside
the camera view still cast, at the LOD the camera would pick; off-screen
casters follow noclip mesh-selection.ts: culled below 16 px as if on screen
or beyond the layer's caster distance (160 m sharp, 800 m far), and only
those still 16 px after the 0.1 caster priority start a mesh download, so a
top-down view loads ~1500 meshes instead of ~2300); fog comes from the level's
name-matched `Env_<level>_*` phases (`scene3d_environment.py`, atmosphere
plus two-layer height fog as noclip packs them, with the volumetric medium's
first `volumetricFogDistance` metres integrated analytically in place of
froxels, so the phase's raw inscatter colour only tints the ray beyond it;
`conditional`, the HUD picks the phase or the default fog). FogSimple /
CloudCard mist cards follow noclip `fs_mist_card` (material `mistCard`:
`_NoiseTex` break-up and wind gust, sun-lit `_LightFactor` / `_IndirectColor`,
Fresnel; wind frozen at time 0, no soft depth blend). HGRP/CloudCard skybox cards
(dung01's cloud cylinder; its `Buttom` card is the only "ground" under the
floating platform, which has no Terrain folder) draw `_CloudMap`: alpha is
coverage, red ramps `_ShadowsColor` -> `_HighlightsColor` times `_BaseColor`
(name-inferred, conditional: no shader source or noclip port). Frame cost:
with the WebUI debug toggle on (`body.show-debug`) the 3D HUD adds CPU ms of
the last redraw, GL draw calls and GPU ms (EXT_disjoint_timer_query_webgl2
when exposed); `WebUI.mapScene3d.bench(n)` redraws the current view n times
and returns wall/CPU/GPU ms, select and shadow ms, calls and FPS, and
`BENCH=30 VIEWS=views_perf.json node shoot.mjs <dir> <tag>` (scratch
`assets/map3d`) logs it per view (`bench(n, true)` / `COLD=1` redraws
both shadow layers every frame). The far shadow layer is cached: it is
redrawn at once only when its snapped matrix, sun or canvas height changes;
quantised view direction (0.25 rad), camera cell (8 m) and newly streamed
content refresh it at most once a second (every 4 s while chunks, meshes or
uploads are still pending, since each cold far redraw costs 20-45 ms), and a pending refresh is caught up
by an idle redraw that does not bump the content generation; the
sharp layer reuses a padded caster list per 4 m cell and 0.1 rad heading,
its centre snaps to 4 m (radius padded by half the snap) and it is redrawn only when its matrix or caster
list (content generation, sun) changed; opaque batches are
sorted by material and rebound only on a material change; selection rejects
whole chunks by a bounding sphere, then tests 32 m instance groups
(bounding spheres built when the chunk loads) as outside, wholly inside or
partial, so only instances in partial groups run their own frustum test,
in unchanged order; it reads per-row material flags and batch
keys resolved once when the chunk loads; each selection (main view,
sharp casters, far casters) packs its instance matrices into one reused
array and one GPU buffer, and draws re-point the instance attributes at an
offset instead of uploading per draw. Mesh OBJ files are fetched and parsed
in a two-worker pool (worker source is `parseObj` itself, typed arrays
transferred back; main-thread parse is the fallback); the worker interleaves
position/normal/uv into one 32-byte-stride vertex array, and mesh and texture
GPU uploads wait in a queue that frame() drains for at most 4 ms per frame
(at least one upload), so a burst of finished fetches no longer stalls one frame;
terrain layer arrays queue one job per layer and the irradiance volume one
job per ~2 MB z slab after allocating storage, and `status().stalls` (debug)
records the longest main-thread step per load stage (level index, chunk JSON,
chunk prepare, upload, select, render); `status().slowRenders` lists
redraws over 30 ms as [ms, select ms, shadow ms, calls, new textures, meshes]. The level index (3.4 MB for
dung02) is fetched and parsed in a one-off worker that posts the meshes and
materials tables back in 400-row slices, so no main-thread task parses the
whole file. Draw selection finds a batch through a per-level interned
key id and a per-call stamp (no string-keyed Map per call), and each prepared
row caches its mesh entry. The HUD resolution select (100 /
75 / 50 %, kept in localStorage `ms3d.resScale`, also
`WebUI.mapScene3d.setResolutionScale`) scales the drawing buffer. The
volumetric-fog range is evaluated in closed form (exponential line integral
of the two height-fog layers, constant light along the ray) instead of a
12-step march; same-view shots differ by at most 14/255. Generated audits and changing coverage live under
`reports/assets/map_recovery/`.

## Evidence boundary

- Coordinates and matrices prove placement, not activation, visibility,
  interactivity, or prefab identity.
- InitChunkData draw-ref columns (components 68-74, beside draw infos 8-14)
  carry, per renderer draw, a material and a mesh StringPathHash plus submesh,
  flags and LOD bounds
  ([`init_chunk_draws`](../../scripts/game_data/streaming/init_chunk_draws.py)).
  The framing is exact and every hash resolves through the installed
  StringPathHash catalog to one asset path (exact); the column role is
  `structuralOnly` until a native consumer is authenticated. Asset path ->
  exported Mesh/Material is exact through the asset map Container+Name/PathID
  and `conditional` through a unique exported name. This supersedes the earlier
  conclusion that streamed entities carry no prefab/asset column: renderer
  mesh and material identity no longer needs a runtime capture, while prefab
  hierarchy and component state beyond the draws remain unrecovered.
- Story-to-point links require an exact trigger/action/slot, NPC attachment, or
  authored pin join. Mission context, sibling actions, filename similarity,
  and proximity are diagnostics only.
- Exact `LevelMapMark.basicData.markInstId` plus an equal decoded position
  attaches authored map-mark template and default-visibility data to an
  existing `WorldEntityRegistry` node; a narrower subset with an independent
  unique `LevelShortIdTable.sceneName` join may show authored scene evidence.
  Registry-only annotations claim no scene from the registry's id bucket.
  Unmatched marks are counted, never plotted by group key, and no live
  visibility or discovery is claimed. The annotation needs a current JsonData
  corpus receipt that the normal WebUI export does not rebuild: after an
  installed-game refresh, regenerate the VFS audit and its BuffData, SkillData,
  and JsonData corpus gates before rebuilding Map if the receipt no longer
  matches the exported JSON bytes.
- Map01/Map02 and config-proven shared scenes stitch only through published
  region contracts. Dungeons and danger maps remain independent.
- Minimap, elevation, material surface, water, and point samples retain their
  own provenance and visibility controls.
- Ambiguous AssetMap collisions and missing mesh/material/texture closures fail
  closed. Presentation fallbacks must not be labeled exact game rendering.
- A streaming sidecar failure stops the canonical map phase instead of silently
  substituting sparse points.

### Interactive devices and facility names

[`interactive_catalog.py`](../../scripts/webui/map/interactive_catalog.py)
projects the maintained `game_data.interactive_binary` reader's exact
`InteractiveTable.objectToTemplate` keys onto registry-backed markers. A
unique inverse `InteractiveFacWrapperTable.interactiveTemplateId` join to
`FactoryBuildingTable.name.id` and the CN/EN text tables supplies the official
facility name. Ambiguous wrappers or missing text never manufacture a name;
an absent or undecodable InteractiveTable publishes an unavailable catalog
diagnostic and leaves the existing marker classification in place.

Pressure plates, energy locks, switches, repair/purification devices,
barriers, water/gas mechanisms, terminals, guide objects and facility families
use bounded identifier stems for presentation categories. These categories
are `structuralOnly`, independently of the `exact` template and name joins.
They prove neither runtime state nor interaction availability. Object-specific
stems take priority over generic template families; a gas-core template keeps
its more specific category. Unclassified objects retain the generic bucket.
Classification never changes coordinates, mission ownership or Story links.

Story links into Map with `?map=<id>&mission=<id>`, built from
`index.json` `maps[].missions` plus authored `*d<N>` runtime sub-missions declared by `mission/*.json`. The mission is applied once when the
map's `facets.missions` contains it or an unnamed `<id>d<N>` runtime stage (promoting a zero-point parent entry to its single populated stage, and including unnamed `<id>d<N>` stages in parent-mission scope without merging independently named sequel quests); otherwise the default mission stays.

The payload carries localized category labels and glyph keys in its facets,
per-marker `interactive` identity metadata, and shared source links under
`interactiveCatalog`; source files are expanded in the inspector only when
needed. The offline detailId legend consumes exact official names, never
promotes a category label to a recovered object name, and is regenerated with
the Map interactive legend skill.

The legend distinguishes plotted counts from catalog totals. A separate
floor-hidden count applies the same type, Story, map-mark, mission and NPC-phase
filters before testing floor visibility; its action reveals only floors of
otherwise eligible points. Mission-owned points retain their existing floor
bypass. A partially selected parent selects its whole group when clicked.

Registry previews use the placed identity as well as the file URL: world and
NPC keys address their exact dictionaries, while script identities match the
global script ID and slot together. Selecting another point in the same file
must update the focused row, and an earlier asynchronous response must not
replace it. Opening the registry without an entity shows its inventory summary,
not a missing-identity error. An explicit identity without a match still fails
closed.

### Render layers, one grade at a time

- The 2D static OBJ projection still uses its name-graded Mesh relation;
  generic Mesh family matches there remain preview candidates even with a
  unique name and exported PathID. Moving it onto the draw-ref join is queued. Equal-ranked distinct source/offset/PathID candidates are omitted
  instead of chosen alphabetically. Material color requires one unambiguous
  Mesh -> Material -> base texture path plus UVs.
  The earlier prefab-selection capture plan (streamed entity id plus selected
  prefab root at creation) is no longer needed for renderer Mesh/Material
  identity, which the draw-ref columns carry statically.
- HLOD exports without an exact instance matrix remain diagnostic only (the
  inferred grid fit publishes its coverage, and an under-determined fit
  publishes no background). Map01/Map02 clusters join their `InitChunkData`
  matrix by exact level, HLOD level, grid i/j, and signed cluster hash;
  unmatched or non-unique rows are omitted with no name-prefix or spatial
  fallback. A seamless member uses a shared regional HLOD origin only when its
  own marker coverage stays within the fit tolerance; rejected origins stay in
  the render manifest rather than silently shifting a grid by one cell.
- HLOD cluster color binds each cluster to one generated material by the exact
  level/LOD/signed-suffix contract and follows that material's
  `_BaseColorMap` PathID to the exported atlas; missing or duplicate links fail
  closed to the elevation palette. This recovers unlit base color, not
  environment lighting or post-processing.
- Recovered streaming previews state their surface grade in the normal map
  task column: exact HLOD-key geometry, or a name-matched Mesh preview with
  unverified or partially recovered base color. The instance matrix is exact;
  generic Mesh ownership is not. Danger-map surfaces also label inferred
  source-art HLOD crops. `dung01_wrdg001` prefers its streaming projection;
  its older inferred HLOD remains diagnostic.
- The local focused refresh covered `indie_dg008`, `dung02_dg005`, and
  `indie_dg006` (the exact LevelConfig scene for `dung02_bdg002`), plus the
  affected Map previews. Other streaming sidecars need a canonical Map refresh
  to carry the per-Mesh grade and ambiguity diagnostics. The frontend consumes
  the current surface evidence directly; old publications require regeneration.
- Map01 and Map02 use exact `UILevelMapLoadConfig` world rectangles for their
  minimaps and exact `InitChunkData` matrices for HLOD geometry. Surface and
  elevation keep every joined triangle; the point layer samples those exact
  surfaces on a deterministic world-space lattice
  (`--surface-point-density`) without changing transforms. Point, roof, and
  slab exclusion rules are in the preview module docstring.
- Terrain `_H` records give an independent diagnostic byte preview: the
  builder reads only validated finest Map01/Map02 cells intersecting the
  level's world rectangle and combines each two-byte texel little-endian only
  for grayscale contrast. No scalar height decode, relief ordering, world-Y
  scale, or no-data sentinel is proved; the native format evidence and open
  consumer join are in [`../game_data/world_terrain.md`](../game_data/world_terrain.md).
- The minimap-color water mask requires both authored minimap water pixels and
  exact WaterData scene evidence. Packed flowmaps alone are not coverage;
  directly joined authored water-volume footprints use a separate layer.
  A focused Unity-store check of the selected `Config_water_Map02_0`
  MonoBehaviour found flow, wave, color and scattering settings. Its serialized
  TypeTree has only `m_GameObject` and `m_Script` PPtrs; `m_GameObject` is null,
  and there is no Mesh, renderer, or surface-geometry reference in this object.
  This rules out that config object as a water-geometry source, not other
  Map02 water assets. The missing edge remains a scene water-surface object or
  native consumer that identifies its actual renderer/Mesh and transform.
  A second focused source identifies a real WaterSurface Mesh candidate for
  `map02_lv002`: the AssetMap names `item_liquid_water#22800040000_WaterSurface`
  as a Mesh, and its selected CAB's AssetBundle container points directly to
  the same Mesh PathID. The converted object is a local four-vertex,
  two-triangle plane. `InteractiveData/Collections` assigns the matching
  numeric key to `map02_lv002`; this is a structural scene-key match, not a
  placed renderer or transform. At this AssetMap-only boundary the selected
  bundle exposes a Mesh asset while placement and activation are unjoined; the
  LevelData/native join below supplies the authored placement for one volume.
  A targeted same-CAB AnimeStudio renderer-index pass selected that
  AssetBundle and completed with zero renderer rows. The current generic
  MonoBehaviour/PlayableDirector object index has no PPtr carrying this Mesh
  PathID, and neither CABMap lists a CAB depending on the Mesh CAB. These are
  bounded negatives for serialized owners in those indexes, not evidence that
  the game never loads the Mesh directly or constructs a water renderer at
  runtime.
  The direct route is now joined for one selected volume: the named-exact
  `map02_lv002` LevelData subfile stores a water-volume row with the same
  numeric identity as this Mesh name, a `meshPathHash`, four world-space points,
  and a pivot. The exact `StringPathHash` catalog resolves that stored hash
  uniquely to the selected Mesh resource path; its AssetMap row and converted
  local vertices match the selected Mesh and the four points relative to the
  pivot. The current-build `map_water_getmesh_native` contract validates that
  `WaterVolume.Setup` reads the serialized ID, hash, pivot, and height inputs
  and stores the volume pointer assembled from that source.
  This row's nonzero ID makes the unpatched `get_isStaticWater` predicate false,
  so `InitMeshMono` follows the branch that forwards its computed plane
  position and stored hash to `GetMesh`/`ResourceManager.TryLoad`. The row is
  infinite water with initial amount equal to maximum and is not a prototype;
  the validated native arithmetic gives a conditional initial height 25 above
  its pivot (requested plane Y about 293.3) if `Setup` runs. The source and
  catalog/AssetMap/Mesh digests plus the native gate are checked by
  `map_water_surface_join.py` on every focused publication.
  Map now draws this one authored footprint through `authoredWaterSurfaces`,
  separately from its minimap color mask. This proves stored placement and
  the selected initial native argument path. The same native object has a
  conditional `SetAmount` -> `SetInfiniteWaterHeight` ->
  `_UpdateInfiniteWaterMeshPos` path to the surface Mono's height setters, so
  later height can differ. The saved Map water receipt
  keys one observed `map02_lv002` Setup call by `GameLevel.id` and the source
  `LevelWaterVolumeData.id`, then observes the same-thread `GetMesh` and
  `UpdataMesh` chain. Its saved receipt has one selected Setup, one `GetMesh`,
  and one published observation with the expected hash and requested position
  (Y 293.3); `GetMesh` returned a surface Mono and `UpdataMesh` received a
  non-null Mesh asset on that return object. The profile's exact native-input,
  event-order, and source join gates pass. Static disassembly of the pinned
  `Setup` body shows `System.UInt64.ToString` receives the source ID address
  and writes its returned managed string pointer to
  `WaterVolume.waterVolumeId`. The v1 recorder mistakenly compared that
  pointer as a numeric ID, producing a false bit and incorrectly including it
  in `complete`. It does **not** establish that the stored ID string differed.
  The collector accepts the internally consistent saved v1 false/false pair
  while requiring all other bounded gates. The v2 recorder reads bounded
  decimal string content and computes completeness independently of that
  diagnostic. The raw v1 receipt remains unchanged; its post-Setup ID equality
  is unknown. The frozen profile identities live in
  `scripts/game_data/contracts/map_water*_capture_profile.json`;
  `map_water_capture_preflight.py` checks their native/source declarations
  offline. `map_water_live_capture.py` revalidates the saved session
  and selected authored source before focused Map publication; the UI labels
  this polygon with the live mesh-delivery observation. This does not observe
  a later height setter, final transform, or renderer visibility. Other Map02
  water-volume rows remain outside this focused join.
  A separate preflight-validated Map water transform profile targets this
  same returned surface Mono. It pins the current `Tick`, `get_position` and
  `OnRecycle` bodies, binds a stable 16-byte WaterVolumePtr token, and requires
  at least two finite post-Tick `Transform.position` samples with the last
  within two seconds of stop. Its first bounded live attempt reobserved the
  selected Setup/GetMesh/UpdataMesh chain and armed that Mono, but recorded
  zero selected Tick calls and zero position samples. Its bounded managed
  string comparison confirms the post-Setup ID equals the selected source ID.
  The Map02 WebUI publishes these mesh and ID observations as
  `validated_mesh_only`, with an explicit no-samples note and no observed
  Transform position. The incomplete receipt cannot select a transform; an
  alternate live carrier is needed. A new source-gated profile pins the same
  Mono's `get_position` and `set_position` methods: at selected Setup return
  it reads the actual Transform position on that game thread and separately
  samples later selected `set_position` returns. Its completion does not
  require Tick. This carrier is preflight-validated but has no live receipt
  yet. A Setup-return position will establish neither stop-time height nor
  renderer visibility, and a zero setter count will not prove that other
  Transform writers were absent. The current surface height, later motion
  and renderer visibility remain unknown.
- Levels without in-game minimaps keep an exact registry/quest transform point
  layer when an inferred HLOD surface is suppressed. The frontend applies no
  image-registration scale or translation, and a level with no selected Mesh
  candidate stays transform points only.

Marker eligibility, slot action bindings, and carrier identity domains are in
[`../game_data/story_carriers.md`](../game_data/story_carriers.md).

## Focused refresh commands

```bat
python -m scripts.webui.map.build_map_recovery_data --with-preview
python -m scripts.webui.map.build_map_recovery_preview --level LEVEL
python -m scripts.webui.map.build_map_recovery_preview --refresh-exact-fallbacks-only
python -m scripts.webui.map.build_map_encounters
python -m scripts.webui.map.build_map_scene3d --level LEVEL [--level ...]
python -m scripts.webui.map.build_map_scene3d --published-levels
```

Previews checkpoint after each completed scene and reuse matching outputs;
normal input changes invalidate the affected cache, and `--no-render-cache`
forces a rerender for audits. Use the canonical export when installed inputs or
extracted assets changed. Mission Pipeline remains a standalone recovery
workflow, not a WebUI page.

## Authored encounters and scene conditions

`scripts/webui/map/build_map_encounters.py` publishes Map-owned compact sidecars
under `webui/data/map_recovery/encounters/` from Data's last published LevelData,
SpawnerConfig, AtmosphericNpcData and MapConfig datasets. It checks catalog and
shard identities/counts, source paths/sizes and the selected export's source
signature; native-backed families also require matching selected native
provenance. Missing or stale families disappear from the sidecar and retain a
visible diagnostic. Map does not rebuild Data. The normal Map builder refreshes
the sidecar after its map index; `--preview-only` leaves it untouched. An
alternate `--export-root` requires `--game-root` (the `Endfield_Data` directory)
to authenticate native-backed rows, instead of falling back to another install.

The frontend reuses shared facets, query matching and Data source links. Its
encounter browser separates current-map and unplaced records, and selecting a
record overlays only its proved authored coordinates. Placement joins are:

- LevelData `sceneId` plus stored spawner host position, joined to exactly one
  SpawnerConfig `configId`; waves, action library keys and route ids stay scoped
  to that configuration. Action positions retain their stored coordinate space.
- Enemy-group member pointers joined to a unique `world:<levelLogicId>` enemy
  transform in current LevelData from the same level. Unresolved script slots
  and duplicate pointers remain unplaced; no centroid is invented.
- Named NPC proxy `levelId` and its stored entity position. Opaque proxy bodies
  retain source records without an inferred level or position.
- Explicit MapConfig `levelStrIds` associates scene states and conditions with
  levels, without assigning map-wide conditions to individual entities.

Enemy/NPC patrols show their stored point sequence and actions. General patrol
records and spawner routes preserve local/world-offset fields without plotting
an assumed transform. Coordinates, timestamps, counts, raw modes, comparison
codes and variable defaults describe configuration; they establish neither live
activation, current condition results, visible NPCs nor traversable paths.

## Mission Story Flow sidecar

[`build_map_story_flow.py`](../../scripts/webui/map/build_map_story_flow.py)
publishes Map-owned sidecars under
`webui/data/map_recovery/story_flow/{index.json,<levelId>.json}` after the map
index and encounter sidecars, leaving ordinary `maps/<levelId>.json` markers
and quest points strict. It validates Data's `levelscript-data` and `level-data`
publications through the shared read-only publication gate and selected native
inputs before reading spatial script envelopes.

Each mission Story file on a map is projected into one explicit placement tier:

- `exact` — Story already placed on an identity-verified Map marker (local
  trigger volume, NPC proxy, teleport arrival, spawner/encounter host, patrol
  checkpoint, or world narrative component).
- `script_envelope` — conditional anchor on the hosting LevelScript's authored
  `triggerVolumes`, `startShapeList`, `activeShapeList`, or script-owned entity
  group when the Story's trigger event is non-spatial; lifecycle preload/unload
  and stop actions are excluded.
- `quest_anchor` and `chained_anchor` — conditional grouping onto an authored
  quest tracking point or an upstream/downstream scene-graph continuation.
- `cross_level` and `non_spatial` — cross-map portal targets and HUD/SNS or
  unplaced Story steps (`position: null`), with unreferenced `possiblyUnused`
  cutscene definitions separated into `unusedCandidates`.

Directed flow edges keep source-backed quest/scene-graph edges (`source`),
cross-level excursions (`cross_level_bridge`), and Story presentation sequence
(`presentation_order`) visually and structurally distinct; manual
`story_order.json` ordering is never promoted to causal runtime evidence.

## Highest-value remaining gaps

- Authenticate the InitChunkData draw-ref column role against its native
  consumer (moves it from `structuralOnly`), and move the 2D streaming
  projection onto the draw-ref join.
- 3D scene: HLOD cluster streaming itself (the viewer loads HLOD0 within
  two cells of the detail ring and HLOD1 always), terrain cliff native weighting and `LAYER_C_*` cone-map parallax, shadow-map streaks on steep terrain, the game's water shading (authored wave
  normal array (stand-in texture used) and sector flow tiles not exported, caustics on the ground under the water, animation,
  absorption depth, refraction; `plane.fbx` paddy pools have no exported mesh
  and are drawn as the 0.1 m water quad), join the level's environment volumes
  to their `EnvParse/Env_*` phases (only name-matched phase candidates exist;
  the volume -> phase refs sit in undecoded StreamingChunkData, so the viewer
  applies a name-matched phase's fog; the basin pink past the volumetric range
  follows from that phase choice), froxel shadowing/local lights/directional inscatter, irradiance-volume scene-state bakes and lookup jitter, local reflection probes and the phase sky reflection cubemap (noclip `releasedata/reflectionprobedata/reflectionprobe-*.exr`; neither the dung02 asset-map rows nor the `skyConfig.reflectionMap` PathID resolve in this export; covered stone stays darker than a probe-lit view would show), an HDR target so mist cards composite
  before tonemapping, noclip's three sharp
  cascades, mist-card wind animation (frozen at time 0) and the soft blend
  against scene depth (the viewer has no depth texture), and
  VFX/decal/water families (now hidden), and close the name-only
  (`conditional`) asset-map misses.
- Recover water geometry where authored map art is insufficient.
- Add maintained behavior-level browser coverage for map navigation and layers.

Atmospheric switcher configuration keeps level selection, stored switcher group
lists and stored groups in three independently declared native dictionaries.
Every selected switcher must resolve; every stored group retains exact keys,
identity, field types, condition grammar and a consistent declared level.
Retained switchers absent from the level selection list are decoded and counted
as unindexed configuration; their presence does not prove activation. Root key
set equality must not confuse stored configuration with the level's selection.

The Contingency Contract MapMark visibility class inherits the Activity class
without additional declared fields. Its reviewed JSON shape retains only the
explicit discriminator, distance, dynamic-visibility Boolean and activity ID.
Unknown identities, extra/missing fields and wrong scalar types still refuse;
this stored visibility data alone does not establish a runtime visible marker.
