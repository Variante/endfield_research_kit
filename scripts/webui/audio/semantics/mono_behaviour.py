"""MonoBehaviour audio-id contexts and the runtime model.

Scans published MonoBehaviour objects for audio-id carriers and projects the
runtime-system model. A carrier is a serialized field, not a playback claim.

For ``monoBehaviourAudioIdField`` contexts the serialized path is the
evidence; the ``component*`` role is a static field label, with layout, raw
values and exact GameObject placement searchable separately. Complete
``AudioMapData`` schemas admit their exact trigger enter/exit, level
lifecycle and outdoor-room-tone ``uint32`` Event fields; the schema gate
rejects incomplete lookalikes before a numeric match becomes a context.

The External Source rows record static native facts: the serialized External
Source source records share one source id equal to the constant the
VoicePlayer helper writes before ``PostEventExternal`` (closing the
source-cookie identity and callback-family selection), and the managed
``externalSourceKey`` becomes ``AkExternalSourceInfo.szFile`` before native
descriptor copying. Neither identifies a per-request path, a sourceInfo
instance, an opened handle or audible PCM."""

from __future__ import annotations
from scripts.source_paths import INSTALLED_LAYERS, ExportLayout

import hashlib
import importlib
import json
import re
import struct
import sys
from scripts.webui.audio.semantics import identifiers
from scripts.webui.audio.semantics import managed_literals
from scripts.webui.audio.semantics import scene_backgrounds, voice_templates
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from scripts.webui.audio.semantics.context_utils import AUDIO_SEMANTIC_SCHEMA_VERSION as AUDIO_SEMANTIC_SCHEMA_VERSION
from scripts.webui.audio.semantics.context_utils import append_context as _append_context
from scripts.webui.audio.semantics.context_utils import json_dump as json_dump
from scripts.webui.audio.semantics.context_utils import load_json as load_json
from scripts.webui.audio.semantics.context_utils import normalize_posix as normalize_posix

from scripts.game_data.extraction.animestudio_index_io import (
    ObjectIndexUnavailable,
    iter_effective_layer_objects,
    load_published_schema_fields,
    published_object_index_path,
)
from scripts.common import sha256_file as file_sha256
from scripts.game_data.il2cpp.protocol import read_compressed_uint32


def runtime_spec(
    type_name: str,
    layer: str,
    meaning: str,
    *,
    fields: Iterable[str] = (),
    methods: Iterable[str] = (),
    enum_values: bool = False,
    serialized_layout: dict[str, Any] | None = None,
    runtime_execution_status: str = "",
) -> dict[str, Any]:
    row = {
        "type": type_name,
        "layer": layer,
        "meaning": meaning,
        "fields": tuple(fields),
        "methods": tuple(methods),
        "enumValues": enum_values,
    }
    if serialized_layout:
        row["serializedLayout"] = dict(serialized_layout)
    if runtime_execution_status:
        row["runtimeExecutionStatus"] = runtime_execution_status
    return row


from scripts.repo_paths import REPO_ROOT
from scripts.common import WEBUI_BUILD_DIR
from scripts.game_data.unity_store import UnityObjectRow, UnityObjectStore, open_store_if_present

ROOT = REPO_ROOT

METADATA_HELPER = ROOT / "tools/endfield-il2cpp/catalog_option_flow_metadata.py"

RUNTIME_CACHE_PATH = WEBUI_BUILD_DIR / "audio" / "semantics" / "runtime_metadata.json"

MONO_BEHAVIOUR_AUDIO_EVENT_FIELD_NAMES = frozenset({
    "_spawnAudioEvent", "_finishAudioEvent", "_onHitAudioEvent",
    "_onStartMoveAudioEvent", "_onStopMoveAudioEvent",
    "_onRotationGroundOneShotAudioEvent", "_onEnableLoopAudioEvent",
    "normalAudiId", "audioKey", "_audioKey", "soundEvent",
    "enterSoundName", "exitSoundName", "startHitEvent", "endShootSoundName",
    "shootIsHitSoundName", "shootNotHitSoundName", "aimableSoundEvent",
    "notAimableSoundEvent", "capacityCountLowEvent", "enterWaterSfx",
    "exitWaterSfx", "splashSfx",
})

MONO_BEHAVIOUR_AUDIO_EVENT_PREFILTERS = tuple(sorted(
    {f"{name}._id" for name in MONO_BEHAVIOUR_AUDIO_EVENT_FIELD_NAMES}
    | {
        "soundBase.soundSpawn", "soundBase.soundFinish", "PlayLineSound",
        "triggerFunctions", "levelGlobalEvents",
    }
))

MONO_BEHAVIOUR_AUDIO_CONTEXT_CACHE_SCHEMA_VERSION = 6

RUNTIME_MODEL_CACHE_SCHEMA_VERSION = 111

METADATA_EVENT_SYMBOL_SCHEMA_VERSION = 1

METADATA_EVENT_SYMBOL_RE = re.compile(r"^AU_[A-Z0-9_]+$")

RUNTIME_SYSTEM_SPECS = (
    runtime_spec(
        "Beyond.Audio.AudioVFSLoader",
        "packages",
        "Loads init, main, audit, language, and hotfix PCK families from the game VFS.",
        fields=(
            "s_loadedInitPckInfo", "s_loadedMainPckInfo", "s_loadedAuditPckInfo",
            "s_loadedLangPckInfo", "s_loadedHotfixPckInfo", "s_pendingLanguageBlock",
        ),
        methods=("TryLoadInitPck", "TryLoadMainPck", "TryLoadLanguagePck", "LoadExtraPckFromPath"),
    ),
    runtime_spec(
        "Beyond.Audio.AudioBankManager",
        "banks",
        (
            "Owns named Wwise BankHandle references and asynchronous load/unload lifetime. Event-owned "
            "banks used by AudioAssetHelper are a separate direct AkSoundEngine path keyed by Event id."
        ),
        fields=("s_loadedBankHandles",),
        methods=("LoadMainPCK", "LoadBankAsync", "UnloadBank", "UnloadAllBanks", "IsBankLoaded"),
    ),
    runtime_spec(
        "Beyond.Audio.AudioAssetCache",
        "banks",
        (
            "Tracks active, least-recently-used cached, and pinned Event resources before the adapter "
            "posts the Event into Wwise."
        ),
        fields=("s_lruUsingEvents", "s_cachedEvents", "s_pinnedEvents"),
        methods=(
            "PinEvent", "UnpinEvent", "ActivateAsset", "DeactivateAsset",
            "ForceReleaseCachedAsset", "GetLeastActiveAssetAndUncache",
        ),
    ),
    runtime_spec(
        "Beyond.Audio.AudioAssetHelper",
        "banks",
        (
            "Prepares, pins, caches, and garbage-collects Event-owned audio resources. On a cache miss it "
            "loads the Event-id bank, prepares exactly one Event id, then completes the adapter callback."
        ),
        fields=(
            "s_memoryBudget", "s_waitingCallbacks", "s_pendingLoadRequests",
            "s_solidLoadedEvents",
        ),
        methods=(
            "LoadEventAsync", "_DoLoadEventAsync", "_OnBankLoadedDoPrepareEvent",
            "_OnDonePrepareEvent", "_TryDequeueAndInvokeCallback", "PinEvent", "UnpinEvent",
            "UnloadEvent", "ReleaseAllCachedEventsSync",
        ),
    ),
    runtime_spec(
        "Beyond.Audio.AudioHashGenerator",
        "wwise_bridge",
        (
            "Converts authored Event, Switch, State, RTPC, and cue names to the uint identifiers used by "
            "the stock Wwise bridge."
        ),
        methods=("Compute",),
    ),
    runtime_spec(
        "Beyond.Audio.AudioAdapter",
        "wwise_bridge",
        (
            "Low-level bridge for Wwise events, states, switches, RTPCs, objects, listeners, and "
            "seek/stop operations. Event posting uses an internal playing id while resources are "
            "prepared, then maps it to the real Wwise playing id."
        ),
        methods=(
            "PostEvent", "PostEventExternal", "StopByPlayingId", "PauseByPlayingId", "ResumeByPlayingId",
            "SetState", "SetSwitch", "SetRtpc", "SeekOnEvent", "RegisterGameObject",
            "UnregisterGameObject", "SetListener", "SetDefaultListener", "SetAudioLanguage",
            "_OnEventPreparedDoPostEvent", "_OnEventCallback", "_OnExternalSourceEventCallback",
            "_PostEvent", "_PostEventWithExternalSource",
            "_ExecuteActionOnPlayingId",
        ),
    ),
    runtime_spec(
        "AkCallbackManager",
        "wwise_bridge",
        (
            "Dispatches native Wwise Event, Duration, Marker, playlist, music-sync, MIDI, and source-change "
            "callbacks into managed callback payloads. Callback-info types expose ids and selections, but no live "
            "callback payload was captured."
        ),
        fields=("ms_sourceChangeCallbackPkg",),
        methods=("PostCallbacks", "_ProcessEventCallback", "SetBGMCallback"),
        runtime_execution_status="callbackCapabilityExactPayloadsNotObserved",
    ),
    runtime_spec(
        "AkSoundEngine",
        "wwise_bridge",
        (
            "Generated Wwise C# bridge. PostEvent crosses the native P/Invoke boundary and returns "
            "the real playing id; ExecuteActionOnPlayingID applies stop/pause/resume to that id."
        ),
        methods=(
            "PostEvent", "LoadBank", "PrepareEvent", "UnloadBank", "ExecuteActionOnPlayingID",
            "SetState", "SetSwitch", "SetRTPCValue", "PerformStreamMgrIO",
        ),
    ),
    runtime_spec(
        "Beyond.Audio.AudioActionQueueHelper",
        "wwise_bridge",
        (
            "Queues playing-id actions issued before asynchronous Event preparation has produced "
            "a real Wwise playing id, then resolves and consumes them on later frames."
        ),
        fields=("s_executeActionQueue", "QUEUE_LIFETIME_FRAME"),
        methods=("QueueExecuteAction", "ConsumeQueue", "_ConsumeExecute"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioManager",
        "gameplay_orchestrator",
        "Gameplay-facing audio facade and owner of music, cue, state, listener, spatial, scene, NPC, and factory-related processors.",
        fields=(
            "<listener>k__BackingField", "<stateSystem>k__BackingField",
            "<gameplayStatusSystem>k__BackingField", "<music>k__BackingField",
            "<cueSystem>k__BackingField", "<sceneEmitterProcessor>k__BackingField",
            "<roomManager>k__BackingField", "<npcSystem>k__BackingField",
        ),
        methods=("PostEvent", "PostAudioCue", "SetRtpc", "SetSwitch", "PlaySoundAtPosition", "LoadLevel"),
    ),
    runtime_spec(
        "Beyond.Gameplay.View.Animation.AnimatorMono",
        "animation_callbacks",
        (
            "Receives normal and positioned AnimationClip audio callbacks, resolves the owning "
            "entity or a temporary positioned emitter, and tracks returned playing ids for "
            "montage/timeline lifetime control."
        ),
        methods=(
            "PostAudioEvent", "PostAudioEventAtPosition", "_TryStartAudioEventMontageMonitor",
            "TrackAudioForTimelinePlayable", "StopAllAudioForPlayable",
        ),
    ),
    runtime_spec(
        "Beyond.Gameplay.Actions.GameAction",
        "levelscript_audio",
        (
            "LevelScript-facing facade that routes resolved Event parameters to the global emitter, "
            "a target entity, a world-position emitter, AudioMusicSystem, or playing-id lifetime controls."
        ),
        methods=(
            "PlayAudio", "PlayAudioAtPosition", "PlayAudioOnTarget", "PostAudioCue",
            "PostMusicEvent", "StopAudio", "PauseAudio", "ResumeAudio",
        ),
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.PlaySoundAction",
        "skill_actions",
        (
            "Executes authored ability sound actions, retains every returned playing id, "
            "supports object-, position-, and weapon-mount posting, seeks for time dilation, "
            "and stops retained instances with the configured fade when the action ends."
        ),
        fields=(
            "m_audioInstanceIds", "m_startTimestamp", "m_isInTimeDilation",
            "m_isPausingForTimeDilation", "m_timeDilationPassedUnscaledTime",
        ),
        methods=(
            "OnCreate", "ExecuteInternal", "_DoPlaySound", "_PlaySoundByWeaponMountPoint",
            "_DoPostEvent", "_DoPostEventAtPosition", "_IsSourceFromMainCharacter",
            "_InitialSeek", "_TimeDilationSeek", "OnTick", "OnEnd", "_StopAllSoundInstance",
        ),
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.PlaySoundAction+PlaySoundActionData",
        "skill_actions",
        (
            "Authored ability sound-request controls: event identity, interrupt and playback seek, "
            "stop/fade lifetime, target/emitter and mount-point routing, weapon routing, and "
            "time-dilation pause/seek thresholds."
        ),
        fields=(
            "_soundEvent", "_stopOnEnd", "_stopFadeDurationMs", "_canInterruptTimeMs",
            "_intrptFadeDurationMs", "_jumpToWhenPlayMs", "_useTempEmitter", "targetSettings",
            "mountPoint", "followMountPoint", "useWeaponMountPoint", "weaponIndex",
            "weaponMountPoint", "useTimeDilationPauseAndSeek", "timeDilationPauseThreshold",
            "timeDilationSeekThreshold", "timeDilationFadeOutDurationMs",
            "timeDilationFadeInDurationMs",
        ),
        methods=("get_actionType", "get_isNonLoopEvent", "get_showTempEmitterWarning"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.CharInteractPerform.AudioEventActData",
        "character_interaction_audio",
        (
            "Authored character-interaction audio action data. The current subtype adds "
            "stop/2D routing, attached-actor type/index, and a numeric AudioId to the "
            "common interaction-action timing fields."
        ),
        fields=("endStop", "is2D", "attachedActorType", "charIndex", "audioEvent"),
        methods=("get_actionType",),
        serialized_layout={
            "ownerType": "Beyond.Gameplay.Core.CharInteractPerform.CharInteractPerformRuntimeCfg",
            "ownerMemberCount": 27,
            "unionTag": 2,
            "memberCount": 15,
            "actionPhases": ("bodyTypeActions", "endActions", "loopActions", "preStartActions", "startActions"),
        },
        runtime_execution_status="runtimeNotObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.CharInteractPerform.AudioEventAction",
        "character_interaction_audio",
        (
            "Runtime action class for AudioEventActData. Metadata proves the shipped OnPlay "
            "entry point but not that a recovered perform or Event posted in a live session."
        ),
        methods=("get_audioEventActData", "OnPlay"),
        runtime_execution_status="runtimeNotObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.InteractiveAudioSetting",
        "interactive_audio",
        "Maps interactive model/sub-template identities and lifecycle states to named audio Events.",
        fields=("subTemplateList",),
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.InteractiveAudioComponent",
        "interactive_audio",
        (
            "Resolves the serialized interactive-audio map, enters and exits lifecycle states, "
            "and posts the mapped normal or custom audio Event on the interactive object."
        ),
        fields=("m_curState", "m_hasInitConfig", "m_audioData", "m_openAudio", "m_currentLevel"),
        methods=(
            "AssignData", "InitSelf", "_ParseAudioData", "IsAudioStateValid",
            "SwitchAudioCustomState", "SwitchAudioState", "_SwitchState", "_EnterState",
            "_PostAudioEvent", "_ExitState", "_ProcessAudio", "_ProcessCustomAudio",
        ),
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.PhysicsAudioComponentData",
        "physics_audio",
        (
            "Authored interactive-object movement, impact, and rotation Event/RTPC settings. "
            "The current MemoryPack payload is one inherited dynamic-property map whose "
            "21 keys are assigned by ApplyProperties."
        ),
        fields=(
            "<needTrackMovement>k__BackingField",
            "<onHitAccelerationSqrThreshold>k__BackingField",
            "<onStartMoveAudioEvent>k__BackingField",
            "<onStopMoveAudioEvent>k__BackingField",
            "<onHitAudioEvent>k__BackingField",
            "<onHitMaxPlayPerMove>k__BackingField",
            "<onHitMinIntervalTime>k__BackingField",
            "<velocitySqrRtpc>k__BackingField",
            "<accelerationSqrRtpc>k__BackingField",
            "<needTrackRotation>k__BackingField",
            "<onRotationLoopAudioEvent>k__BackingField",
            "<onRotationLoopStartAngularVelocitySqr>k__BackingField",
            "<onRotationLoopEndAngularVelocitySqr>k__BackingField",
            "<onRotationOneShotAudioEvent>k__BackingField",
            "<onRotationOneShotTriggerRatio>k__BackingField",
            "<onRotationGroundLoopAudioEvent>k__BackingField",
            "<onRotationGroundLoopStartAngularVelocitySqr>k__BackingField",
            "<onRotationGroundLoopEndAngularVelocitySqr>k__BackingField",
            "<onRotationGroundOneShotAudioEvent>k__BackingField",
            "<onRotationGroundOneShotTriggerRatio>k__BackingField",
            "<angularVelocitySqrRtpc>k__BackingField",
        ),
        methods=("ApplyProperties", "get_interactiveComponentType"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.PhysicsAudioComponent",
        "physics_audio",
        (
            "Runtime component that owns the physics-audio Mono bridge. Static metadata "
            "does not show which configured object was instantiated or updated."
        ),
        fields=("m_audioPhysicsMono",),
        methods=("GetAudioPhysicsMono", "InitSelf", "OnRelease"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.ModelViewStateController.AudioBehavior",
        "model_view_state_audio",
        (
            "Executes the tag-0x0001 state behavior for a normal or custom audio request. "
            "Static metadata and authored data do not prove that Execute ran."
        ),
        fields=(
            "<TriggerTime>k__BackingField", "<CanLoopActive>k__BackingField",
            "m_data", "m_context", "m_audioHandle",
        ),
        methods=("Reset", "Init", "Execute"),
        serialized_layout={
            "dataType": "Beyond.Gameplay.Core.ModelViewStateController.MVSCAudioBehaviorData",
            "unionTag": 1,
            "unionTagHex": "0x0001",
            "memberCount": 14,
            "behaviorType": 1,
            "fields": (
                "audioNodeName", "customAudioId", "eAudioTriggerState", "isCustom",
                "isDirectlyPlay", "normalAudioId", "stopOnEnd", "transitionTime",
            ),
        },
        runtime_execution_status="notObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.ModelViewStateController.AudioPositionBehavior",
        "model_view_state_audio",
        (
            "Executes the tag-0x0002 positioned audio behavior. Authored placement and "
            "timing are exact; runtime posting remains unobserved."
        ),
        fields=(
            "<TriggerTime>k__BackingField", "<CanLoopActive>k__BackingField",
            "<CanContinusTrigger>k__BackingField", "m_data", "m_context", "m_audioHandle",
        ),
        methods=("Reset", "Init", "Execute"),
        serialized_layout={
            "dataType": "Beyond.Gameplay.Core.ModelViewStateController.MVSCAudioPositionBehaviourData",
            "unionTag": 2,
            "unionTagHex": "0x0002",
            "memberCount": 14,
            "behaviorType": 8,
            "fields": (
                "audioNodeName", "customAudioId", "eAudioTriggerState", "isCustom",
                "isDirectlyPlay", "normalAudioId", "stopOnEnd", "transitionTime",
            ),
        },
        runtime_execution_status="notObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.ModelViewStateController.AudioRtpcBehavior",
        "model_view_state_audio",
        (
            "Executes the tag-0x0003 RTPC behavior, optionally from continuous/blackboard "
            "state. Runtime RTPC application remains unobserved."
        ),
        fields=(
            "<TriggerTime>k__BackingField", "<CanLoopActive>k__BackingField",
            "m_data", "m_context", "m_prevValue", "m_hasPrevValue",
        ),
        methods=("Reset", "Init", "Execute", "_TrySetRTPC"),
        serialized_layout={
            "dataType": "Beyond.Gameplay.Core.ModelViewStateController.MVSCAudioRTPCBehaviourData",
            "unionTag": 3,
            "unionTagHex": "0x0003",
            "memberCount": 13,
            "behaviorType": 9,
            "fields": (
                "audioNodeName", "audioRTPCSetValue", "audioRTPCValue", "behaviourType",
                "continuousTick", "dependBlackBoard", "dependFloatKey",
            ),
        },
        runtime_execution_status="notObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.ModelViewStateController.AudioSpatialAudioBehavior",
        "model_view_state_audio",
        (
            "Executes the tag-0x0004 spatial/portal-audio control. The shipped serialized "
            "type spells SpatialAuido; runtime application remains unobserved."
        ),
        fields=(
            "<TriggerTime>k__BackingField", "<CanLoopActive>k__BackingField",
            "m_data", "m_context", "m_totalTime", "m_directSet",
            "m_targetClosePercentage",
        ),
        methods=("Reset", "Init", "Execute"),
        serialized_layout={
            "dataType": "Beyond.Gameplay.Core.ModelViewStateController.MVSCAudioSpatialAuidoBehaviourData",
            "unionTag": 4,
            "unionTagHex": "0x0004",
            "memberCount": 12,
            "behaviorType": 13,
            "fields": (
                "continuous", "dependBlackBoard", "dependFloatKey", "directSet",
                "targetClosePercentage", "totalTime",
            ),
        },
        runtime_execution_status="notObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Core.InteractiveAudioComponent+EAudioTriggerState",
        "interactive_audio",
        "Exact interactive-object lifecycle states accepted by the runtime audio component.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem",
        "music",
        "Selects music modes and Wwise state groups across exploration, combat, missions, dialogs, cutscenes, factory, loading, and standalone playback.",
        fields=(
            "MUSIC_STATE_GROUP_ID", "MUSIC_MAP_STATE_GROUP_ID", "BATTLE_MUSIC_STATE_GROUP_ID",
            "BATTLE_MUSIC_INTENSITY_STATE_GROUP_ID", "MISSION_MUSIC_STATE_GROUP_ID",
            "DIALOG_MUSIC_STATE_GROUP_ID", "CUTSCENE_MUSIC_STATE_GROUP_ID",
            "LOGIN_MUSIC_STATE_GROUP_ID", "META_MUSIC_STATE_GROUP_ID",
            "REMOTE_COMM_MUSIC_STATE_GROUP_ID",
        ),
        methods=(
            "PostMusicEvent", "StartLoginMusic", "PauseMusic", "ResumeMusic", "StopMusic",
            "SwitchToDialogMusic", "PlayStandaloneMusic", "ManualSetMusicState",
            "ManualSetBattleMusicState", "ManualSetBattleMusicIntensityState",
        ),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseMusicState",
        "music",
        "Top-level authored music modes exposed to the Wwise state system.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseBattleMusicState",
        "music",
        "Battle music phase states.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseBattleMusicIntensityState",
        "music",
        "Battle music intensity states.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseMusicMapState",
        "music",
        "World-map music selector values.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseMissionMusicState",
        "music",
        "Mission music sub-state values.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseDialogMusicState",
        "music",
        "Dialog music sub-state values.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseCutsceneMusicState",
        "music",
        "Cutscene music sub-state values.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseLoginMusicState",
        "music",
        "Login music phases.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseMetaMusicState",
        "music",
        "Meta/gacha music modes.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicSystem+EWwiseRemoteCommMusicState",
        "music",
        "Remote-communication music phases.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioCueSystem",
        "cues",
        "Resolves named cues with scoped bool/int/float/string variables and default handlers.",
        fields=("m_boolVarDictList", "m_intVarDictList", "m_floatVarDictList", "m_stringVarDictList"),
        methods=("PostCue", "SetBoolVar", "SetIntVar", "SetFloatVar", "SetStringVar", "OnCueTimelinePlayableStop"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioStateSystem",
        "game_state",
        "Converts gameplay and loading/tag state into ordered audio transition actions.",
        fields=("m_orderedActionDictList", "m_currentState", "GAMEPLAY_TAG_CONDITION_LIST"),
        methods=("RegisterTransitionAction", "CurrentHasState", "OnInFactoryAreaMainRegionChanged", "_OnAudioStateChanged"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioStateSystem+EAudioState",
        "game_state",
        "High-level audio state flags for combat, dialog, cutscenes, remote communication, factory, and loading.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Actions.LevelEvent.OnAudioStateChanged",
        "level_event_condition",
        (
            "Trigger input that compares masked previous/current EAudioState values. "
            "It observes an audio-state transition and does not post a Wwise Event."
        ),
        fields=("_expectFromState", "_expectToState", "_fromStateMask", "_toStateMask"),
        methods=("get_eventKey", "CollectParams", "Process"),
        serialized_layout={
            "unionTag": 0x0048,
            "unionTagHex": "0x0048",
            "eventKey": 148,
            "authoredOccurrenceCount": 0,
            "parameterType": "Param<EAudioState>",
            "predicate": (
                "(from & fromMask) == (expectFrom & fromMask) && "
                "(to & toMask) == (expectTo & toMask)"
            ),
        },
        runtime_execution_status="notObservedNoAuthoredOccurrence",
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioStateSystem+MaskCondition",
        "level_event_condition",
        "Exact masked EAudioState equality predicate used by OnAudioStateChanged.",
        methods=("IsMet",),
        runtime_execution_status="notObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Actions.LevelEvent.OnMusicBeatEvent",
        "level_event_condition",
        (
            "Trigger input that intersects an authored AudioCallbackType mask with a runtime "
            "music-callback mask. It is a condition, not a playback request."
        ),
        fields=("_beatType",),
        methods=("get_eventKey", "CollectParams", "Process"),
        serialized_layout={
            "unionTag": 0x007A,
            "unionTagHex": "0x007a",
            "eventKey": 44,
            "authoredOccurrenceCount": 0,
            "parameterType": "Param<Beyond.Audio.AudioCallbackType>",
            "predicate": "(authoredCallbackMask & runtimeCallbackMask) != 0",
        },
        runtime_execution_status="producerAndExecutionUnresolvedNoAuthoredOccurrence",
    ),
    runtime_spec(
        "Beyond.Audio.AudioCallbackType",
        "level_event_condition",
        (
            "Callback flags accepted by OnMusicBeatEvent, including music beat, bar, entry, "
            "exit, grid, user-cue, and point masks."
        ),
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioListenerTracker",
        "spatial",
        "Moves the listener differently for gameplay, cinematics, factory top view, and dialog cameras.",
        fields=("m_gameplayTick", "m_cinematicTick", "m_facTopViewTick", "m_dialogTick", "m_currState"),
        methods=("SetListener", "RegisterDialogueListener", "OnFactoryTopViewChanged", "_SetListenerStateFromGameState"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.SpatialAudioManager",
        "spatial",
        "Coordinates acoustic geometry, occluders, rooms, and portals.",
        fields=("m_roomManager", "m_occluderManager", "m_geoManager", "m_portalManager"),
        methods=("PreloadAcousticGeo", "LoadRoom", "LoadPortal", "SetPortalOpenPercentageAtPos"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioSceneEmitterProcessor",
        "world_emitters",
        "Streams and culls single and large authored scene emitters.",
        fields=("m_singleEmitters", "m_largeEmitters", "m_cachedLargeEmitterData"),
        methods=("OnEmitterLoaded", "OnEmitterUnloaded", "_ProcessCulling"),
    ),
    runtime_spec(
        "Beyond.Audio.AudioRoomData",
        "spatial",
        "Room-tone, auxiliary-bus, transmission, reverb, and reflection parameters passed to spatial audio.",
        fields=(
            "roomToneId", "priority", "auxBusId", "parentRoomId", "auxLevel",
            "transmissionLoss", "transitionWidth", "t60DecayTIme", "preDelayTime",
            "reverbLevel", "erLevel", "flags",
        ),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioRemoteFactoryBridge",
        "factory",
        "Posts and updates factory-unit, region, building-state, construction, destruction, and top-view audio.",
        methods=(
            "RegisterAudioFragment", "OnFactoryTopViewChanged", "TriggerFactoryMainRegionAudio",
            "OnBuildingStateChanged", "PlayBuildUpAudio", "PlayDestroyAudio", "PostEventOnUnit",
            "UpdateNodeMode", "GetAudioStateValueFromNodeMode",
        ),
        runtime_execution_status="staticSetterAndValueMappingExactLiveModeNotObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioGamePadManager",
        "output_device",
        "Selects the global Wwise gamepad backend and creates/removes Motion and controller-speaker output devices for XInput or ScePad.",
        fields=(
            "m_wwiseMotionOutputDeviceId",
            "m_wwiseControllerSpeakerOutputDeviceId",
        ),
        methods=(
            "_TryAddXInputMotionOutput", "_TryRefreshScePadHandle",
            "_DoOnInputTypeChanged", "_ReAddControllerOutputDevice",
            "_TryRemoveControllerOutputDevice",
        ),
        runtime_execution_status="staticStateAndOutputDeviceCallsitesExactLiveEventToDeviceRoutingNotObserved",
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.VoiceResponseProcessor",
        "responsive_voice",
        "Filters responsive voice through state, random, band-limit, cooldown, and selection gates before queueing playback.",
        methods=("Response", "_HandleStateCheck", "_HandleRandom", "_HandleBandLimit", "_HandleCoolDown", "_HandleSelection"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.VoiceResponseProcessor+EResponseDecideReason",
        "responsive_voice",
        "Explicit success/failure reasons for responsive-voice selection.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Audio.AudioEventPlayable",
        "timeline",
        "Timeline event carrier with stop, fade, seek, binding, 2D/emitter, duration, and exit-event controls.",
        fields=(
            "_audioEventKey", "_stopEventAtClipEnd", "_fadeOutWhenStop", "_fadeOutTime",
            "_enableSeek", "m_eventDuration", "_useBindingObj", "_is2D", "_emitter", "_exitAudioEvent",
        ),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.AudioMusicPlayable",
        "timeline",
        "Timeline music carrier with a named event, action type, and skip behavior.",
        fields=("_audioEventKey", "musicActionType", "triggerOnSkip"),
    ),
    runtime_spec(
        "Beyond.Audio.AudioCuePlayable",
        "timeline",
        "Timeline cue carrier with authored start and end cue names.",
        fields=("_startCueName", "_endCueName"),
    ),
    runtime_spec(
        "Beyond.Gameplay.Audio.Utils.AudioBlackScreenBehaviour+ERetainFlag",
        "mix_control",
        "Black-screen transitions independently retain ambience, music, SFX, voice, and UI buses.",
        enum_values=True,
    ),
    runtime_spec(
        "Beyond.Audio.AudioEventType",
        "taxonomy",
        "Engine event taxonomy for SFX, music, state, game-sync, voice, controller, vibration, and global events.",
        enum_values=True,
    ),
)

def _metadata_module() -> Any:
    spec = importlib.util.spec_from_file_location("endfield_audio_metadata_helper", METADATA_HELPER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load metadata helper: {METADATA_HELPER}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

def collect_metadata_event_symbol_aliases(
    metadata_path: Path | None,
    current_wwise_event_hashes: Iterable[int],
) -> dict[str, Any]:
    """Join exact ``AU_*`` IL2CPP field symbols to current Wwise Event IDs.

    These fields are shipped game-side constants, not observed calls.  The
    hash join therefore recovers an Event's symbol identity and conservative
    name-prefix category, while leaving its runtime caller/trigger unresolved.
    Hash collisions are excluded rather than choosing one field arbitrarily.
    """

    base: dict[str, Any] = {
        "schemaVersion": METADATA_EVENT_SYMBOL_SCHEMA_VERSION,
        "source": "Endfield_Data/il2cpp_data/Metadata/global-metadata.dat:string-field",
        "evidence": "exactIl2CppMetadataFieldNameAudioHashAndCurrentWwiseEvent",
        "metadataSha256": None,
        "metadataSize": None,
        "metadataVersion": None,
        "status": "degraded",
        "candidateCount": 0,
        "matchCount": 0,
        "ambiguousHashCount": 0,
        "entries": [],
        "evidenceBoundary": (
            "An AU_* field name hashed with the current AudioHashGenerator and "
            "matching a scanned Wwise Event proves a static game-side symbol to "
            "uint32 Event identity join. It does not prove a runtime setter, "
            "caller, execution, selected Wwise branch, or audibility."
        ),
    }
    if metadata_path is None or not metadata_path.is_file():
        base["reason"] = "Installed IL2CPP metadata was unavailable."
        return base

    current_hashes = {
        int(value) & 0xFFFFFFFF
        for value in current_wwise_event_hashes
        if isinstance(value, int)
    }
    metadata_sha256 = file_sha256(metadata_path)
    base.update({
        "metadataSha256": metadata_sha256,
        "metadataSize": metadata_path.stat().st_size,
    })
    module = _metadata_module()
    md = module.Metadata(metadata_path)
    base["metadataVersion"] = int(md.version)
    by_hash: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for type_def in md.types:
        declaring_type = md.type_full_name(type_def)
        for field in md.fields_for(type_def):
            field_name = str(md.string(field.name_index) or "").strip()
            if not METADATA_EVENT_SYMBOL_RE.fullmatch(field_name):
                continue
            base["candidateCount"] += 1
            event_hash = identifiers.audio_hash_generator_compute(field_name)
            if event_hash not in current_hashes:
                continue
            by_hash[event_hash].append({
                "eventHash": event_hash,
                "eventHashHex": f"0x{event_hash:08x}",
                "name": field_name,
                "metadataField": field_name,
                "metadataDeclaringType": declaring_type,
                "metadataFieldIndex": int(field.index),
                "metadataFieldToken": f"0x{int(field.token):08x}",
                "metadataSha256": metadata_sha256,
                "source": base["source"],
                "evidence": base["evidence"],
            })

    entries: list[dict[str, Any]] = []
    for event_hash, rows in by_hash.items():
        identities = {
            (str(row.get("name") or "").casefold(), str(row.get("metadataDeclaringType") or ""))
            for row in rows
        }
        if len(identities) != 1:
            continue
        entries.append(sorted(rows, key=lambda row: (
            str(row.get("name") or "").casefold(),
            str(row.get("metadataDeclaringType") or ""),
            int(row.get("metadataFieldIndex") or 0),
        ))[0])
    entries.sort(key=lambda row: (int(row.get("eventHash") or 0), str(row.get("name") or "")))
    base.update({
        "status": "complete",
        "matchCount": len(entries),
        "ambiguousHashCount": sum(
            len({
                (str(row.get("name") or "").casefold(), str(row.get("metadataDeclaringType") or ""))
                for row in rows
            }) > 1
            for rows in by_hash.values()
        ),
        "entries": entries,
    })
    return base

def _runtime_cache_hit(cache: dict[str, Any], sha256: str, size: int) -> dict[str, Any] | None:
    if cache.get("schemaVersion") != RUNTIME_MODEL_CACHE_SCHEMA_VERSION:
        return None
    fingerprint = cache.get("sourceFingerprint") if isinstance(cache, dict) else None
    runtime = cache.get("runtimeModel") if isinstance(cache, dict) else None
    if not isinstance(fingerprint, dict) or not isinstance(runtime, dict):
        return None
    if fingerprint.get("sha256") != sha256 or fingerprint.get("size") != size:
        return None
    return runtime

def _metadata_enum_values(module: Any, md: Any, type_def: Any) -> dict[str, int]:
    """Read exact enum constants from field-default records when available."""

    fields = {
        index: md.string(md.fields[index].name_index)
        for index in range(type_def.field_start, type_def.field_start + type_def.field_count)
        if index < len(md.fields)
    }
    default_section = md.sections.get("fieldDefaultValues")
    data_section = md.sections.get("fieldAndParameterDefaultValueData")
    if default_section is None or data_section is None or default_section.size % 12:
        return {}
    out: dict[str, int] = {}
    for offset in range(default_section.offset, default_section.offset + default_section.size, 12):
        field_index, metadata_type_index, data_index = struct.unpack_from("<iii", md.buf, offset)
        field_name = fields.get(field_index)
        if not field_name or field_name == "value__" or data_index < 0:
            continue
        try:
            raw, _ = read_compressed_uint32(md.buf, data_section.offset + data_index)
        except (ValueError, IndexError, struct.error):
            continue
        type_name = md.type_name_by_metadata_type_index.get(metadata_type_index, "")
        if type_name in {"System.SByte", "System.Int16", "System.Int32", "System.Int64"}:
            value = (raw >> 1) ^ -(raw & 1)
        else:
            value = raw
        out[field_name] = int(value)
    return out

def build_runtime_model(metadata_path: Path | None, export_root: Path) -> dict[str, Any]:
    cache_path = RUNTIME_CACHE_PATH
    if metadata_path is None or not metadata_path.is_file():
        return {
            "status": "degraded",
            "reason": "Installed IL2CPP metadata was unavailable; runtime-system claims were not emitted.",
            "evidenceBoundary": "No current binary metadata was validated.",
            "systems": [],
            "missingTypes": [spec["type"] for spec in RUNTIME_SYSTEM_SPECS],
        }

    size = metadata_path.stat().st_size
    sha256 = file_sha256(metadata_path)
    cached = _runtime_cache_hit(load_json(cache_path, {}), sha256, size)
    if cached is not None:
        return cached

    module = _metadata_module()
    md = module.Metadata(metadata_path)
    types_by_name = {md.type_full_name(row): row for row in md.types}
    systems: list[dict[str, Any]] = []
    missing_types: list[str] = []

    for spec in RUNTIME_SYSTEM_SPECS:
        type_def = types_by_name.get(spec["type"])
        if type_def is None:
            missing_types.append(spec["type"])
            continue
        field_names, method_names = module.member_names(md, type_def)
        field_set = set(field_names)
        method_set = set(method_names)
        expected_fields = list(spec["fields"])
        expected_methods = list(spec["methods"])
        present_fields = (
            [name for name in field_names if name != "value__"]
            if spec["enumValues"]
            else [name for name in expected_fields if name in field_set]
        )
        present_methods = [name for name in expected_methods if name in method_set]
        system = {
            "type": spec["type"],
            "image": md.image_name_by_type_index.get(type_def.index, ""),
            "typeIndex": type_def.index,
            "token": f"0x{type_def.token:08x}",
            "layer": spec["layer"],
            "meaning": spec["meaning"],
            "fields": present_fields,
            "methods": present_methods,
            "missingFields": [name for name in expected_fields if name not in field_set],
            "missingMethods": [name for name in expected_methods if name not in method_set],
            "evidence": "installedIl2cppMetadata",
        }
        for key in ("serializedLayout", "runtimeExecutionStatus"):
            if spec.get(key):
                system[key] = spec[key]
        if spec["enumValues"]:
            enum_values = _metadata_enum_values(module, md, type_def)
            if enum_values:
                system["enumValues"] = enum_values
        systems.append(system)

    metadata = module.catalog_metadata_summary(md)
    runtime = {
        "status": "complete" if not missing_types else "partial",
        "reason": "" if not missing_types else "One or more selected runtime types were absent from the current metadata.",
        "metadata": {
            "displayPath": "Endfield_Data/il2cpp_data/Metadata/global-metadata.dat",
            "version": metadata.get("version"),
            "size": size,
            "sha256": sha256,
            "typeCount": metadata.get("typeCount"),
            "methodCount": metadata.get("methodCount"),
            "fieldCount": metadata.get("fieldCount"),
        },
        "evidenceBoundary": (
            "Type, field, method, and enum names are exact current-build IL2CPP metadata. "
            "Native anchors, music state groups and transitions are attached afterwards only as "
            "re-derived by type and method name on the measured GameAssembly/metadata pair "
            "(native_callsite_rederivation.overlay_runtime_model); playback call chains are pending "
            "review and publish only their ids. None of it is a live execution trace, active game "
            "state, or proof of which Wwise branch a player heard."
        ),
        "systems": systems,
        "missingTypes": missing_types,
    }
    json_dump(cache_path, {
        "schemaVersion": RUNTIME_MODEL_CACHE_SCHEMA_VERSION,
        "sourceFingerprint": {"sha256": sha256, "size": size},
        "runtimeModel": runtime,
    })
    return runtime

def _mono_audio_event_scalar(path: Any, value: Any) -> tuple[int, str] | None:
    """Return a typed uint32 Event and authored role for a scalar path."""

    scalar_path = str(path or "")
    role = ""
    if scalar_path.endswith((".soundBase.soundSpawn.value", ".soundBase.soundSpawn.hex")):
        role = "soundSpawn"
    elif scalar_path.endswith((".soundBase.soundFinish.value", ".soundBase.soundFinish.hex")):
        role = "soundFinish"
    elif scalar_path.endswith("._id"):
        candidate = scalar_path.rsplit(".", 2)[-2]
        if candidate in MONO_BEHAVIOUR_AUDIO_EVENT_FIELD_NAMES:
            role = candidate
    if not role:
        return None
    try:
        numeric = int(value, 0) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        return None
    event_hash = numeric & 0xFFFFFFFF
    if event_hash == 0:
        return None
    return event_hash, role

def _mono_play_line_sound_event_scalars(
    scalar_values: dict[str, Any],
) -> Iterable[tuple[str, int, str, dict[str, Any]]]:
    """Recover the exact two AudioIds from a 24-byte PlayLineSound payload."""

    suffix = ".type.class"
    for class_path, class_name in scalar_values.items():
        if class_name != "PlayLineSound" or not class_path.endswith(suffix):
            continue
        prefix = class_path[:-len(suffix)]
        if (
            scalar_values.get(prefix + ".type.ns") != "Beyond.Gameplay"
            or scalar_values.get(prefix + ".type.asm") != "Gameplay.Beyond"
            or scalar_values.get(prefix + ".data.layout") != "Beyond.Gameplay.PlayLineSound"
        ):
            continue
        decoded_paths = {
            "soundSpawn": prefix + ".data.soundSpawn.hex",
            "soundFinish": prefix + ".data.soundFinish.hex",
        }
        if all(path in scalar_values for path in decoded_paths.values()):
            for role, scalar_path in decoded_paths.items():
                try:
                    event_hash = int(str(scalar_values[scalar_path]), 0) & 0xFFFFFFFF
                except (TypeError, ValueError):
                    continue
                if event_hash == 0:
                    continue
                yield scalar_path, event_hash, role, {
                    "managedReferenceClass": "PlayLineSound",
                    "managedReferenceNamespace": "Beyond.Gameplay",
                    "managedReferenceAssembly": "Gameplay.Beyond",
                    "managedReferenceLayout": "Beyond.Gameplay.PlayLineSound",
                    "managedReferencePayloadLength": 24,
                    "managedReferenceDecodeStatus": "strictStructuredDecoder",
                }
            continue
        word_paths = [prefix + f".data.rawWords[{index}].hex" for index in range(6)]
        if not all(path in scalar_values for path in word_paths):
            continue
        if prefix + ".data.rawWords[6].hex" in scalar_values:
            continue
        for word_index, role in ((0, "soundSpawn"), (1, "soundFinish")):
            scalar_path = word_paths[word_index]
            try:
                event_hash = int(str(scalar_values[scalar_path]), 0) & 0xFFFFFFFF
            except (TypeError, ValueError):
                continue
            if event_hash == 0:
                continue
            yield scalar_path, event_hash, role, {
                "managedReferenceClass": "PlayLineSound",
                "managedReferenceNamespace": "Beyond.Gameplay",
                "managedReferenceAssembly": "Gameplay.Beyond",
                "managedReferenceLayout": "Beyond.Gameplay.PlayLineSound",
                "managedReferencePayloadLength": 24,
                "managedReferenceDecodeStatus": "metadataValidatedLegacyRawWordFallback",
            }

def _iter_json_leaf_scalars(value: Any, path: str = "$") -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "$animestudio":
                continue
            yield from _iter_json_leaf_scalars(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _iter_json_leaf_scalars(child, f"{path}[{index}]")
    elif isinstance(value, (str, int)) and not isinstance(value, bool):
        yield path, value

def _mono_audio_raw_json_rows(store: UnityObjectStore) -> Iterable[UnityObjectRow]:
    """Locate the bounded raw objects whose JSON contains maintained fields.

    One pass over the store's MonoBehaviour documents.  A maintained ``<field>._id``
    path is serialized as a ``"<field>": {"_id": ...}`` pair, so the literal
    searched for is the field name before ``._id``.
    """

    patterns = tuple(
        value.split("._id", 1)[0].encode("utf-8") for value in MONO_BEHAVIOUR_AUDIO_EVENT_PREFILTERS
    )
    for row, data in store.iter_documents("MonoBehaviour", "*.json"):
        if any(pattern in data for pattern in patterns):
            yield row

def collect_mono_behaviour_audio_id_contexts(
    export_root: Path,
    current_wwise_event_hashes: set[int],
) -> dict[str, Any]:
    """Recover exact serialized component AudioId fields for current Events.

    This closes a purpose gap for components, effects, state machines, and
    WaterDrone configs without claiming that their GameObjects instantiated or
    that the configured callback/state executed.
    """

    layout = ExportLayout(export_root)
    store = open_store_if_present(export_root)
    index_paths = [layout.object_index_dir(source) / "objects.jsonl.gz" for source in INSTALLED_LAYERS]
    # The cache lives in webui/data/_build, shared by every export root, so
    # the root itself is part of the key.
    source_fingerprint: list[dict[str, Any]] = [{"exportRoot": normalize_posix(export_root.resolve())}]
    source_fingerprint.extend({
        "path": normalize_posix(path.relative_to(export_root)),
        "size": path.stat().st_size,
        "mtimeNs": path.stat().st_mtime_ns,
    } for path in index_paths if path.is_file())
    source_fingerprint.extend({
        "path": normalize_posix(path.relative_to(export_root)),
        "kind": "unityObjectStore",
        "size": path.stat().st_size,
        "mtimeNs": path.stat().st_mtime_ns,
    } for path in (layout.unity_store_path,) if store is not None)
    event_hash_fingerprint = hashlib.sha256(
        "\n".join(f"{value & 0xFFFFFFFF:08x}" for value in sorted(current_wwise_event_hashes)).encode("ascii")
    ).hexdigest()
    cache_path = WEBUI_BUILD_DIR / "audio" / "semantics" / "mono_behaviour_audio_id_contexts.json"
    cached = load_json(cache_path, {})
    if (
        isinstance(cached, dict)
        and cached.get("cacheSchemaVersion") == MONO_BEHAVIOUR_AUDIO_CONTEXT_CACHE_SCHEMA_VERSION
        and cached.get("audioSemanticSchemaVersion") == AUDIO_SEMANTIC_SCHEMA_VERSION
        and cached.get("sourceFingerprint") == source_fingerprint
        and cached.get("eventHashFingerprint") == event_hash_fingerprint
        and isinstance(cached.get("result"), dict)
    ):
        result = dict(cached["result"])
        result["stats"] = {**(result.get("stats") or {}), "cacheStatus": "hit"}
        return result

    contexts: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: dict[str, set[str]] = defaultdict(set)
    source_paths: list[str] = []
    candidate_objects = 0
    accepted_occurrences = 0
    raw_candidate_files = 0
    raw_fallback_occurrences = 0
    raw_field_counts: Counter[str] = Counter()
    role_counts: Counter[str] = Counter()
    layout_counts: Counter[str] = Counter()
    event_role_counts: dict[str, Counter[str]] = defaultdict(Counter)
    occurrence_keys: set[tuple[str, str, int, str, int]] = set()
    raw_object_candidates: set[tuple[str, str, int]] = set()
    complete_index_sources = 0
    incomplete_index_sources = 0
    template_index = voice_templates.TemplateIndex(store)
    index_fields_contract: dict[str, bool] = {}
    for source_root in INSTALLED_LAYERS:
        merged_path = layout.object_index_dir(source_root) / "objects.jsonl.gz"
        try:
            published_object_index_path(export_root, source_root)
            schema_fields = load_published_schema_fields(export_root, source_root)
            rows = iter_effective_layer_objects(export_root, source_root)
            index_source_path = merged_path
            source_paths.append(normalize_posix(merged_path.relative_to(export_root)))
        except ObjectIndexUnavailable:
            continue
        for row in rows:
            template_index.add(row)
            candidate_objects += 1
            # AudioMap fields are accepted only against the complete typed schema.
            row["_audioSchemaFields"] = schema_fields.get(str(row.get("schemaId") or ""), frozenset())
            fields = [
                field for field in row.get("fields") or []
                if isinstance(field, list) and len(field) >= 3
            ]
            # New indexes carry the complete bounded field projection. Older
            # indexes only have the identity-oriented scalar projection and
            # must remain eligible for the legacy raw-JSON fallback.
            has_fields_contract = (
                isinstance(row.get("fields"), list)
                and row.get("fieldsStatus") == "decoded"
                and not bool(row.get("fieldsTruncated"))
            )
            index_fields_contract[source_root] = (
                index_fields_contract.get(source_root, True) and has_fields_contract
            )
            if fields:
                scalars = fields
            else:
                scalars = [
                    scalar for scalar in row.get("scalars") or []
                    if isinstance(scalar, list) and len(scalar) >= 3
                ]
            object_row = row.get("object") if isinstance(row.get("object"), dict) else {}
            try:
                candidate_path_id = int(object_row.get("pathId") or 0)
            except (TypeError, ValueError):
                candidate_path_id = 0
            # A row whose own field projection is complete (``fields`` decoded
            # and untruncated) already carries every serialized leaf the raw
            # JSON would yield, so re-reading its file cannot add an
            # occurrence.  Only rows that fail that per-row contract stay
            # eligible for the raw-JSON read; the source-level gate below still
            # decides whether the content prefilter is also required.
            if not has_fields_contract:
                raw_object_candidates.add((
                    source_root,
                    str(row.get("name") or ""),
                    candidate_path_id,
                ))
            scene = row.get("sceneContext") if isinstance(row.get("sceneContext"), dict) else {}
            script = row.get("script") if isinstance(row.get("script"), dict) else {}
            scalar_values = {
                str(scalar[0]): scalar[2]
                for scalar in scalars
                if isinstance(scalar[0], str)
            }
            audio_map_schema_fields = row.get("_audioSchemaFields")
            if not isinstance(audio_map_schema_fields, frozenset):
                audio_map_schema_fields = frozenset()
            for scalar_path, _scalar_type, scalar_value in scalars:
                parsed = (
                    _mono_audio_event_scalar(scalar_path, scalar_value)
                    or scene_backgrounds.audio_map_event_scalar(
                        scalar_path, scalar_value, audio_map_schema_fields,
                    )
                )
                if parsed is None:
                    continue
                event_hash, authored_role = parsed
                if event_hash not in current_wwise_event_hashes:
                    continue
                normalized_scalar_path = str(scalar_path)
                if authored_role in {"soundSpawn", "soundFinish"}:
                    normalized_scalar_path = normalized_scalar_path.rsplit(".", 1)[0]
                occurrence_key = (
                    source_root,
                    str(object_row.get("serializedFile") or ""),
                    int(object_row.get("pathId") or 0),
                    normalized_scalar_path,
                    event_hash,
                )
                if occurrence_key in occurrence_keys:
                    continue
                occurrence_keys.add(occurrence_key)
                accepted_occurrences += 1
                raw_field_counts[authored_role] += 1
                context: dict[str, Any] = {
                    "kind": "monoBehaviourAudioIdField",
                    "semanticRole": "authoredSerializedComponentAudioEvent",
                    "authoredFieldRole": authored_role,
                    "serializedFieldPath": scalar_path,
                    "signedValue": scalar_value if isinstance(scalar_value, int) else None,
                    "eventHash": event_hash,
                    "eventHex": f"0x{event_hash:08x}",
                    "sourceRoot": source_root,
                    "objectIndexSource": normalize_posix(index_source_path.relative_to(export_root)),
                    "serializedFile": object_row.get("serializedFile"),
                    "sourceAssetFile": object_row.get("source"),
                    "sourceOffset": object_row.get("sourceOffset"),
                    "pathId": object_row.get("pathId"),
                    "componentName": row.get("name"),
                    "schemaId": row.get("schemaId"),
                    "typeTreeSource": row.get("typeTreeSource"),
                    "scriptPathId": script.get("pathId"),
                    "scriptFullName": script.get("fullName"),
                    "gameObjectName": scene.get("gameObjectName"),
                    "hierarchyPath": scene.get("hierarchyPath") or [],
                    "worldPosition": scene.get("worldPosition"),
                    "worldPositionStatus": scene.get("worldPositionStatus"),
                    "confidence": "direct",
                    "playbackPlacementStatus": "authoredComponentAudioField",
                    "triggerBindingStatus": "exactSerializedAudioIdField",
                    "runtimeActivationStatus": "monoBehaviourComponentExecutionNotObserved",
                    "evidence": "exactSerializedMonoBehaviourAudioIdFieldAndCurrentWwiseEvent",
                    "triggerRequestEvidence": [
                        "exactSerializedMonoBehaviourAudioIdField",
                        "exactCurrentWwiseEventHash",
                    ],
                    "triggerRuntimeActivationStatuses": [
                        "componentInstantiationNotObserved",
                        "componentStateOrCallbackExecutionNotObserved",
                    ],
                }
                if authored_role in {"soundSpawn", "soundFinish"}:
                    prefix = str(scalar_path).rsplit(".data.soundBase.", 1)[0]
                    context["managedReferenceClass"] = scalar_values.get(prefix + ".type.class")
                    context["managedReferenceNamespace"] = scalar_values.get(prefix + ".type.ns")
                    context["managedReferenceLayout"] = scalar_values.get(prefix + ".data.layout")
                elif authored_role == "normalAudiId":
                    config_prefix = str(scalar_path).rsplit(".normalAudiId._id", 1)[0]
                    state_prefix = config_prefix.split(".audioPlayConfigs[", 1)[0]
                    controls = {
                        "stateName": scalar_values.get(state_prefix + ".stateName"),
                        "animationEventName": scalar_values.get(config_prefix + ".animationEventName"),
                        "isEvent": scalar_values.get(config_prefix + ".isEvent"),
                        "isDirectlyPlay": scalar_values.get(config_prefix + ".isDirectlyPlay"),
                        "canLoopActive": scalar_values.get(config_prefix + ".canLoopActive"),
                        "eAudioTriggerState": scalar_values.get(config_prefix + ".eAudioTriggerState"),
                        "disableAudioOnState": scalar_values.get(state_prefix + ".disableAudio"),
                    }
                    context["serializedPlaybackControls"] = {
                        key: value for key, value in controls.items() if value not in (None, "")
                    }
                context.update(managed_literals.project_mono_behaviour_audio_field(
                    scalar_path,
                    field_name=authored_role,
                    component_layout=context.get("managedReferenceLayout"),
                    component_type=script.get("fullName") or row.get("name"),
                ))
                if authored_role.startswith("audioMap"):
                    context.update({
                        "authoredFieldRole": authored_role,
                        "authoredFieldRoleEvidence": "exactSerializedAudioMapDataSchemaField",
                        "componentLayout": "Beyond.Gameplay.Audio.AudioMapData",
                        "componentLayoutStatus": "exactSerializedSchema",
                        "serializedFieldPathStatus": "exact",
                        "evidence": "exactSerializedAudioMapDataEventFieldAndCurrentWwiseEvent",
                        "triggerRequestEvidence": [
                            "exactCompleteSerializedAudioMapDataSchema",
                            "exactTypedAudioMapDataEventField",
                            "exactCurrentWwiseEventHash",
                        ],
                    })
                context["authoredFieldNameRaw"] = authored_role
                role_counts[str(context.get("authoredFieldRole") or managed_literals.MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE)] += 1
                layout_counts[str(context.get("componentLayout") or "unknown")] += 1
                event_role_counts[f"0x{event_hash:08x}"][str(context.get("authoredFieldRole") or managed_literals.MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE)] += 1
                _append_context(
                    contexts,
                    seen,
                    identifiers.event_hash_context_key(event_hash),
                    {key: value for key, value in context.items() if value not in (None, "", [])},
                )
            for scalar_path, event_hash, authored_role, managed_details in (
                _mono_play_line_sound_event_scalars(scalar_values)
            ):
                if event_hash not in current_wwise_event_hashes:
                    continue
                occurrence_key = (
                    source_root,
                    str(object_row.get("serializedFile") or ""),
                    int(object_row.get("pathId") or 0),
                    scalar_path,
                    event_hash,
                )
                if occurrence_key in occurrence_keys:
                    continue
                occurrence_keys.add(occurrence_key)
                accepted_occurrences += 1
                raw_field_counts[authored_role] += 1
                context = {
                    "kind": "monoBehaviourAudioIdField",
                    "semanticRole": "authoredSerializedComponentAudioEvent",
                    "authoredFieldRole": authored_role,
                    "serializedFieldPath": scalar_path,
                    "eventHash": event_hash,
                    "eventHex": f"0x{event_hash:08x}",
                    "sourceRoot": source_root,
                    "objectIndexSource": normalize_posix(index_source_path.relative_to(export_root)),
                    "serializedFile": object_row.get("serializedFile"),
                    "sourceAssetFile": object_row.get("source"),
                    "sourceOffset": object_row.get("sourceOffset"),
                    "pathId": object_row.get("pathId"),
                    "componentName": row.get("name"),
                    "schemaId": row.get("schemaId"),
                    "typeTreeSource": row.get("typeTreeSource"),
                    "scriptPathId": script.get("pathId"),
                    "scriptFullName": script.get("fullName"),
                    "gameObjectName": scene.get("gameObjectName"),
                    "hierarchyPath": scene.get("hierarchyPath") or [],
                    "worldPosition": scene.get("worldPosition"),
                    "worldPositionStatus": scene.get("worldPositionStatus"),
                    "confidence": "direct",
                    "playbackPlacementStatus": "authoredComponentAudioField",
                    "triggerBindingStatus": "exactSerializedAudioIdField",
                    "runtimeActivationStatus": "monoBehaviourComponentExecutionNotObserved",
                    "evidence": "exactSerializedPlayLineSoundPayloadAndCurrentWwiseEvent",
                    "triggerRequestEvidence": [
                        "exactSerializedManagedReferenceType",
                        "exactPlayLineSound24ByteFieldLayout",
                        "exactCurrentWwiseEventHash",
                    ],
                    "triggerRuntimeActivationStatuses": [
                        "componentInstantiationNotObserved",
                        "managedReferenceExecutionNotObserved",
                    ],
                    **managed_details,
                }
                context.update(managed_literals.project_mono_behaviour_audio_field(
                    scalar_path,
                    field_name=authored_role,
                    component_layout=managed_details.get("managedReferenceLayout"),
                    component_type=script.get("fullName") or row.get("name"),
                ))
                context["authoredFieldNameRaw"] = authored_role
                role_counts[str(context.get("authoredFieldRole") or managed_literals.MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE)] += 1
                layout_counts[str(context.get("componentLayout") or "unknown")] += 1
                event_role_counts[f"0x{event_hash:08x}"][str(context.get("authoredFieldRole") or managed_literals.MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE)] += 1
                _append_context(
                    contexts,
                    seen,
                    identifiers.event_hash_context_key(event_hash),
                    {key: value for key, value in context.items() if value not in (None, "", [])},
                )
    # A complete merged index contains the same scalar evidence without the
    # expensive raw-directory content scan.  Raw JSON remains an explicit
    # fallback for old exports or indexes whose scalar set was truncated.
    for source_root in INSTALLED_LAYERS:
        try:
            summary_path = layout.object_index_dir(source_root) / "summary.json"
            summary = load_json(summary_path, {})
            counts = summary.get("counts") if isinstance(summary, dict) else {}
            if (
                summary.get("complete") is True
                and index_fields_contract.get(source_root, False)
                and not int(counts.get("objectsWithTruncatedScalars") or 0)
                and not int(counts.get("objectsWithTruncatedFields") or 0)
            ):
                complete_index_sources += 1
            else:
                incomplete_index_sources += 1
        except (OSError, TypeError, ValueError):
            incomplete_index_sources += 1

    raw_rows: dict[str, UnityObjectRow] = {}
    raw_fallback_reason = "not-needed-complete-object-index"
    for source_root, object_name, candidate_path_id in raw_object_candidates:
        if not object_name or store is None:
            continue
        raw_row = store.row(
            "MonoBehaviour", f"{object_name}_p{candidate_path_id & ((1 << 64) - 1):016X}.json"
        )
        if raw_row is not None:
            raw_rows[raw_row.name] = raw_row
    if incomplete_index_sources or not complete_index_sources:
        if store is not None:
            raw_rows.update((row.name, row) for row in _mono_audio_raw_json_rows(store))
        raw_fallback_reason = (
            "published object index missing/incomplete; retained legacy JSON prefilter"
        )
    for raw_name in sorted(raw_rows, key=lambda name: (name.lower(), name)):
        raw_row = raw_rows[raw_name]
        raw_candidate_files += 1
        payload = store.read_json(raw_row.type, raw_row.name, {}) if store is not None else {}
        if not isinstance(payload, dict):
            continue
        metadata = payload.get("$animestudio")
        metadata = metadata if isinstance(metadata, dict) else {}
        # sourceRoot keeps its published value: the Unity type folder name.
        source_root = raw_row.type
        serialized_file = str(metadata.get("sourceFile") or "")
        try:
            path_id = int(metadata.get("pathId") or 0)
        except (TypeError, ValueError):
            path_id = 0
        for scalar_path, scalar_value in _iter_json_leaf_scalars(payload):
            parsed = _mono_audio_event_scalar(scalar_path, scalar_value)
            if parsed is None:
                continue
            event_hash, authored_role = parsed
            if event_hash not in current_wwise_event_hashes:
                continue
            normalized_scalar_path = str(scalar_path)
            if authored_role in {"soundSpawn", "soundFinish"}:
                normalized_scalar_path = normalized_scalar_path.rsplit(".", 1)[0]
            occurrence_key = (
                source_root, serialized_file, path_id, normalized_scalar_path, event_hash,
            )
            if occurrence_key in occurrence_keys:
                continue
            occurrence_keys.add(occurrence_key)
            accepted_occurrences += 1
            raw_fallback_occurrences += 1
            raw_field_counts[authored_role] += 1
            context = {
                "kind": "monoBehaviourAudioIdField",
                "semanticRole": "authoredSerializedComponentAudioEvent",
                "authoredFieldRole": authored_role,
                "serializedFieldPath": scalar_path,
                "signedValue": scalar_value if isinstance(scalar_value, int) else None,
                "eventHash": event_hash,
                "eventHex": f"0x{event_hash:08x}",
                "sourceRoot": source_root,
                "rawJsonSource": raw_row.ref,
                "serializedFile": serialized_file,
                "sourceOriginalPath": metadata.get("sourceOriginalPath"),
                "sourceOffset": metadata.get("sourceOffset"),
                "pathId": path_id,
                "componentName": metadata.get("name"),
                "typeTreeSource": metadata.get("typeTreeSource"),
                "rawDataSha256": metadata.get("rawDataSha256"),
                "confidence": "direct",
                "playbackPlacementStatus": "authoredComponentAudioField",
                "triggerBindingStatus": "exactSerializedAudioIdField",
                "runtimeActivationStatus": "monoBehaviourComponentExecutionNotObserved",
                "evidence": "exactSerializedMonoBehaviourAudioIdFieldAndCurrentWwiseEvent",
                "triggerRequestEvidence": [
                    "exactSerializedMonoBehaviourAudioIdField",
                    "exactCurrentWwiseEventHash",
                ],
                "triggerRuntimeActivationStatuses": [
                    "componentInstantiationNotObserved",
                    "componentStateOrCallbackExecutionNotObserved",
                ],
            }
            context.update(managed_literals.project_mono_behaviour_audio_field(
                scalar_path,
                field_name=authored_role,
                component_type=metadata.get("scriptFullName") or metadata.get("name"),
            ))
            context["authoredFieldNameRaw"] = authored_role
            role_counts[str(context.get("authoredFieldRole") or managed_literals.MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE)] += 1
            layout_counts[str(context.get("componentLayout") or "unknown")] += 1
            event_role_counts[f"0x{event_hash:08x}"][str(context.get("authoredFieldRole") or managed_literals.MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE)] += 1
            _append_context(
                contexts,
                seen,
                identifiers.event_hash_context_key(event_hash),
                {key: value for key, value in context.items() if value not in (None, "", [])},
            )
    boundary = (
        "Exact serialized MonoBehaviour AudioId field paths joined to current Wwise Event "
        "hashes prove authored component/config playback placement. SceneContext, when present, "
        "proves the serialized GameObject and transform hierarchy only. Component instantiation, "
        "state/callback execution, Event posting, Wwise acceptance, selected media, and audibility "
        "were not observed. The one raw-word exception is an exact typed PlayLineSound "
        "managed-reference payload whose six-field/24-byte layout is fixed by current IL2CPP "
        "metadata and complete payload consumption. AudioMapData trigger, level lifecycle, and "
        "outdoor room-tone values are accepted only with the complete exact serialized schema. "
        "RTPC fields, generic integers, PathIDs, "
        "untyped raw words, AudioVoTone selection rows, and ResponsiveDialog membership are excluded."
    )
    result = {
        "voiceTemplates": template_index.finish() if len(source_paths) == len(INSTALLED_LAYERS) else {},
        "eventContexts": dict(contexts),
        "stats": {
            "status": "complete" if source_paths else "unavailable",
            "objectIndexSources": source_paths,
            "prefilteredObjectRows": candidate_objects,
            "prefilteredRawJsonFiles": raw_candidate_files,
            "eventContextOccurrences": accepted_occurrences,
            "rawJsonFallbackOccurrences": raw_fallback_occurrences,
            "distinctEventHashes": len(contexts),
            "fieldRoleCounts": dict(sorted(role_counts.items())),
            "rawFieldNameCounts": dict(sorted(raw_field_counts.items())),
            "componentLayoutCounts": dict(sorted(layout_counts.items())),
            "eventFieldRoleCounts": {
                event_hex: dict(sorted(counts.items()))
                for event_hex, counts in sorted(event_role_counts.items())
            },
            "runtimeExecutionObserved": 0,
            "cacheStatus": "refreshed",
            "rawJsonFallbackReason": raw_fallback_reason,
            "evidenceBoundary": boundary,
        },
        "evidenceBoundary": boundary,
    }
    json_dump(cache_path, {
        "cacheSchemaVersion": MONO_BEHAVIOUR_AUDIO_CONTEXT_CACHE_SCHEMA_VERSION,
        "audioSemanticSchemaVersion": AUDIO_SEMANTIC_SCHEMA_VERSION,
        "sourceFingerprint": source_fingerprint,
        "eventHashFingerprint": event_hash_fingerprint,
        "result": result,
    })
    return result






