"""Authored speaker/trigger policies and ordered response slots for Audio.

ResponsiveDialog's sentence key is independent of speaker type. Require a
matching channel and trigger group, or the verified sequence lookup.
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
from scripts.webui.audio.semantics.identifiers import audio_hash_generator_compute
from scripts.webui.audio.semantics.responsive_voice import ResponseIndex, signed_ids
from scripts.webui.audio.semantics.voice_admission import admission_checks
from scripts.webui.audio.semantics.voice_actions import skill_actions, template_route
from scripts.webui.audio.semantics import voice_gaps, voice_templates
from scripts.webui.audio.semantics.voice_playlists import voice_playlists
from scripts.webui.audio.semantics.voice_native import voice_routes


def _evidence(native: NativeAudioEvidence):
    if not (native.validated and native.gate_verified and native.catalog_operation):
        return {"status": native.status if not native.validated else "unavailable"}, {}, {}, None
    # Only inside current_catalogs_operation, which checks the selected pair
    # again on exit before the caller publishes. Reuse its opened image.
    catalogs = native.catalog_operation.read(native)["catalogs"]
    callers = {key: {k: row[k] for k in ("consumerType", "consumerMethod", "playbackCall")}
               for key, row in catalogs.get("voiceTrigger", {}).items()}
    image = open_native_image(native.gameassembly_path, native.metadata_path)
    index = BodyIndex(image)
    routes = voice_routes(index)
    routes["admission"] = admission_checks(index)
    return voice_policy_labels(index), routes, callers, index


def _clip(row: dict) -> dict:
    return {k: row[k] for k in ("src", "duration", "bytes", "format", "mediaId", "id") if k in row}


def _record(value) -> dict:
    return value if isinstance(value, dict) else {}


def _requests(responses, native_context, keys, mechanics):
    fields = ("barkId", "barkType", "barkVoTypes", "speakerType", "triggerOdd",
              "barkOdds", "delay", "isShuffle", "isEnabled", "rowIndex")
    result = defaultdict(list)
    for rows in responses.bark_rows(native_context).values():
        for row in rows:
            if row["triggerKey"] in keys:
                result[row["triggerKey"]].append({k: row[k] for k in fields})
    for category, row in mechanics.items():
        for field in ("startTriggerKey", "completeTriggerKey", "failTriggerKey"):
            key = _record(row).get(field)
            if key in keys:
                result[key].append({"category": category, "field": field})
    return result


def skill_comparison(templates, skills, route, records, policies, rules):
    evidence = voice_templates.project(templates, skills, route)
    if route.get("lookup", {}).get("status") != "validated":
        return evidence
    # Keep the complete key sets. An absent group differs from a group
    # whose settings are all zero. Do not infer either from a channel label.
    keys = {}
    for kind, row in policies.items():
        group = _record(row).get("triggerTypes")
        if (not isinstance(group, dict) or not kind.isdecimal()
                or any(not k.isdecimal() or not isinstance(v, dict) for k, v in group.items())):
            raise ValueError("Invalid ResponsiveTriggers group " + str(kind))
        keys[kind] = sorted(map(int, group))
    for row in records:
        if "1" not in row["sentenceTypes"]:
            continue
        kind, tid = str(row["speakerType"]), str(row["triggerTypeId"])
        if policies.get(kind, {}).get("triggerTypes", {}).get(tid, {}) != row["policy"]:
            raise ValueError(f"OneShot policy differs at {row['id']}. Refresh voice rules first.")
    if keys:
        evidence["policyIds"] = keys
    triggers = {a["trigger"] for actions in skills.values() for a in actions}
    evidence["globalRules"] = [{"id": name, **rule} for name, rule in rules.items()
                               if isinstance(rule, dict) and rule.get("sourceSpeaker") == []
                               and rule.get("sourceTriggerKey") in triggers]
    return evidence


def refresh_skill_comparison(export_root, templates, skills, route, catalog):
    """Refuse to explain missing rows using tables from a different publication."""
    root = ExportLayout(export_root).game / "Table"

    def read(name):
        return _record(load_json(root / (name + ".json"), {}))

    speakers = read("ResponsiveDialog").get("1", {}).get("speakers", {})
    current = {(s, k): r["triggerTypeId"] for s, data in speakers.items() for k, r in data["triggers"].items()}
    published = {(r["speaker"], r["trigger"]): r["triggerTypeId"] for r in catalog["voices"]
                 if "1" in r["sentenceTypes"]}
    if not current or current != published:
        raise ValueError("OneShot keys changed. Refresh voice rules first.")
    return skill_comparison(templates, skills, route, catalog["voices"],
                            read("ResponsiveTriggers"), read("VoiceTriggerRuntimeRule"))


def check_template_refresh(previous, current):
    if previous.get("status") == "checked" and current.get("status") != "checked":
        raise ValueError("Voice refresh lost skill templates")
    old, new = previous.get("route", {}), current.get("route", {})
    if old.get("status") == "validated" and new.get("status") != "validated":
        raise ValueError("Voice refresh lost validated skill speaker route")
    for key in ("enemyLayout", "lookup"):
        if old.get(key, {}).get("status") == "validated" and new.get(key, {}).get("status") != "validated":
            raise ValueError("Voice refresh lost validated " + key)
    if previous.get("sounds") and not current.get("sounds"):
        raise ValueError("Voice refresh lost skill sound references")
    if previous.get("soundPrograms") and not current.get("soundPrograms"):
        raise ValueError("Voice refresh lost skill sound playlists")
    if previous.get("policyIds") and not current.get("policyIds"):
        raise ValueError("Voice refresh lost trigger policy IDs")
    if (old.get("delayQueue", {}).get("status") == "validated"
            and new.get("delayQueue", {}).get("status") != "validated"):
        raise ValueError("Voice refresh lost validated delay queue")


def check_refresh_compatibility(previous, current):
    """A focused refresh may enrich rules, never change the published joins."""
    def base(payload):
        # The focused mode is deliberately narrower than --semantics-only.
        # Compare every clip, slot, policy and existing cross-page identity.
        def strip(value):
            if isinstance(value, list):
                return [strip(v) for v in value]
            if isinstance(value, dict):
                omit = {"voType", "devStage", "nameHash"} if "voiceId" in value else set()
                return {k: strip(v) for k, v in value.items() if k not in omit}
            return value

        data = strip(payload)
        # Independent evidence views cannot change existing slots or clip order.
        data.pop("skillActions", None)
        data.pop("playlists", None)
        data.pop("gapEvidence", None)
        routes = data.get("routes", {})
        for key in ("admission", "voType", "devStage", "voTypeUnavailable", "devStageUnavailable"):
            routes.pop(key, None)
        return data

    for field in ("playlists", "skillActions", "gapEvidence"):
        if (previous.get(field, {}).get("status") in ("checked", "partial")
                and current.get(field, {}).get("status") not in ("partial", "checked")):
            raise ValueError(f"Voice refresh lost {field}: {str(current.get(field))[:240]}")
    check_template_refresh(previous.get("skillActions", {}).get("templates", {}),
                           current.get("skillActions", {}).get("templates", {}))
    before, after = base(previous), base(current)
    if before != after:
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        detail = ""
        if "voices" in changed:
            rows, updated = before.get("voices") or [], after.get("voices") or []
            detail = f" ({len(rows)} vs {len(updated)} records)"
            for old, new in zip(rows, updated):
                if old != new:
                    keys = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
                    detail = f" ({str(old.get('id'))[:100]} vs {str(new.get('id'))[:100]}, fields {keys[:8]})"
                    break
        raise ValueError(f"Voice joins changed in {changed}{detail}. Run --semantics-only for a full publication.")


def build_voice_triggers(export_root: Path, language: str, responses: ResponseIndex,
                         audio_index: dict, events: list, media: list, *,
                         native_context: NativeAudioEvidence, templates=None, sound_events=None) -> dict:
    root = ExportLayout(export_root).game / "Table"

    def table(name):
        return _record(load_json(root / (name + ".json"), {}))

    channels = table("AudioDialogChannel")
    policies = table("ResponsiveTriggers")
    definitions = responses.definitions
    labels, routes, callers, body_index = _evidence(native_context)
    sequence_route = routes.get("sequence", {})
    aliases_by_speaker = defaultdict(list)
    for alias, target in table("AudioDialogChannelMappings").items():
        if isinstance(target, str):
            aliases_by_speaker[target].append(alias)
    config = table("AudioDialogConfigs")
    rules = table("VoiceTriggerRuntimeRule")
    characters = table("CharacterTable")
    enemies = table("EnemyTemplateDisplayInfoTable")
    barks = table("AIBarkText")
    texts = table("I18nTextTable_" + language)

    def localized(node):
        node = _record(node)
        return (texts.get(str(node["id"])) if node.get("id") else None) or node.get("text") or ""

    def speaker_info(speaker):
        character = _record(characters.get(speaker))
        display = character or _record(enemies.get(speaker))
        return {"speaker": speaker, "speakerName": localized(display.get("name")), "engName": character.get("engName")}

    groups = {}
    sequences = {}
    voice_ids = set()
    for sentence, speaker, key, row in responses.rows:
        ids, weights, tid = row["response"], row.get("weight", []), row.get("triggerTypeId")
        if not signed_ids(ids) or not signed_ids(weights) or type(tid) is not int:
            raise ValueError(f"ResponsiveDialog invalid response, weight or triggerTypeId at {sentence}/{speaker}/{key}")
        is_sequence = speaker == "any" and sentence == "32"
        groups.setdefault((speaker, key, tid, tuple(ids), tuple(weights), is_sequence), []).append(sentence)
        for vid in ids:
            recipes = responses.sequence_for(sentence, speaker, vid)
            if recipes:
                sequences[vid] = recipes
                for recipe in recipes:
                    voice_ids.update(recipe["sequence"])
            else:
                voice_ids.add(vid)

    tones = {}
    for vid in sorted(voice_ids):
        variants = _record(_record(responses.tones).get(str(vid))).get("toneList")
        if variants and signed_ids(variants):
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
        for field in ("voType", "devStage"):
            if type(definition.get(field)) is int:
                line[field] = definition[field]
        if vid in direct:
            line["direct"] = direct[vid]
        if vid in aliases:
            event = aliases[vid]
            line["eventId"] = event["id"]
            line["candidates"] = [_clip(m) for m in event.get("media") or [] if m.get("src")]
        if not line.get("direct") and not line.get("candidates"):
            if not definition:
                line["gap"] = "noDefinition"
            elif vid in aliases:
                line["gap"] = "noEventMedia"
                line["traversal"] = {k: event[k] for k in ("traversalStatus", "unresolvedNodeCount") if k in event}
            elif str(definition.get("path")).lower().endswith(".wem"):
                line["gap"] = "noDirectMedia"
            else:
                line["gap"] = "noVerifiedEvent"
                if isinstance(line["path"], str) and line["path"]:
                    line["nameHash"] = audio_hash_generator_compute(line["path"])
            line["durations"] = {k: v for k, v in definition.items() if k.startswith("wavDuration")}
        lines[vid] = line

    def sequence_line(vid):
        speaker = _record(definitions.get(str(vid))).get("speakerChannel")
        return {**lines[vid], **speaker_info(speaker)}

    conversations = {
        key: {"sequenceId": key, "variants": [
            {"groups": v["groups"], "involvedSpeakers": v["involvedSpeakers"], "cdTime": v["cdTime"],
             "lines": [sequence_line(i) for i in v["sequence"]]} for v in recipes]}
        for key, recipes in sequences.items()
    }

    records = []
    keys = {group[1] for group in groups}
    event_templates = {}
    for (speaker, key, tid, ids, weights, is_sequence), sentences in sorted(groups.items()):
        channel = _record(channels.get(speaker))
        speaker_type = channel.get("speakerType")
        verified = (is_sequence and sequence_route.get("status") == "validated"
                    and sequence_route["speaker"] == speaker and sentences == [sequence_route["sentenceType"]]
                    and ids and all(i in conversations for i in ids))
        if verified:
            speaker_type = sequence_route["speakerType"]
        group = _record(policies.get(str(speaker_type))) if type(speaker_type) is int else {}
        triggers = _record(group.get("triggerTypes"))
        policy = _record(triggers.get(str(tid)))
        template = policy.get("eventTemplate")
        if isinstance(template, str) and template:
            event = event_index.get(template.lower())
            if event and event.get("hash") == audio_hash_generator_compute(template):
                event_templates[template] = event["id"]
        record = {
            "id": f"{speaker}/{key}/{tid}/{'-'.join(sorted(sentences))}",
            **speaker_info(speaker), "speakerType": speaker_type,
            "trigger": key, "triggerTypeId": tid, "sentenceTypes": sorted(sentences),
            "policy": policy, "channelCd": channel.get("cdTime"),
            "responses": [conversations[i] if is_sequence and i in conversations else lines[i] for i in ids],
            "weights": list(weights),
            "tones": {str(i): [lines[v] for v in tones[i]] for i in ids
                      if i in tones and not (is_sequence and i in conversations)},
        }
        if verified:
            record["policySource"] = "sequenceLookup"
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
    views = {}
    if body_index is not None and native_context.metadata_path and native_context.gameassembly_path:
        game = native_context.metadata_path.resolve().parents[2]
        if (game.parent / "GameAssembly.dll").resolve() == native_context.gameassembly_path.resolve():
            layout = ExportLayout(export_root)
            views["playlists"] = voice_playlists(layout, game, aliases)
            try:
                views["gapEvidence"] = voice_gaps.collect(layout, game, language, records, definitions=definitions)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                views["gapEvidence"] = {"status": "unavailable", "reason": str(exc)[:200]}
            actions = views["skillActions"] = skill_actions(layout.game / "Json", game, body_index, records)
            if actions.get("skills") and templates:
                actions["templates"] = skill_comparison(
                    templates, actions["skills"], template_route(body_index), records, policies, rules)
                voice_templates.attach_sounds(actions["templates"], actions["skills"],
                                               events if sound_events is None else sound_events, layout.game,
                                               layout=layout, installed=game)
    return {
        **views,
        "schema": "endfield.audio-voice-triggers.v2", "language": language,
        "labels": labels, "routes": routes, "callers": {k: v for k, v in callers.items() if k in keys},
        "requests": _requests(responses, native_context, keys, table("GameMechanicCategoryVoiceTable")),
        "channelMappings": aliases_by_speaker, "speakerWeights": table("AudioSpeakerTypeWeights"),
        "templates": event_templates, "noisyThreshold": config.get("noisyThreshold"),
        "voices": records,
        "counts": {"authoredRows": len(responses.rows), "groups": len(records),
                   "speakers": len({r["speaker"] for r in records}),
                   "withPolicy": sum(bool(r["policy"]) for r in records),
                   "sequences": len(conversations), "distinctVariants": sum(map(len, sequences.values())),
                   "voiceIdsWithoutClips": sum("gap" in line for line in lines.values()),
                   "voiceIdsIncludingTones": len(lines), "directIds": len(direct),
                   "eventIds": len(aliases), "withBarkText": sum(bool(line["text"]) for line in lines.values())},
        "evidenceBoundary": "Authored trigger settings, response slots and tone options. No live choice, rule activation, effective cooldown or playback.",
    }
