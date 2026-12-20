# Assets page recovery

## Purpose

Assets inventories browser-visible exported images, video, OBJ, FBX, and
related resource metadata. Exported JSON documents are not listed: they are
rows of the export's Unity object store, browsed on the Data page, and Assets
links a material to its Data-page document. It is a resource browser and
evidence source for other pages, not proof that an asset was used at runtime.

## Inputs and recovery flow

1. AnimeStudio builds source-scoped AssetMaps and exports the selected asset
   scope. Focused mode targets referenced textures; default adds WebUI-facing
   model/material/animation needs; debug is exhaustive diagnostics.
2. `scripts.webui.assets.build_assets` indexes available outputs and publishes
   media lookup, Story media, and video catalogs. Sprite images have no files:
   each Sprite crop document is listed as an image at
   `Unity/Sprite/<name>.png` with its size and texture (`crop`); `serve.py`
   answers that path with the document and `webui/sprite_worker.js` renders it
   from the texture. Stored FBX come from two store types: `Unity/Animator/`
   (prefabs with an Animator) and `Unity/GameObject/` (prefab roots without
   one); both are listed and read the same way.
3. Gameplay's `asset-refs` stage consumes the Assets index and owns its
   consumer-specific join; the Assets builder does not write that sidecar.
4. [`table_asset_owners`](../../scripts/webui/assets/table_asset_owners.py)
   recovers exact table-row ownership: a Table row owns an asset only when an
   asset-bearing field holds a value equal to the whole normalized asset stem.
   It always reads the complete scan, not the focused projection.
5. Packaging may publish a compact normal-page media index and a complete
   resource index. Extract the resources archive last so the complete index
   wins.

## Primary generated outputs

`webui/data/assets/{index,relations,table_owners,prefab_owners,activity_media,videos}.json`
(`build_assets --publish index`); Story media owns `story_media.json`
(`--publish story-media`, the `story_media` task) and Gameplay owns
`gameplay_refs.json`. Frontend behavior is in the header comment of
`webui/assets.js`.

Filter counts come from the same grouped entries that the list filters, not
raw exported files. They are dataset totals; type, category and source groups
combine with AND, and search narrows their result. A numbered category can
therefore have no matches with other filters active. Chip tooltips and the
empty-list message explain that distinction; reset clears the search and all
facet selections. Image categories (such as Boss) and OBJ model categories
(such as Model Boss) describe separate kinds of entries.
The expanded category catalog scrolls inside a bounded filter panel; the asset
list keeps its own space so matching rows remain visible below the filters.

FBX entries with matching geometry/material/rig content share one item page. Details
list every unique resource path from the index's `c`/`cs` memberships; path
aliases do not create variants or a difference note. Every original file link,
filename, PathID and resource path remains resolvable or searchable. Distinct
LOD content retains its prefab-scoped variants and per-LOD resource paths.
The versioned `fc` grouping key excludes document URLs naming this exported
file, its matching root label and non-bone Null carrier labels after ordinary
FBX normalization. It also ignores placement/joint transforms, preferred
angles, pose matrices and Cluster bind matrices. Geometry, materials,
mesh/bone names, hierarchy, skin indices/weights and animation stay in the
comparison; linked Null bones keep their names. Full-file hashes remain in
`h`, and every original stays downloadable under Resource files. The shared
preview follows the selected variant's original pose. The separate `fv` key
retains transforms, pose and bind values after excluding the same labels;
matrix arrays are decoded so compression cannot create a variant. Different
`fv` values become named variants with a placement/pose/skin-binding difference
fact, separate previews and Download current file links. Path/name-only aliases
stay together within their variant; Resource files links every original, and
deep links select the corresponding variant. This is conditional resource
grouping under the chosen pose-insensitive policy, not byte equality, Unity
identity or runtime equivalence. `--publish fbx-content` refreshes both keys without
rebuilding other Assets projections and rejects stale/concurrent inputs.

Assets' normal scan caches the two FBX comparison keys and the original first
scene-root name in `reports/assets/fbx_metadata.sqlite`. The key binds the
exported content SHA256, logical stem, and metadata readers' source bytes.
Stored models use the Unity store's content digest before loading a payload;
loose files still read and hash current bytes, including same-size changes
with preserved timestamps. An unchanged stored model therefore avoids both
payload reconstruction and FBX parsing on subsequent builds. Cold or changed
inputs run the ordinary readers, and missing, invalid or busy cache storage
falls back to them. This disposable cache does not change grouping policy,
original-file identity or publication freshness checks. Large stored-model
scans print progress and persistent-cache hits.

OBJ and FBX previews share background presets and custom background/model
color controls in both WebGL and the software fallback. Model color is a
preview tint, while game-shader mode (`build_assets --publish material-appearance`)
also projects `HGRP/Lit*` `_LAYERBLEND_TOP` and `_LAYERBLEND_MASK` snow/moss
overlays (`_Layer1BaseMap`, `_Layer1BumpMap`, `_LayerBlendMaskMap`, height
transition, and `_LAYERBLEND_MOSS` fuzz) onto matched 3D model previews.

The lesion mushroom cap and stalk retain transparent surface settings on
materials tagged opaque. For the shared Assets and Updates preview,
`_material_blend` gives an explicit geometry queue through 2500, an
`Opaque` or `TransparentCutout` RenderType and enabled depth writes together
precedence over the surface flag. It reads both `_ZWrite` and HGRP's
`_Zwrite`. This is a static preview rule. The material links alone cannot
establish the pass selected at runtime.

Cooked collision previews are a separate Assets-owned projection from an
authenticated selected-corpus receipt. The broad builder checks its audited
inputs, full exporter closure, explicit identity coverage and typed/raw buffer
hashes, then runs the complete readers before publishing staged OBJs under
`webui/data/assets/collision/`. The `cl` metadata preserves physical source,
CAB, offset and decimal PathID without JavaScript integer rounding. The
`Collision` tag starts off and reset hides it again; collision variants remain
separate from render models and from other serialized collision identities.
There are no name-based material or table-owner joins for this projection.
Preview coordinates and winding remain in mesh local space.

`build_assets --publish collision` updates this projection in the existing
broad index without rescanning render media or rewriting ownership/media
sidecars. It rejects a changed index during publication. A missing/stale
receipt clears collision rows and retains an unavailable diagnostic; ordinary
Assets rows keep their last publication. The raw-format corpus is prepared automatically before an ordinary Assets
build, with or without `--from-game`. The wrapper discovers current Mesh
identities from the selected export's asset maps (or generates owned discovery
maps), excludes shadowed CABs through the current VFS ledger, and regenerates
missing/stale Mesh and scene receipts before publication. No manual filter or
audit path is required. Scene discovery uses current physical Bundle selectors;
live activation and query observations still require real runtime evidence.
The corpus producer retains exact selection and VFS audit/ledger copies alongside
the extraction log, Mesh JSON/raw and cooked payloads in a unique directory under
`<selected-export>/meta/evidence/assets/collision_evidence/`. It validates and invokes AnimeStudio against
those retained paths, so consumers do not depend on the original temporary inputs.
The evidence directory is part of the publication, not disposable work; custom
`--work-root` paths must also be under the selected export's `meta/evidence/`. Installed-source, exporter and
typed/raw hash gates still apply. Only a complete run replaces the published
receipt; a failed refresh writes a `.failed.json` companion and preserves it.
Ordinary export tasks never read `tmp/`, `scratch/`, `report/` or `reports/`,
including transitive receipt dependencies. The Assets preparation step regenerates legacy receipts
into the selected export metadata; copying a receipt alone is insufficient. Renaming missing paths or changing hashes cannot migrate
lost evidence. The shared validator reports that recovery path to preview,
runtime and authored-owner consumers.

Runtime collision evidence is an optional separate metadata projection owned by
`scripts/webui/assets/collision_runtime.py`. It replays the maintained geometry
audit against explicitly selected installed native inputs, admitted capture
journal/archive and authenticated stored Mesh receipts. It joins full CAB/PathID,
physical source/offset, raw and cooked hashes, and dimensions; names never join.
The input selection is generated under `<selected-export>/meta/evidence/assets/`, contains paths rather
than claims, and is revalidated on subsequent broad builds. It is not a saved
audit whose status alone can authorize labels.

`build_assets --publish collision-runtime` updates existing collision metadata
without rebuilding OBJ previews or media/ownership sidecars. Invalid or missing
runtime inputs clear old runtime labels and retain the stored geometry. Details
separate observed query geometry, uniquely matched movement returns, accepted
filter candidates, whole-array equality and prefix-only equality. Comparisons
using separately timed current poses remain conditional; nonpositive or initial
overlap sweep points do not become surface evidence. Neither queries nor accepted
filter candidates establish solver contacts, and unobserved rows are not unused.
With Collision enabled, bilingual evidence search terms select the observed
query, movement-result, accepted-filter, complete-array or captured-prefix rows.
The evidence lane remains owned by
[`world_dynamic_streaming.md`](../game_data/world_dynamic_streaming.md).

Stored collider ownership is a separate optional projection in
`scripts/webui/assets/collision_authored.py`. Its selected scene receipts are
revalidated through the installed VFS, physical chunks, exporter closure and
raw/typed census; derived owner rows are recomputed rather than trusted. A join
requires the full physical Mesh identity, raw/cooked hashes, dimensions and
the MeshCollider's triangle/convex selection. AssetBundle container GameObject
pointers identify prefab roots; preloads and names do not identify owners.
The admitted cooked-Mesh corpus can supply missing external targets through
the maintained scene/Mesh receipt composer, with both selections retained and
complete target geometry checked. This extends Mesh binding coverage, not the
selected scene-body census.

`build_assets --publish collision-authored` updates `cl.authored`, optional
`cl.models`, and their
publication diagnostic. Details show all admitted prefab paths and reciprocal
root-to-collider hierarchies with their stored enabled/active flags. Those are
authored settings, not live activation or world placement. Mesh previews retain
local coordinates. Bilingual `authored` / `存储归属` search finds these rows
even without runtime observations. Missing or invalid scene inputs clear old
owner claims while preserving stored previews and admitted runtime metadata.
This lane's raw evidence is owned by
[`unity_assets.md`](../game_data/unity_assets.md).

The authored selection v3 can also name existing Model and BoxCollider source receipts.
`collision_models.py` recomputes native-gated Model fields and manifest paths,
then joins the active logical Bundle and the declared prefab root to exact
collider identities. Details retain source files, grid IDs, Model ordinals and
stored Pos/Rot/Scl axes; Model axes and prefab-local collider matrices remain
separate, and neither is applied to the mesh preview. Bilingual `configured` /
`定义场景` search finds these records. Source-file links open Data's raw
DynamicStreaming row only when its authenticated physical path belongs to the
selected export root. These links use the Data page's shared in-page navigation
hook, including keyboard activation. Missing source/native gates clear only Model claims and
report the failure, retaining admitted owners, runtime evidence and previews.
The source-format boundary remains in
[`world_dynamic_streaming.md`](../game_data/world_dynamic_streaming.md).

The same admitted selections can publish optional `cl.prefabs` assembly links
through `collision_prefabs.py`. Assemblies group by full physical root identity,
not prefab name, and decode the selected cooked surfaces again before applying
each collider's stored root-and-descendant TRS chain. Distinct references to one
Mesh remain distinct parts. Reflected transforms reverse face winding; singular
or non-finite transforms fail the optional assembly projection. Disabled and
inactive definitions remain included and counted. Preview/reset controls and
OBJ downloads let users inspect relative collider placement without replacing
the original mesh preview or download. Bilingual `assembly` / `组合预览` search
finds these variants. `CollisionPrefab` maps to a staged generated output root.

This is selected collider coverage, not a complete prefab reconstruction:
primitive/custom colliders other than separately admitted boxes and unselected bodies are outside the projection,
and selected unrecovered siblings remain counted. Coordinates include the
stored root TRS; Model axes, runtime grid matrices, parenting and animation are
not applied. Assembly failures clear only their links and source root, retaining
admitted owner/Model/runtime evidence. Final source snapshot failures clear all
authored claims. The existing `collision-authored` publication refreshes these
assemblies without extraction or a live capture.

The optional `boxReceipt` selection is produced by `unity_box_corpus.py` from
the same admitted physical Bundle sources. Its independent raw/typed census,
serialized BoxCollider type-tree layout, original Bundle hashes and reciprocal
component/Transform links are revalidated before composition. The base scene
and cooked-Mesh scopes remain unchanged. `cl.prefabs` v2 distinguishes mesh
and box counts and retains each box's full dimensions, local center, stored
flags and exact physical identity. Boxes are mathematical surfaces in stored
Transform-chain coordinates, not recovered cooked payloads or effective live
PhysX shapes. Bilingual `BoxCollider` / `存储盒形` searches their assemblies.
Boxes lacking an exact admitted mesh assembly root are counted as unlinked;
name/path proximity never attaches them. Invalid supplemental admission retains
mesh-only assemblies; projection or final supplemental snapshot failures clear
assembly links and report the scoped error while retaining original previews
and admitted owner/Model/runtime metadata. Sphere, capsule and custom body
layouts remain outside this reader.

Optional `renderReceipt` in authored selection v5 admits the separately scoped
MeshFilter/MeshRenderer corpus. `cl.renderers` v3 links render components to
collision variants through the same full physical prefab-root identity, not
matching names. Details retain the root-to-renderer hierarchy, stored enabled
and active flags, material slot order, MeshFilter identity and raw hashes.
Expandable records distinguish a selected target identity, a witnessed external
CAB whose target is outside the selection, an unwitnessed external slot, an
ambiguous physical target, a missing MeshFilter and a null reference. PathIDs
remain decimal strings. Search `MeshRenderer` / `渲染组件` or `material slots` /
`材质槽` with Collision enabled to find these records.

The component projection alone does not apply materials to the collision viewer,
reconstruct render geometry, claim live drawing or infer other Renderer coverage. Optional
renderer admission/projection/snapshot failures clear only renderer labels,
retaining owners, Model sources, collision assemblies and runtime evidence.
Final base scene/Mesh source failure still revokes all authored claims. The
authored publication stage revalidates this receipt without extracting anything
or requiring a live capture; raw-format conclusions belong to the Unity-assets
game-data topic.

Optional `renderResourceReceipts` selects independently admitted complete
serialized-directory and resource scopes. The authored publisher recomputes
actual external-slot joins, exposes exact material names and stored-field JSON
downloads, and publishes neutral Mesh/LOD assembly OBJs through the `StoredRender`
source root under `webui/data/assets/stored_render/`. Material documents retain
UV-set indices and decimal object identities. They are Assets-owned evidence
files; this stage does not write Data's object store. Mesh previews use source
coordinates; assemblies apply the stored root/descendant TRS. LOD buttons select
stored ordinal membership, never a claimed camera-selected level. Unsupported
static-batch projection and selected missing surfaces remain counted.

The existing collision preview/download stays available. Neutral render previews
retain UV0 but do not apply materials; their source documents retain UV1 too.
Assembly normals are generated by the viewer rather than incorrectly transformed
under nonuniform TRS. Additional vertex streams, animation, material appearance
and world placement remain explicit gaps. Resource failures restore the admitted
component-only labels, remove render artifact links/source root and expose a
scoped diagnostic; owners, Models, collider assemblies and runtime evidence keep
their independent gates.

Stored-render v2 and Material-document v2 add exact-source Texture2D mip-zero
PNG links. Expand a material's stored textures to see bounded thumbnails, the
original property/name, UV set, tiling/offset, block format, stored mip count and
colour-space enum; the full Material JSON retains sampler fields. Clicking a
thumbnail opens its full decoded image. These previews retain raw decoded
channels with an export-coordinate vertical flip, not shader appearance.
Mesh/LOD views stay neutral. Texture decode failure keeps those neutral surfaces
and stored material references available and records a scoped diagnostic.

Each stored Material download also exposes lazy Shader analysis details from
`data/assets/shader_analysis/index.json`. The independent sidecar binds exact
physical Shader identity/raw hash to an unchanged published Material artifact;
the frontend also requires that artifact's descriptor hash to match. Missing or
stale bindings show a scoped unavailable message. The panel displays the Shader
name, stored valid/invalid keywords, stored passes and a conditional compiled
program shortlist, with a complete analysis JSON download. Additional engine
keywords are allowed; undeclared valid keywords are visible and prevent a
shortlist. This does not renew older renderer admission or establish runtime
pass selection, resource binding or material appearance. Neutral Mesh/LOD
previews retain their existing evidence boundary.

Shader-analysis sidecar v3 separates explicit numeric Material values from
unoverridden Shader declarations and shows conditional per-pass parameter-table
resource names and constant-buffer offset alternatives. The named table entry
does not establish an instruction read, upload or live binding. Stored value
and per-pass lists expand independently to keep large material schemas usable.
An independent compiled-input section now counts conservative static instruction
references within the same conditional candidate cohorts, separately by VS/PS.
Resource reads and named field-offset alternatives remain distinct from the
parameter declarations. Complete register joins, programs with dynamic indices,
anonymous byte reads and gaps stay visible. This is compiled-use evidence,
without runtime selection or execution. Unsupported/malformed sidecars remain
unavailable. Neutral and raw-channel previews keep their previous boundaries;
the saved graphics examples have no retained texture-content join to this
selection and do not authorize game-equivalent shading.
Assets with recovered renderer/material evidence place the inspector at full
width below the preview, so the expanded field/reference lists remain readable.

Stored texture inspection is an explicit diagnostic view on one exact referring
MeshRenderer material slot. Its generated OBJ submesh ordinal and complete declared UV channel
select the target surface; other slots remain neutral. Mesh/PNG hashes precede
rendering, and model cache geometry remains immutable. RGB/R/G/B/A views preserve
decoded channels, including RGB beneath zero alpha, with stored UV scale/offset
and wrap modes. Only decoded mip zero is used; trilinear storage receives
bilinear inspection at that level. No Material tint, normal reconstruction,
multi-layer combination, game lighting, transparency or colour conversion is
applied. Missing UV sets, unknown sampler modes and backend restrictions remain
unavailable. The reconstruction lab's source/native transport and partial-shader
boundaries were used as reference, not as evidence of prefab visual parity.

UV1 inspection uses `data/assets/mesh_uv/index.json` with independently admitted
Mesh bodies. The publisher reproduces the prior UV0 OBJ byte-for-byte before
replacing only texture coordinates with the stored UV1 channel. The lazy
`StoredUV` v2 source root binds by original Mesh artifact/body hashes and
stored-render publication root, so changed UV1 cannot reuse an unchanged UV0
artifact across publications; it never changes
the existing collision/renderer index. Absent channels and stale projections
remain unavailable, and stored UV-set selection is still a diagnostic choice
instead of proof of effective shader sampling.

OBJ WebGL previews preserve face UVs, authored normals, and `usemtl` draw
ranges. An OBJ without `usemtl` uses a material only when its published links
have one distinct material name; multiple candidates remain neutral. A Mesh
OBJ whose name a stored Animator or GameObject FBX exports as a `Geometry` instead takes
that Geometry's connected Materials per submesh (`submeshMaterials`, from
`scripts/webui/assets/obj_submesh_materials.py`) when every exporting FBX
agrees, each name resolves exactly, and per-slot polygon counts equal the
OBJ's submesh face counts; this covers shared trim/building Materials the
name join misses. Mesh names exported by no FBX (HLOD clusters, most LOD1+,
collision and shadow meshes) stay neutral. Linked
Unity material relations supply base textures, tint, alpha testing and blending.
Missing UVs keep the affected range untextured. These name-based preview links
do not prove runtime renderer ownership; the software fallback stays untextured.

Queue 2450 keeps depth writes, but the queue alone does not establish that a
shader tests base alpha. Treating it as transparent with depth writes off
made rear rabbit surfaces draw over the front. The Assets material projection
keeps queues through 2500 opaque unless an explicit surface setting selects
transparency, while retaining alpha clipping (including `_EnableAlphaTest`).
This follows [Unity's queue boundary](https://docs.unity3d.com/2023.2/Documentation/Manual/built-in-rendering-order.html).
The WebGL viewer resets depth writes before clearing and drawing opaque/cutout
groups; transparent groups retain their own published depth setting.

The `chr_0013_aglina_uimodel` fringe illustrates the distinction. The exported
`M_actor_aglina_hair_01` is opaque with `_AlphaClip` and `_EnableAlphaTest`
off and no `_ALPHATEST_ON`. Applying the stored 0.5 cutoff to the posed FBX
triangles removes the side locks and fringe tips. In
`scripts/webui/assets/index.py::_material_blend`, disabled switches suppress
the queue fallback unless an alpha-test keyword or `TransparentCutout` tag
indicates a cutout. This preserves the explicit test on `hair_02`.
The separate `hairt_01` material is
absent from the linked gacha FBX's material list. The coverage comparison
does not establish how the game composites hair over eyes.

Transparent, non-additive groups with depth writes disabled sort their
triangles back to front in camera space as the user orbits. File-order drawing
made rear surfaces appear over front surfaces in
`P_fxbat_lizhiyan_01_widget_01_start`: its effect material disables depth
writes, so a correct depth test alone cannot order its overlapping faces.
Sorting stays within each material range and retains authored render-queue
priority; it does not reproduce dissolve shaders or solve intersecting
transparency across materials. Depth-writing, additive and Model only draws
retain their original indices. The expanded-vertex WebGL fallback uses the
same order, with one draw per sorted triangle.
`build_assets --publish material-appearance` refreshes existing Material
appearance from the selected Unity store without rescanning media or collision
evidence. It retains texture/model joins and aborts on missing documents or a
concurrently changed publication; adding new links needs the broad index build.

WebGL material appearance also applies linear-space HGRP PBR (`_PBRMap` /
`_MROMap`, `_Metallic`, `_RoughnessMin` / `_RoughnessMax`, `_OcclusionStrength`,
`_BaseColorBrighterScale`, `_BaseColorTintCover`, multi-bounce AO, Smith-GGX
direct specular, and Karis analytic `envBrdf`), `HGRP/CharacterNPR` shading
(`_CUSTOMIZE_AVATAR` channel-mask palette mixing, `_DiffRampMap` half-Lambert
cel ramp, and `_MetallicGlossMap` / `_Smoothness` boss/character metals),
screen-space cotangent normal mapping (`_NormalMap` / `_BumpMap` with BC5/DXT5nm
vs RG decode and `_NormalScale` / `_BumpScale`), and enabled HGRP
`_EMISSIVE_MAP` / `_EMISSIVE_MASK` or NPR `_EMISSION` (scaling resting
`_EMISSIVE_ANIM_SWEEP` materials). On WebGL2, `Game shading` renders into a 4x
MSAA `RGBA16F` target with soft-knee HDRP bloom when `Show emission` is active
and `acesModified` highlight-hue-preserving tonemapping, compositing over exact
theme `previewBackgroundRgb` on uncovered pixels while keeping raw `[0..1]`
channels in stored-texture inspection and retaining the WebGL1 shader fallback.
NPC ear materials share palettes across boy/girl meshes: `_CUSTOMIZE_AVATAR`
base maps encode red intensity and green/blue palette masks, so displaying their
raw RGB produces false neon colors; mixing the three saved customization colors
before lighting and keeping `_EMISSION` on angel halos avoids false neon or gray
surfaces. Unavailable maps and UV-less ranges fall back cleanly. Illumination
uses a viewer-local key/rim/hemisphere rig rather than world environment
volumes, local reflection probes, or runtime animation/avatar overrides, and
material-name links remain preview candidates.

Houdini VAT effects can have nearly collapsed triangles in their stored mesh.
For `P_fxbat_endminf_relax_sp_03`, the source MeshFilter points to the idle-rock
VAT mesh and its renderer points to `M_fx_endminf_idle_rock_01`. The Material
sets `_EnableHoudiniVAT` and references `_PositionTexture`; the static viewer
does not evaluate that vertex deformation. A focused installed-source decode
matched the exported FBX's vertex coordinates (with X reflected) and triangle
indices (with winding reversed), and the actual viewer parser retained the
triangles with the effect mesh visible. Invisible surfaces in this case do
not establish missing face indices or a mesh-visibility filter failure.
This comparison establishes agreement between the decoded Unity mesh, FBX
conversion and viewer; it is not an independent proof of the Unity byte
decoder or of the shader's runtime output. The maintained conversion is in
`tools/AnimeStudio/AnimeStudio.Utility/ModelConverter.cs`; FBX parsing and
static placement are in `webui/assets.js`.
The Model only preview switch disables material appearance and uses opaque
geometry in the chosen model color. It does not supply VAT deformation.

`Att_widget_lizhiyan_cat_postmodel` has a separate export-completeness gap:
its Persistent prefab declares skinned body (`_03`), secondary (`_04`) and
fur renderers. The inspected publication retained only fur geometry at two
LODs while leaving the other renderer transforms and tail bones in the FBX.
The body and secondary mesh sources live in StreamingAssets; the updated
LOD-zero fur source lives in Persistent. A focused two-layer dependency-map
probe recovered the missing body and secondary geometry. Explicitly including
the fur bundle offset also retained the updated fur. This establishes that a
successful Animator output does not prove all renderer mesh references resolved;
conversion admission still needs a renderer-reference completeness check. The
viewer cannot restore missing FBX geometry, and VAT support does not address
this dependency-loading gap. The maintained dependency loader is
`tools/AnimeStudio/AnimeStudio/AssetsHelper.cs`. The maintained wrapper now
supplies the other layer's CABMap as an absent-name fallback, and the loader
keeps dependency offsets in filtered input chunks and normalizes source paths.
A focused export using the ordinary maps recovered all declared mesh parts;
the viewer parser accepts them and exposes body, secondary and fur at LOD zero.
The inspected cat export has been replaced in Unity.sqlite and its Assets
index row refreshed after the installed-build freshness gate passed. Other
previously published FBX files need re-extraction to acquire omitted geometry.

FBX mesh controls classify `eyesshadow`, `hairshadow`, and character-context or
terminal `hs` labels as shadows, alongside shadow proxies. An `hs` token by
itself inside an ordinary machine or container name is insufficient: names such
as `hs_machine` and the ancestor `HS File` previously hid valid surfaces, even
whole prefabs. Character `actor`/`npc`/`chr` contexts retain their hair-shadow
classification. Shadow model ancestors and shadow material names also supply
this preview classification. `vfxpart` names count
as VFX alongside FX/effect names. Shadows start hidden; VFX starts hidden when
ordinary meshes exist and remains visible in effect-only prefabs. These name
rules organize the preview and do not establish runtime renderer ownership.

The FBX viewer bakes connected skin weights against the stored bone hierarchy
for skinned meshes, and model transforms for rigid meshes. A binary cluster's
`Transform` already maps mesh coordinates into the bind bone's space (see
[Blender's FBX importer](https://github.com/blender/blender/blob/main/scripts/addons_core/io_scene_fbx/import_fbx.py));
applying its current bone world matrix produces the exported static pose
without applying the mesh placement twice. `Total1` retains the unweighted
fraction and `Normalize` normalizes weighted points; uninfluenced points keep
their mesh placement. Unsupported skin modes or invalid influences reject the
skin bake and use the existing FBX summary/proxy fallback. The rabbit
prefabs require this skin bake because their mesh coordinates differ from
their stored skeleton pose. The exported FBX carry no animation stack.

Clip playback is served, not published. Store `.anim` rows drop Endfield's ACL
payload (`m_AclCompressedBuffer`), so character clips look curve-less there;
`scripts/webui/assets/animation_clips.py` exports one clip on request from its
AssetMap source+offset as AnimeStudio JSON, samples the stock ACL 2.1 streams
with `tools/endfield_acl_sampler` (clips without an ACL buffer, such as some
cutscene loops, are sampled from their streamed/dense/constant `m_MuscleClip`
curves by `scripts/game_data/unity_muscle_clip.py`), and caches the result under
`webui/data/_build/assets/animation_cache/`. `serve.py` exposes it as
`/api/animation/search`, `/api/animation/controller?model=` and
`/api/animation/clip?id=&model=`, so playback needs the local server and
installed client. The orbit does not follow playback; the panel's Center
button moves it onto the current posed bounds. The clip list leads with the states of the controller the
Animator serializes (`load_controller`: override controllers swap their
clips, state names are `m_TOSData` strings matched by CRC32), above the free
name search. This is the stored binding, not an evaluated state
machine. UI models serialize one. Gameplay postmodels serialize none; their
entity template (`TemplateDataConfig` `ModelComponentData.modelId` →
ModelTable prefab, `*AnimationComponentData._animCfgPath` → AnimationConfig
`controllerPath` → StringPathHash → controller bundle container) assigns it
at spawn, joined by `runtime_controllers.py` during the Assets build and
listed as a template binding; a prefab two templates bind differently stays
unbound. Levelseq/Timeline Animators have neither and list only search
results. Transform tracks bind to FBX nodes by
CRC32 of the path below the Animator root. Humanoid clips keep only non-human
bones as Transform tracks; the body is the clip's muscle float stream, which
`humanoid_retarget.py` maps through the Animator's Avatar (resolved through
the CAB map), plays in place (root motion removed), splits each limb's twist
muscle by the Avatar's `m_ArmTwist`/`m_ForeArmTwist`/`m_UpperLegTwist`/`m_LegTwist`
(Endfield characters: 1, 0, 1, 0 — forearm and calf roll moves to the wrist and
ankle, matching the keyed Biped twist helpers' 1/3, 2/3 pattern; the split rule
is checked empirically, not yet against UnityPlayer code), and omits finger
muscles. Rigs whose prefab bundle preloads an `HGCorrectiveBoneData` get
UnityPlayer's CorrectiveBone pass after every clip (`corrective_bones.py`,
algorithm in its docstring): the Animator serializes no link, so
`load_corrective` keeps the one asset among the Animator CAB and its
dependencies whose bones all resolve in the Avatar. The pass overrides keyed
tracks as the runtime does; on mimino clips that also key those bones the
solve reproduces every hinge, hand and foot bone within 0.2°. Endfield's UnityPlayer has 61 muscles, not
stock Unity's 55 (each leg adds foot roll, toe left-right and toe roll; the
order is UnityPlayer's muscle-name table). The check is the clip's own IK
goals: Unity bakes each hand/foot goal from the import-time pose, and the
retargeted limbs reach them within ACL quantisation (feet ~0.16 m above, on
the sole). The goals therefore add nothing for in-place playback; Mecanim IK
itself is off in every controller (no `m_IKPass`, no foot IK). Ultimate assets
often use `ult` or `ultskill` rather than `ultimate`, and appear as separate
effect, camera or model pieces. AnimationClip `.anim` documents belong to the
Data store browser, not the Assets media list. Complete FBX indexing therefore
does not establish complete skill presentation or its timed composition.

The Ardelia sheep horn issue is material whiteout, not missing FBX geometry.
Every source LOD's vertex coordinates and triangle indices agree exactly with
the published FBX after the exporter's X reflection and winding reversal.
The prefab's renderer and LOD references account for those meshes; their
weapon-style internal names do not imply that the sheep body is absent.
Strong stored emission saturates the preview's display range and obscures the
pink horn texture. Assets therefore previews base textures without emission
by default, with a separate `Show emission` control retaining the authored
values. This applies to all model draw groups, including OBJ and admitted
stored-render previews. Disabling emission preserves tint, avatar palette,
alpha clipping, transparency, mesh selection and skin pose. `Model only`
temporarily disables the emission control without losing its selection.
This display correction does not certify other FBXs against their source
renderers or reconstruct the game's HDR post-processing and bloom.
`Game shading` uses the Lab's `EndfieldHGRPRecoveredLiveShadowEnergy` as
the reference for CharacterNPR. Read `_DiffRampMap` as UNORM on its middle
row. Direct and view alpha control the light bands. Weight the tint by
RGB chroma and restore surface luminance. Linearizing and normalizing the
ramp itself exaggerated the warm transitions on pale hair and cloth.
The WebGL2 preview filters narrow bands across a pixel and takes packed
metal/specular/shadow/smoothness channels in place of scalar fallbacks.

`_character_appearance` projects enabled material terms into `blend.npr`.
The viewer requires matched slots for the face SDF and feature mask,
skin LUT, split hair normals, specular ramps, iris matcap and masked
outline shells. The preview uses the model axes, posed normals and an
unoccluded studio light. It cannot determine the live head basis, cast
shadows, temporal resolve or Overview animation from these candidate links.
Crowd LOD proxies (`HGRP/CharacterNPR_ProxyLod`) publish `blend.proxy`. The
retail fragment samples only the vertex-stage VAT. It blends `_BaseColor` to
`_TintColor` by uv0.y raised to `_TintSplit` and adds a `_FresnelColor` rim
faded in above `_FresnelRootFade`, with no N.L. The preview draws the stored
bind pose and treats the cascaded shadow term as fully lit.
`HGRP/Erosion` materials, selected by their exact `m_Shader` link, publish
`blend.erosion` (`_erosion` in `scripts/webui/assets/index.py` documents the
retail GBuffer terms). The preview lights the published albedo, metallic,
roughness, AO and normal with the scenery rig and adds its noise and flow
emission. The object-blend and light-facing translucency terms need scene
depth and are omitted, and the flow ramp is drawn at time 0.
`HGRP/ErosionDynamic` is a different program (`_erosion_dynamic`, `dyn` 1): colour-LUT albedo, matcap and detail normals, height flow ramp and the three `_RippleConfig` object-space ripple rings, drawn at time 0 without the world-space scan glow, vertex animation or VFX dissolve.
HGRP Lit `_TRI_CHANNEL_MASK` in its default texture mode publishes `blend.tri` (`_tri_channel_mask`): mask B, G then R lerp the base albedo, absolute roughness and metallic to the per-channel colours and values; the Legacy and GWithNormal modes (per-channel textures and normals) stay unpublished. `_MACRO_NORMAL_MAP` publishes `blend.macro` (`_macro_normal`): the uv0 macro normal is reoriented under the tiled NRO normal and its W multiplies occlusion; materials whose distance fade starts beyond the preview range stay unpublished.

For scenery, `sceneryMro` follows the Map viewer and Battle Sim's Lit
layouts. At `_BaseTextureMapCount` 0 the separate `_MROMap` carries metallic,
roughness and occlusion in RGB, as in the Lab's LitEffect compatibility shader.
Counts 1 and 2 read roughness and occlusion from normal BA even when a dummy
`_MROMap` is bound. Metallic comes from base alpha for 1 and `_Metallic` for 2.
The rainbow mushroom uses 2. The lesion mushroom cap and stalk use 0.

FBX normals and tangents are addressed by control point or polygon corner
and may be indexed. Transform normals by the cofactor of the posed linear
transform times the sign of its determinant (the inverse-transpose direction)
and tangent XYZ by the transform itself. A mesh node with a negative
determinant (an odd number of negative scale axes) is mirrored: reverse its
triangle winding, as Unity does for negatively scaled renderers, so culling
and face normals stay outward. Blank or invalid directions
fall back to welded face normals and the derivative tangent frame. The exported
XYZ tangents lack a handedness component, so the WebGL2 preview orients the
bitangent from the UV derivatives.

AnimeStudio's FBX wrapper writes UV channels through `AsFbxMeshCreateUV`.
Its native implementation uses `eTextureNormalMap` for type 1. Both mushroom
exports carry the **UV1** label on `LayerElementNormalMapUV`. Looking only for
a second `LayerElementUV` misses this channel. The material selectors choose
UV0 or UV1 independently for base, normal/MRO, emission and detail samples.
Each uses the saved scale and offset. MRO follows the normal transform.
WebGL2 also samples a resolved `_DETAIL_MAP`, reorients its normal
and applies its mask and mode to the overlay, roughness and occlusion.
The lesion mushroom uses separate cap and stalk detail textures with zero
PBR intensity, so only the normals change. Keep the sign of the UV determinant
in the derivative tangent frame for mirrored islands. Normalized previews
use the near weight because their camera has no game-world distance.
Skip UV1 detail on groups without a usable second layer.

The shared model shader follows Map's `scene3d.js` emission selection.
`_EmissiveType` enables extra G/B/A colors on `_EMISSIVE_MAP`, including
materials whose red contribution is black. Each color has its own sweep alpha.
Mask emission reads the original texture channels before layer blending.
`_AlbedoAffectEmissive` 1 keeps the glow independent of albedo. Static
`_EMISSIVE_NOMAP` previews use the stored color and an approximate Fresnel
rim when enabled and independent of vertex green. The rainbow mushroom uses
this path. The studio light approximates indirect scatter on simple enabled
`_SUBSURFACE` materials with their color and indirect intensity. Profile
lookups, scene lighting and animated glow are outside this approximation. Assets uses
stored HDR colors and name-linked material candidates, so shader-specific
gamma flags, runtime overrides and scene exposure remain approximate.

OBJ and FBX previews orbit about the center of the initially visible bounds.
Measure the sphere radius once from the most distant visible vertex. Fitting
the box corners wastes space on round models, while fitting just the longest
axis can crop corners during rotation. For paired models the union box and
the two mesh spheres translated to the shared center both give safe bounds,
so Updates uses the tighter radius. The camera fits the smaller viewport
angle. WebGL and software share the default camera for each model.
FBX bounds still follow the parts
shown initially, excluding hidden LODs and proxies. Flat meshes normalize to
their actual largest nonzero extent; a zero depth must not introduce a synthetic
unit dimension and shrink a small plane. Fully degenerate bounds retain a
finite fallback. This changes inspection framing, not source mesh coordinates.

The model sweep also separates missing exports from hidden preview parts.
Independently authored body and weapon parts may have different lowest stored
LOD numbers. A single global minimum can therefore show a weapon while hiding
the whole body. FBX previews use `Best per part` by default when ordinary part
families have different available minima. Families follow normalized LOD names
within the exact owning hierarchy branch, preserving distinct same-name
instances. Numeric LOD buttons remain available. This is an inspection preset,
not proof of authored LODGroup membership or the game's selected LOD; stored
render assemblies retain their separate exact LODGroup-PPtr contract.

Focused Animator repairs are staged against exact source selection and expected
renderer counts before publication. The publisher backs up changed documents,
replaces only validated FBXs and their empty markers, refreshes their size/hash,
scene-root and content-group fields, and preserves unrelated Assets sidecars.
An index `mr` record can expose an incomplete source-geometry count; the viewer
accepts it only when its hash equals that file's current `h`, with bounded integer
counts. It describes missing referenced source data, not runtime invisibility.
An empty marker with no declared ordinary Mesh renderer remains an empty export
record; custom/procedural renderer components are recorded separately and are
not classified as intrinsically geometry-free game objects.

## Effect puppets

Some dialog VFX switch flipbook frames inside ParticleSystem components the
exporter does not decode, such as Adaxier's talking ink painting in
`dlg_e11m1_6` (`Huajuan3`, cam43). A reviewed recipe in
`webui/overrides/effect_puppets.json` names the frame textures by stem, the
decoded material and timeline values, the voice line, and every assumption.
`webui/src/features/effect_puppet/` plays it below the preview of any matching
texture or FBX; `scripts/webui/assets/blender_puppet.py` (run by Blender from
the repository root) builds the same recipe as a `.blend`. Mouth frames follow
voice loudness until a capture or ParticleSystem decode recovers the real
timing.

## Evidence boundary

- Source/CAB plus PathID is the stable Unity identity. Normalized names are
  discovery aids only.
- Indexed, loaded, exported, partial, and certified-clean are distinct states.
- Material/shader/texture presence does not establish runtime variant,
  renderer ownership, or final appearance.
- Missing optional previews remain visible and do not erase the indexed asset.
- Model previews sample each texture with its serialized Texture2D wrap and
  filter (`scripts/game_data/texture_samplers.py`, export evidence
  `meta/evidence/assets/texture_samplers.json`, pinned to the Texture2D export
  manifests). Clamp masks no longer tile into hard VFX edges. A runtime
  `wrapMode` assignment or inline shader `SamplerState` is not recorded, and
  stale evidence publishes no sampler (viewer default Repeat, trilinear).
- A Sprite image equals AnimeStudio's rendering pixel for pixel
  ([`../game_data/unity_assets.md`](../game_data/unity_assets.md)); a crop whose
  texture is not exported is left out of the index. Sprites with the same
  pixels share `h`: a whole-texture Sprite shares its texture's SHA-256.
- Table ownership requires both gates: an asset-bearing field name and a
  whole-stem value match. A shared name prefix, a family stem, or an
  identifier field that coincides with an asset name is not ownership and is
  not published as a candidate. Most UI sprites are referenced from prefabs
  rather than table rows; they get a separate Prefab owner.
- Prefab ownership (`prefab_owners.json`,
  `scripts/game_data/bundle_image_references.py`) reads serialized component
  references: a MonoBehaviour PPtr to an image PathID (external PPtrs only
  for PathIDs no other indexed image shares) or a `UIImage` `imgRefPath`
  resolved through the shipping bundle's container. The owner is the
  component's bundle container (single entry, else the preload windows that
  list it). It proves the serialized reference, not runtime visibility.

## Focused refresh commands

```bat
python -m scripts.webui.assets.build_assets
.\export.bat assets --from-game
.\export.bat assets
```

The Assets page extracts Table, video, Material JSON and the Texture2D,
Sprite, Mesh and Animator media. Use `.\export.bat debug --from-game` only for
broad investigation; the index then also carries every debug class.

## Highest-value remaining gaps

- Empty OBJ markers and point-only OBJ files are inventoried, but hidden by
  default behind the off `Empty mesh / no drawable faces` tag. The index's
  `nd` flag follows the preview's valid indices and triangle-fan checks, not
  filename or file size. Reset hides them again, and empty variants never
  share a preview group with drawable variants. Classification says only
  that the exported OBJ has no drawable surface, not why its Unity source
  lacks render geometry; the extraction topic records the collision evidence.

- Decoded collision previews close the stored-geometry gap for their admitted
  selection. A MeshCollider PPtr and complete reciprocal Transform hierarchy
  can establish a serialized prefab binding; they do not establish a live
  scene instance, activation or physics behavior. See the Unity-assets topic
  for this boundary and the bounded scene-object reader.

- Improve object-level dependency and conversion diagnostics.
- Humanoid playback approximates Mecanim: confirm the twist split against
  UnityPlayer's evaluation code. `HGCorrectiveBoneData` (native class
  1186182244) ships only on a few NPC rigs (none on playable characters, whose
  `_ty_` bones stay at bind); its pass runs. Upper-arm/thigh bones stay 1-4°
  off keyed DCC tracks at large swing, traced to the keys' roll definition
  (the native code projects the twist). `HGPoseDriverData` (class
  1979777000), UnityPlayer's second Animator post-pass, has no instance in
  the installed VFS, so nothing needs it yet.
  Finger muscles are moot so far: the character avatars checked map no hand
  bones (`m_HasLeftHand`/`m_HasRightHand` false), so fingers animate as
  Transform tracks.
  Template-assigned controllers are bound; NPC postmodel variants and
  cutscene models spawned without a template still pick clips by name, and
  later runtime controller swaps (skills, cutscenes) are not followed.
- Recover exact renderer/material/texture and animation ownership for
  standalone model previews. Streamed world entities now carry it: Map's
  InitChunkData draw-ref join (`memory/webui/map.md`) binds each draw to one
  Mesh and Material. FBX previews bind each submesh to the exporter's
  `HGMaterialSlots` PathID when present and fail closed on an ambiguous or
  unpublished Material; FBX exported before that property, and OBJ, still
  link materials by name until Animator/GameObject FBX are re-exported.
- Prefab image owners stop at the bundle asset. Which panel, state or Lua
  path shows a state-controller alternate sprite, and model ownership for
  attachment widgets and ability entities (Mesh references inside prefabs),
  remain open.
- Keep broad resource browsing packageable without inflating normal-page loads.

See [`../game_data/unity_assets.md`](../game_data/unity_assets.md) for durable
asset identity and binding semantics.

Activity media is a compact Assets-owned publication from the existing full
scan. It follows exact activity asset fields, instructionId into InstructionBook
and fixed reward itemBundles into ItemTable; it prefers Sprite crops over
duplicate Texture2D representations and preserves distinct Sprite identities.
Activities reads the last publication without adding a cross-page dependency.

Assets collapses byte-confirmed identical exported media into one preview
variant within existing asset groups, including images, OBJ, FBX, and video.
The index retains every file row; `h` is the full content SHA-256 and `d` marks
same-kind, same-extension groups also checked for byte equality with bounded
memory. All original filenames and PathIDs remain searchable and appear in
same-content file details. Converted-file equality does not establish original
Unity object equality or ownership; OBJ omits skin weights and blend shapes.
Sprite crops retain their separate texture/crop content evidence. Export files
remain in place.

Assets PNG previews offer an opt-in `Ignore alpha / RGB` control. It sets alpha
to opaque on decoded pixels before browser bitmap conversion, preserving RGB
hidden by zero alpha. Original downloads and exported files stay unchanged;
this inspection mode does not reconstruct material shader appearance.
