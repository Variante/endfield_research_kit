# Audio page recovery

## Purpose

Audio is an evidence browser over decoded media, Wwise Events, authored
consumers, semantic controls, and bounded runtime observations. It also stores
user research notes without modifying generated evidence.

Authored LevelScript Audio fields and LevelSequence ID candidates share one
fresh owner-framing operation during semantic publication. Independent pure
projections keep their own refusal diagnostics; a source, native, pool or reader
bookend failure withholds both outputs. No owner frames or native/schema proof
successes are saved for another operation. The standalone sequence collector
opens its own fresh operation, and stored IDs still do not prove compiled
triggers or Wwise requests.

The page scheduler forwards its selected AnimeStudio path as `--audio-dumper`
and its worker limit as `--decode-jobs`. An explicit single worker also keeps
container-header indexing serial, so a serial page build cannot silently expand
to CPU-count decode workers or a separate header thread pool.

## Music in Event detail

Open the Event for `au_music_main` and select a bank before following a
switch key or a playlist. Search by media ID to find every containing path.
Compare ordered slots, the other owned segments and transition rules. A
transition can supply audio even when it has no playlist slot. The same loop
can lead to different outcome music under different parents. The browser
keeps the recorded rule order and raw selector values. A player auditions the
decoded source. Live switch values, the applied transition and the heard mix
remain open.

## Inputs and recovery flow

1. AnimeStudio reads AKPK/Wwise payloads from StreamingAssets with Persistent
   overlay/fallback and decodes lossless FLAC directly.
2. `scripts.webui.audio.build_audio` owns decode, Wwise bank indexing,
   Event-to-media traversal, Story relinking and Gameplay sound sidecars. Known
   HIRC Event categories are resolved before decode, and post-HIRC indexing
   promotes exact recovered Event aliases, resolves unambiguous Wwise media
   categories (including `wwise/control/` and unanimous same-bank Actor-Mixer
   `DirectParentID` -> `overrideBusId` -> `CAkBus` ancestry while keeping
   mixed-category shared leaves in `wwise/unknown/`), and relocates exact
   cross-language `AudioDialog` External Source files out of
   `shared/wwise/unknown/` into `shared/voice/<lang>/...` under occurrence keys;
   its module docstring holds the layout and cache rules.
3. The same command runs the internal semantic orchestrator
   (`build_audio_semantics.py`), whose reusable evidence owners live under
   `scripts/webui/audio/semantics/`.
4. Optional verified runtime-trace bundles add matching observed request
   relations and a separate bounded external-source request summary.
5. `webui/overrides/audio_notes.json` stores searchable manual notes through the
   local server.

Story relinking reads Story's published `conv/*.json` and writes only Audio's
own sidecars: the relink owns their line, conversation-event and cutscene
fields, the semantic refresh owns the dialog lifecycle hooks, and each replaces
only its own. Without published Story, Audio builds and links no voice lines.

The Events, Media and Voice triggers overviews count records in each
recovery filter. A row opens that filter on the full dataset. These counts
overlap. A decoded file with only an Event relation stays separate from one
with an authored context, even when its playlist is known.

Voice triggers share the response index with Event contexts and AIBark.
The browser retains unlinked responses, duplicate slots, per-slot weights,
tone lists and localized AIBark text. A decoded dialog requires the signed ID
and path. Event alternatives require the verified AudioDialog alias. The
generic sequence rows can use the native-checked Characters lookup without
inventing a channel. Without that check, retain the table conversations and
leave the policy open. Native label failure preserves numeric fields. Response
weights and trigger probability are separate inputs, with the live selection
unresolved.

Skill links retain exact template bundle membership separately from
skill-prefix and channel-mapping candidates. Compare the action key and
speaker type with OneShot rows for every listed template. A shared skill
can open several responses. A speaker-type disagreement stays a comparison
only. Enemy template links additionally require the selected-image layout
check and an exact component reference. An explicit channel mapping is shown
beside the template ID. When the lookup check passes, the timeline can show
which request policy would be absent if the key and speaker were unchanged.
A matching response file name opens a separate comparison with the containing
OneShot. It adds no action link. The overview can search even skills whose
actions have no corresponding trigger. Direct PlaySoundAction links require a
matching Event and SkillData digest. A landing skill is compared only through
the same template’s named plunge start and end fields. Its frame numbers
belong to the end skill. A voice key can literally name a Wwise Event even
when it has no OneShot. Compare the separate sound action's start against
the voice frame on the same skill. They can differ, and a variant may omit
the sound entirely. Neither a matching name nor a coincident frame proves
a fallback from a failed voice lookup. Skill counts, action counts and response group counts have different
denominators. Live target selection remains outside this view.

The skill preview aligns checked direct sound requests with selectable
OneShot recordings from a single matching template response. For example,
Lifeng's normal skill has successive effect requests, a voice request and
a later movement sound. The preview filter covers skills with several
eligible sound requests. Enabled rows are conditional auditions. Unresolved
switches start unset, and the local and remote labels describe value hashes.
A group needs all its ancestor switches to match. The nested-switch and
controller-motion filters include paths that can be inspected only. The
checked nested switch paths lead to motion output, so a nested-switch
match can have just one speaker switch or none. For
Chen's ultimate, separate Sound objects feed speaker layers and gamepad
motion. Only confirmed SFX and UI paths are auditioned together. Opening the
Event also shows raw motion files and any exact backend names joined to
their mapped children. A backend label leaves the connected device unknown.
The preview distinguishes identical media order, a reordered set and a
different set across packages. File agreement leaves routing and gain open.
The effect draw uses the battle simulator's deterministic example for
standard equal-weight pools with one exclusion. For a direct switch with
one such pool shared across all packages including its default, the switch
node keys the history and sorted IDs define a common order. Other eligible
pools use the terminal container and bank order. A new skill starts fresh.
Equal start frames can represent independent requests. Each enabled row
advances its eligible pool once per draw. The audition includes rows
outside simulator coverage and cannot recover prior encounter history.
A chosen response runs once at the action time plus its policy delay.
The preview does not reproduce state gates, interruption, priority or RNG.

The delayed voice filter uses positive trigger delays shared by all linked
OneShot groups for an action. A timeline estimate requires both the frame
conversion and deadline checks. It is conditional on a request at that
frame and equal clock rates. It does not predict audible onset.

A missing decoded response can have a verified Event. Follow the displayed
Play action to distinguish an empty container from a target ID absent in
the available packages. The optional package audit covers only the indicated
roster. The missing-definition filter also exposes conditional name matches
when the stem rule holds across AudioDialog. A proposed numbered WEM path
assumes its siblings share one folder. These suggestions never create
definitions, Event aliases, fallback clips or simulator playback.

Sequence slots carry their own signed ID, table groups, ordered speakers and
localized lines. Identical recipes share a preview. A differing group keeps
its own lines, and native group labels require the checked player comparison.
Only complete, unambiguous direct clips can play consecutively. Event or
file lookup follows member lines, never a sequence ID or template. Request
rows and direct native calls give context without asserting activation.
A whole group with no clips is distinct from a group with some missing
lines. Stored durations, unresolved Event branches and absent definitions
explain gaps without assigning a substitute clip.

The voice overview also browses stored skill actions, including keys without
a matching OneShot. The trigger detail narrows the selector to skill names
whose prefix matches that speaker and whose key and speaker type agree.
An otherwise unmatched prefix can also name a unique mapped channel in
`AudioDialogChannelMappings`. The browser identifies these matches separately
and keeps all ambiguous rows unbound. For those rows, a separate lookup
can inspect other OneShots with that key and type without promoting them
to timeline links. A skill match cannot establish the target
or assign media ownership. Frame conversion is optional. Reversed ranges
and nested actions stay visible without derived playback times.

For a verified playlist, the player order is the bank order. The signed
voice ID, Event, Play action, container, Sound and source IDs remain
distinguishable. The previous-clip control shows the consequences of assuming
one remembered item for an equal-weight random draw. It does not simulate
a Wwise history reset. For an equal-weight shuffle of three with two
exclusions, assuming two distinct clips still in memory leaves one
candidate. Unknown history makes no prediction. Files in different packages can share a numeric media ID.
In that case compare the full source paths and durations and leave the
active package open. Two copies cannot establish two playlist slots.

The conditional voice checks use the published flags for each verified
native path. Ordinary trigger rows offer response and speech-channel
experiments independently. A passed response ends at selection. A channel
experiment starts at the channel status handler, with editable timer and
current-voice assumptions. The preset list groups the same speaker's
records and any pinned ordinary trigger by the Speaking comparison.
These are hypothetical policy combinations. A missing proof withholds
its controls. Generic sequence rows retain their own DoBark path.

CharInteract recovery examines every exported owner through the current
native-gated decoder using Audio's explicitly selected GameAssembly and
metadata pair. It never chooses candidates by a previous action tag. An empty
action list records successful framing without an audio request; unproved
positive actions produce diagnostics and no Event binding.

Authored pooled sources use the StringPool beside the selected export. Missing
pages withhold decoded-member names and the focused Skill/Buff action audit;
they do not select inline strings. Refused records retain bounded source-hash
and cursor diagnostics. Spawner pre-warning recovery supplies that same pool
and Audio's explicit native pair, checking native inputs and pool pages again
before returning contexts. These joins establish stored requests or naming
candidates within the owning reader's scope; live spawning, Wwise execution
and complete Skill/Buff schema coverage remain separate.

## Primary generated outputs

- `webui/data/lang/<LANG>/audio/{index,events,media}.json` plus lazy semantic
  shards, `voices.json` and `scene_backgrounds.json`;
- `webui/data/lang/<LANG>/gameplay/sound_effects.json` and the other Gameplay
  audio sidecars;
- `webui/data/lang/<LANG>/audio/conv/<key>.json`, merged by the Story page;
- decoded media under `game/Audio/shared/` (SFX/music) and
  `game/Audio/<LANG>/` (voice).

Heavy direct-effect records, including anonymous native input reads, live in
lazy media detail shards. Bus effect parameters remain in the shared unique
Bus catalog and are resolved through authored output/auxiliary Bus paths.
Convolution definitions can be reached through an Event's authored auxiliary
Bus path. Mastering Suite's recovered reads currently remain definition-only:
the published Event/media graph contains no serialized reference to those
definitions, so they have no row-specific disclosure or media ownership. A
decoded definition does not create a playback edge; a future exact effect-slot
reference is required before its reads appear on an Event or media detail.

## Evidence boundary

- Media identity, Wwise graph relation, authored consumer, runtime request,
  selected branch and audibility are separate layers
  ([`../game_data/audio_overview.md`](../game_data/audio_overview.md)).
- Event traversal and authored control curves do not prove live values or DSP
  response. A prefab source does not prove a scene instance.
- Selector-to-media joins retain the full package path, bank ID and Sound
  object ID. A legacy package basename needs a unique full scope in the Event
  evidence. Missing or ambiguous scope keeps candidate IDs and an explicit
  package-identity diagnostic instead of a direct link. Different base/hotfix
  bank bodies and their ordered Event actions remain separate authored records.
- Runtime bundles must pass source, build, language and terminal validation;
  otherwise they stay degraded and create no binding.
- A lossy native entry session remains diagnostic material even if its manual
  window closes correctly and its saved entry IDs are contiguous. Audio's
  callback-loss receipt covers the whole attached lifetime. Retain the prior
  admitted publication while investigating the recorder and static caller
  paths; surviving rows do not establish complete-window counts or new links.
- Story-line binding can close purpose investigation for a media record, but
  does not prove playback in a captured session.
- Current LevelSequence references use the authenticated pooled LevelScript
  owner and its named physical EOF. Literal IDs retain their exact stored text;
  dynamic or null operands remain unresolved. Stored ID matches with Timeline
  owners stay structural candidates until the current compiled Param evaluation
  and Director trigger are proved. They do not establish Event requests, Wwise
  posting or runtime activation; source failures cannot establish absence.
- Manual notes are user annotations and never upgrade confidence.
- Current LevelData Patrol candidates use the selected native pair, matching
  StringPool and authenticated sequential owner with named physical EOF.
  Signed stored AudioIds retain their source ranges and current typed action
  cases. Source failures remain explicit, and positive unproved blackboard
  children stop decoding. These are structural candidates: the compiled Audio
  sink remains unresolved, so no Event request, playback or absence follows
  from a stored value or zero emitted contexts.
- A decoded `soundEvent` member is a naming candidate even when it carries prose
  or outer whitespace; the page gains an Event name from it only on a selected
  HIRC Event-object hash match, and other authored references stay visible with
  `foundInWwise=false`. Use `decodedPayloadEventNameRecovery.promotedNames` or
  the final `eventNames`, not the raw `eventNameSources`, to tell whether that
  source supplied an identity.
- SkillData VoiceTriggerAction needs a current pooled owning action frame and
  an independently authenticated compiled Audio consumer. Historical byte-pattern
  matches and compatible AudioDialog names produce no current trigger links.
  Its unresolved coverage does not establish action absence.
- Exact SkillData/BuffData PlaySound actions stay in the Gameplay sound sidecar
  with raw literals, action paths, frame/event slots, native enum labels and
  typed target settings; only HIRC-matched actions join Event contexts, and an
  unlinked Buff action can show its trigger slot without gaining an owner.
- Current LevelScript authored sources require the standalone pooled family
  receipt, matching StringPool and selected native paths, followed by fresh
  named-owner EOF. Source, pool, native and complete reader inputs are checked
  on both sides of each operation. A refused owner or unavailable receipt stays
  diagnostic; zero emitted rows do not prove that audio actions are absent.
  Typed controls, voice keys, radio definitions and dynamic bindings retain
  their separate identities. Stored Event, cue and property strings remain
  candidates until current compiled field/result-to-consumer joins establish
  the request role; a music string can denote a control rather than Wwise
  posting. Property resolution also requires its own current LevelData owner
  source proof, and lifecycle joins require an independently proved topology.
- The selected `PlayVoiceNarrative` LevelScript reader now proves a stored
  `voId` voice key and `voiceHandle` output path in a ledger-joined source.
  The Audio page's authored voice-path relation remains separate from event
  execution, a produced handle, and audible playback.
- A verified generic runtime bundle can publish bounded managed external-source
  request paths and cookies in the Audio runtime summary. A captured path is
  an observed request argument. The current decoded index retains a shortened
  dialog path rather than the complete original VFS source path, so this
  summary does not bind a media row by reconstructing a prefix, matching a
  basename or equating a cookie with a media id. A sibling anonymous-source
  panel shows separately audited source pairs, flag states, and verified
  synchronous consumer-to-LockDataPtr nesting. Publication replays the exact
  saved trace, diagnostics, and profile against explicitly selected native
  inputs. A missing, mismatched, or changed input withholds that panel's claims.
  A bounded native-selection detail can also show captured descriptor text,
  its cloned source, the constructed anonymous owner, and its consumer/Lock
  relation within one verified same-thread selector interval. Counts cover
  the audited capture; bridge, consumer and optional owner/carrier representatives share one display
  budget. The text remains an observed native argument, without a link to a
  decoded media row or a claim that its backing file opened or decoded.
  These native summaries never annotate Event or media rows and leave the
  asynchronous managed-path-to-source/provider join open.
  The separate saved `audio source-owner` entry-only recipe admits a complete
  retail session as an independent
  `nativeEntryObservations` Runtime detail: counts include unobserved hooks,
  native texts stay grouped by entry hook, and source storage fields retain
  their local snapshot boundary. It does not merge entry counts into paired
  source relations. The native entry audit cannot
  supply result snapshots or same-thread parent nesting to the generic paired
  projection. New native carrier entries need their own complete-session
  admission before publication; no name/pointer/time proximity bridge is added.
  The combined `audio source-provider` selection adds local decoder
  preparation, ordinary/alternate factories, ordinary open dispatch and
  descriptor-input entries to the same independent detail. A complete retail
  session now supplies these entries and full voice-path inputs. Its optional
  `providerEntryObservations` detail shows independently authenticated caller
  roles and local provider/factory address-point matches. The observed factories
  use source-based preparation; decoder preparation was unobserved in that
  window. A failed dispatch gate withholds this child while preserving admitted
  base entries. Distinct representative voices share one capture window;
  repeated plays and separate per-voice sessions are unnecessary. Input text
  and an open-dispatch entry do not prove that storage, file opening, decoding
  or output succeeded.
  The `audio source-io` variant adds retained provider text/device
  snapshots and external-package path/key lookup inputs to the same entry-only
  lane. Its independent native gates and activation version keep prior saved
  recipes replayable. A complete recording now supplies these inputs. The
  optional `ioEntryObservations` child shows local retained descriptor/device
  states, a matching default package I/O address point, authenticated hash
  callers and independent lookup-key/table-count cohorts. Full-width keys are
  decimal strings to preserve their precision in the browser. Path/key equality
  is a cohort comparison, not a call chain or selected package/media binding.
  The expanded recipe now admits package-completion entries with separately
  gated local request/result equality, incoming success status and descriptor
  geometry. External-path samples also compare their computed key low word and
  modulo-width byte offset. The entire window is summarized before the display
  budget: repeated descriptors are counted together and text-bearing samples
  appear first. Earlier source-I/O recipes cannot supply completion fields. Each representative can be played once
  in the same window; package lookup fan-out does not require repeated playback.
  The expanded activation preserves those entries and adds default read-batch,
  platform completion and pre-transform observations in one window. Its
  independently gated `packageReadObservations` child now has an admitted
  complete recording. It separates platform error/transferred-byte inputs
  from local descriptor/cookie comparisons and keeps the buffer-word sample
  distinct from decoded PCM. The whole window is grouped into descriptor
  geometry cohorts before the display bound, with transform-range unions and
  distinct sampled-word counts. The selected voice's ranges span its descriptor.
  Optional indexed encoded-word comparisons match the sampled words across
  voice and numeric/background cohorts. This is a bounded candidate-index
  comparison, without live filename, pointer-generation or complete-buffer
  claims. Representative buffer words stay in a nested disclosure so the
  complete-window range and package comparisons remain easy to inspect.
  The observed-coverage disclosure counts encryption flags, relative offset
  alignment/origin and descriptor-range classes over the full admitted window.
  Stratified representative selection exposes its represented/total strata and
  preserves hook/interface/check-outcome diversity within the display limit.
  These counters measure the recording, not prevalence across installed files;
  repeated observations of one path cannot close an unobserved branch. A
  prepared receiver profile is available, but another single-voice recording
  is deferred under the corpus-first capture policy.
  The static proof now includes the embedded-transfer initializer, producer
  transport and conditional primary-provider and separate queued-receiver interfaces. Their request
  state updates and downstream wakeups stay distinct from decoding. The single
  Audio command can refresh this independent evidence disclosure directly in
  an existing current publication, with schema/language and concurrent-write
  guards, so further capture analysis does not require a broad semantic rebuild.
  Historical source profiles match maintained operational recipes exactly;
  descriptive evidence prose may change while retaining its declared key/type
  shape. Published claims always come from the current gated audit, never the
  saved profile's prose. The focused runtime-source refresh reuses only the same
  published bundle path and digest and preserves independent observations.
  A separate managed request/result disclosure recovers the already recorded
  Event ID, audio object, external path and returned playing ID. It does not
  pair those requests with asynchronous reads. The adapter's Event ID is not
  an external cookie or package key; old importer scalar labels were corrected.
  The optional offline-decode disclosure displays selected numeric-entry PCM
  comparisons and their channel/rate/duration metadata. Its independent receipt
  checks current inputs without decoding again; these results remain historical
  offline comparisons, separate from game-side PCM or Event selection.
  The owner/carrier detail requires its own authenticated entry-only profile
  and fresh strict replay. It shows local decoder-owner snapshot equality at
  a control handler, with nullable decoder slots and fixed source fields.
  Entry snapshots are not atomic, do not prove an internal branch or decoder
  creation, and cannot inherit a previous selector's pointer generation or path.
  Stored source data stays an anonymous pointer without text or media links.
  Interrupted recordings remain diagnostic archives. Even paired rows and a
  recorded target voice cannot replace the strict clean-stop receipt; keep
  existing validated publication until a new import passes. Missing carrier
  rows in such an attempt establish no negative playback/backend claim.
  A separate static provider-preparation detail shows authenticated
  decoder/owner/source reads, conditional pointer-versus-word transport and
  the anonymous source-argument halfword. Its selected-build gate runs without
  a runtime trace and publishes no claims on missing or mismatched inputs.
  A separate storage gate adds conditional ordinary-versus-alternate output
  interfaces and owned UTF-16 text copying under the reviewed singleton
  initialization. Storage failure withholds these claims while preserving
  authenticated preparation. The detail cannot establish a live provider, codec, opened file, live
  request continuity or audible output, and never annotates Event/media rows.

### What each rendered state refuses to claim

The independent static package inventory now appears before runtime captures.
Its current-roster gate covers available packages, including hotfix entries,
and exposes typed key duplication and external-key low-word collisions. It
keeps stored package identity separate from decoded-output provenance and live
package selection. The compact page projection never turns these keys into
Event/media links; exact inventory and changing counts remain in the raw gate's
generated report. This recovery lane runs offline and needs no sound playback.
Package rows also expose bounded previews of their own stored language tables,
with truncation marked explicitly. Summary label counts use exact labels only;
undeclared IDs remain unresolved. These labels do not establish spoken language
or runtime selection, and the complete tables remain in the raw corpus report.

The frontend renders these tokens verbatim (listed in the header comment of
`webui/src/features/audio/index.js`):

| state | does not claim |
| --- | --- |
| Music Switch tree paths (type `0x0C`, from `musicNodeEvidence`) | live group values, the selected leaf, audible output; a missing same-bank declaration is a local join gap. Rows need argument-only `pathKeys`, so an older shard that still carries the root sentinel shows no rows until a focused HIRC refresh |
| `monoBehaviourAudioIdField` role | any field executed, posted, selected or audible |
| Spawner pre-warning rotation | in-game placement; shown only when the nullable Vector3's presence flag is set |
| prefab source row | a level instance; `sceneId`/`sourceName`/`sourcePath` only on exact containment, `conflictingPrefabInstanceIdentityJoins` on disagreement |
| grammar-hash-preimage name | caller, trigger, execution, branch or audibility; only the owner and category its spelling encodes |
| authored-payload-literal name | a consumer, trigger or playback location: the spelling is exact, the holding field is unidentified |
| `noExplicitOutputBusSerialized` | default or parent routing, silence, or an effect-free path |
| `exactSameBankWwiseOutputBusAncestry` / `postProcessInheritedBusPaths` | caller, trigger, Event name, cross-bank parent override or runtime bus selection; proves only same-bank `DirectParentID` -> `overrideBusId` -> `CAkBus` routing category |
| `ownerKind=npc` | a single owner for a mixed Event (the NPC stays on occurrence/Clip evidence) |
| namespace and native-response groups | speaker choice, Wwise selection or playback location; shared media list every owner |
| AudioCue AST | condition truth, variable value, handler dispatch, cue execution, branch selection |
| `controlCatalog.staticRtpcAlignment` | current names when the gate is missing, mismatched, malformed or stale; `0x1802`/`0x1804` are never renamed |
| effect chain, RTPC, State, Aux-send, ducking rows | runtime DSP order, effective inheritance, live values, branch selection |
| built-in effect parameter names (`effectParameterNativeGate`) | shown only after the selected native triplet validates; Convolution Reverb and Mastering Suite show an expandable `structuralOnly` table of anonymous input read offsets, widths, read kinds and raw bytes. Scalar loads can have a float32 representation view, without a control name, unit, transformed value or runtime DSP role. Short blocks and malformed partitions show `failedClosed` diagnostics and no read rows; unread suffixes stay explicit. RoomVerb's private floats have no use-role label; a missing gate shows unverified; no live activation |
| `runtimeObservations.externalSourceRequestsStatus=ready` | a captured managed path/cookie request; no exact decoded-media binding, native-source ownership, file/codec choice or audibility |
| `runtimeObservations.nativeSourceObservationsStatus=ready` | anonymous source fields, verified same-thread consumer/LockDataPtr relations and selected native text/source/constructed-owner chains; no managed request ownership, Event/media owner, pointer lifetime, successful lookup, backing-file open, decoding or audibility |
| `staticProviderPreparation.status=validated` | static reads and conditional descriptor transport; optional `providerStorageStatus=validated` adds conditional initialized dispatch and owned text storage; no live invocation, codec meaning, opened file, decoder generation or audibility |
| semantic category or coarse ownership | playback placement or runtime status |
| `actionTypeName` | execution, target scope, Event selection; `operation` stays the masked grouping key and the two SDK-unnamed words stay unnamed |

ModelView native route summaries distinguish full reviewed route audits from
`currentBuildCallsitesOnly` re-derivations. A successful current method/callsite
check cannot retain a prior build's stronger branch, endpoint or async statuses;
those remain `notReprovedOnSelectedBuild`. Stored ModelView frames retain their audio fields and model/layer/state owner
chain through the selected pool and a fresh native operation. Audio publishes
these rows under `controlCatalog.modelViewStateStoredBehaviors`; stored bank
IDs and names do not create Event/media links or prove a native sink. Refused
or unavailable sources do not establish absence. The operation rechecks native,
reader and pool inputs on exit, and collection also rechecks source bytes and
membership before retaining any inventory.

## Focused refresh commands

```bat
python -m scripts.webui.audio.build_audio
python -m scripts.webui.audio.build_audio --skip-decode --refresh-hirc
python -m scripts.webui.audio.build_audio --semantics-only --language CN
```

Inspect `--help` for non-CN or targeted maintenance options. Focused audits
(`play_sound_action_corpus`, `native_play_sound_string`, `hirc_action_corpus`,
`hirc_named_reach`) are listed in [`../../scripts/README.md`](../../scripts/README.md).

## Highest-value remaining gaps

- The residual is not the `wwise/unknown` folder (a raw physical category whose
  media mostly carry a named Event) but the media whose only reaching Event is
  still `hashed-event:0x...`, plus External-Source-shaped ids no Event reaches.
  Quote those two, not the folder size. On the pooled build the JsonData
  StringPool and Lua constant routes name about 1,170 of the ~11,200 hashed
  Events and leave roughly 13,200 media reached only by hashed Events (counts
  live in the published `stringPoolEventNameRecovery` /
  `luaAudioLiteralEventNameRecovery` blocks). Most of the rest are Events no
  shipped string spells; they need a new name source, not a wider grammar.
- Events spelled `Play_au_*`/`indie_*` outside the byte grammar are recovered
  from supported decoded payload roots, and from the StringPool only as
  sibling pairs whose Events share a root-action object
  (`stringPoolSiblingWwiseEventAliases`); NPC montage clip names and EnvTalk ids
  are hash-gated candidates (`npcMontageClipEventNameRecovery`,
  `envTalkIdentifierEventNameRecovery`). Unpaired pool entries and other roots
  need a measured reader, not a prefix guess.
- Close more authored consumer-to-Event and Event-to-media ownership paths, and
  recover selector/parameter meaning without conflating control with playback.
  The native Event registry/queue pair and Play Action target lookup now join
  the posted ID, retained descriptor and selected target conditionally. The
  bank-source cookie and descriptor-selection rule are also checked, and
  representative external and direct numeric sound rows match playable FLAC
  PCM offline. Authored registration and conditional Action-list order now
  have native proofs, with existing-ID reuse and shared-link mutation explicit.
  Selected codec factories, native RIFF/format reads and sample-buffer
  interfaces are also checked. Original Opus code produces corroborated PCM
  offline, independently confirmed by isolated host execution. Selected
  numeric sources also produce original host WAVs through original resident-row
  admission, lookup and whole preparation under explicit table/input/provider
  conditions. Original node/source preparation also requests numeric file bytes
  and executes allocation/read/publication before the same context PCM;
  immediate/deferred and open/read/EOF behavior now have conditional proofs.
  Original package header/load/list admission, numeric lookup and media XOR now
  produce the same PCM under supplied load-call and stream-interface conditions;
  actual game load/reorder order and standard-stream/device scheduling remain
  separate. Original stream reads and Windows completion/decryption now feed
  resident publication and original memory-provider methods before identical
  context PCM, under supplied worker/device/handle/owner conditions. Actual
  byte counts and full-byte hashes remain necessary: native success alone does
  not exclude a short successful OS read. Native Vorbis
  reference differences remain separate from emulator/host differences;
  Original owner construction/parameter refresh, policy/frame admission, context frame
  assembly/release, frame preparation, filter bypass, master-bus
  output and render-buffer submission now have a conditional offline witness. It
  supplies authored parameter exclusions, scheduling, bus topology and COM
  interfaces. Native frame preparation populates descriptor fields and corrects
  the initial counter, preserving exact PCM; omitted preparation adds leading
  silence in a separate cohort. Final padding is distinguished from decoded PCM.
  Attachment success can also retain an unprepared suppressed source.
  The stronger offline cohort also executes original route creation into both
  source and bus lists, nonempty preparation, context gain refresh, row admission,
  native matrix mixing into separate bus PCM and bus frame reset. Logical sample
  values agree, with signed-zero bit changes recorded separately. Its output
  identity/cache, arena availability and scheduler/COM surfaces remain supplied.
  These facts close a conditional native transfer, without identifying the game's
  authored bus selection. Native matched-format sink negotiation and allocation
  now compose with that transfer; finite endpoint responses also prove format
  fallback, setup failure and available-frame query boundaries. No sink
  capacity/valid-frame count is assigned by the helper. Real endpoint selection,
  resampled sink output and live
  registry population, inherited owner/route/effect state, real device execution
  and audibility remain open.
  A separate offline cohort also enables original Sound own-property collection:
  native volume/makeup gain and source filters change its rendered PCM, and
  complete submitted values match independently reconstructed native gain
  arithmetic. Filter history and the ending fade can affect padded frames.
  Parent/bus registry state remains absent, so this does not establish effective
  game loudness or add runtime bindings to Audio rows.
  These static/offline facts do not add runtime bindings to the
  rendered Event/media rows. External files still need an observed posted
  descriptor/source chain; a shared cookie or file key alone cannot supply
  that owner.
- Keep unsupported codecs, missing chunks and unobserved runtime branches
  visible.
- The native callsite catalog (`contracts/audio_native.json`, v2) names its
  rows by type and method only; no build is pinned and no reviewed row is
  published unverified. On the measured build its rows -- callsites, selector
  setters, music state groups, ModelView routes, music transition
  registrations, runtime-system anchors -- are re-derived by name and published
  only when every claim holds, with that build's addresses; the rest are
  withheld with a reason, and playback call chains stay `pendingReview`
  (`native_callsite_rederivation.py` owns the rules). A
  re-derived row proves the literal and playback path, not its reviewed trigger
  prose (`branchConditionStatus`). Authored and HIRC evidence is unaffected.
  Positioned ModelView uses the current reviewed call-interface recipe in
  `audio_model_view_consumers.json`; it publishes no old field/endpoint claims.
  Its route remains `currentBuildCallsitesOnly`, with ownership and execution open.

See [`../game_data_recovery.md`](../game_data_recovery.md) for durable
serialized-data and native-consumer conclusions, and
[`../game_data/audio_overview.md`](../game_data/audio_overview.md) plus the HIRC
files beside it for the Wwise chain.

### Browser initialization cost

Audio summary rows already publish `linkedFileSearch` covering lazy detail
file references. The browser consumes that string directly; repeating a
recursive file scan over every summary adds avoidable work without adding
evidence. Rows lacking the field retain the direct scan. Initial index, note
and update reads run concurrently, followed by the Event read. Event taxonomy
still precedes media normalization so media context filters retain their
Event-derived tags. The page renders no index-level overview, so the published
`scene_backgrounds.json` and catalog sections have no frontend consumer.
Index and list shards use HTTP revalidation during ordinary loads and bypass
caches on explicit retries; generated publications and evidence boundaries
remain unchanged.
