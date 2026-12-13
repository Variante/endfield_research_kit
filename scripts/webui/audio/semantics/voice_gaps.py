"""Explain unlinked voice lines against a complete, authenticated available AKPK roster."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path, PurePosixPath

from scripts.game_data import wwise_package as wp, wwise_package_corpus
from scripts.game_data.extraction.build_evidence import audit_paths
from scripts.webui.audio.semantics import hirc_v150 as h
from scripts.webui.audio.semantics.identifiers import (
    AUDIO_DUMPER_LANGUAGE_BY_CODE, audio_dialog_external_media_id, audio_hash_generator_compute,
)


def _lines(value):
    if isinstance(value, list):
        for item in value:
            yield from _lines(item)
    elif isinstance(value, dict):
        if value.get("gap") and type(value.get("voiceId")) is int:
            yield value
        for item in value.values():
            yield from _lines(item)


def _empty_container(data):
    node = h.hirc_v150_node_processing(5, data) or {}
    state = node.get("stateAndRtpc", {})
    if state.get("parserStatus") != "typedExactV150NodeStateAndRtpc":
        return False
    offset = state["nodeBaseEndOffset"] + 24
    # u32 Children count, u16 playlist count, no entries or trailing bytes.
    if data[offset:] != bytes(6):
        return False
    policy = h.hirc_v150_random_sequence_properties(data, offset, [], bank_version=150)
    return policy.get("selectorParserStatus") == "typedExactV150PlaylistWeights"


def _trace(objects, event, bank, package):
    body = objects[event][0]["data"]
    if len(body) != 5 or body[0] != 1:
        return
    action_id, = h.hirc_event_action_ids(body)
    actions = objects.get(action_id, ())
    if len(actions) != 1 or actions[0]["type"] != 3:
        return
    action = actions[0]["data"]
    if h.hirc_action_type(action) != 0x0403:
        return
    play = h.hirc_v150_playback_action(action, 150)
    if (play.get("actionParserStatus") != "typedExactV150" or play["targetIsBus"]
            or play["fade"]["bankId"] != bank):
        return
    target = h.hirc_action_target_id(action)
    targets = objects.get(target, ())
    if not target or len(targets) > 1:
        return
    if not targets:
        reason = "voiceTargetAbsent"
    elif targets[0]["type"] == 5 and _empty_container(targets[0]["data"]):
        reason = "voiceEmptyPlaylist"
    else:
        return
    return dict(reason=reason, package=package, bankId=bank, actionId=action_id, targetId=target)


def _scan(report, wanted):
    seen, external = set(), set()
    events = defaultdict(list)
    bank_count = repeated = 0
    for package in report["packages"]:
        label = package["block"] + "/" + package["path"]
        path = Path(package["physicalPath"])
        with path.open("rb") as stream:
            for entry in package["entries"]:
                key = int(entry["key"])
                if entry["sector"] == "externals":
                    external.add(key)
                if entry["sector"] != "banks":
                    continue
                if entry["bankHeader"]["bankVersion"] != 150:
                    raise ValueError(f"unsupported bank version: {label}/{key}")
                bank_count += 1
                stream.seek(int(package["payloadOffset"]) + int(entry["byteOffset"]))
                raw = bytearray(stream.read(int(entry["byteLength"])))
                if len(raw) != int(entry["byteLength"]):
                    raise ValueError(f"short bank: {label}/{key}")
                wp.decrypt_vfs_bytes(raw, 0, len(raw), key)
                objects = defaultdict(list)
                for oid, obj in h.iter_hirc_objects(raw, strict=True):
                    objects[oid].append(obj)
                seen.update(objects)
                repeated += sum(len(rows) > 1 for rows in objects.values())
                for event in wanted.intersection(objects):
                    rows = objects[event]
                    if any(obj["type"] == 4 for obj in rows):
                        events[event].append(_trace(objects, event, key, label) if len(rows) == 1 else None)
    for package in report["packages"]:
        stat = Path(package["physicalPath"]).stat()
        if package["physicalStat"] != {"length": stat.st_size, "mtimeNs": str(stat.st_mtime_ns)}:
            raise ValueError(f"package changed during voice audit: {package['path']}")
    if not bank_count:
        raise ValueError("no banks in voice audit")
    return seen, external, events, bank_count, repeated


def _stem_candidates(records, definitions):
    """Try only authored speaker/trigger pairs and a same-speaker attested suffix.

    The entire definition table must agree on the hash rule. A matching guess
    remains a hypothesis, even if its numeric key occurs in a package.
    """
    stems = {}
    short_voice = set()
    for key, row in definitions.items():
        path = row.get("path")
        if not path:
            return {}
        stem = PurePosixPath(path.replace("\\", "/")).stem
        if audio_hash_generator_compute(stem) != (int(key) & 0xffffffff) or stem in stems:
            return {}
        stems[stem] = path
        if stem == path and stem.endswith("_sv"):
            short_voice.add(row.get("speakerChannel"))
    missing = defaultdict(set)
    bases = defaultdict(set)
    for group in records:
        speaker, trigger = group.get("speaker"), group.get("trigger")
        if not speaker or not trigger:
            continue
        bases[speaker].add(f"{speaker}_{trigger}")
        for slot in group["responses"]:
            if slot.get("gap") == "noDefinition":
                missing[slot["voiceId"]].add(speaker)
    found = {}
    for vid, speakers in missing.items():
        guesses = {base + suffix for speaker in speakers for base in bases[speaker]
                   for suffix in (("", "_sv") if speaker in short_voice else ("",))
                   if audio_hash_generator_compute(base + suffix) == (vid & 0xffffffff)}
        if len(guesses) != 1:
            continue
        stem, = guesses
        item = {"candidateStem": stem}
        # A directory is conditional on all numbered siblings sharing one
        # exact WEM path template. Do not infer it from the speaker alone.
        prefix = stem.rstrip("0123456789")
        if prefix != stem:
            siblings = [PurePosixPath(path.replace("\\", "/")) for name, path in stems.items()
                        if name.rstrip("0123456789") == prefix and len(name) == len(stem)]
            parents = {p.parent for p in siblings}
            if len(siblings) >= 2 and len(parents) == 1 and all(p.suffix == ".wem" for p in siblings):
                item["candidatePath"] = str(siblings[0].with_name(stem + ".wem"))
        found[vid] = item
    return found


def collect(layout, game, language, records, *, definitions=None):
    gaps = {}
    for line in _lines(records):
        vid = line["voiceId"]
        identity = (line["gap"], line.get("path"))
        if gaps.setdefault(vid, identity) != identity:
            raise ValueError(f"inconsistent gap for voice {vid}")
    if definitions is None:
        definitions = json.loads((layout.table_dir / "AudioDialog.json").read_bytes())
    for vid, (gap, path) in gaps.items():
        row = definitions.get(str(vid))
        if bool(row) != (gap != "noDefinition") or (row or {}).get("path") != path:
            raise ValueError(f"AudioDialog changed for voice {vid}")
    outer, ledger = audit_paths(layout)
    audit = json.loads(outer.read_bytes())
    for field, name in (("primaryAssets", "Persistent"), ("fallbackAssets", "StreamingAssets")):
        if Path(audit[field]).resolve() != (game / name).resolve():
            raise ValueError("voice audit VFS root differs from selected installation")
    report = wwise_package_corpus.build(outer, ledger, audit["inputSetSha256"])
    if report["status"] != "complete" or any(
            not Path(p["physicalPath"]).resolve().is_relative_to(game) for p in report["packages"]):
        raise ValueError("complete package roster under selected game root required")
    seen, external, events, banks, repeated = _scan(report, {vid & 0xffffffff for vid in gaps})
    candidates = _stem_candidates(records, definitions)
    results = {}
    for vid, (gap, path) in gaps.items():
        event = vid & 0xffffffff
        if gap == "noDefinition" and vid in candidates:
            guess = candidates[vid]
            if "candidatePath" in guess:
                key = audio_dialog_external_media_id(guess["candidatePath"], AUDIO_DUMPER_LANGUAGE_BY_CODE[language])
                guess.update(externalId=str(key), externalKeyPresent=key in external)
            results[str(vid)] = dict(guess, reason="voiceStemCandidate", eventHash=event,
                                     eventPresent=event in events)
            continue
        if not path:
            continue
        if gap == "noDirectMedia":
            key = audio_dialog_external_media_id(path, AUDIO_DUMPER_LANGUAGE_BY_CODE[language])
            if key not in external:
                results[str(vid)] = dict(reason="voiceExternalAbsent", externalId=str(key))
        elif audio_hash_generator_compute(path) == event:
            traces = events.get(event, [])
            if not traces and gap == "noVerifiedEvent":
                results[str(vid)] = dict(reason="voiceEventAbsent", eventHash=event)
            elif gap == "noEventMedia" and len(traces) == 1 and traces[0]:
                trace = traces[0]
                if trace["reason"] == "voiceEmptyPlaylist" or trace["targetId"] not in seen:
                    results[str(vid)] = dict(trace, eventHash=event)
    return dict(status="checked", packages=len(report["packages"]), banks=banks,
                excludedPackages=report["summary"]["excludedPackageCount"],
                repeatedIdsWithinBanks=repeated, inputSetSha256=report["inputSetSha256"],
                counts=dict(Counter(r["reason"] for r in results.values())), byVoice=results)
