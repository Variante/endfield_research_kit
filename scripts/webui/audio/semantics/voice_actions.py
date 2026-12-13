"""Stored skill timelines for voice research. No inferred Event ownership."""
from __future__ import annotations

from collections import defaultdict
import hashlib
from pathlib import Path
import re
import struct

from scripts.game_data.monobehaviour import enemy_template
from scripts.game_data.il2cpp.body_claims import BodyIndex
from scripts.game_data.il2cpp.native_image import open_native_image
from scripts.game_data.memorypack.skill_timeline_current_sequence import (
    decode_current_skill_prefix, encoded_tag,
)
from scripts.game_data.skill_timeline_current_sequence_native import current_sequence
from scripts.game_data.string_pool import StringPool
from scripts.webui.audio.semantics.voice_admission import _field, delay_queue, response_lookup
from scripts.webui.audio.semantics.voice_native import _calls, _enum, _signature, _type, ERRORS

ACTION = "Beyond.Gameplay.Core.VoiceTriggerAction"
DATA = ACTION + "+VoiceTriggerActionData"
TIMELINE = "Beyond.Gameplay.Core.TimelineAction"


def _consumer(index):
    body = index.body(ACTION, "ExecuteInternal")
    calls = list(_calls(index, body))
    lock, = (i for i, name in calls if name == "Beyond.Gameplay.Core.BattleTargetWrapper.Lock")
    post, = (i for i, name in calls if name == "Beyond.Gameplay.Audio.VoiceManager.ResponseOnEntity")
    register, = (i for i, name in calls if name == "Beyond.Gameplay.Audio.AudioPlaybackLifecycleSystem.RegisterVoiceResponse")
    text = [row["text"] for row in body.rows]
    key = index.field_offset(DATA + "::_triggerKey")
    speaker = index.field_offset(DATA + "::_speakerType")
    if not (0 <= lock < post - 15 < post < register
            and text[post - 15] == f"mov rdx, [rax+{key:#x}]"
            and text[post - 6] == f"mov r10d, [rax+{speaker:#x}]"
            and text[post - 2] == "mov [rsp+0x20], r10d"
            and text[post - 18] == text[post - 7]
            and re.fullmatch(r"mov rax, \[rsi\+0x[0-9a-f]+\]", text[post - 7])):
        raise ValueError("voice action argument flow changed")

    # The small instruction window is anchored on named frame loads and
    # Single stores. Resolve both RIP-relative divisors on this opened image.
    convert = index.body(TIMELINE + "+TimelineActionData", "ToAction")
    start, end = (index.field_offset(TIMELINE + "+TimelineActionData::_" + k + "Frame")
                  for k in ("start", "end"))
    first, last = (index.field_offset(TIMELINE + "::<" + k + "Time>k__BackingField")
                   for k in ("start", "end"))
    code = index.pe.bytes_at_va(convert.pointer, 200)
    load = b"\x8b\x4f" + bytes([start]) + b"\x48\x8b\xd8\x8b\x57" + bytes([end])
    store = b"\xf3\x0f\x11\x53" + bytes([first]) + b"\xf3\x0f\x11\x4b" + bytes([last])
    pattern = (re.escape(load) + rb"\x4c\x8b\x4f.\x48\x85\xc0\x74.\x48\x8b\x05...."
               rb"\x66\x0f\x6e\xca\x66\x0f\x6e\xd1\x0f\x5b\xc9\x4c\x8b\x40.\x0f\x5b\xd2"
               rb"\xf3\x0f\x5e\x0d(....)\xf3\x0f\x5e\x15(....)"
               rb"\x4d\x85\xc0\x0f\x85....\x89\x4b.\x48\x8d\x4b." + re.escape(store))
    match, = re.finditer(pattern, code, re.DOTALL)
    rates = []
    for n in (1, 2):
        address = convert.pointer + match.end(n) + struct.unpack("<i", match[n])[0]
        rates.append(struct.unpack("<f", index.pe.bytes_at_va(address, 4))[0])
    if not 0 < rates[0] == rates[1] < 1000:
        raise ValueError("invalid timeline divisors")
    return {"status": "validated", "framesPerSecond": rates[0]}



def checked_template_route(native, previous):
    if not (native.validated and native.gate_verified and native.gameassembly_path and native.metadata_path):
        raise ValueError("Missing or mismatched native inputs for voice template route")
    index = BodyIndex(open_native_image(native.gameassembly_path, native.metadata_path))
    if _consumer(index) != previous:
        raise ValueError("Skill consumer changed. Refresh voice rules first.")
    route = template_route(index)
    if route["status"] != "validated":
        raise ValueError(f"Voice template route unavailable: {route['reason']}")
    return route


def template_route(index):
    """Verify the unpatched skill speaker argument independently of any template match."""
    core = "Beyond.Gameplay.Core."
    game = "Beyond.Gameplay."
    voice = game + "Audio.VoiceManager"
    entity = core + "Entity"
    speaker = "Beyond.GEnums.VoSpeakerType"
    try:
        def require(test, detail):
            if not test:
                raise ValueError("voice template route: " + detail)

        def parent(cls, expected):
            require(_type(index, index.types[cls].parent_index) == expected, cls + " base")

        parent(core + "AbilitySystem", core + "TickComponent")
        parent(core + "TickComponent", core + "BaseComponent")
        parent(game + "EntityTemplateData", game + "BaseTemplateData")
        parent(game + "BaseTemplateData", game + "GameDataWithId")
        owner = _field(index, core + "BaseComponent", "<entity>k__BackingField", entity)
        template = _field(index, entity, "<templateData>k__BackingField", game + "EntityTemplateData")
        template_id = _field(index, game + "GameDataWithId", "id", "string")
        require(_signature(index, core + "BattleTargetWrapper", "Lock", 0) ==
                ([], core + "AbilitySystem"), "Lock result")
        params = ["string", entity, "string", speaker]
        require(_signature(index, voice, "ResponseOnEntity", 4) == (params, "uint"), "overload")
        body = index.body(ACTION, "ExecuteInternal")
        calls = list(_calls(index, body))
        lock, = (i for i, name in calls if name == core + "BattleTargetWrapper.Lock")
        post, = (i for i, name in calls if name == voice + ".ResponseOnEntity")
        rows = [row["text"] for row in body.rows]
        callee = index.body(voice, "ResponseOnEntity", parameters=params)
        require(rows[post] == f"call {callee.pointer:#x}", "explicit speaker overload")
        require(post - lock == 30 and rows[lock + 1:lock + 3] == ["mov r14, rax", "test rax, rax"]
                and not any("r14" in s for s in rows[lock + 3:post - 14]), "locked ability")
        require(rows[post - 14] == f"mov rax, [r14+{owner:#x}]"
                and rows[post - 11] == f"mov rax, [rax+{template:#x}]"
                and rows[post - 8] == f"mov r9, [rax+{template_id:#x}]"
                and rows[post - 1] == f"mov r8, [r14+{owner:#x}]"
                and all(rows[i] == "test rax, rax" and rows[i+1].startswith("jcc ")
                        for i in (post - 13, post - 10))
                and not any("r9" in s or "call " in s for s in rows[post - 7:post]),
                "entity template id load")
        # The four-argument overload supplies the OneShot sentence itself.
        seq = _enum(index, "Beyond.GEnums.VoSentenceType")
        require(seq["values"].get("1") == "OneShot", "sentence type")
        response, = (i for i, name in _calls(index, callee)
                     if name == game + "Audio.VoiceResponseProcessor.Response")
        text = [r["text"] for r in callee.rows]
        require(_signature(index, game + "Audio.VoiceResponseProcessor", "Response", 5) ==
                (["string", "ulong", "string", speaker, seq["type"]], "uint"), "processor signature")
        require(text[2:4] == ["push rdi", "sub rsp, 0x40"] and text[7] == "mov rdi, r9"
                and not any("rdi" in s or "rsp," in s for s in text[8:response - 6])
                and text[response - 6:response] == [
                    "mov r9d, [rsp+0x70]", "mov r8, rdi", "mov [rsp+0x28], 0x0",
                    "mov rdx, rbx", "mov rcx, rsi", "mov [rsp+0x20], 0x1"],
                "OneShot forwarding")
        try:
            enemy = enemy_template.validate_layout(index)
        except ERRORS as exc:
            enemy = {"status": "unavailable", "reason": str(exc)[:180]}
        return {"status": "validated", "enemyLayout": enemy, "lookup": response_lookup(index),
                "speaker": "lockedEntityTemplateId", "sentence": "OneShot",
                "delayQueue": delay_queue(index)}
    except ERRORS as exc:
        return {"status": "unavailable", "reason": str(exc)[:180]}


def _actions(raw, decoded, op):
    """Project only explicit named fields and parser-owned spans at physical EOF."""
    if not decoded["wholeSkillDataExact"] or decoded["parserCursor"] != len(raw):
        raise ValueError("incomplete skill")
    records = decoded["records"]
    pools = {(r["start"], r["end"]): r["poolIndex"] for r in records if "poolIndex" in r}
    for row in records:
        if (row["kind"] != "current-named-record" or row["typeName"] != DATA
                or row["unionFamily"] != "AbilityActionData"):
            continue
        fields = {f["fieldName"]: (f["start"], f["end"]) for f in row["fields"]}

        def scalar(span, size=4):
            start, end = span
            if end - start != size or not 0 <= start < end <= len(raw):
                raise ValueError("unexpected voice field extent")
            return int.from_bytes(raw[start:end], "little", signed=True)

        key = op.pool_index(pools[fields["_triggerKey"]])
        if not isinstance(key, str) or not key:
            continue
        action = dict(trigger=key, speakerType=scalar(fields["_speakerType"]),
                      offset=row["unionStart"], enabled=scalar(fields["isEnable"], 1) == 1,
                      seekMs=scalar(fields["_jumpToWhenPlayMs"]))
        parents = [p for p in records if p["kind"] in ("union", "sequence", "timeline-record")
                   and p["start"] < row["unionStart"] and row["end"] <= p["end"]]
        if sorted(p["kind"] for p in parents) != ["sequence", "timeline-record"]:
            yield dict(action, scope="nested")
            continue
        timeline, = (p for p in parents if p["kind"] == "timeline-record")
        spans = defaultdict(list)
        for r in decoded["byteRanges"]:
            if timeline["start"] <= r["start"] < r["end"] <= timeline["end"]:
                spans[r["kind"]].append((r["start"], r["end"]))

        def read(name, size=4):
            span, = spans[name]
            return scalar(span, size)

        start, end = read("timeline-start-frame"), read("timeline-end-frame")
        yield dict(action, startFrame=start, endFrame=end,
                   guard=bool(read("sequence-guard-flag", 1)),
                   mainCharacter=bool(read("sequence-main-character-flag", 1)),
                   scope="timeline" if 0 <= start <= end else "reversed")


def _link(skill, actions, by_trigger):
    for action in actions:
        # The namespace is a search aid. Only the live target lock selects
        # an entity. Do not emit authored Event edges from this association.
        matches = [v["id"] for v in by_trigger[action["speakerType"], action["trigger"]]
                   if skill.startswith(v["speaker"] + "_")]
        if len(matches) == 1:
            action["candidate"] = matches[0]
    return sorted(actions, key=lambda a: (a.get("startFrame", float("inf")), a["offset"]))


def skill_actions(root: Path, game: Path, index, voices):
    if not (root / "SkillData").is_dir() or not (root / "StringPool").is_dir():
        return {"status": "missing"}
    try:
        consumer = _consumer(index)
    except ERRORS as exc:
        consumer = {"status": "unavailable", "reason": str(exc)[:180]}
    by_trigger = defaultdict(list)
    for v in voices:
        if "1" in v["sentenceTypes"] and v["speaker"]:
            by_trigger[v["speakerType"], v["trigger"]].append(v)
    paths = sorted((root / "SkillData").glob("*.json"))
    snapshots = {}
    skills = {}
    failed = []
    with current_sequence(game_root=game, strings=StringPool(root / "StringPool")) as op:
        # A byte match only shortlists inputs. Positive records always need
        # the complete current root, owning union and named pooled key.
        tag, = (encoded_tag(k) for (family, k), route in op.routes.items()
                if family == "AbilityActionData" and route["wrappedType"] == DATA)
        for path in paths:
            raw = path.read_bytes()
            snapshots[path] = hashlib.sha256(raw).digest()
            if tag not in raw:
                continue
            parsed = decode_current_skill_prefix(raw, operation=op, source=str(path))
            if not parsed["wholeSkillDataExact"] or parsed["parserCursor"] != len(raw):
                failed.append({"skill": path.stem, "reason": str(parsed["stopReason"])[:180]})
                continue
            actions = _link(path.stem, list(_actions(raw, parsed, op)), by_trigger)
            if actions:
                skills[path.stem] = actions
        if paths != sorted((root / "SkillData").glob("*.json")):
            raise ValueError("Voice skill roster changed during publication")
        for path, digest in snapshots.items():
            if hashlib.sha256(path.read_bytes()).digest() != digest:
                raise ValueError(f"Voice skill changed during publication: {path}")
    return {"status": "partial" if failed else "checked", "consumer": consumer,
            "skills": skills, "unsupported": failed}
