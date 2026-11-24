"""Managed audio literals and their native consumers re-derived by name."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
from typing import Any

from scripts.webui.audio.semantics import context_utils, identifiers, native_evidence
from scripts.webui.audio.semantics import native_callsite_rederivation


MONO_BEHAVIOUR_AUDIO_FIELD_ROLE_MAP = {
    "soundSpawn": "componentSoundSpawn",
    "_spawnAudioEvent": "componentSoundSpawn",
    "_onHitAudioEvent": "componentHitCallback",
    "_onStartMoveAudioEvent": "componentStartMoveCallback",
    "_onRotationGroundOneShotAudioEvent": "componentRotationGroundOneShotCallback",
    "_onEnableLoopAudioEvent": "componentEnableLoopCallback",
    "soundFinish": "componentFinish",
    "_finishAudioEvent": "componentFinish",
    "normalAudiId": "componentAnimationStateAudioConfig",
    "soundEvent": "componentParticleSoundEvent",
    "aimableSoundEvent": "componentWaterDroneAimableSound",
    "notAimableSoundEvent": "componentWaterDroneNotAimableSound",
    "capacityCountLowEvent": "componentWaterDroneCapacityLowSound",
    "enterSoundName": "componentWaterDroneEnterSound",
    "exitSoundName": "componentWaterDroneExitSound",
    "shootIsHitSoundName": "componentWaterDroneShootHitSound",
    "shootNotHitSoundName": "componentWaterDroneShootMissSound",
    "endShootSoundName": "componentWaterDroneShootEndSound",
    "startHitEvent": "componentWaterStartHitSound",
    "enterWaterSfx": "componentWaterInteractEnterSound",
    "exitWaterSfx": "componentWaterInteractExitSound",
    "splashSfx": "componentWaterInteractSplashSound",
    # Audio-key fields are retained as generic serialized evidence.  The
    # spelling identifies a key-shaped field, not a playback role.
    "audioKey": "componentSerializedAudioField",
    "_audioKey": "componentSerializedAudioField",
}
MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE = "componentSerializedAudioField"

# These are complete serialized paths observed in the current object-index
# projection.  Matching the whole path is intentional: a basename, an
# extra wrapper, a reordered container, or a wrong terminal cannot promote a
# field to a semantic role.  ``hex`` and ``value`` are the two scalar leaves
# accepted by the managed-reference decoder; component PPtrs end in ``_id``.
_MONO_AUDIO_MANAGED_SOUND_RE = re.compile(
    r"^\$\.references\.RefIds\[[0-9]+\]\.data\.soundBase\.(soundSpawn|soundFinish)\.(hex|value)$"
)
_MONO_AUDIO_PLAY_LINE_RE = re.compile(
    r"^\$\.references\.RefIds\[[0-9]+\]\.data\.(soundSpawn|soundFinish)\.(hex|value)$"
)
_MONO_AUDIO_PLAY_LINE_RAW_WORD_RE = re.compile(
    r"^\$\.references\.RefIds\[[0-9]+\]\.data\.rawWords\[(0|1)\]\.hex$"
)
_MONO_AUDIO_DIRECT_RE = re.compile(
    r"^\$(\._spawnAudioEvent|\._finishAudioEvent|\._onHitAudioEvent|"
    r"\._onStartMoveAudioEvent|\._onRotationGroundOneShotAudioEvent|"
    r"\._onEnableLoopAudioEvent|\.audioKey|\._audioKey|\.enterWaterSfx|"
    r"\.exitWaterSfx|\.splashSfx)\._id$"
)
_MONO_AUDIO_STATE_RE = re.compile(
    r"^\$\.stateList\[[0-9]+\]\.audioPlayConfigs\[[0-9]+\]\.normalAudiId\._id$"
)
_MONO_AUDIO_PARTICLE_RE = re.compile(
    r"^\$\._entries\[[0-9]+\]\.soundEvent\._id$"
)
_MONO_AUDIO_WATER_UI_RE = re.compile(
    r"^\$\.waterDroneUIAudioData\.(aimableSoundEvent|notAimableSoundEvent|"
    r"capacityCountLowEvent)\._id$"
)
_MONO_AUDIO_WATER_SOURCE_RE = re.compile(
    r"^\$.waterDroneSourceDataDict\._valueData\[[0-9]+\]\.(enterSoundName|"
    r"exitSoundName)\._id$"
)
_MONO_AUDIO_WATER_TYPE_RE = re.compile(
    r"^\$.waterTypeDataDict\._valueData\[[0-9]+\]\.(shootIsHitSoundName|"
    r"shootNotHitSoundName|endShootSoundName|startHitEvent)\._id$"
)

# The SFX media projection consumes this same domain-owned mapping.  The raw
# names keep compatibility with older trigger-context rows; mapped role names
# are derived from the one role map above rather than maintained separately.
_MONO_BEHAVIOUR_AUDIO_SFX_RAW_FIELDS = frozenset({
    "soundSpawn", "_spawnAudioEvent", "_onHitAudioEvent", "startHitEvent",
    "normalAudiId", "soundFinish", "_onEnableLoopAudioEvent", "soundEvent",
    "_onRotationGroundOneShotAudioEvent", "_finishAudioEvent",
    "_onStartMoveAudioEvent", "notAimableSoundEvent", "aimableSoundEvent",
    "capacityCountLowEvent",
})
MONO_BEHAVIOUR_AUDIO_SFX_AUTHORED_ROLES = frozenset(
    MONO_BEHAVIOUR_AUDIO_FIELD_ROLE_MAP[field]
    for field in _MONO_BEHAVIOUR_AUDIO_SFX_RAW_FIELDS
    if field in MONO_BEHAVIOUR_AUDIO_FIELD_ROLE_MAP
)


def is_mono_behaviour_audio_sfx_role(
    role: Any,
    *,
    raw_field: Any = None,
    serialized_field_path: Any = None,
    serialized_field_path_status: Any = None,
) -> bool:
    """Return whether a serialized field is in the maintained SFX gate.

    Mapped roles require the same exact path projection used by the collector.
    Raw field names are accepted only for genuinely old trigger rows with no
    path evidence; once a current path is present it must independently map
    to the same role.  This prevents a generic/unsupported projection from
    being promoted through its retained raw spelling.
    """

    role_text = str(role or "").strip()
    raw_text = str(raw_field or "").strip()
    path_text = serialized_field_path if isinstance(serialized_field_path, str) else ""
    path_status = str(serialized_field_path_status or "").strip()
    if path_status and path_status != "exact":
        return False
    if path_text:
        projected = project_mono_behaviour_audio_field(
            path_text,
            field_name=raw_text or None,
        )
        return (
            role_text in MONO_BEHAVIOUR_AUDIO_SFX_AUTHORED_ROLES
            and projected.get("authoredFieldRole") == role_text
            and projected.get("authoredFieldRoleEvidence") == "exactSerializedAudioFieldNameMapping"
        ) or (
            role_text in _MONO_BEHAVIOUR_AUDIO_SFX_RAW_FIELDS
            and projected.get("authoredFieldRole") in MONO_BEHAVIOUR_AUDIO_SFX_AUTHORED_ROLES
            and MONO_BEHAVIOUR_AUDIO_FIELD_ROLE_MAP.get(role_text) == projected.get("authoredFieldRole")
        )
    # Bounded compatibility for pre-projection trigger rows.  Do not use a
    # second raw-field argument to rescue a current generic/unsupported row.
    return role_text in _MONO_BEHAVIOUR_AUDIO_SFX_RAW_FIELDS


def project_mono_behaviour_audio_field(
    serialized_field_path: Any,
    *,
    field_name: Any = None,
    component_layout: Any = None,
    component_type: Any = None,
) -> dict[str, Any]:
    """Project one exact serialized AudioId field into an authored role.

    The returned role is static authored evidence only.  No component class,
    GameObject, position, or field spelling is treated as proof of callback
    execution or an Event post.  Invalid paths stay visible as generic fields
    with a bounded diagnostic rather than being assigned a specific role.
    """

    raw_path = serialized_field_path if isinstance(serialized_field_path, str) else ""
    raw_path = raw_path.strip()
    path_status = "exact" if raw_path.startswith("$") and "\n" not in raw_path and "\r" not in raw_path else "malformed"
    raw_field = str(field_name).strip() if field_name not in (None, "") else ""
    if not raw_field:
        field_match = re.fullmatch(
            r"^\$.*\.([A-Za-z_][A-Za-z0-9_]*)\.(?:_id|hex|value)$",
            raw_path,
        )
        if field_match:
            raw_field = field_match.group(1)
    canonical_field = ""
    layout_from_path = ""
    if match := _MONO_AUDIO_MANAGED_SOUND_RE.fullmatch(raw_path):
        canonical_field = match.group(1)
        layout_from_path = "serializedManagedReferenceSoundBase"
    elif match := _MONO_AUDIO_PLAY_LINE_RE.fullmatch(raw_path):
        canonical_field = match.group(1)
        layout_from_path = "serializedManagedReferencePlayLineSound"
    elif match := _MONO_AUDIO_PLAY_LINE_RAW_WORD_RE.fullmatch(raw_path):
        canonical_field = "soundSpawn" if match.group(1) == "0" else "soundFinish"
        layout_from_path = "serializedManagedReferencePlayLineSound"
    elif match := _MONO_AUDIO_DIRECT_RE.fullmatch(raw_path):
        canonical_field = match.group(1)[1:]
        layout_from_path = "serializedMonoBehaviourAudioIdField"
    elif _MONO_AUDIO_STATE_RE.fullmatch(raw_path):
        canonical_field = "normalAudiId"
        layout_from_path = "serializedAnimationStateAudioConfig"
    elif _MONO_AUDIO_PARTICLE_RE.fullmatch(raw_path):
        canonical_field = "soundEvent"
        layout_from_path = "serializedParticleSoundEntry"
    elif match := _MONO_AUDIO_WATER_UI_RE.fullmatch(raw_path):
        canonical_field = match.group(1)
        layout_from_path = "serializedWaterDroneAudioData"
    elif match := _MONO_AUDIO_WATER_SOURCE_RE.fullmatch(raw_path):
        canonical_field = match.group(1)
        layout_from_path = "serializedWaterDroneSourceData"
    elif match := _MONO_AUDIO_WATER_TYPE_RE.fullmatch(raw_path):
        canonical_field = match.group(1)
        layout_from_path = "serializedWaterTypeData"
    if not raw_field and canonical_field:
        raw_field = canonical_field
    path_shape_is_exact = bool(
        path_status == "exact"
        and canonical_field
        and (not raw_field or raw_field == canonical_field)
    )
    role_is_exact = path_shape_is_exact and canonical_field not in {"audioKey", "_audioKey"}
    role = (
        MONO_BEHAVIOUR_AUDIO_FIELD_ROLE_MAP.get(canonical_field, MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE)
        if role_is_exact
        else MONO_BEHAVIOUR_AUDIO_GENERIC_ROLE
    )
    layout = str(component_layout).strip() if component_layout not in (None, "") else ""
    layout_status = "exact" if layout else "generic"
    if not layout:
        if layout_from_path:
            layout = layout_from_path
        elif raw_field in {"audioKey", "_audioKey"}:
            layout = "serializedAudioKeyField"
        else:
            layout = "serializedMonoBehaviourAudioIdField"
    result: dict[str, Any] = {
        "componentLayout": layout,
        "componentLayoutStatus": layout_status,
        "authoredFieldRole": role,
        "authoredFieldRoleEvidence": (
            "exactSerializedAudioFieldNameMapping"
            if role_is_exact
            else "genericSerializedAudioField"
        ),
        "serializedFieldPath": raw_path,
        "serializedFieldPathRaw": raw_path,
        "serializedFieldPathStatus": path_status,
        "serializedFieldName": raw_field,
    }
    if component_type not in (None, ""):
        result["componentType"] = str(component_type).strip()
    if raw_field in {"audioKey", "_audioKey"}:
        result["serializedFieldRoleHint"] = "componentAudioKey"
    if path_status != "exact":
        result["serializedFieldDiagnostic"] = "serializedAudioFieldPathMalformed"
    elif not path_shape_is_exact:
        result["serializedFieldDiagnostic"] = "serializedAudioFieldPathUnsupportedShape"
    return result


def callsite_catalogs(
    native_context: native_evidence.NativeAudioEvidence,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """The managed-literal and custom-state callsite rows to publish.

    The reviewed rows live by type and method name in ``audio_native.json``;
    see ``native_callsite_rederivation.current_catalogs``: the rows re-derived
    by name on the measured build, and nothing otherwise.
    """
    catalogs = native_callsite_rederivation.current_catalogs(native_context)
    return catalogs["managed"], catalogs["customState"]


def collect_contexts(
    metadata_path: Path | None,
    *,
    native_context: native_evidence.NativeAudioEvidence,
    current_wwise_event_hashes: set[int] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    names = [
        name for name in identifiers.collect_metadata_audio_literals(metadata_path)
        if not identifiers.is_rtpc_parameter_name(name)
    ]
    contexts: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: dict[str, set[str]] = defaultdict(set)
    metadata_fingerprint = native_context.metadata_sha256
    gameassembly_fingerprint = native_context.gameassembly_sha256
    callsite_contexts, custom_state_contexts = callsite_catalogs(native_context)
    for name in names:
        event_hash = identifiers.audio_hash_generator_compute(name)
        if (
            current_wwise_event_hashes is not None
            and event_hash not in current_wwise_event_hashes
        ):
            continue
        callsite = callsite_contexts.get(name.lower())
        context = {
            "kind": "binaryManagedLiteralCallsite" if callsite else "binaryManagedLiteral",
            "literal": name,
            "eventHash": event_hash,
            "eventHashHex": f"0x{event_hash:08x}",
            "source": "Endfield_Data/il2cpp_data/Metadata/global-metadata.dat:stringLiteral",
            "evidence": (
                "exactManagedStringLiteralCurrentWwiseEventHashAndNativePlaybackCallsite"
                if callsite else "exactManagedStringLiteralAndCurrentWwiseEventHash"
            ),
            "playbackPlacementStatus": (
                "exactManagedNativePlaybackCallsite"
                if callsite else "identityOnlyManagedStringLiteral"
            ),
            "runtimeConsumerStatus": (
                "exactCurrentBuildNativeConsumer"
                if callsite else "consumerCallsiteUnresolved"
            ),
        }
        if callsite:
            context.update(callsite)
            context.update({
                "metadataSha256": metadata_fingerprint,
                "gameAssemblySha256": gameassembly_fingerprint,
                "runtimeExecutionStatus": "runtimeBranchExecutionUnobserved",
            })
        context_utils.append_context(contexts, seen, name, context)
    if custom_state_contexts:
        for event_name, callsite in custom_state_contexts.items():
            event_hash = identifiers.audio_hash_generator_compute(event_name)
            if (
                current_wwise_event_hashes is not None
                and event_hash not in current_wwise_event_hashes
            ):
                continue
            context = {
                "kind": "nativeCustomStateCallsite",
                "literal": callsite["customStateName"],
                "eventName": event_name,
                "eventHash": event_hash,
                "eventHashHex": f"0x{event_hash:08x}",
                "source": "GameAssembly.dll:.rdata metadata-usage string literal",
                "evidence": (
                    "exactCurrentBuildSwitchAudioCustomStateCallsiteAnd"
                    "AuthoredInteractiveCustomStateEvent"
                ),
                "playbackPlacementStatus": "exactManagedNativePlaybackCallsite",
                "runtimeConsumerStatus": "exactCurrentBuildNativeConsumer",
                "metadataSha256": native_context.metadata_sha256,
                "gameAssemblySha256": native_context.gameassembly_sha256,
                "runtimeExecutionStatus": "runtimeBranchExecutionUnobserved",
                **callsite,
            }
            context_utils.append_context(contexts, seen, event_name, context)
    return dict(contexts), names
