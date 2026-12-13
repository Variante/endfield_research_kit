"""Responsive-dialog, AIBark, and voice-tone recovery.

This module owns table overlay parsing and exact authored response membership.
It receives validated native evidence explicitly; table rows remain available
when native binaries are missing, while build-locked dispatch claims fail closed.
"""

from __future__ import annotations
from scripts.source_paths import ExportLayout

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from scripts.webui.audio.semantics.context_utils import append_context as _append_context
from scripts.webui.audio.semantics.context_utils import load_json as _load_json
from scripts.webui.audio.semantics.context_utils import normalize_posix as _normalize_posix
from scripts.webui.audio.semantics import native_callsite_rederivation
from scripts.webui.audio.semantics.native_evidence import NativeAudioEvidence

def collect_ai_bark_trigger_rows(
    export_root: Path,
    *,
    native_context: NativeAudioEvidence,
) -> dict[str, list[dict[str, Any]]]:
    """Index exact AIBark rows by the response trigger key they dispatch."""
    routes = native_callsite_rederivation.current_routes(native_context)
    ai_bark_route = routes["aiBark"]

    merged: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for source_layer in ("game",):
        path = ExportLayout(export_root).game / "Table" / "AIBark.json"
        payload = _load_json(path, {}) if path.is_file() else {}
        source = _normalize_posix(path.relative_to(export_root))
        for bark_id, group in (payload.items() if isinstance(payload, dict) else []):
            rows = group.get("array") if isinstance(group, dict) else None
            for row_index, raw_row in enumerate(rows or []):
                if not isinstance(raw_row, dict):
                    continue
                for raw_trigger_key in raw_row.get("triggerKey") or []:
                    trigger_key = str(raw_trigger_key or "").strip()
                    if not trigger_key:
                        continue
                    value = {
                        "barkId": str(raw_row.get("barkId") or bark_id),
                        "barkType": raw_row.get("type"),
                        "barkVoTypes": raw_row.get("voType") or [],
                        "speakerType": raw_row.get("speakerType"),
                        "triggerKey": trigger_key,
                        "triggerOdd": raw_row.get("triggerOdd"),
                        "barkOdds": raw_row.get("barkOdd") or [],
                        "delay": raw_row.get("delay"),
                        "isShuffle": raw_row.get("isShuffle"),
                        "isEnabled": raw_row.get("isEnabled"),
                        "rowIndex": row_index,
                        "sources": [source],
                        "evidence": "exactAIBarkRowTriggerKey",
                        "runtimeRoute": (
                            "BarkSystem.Bark -> GameAction.PostAIBarkEvent -> "
                            "AIBarkManager.PostAIBarkEvent -> _DoPostAIBarkVoiceEvent -> "
                            "VoiceManager.PostAIBarkVoiceEvent -> VoiceBarkProcessor.AIBark"
                        ),
                        "runtimeActivationStatus": (
                            "aiBarkTypeToBarkIdDictionarySelectionAndLiveExecutionUnobserved"
                            if ai_bark_route
                            else "nativeAudioEvidenceUnavailable"
                        ),
                        **(ai_bark_route or {}),
                    }
                    identity = json.dumps(
                        {key: value[key] for key in (
                            "barkId", "barkType", "barkVoTypes", "speakerType",
                            "triggerKey", "triggerOdd", "barkOdds", "delay",
                            "isShuffle", "isEnabled", "rowIndex",
                        )},
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    previous = merged[trigger_key.casefold()].get(identity)
                    if previous is None:
                        merged[trigger_key.casefold()][identity] = value
                    elif source not in previous["sources"]:
                        previous["sources"].append(source)
    return {
        trigger_key: sorted(
            rows.values(),
            key=lambda row: (str(row.get("barkId") or ""), int(row.get("rowIndex") or 0)),
        )
        for trigger_key, rows in merged.items()
    }


def signed_ids(values):
    return isinstance(values, list) and all(type(i) is int and -(1 << 31) <= i < (1 << 31) for i in values)


def _sequences(payload):
    """Preserve table partitions, combining only identical complete recipes."""
    result = defaultdict(dict)
    for group, data in payload.items() if isinstance(payload, dict) else ():
        rows = data.get("sequence") if isinstance(data, dict) else None
        for key, row in rows.items() if isinstance(rows, dict) else ():
            if not isinstance(row, dict):
                continue
            lines, cast, cd = row.get("sequence"), row.get("involvedSpeakers"), row.get("cdTime")
            if (not signed_ids(lines) or not lines or not isinstance(cast, list)
                    or not all(isinstance(s, str) and s for s in cast) or type(cd) not in (float, int)):
                continue
            identity = (tuple(lines), tuple(cast), cd)
            result[key].setdefault(identity, {
                "sequence": lines, "involvedSpeakers": cast, "cdTime": cd, "groups": [],
            })["groups"].append(group)
    return {key: list(variants.values()) for key, variants in result.items()}


class ResponseIndex:
    """Read each authored response array once, retaining order and repeated slots."""

    def __init__(self, export_root: Path):
        table = ExportLayout(export_root).game / "Table"
        path = table / "ResponsiveDialog.json"
        self.source = _normalize_posix(path.relative_to(export_root.resolve()))
        self.tones = _load_json(table / "AudioVoTone.json", {})
        definitions = _load_json(table / "AudioDialog.json", {})
        self.definitions = definitions if isinstance(definitions, dict) else {}
        self.sequences = _sequences(_load_json(table / "AudioSequenceDialog.json", {}))
        self._barks = None
        self._root = export_root
        self.rows = []
        payload = _load_json(path, {})
        for sentence, group in payload.items() if isinstance(payload, dict) else ():
            speakers = group.get("speakers") if isinstance(group, dict) else None
            for speaker, data in speakers.items() if isinstance(speakers, dict) else ():
                triggers = data.get("triggers") if isinstance(data, dict) else None
                for key, row in triggers.items() if isinstance(triggers, dict) else ():
                    if isinstance(row, dict) and isinstance(row.get("response"), list):
                        self.rows.append((sentence, speaker, key, row))


    def sequence_for(self, sentence, speaker, key):
        # Exact table membership only. Never reinterpret a direct dialog ID.
        if sentence == "32" and speaker == "any" and str(key) not in self.definitions:
            return self.sequences.get(str(key))
        return None

    def bark_rows(self, native_context):
        # Share only within one active build. Standalone calls always re-prove.
        if native_context.catalog_operation is None:
            return collect_ai_bark_trigger_rows(self._root, native_context=native_context)
        native_context.catalog_operation.read(native_context)
        if self._barks is None or self._barks[0] is not native_context:
            self._barks = (native_context, collect_ai_bark_trigger_rows(self._root, native_context=native_context))
        return self._barks[1]


def build_ai_bark_catalog(
    export_root: Path,
    audio_index: dict[str, Any],
    media: list[dict[str, Any]],
    *,
    native_context: NativeAudioEvidence,
    responses_index: ResponseIndex | None = None,
) -> dict[str, Any]:
    """Summarize AIBark-authored response coverage, including absent media IDs."""
    routes = native_callsite_rederivation.current_routes(native_context)
    ai_bark_route = routes["aiBark"]

    responses_index = responses_index or ResponseIndex(export_root)
    bark_rows_by_trigger = responses_index.bark_rows(native_context)
    bark_ids = {
        str(row.get("barkId") or "")
        for rows in bark_rows_by_trigger.values()
        for row in rows
        if str(row.get("barkId") or "")
    }
    response_occurrences: dict[
        tuple[str, str, str, int, int], dict[str, Any]
    ] = {}
    source_response_occurrences = 0
    sequence_ids = set()
    sequence_slots = 0
    source = responses_index.source
    for sentence_type, speaker_id, trigger_key, trigger_row in responses_index.rows:
        trigger_folded = str(trigger_key).casefold()
        if trigger_folded not in bark_rows_by_trigger:
            continue
        responses = trigger_row.get("response") or []
        for response_index, raw_voice_id in enumerate(responses):
            if type(raw_voice_id) is not int:
                continue
            source_response_occurrences += 1
            if responses_index.sequence_for(sentence_type, speaker_id, raw_voice_id):
                sequence_ids.add(raw_voice_id)
                sequence_slots += 1
                continue
            voice_id = raw_voice_id & 0xFFFFFFFF
            identity = (
                str(sentence_type), str(speaker_id), str(trigger_key),
                response_index, voice_id,
            )
            row = response_occurrences.setdefault(identity, {
                "voiceId": voice_id,
                "signedVoiceId": (
                    voice_id if voice_id < (1 << 31) else voice_id - (1 << 32)
                ),
                "sentenceType": str(sentence_type),
                "speakerId": str(speaker_id),
                "triggerKey": str(trigger_key),
                "responseIndex": response_index,
                "barkIds": sorted({
                    str(bark.get("barkId") or "")
                    for bark in bark_rows_by_trigger[trigger_folded]
                    if str(bark.get("barkId") or "")
                }),
                "sources": [],
            })
            if source not in row["sources"]:
                row["sources"].append(source)

    occurrences_by_voice_id: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in response_occurrences.values():
        occurrences_by_voice_id[int(row["voiceId"])].append(row)

    direct_media_ids = {
        int(row.get("audioDialogKey")) & 0xFFFFFFFF
        for row in media
        if isinstance(row, dict) and isinstance(row.get("audioDialogKey"), int)
    }
    story_bound_ids = {
        int(row.get("audioDialogKey")) & 0xFFFFFFFF
        for row in media
        if isinstance(row, dict)
        and isinstance(row.get("audioDialogKey"), int)
        and int(row.get("storyLineBindingCount") or 0) > 0
    }
    event_aliases = {
        int(row.get("eventHash")) & 0xFFFFFFFF: str(row.get("name") or "")
        for row in audio_index.get("audioDialogWwiseEventAliases") or []
        if isinstance(row, dict) and isinstance(row.get("eventHash"), int)
    }
    response_ids = set(occurrences_by_voice_id)
    playable_ids = response_ids & (direct_media_ids | set(event_aliases))
    event_only_ids = sorted(response_ids & set(event_aliases) - direct_media_ids)
    unresolved_ids = sorted(response_ids - playable_ids)

    unresolved_rows = []
    for voice_id in unresolved_ids:
        occurrences = occurrences_by_voice_id[voice_id]
        unresolved_rows.append({
            "voiceId": voice_id,
            "signedVoiceId": (
                voice_id if voice_id < (1 << 31) else voice_id - (1 << 32)
            ),
            "sentenceTypes": sorted({row["sentenceType"] for row in occurrences}),
            "speakerIds": sorted({row["speakerId"] for row in occurrences}),
            "triggerKeys": sorted({row["triggerKey"] for row in occurrences}),
            "barkIds": sorted({
                bark_id for row in occurrences for bark_id in row["barkIds"]
            }),
            "sources": sorted({
                source for row in occurrences for source in row["sources"]
            }),
            "status": "authoredAIBarkResponseWithoutCurrentPlaybackObject",
            "evidence": (
                "exactResponsiveDialogResponseVoiceIdMissingFromCurrentAudioDialogMedia"
                "AndWwiseEventAliases"
            ),
        })

    return {
        "schemaVersion": 2,
        "sequenceIds": sorted(sequence_ids),
        "counts": {
            "authoredBarkIds": len(bark_ids),
            "authoredRequestRows": sum(len(rows) for rows in bark_rows_by_trigger.values()),
            "triggerKeys": len(bark_rows_by_trigger),
            "responsiveSourceOccurrences": source_response_occurrences,
            "responsiveUniqueOccurrences": len(response_occurrences) + sequence_slots,
            "sequenceSlots": sequence_slots,
            "uniqueSequenceIds": len(sequence_ids),
            "uniqueResponseVoiceIds": len(response_ids),
            "directDecodedMediaVoiceIds": len(response_ids & direct_media_ids),
            "exactStoryLineBoundVoiceIds": len(response_ids & story_bound_ids),
            "directMediaWithoutStoryLineBindingVoiceIds": len(
                response_ids & direct_media_ids - story_bound_ids
            ),
            "wwiseEventOnlyVoiceIds": len(event_only_ids),
            "playableVoiceIds": len(playable_ids),
            "unresolvedVoiceIds": len(unresolved_ids),
            "unresolvedSentenceType32AnyVoiceIds": sum(
                row["sentenceTypes"] == ["32"] and row["speakerIds"] == ["any"]
                for row in unresolved_rows
            ),
        },
        "eventOnlyResponses": [{
            "voiceId": voice_id,
            "eventName": event_aliases[voice_id],
            "status": "exactAudioDialogWwiseEventWithoutDirectDecodedMediaIdentity",
        } for voice_id in event_only_ids],
        "unresolvedResponses": unresolved_rows,
        "nativeRuntime": (
            ai_bark_route
            if ai_bark_route
            else native_context.unavailable_contract(
                str(native_callsite_rederivation.reviewed_route("aiBark")["nativeMappingId"])
            )
        ),
        "evidenceBoundary": (
            "AIBark trigger rows and ResponsiveDialog response membership are exact; "
            "any/32 slots matching AudioSequenceDialog alone are counted separately from voices. "
            "Story-line-bound media are terminal purpose matches. Missing response IDs "
            "are retained as authored configuration, not inferred as playable media. "
            "Live bark-id choice, probability/cooldown/tone selection, and execution "
            "remain unobserved."
        ),
    }


def collect_responsive_voice_contexts(
    export_root: Path,
    audio_index: dict[str, Any],
    *,
    native_context: NativeAudioEvidence,
    responses_index: ResponseIndex | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Attach authored responsive-voice routes to exact Wwise Event aliases.

    Alias rows have already passed the three-way AudioDialog path hash,
    signed voice-id, and complete type-4 Wwise Event-id equality gate.  The
    response table proves possible trigger membership; native selection,
    cooldown, probability, tone replacement, and the actually heard response
    remain unresolved.
    """
    routes = native_callsite_rederivation.current_routes(native_context)
    ai_bark_route = routes["aiBark"]
    enemy_route = routes["enemyVoiceAction"]

    aliases = {
        int(row.get("eventHash")) & 0xFFFFFFFF: row
        for row in audio_index.get("audioDialogWwiseEventAliases") or []
        if isinstance(row, dict)
        and isinstance(row.get("eventHash"), int)
        and str(row.get("name") or "").strip()
    }
    contexts: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: dict[str, set[str]] = defaultdict(set)
    if not aliases:
        return {}

    responses_index = responses_index or ResponseIndex(export_root)
    ai_bark_by_trigger = responses_index.bark_rows(native_context)
    enemy_action_by_trigger = {
        row["triggerKey"].casefold(): row
        for row in enemy_route["voiceTypes"]
    } if enemy_route else {}

    extra_by_hash: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for source_layer in ("game",):
        extra_path = (
            ExportLayout(export_root).game / "Table"
            / "AudioVoiceExtraData.json"
        )
        payload = _load_json(extra_path, {}) if extra_path.is_file() else {}
        for raw_voice_id, raw_row in (payload.items() if isinstance(payload, dict) else []):
            if not isinstance(raw_row, dict):
                continue
            try:
                voice_hash = int(raw_voice_id) & 0xFFFFFFFF
            except (TypeError, ValueError):
                continue
            extra_by_hash[voice_hash].append({
                "sourceLayer": source_layer,
                "source": _normalize_posix(extra_path.relative_to(export_root)),
                "devStageCN": raw_row.get("devStageCN"),
                "devStageEN": raw_row.get("devStageEN"),
                "devStageJP": raw_row.get("devStageJP"),
                "devStageKR": raw_row.get("devStageKR"),
                "durationCN": raw_row.get("durationCN"),
                "durationEN": raw_row.get("durationEN"),
                "durationJP": raw_row.get("durationJP"),
                "durationKR": raw_row.get("durationKR"),
            })

    for event_hash, alias in sorted(aliases.items()):
        event_id = str(alias["name"]).strip().lower()
        _append_context(contexts, seen, event_id, {
            "kind": "audioDialogVoiceDefinition",
            "voiceId": alias.get("voiceId"),
            "eventHash": event_hash,
            "eventHashHex": f"0x{event_hash:08x}",
            "audioDialogPath": alias.get("name"),
            "codec": alias.get("codec"),
            "speakerChannel": alias.get("speakerChannel") or "",
            "voType": alias.get("voType"),
            "sources": alias.get("sources") or [],
            "voiceExtraData": extra_by_hash.get(event_hash) or [],
            "voiceExtraDataStatus": (
                "exactSignedVoiceIdTableRows"
                if extra_by_hash.get(event_hash) else "notPresent"
            ),
            "evidence": alias.get("evidence") or "audioDialogPathHashEqualsVoiceIdAndWwiseEventId",
            "playbackPlacementStatus": "definitionOnly",
        })

    source = responses_index.source
    for sentence_type, speaker_id, trigger_key, trigger_row in responses_index.rows:
        responses = trigger_row.get("response") or []
        weights = trigger_row.get("weight") or []
        if not isinstance(weights, list):
            weights = []
        for response_index, raw_voice_id in enumerate(responses):
            if type(raw_voice_id) is not int or responses_index.sequence_for(sentence_type, speaker_id, raw_voice_id):
                continue
            event_hash = raw_voice_id & 0xFFFFFFFF
            alias = aliases.get(event_hash)
            if alias is None:
                continue
            event_id = str(alias["name"]).strip().lower()
            ai_bark_requests = ai_bark_by_trigger.get(
                str(trigger_key).casefold(), []
            )
            enemy_action_mapping = enemy_action_by_trigger.get(
                str(trigger_key).casefold()
            )
            _append_context(contexts, seen, event_id, {
                "kind": "responsiveDialogVoice",
                "sentenceType": str(sentence_type),
                "speakerId": str(speaker_id),
                "triggerKey": str(trigger_key),
                "triggerTypeId": trigger_row.get("triggerTypeId"),
                "responseIndex": response_index,
                "responseWeight": weights[response_index] if response_index < len(weights) else None,
                "aiBarkRequests": ai_bark_requests,
                "aiBarkRuntimeStatus": (
                    "exactAIBarkTableTriggerCandidate"
                    if ai_bark_requests and ai_bark_route
                    else "authoredAIBarkTableTriggerNativeRouteUnavailable"
                    if ai_bark_requests
                    else "notAnAIBarkTableTrigger"
                ),
                "enemyTriggerVoiceAction": enemy_action_mapping,
                "enemyTriggerVoiceActionStatus": (
                    "exactNativeVoiceTypeTriggerMapping"
                    if enemy_action_mapping else "notAnEnemyTriggerVoiceActionKey"
                ),
                "voiceId": raw_voice_id,
                "eventHash": event_hash,
                "audioDialogPath": alias.get("name"),
                "source": source,
                "evidence": "exactResponsiveDialogResponseVoiceId",
                "runtimeRoute": "VoiceResponseProcessor._HandleSelection -> _QueueResponse -> VoiceSpeakChannelProcessor._PlayVoice -> VoicePlayer.PlayVoice",
                "runtimeSelectionStatus": "probabilityCooldownBandLimitToneAndLiveChoiceUnobserved",
                "playbackPlacementStatus": "authoredPossibleTrigger",
            })

    tone_paths = [
        ExportLayout(export_root).game / "Table" / "AudioVoTone.json"
        for source in ("game",)
        if (ExportLayout(export_root).game / "Table" / "AudioVoTone.json").is_file()
    ]
    for tone_path in tone_paths:
        payload = responses_index.tones
        source = _normalize_posix(tone_path.relative_to(export_root))
        for raw_base_id, tone_row in (payload.items() if isinstance(payload, dict) else []):
            try:
                base_voice_id = int(raw_base_id)
            except (TypeError, ValueError):
                continue
            tone_list = tone_row.get("toneList") if isinstance(tone_row, dict) else None
            for variant_index, raw_voice_id in enumerate(tone_list or []):
                if not isinstance(raw_voice_id, int):
                    continue
                event_hash = raw_voice_id & 0xFFFFFFFF
                alias = aliases.get(event_hash)
                if alias is None:
                    continue
                event_id = str(alias["name"]).strip().lower()
                _append_context(contexts, seen, event_id, {
                    "kind": "voiceToneVariant",
                    "baseVoiceId": base_voice_id,
                    "variantVoiceId": raw_voice_id,
                    "variantIndex": variant_index,
                    "eventHash": event_hash,
                    "audioDialogPath": alias.get("name"),
                    "source": source,
                    "evidence": "exactAudioVoToneVariantVoiceId",
                    "runtimeRoute": "VoiceUtilsInternal.ApplyRandomVoiceTone -> TryReplaceVoiceIdWithTone",
                    "runtimeSelectionStatus": "liveVariantSelectionUnobserved",
                    "playbackPlacementStatus": "selectionTransformOnly",
                })

    # Compose exact response membership with exact tone substitution. A tone
    # row alone is not placement evidence, but a base voice that is an authored
    # response candidate makes every exact AudioVoTone replacement a candidate
    # for the same trigger family.
    aliases_by_voice_id = {
        int(row.get("voiceId")) & 0xFFFFFFFF: row
        for row in audio_index.get("audioDialogWwiseEventAliases") or []
        if isinstance(row, dict) and isinstance(row.get("voiceId"), int)
    }
    tone_rows = [
        (event_id, row)
        for event_id, event_contexts in list(contexts.items())
        for row in list(event_contexts)
        if isinstance(row, dict) and row.get("kind") == "voiceToneVariant"
    ]
    for variant_event_id, tone in tone_rows:
        base_alias = aliases_by_voice_id.get(int(tone.get("baseVoiceId") or 0) & 0xFFFFFFFF)
        if not isinstance(base_alias, dict):
            continue
        base_event_id = str(base_alias.get("name") or "").strip().lower()
        if not base_event_id:
            continue
        for response in list(contexts.get(base_event_id) or []):
            if not isinstance(response, dict) or response.get("kind") != "responsiveDialogVoice":
                continue
            _append_context(contexts, seen, variant_event_id, {
                "kind": "responsiveDialogToneVariant",
                "sentenceType": response.get("sentenceType"),
                "speakerId": response.get("speakerId"),
                "triggerKey": response.get("triggerKey"),
                "triggerTypeId": response.get("triggerTypeId"),
                "responseIndex": response.get("responseIndex"),
                "responseWeight": response.get("responseWeight"),
                "aiBarkRequests": response.get("aiBarkRequests") or [],
                "aiBarkRuntimeStatus": response.get("aiBarkRuntimeStatus"),
                "enemyTriggerVoiceAction": response.get("enemyTriggerVoiceAction"),
                "enemyTriggerVoiceActionStatus": response.get(
                    "enemyTriggerVoiceActionStatus"
                ),
                "baseVoiceId": tone.get("baseVoiceId"),
                "variantVoiceId": tone.get("variantVoiceId"),
                "variantIndex": tone.get("variantIndex"),
                "eventHash": tone.get("eventHash"),
                "audioDialogPath": tone.get("audioDialogPath"),
                "responsiveSource": response.get("source"),
                "toneSource": tone.get("source"),
                "evidence": "exactResponsiveDialogResponseVoiceIdComposedWithExactAudioVoToneVariantVoiceId",
                "runtimeRoute": (
                    "VoiceResponseProcessor response selection -> "
                    "VoiceUtilsInternal.ApplyRandomVoiceTone -> TryReplaceVoiceIdWithTone -> "
                    "VoiceSpeakChannelProcessor._PlayVoice -> VoicePlayer.PlayVoice"
                ),
                "runtimeSelectionStatus": "baseResponseToneProbabilityCooldownAndLiveChoiceUnobserved",
                "playbackPlacementStatus": "authoredPossibleTriggerViaToneTransform",
            })
    return dict(contexts)
