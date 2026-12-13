# Unity assets: identity, and semantic bindings

Part of [`../game_data_recovery.md`](../game_data_recovery.md). See
[`README.md`](README.md) for the level and lane map.

**Level 4, Unity assets lane.** The `Bundle` block's payloads and what they can
be bound to. This topic owns semantic bindings between exported Unity assets and Story, characters, gameplay entities, world objects, audio, and video. The Assets page only inventories browser-visible files; AnimeStudio only extracts them.

Extraction correctness belongs to
[`extraction_pipeline.md`](extraction_pipeline.md); page publication belongs to
[`../webui/assets.md`](../webui/assets.md). This file owns the identity rules and
the binding evidence order that several pages and the source graph reuse.

For world-space Unity UI, recover the canvas anchor from the serialized
`RectTransform.m_AnchoredPosition` and its local depth from `m_LocalPosition.z`.
A reduced Transform export can omit the anchor. Preserve the source parent
changes, including `SetParent(..., true)`, before converting the animated card
into canvas space. Rounding at the scene origin survives batching and is
measurable in the submitted vertices.

## Current status

Native callback counters and GPU draw counters require independent clock and
value joins. Exact submitted shadow-clip and camera-view bytes can coexist with
a native observation labelled by the preceding Present counter. Preserve that
lead and every equivalent candidate; it does not establish a universal camera
delay or an exclusive writer. A strict same-counter failure stays failed even
when a separate observational intake admits those values for comparison.

Holding observed camera, bounds and settings fixed can isolate source shadow
fit arithmetic. Agreement in that experiment does not admit the source actor's
moving pose, sphere bounds or cache timing. A GPU palette cohort must cover
every authored sphere Transform before it can supply a complete bounds control;
inverse-bindpose reconstruction is itself a control, not an original CPU getter.
When that membership or timing is missing, observe the cache update's before
and after sphere matrices/centres, renderer bounds, branch flags and cached
result on the original invocation thread. Retain failed auxiliary helpers and
unresolved cache-to-fit value joins separately. The Lab readers
`review_endminf_shadow_motion.py` and `inspect_endminf_shadow_cache_motion.py`
implement these distinct evidence boundaries without feeding observations to
source rendering.

The received complete sphere/cache phases distinguish a fresh sphere union
from its returned per-camera cached bounds. In the observed sphere-only branch,
the native update retains the previous bounds until Euclidean centre motion
or any full-size component change is strictly greater than the same scalar
threshold. Equality retains the old value; comparing extents would change the
policy. A closed-loop control starts from the first computed union and keeps
independent state for each helper/camera/map, without seeding subsequent steps
from observed cached results. The native threshold and its provenance belong
in the generated authenticated review, not a build-locked Python constant.
AMD64 chained unwind fragments must be followed when inspecting this method;
the first return or first exception-directory extent is not the complete body.
Exact observed-input arithmetic remains conditional on those branch flags and
does not prove exclusive cache ownership or moving source-actor parity. Source
rendering accepts only the scalar policy and computes its own geometry/state.
The observed Transform matrix and authored sphere offset do not always reproduce
the original stored centre byte-for-byte: different point/publication paths can
retain float32 rounding differences. Treat a matrix-product reconstruction as
an arithmetic control until the actual TransformPoint path is established.
An exact movie-closing timestamp does not prove every observer stopped then.
Classify cache-phase QPCs against the actual closing Present and preserve later
observations separately. Closure notification belongs on the render closing
edge before blocking readback draining; a runtime-worker status poll can arrive
late. Already in-flight callbacks may finish, while later original calls must
continue without appended observations. Fixing that lifetime does not invalidate
the received movie's complete value joins or justify a repeat recording by itself.

An own source-only catalog initialized from that visit's computed startup can
cover the entire movie, so it need not be joined to an older pre-startup catalog.
Keep its complete six-owner bank audit and its exact two-frame initialization
subset as separate receipts. The renderer receives only scalar Tick nominations,
bank hashes and source references; pose arrays stay outside that input. Matching
all current/previous banks at fixed identity bounds does not admit image parity.
Scalar effect-initialization receipts bind the actual selected cadence: a full
movie receipt cannot be reused for a shorter stage trial with different bytes.
Diagnostic stage output remains distinct from accepted beauty output and scores.

Complete moving shadow output images do not retain their inputs. A first-camera
prefix can close the initial G transaction while later checkpoints still lack
depth, packed normal/selector and atlas texels. Compare source stages at the
actual receiver epochs, and retain complete original operands before attributing
later differences to one texture. Equal caster/surface palette indices alone
do not prove equal bank bytes: the depth-only shader reads the object record
from its instance array, whereas the surface shader binds that record directly.
Observe both bound resources and current/previous windows for every selected
mesh family. Original-program substitutions isolate conditional dependencies;
their errors are not additive and they never become source-renderer inputs.
Numerically equal JSON matrices also do not establish GPU byte equality,
especially when serialization discards the sign of zero.

Equal source view/projection matrices do not guarantee equal receiver constants.
The reviewed default character-shadow path reverses the projection depth row
before multiplying, then premultiplies by the texture transform. Its selected
engine matrix leaf uses separately rounded binary32 products and ordered sums;
a stock matrix operator can differ by a float cell. The Lab's
`endminf_shadow_receiver_matrix_native.json` contract and
`audit_endminf_shadow_receiver_matrix.py` keep that installed-code arithmetic
control separate from live registration/IFix ownership, actual source GPU
uploads and image improvement. An exact constant reconstruction alone does not
close a visible contour residual.

The Lab's actual source GPU draw can separately close the upload and program
boundary: validate its compiled shader, constant buffers, textures and
depth/stencil against its own output before substituting original operands.
The source diagnostic's one-hot actor carrier is not the original packed
material/slot word; bridge that representation explicitly in counterfactuals.
Combined receiver instruction controls can agree on original inputs while
source-only image residuals remain. A source RenderDoc run without its vendor
temporal tail admits only pre-temporal inputs independently proved equal to
the complete accepted source sequence; it cannot replace that beauty movie.

Equal particle module values still omit playback state: noise scroll, emission
accumulators and module random streams have a separate read-only getter
representation. The Lab's playback-state contract authenticates that selected
native framing; actual values need their own bounded component/query identity.
Keep state and particle-array queries separate and never replay observed states
into the source simulator. A late draw can be selected from the own movie's
first retained Present, whereas stalled root-Play QPC is not a body-phase clock.
Join draw packets using drawEpoch; the corresponding presentFrame is a different
counter. Complete raw draw operands can remain usable when whole-movie or
particle-state admission fails independently.

The post-original-Tick particle query can already contain the initial warm-up;
an owned source probe's unadvanced Play observation is not its counterpart.
Use the independently observed first root increment, then the preceding
original Tick's float delta. Differencing accumulated body clocks introduces
rounding that can change noise integration even when public clocks agree.
The root's public time can stop at its duration and must not supply later
increments. On selected local systems the original deltas reproduce both the
hidden scalar fields and same-seed CPU particle trajectories exactly. That
closes those component-history comparisons, not automatic source playback,
emitter transforms, GPU placement or beauty pixels. A missing captured engine
hash permits metadata-gated reflected values but cannot admit native getter
bodies; a recorded mismatched hash must still reject.

The body-cadence initialization and particle-root warm-up are separate scalars.
An extra initial body-clock delay can dominate later noise/trajectory errors
even after original Tick increments replace body-time subtraction. The tested
editor also quantizes requested capture increments before exposing deltaTime;
record actual consumption instead of calling the setter an exact replay.
A narrow source-local control can initialize once from the authored prefab
seed, advance its own simulation on those scalar increments and pause automatic
advancement to avoid double consumption. It never restores observed particles
or hidden state. Bind one source lifetime and preserve the end of native
coverage; a later generation is not silently substituted. Empty native queries
remain useful before emission even when a visual trace omits empty renderers.
The local control has also been exercised during complete source rendering:
check its actual instance, update coverage, emitted seeds and lifetimes beside
the unchanged body-pose gates. Keep those CPU observations separate from native
GPU placement and from measured image error. A movie replacement must rebuild
its own spatial scores; old sparse-stage/residual attachments stay with the
movie they measured.

The main measured viewer now binds complete native-resolution spatial scores
to the exact selected review, comparison and source/native image pairs. Decode
the authenticated native RGBA bytes directly, with fixed boxes declared before
measurement. Reject another review, swapped pairs or incomplete frame coverage.
Region names describe display rectangles containing background, not semantic
face/particle ownership; an early effect crossing a face box can dominate its
maximum. Preserve both whole-frame colour errors and local channel/pixel-share
errors rather than presenting a mean as reconstruction completion.

A public-clock/count-only particle experiment may prepare the same operational
source scalar-update recipe, with its weaker proof scope stated explicitly.
Authenticate the own original root warm-up, float Tick increments, movie/query
mapping, deterministic source prefab/material and one observed lifetime prefix.
Keep this preparer separate from the full-state gate: matching public time and
count admits neither native positions/velocities/lifetimes nor GPU placement.
The renderer receives scalar updates, not captured particle arrays. Respect each
source contract's reference shape; the full-cadence validator owns its path/hash
references, while the experiment receipts also record byte lengths.

A correct host-side startup subtraction does not prove the particle engine's
actual clock or first burst. A start-delay operation can leave the observed
engine time below the immediately preceding burst-boundary float, while the
requested scalar receipt still passes. Check actual public float words and
counts against independently bracketed queries. Direct scalar source replay
can isolate that defect without assigning captured state, but a post-Present
query is still not a draw-local particle witness. Require actual rendered
comparisons before admitting a query-clock repair as a pixel improvement;
retain particle-generation, draw-consumption and temporal-history boundaries.

The actual source shared-prefix trial can match every selected public count
and time while increasing the first images' error. Retain that negative result;
it does not justify a full render or a pixel correction. Private Unity projects
may contain physical C# copies: compare the selected files before launch instead
of treating a successful root edit as evidence that the trial ran that code.

An identical compressed mask chain does not close its scene-colour sampling.
Join the actual retained pixel program's texture/sampler operands to the bound
descriptors, and compare the compiled source branch independently. RenderDoc and
D3D11 sampler enum numbers are different vocabularies. A retained native linear
scene sample versus a source point sample supports a bounded source trial,
without establishing same-visit particle geometry or temporal ownership.

The actual compiled shared-refraction source program can be isolated on common
native geometry, scene texture and depth after its native vertex adapter first
passes every original output. Keep that adapter gate separate from the source
program's remaining differences. Scene lookup from interpolated clip position
can differ from the selected native program's raster SV_POSITION expression;
test that term independently before changing a source material branch.
Sparse used masks do not repack semantic inputs: preserve the complete declared
carrier, including an unused lane before a used w component. The unchanged
source transpile must reproduce its actual compiled outputs before a probe is
interpreted. Explicit SM5 integer literals represent words, not float viewport
dimensions; a mistaken probe is a tooling failure, not shader evidence.

Own material observations belong at the custom capture's actual render entry.
Camera/SRP events are not coverage when that pipeline does not raise them.
Authenticate complete ordered outputs and the actual selected values before
admitting a branch change. A before-render material read remains weaker than
GPU consumption or exclusion of a later writer; it neither mutates the material
nor establishes original draw ownership. Re-evaluate saved observations in a
fresh process when the auditing code changes after import rather than claiming
that an already running module executed the new bytes.

An opening particle query after the first retained Present cannot substitute
for that draw's actual GPU geometry. The latest complete late-UI visit lacks
those opening operands even when its compiled program and static mask match
older visits. A bounded supplement can nominate several matching immediate-
context draw occurrences in one visit while retaining the same complete movie
and particle/context observations. Such offsets are draw occurrences, not
movie frames. Each nominated call is claimed once; a failed or absent packet
must not be replaced by a later call. Preserve own before/after colour, raw
typeless depth and every updated buffer/texture value per window. The separate
legacy upload chronology applies only to its declared first window. Owned
software-GPU examples establish storage/refusal behaviour, not live native ABI,
coverage, particle ownership or source parity. Join all received windows to
the complete original call journal before interpreting them.

Partial nominations do not invalidate independently complete packets. Keep the
strict all-window gate and a separate partial reader; the latter must use the
same payload checks and original-call journal joins, with absent/failed windows
visible. A journal with fewer matching calls than a nominated offset proves
that nomination was not reached, rather than lost payload. Equal native
mesh-job return bytes and same-Present GPU vertex bytes establish a bounded
output/value join only. Match public particle fields independently; a matching
query after that job cannot be described as its preceding input. Neither join
establishes an atomic snapshot, exclusive writer or reconstructed simulation.

Face base colour and face-mask sampling are separate consumer claims. A
correct mask alias and a correct global mip-bias upload do not establish that
the Forward base lookup uses that bias. Check the executed compiled source
branch with its actual constant values: a biased body/outline branch elsewhere
in the same program cannot stand in for an unbiased face branch. The selected
Endminf face base uses SampleBias; its source correction stays behind the
authenticated face material/texture selector and preserves body normal/LUT
selection. Retain local image comparisons and regressions separately from the
whole-frame mean.

Face highlight filtering is a separate lookup claim. Equal complete texture
bytes and correct importer settings do not establish the executed sampler:
the selected native face Forward lookup uses bilinear/repeat, while a generic
point/mirror-once override can remain selected in compiled source code. Scope
the texture sampler correction to the authenticated face branch, then check
the actual GPU sampler and selecting constants. Preserve broad and tight
mouth-region regressions independently; a smaller whole-frame mean cannot
establish the mouth's interior shading or the mask's shadow-layer structure.
The face base and highlight use the same native linear/repeat state. Share
the explicit base sampler in that face branch instead of allocating another
texture-owned sampler: other Skin/outline variants can otherwise exceed the
SM5 sixteen-sampler limit even when the selected movie variant compiles.
Keep the generic point/mirror-once highlight route for other variants and
verify both compilation and actual face GPU selection after changing linkage.

A material-detail supplement must start before the requested face pass.
Selecting the body's Forward draw can omit earlier facial draws in the same
frame. A movie-relative camera-prefix scope selects the exact five-MRT
producer after the visit's own first-retained-Present time bound and retains
subsequent opaque and blended material operands. Join that packet to its own
movie draw epoch; the requested time bound is not a guaranteed movie frame
number. Earlier atlas casters and earlier camera writers remain outside this
scope. Offline owned-resource replay proves retention/refusal behaviour, not
future live coverage, native source poses or complete animation parity.

A full five-MRT producer is a distinct recorder projection from the narrower
normal/emission writer. Its normal resource must join RT3, but a false
`normalEpochCandidate` does not invalidate independently complete five-target
before/after outputs. Validate every MRT and depth/stencil pair in that case.
The copied scene can precede later LDR/UI draws within the same Present.
Bound the packet by its own Present and list draws after the scene copy
separately; do not reject intact earlier inputs or attribute later writes to
an earlier image. Full material readbacks can greatly stall that Present.
Preserve actual cadence and the own movie frame index, while independently
admitting checked material operands. Original-program replay validates retained
operands, not reconstructed material shading or a new movie score.

Material-frame stage diagnostics must keep their own source pose, camera and
engine-clock gates. Reject inherited pose-catalog flags that disable stage
exports or restore an unrelated effect clock before starting a source render.
An authored origin and the retained camera view can drive a source-computed
shadow fit while the actor hierarchy stays local; do not copy a retained light
matrix or move the later pose catalog into a large world frame. Equality of
serialized fit matrices does not prove actual GPU uploads or shadow pixels.

Select a consumed character-atlas rectangle from its shader's selector and
draw-owned offset/scale constants. The character index and its atlas rectangle
are different identities: slot index zero need not occupy the top-left tile.
Keep earlier caster ownership unproved when the prefix starts at the camera
producer, even though the later consumer retains the full atlas bytes. A wrong
tile or empty shared-pixel set must produce a withheld/explicit empty result,
never a nonfinite score or an image-error search for the best rectangle.

Before extending a shared analysis producer, preserve its exact historical
bytes for retained review receipts. Use the explicit scoped analysis-source
archive; preserve recorded lengths, digests, pixels and verdicts. This does not
permit redirecting native inputs, capture payloads or current render inputs.

For contour diagnosis, compare outline expansion separately from the base
projection. Static mesh data from another visit and first-window outline
material values make that control conditional; retained current banks alone
do not prove the current frame's complete IA/material state. A matched
expansion under that condition is not justification for widening the outline
to hide a remaining projection, lighting or temporal residual.

A complete movie's nominated mesh-bank set is not necessarily the complete
actor. A transparent renderer may contain independent cloth chains absent from
all nominated meshes. Check original bone identities and bindposes before
reconstructing a missing bank from shared source paths; a common ancestor or
matching names cannot supply its independent simulated children. WebUI pose
coverage must name the measured mesh scope instead of implying every garment
was validated.

Keep the authored-world hierarchy probe scoped to the independent first cloth
computation. A later source-pose catalog compares renderer-local palettes in
the ordinary local scene basis. Carrying that large world translation into
the later catalog adds float32 cancellation error and can exceed fixed pose
bounds. Clear the probe after constructing the source initial step; preserve
the failed comparison and recheck the same bounds instead of loosening them.

The accepted late-UI packet closes the earlier HDR-only operand gap; that older
movie remains incomplete. It uses an own-Present body anchor and declared shared
UI candidates, with ownership established by changed RGB below. Full camera
depth needs the eight-byte typeless reader and row-pitch bound. Retain and budget
every draw-local copy even for repeated identities; intervening writes forbid
unproved deduplication. The actual sidecar/replay adapter exercises these cases.
Movie-relative post-body capture must not arm the unrelated legacy material
package, whose failure can abort an independent movie pool.

The received late-UI scope now closes that operand gap independently of the
earlier incomplete movie. Original UI replays match colour and depth/stencil;
direct before/after RGB changes identify the visible portrait among the shared
program candidates. The existing source sprite and fragment formula each match
on retained native inputs. A replacement pixel probe must preserve the native
varying register layout, including unused intervening registers; a truncated
interface can manufacture a false shader mismatch. These isolated controls do
not prove source geometry, depth or full source rendering. Actual source mesh
and component-transform observations bound a small remaining corner-placement
error without fitting it away. A common-UI probe using an earlier own-visit
native/source depth pair isolates silhouette-mask differences; it does not join
different visits' beauty pixels. Keep depth-mask coverage distinct from colour
edges already affected by temporal/post composition, and retain actual Present
timestamps when synchronous operand readbacks interrupt pacing. The fulfilled
late-UI request is retired; exhaust these retained inputs before another capture.

Present-paced review validation must check the browser-visible stream and MP4
container durations as well as decoded frame PTS. Reordered video packets can
preserve a final decoded timestamp beyond the container's declared duration,
causing browsers to stop before that observed closing image. Retain the original
panel recipe and native intervals; encode without packet reordering and prove
that both durations include the closing PTS, with only the small final packet
duration treated as an encoding detail. A playback-container correction does
not change pixel measurements or establish temporal-history parity.

The actual Unity-compiled source portrait pixel program and uploaded texture
also pass the common-input test, beyond a separately compiled formula. A late
same-visit source primary-depth diagnostic with current source owners inside
the unchanged matrix bounds leaves only a negligible portrait output residual.
This excludes a large late depth-mask defect at that packet, without admitting
source quad placement, startup banks, particle cadence or temporal composition.
Keep diagnostic report status and complete source movie admission separate.

Offline D3D11.1 constant-buffer range adapters must validate alignment and range
before replay. A void binding call can silently reject an invalid range and
manufacture a shader failure. Preserve the actual logical range, including
legal access beyond the allocation; do not clamp it to the retained byte size.
Historical review source views may map the named offline replay C++ source to
exact archived analysis bytes, but never map its executable, an installed game
binary or a captured payload. Original receipt hashes remain authoritative.

An observational report retains its own exact parent movie when the selected
main visit changes. Admit that parent only when its authenticated intake remains
the current movie or an explicitly retained movie-history entry. Rebinding an
old shadow observation to the new main visit invalidates its ownership boundary;
validate the camera and shadow surfaces together before publishing a new movie.

The post-original-call timeline observes `CharUIModelMono.Tick`; its timestamp
does not establish when Unity evaluated the Animator or uploaded a skin palette.
A first retained draw can precede the first wrapper/query while already matching
the independent source pose described by that later sample. Preserve the actual
query interval and test every retained bank; do not invent an earlier pose from
clock order alone. Initialization state scalars and source prefab/reference
defaults are useful separate controls, not applied-pose proof. A nearly complete
first-owner match still retains any failing joint at the original identity
bounds, independently of later complete owner coverage or world-float arguments.

A conditional initial shared-bank nomination can retain a missing before-query
without fabricating a clock. Restrict it to native frame zero in the first
query context after the selected Play; reject overlap, later contexts and
non-aliased current/previous ranges or bytes. Every selected owner must uniquely
match the same first source candidate against the adjacent source countercase
at the existing identity limits. Keep the actual bracket's missing side null.
Later frames retain their normal query-bracketed audit. This conditional source
nomination establishes neither an earlier pre-Tick pose nor exclusive writer,
GPU/temporal history or image parity.

The movie plan must preserve an independently observed source seed lead at full
precision. A rounded profile lead can move the first sample beyond a bounded
scalar trigger even when the requested controls appear in the report. Verify
actual application, source write and subsequent restore counters before a full
render. When a complete source audit uses its two-frame startup proof, reproduce
their exact observation subset and identical source inputs; a common visit name
or matching tolerance is insufficient. A source-only render without DLAA can
validate pose application, but cannot replace a requested DLAA movie measurement.

A UI-specific input intake is not the standard continuous-movie contract. A
publication projection must recheck the frozen observer, original image/Play/window
coverage and explicit selected native files, preserving the original record.
Changing only its schema name would omit required dimensions and provenance.
Historical analysis-source drift likewise does not invalidate captured bytes:
preserve hash-identical old analysis sources in the named historical proof's
scope, keeping current-code validation and all native/payload checks separate.

An exact first-reset physics clock does not imply identical initial Transform
inputs. Compare source world positions and rotations before the first numeric
kernel when a terminal cloth joint fails; source hierarchy precision can differ
before the solver runs. Keeping the original actor origin is a separate control
and can worsen palette precision. Do not insert an observed joint value or
relax the identity bound to close that residual.

For humanoid NPC ACL clips the Transform stream can carry IK goals and
finger rotations with no primary spine animation. Check the Animator
bindings in their stored order against the Endfield scalar layout
(Motion, Root, four IK goals and 101 muscles). Read RootT and RootQ from
the second group of seven scalars. The Transform and Float buffers can
independently omit the last key of a loop. Alias the first sample only
for a single missing terminal interval on a confirmed loop and check
that the sample clocks coincide. A normalized centre of mass and body
orientation do not determine the Avatar's local pelvis transform alone.

For modular pedestrian NPCs, pair PrefabInfo renders with their materialCodes.
Within the matching AvatarMesh part and LOD, the signed code matches a key
of backupMaterialNameToPathHashes and the CRC32 of the case-sensitive
material stem resolved through StringPathHash. Mesh and material variant
suffixes can differ. An enabled companion mesh on a selected part can use
its sole materialPathHashes entry when the render is absent from the override
list. This also occurs on hair, ears, tails and separate iris meshes. Never
substitute the default for a failed override. For duplicate mesh stems,
resolve meshPathHash to the FBX container and subasset name, then require a
unique Mesh PathID in that container in the active asset map. A scene bake
can share the original iris name. Keep ambiguous joins conditional.

MontageNew dynamicEntities can join an accessory by prefabPathHash and the
four little-endian GUID words. Follow gpuMountPointDataPathHash to the
baked MPData MonoBehaviour. Its frame-major samples group mountPoints in
array order. Cross-check mountType against the avatar template's mountconfigs.
Multiple entries can reference Bip001_Head with different locks or offsets.
Only compare unmodified tracks when deriving a head pose. The baked samples
are in character space. Parent transforms would be applied twice if these
samples were treated as local bone transforms.

The Dijiang walk's CharacterNPR draws distinguish linear UNORM diffuse and
specular ramps from the sRGB skin LUT and customized hair base. The hair
pixel program interpolates additive to base tint by alpha and multiplies the
decoded RGB. Compare the two linear tints, secondary strand color and lobe
controls with the material constant buffer. For skin, compare smoothness,
specular, both grazing scales and linear rim color. Highlight offsets are a
signed vector even though serialized under colors. Resolve shader identities
against archived bytecode before interpreting draw constants.
The two Dijiang face pixel programs form their scene-shadow fallback by
taking the luminance of the rim-tinted diffuse albedo and extrapolating
from that scalar to the same RGB. Trace the dot product through both
multiply-adds. The shadow attenuation scalar used by a different Lab skin
variant would subtract a constant from dark skin in deep shadow.
The same walk's body and regular cloth programs share the luminance
extrapolation and ramp chroma normalization. Body skin uses base alpha
for its shadow fallback and a direct signed light dot for its ramp.
Both skin programs use an almost horizontal ambient normal. On cloth the
ambient dot keeps the bumped normal. The packed blue mask multiplies the
view ramp alpha in shade and caps the light ramp alpha in direct light.
The specular ramp uses a separate coordinate. Applying a generic indoor
fill on top of these forward terms breaks the face and hand comparison.

For single-instance face draws on the direct object-matrix branch, compare
all three renderer axes with the same sample of the baked head track after
bind compensation and placement. Cross-check mesh index count and material
constants. Multiple LODs can have the same face index count. The indirect
object-buffer branch requires its own draw-time data. A close match supports
the sampled pose only. A divergent live head direction does not identify a
different montage, and frame-end resources cannot prove the live pose.

Uniformly decoded animation keys introduce another precision boundary. Interpolating
their already normalized quaternions can differ from decompressing the source ACL
at the same float32 scalar before constructing the hierarchy. Keep this separate
from scalar-clock and solver-clock errors. In the reconstruction Lab's initialized
source control, direct decompression closed the first world-position input and
post-constraint residual at unchanged identity bounds, with no observed pose input.
The ordinary body sampler remained unchanged. Explicit-time decoder observations
must carry a policy marker and cannot be imported as uniform key assets. A full
CPU-bone/native-bank comparison still does not establish actual source GPU upload,
temporal history, particle placement or beauty-score improvement. Older ACL native
consumer contracts must pass their selected-build gate before their normalization
or branch interpretation is cited as current evidence.

Actual source GPU bindings need their own observation after a CPU palette match.
Compare source mesh channels and computed palette bytes to the complete bound
GPU ranges/strides, then establish the compiled read branch is enabled. Stripped
resource names cannot supply semantic ownership. Exact source current-buffer
bindings do not prove previous GPU data, evaluated vertex positions, final raster
pixels or temporal history. An isolated source-only, no-DLAA observation must
remain separate from a complete scored render. When a maintained producer changes,
archive its exact historical bytes for unchanged prepared data or regenerate
the preparation; never change a prior receipt's hash to match the new producer.

Combined movie, pose-window and late-draw recipes must also pass the actual
production runtime configuration reader. Printed CLI settings, source hashes
and a successful build do not exercise its cross-scope rejection rules. A
bounded external example can isolate that reader with handshake name generation
stubbed, without attaching to the client; actual ready state and provider
coverage remain separate live observations. A rejection before provider output
does not supply draw, particle or movie evidence and does not prove a game crash.

A bound D3D input-layout object can have no elements. Preserve its complete
declaration rather than equating a nonzero object identity with vertex-buffer
dependencies. A fullscreen replay may use that empty declaration only while
independently proving the original vertex shader accepts SV_VertexID alone.
Exact moving caster/Forward bank bytes, resources and ranges can close the
palette-publication question for the selected meshes; source pose computation,
receiver pixels, temporal history and particle placement still need their own
comparisons.

Preserve the normalized ACL sample scalar separately from an Animator's
derived seconds and the shared-effect root clock. A neighbouring float32
normalized value can pass a seconds tolerance yet put one world-space reset
point in another float cell, which a cloth constraint can amplify into a
previous-bank identity failure. Compare the same imported clip at both scalar
values before attributing that residual to solver timing or palette publication.
Any source sampling control stays explicit, bounded to the independently
recorded scalar difference, and independently checked against the resulting
source/GPU banks. It must not replace Animator progression, introduce captured
pose arrays, widen identity tolerances or become a universal UI start delay.

Particle-system time, remaining-lifetime age and emission generation are distinct
observations. A non-looping system can clamp its public time at its duration
while live particles keep ageing, so equal system times do not close position
correspondence. Match full hierarchy/material counterparts and unique random
seeds, retain incomplete seed sets, and compare declared simulation spaces and
authored world origins independently. Same-age source interpolation can test a
phase explanation, but it is not a playback correction or an exact integrator;
large residuals can remain at matched age. CPU component correspondence still
does not identify the original GPU billboard/mesh draw.

A clock/count-only cohort can retain particle stride/field declarations while
omitting copied-particle fields entirely. Inspect the requested lane before
calling that a truncated capture. Public time/count comparisons remain useful,
but they cannot re-establish same-visit positions, velocities or hidden state.
An earlier exact-build source simulation result can inform a declared candidate
algorithm; do not relabel that earlier visit's state parity as current evidence.

Check emitter matrices and local particle states independently. Equal emitter
rotation/scale with only microscopic origin-adjusted translation differences
does not explain large local trajectory drift. Compare the first common
observation and later position/animated-velocity histories before changing an
emitter transform. A manual ParticleSystem simulation or a schedule using the
recorded frame delta is a separate control; it must establish its own relation
to automatic simulation and cannot inherit native parity from matching seeds.

Separate velocity generation from position integration. Same-seed base velocity
and initial lifetime can agree while animated velocity and local trajectories
diverge. Consecutive observed states can test the position increment against
their own age difference and stored current velocity without fitting a clock.
Preserve short and long observation intervals separately: a source engine's
maximum particle step supplies a declared comparison category, not proof of the
native engine's maximum or internal subdivision schedule. Matching short-step
increments does not identify the noise-kernel inputs or prove birth-state parity.

A stable texture name and PPtr do not preserve its image data or mip chain
across builds. Reuse must compare the independently extracted selected native
payload, dimensions and complete mip layout as well as the sampled view. A
smaller captured texture establishes residency only when its bytes equal the
corresponding original source mip tail. The reconstruction Lab's shared
refraction investigation found a changed authored chain under the same texture
identity; prefab, material and Shader agreement alone missed that stale source.

Renderer getter observations and GPU publication need separate joins.
`isVisible` may refer to another camera, and equal cached/Transform matrices
do not prove that a particle vertex buffer was generated or submitted in that
frame. A buffer-upload observer must state which bind classes and anchor window
it covers: a constant-buffer history cannot establish vertex upload timing.
Map/Unmap identity and caller stacks are API chronology, not proof of written
byte ranges, object lifetime, deferred execution or earlier CPU field writers.
An observed vertex Map/Unmap after a camera can coexist with an earlier CPU
mesh. A native output join needs its own system-data identity, task/header and
invocation/query intervals, followed by actual GPU byte comparison. Named
static consumer/read paths and a successful build establish no live callback
ABI or exclusion of other writers. Native observations stay offline comparison
inputs, never source-renderer geometry.
An exact returned-native-output/GPU byte match does not make a different Play’s
camera or particle query comparable. Keep each Play anchor and failed lifecycle
window explicit; camera ordering is unavailable on a mismatch. Same-named
effects may play before the selected entrance, so observer enrollment and GPU
arming must share the authenticated actor selection. A first query after
selection is not an after-Play observation and proves no earlier coverage.
A byte-equal native output and its upload may both precede the same Play’s
first camera. That observation rules out a universal unpublished-mesh delay;
it does not retime an older movie. Keep original Play and later journal-start
Presents separate. A failed window closure does not erase independently
checked retained outputs and must not be silently made complete. Particle
queries can straddle simulation updates; snapshot native channels around the
matched producer before attributing residual geometry to arithmetic. Separate
before/after copies, even when equal, establish no global atomic state.
Match channel semantics to the getter's destination fields, not a declaration's
names: the particle-input investigation found colour and random-seed labels
reversed while their captured offsets and bytes were sound. Preserve the raw
declaration and correct the analysis mapping using the selected getter body.
The matching later public query can agree in position, velocity and converted
lifetime while an earlier query names a different simulation update. An
own-matrix camera-space roundtrip can also change a float32 head-anchor verdict;
keep that as a conditional arithmetic control until the executed native branch
and complete attributes are established. Neither result supplies the clock or
first-frame input ownership of an older movie. A new reference must combine its
own movie, pose, particle inputs, native output and GPU/camera anchors.
[Particle matrix](../../scripts/game_data/endminf_particle_matrix_native.py) and
[quad stages](../../scripts/game_data/endminf_particle_quad_native.py) own exact
native authentication and conditional ordered-replay boundaries. Evaluated
current sizes differ from public birth sizes; zero-fill calibration needs its
runtime initializer. Observed operands now close every retained quad POSITION
word, including the same-Play first-frame native/GPU match. Current-CPU rounding,
other attributes, native curves and source simulation remain separate. Retain
public-getter failures, capture stalls and missing closing palettes; observed
ages/birth values never become source inputs or transferable image scores.
Isolated Unity curve evaluation improves the mathematical size control without
proving the native evaluator. See the module docstrings for admitted branches.
A first retained Present can associate distinct current and previous source
Ticks. Preserve that own palette comparison instead of assuming the initial
shared-bank alias seen in another visit. Source initialization may be computed
in the authored world frame and transported as source-only local transforms;
moving the whole comparison scene into large coordinates changes float32
translation precision and must retain its separate numerical verdict.
Retained full-movie banks and earlier producer/Forward stages can independently
confirm that relationship; a missing closing bank remains missing even when
every retained bank matches. A movie that retains its first Present at/after
the deadline must keep the final palette interval open through that same
Present. A fixed QPC cutoff can otherwise retain a real final image without
its current pose. Do not substitute a predicted or different-visit bank.
The combined follow-up observes complete final-image banks with that corrected
policy. A change in recorded first-root duration still requires a fresh source
initialization computation; completeness does not authorize carrying prior
local startup transforms into the new visit.
The shared particle burst initializer has the same visit boundary. A fixed
defer from an earlier first update can preserve birth lifetimes and XY bounds
yet change age, depth extent and later alive count. Compare this visit's own
first root step and body/root offset before attributing an opening image gap
to geometry arithmetic. A bounded scalar initialization experiment is separate
from an observed particle-state replay and still needs its own image verdict.
Source-only pose validation is separate from render-pipeline completeness.
Public particle getter colour is distinct from the renderer's packed vertex
colour. Compare each with its corresponding consumer: a source GPU draw can
match native packed colour while a public getter comparison differs. Input
layout aliases also require actual IA offsets and VS reads; a semantic name
or shader comment alone cannot assign a custom-data stream. Likewise, an
original CoC kernel reproducing the source CoC from source depth localizes a
difference to depth input rather than proving a shader arithmetic defect.
These bounded checks do not establish full source image or hidden-history parity.
An isolated Unity project must physically retain root Generated pipeline assets
as well as selected subtrees, and resolve GraphicsSettings' custom pipeline GUID.
Repairing that clone can pass bounded render gates without retroactively
changing an earlier failed report or establishing full movie image parity.
Keep raw native observations offline and retain earlier failed arithmetic controls.
Native callback cleanup must also retain borrowed clock/context owners when
bounded quiescence fails; keeping only a trampoline and byte storage does not
preserve those dependencies. Report that failure rather than publishing an
apparently complete observation window.
Combined observers must also preserve the accepted movie epoch when a later
Play is refused. Retain sibling image and geometry reservations for every copy
phase, including a sibling that opens later in the frame. A saved receipt with
dropped draws/images/operands or unobserved bound vertex layout is diagnostic,
not complete. EndfieldCapture's graphics controller and post-body sidecar now
enforce those rules. A bounded public-sidecar WARP example establishes local
completion/failure preservation only, not injected execution or live coverage.
The previous combined recording request is held after these repairs; reuse
retained observations and require a specific remaining observable gap before
asking for a new consolidated visit. Historical runtime preparations must not
be reused for rebuilt binaries.
Texture freshness therefore belongs in the same source closure. Captured GPU
bytes remain comparison evidence and must not replace installed source bytes in
the renderer. The durable example and its boundary are owned by the Lab's
`docs/rendering-effects-and-post.md`.

## Stored prefab, render and collision closure

These are stored definitions: `exact` identity/framing does not imply live
instances, activation, floating-point evaluation, deformation or appearance.
The linked modules' **Evidence and admission boundary** docstrings own route
admission, independent reads and exclusions; generated inventories stay local.

- [Scene reader](../../scripts/game_data/unity_scene.py) and
  [scene gate](../../scripts/game_data/unity_scene_corpus.py): reciprocal component
  and full Transform chains, physical source/offset/CAB/PathID, per-collider TRS
  and convex-selected geometry. Shared Meshes have distinct collider placements.
  For dynamic prefabs requiring saved activity, the dedicated GameObject
  JSON can omit the tag, art tag and `m_IsActive` after the name.
  [Prefab extraction](../../scripts/game_data/unity_prefab_acl.py) pairs
  the JSON with same-pass Raw bytes by recorded length and SHA256, reads
  through EOF with the scene reader and excludes disabled subtrees.
  Cache entries predating this check cannot establish saved activity.
- [AssetBundle prefix](../../scripts/game_data/unity_asset_bundle.py): only actual
  container GameObject pointers label prefab roots; preloads do not own them.
  [Mesh composition](../../scripts/game_data/unity_scene_meshes.py) extends saved
  scene references with a separately admitted current cooked-Mesh selection.
  [Box supplement](../../scripts/game_data/unity_box_corpus.py) proves its own
  layout/assembly, without widening original receipts or other primitive scope.
- [Renderer supplement](../../scripts/game_data/unity_render_corpus.py) and
  [raw reader](../../scripts/game_data/unity_render.py) retain material order,
  static-batch fields and the Enlighten tail omitted by dedicated JSON. Missing
  filters, unwitnessed external slots and ambiguous CABs remain explicit gaps.
- [Complete source directories](../../scripts/game_data/unity_source_directory_corpus.py),
  [v22 metadata](../../scripts/game_data/unity_serialized_directory.py) and
  [TypeTree decoding](../../scripts/game_data/unity_type_tree.py) close selected
  directories/bodies independently. Generic Material/Shader fields omitted by
  dedicated JSON survive; property-name agreement is `structuralOnly`.
- [Mesh](../../scripts/game_data/unity_mesh.py), [Texture2D](../../scripts/game_data/unity_texture.py)
  and [texture decoding](../../scripts/game_data/unity_texture_decode.py) admit
  exact owner-archive ranges and supported channels/mips. UV0/UV1 stay distinct;
  [UV1 projection](../../scripts/webui/assets/mesh_uv.py) first reproduces published
  UV0 bytes. Stored channels/samplers do not establish executed shader roles.
- AnimeStudio Mesh `.obj` exports carry every decoded vertex stream. Plain OBJ
  lines (`v`/`vt`/`vn`/`g`/`f`) keep the earlier byte layout: X negated, faces
  reversed, UV0 only. Namespaced `#@` comment records, which standard OBJ
  readers skip, follow the `vn` block in `v` order: an `#@endfield-obj-streams 1
  vertices=N` header, then `#@channel <name> <dim>` plus one `#@<name>` record
  per vertex for `uv1`..`uv7`, `color` and `tangent` (mirrored: X and W
  negated), `#@skin` (4 bone indices + 4 weights), `#@bindpose unity` (row-major,
  Unity space), `#@bonehash`, `#@submesh` ranges and `#@shapechannel` /
  `#@shapeframe` / `#@shapevertex` blend-shape deltas (X negated). Exports made
  before this writer change have no `#@` records; consumers must keep their
  UV0-only fallback for them. The records are the decoder's arrays verbatim:
  they establish stored streams, not which stream a shader samples.
- [Resource joins](../../scripts/game_data/unity_render_resources.py) use actual
  external tables and unique physical targets; CABMaps locate candidates only.
  LODGroup PPtrs prove stored membership, not camera-selected LOD. Unproved
  static-batch transforms/ranges remain excluded. Model placement and prefab-local
  collider matrices stay separate; the runtime selection/registration/root/parent/
  world-transform join remains `unresolved` in
  [DynamicStreaming](world_dynamic_streaming.md#model-instantiation-and-collider-control).
  Choose a scene-loading witness for that route; more solver/crate samples cannot close it.

## Stored shader evidence

[Program framing](../../scripts/game_data/shader/programs.py),
[parameter framing](../../scripts/game_data/shader/parameters.py) and the
[corpus gate](../../scripts/game_data/shader/corpus.py) close selected baked D3D
programs independently. Executable tokens establish stage; a serialized vertex
carrier may include fragment code. Sparse descriptor IDs are valid keys. The
parser correction needs fresh exporter admission when deployed; fresh Shader-only
admission never renews older collision/render receipts.
[Publication](../../scripts/webui/assets/shader_analysis.py) binds immutable
Material artifacts only by physical Shader identity/raw hash and artifact hash.

[Material tables](../../scripts/game_data/shader/materials.py) preserve overrides,
defaults and field alternatives as `structuralOnly`; keyword-superset cohorts
remain `conditional`, with unknown valid keywords blocking selection.
[Instruction evidence](../../scripts/game_data/shader/instruction_corpus.py)
proves bounded compiled register/field references, with unsupported/control-flow
limits explicit. The studied Lit candidate's texture/mask/detail arithmetic does
not establish live uploads or justify a game-faithful base/tint preview.
[Saved draw comparison](../../scripts/game_data/shader/capture_corpus.py) keeps
registration, draw identity and same-draw texture content distinct. The studied
lifter cohort has no retained draw: effective variant, constants, formats/mips,
samplers and source Material ownership remain `unresolved` before appearance claims.

The Endminf amber ribbon capture contract in
[`endminf_amber_trail_capture.json`](../../scripts/game_data/contracts/endminf_amber_trail_capture.json)
authenticates current M46 source shader variants, sampled texture identities,
material buffer layout and selected native inputs. Fresh installed-carrier
extraction corrected obsolete pixel programs. The current plain SRP pair also
renders trails: `_USE_TRAIL` is diagnostic, not a renderer identity. Shader
prefixes and texture descriptors only admit candidates; material identity
requires full archived shader, texture and material byte joins. Material byte
508 is `_BlendTint.a`, not the legacy `_UseBlend` property. Stored tint RGB is
sRGB; uploaded constants carry Unity's linear conversion, with unchanged alpha.

Retained M46 indexed billboards have zero referenced vertex RGBA and do not
change colour; the first dormant owner replays byte-for-byte. The visible
ribbons instead use non-indexed `DrawInstanced` triangle strips. The corrected
lane preserves the real vertex/instance starts, each input-layout-consumed IA
slot, full constants, three sampled textures, fixed state and each owner's
preceding colour/depth. A bound index buffer is not an input to that call.
The complete strip packet joins all M46 source inputs and has positive
referenced alpha and changed colour. Each of its three retail owners replays
on retained inputs with zero differing packed colour pixels. Shared material
identity alone did not establish this renderer contribution; exact replay did.

The reconstruction exposed two transport errors. Unity 6's active-colour-space
trail baking darkened vertex RGB compared with the retained retail bytes;
the lab runtime corrects that transport while preserving the authored flag.
Retail sampling uses bilinear Repeat for main/flow and Clamp for colour.
The earlier reconstruction used Clamp and Mirror on those two roles. The
material-specific recovered sampler tuple corrects this and materially reduces
the proven entrance-peak error. A stale lab flow image also bound at the wrong
size. The reusable native-texture builder and Unity importer now gate on the
selected native inputs and current source payload, preserve BC7 bytes and bind
the current single-mip flow. GPU inspection proves its byte join, but that
replacement did not change the sampled image metric. Do not infer an image
cause merely from a corrected descriptor.

Ribbon geometry and timing remain open after these fixes. Wall time since
`CharEffect.Play` and global shader time do not establish particle simulation
age. The capture observer now queries the already authenticated root's
`ParticleSystem.time`, count and playing state beside exact-owner Animator
state reads, on the original Play thread. It revalidates particle/GameObject
instance identities, retains its native query interval and fails closed on
missing APIs, invalid state or identity changes. This is a direct root clock;
the child trail clock remains an unresolved join. The verifier reports native
root-clock brackets without assigning child ages or fitting simulation phase. The new packet provides valid brackets for every
retained strip and all three retail replays remain exact. A body-clock
comparison, conditional on supplied owner mapping and native stage origin,
finds matching strip topology after removing only complete duplicate endpoint
records, byte-identical colour and sub-millimetre positional differences.
This constrains geometry without promoting the root clock to child identity.

GPU payload inspection verifies every mip of all three sampled textures.
A separate pixel-shader substitution keeps retail vertex outputs, geometry,
textures and preceding colour/depth intact. Its unchanged retail-shader
translation is exact; the corrected lab pixel shader differs only by packed
colour rounding at a few pixels. That test excludes lab vertex UV transforms
and downstream composition, which remain independent boundaries.

The shared Character Info refraction effect keeps its authored fixed seed;
update history can still change integration, custom data and unsorted order.
Retained-Tick replay improves the early `CharEffect/trail` residual at the same
endpoint. The Lab cadence builder requires consecutive stable root/state/thread
observations and unchanged endpoint tolerance; this diagnostic does not fit seed,
delay or material, or prove a child clock. The accepted two-phase result is below.

Shared-strip admission requires the
[reviewed two-phase contract](../../scripts/game_data/contracts/endminf_shared_strip_capture.json),
same-Play root-clock brackets, complete consumed inputs, MRT/depth before/after
and changed colour. A shared root/program or earlier exact replay cannot identify
Endminf: publish Play only after its same-thread entrance Tick and root recheck.
The accepted target-visit packet closes the request; its retained-clock,
burst-only correction and remaining child-clock boundary are recorded below.

## Exported models and content comparison

[FBX normalization](../../scripts/game_data/fbx_normalize.py) bounds malformed
input and removes SDK variability without changing geometry or source identity.
Its conditional `fc` grouping excludes instance/pose/bind values; `fv` retains
those values and equates matrix compression encodings. Neither changes original
bytes/hashes or proves equivalent deformation, Unity identity or runtime use.
The module docstring owns the exact exclusion policy.

[Animator coverage](../../scripts/game_data/animator_coverage.py) and
[FBX inventory](../../scripts/game_data/fbx_inventory.py) compare reciprocal source
attachments with exported geometry. Count equality is attachment coverage only.
The selected sheep's independent Mesh/FBX comparison includes its horns; bright
emission and weapon-style names do not establish missing geometry. This does
not generalize to other exports or game shading. Dependency closure crosses VFS
layers, same-chunk offsets and built-in Resources; duplicate sibling names need
exact ImportedFrame attachment. Unlocated door CABs remain partial in current
and previous exports; similar names cannot supply missing geometry.

## Evidence order

Prefer authored paths/direct table keys, source-root/CAB/PathID PPtrs, exported
component dependencies, material references, exact media/controller consumers,
stable normalized identity, then labelled name/token similarity. Preserve source
roots, LOD/state suffixes, slots, roles and evidence kind; global PathID uniqueness
in one export never supplies a general identity rule.

## Bundle identity and dependency joins

[CABMap](../../scripts/game_data/cabmap.py), [dependency gate](../../scripts/game_data/bundle_cab_dependency_corpus.py),
[exceptions](../../scripts/game_data/bundle_cab_exceptions.py) and
[external identity](../../scripts/game_data/bundle_external_identity_corpus.py)
own exact container/graph joins, not object ownership, load order or runtime use.
AssetMap containment needs verified source **and offset**; missing rows do not
mean empty Bundles. Parse-only classes explain the measured no-AssetMap group.
CRC32-only label interning caused historical dependency residuals; raw container
keys correct them, while the different-CRC UI mislabel mechanism remains open.
The manifest-only dependency residual's authoring cause is unproved. Authored
`unity default resources` reaches the installed Capsule Mesh, without proving
runtime resolver execution; the separate CAB-shaped external remains unlocated.

## Refresh

Use [maintained commands](../../scripts/README.md) and the
[page registry](../../scripts/webui/pages.py) for extraction/build scope; `debug`
selects every class. Decoded Unity documents use
[UnityObjectStore](../../scripts/game_data/unity_store.py); converted media and
[Sprite crops](../../scripts/game_data/sprite_crops.py) preserve logical paths.
These decoded exports leave semantics, rather than exported binary framing, open.

## MonoBehaviour: from anonymous objects to named fields

[Census](../../scripts/game_data/monobehaviour/census.py),
[MonoScript catalog](../../scripts/game_data/monobehaviour/monoscript_catalog.py),
[layout naming](../../scripts/game_data/monobehaviour/script_names.py),
[field semantics](../../scripts/game_data/monobehaviour/field_semantics.py) and
[table keys](../../scripts/game_data/monobehaviour/table_keys.py) separate exact
script/layout identity, occupancy and key membership from ownership/execution.
Their docstrings own the admitted UI, timeline, hierarchy and table-field routes.
PPtrs retain `exact`/`container_only`/`contradicted`/`unresolved` states with no
global PathID fallback. Null-only/single-value fields are authored defaults.
Numeric keys are unusable without a consumer; `key_of` covers the recorded sample,
not every distinct value. `mostly_key_of` exceptions do not choose between another
key space and absent content. Subtitle IDs/placeholders remain distinct from
proved table references; see [Story recovery](../webui/story_recovery.md).
Missing provenance on older Material/TextAsset/AnimatorOverrideController exports
withholds cross-file checks; targeted admitted bodies can close their own scope.

## Controllers and Sprites

Decoded controller layers/states/transitions/blend trees/paths close the stored
controller-to-clip chain, without observing runtime state selection. Endminf's
entry-selected overview state references its exported uncompressed 60 fps clip;
the requested start/loop/transition clips exist. Sprite crop documents reproduce
AnimeStudio pixels via resolved texture PPtrs; name equality is not identity.

## Current strengths

- WebUI asset and Story-media indexes, renderable asset-entity grouping,
  material/texture/shader/controller/animation/audio/video links, exact
  character post-model enumeration and baseline prefabs, and selected static
  world placements and gameplay/entity associations.
- Gameplay-to-image/model links and playable Wwise-event media candidates for
  projectiles, character skills, and bounded enemy ownership; debug-only audio
  semantics keep Event identity, media id, and each physical
  `(storageRoot, relativePath)` occurrence separate.
- `chen` and `chenpast` are separate identities (`P_actor_chen_*` versus the
  independent `S_npc_major_chenpast_*` mesh family, with no shared model
  PathID), so folding them is a display-layer error.
  `webui/overrides/character_merges.json` is applied in the browser, never by a
  builder, so a merge there overrides this for every reader while generated
  data stays correct and the contradiction is invisible in the exported JSON.
- NPC CPU-animation templates have a native-gated path rule
  (`npc_animation_template_native`) joined to effective source/CAB/PathID and
  declared base and blend-tree clips; a validMontages tag describes authored
  hierarchy, not runtime montage selection or Character Info ownership.

## Remaining gaps

- **How much is unexplained is a range; quote the range, not the floor.** Of
  the game-specific named classes, 382 (295,845 objects) have no
  class-specific signal when any non-null reference counts; requiring a
  reference to land on something named (a named target class or an exported
  asset type) raises it to 662 classes (331,986 objects), 71% of the set.
  `Beyond.UI.UIActionKeyHint` has thirteen filled references and none lands on
  a name. Three rules decide the count and must not be relaxed on re-measure:
  the four universal fields (`m_GameObject`, `m_Enabled`, `m_Script`,
  `m_Name`) are excluded first; public engine namespaces are excluded by
  prefix, so game namespaces such as `ScriptAnimation.*` stay in; and the
  unnamed-script class stays in. A Table-key or path-shaped string field also
  counts as signal.
- Which classes a page actually consumes (a question about consumers, not
  layouts); exact runtime prefab assembly, entity-to-renderable ownership, and
  modular NPC and VFX composition; world visibility/spawn policy.
- Material keyword/pass/queue selection and runtime overrides; native texture
  descriptors and mip payloads outside validated families.
- `InitChunkData` has entity ids/names/matrices but no prefab source identity.
  `P_prop_com_plane+1_001_01` remains a Map name-family candidate: targeted parsing
  closes the dialog actor prefab's root, reciprocal hierarchy and MeshFilter
  PPtrs through ordered CABMap dependencies, not the streamed entity's selection.
  AssetBundle documents exist in the store; absent published GameObject/Transform/
  MeshFilter/MeshRenderer classes required that targeted parse. A same-call
  entity-to-prefab resource path or CAB+PathID observation is still required.
  Current runtime capture profiles do not observe this pair. The reviewed
  Streaming native rows remain anonymous at the relevant edge, so hooking a
  nearby scene read and correlating by name, timestamp or position would not
  establish ownership. A capture hook needs a validated same-call entity id
  and selected prefab identity, authenticated against the installed native
  inputs and emitted with a bounded completeness receipt.
  Only the separate level/HLOD/grid/cluster hash contract closes HLOD Mesh
  identity; generic objects still need a streamed entity-to-prefab selection
  relation or a direct entity-to-renderer/Mesh runtime observation.
  A bounded current-build native probe rejects the generic
  `FlatBufferConvertContextV2::ConvertAssetFromImpl_Injected` internal call as
  that Map hook: it takes a conversion context and property key, reads the
  context's packed property table, and returns a Unity object pointer. A
  separate named getter reads the context's entity-name string, but the
  reviewed native path does not bind the Init row's ID/name column, a prefab
  root, and a source CAB+PathID/resource path at either call boundary. The
  managed wrapper's one literal direct caller does not supply the missing
  identity pair; other dispatch routes remain unexcluded. A checked runtime
  entity-construction caller/selection ABI is still needed before a dedicated
  capture profile can be built or a game session requested.
  A further selected-build probe of the Init group branch found an ID-keyed
  runtime map: each slot-6 numeric ID can be paired with an eight-byte value
  from a per-group runtime vector. That value's meaning is anonymous, and the
  conditional branch carries no prefab or renderer source identity. A bounded
  follow-up traced the first selected new-record consumer: the second root's
  field-3 ID is used to look up that map, the value is passed to a scope
  setup and copied into an anonymous child record. The scope puts the first
  root's selected row field-3 table and field-0 string into a conversion
  context, then forwards the map value to a dynamic callback. The selected
  group loader constructs the value as a 32-bit descriptor-slot index plus
  a 32-bit counter, rather than a Unity object pointer. The selected default
  callback uses the low 32 bits to index an anonymous context table and then
  select a 576-byte group row. The immediate helpers use the row's bit masks,
  stride and data pointer to resolve anonymous fields. The callback takes up
  to three eight-byte field values, interns each nonzero value as an opaque
  key, and appends 24-byte external-asset request records containing the
  original key, a kind value, and its local index. A named native conversion
  call appends the same record shape. A checked consumer of the matching native
  context field walks a 24-byte request vector and deduplicates its opaque
  keys into another local table; this consumer does not resolve a source path,
  Unity object, or CAB+PathID. Its execution for the target scene is unproved.
  The selected manager constructor receives the group table pointer from its
  owner and stores both a copy of that pointer and the address of the owner's
  pointer field. Thus the group-loader table and the callback context's first
  pointer alias at construction. A later mutation of that owner field or
  either manager field is not excluded by this static trace, and there is no
  live pointer receipt. In the exported target pair, both roots carry the same entity
  ID at the selected ordinal;
  this remains a serialized pair witness, not a runtime load receipt. The
  selected callback's runtime override state and the external-asset request
  consumer have no proven edge to a prefab source identity. A hook at the
  current ID lookup or field-intern call would record only an ID plus opaque
  numeric state; it is not yet a useful prefab-selection capture. A dedicated
  capture hook or WebUI join still needs that keyed resource-selection edge.
- The selected portrait clock observer contract is maintained at
  `scripts/game_data/contracts/endminf_portrait_clock_capture.json`. Native
  metadata proves the PlayIn/SampleClip argument ABIs and wrapper field types;
  the scene-video runtime observes the original calls on their invoking thread,
  with identities, unscaled-time queries and render clocks. Retained direct
  call arguments remain separate from a visible portrait/source-curve join.
  The wrapper's `_options` is an inline `FOptions` value type, whose first
  field is `animEase`; the observer reads it in place. MetadataRegistration's
  offsets for value-type fields include the boxed object header, which must
  be removed when calculating an inline field's location.
  Its recorded method byte windows cover the entry ranges from PE exception
  data, not every normal-path or IFix fragment of the methods. The observer
  checks the three unpatched portrait entries before creating either detour.
  Validate a reader's consumed unpatched APIs independently from method
  entries already replaced by another installed observer. Rechecking the full
  Animator entry set after Animator installation caused the first portrait
  startup failure; its object-reader gate is now separate, with a regression
  that retains rejection of changed reader bytes.
  Later accepted portrait controls supersede the approximate-lead residual;
  native byte-alpha rounding is reproduced without promoting a fitted UI clock.
- Initial-cloth capture declarations live in EndfieldCapture's
  `config/animator-initial-cloth-native.json`; managed animator context has its
  own `config/animator-context-native.json`. Their shared renderer is
  `scripts/generate_animator_pins.py` inside that checkout. The selected
  lifecycle signatures, job field layouts and source icall wrappers must be
  re-derived independently of the main Animator header. Open generic
  `NativeArray` field-offset rows can be all zero: derive the consumed pointer
  and length offsets from instantiated getter bodies, and the inline slot
  extent from the selected job layouts. The Burst export/dispatch-cell/CPU
  variant chain proves native forwarding, but does not independently identify
  the managed job behind an opaque export. Retained export/job labels remain
  candidate selections until a caller or payload join proves them. Managed
  context and initial CPU actor-pose reads do not establish the native ACL,
  application, binding-selection or whole-actor native source layouts.
  The native ACL port is recorded separately in EndfieldCapture's reviewed
  `config/animator-native-acl-native.json`. Current native
  sampler bodies show a larger decoder context, so matching entry shapes
  cannot justify reusing the old context windows or cache/flag offsets. Named
  descriptor serializers prove their own object-relative fields; establishing
  their embedding requires a separate type/consumer join. The contract
  records that join through the named native clip consumer, virtual table,
  serialization entry and ACL setup's descriptor/map input addresses. The
  reviewed sampler scope now also records the allocator's decoder size,
  initializer-to-cache joins, named muscle windows, packed-map fields and
  legacy-relative framing, and independently renders the current ACL header.
  The trailing decoder cache receives float-curve data, not a second transform
  stream. A targeted installed clip extraction supplies the candidate filter;
  equal ACL blobs do not imply equal serialized clip bytes. Its bundle's
  logical metadata agrees across roots and its physical bytes match the
  declared digest, but the scoped catalog audit still rejects a block-wide
  primary/fallback metadata conflict. That narrower selected-bundle evidence
  does not establish a passing current-corpus audit.
  Current application argument lanes, conversion input-plane caller
  distinctions, helper graph, dense/sparse consumers and initializer leaves
  now render the application header independently. The pose reader takes its
  header/element shape from these declarations. Carrier initializer write
  extents bound the retained bytes; rounded context prefixes do not establish
  complete C++ object sizes. Three sparse vector counts are UInt16, while float
  and integer counts occupy separate adjacent bytes. The generic enum consumer
  receives stride through a binding argument, so its old unused fixed-stride
  declaration must not be carried forward as a native fact.
  Whole-actor Transform storage has its own reviewed declarations in
  `config/animator-actor-source-native.json` inside EndfieldCapture. The current
  getter's copy path proves the handle, index, hierarchy and rotation reads,
  and the current registration loop proves the getter's name/function pairing
  by feeding both indexed table rows to the same registration helper. Parallel
  table order alone would not prove that join. The observer also requires the
  selected managed wrapper, populated cache, named icall resolution and native
  entry window to agree before every raw
  read; failure preserves the managed census with a native-read error. The
  getter's dependency completion does not make the later observations atomic.
  Native binding selection is separately proved through the current named
  Animator registrations, binding definition consumers, factory copy/publication,
  and clip constant merge. Its generated header also owns the scalar/transform
  element strides. The reader checks named native entries and field-consumer
  instructions before raw snapshots, including in managed-context recipes that
  do not install the ACL hooks. The animation-set header's base clip census
  excludes the auxiliary records added by the native total-count helper; the
  observer retains only that bounded base census. Span equality does not prove
  atomicity or executed constant-compiler decisions. These facts also do not
  identify a live own clip before managed name/ID/native-pointer enrollment.
  The native ACL preset now uses the installed manifest; compile/link and help
  checks do not establish a live native ABI.
  BeyondDynamicBone secondary dynamics has a separate reviewed contract in
  EndfieldCapture's `config/secondary-dynamics-native.json`, shared by registration
  timing and the full observer. Current manager fields, value sizes, named
  methods, instantiated array consumers and getter cache slots are derived
  together. Open generic ExNativeArray field rows are zero; instantiated
  consumers prove its payload and use-count reads. That count is not the
  embedded NativeArray capacity. The manager now embeds TransformAccessArray
  as a value containing an engine handle; treating it as an ExTransformAccessArray
  object would apply the wrong native length and item access paths.
  The current ClothUpdate inlines its double-buffer scheduler, so a wrapper
  entry match cannot preserve the old observation boundary. The replacement
  observes only the exact native completion call reached by its nonzero returned
  handle, forwards that call unchanged, then requires a cleared handle and
  unchanged current Bone manager before reading last buffers. This proves a
  selected completion boundary, not an atomic pose. Bulk registration remains
  bounded call/result receipts only: per-entry Transform/hierarchy materialization
  is still unavailable, no callback scan is reintroduced, and dynamics evidence
  readiness stays false. Updating the pose manifest and passing a build do not
  close that identity gap or establish a live native ABI.
  The Burst wrapper observer has its own reviewed declaration set in
  EndfieldCapture's `config/burst-wrappers-native.json`. Its current export
  forwarding bodies prove stack-slot copies and their scalar widths, not
  managed kernel identities. Scalar floating-point values and changed stack
  extents rule out a generic pointer-only C++ forwarding signature. The
  assembly observer restores incoming argument registers and tail-forwards the
  original caller stack. Its output retains raw GP/XMM bits and bounded stack
  slots; unused register slots are not declared parameters and equal bits do
  not prove pointer or array identity. The retained selection explicitly
  records absent exports without widening to the current catalog. Old managed
  constructor addresses cannot supply a current job join: resolver lookup and
  backtrace evidence must establish it separately. The installed registration
  recipe records those raw observations and cloth registration; it keeps the
  old solver payload reader disabled until its layouts and export-to-job joins
  are ported. Offline body/stack review and linking do not establish live ABI
  success or restore dynamics per-entry identity readiness.
  Environment shadow has a separately reviewed camera/identity foundation in
  its provider's `camera_contract.json`, `class_layout_contract.json` and
  `instance_id_contract.json`. Current metadata supplies camera fields and
  nested value offsets; ordinary native publisher instructions prove raw
  view/inverse-view copies and a named xyz-preserving conversion. An IFix route
  may bypass those copies, and raw matrix equality requires a separate unique
  draw/event join. Named IL2CPP export leaves prove raw class pointer offsets.
  Cached instance-ID observation must use an already initialized class and
  resolved static native offset, skip unresolved values, and reread the cached
  native pointer without invoking the game's resolver. That reread cannot
  exclude pointer reuse or prove object lifetime. Current dependency declarations
  are reviewed below; this foundation alone does not prove GPU consumption.
  Its `managed_selection_native.json` and `managed_cloud_native.json` now own
  current managed phase selection, inline shadow values and cloud publication.
  Non-blittable marshalling size does not give an inline CLR value's extent;
  use its boxed instance size minus the object header, with named field and
  consumer evidence. Read the singleton only after class initialization and
  Lazy publication, without invoking initialization or a factory. Instantiated
  container accessors prove storage that zero open-generic offsets cannot;
  the selected array API and bounds consumers read a UInt32 count, so adjacent
  header bytes must not be included in that observation. Stable rereads remain
  conditional evidence of selection and lifetime. The cloud pipeline now copies
  one selected value and reads the feature default inline; a detached getter
  hook cannot observe that decision. Current output consolidates the phase route
  and retains named constants publication while marking the feature decision
  unobserved. Near-cloud capture does not cover added far-cloud fields, and the
  separately retained VFX bytes are not writes by this cloud publisher. These
  managed conclusions do not validate the pending native render/copy joins or
  establish GPU consumption.
  `managed_consumers_native.json` owns the current direct managed consumer
  routes. A deferred-pass call feeds height-fog publication and the late render
  request call reads color grading; retaining their environment snapshots does
  not make them shadow ownership evidence. BeforeCulling selects the phase
  inline and copies its shadow value into the converter source. Its reviewed
  caller stack relation cannot provide the getter identity required by the old
  pairing. The replacement entry instead retains the nonvolatile selected-phase
  and camera registers, checks the exact caller/stack-source relation, and
  compares raw source bytes with the phase before and after conversion. Its
  schema distinguishes implemented observation from actual samples and retains
  failed/aborted calls. Distinguish the converter's unboxed managed CPP result
  from its bool-expanded native marshalling size: this observation proves no
  native marshalling or render publication. The current native bridge now has
  reviewed callback construction/transport, a seven-value void ABI and runtime
  named internal-call identity guards. Static name/function array adjacency is
  not a proved registration pairing. Working/packed shadow fields, paged chunk
  lookup, conditional secondary descriptors and the global allocator-to-copy
  descriptor transport have current consumer witnesses. Pool rotation/reset,
  staging copy dispatch tables and pooled/standalone Map routes are owned by
  current reviewed provider contracts. The backend contract also owns the local
  reference policy: wrapping reference words are not unique mapping generations,
  and retained references can prevent backend unmapping. The offset observer
  checks the actual metadata slot against exact current getter semantics; it
  does not identify a metadata class or execute a getter. Unknown slots fail
  closed. Offline private-buffer and forwarding checks establish bounded reader
  behavior, argument/results/errors and unwind cleanup only. Live Map selection,
  lifetime and GPU publication remain unproved.
  Terrain now has independent current primary depth-prepass and renderer input
  producers/consumers, layer publication and native phase packet transport.
  Preserve both input identities: the native terrain pack consumes the primary
  input's layer, while the renderer snapshot retains its own input and six raw
  flags. The layer payload is larger than its packed constant-buffer result.
  The profile manager is published through a bridge global carrier and copied
  into the phase packet; it is not a render-request field. Before/after carrier
  rereads and original argument equality remain conditional observations, not
  manager lifetime, actual property execution or GPU consumption.
  Post preparation now has current named volume fields and raw input sizes,
  native packet/caller transport, complete optional activity leaves and quality
  gates, and output/readonly-constant witnesses. Preserve its machine return
  only as an uninterpreted RAX word: the selected caller consumes the output
  memory and supplies no returned-pointer identity. Private original activity
  leaf execution corroborates local enable/intensity/optional-gate behavior;
  it does not establish live keyword/projection paths or GPU consumption.
  The texture dependency lane now has current reviewed declarations for the
  named cloud property constructor, selected/fallback command caller stack
  joins, imported logical entry/generation and initialized descriptor ranges.
  Null-source imports do not initialize a complete descriptor. Fallback source
  identity is the observed retained global texture pointer; no color or content
  is inferred. The named Texture internal-call registration is proved through
  its actual indexed loop. TLS and getter transport are current; the passive
  reader matches observed slot function identities without executing a getter,
  flushing the renderer or assigning a device class from a table address.
  Property submission/callback/setter transport now uses the current renderer
  table and retained five-range batch descriptor. The selected graph owner
  inlines batch construction but still calls the submission helper. Another
  batch implementation dispatches directly; those are separate native paths.
  PS descriptor range/index fields have moved. Distinguish the PS consumer by
  its actual API and pipeline pixel-shader slots, since similar stage bodies
  read different metadata ranges. Preparation tail-dispatches through four
  labelled current caller routes. Property callbacks and PS binders mask outer
  scopes even when excluded and preserve raw uninterpreted RAX words, errors
  and exceptions. Original forwarding and bounded reader checks pass offline.
  All environment dependency groups now select reviewed declarations; the
  combined and screen-shadow manifests select the installed client. This does
  not establish actual queued delivery, originating graph ownership, resource
  lifetime, context state after hazard handling or draw/GPU consumption.
  Solver-stage snapshots now use named synchronous value-instance `UnsafeDo`
  entries and current metadata-defined job/element/TeamData layouts. Their
  direct callers and RangeKernel dispatches supply the named method boundary;
  no opaque Burst export is promoted to a managed job identity. Async scheduled
  jobs remain outside that scope. Open generic NativeArray field-offset rows
  contain zero placeholders. Current registered get_Length/get_IsCreated bodies
  prove buffer/length framing; generic row zeros are not valid field offsets.
  The stage declaration lives in EndfieldCapture's `solver-stage-native.json`.
  Snapshot records retain call and parent identities, including unmatched pre
  observations when an original throws. The TeamData flag word is explicitly
  its low 32 bits. Guarded endpoints and paired normal returns do not establish
  an atomic history, execution of every selected team, or async stage coverage.
  The standalone bulk Transform observer shares its reviewed outer overload
  with secondary dynamics and records its current exact container-getter call
  join. This retains bounded call/results only and does not resolve per-entry
  hierarchy identity. The current ECS renderer-list scope includes all six
  consumers selected by the user. Its contract proves native stack/record
  framing, boolean returns and worker paths through the current sorter.
  Consumer and caller identities remain explicit and opaque; matching sorted
  keys or a retained byte filter does not establish actor/draw ownership.
- Animation/effect activation and controller execution; broader exact
  audio/video trigger ownership, runtime-selected Wwise switch/random media,
  and stronger inferred skill/enemy sound ownership.

The live portrait observer now separates repeated PlayIn calls on the same
wrapper into their own QPC-bounded visits. Forced reset/end samples alone do
not prove natural progression. Retained SampleClip arguments joined to source
curves and portrait vertices corroborate position and byte alpha; multiple
updates before a draw remain ambiguous. The unscaled-time query is separate
from effective tween elapsed time. A following Animator read shared by two
sync draws gives conditional body age, even with a small interpolation residual.
Use the retained prior Tick control before attributing a large image error to
animation. The remaining early portrait residual survives matching UVs, alpha
and subpixel corner placement. Scene-video retains portrait VS constants but
omits its PS constants and sampled depth. The accepted early material packet
supplies both: native replay and portrait fragment/texture substitutions are
exact; matched lab GPU depth changes only 85 output pixels. This constrains
clipping at that packet, not every animation phase or later composition.
The bounded front-camera profile is reviewed in
`scripts/game_data/contracts/endminf_early_coat_portrait_capture.json`; require
full native shader, consumed IA/CB/SRV payloads and draw-local colour copies
before replaying that question. No global visit lead or source curve change
is justified by these diagnostics.

Diff-layer ablations identify the early shared refraction strips separately
from the portrait. Replaying retained variable update intervals at the same
endpoint improves those strips without changing source particle parameters;
it remains a capture diagnostic, not proof of a child-clock join. The accepted two-phase strip packet separates a burst-age workaround from
continuous emission: delaying the entire lab system aligned the initial burst
but moved later births. Keeping the retained root clock and deferring only the
time-zero bursts reproduces particle order, GPU colour/UV and custom data in
both phases, with roughly 0.05 mm vertex RMS. Native draws replay exactly;
geometry substitution leaves small floating-point/rasterization error. This is
a retained-clock correction, not a universal child-clock or UI-event rule. The
shared-strip capture request is closed. The remaining
fabric-detail mismatch survives strip removal. Matching native shader identity
and global mip bias cannot prove matching sampled texture levels, sampler LOD,
material constants or temporal history. Require the early coat packet's full
fragment inputs before changing texture imports or normal strength. The accepted
packet's complete 512-square diffuse/normal/packed chains match source mip tails;
the lab intentionally keeps its 2048-square textures. Draw-aligned Cloth01
controls show close broad highlights and shadows, with little improvement from
substituting retail's screen-shadow mask. Do not fit lighting strength from the
fine-detail residual or generalize this owner to hair and stones. The portrait
uses point/clamp depth sampling. Its actual bound depth must be inspected;
the lab's separate DOF depth readback is not a substitute for that identity.

The UI export contains separate `reading_`/`read_` illustrations alongside inventory icons. Full suffix equality after removing an authored `item_mission_`, `item_quest_` or `item_` prefix can supply a conditional display association for quest items; it does not establish a native reading consumer or mission ownership. `media_resolver.quest_reading_image_tokens` centralizes this naming rule, and consumers must require exact complete asset basenames. Original Texture2D images may be larger and wider than their Sprite crops, so reading illustration selection ranks source pixel dimensions before shape.
`media_resolver.quest_inventory_image_tokens` supplies conditional quest display names: the exact item ID first, then the complete unnumbered basename when only a final letter-only word has variant digits. Mission IDs and underscore-separated record numbers remain intact.

Weapon entity IDs do not establish icon ownership. `ItemTable.iconId` is the
explicit inventory image binding and may cross-bind differently named weapon
assets; `WeaponBasicTable.modelPath` can likewise reference another basename.
Gameplay weapon pictures and Story Wiki pictures must follow the authored
inventory icon binding, matching Items, rather than assume ID/basename identity.

The current water observer distinguishes numeric setup volume identity from its
stored decimal-string identity, and joins Setup through mesh initialization to
the mesh update before publication. Position observation uses the Vector3
hidden return buffer and a stable surface token; it does not infer an atomic
transform history. Reviewed declarations live in EndfieldCapture's water
manifests, while saved-session validators retain their own source contracts.

The current graphics-post contract owns the selected Bloom/Uber and shadow
programs, mask input slots, primary lighting declarations and rectangular atlas
descriptor. The graphics observer and post sidecars consume one generated
selection. Supplied current-frame bindings join the two screen-mask writers to
the lighting consumers and the unchanged ContactShadow compute output to both
selected input sites. Those pointer bindings do not establish allocation lifetime
or complete pipeline ownership. The upsample blend and shadow coordinate/sample
programs changed, so old arithmetic replay results cannot be promoted to the
current shader bytes. The owning contract records current declarations and
instruction witnesses; historical saved-session readers keep their own scope.


The capture presets select the installed native declarations, including
post-process shader identities and synchronous solver observations. The Lab M27
verifier now uses `endminf_m27_selected_draw_native` and its reviewed ABI contract
for current native inputs and candidate shader selection. It checks named
camera methods/fields and re-derives DXBC declarations, output registers and
executable constant-buffer read lanes. The fragment global buffer has grown
and reads an additional complete register beyond the former prefix; historical
source coverage cannot close those lanes.

The current character-screen shadow program uses inverse atlas width for both
Poisson UV axes. A collapsed source tile must preserve the logical atlas aspect
in its sampling footprint; treating the physical tile as the original atlas
widens the vertical filter. The Lab's explicit topology control improves the
complete same-visit comparison with source-generated caster depth, while the
actual fullscreen constant join remains conditional. The complete first-camera
capture now includes the selected RG8 producer's direct operands and before/after
colour/depth-stencil transaction; the earlier HDR/LDR-only selection omitted it.
Build success does not establish live coverage, and later lighting snapshots
do not retroactively supply the missing original draw's constants.

Character-screen receiver depth also belongs to its stage. The Lab's private
PreGBuffer copy precedes depth outlines; both that copy and the retained native
copy match their respective attachments exactly. The source control now copies
the current canonical owner depth immediately after those outlines and before
Forward, while retaining source selector/normal/stencil. Its selected GPU
operand is independently matched to the source canonical snapshot. A later
DOF primary depth worsens the shadow result and is not interchangeable. The
complete source comparison passes unchanged pose/initialization/pacing bounds
and has no image regressions, but component G improvement is much larger than
final-colour improvement; it does not establish face-SDF or temporal parity.

The receiver's later scene HGBuffer writers also matter. Foreground LitEffect
stones can replace depth and clear character stencil before G while covering
an earlier actor selector. Attribute a residual to the last observed writer,
not an earlier material coverage mask. The Lab's canonical scene-normal/depth
channel is an explicit launcher selection; a viewer configuration value alone
does not enable it in measured movie renders. Canonical-stencil observation is
separate from the private producer's unchanged selector/stencil checks. Correct
attachment ownership can leave selected pixels unchanged and is not itself an
image-improvement claim. Repeated receiver-state checks must include foreground
depth/stencil, since actor transforms alone cannot establish static visibility.

The received direct fullscreen character-shadow transaction now closes the
previous missing-operand boundary: own constants, SRV views/payloads, samplers,
RG8 before/after and depth/stencil reproduce exactly with the original program.
The source G helper also matches in an offline direct-operand example after an
explicit actor-slot representation join and equivalent atlas-tile mapping.
Native packed floor-log selectors can carry lower bits; the source private
producer emits a one-hot selector. Preserve that distinction and the private
validation rather than feeding native packed selectors into the source shader.
These results isolate observed arithmetic, not independently generated source
depth, normals, caster content, fit bounds or complete image parity. Capture
operands remain comparison targets and do not enter the source renderer.

An armed source-only observation now exports the actual character atlas depth,
selector and receiver/shadow matrices before G, with camera/frame ownership.
Its disabled/enabled control preserves all existing raw stages, beauty and
ordinary frame data byte-for-byte. Offline operand decomposition must retain
its small compiler residual and explicit native-to-local coordinate mapping;
rebasing large-world matrices can itself change filtering results. Original
operands in the original world frame still replay exactly. Keep authored-world
source initialization separate from the local render frame: relocating the
whole renderer can introduce public Transform quantization and fail unchanged
pose bounds. Do not weaken those bounds or replace source inputs with captures.

Original G replay does not close the preceding atlas generator. The current
camera prefix begins after those depth-only draws; an earlier first-Play packet
contains their metadata but no own inputs or depth outputs. Source-only world-
coordinate fit controls regress and were removed. The next bounded first-Play
extension therefore retains each original D16 caster's declared operands and
full before/after depth, with exact content continuity into the later G atlas
view. Keep its original-program replay separate from source caster/fit parity.
An observer's pipeline-completeness condition must cover a fully described
DSV-only draw independently of its stricter fullscreen-colour validity flag.

Consolidated shadow capture must also retain skinned normal writers before the
exact camera nomination and material variants without the body's texture-slot
ABI. Eye normal programs can omit the second PS resource; an Eye Forward variant
can omit the body's screen-shadow slot. Those omissions do not make a draw
input-free. Keep full own MRT/depth/stencil before/after for these variants and
character materials, with explicit reader/replay scope and same-visit post/history
joins. Cropped colour outputs and metadata-only earlier writers cannot establish
complete face/material parity. Forecast retained bytes from existing draw censuses
before requesting a consolidated supplement; future live coverage remains separate.

CharEffect Play can occur in the LDR/UI tail of a Present whose 3D rendering
has already finished. The first observed draw after Play therefore does not
identify the first character-camera frame. An atlas recovery transaction must
open on the actual matching character-atlas caster, then join the exact camera
and G consumer in that same Present. Pre-atlas/UI draws remain explicitly
unretained. Keep an incomplete UI-tail attempt separate from a game crash and
from capacity failure; clean host collection does not make its GPU lanes complete.

An atlas-anchored transaction can authenticate the full caster-to-receiver byte
chain and independently replay complete normal/material MRTs alongside depth/
stencil. This establishes original draw operands, not independently generated
source geometry or shadow fitting. The original caster VS uses an object
constant slot different from the surface VS; prove the selected slot's dynamic
declaration and palette addressing rather than decoding every draw with the
surface convention. Keep source arithmetic and original-executable parity
separate in the review UI and preserve the movie's actual scored version.

Source pose comparisons also need an initialization boundary. A source engine's
public world Transform at a distant authored origin can differ by a float32
code before any cloth solver stage. Compare the first inputs before changing
solver arithmetic or widening identity bounds. A local-TRS composition followed
by authored-origin addition is an explicit source-only arithmetic candidate;
numerical agreement on retained visits does not establish the original native
Transform implementation or justify copying observed world positions.

### Character shadow cache and native fit

The [CPP fit loader](../../scripts/game_data/character_shadow_cpp_native.py)
owns exact native declarations and the **Evidence and admission boundary** for
cache updates, inline values, fit operands and pooled upload slices. Its static
gate alone cannot certify a live path. The repaired observer now records the
actual native fit: own inline cache bounds equal its input bytes, original
view/projection produce the retained caster matrix, and used upload slices match.
This is `direct` transaction evidence; the exclusive earlier cache-field writer
remains `unresolved`. The older absence of managed GetMatrices calls does not
exclude this CPP path.

Corrected snapshots reproduce sphere unions and first actor getters, while
independent source pose can still yield a different projection. Native camera
view may equal GPU view while its camera-to-world differs from general inverse
view; orthonormal inversion reproduces these snapshots. Neither arithmetic
agreement establishes the earlier writer. TransformPoint and scalar-SSE precision
need their own controls; source actor, GPU upload and image admission stay separate.
Only before/after actor rows carry pose, not same-schema timeline links.

The authored world origin also affects GPU rounding. A CPU-rebased shadow
matrix can be algebraically equivalent while producing different caster depth
or receiver coordinates. The qualified source control keeps the world-space
fit and adds the authored origin before both GPU transforms. Its enabled shader
variant is scoped to the matching caster and screen-shadow producer; the
disabled variant must preserve the established baseline bytes. A single-frame
mask improvement does not establish a complete movie or material-shading gain.

Stored mesh blend weights also need a format boundary. A four-component
UNorm16 channel contains all four weights explicitly. Recomputing its first
component as a complement changes float32 rounding and can lose signed zero;
doing that again when reading indices compounds the error. Preserve explicit
four-component weights, while retaining complement reconstruction for the
smaller/missing-weight formats that need it. The raw selected body channel,
original GPU input conversion and isolated corrected exporter establish this
format defect independently of any image improvement. The corrected trial
does not improve the qualified shadow mask and is not promoted to the movie.

Rounded public world matrices do not uniquely identify their original local
TRS. Initialization cloth locals may precede later solver changes and cannot
be substituted for a later actor world snapshot. The actor observer's bounded
local sidecar records the first two active Tick pairs, ancestor/parent identity,
local TRS and repeated world matrices. Join it to its own world-pose identity
and query range; select stable nodes explicitly. Equal repeated world reads
are a stability control, not proof of an atomic snapshot or source parity.
Local getter failures retain an independent failed lane and preserve existing
world rows. Convert observation-invoked native faults before they cross C++
pin owners so cleanup runs; this includes direct object-identity getters and
boxed-value validation/copies, plus final checks after the collector returns.
An outer SEH collector guard alone can skip intermediate C++ destructors.
Use bounded native-fault examples with the actual Pin implementation to check
cleanup. Original game invocation forwarding stays outside observation guards.
Intake must match request/preparation runtime identities and pair before/after
by lifetime plus Tick number, rather than by active index alone. A summary with
only one active pair is incomplete even if its row count is internally even.

A different archived observer DLL must not silently satisfy an exact-binary
request, even when every selected archived source file matches. A separate
observational review may authenticate the raw sidecars, preparation source
capsule, selected native inputs and recorded getter prefixes while retaining
`strictRequestFulfilled=false` and the unresolved compiled-binary provenance.
Withdraw a redundant recording request explicitly instead of relabeling it as
passed or asking for another visit solely to erase the version difference.
If a declaration was not archived, use an explicit frozen preparation copy
whose bytes match the prepared reference; never call that copy captured source.
Include the getter declaration in future local-sidecar source capsules.

Local comparison also needs a parent-frame boundary. A source scene can place
the authored world origin on the actor root while the client places it on an
ancestor. Preserve that root's measured local values separately; matching world
positions does not make these root locals comparable. Descendant local TRS,
world positions and rotations, and the source cloth first-step publication
remain separate checks. An ACL-only baseline cannot diagnose the omission of
the independently computed initialization step as an unknown solver failure.

Compose source skin palettes from the local hierarchy before adding the large
authored world origin when testing float32 precision. Multiplying rounded world
matrices and then removing that origin loses precision even with matching local
poses. The relative composition passes the existing palette identity bounds for
the reviewed first-Play visit; this is a conditional arithmetic candidate, not
proof of the client's internal Transform algorithm. Keep local-pose, GPU-palette,
actual source upload, shadow-image and complete-movie checks separate. The
relative cloth upload has its own versioned representation with an explicit
renderer-to-world matrix; world-palette readers must not reinterpret it.

A complete retained opaque material group does not imply colour continuity to
the next retained group. Check its actual endpoint bytes. If intervening draws
changed colour, compare against the independently retained next boundary and
keep those changed pixels separate from earlier material attribution. A large
background write can leave all previously changed character pixels untouched;
missing individual inputs alone then do not justify a new character capture.
Exhaust retained same-program packets before asking for another visit.

Native fit completeness is also bounded by retention policy. A complete,
quiescent prefix can join the selected first caster while omitting most later
fit calls. Inspect retained ordinals against the call census; a long first-to-
last QPC span does not establish continuous movie coverage, particularly when
large graphics readbacks stall the first observed frame. Preserve that first-
fit admission independently of any later request for moving shadow inputs.

Moving shadow comparisons require the submitted caster matrix and native fit
from the same Present, with the selected receiver's constants and original
clock. Retain a first-frame fit computed before the selected Play explicitly as
a lead only when the same-Present matrix/identity join establishes it; never
equate different Play anchors or choose the nearest fit to hide ambiguity.
The motion observer keeps bounded continuous inputs and a few post-draw receiver
images independently of the earlier first-frame replay. Binding descriptions
do not establish unrecorded texture contents or full moving-atlas replay.
Freeze the reviewed capture binaries for a pending request so later shared
builds cannot silently replace the requested runtime; received source and DLL
identity remain separate from compiled-source equivalence.

Exhausting retained local-pose evidence includes before/after initialization
and before-ReadBone phases, joined by Transform plus instance identity and the
selected root, with their query intervals compared against the actor Tick.
Do not count a matching hierarchy path as identity coverage, or cached rest
values and anonymous job arrays as missing public local TRS. The retained
phase inventory is separate from admitting source operands. A coverage summary
must bind the accepted session's full path, rather than its directory name.

Shared native math helpers can have a stronger machine-level contract than the
public Win64 volatile-register rules suggest: selected engine callers retain a
register across a small callee that never writes it. An ordinary C++ detour may
clobber it even while forwarding every declared parameter and return correctly;
this caused a captured startup access violation and is reproduced with archived
observer source and actual MinHook installation. Selected entry interception
therefore preserves original input/output machine state around observations.
Outside the parent fit, shared helpers tail-jump without entering C++; within
the selected SSE path, retain volatile integers, flags and x87/SSE/MXCSR state,
and preserve native exception unwinding and observer scope cleanup. A typed
forwarding example alone is not sufficient validation. Actual patched-hook
register/state regression and an explicit live-coverage boundary remain required.

Current CLI reports separate selected native/program validation from unresolved
generative admission. Old material/renderer IDs, Unity shell pins and source
publisher proofs retain their original-build scope through explicitly named
historical helper APIs. The current pair was observed on smaller LitEffect
draws; this does not establish the current burst renderer or its source joins.
Neither a matching input-requirement vector nor the native gate admits a
generative draw. Current source joins and synchronized draw evidence remain
required for that independent claim; no repeat capture is requested solely by
the offline port.

The Dijiang world recovery keeps three identities separate: the original
multi-part Base01 Mesh resources, their name-family candidate join to stored
InitChunkData placements, and Map02 Lv010's generated HLOD clusters. The
selected Base01 resources include large distant hull parts as well as smaller
building pieces; treating their shared family name as one complete model is
incorrect. A complete Map02 Init name census without that family does not
prove absence or establish a different original model. Generated HLOD
level/grid/signed-key ownership identifies the merged resource, not its
pre-merge ship renderer. The original-model comparison remains unresolved
until that renderer/resource join is established.

Direct inspection of the Map02 Lv010 minimap locates the target at its
rightmost dark circular structure, connected by a narrow approach to Feibai
Peak. The authored Feibai map label locates this landmark independently of
the highest world-Y clusters, which had been the wrong search focus. The
Lab now includes a nearby `zmdmachine+1_004` assembly candidate using original
source Mesh buffers and binary32 matrices. It is a tall cylinder with braces,
rings and a surrounding base; its generic placement/resource join remains a
name-family candidate. The admitted Base01 hull and Map02 context have no
shared selected source Mesh objects or equal complete prepared Mesh buffers.
This distinguishes those recovered resource sets, not retail active-renderer
ownership or fictional ship identity. Higher eastern rock geometry still
has LOD2-only candidates; LOD0 alone is not a complete mountain overview.
Literal resource-key discovery must keep Unity PathID, AssetMap hash and
BundleManifest asset-path hash separate. Ship asset-path candidates occur in
Base01 **InitChunkData**, so searching paired StreamingChunkData alone cannot
support a resource-absence claim. A complete selected Map02 Init census finds
no Base01 Dijiang Mesh/material candidate keys; fresh MD5-verified CLI streams
from installed Persistent with StreamingAssets fallback byte-match the
selected payloads. This authenticates that byte census only, not every catalog,
the entire stale Persistent export or key-namespace completeness. The named
Map02 Dijiang material-path hit is in a SimpleFogCard column group and its
textures are clouds. It does not establish a ship renderer, and the negative
Dijiang-key census never ruled out a differently named assembly. Original
renderer/material-slot ownership and game world rendering remain unresolved.

The lab's separate `docs/world-recovery.md` owns its scene and appearance
boundary. Its Base01 Mesh buffers use the independently checked selected
directories and `unity_mesh.read_surface`, while its matrix bridge restores
original binary32 words after joining the exact entity to authenticated
InitChunkData bytes. Full matrix baking preserves shear and reflection;
Transform decomposition would not. Missing material-slot ownership stays
neutral. The separate HLOD atlas inspection and stored environment-phase
candidates do not establish HGRP deferred rendering, fog or final game parity.
Freshness is also per selected layer: passing StreamingAssets cannot renew a
stale Persistent overlay or prove the live client's active resource choice.

For the selected world assemblies, literal Init resource-pair keys also occur
in independently decoded AssetBundle `m_HashContainer` rows. Their local PPtrs
identify the physical source Mesh and Material objects. This is an exact
stored key/object join; anonymous descriptor meaning, renderer activation and
runtime LOD/slot selection remain separate. The parallel packed record's high
word supplies a conditional submesh-slot interpretation only. A candidate must
cover every source submesh uniquely; conflicting repeats fail. Identical
resource pairs with identical packed records may retain multiple witnesses
for one mapping. Base01's source rows also reference generic lights, walls
and hub materials, so family-name-only Material discovery is incomplete.
The lab keeps neutral surfaces switchable beside these conditional candidates,
checks original Material hashes/PPtrs and colour/scalar float words, and checks
unchanged geometry/entity/original-matrix identity before merging them.

The selected current HGRP/Lit Shader bodies from both installed layers are
equal and pass independent stored framing/program checks plus CLI parity.
One explicit conditional HGBuffer keyword set contains both executable vertex
and fragment programs inside its serialized vertex carrier. Checked parameter
register joins identify its base-colour/normal samples and tint/brightness/
tint-cover operations. The lab's base-colour preview includes that isolated
colour arithmetic only. It does not reconstruct source tangents, normal/PBR/
emission stages or HGRP world lighting, fog and post; matching stored bodies
does not establish active overlay, pass, keyword, sampler or uploaded values.

Unequal selected source Mesh identities and unequal full buffers do not rule
out transformed copies. The primary `farmod_tundra_dijianghao` and
`prop_base01_zmdmachine` parts have equal ordered triangle topology and paired
vertex census. Their UVs are nearly equal, and an axis-affine fit of paired
positions has a tiny residual relative to the target extent. These measured
relations strongly support a transformed shared geometry part; they do not
prove identical complete assemblies, original authoring history or retail
active-model identity. Preserve this qualification beside the resource-set
comparison instead of promoting a negative hash match into different-model
evidence. The lab's reusable geometry comparison keeps exact topology, UV
deltas and fitted position residuals distinct.

World model comparison must distinguish stored shape from placement stretch.
For the shared central Dijiang/zmdmachine part, Base01's placement stretches
the longitudinal axis more than the cross section, while the selected Map02
placement is effectively uniformly scaled. Together with the differing stored
axis scales this makes Map02 shorter at equal width; the admitted source
vertex/index projection does not truncate it. Width-normalized comparison
views must be labelled and must not change original scene geometry/matrices.
The shared-core transform does not align the other selected assembly samples,
so it is not a general copy transform or a basis for filling Base01 from Map02.

The selected Base01 Init name audit covers every Dijiang-named placement in the
prepared assembly. This is a complete named subset, not complete Base01/ship
recovery: generic walls/floors/doors, machinery and dynamic objects remain
outside the selection, and additional LOD/collision Meshes are not extra
visible components to stack together. The lab's current user-requested scene
keeps both ship subsets and removes Map02 terrain/environment objects; raw
source assets and original placement matrices remain unchanged.
