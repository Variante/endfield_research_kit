"""Authored speaker/trigger policies and ordered response slots for Audio.

ResponsiveDialog's sentence key is independent of speaker type. Require an
exact AudioDialogChannel speaker and the matching ResponsiveTriggers group.
A direct media key also needs its AudioDialog path. Event alternatives use
only the existing verified voice aliases. None of these joins selects a live
speaker, admits a request or chooses a Wwise leaf.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from scripts.game_data.audio_voice_policy_native import voice_policy_labels
from scripts.game_data.il2cpp.body_claims import BodyIndex
from scripts.game_data.il2cpp.native_image import open_native_image
from scripts.source_paths import ExportLayout
from scripts.webui.audio.semantics.context_utils import load_json
from scripts.webui.audio.semantics.native_evidence import NativeAudioEvidence
from scripts.webui.audio.semantics.responsive_voice import ResponseIndex


def _labels(native: NativeAudioEvidence) -> dict:
    if not (native.validated and native.gate_verified and native.catalog_operation):
        return {"status": native.status if not native.validated else "unavailable"}
    # Only inside current_catalogs_operation, which checks the selected pair
    # again on exit before the caller publishes. Reuse its opened image.
    native.catalog_operation.read(native)
    image = open_native_image(native.gameassembly_path, native.metadata_path)
    return voice_policy_labels(BodyIndex(image))


def _clip(row: dict) -> dict:
    return {k: row[k] for k in ("src", "duration", "bytes", "format", "mediaId", "id") if k in row}


def _record(value) -> dict:
    return value if isinstance(value, dict) else {}


def _ids(values) -> bool:
    return isinstance(values, list) and all(type(i) is int and -(1 << 31) <= i < (1 << 31) for i in values)


def build_voice_triggers(export_root: Path, language: str, responses: ResponseIndex,
                         audio_index: dict, events: list, media: list, *,
                         native_context: NativeAudioEvidence) -> dict:
    root = ExportLayout(export_root).game / "Table"

    def table(name):
        return _record(load_json(root / (name + ".json"), {}))

    channels = table("AudioDialogChannel")
    policies = table("ResponsiveTriggers")
    definitions = table("AudioDialog")
    config = table("AudioDialogConfigs")
    rules = table("VoiceTriggerRuntimeRule")
    characters = table("CharacterTable")
    enemies = table("EnemyTemplateDisplayInfoTable")
    barks = table("AIBarkText")
    texts = table("I18nTextTable_" + language)

    def localized(node):
        node = _record(node)
        return (texts.get(str(node["id"])) if node.get("id") else None) or node.get("text") or ""

    groups = {}
    voice_ids = set()
    for sentence, speaker, key, row in responses.rows:
        ids, weights, tid = row["response"], row.get("weight", []), row.get("triggerTypeId")
        if not _ids(ids) or not _ids(weights) or type(tid) is not int:
            raise ValueError(f"ResponsiveDialog invalid response, weight or triggerTypeId at {sentence}/{speaker}/{key}")
        groups.setdefault((speaker, key, tid, tuple(ids), tuple(weights)), []).append(sentence)
        voice_ids.update(ids)

    tones = {}
    for vid in sorted(voice_ids):
        variants = _record(_record(responses.tones).get(str(vid))).get("toneList")
        if variants and _ids(variants):
            tones[vid] = variants
            voice_ids.update(variants)

    direct = defaultdict(list)
    for row in media:
        vid = row.get("audioDialogKey")
        if type(vid) is int and vid in voice_ids and row.get("src") and row.get("audioDialogPath"):
            if _record(definitions.get(str(vid))).get("path") == row["audioDialogPath"]:
                direct[vid].append(_clip(row))
    event_index = {e["id"]: e for e in events if e.get("foundInWwise") and e.get("id")}
    aliases = {}
    for alias in audio_index.get("audioDialogWwiseEventAliases") or []:
        vid = alias.get("voiceId")
        name = alias.get("name")
        if type(vid) is not int or vid not in voice_ids or not isinstance(name, str):
            continue
        event = event_index.get(name.lower())
        if (event and event.get("hash") == alias.get("eventHash") == (vid & 0xffffffff)
                and _record(definitions.get(str(vid))).get("path") == name):
            aliases[vid] = event

    lines = {}
    for vid in sorted(voice_ids):
        definition = _record(definitions.get(str(vid)))
        line = {"voiceId": vid, "path": definition.get("path"),
                "text": localized(_record(barks.get(str(vid))).get("barkText"))}
        if vid in direct:
            line["direct"] = direct[vid]
        if vid in aliases:
            event = aliases[vid]
            line["eventId"] = event["id"]
            line["candidates"] = [_clip(m) for m in event.get("media") or [] if m.get("src")]
        lines[vid] = line

    records = []
    for (speaker, key, tid, ids, weights), sentences in sorted(groups.items()):
        channel = _record(channels.get(speaker))
        speaker_type = channel.get("speakerType")
        group = _record(policies.get(str(speaker_type))) if type(speaker_type) is int else {}
        triggers = _record(group.get("triggerTypes"))
        policy = _record(triggers.get(str(tid)))
        character = _record(characters.get(speaker))
        display = character or _record(enemies.get(speaker))
        record = {
            "id": f"{speaker}/{key}/{tid}/{'-'.join(sorted(sentences))}",
            "speaker": speaker, "speakerName": localized(display.get("name")),
            "engName": character.get("engName"), "speakerType": speaker_type,
            "trigger": key, "triggerTypeId": tid, "sentenceTypes": sorted(sentences),
            "policy": policy, "channelCd": channel.get("cdTime"),
            "responses": [lines[i] for i in ids], "weights": weights,
            "tones": {str(i): [lines[v] for v in tones[i]] for i in ids if i in tones},
        }
        base = policy.get("baseTriggerType")
        if type(base) is int and base >= 0:
            record["basePolicy"] = _record(triggers.get(str(base)))
        matching = [{"id": name, **rule} for name, rule in rules.items()
                    if isinstance(rule, dict) and rule.get("sourceTriggerKey") == key
                    and isinstance(rule.get("sourceSpeaker"), list)
                    and (not rule["sourceSpeaker"] or speaker in rule["sourceSpeaker"])]
        if matching:
            record["rules"] = matching
        records.append(record)
    return {
        "schema": "endfield.audio-voice-triggers.v1", "language": language,
        "labels": _labels(native_context), "noisyThreshold": config.get("noisyThreshold"),
        "voices": records,
        "counts": {"authoredRows": len(responses.rows), "groups": len(records),
                   "speakers": len({r["speaker"] for r in records}),
                   "withPolicy": sum(bool(r["policy"]) for r in records),
                   "voiceIdsIncludingTones": len(lines), "directIds": len(direct),
                   "eventIds": len(aliases), "withBarkText": sum(bool(line["text"]) for line in lines.values())},
        "evidenceBoundary": "Authored trigger settings, response slots and tone options. No live choice, rule activation, effective cooldown or playback.",
    }
