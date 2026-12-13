"""Check voice request callsites on the current Audio operation's BodyIndex.

These are independent static call and argument checks. They admit no claim
about branch execution, active overrides, filter order or a selected voice.
The trigger-policy projection for sequence rows requires both the literal
response lookup and a compatible inlined triggerTypeId getter and lookup.
"""
from __future__ import annotations

import re
import struct

from scripts.game_data.il2cpp import protocol
from scripts.game_data.il2cpp.call_graph import loaded_literals


AUDIO = "Beyond.Gameplay.Audio."
SEQUENCE = AUDIO + "VoiceBarkProcessor+VoiceSequenceBarker"
RESPONSE = AUDIO + "VoiceResponseProcessor"
ERRORS = (ValueError, RuntimeError, IndexError, KeyError, struct.error)


def _type(index, position):
    registration = index.image.registration
    if not 0 <= position < int(registration["typesCount"]):
        raise ValueError("invalid registered type")
    va = index.pe.u64_at_va(int(registration["types"], 16) + 8 * position)
    return protocol.runtime_type_name(index.pe, index.metadata, va)


def _enum(index, name):
    rows = protocol.native_enum_members(index.metadata, index.enum_defaults, index.pe,
                                        index.image.registration, name)
    values = {str(row["id"]): row["name"] for row in rows}
    if not values or len(values) != len(rows):
        raise ValueError("empty or ambiguous " + name)
    return {"type": name, "values": values}


def _signature(index, owner, name, arity):
    md = index.metadata
    method, = (m for m in md.methods_for(index.types[owner])
               if md.string(m.name_index) == name and m.parameter_count == arity)
    return [_type(index, x.type_index) for x in md.parameters_for(method)], _type(index, method.return_type)


def _labels(index):
    result = {}
    for key, getter, enum in (("barkType", "type", "BarkType"),
                              ("barkSpeakerType", "speakerType", "BarkSpeakerType"),
                              ("barkVoType", "voType", "BarkVoType")):
        name = "Beyond.GEnums." + enum
        _, returned = _signature(index, "Beyond.Cfg.AIBarkData", "get_" + getter, 0)
        expected = "Beyond.SparkBuffer.Runtime.Wrapper.EnumArray`1<" + name + ">" if key == "barkVoType" else name
        if returned != expected:
            raise ValueError("AIBarkData." + getter + " type changed")
        result[key] = _enum(index, name)
    return result


def _calls(index, body):
    for i, row in enumerate(body.rows):
        match = re.fullmatch(r"call (0x[0-9a-f]+)", row["text"])
        if match:
            names = index.names_of(int(match[1], 16))
            if len(names) == 1:
                yield i, next(iter(names))


def _sequence_policy(index):
    args, returned = _signature(index, AUDIO + "VoiceResponseUtils", "TryGetTriggerData", 3)
    if args != ["Beyond.Cfg.ResponsiveDialogTriggerData", "int", "Beyond.GEnums.VoSpeakerType"] or returned != "bool":
        raise ValueError("unexpected trigger lookup signature")
    body = index.body(SEQUENCE, "DoBark")
    texts = [r["text"] for r in body.rows]
    calls = list(_calls(index, body))
    response, = (i for i, n in calls if n == AUDIO + "VoiceResponseUtils.TryGetResponseData")
    trigger, = (i for i, n in calls if n == AUDIO + "VoiceResponseUtils.TryGetTriggerData")
    if response < 5 or trigger < response + 10:
        raise ValueError("sequence lookup arguments missing")
    sentence = index.enum_member_id("Beyond.GEnums.VoSentenceType", "Sequence")
    speaker = index.enum_member_id("Beyond.GEnums.VoSpeakerType", "Characters")
    literal = body.rows[response - 5]
    if (not literal["text"].startswith("mov r8, [rip")
            or loaded_literals(index, int(literal["va"], 16), 7) != {"any"}
            or texts[response - 4:response] != [
                "lea rcx, [rsp+0x30]", f"mov r9d, {sentence:#x}", "mov [rsp+0x20], 0x0", "mov rdx, r15"]):
        raise ValueError("sequence response literal, output or sentence argument changed")
    getter = index.body("Beyond.Cfg.ResponsiveDialogData+ResponseData", "get_triggerTypeId")
    read, tail = [r["text"] for r in getter.rows[:2]]
    window = texts[trigger - 9:trigger]
    if (not re.fullmatch(r"mov edx, 0x[0-9a-f]+", read) or not tail.startswith("jmp 0x")
            or window[:3] != [read, "lea rcx, [rsp+0x30]", "call " + tail[4:]]
            or not window[3].startswith("mov rcx, [rip")
            or window[4:7] != ["xor r9d, r9d", f"mov r8d, {speaker:#x}", "mov edx, eax"]
            or not window[7].startswith("mov rcx, [rcx+") or not window[8].startswith("add rcx, ")):
        raise ValueError("sequence trigger ID getter or speaker argument changed")
    return {"status": "validated", "speaker": "any", "sentenceType": str(sentence),
            "speakerType": speaker, "consumer": body.symbol}


def _player_groups(index):
    """Follow both arms of the player-info comparison to the map key.

    The equality arm can live outside the function's contiguous body. Check
    its actual bytes and relative jump back to the common lookup path.
    """
    player = "Beyond.Gameplay.GamePlayer"
    info = "Beyond.Gameplay.PlayerInfoSystem"
    gender = "Proto.GENDER"
    if _signature(index, "Beyond.Gameplay.GameInstance", "get_player", 0) != ([], player):
        raise ValueError("player signature changed")
    offsets = []
    for owner, field, expected in ((player, "playerInfoSystem", info), (info, "m_gender", gender)):
        item, = (f for f in index.metadata.fields_for(index.types[owner])
                 if index.metadata.string(f.name_index) == field)
        if _type(index, item.type_index) != expected:
            raise ValueError("player field type changed")
        offsets.append(index.field_offset(owner + "::" + field))
    male = index.enum_member_id(gender, "GenMale")
    body = index.body(SEQUENCE, "DoBark")
    calls = list(_calls(index, body))
    start, = (i for i, name in calls if name == "Beyond.Gameplay.GameInstance.get_player")
    end, = (i for i, name in calls if name == "Beyond.Cfg.AudioSequenceDialogData.get_sequence")
    lookup, = (i for i, name in calls if start < i < end
               and name == "Beyond.SparkBuffer.Runtime.Wrapper.I2BeanMap`1.TryGetValue")
    rows = body.rows
    ops = [r["text"] for r in rows]
    if (lookup != start + 25 or ops[start+1] != "test rax, rax"
            or ops[start+2] != "jne " + rows[start+5]["va"]
            or ops[start+5:start+7] != [f"mov rax, [rax+{offsets[0]:#x}]", "test rax, rax"]
            or not ops[start+7].startswith("je ")
            or ops[start+8] != f"cmp [rax+{offsets[1]:#x}], {male:#x}"):
        raise ValueError("unexpected player gender check")
    branch = rows[start+9]
    if not branch["bytes"].startswith("0f 84 "):
        raise ValueError("expected equality branch")
    target = int(branch["text"].split()[1], 16)
    mov, equal, jmp, delta = struct.unpack("<BIBi", index.pe.bytes_at_va(target, 10))
    other = re.fullmatch(r"mov ebx, (0x[0-9a-f]+)", ops[start+10])
    if (mov != 0xbb or jmp != 0xe9 or target + 10 + delta != int(rows[start+11]["va"], 16)
            or not other or equal == int(other[1], 16)):
        raise ValueError("sequence group branch changed")
    # EBX is nonvolatile across calls. Both paths pass it as the integer
    # key. The out slot is the receiver of the later get_sequence.
    middle = ops[start+11:lookup-6]
    if (any(not op.startswith(("mov rcx, [rip", "cmp ", "jne ", "call ", "test ", "je ")) for op in middle)
            or ops[lookup-6] != "mov edx, ebx"
            or ops[lookup-2] != "lea r8, [rbp+0x20]"
            or any(not op.startswith(("mov r8,", "lea rcx,", "mov r9,", "lea r8,")) for op in ops[lookup-5:lookup])
            or ops[end-2] != "lea rdx, [rbp+0x20]"):
        raise ValueError("sequence group lookup changed")
    return {"field": info + ".m_gender", "equals": "GenMale", "value": male,
            "equalGroup": str(equal), "otherGroup": str(int(other[1], 16))}


def _call_groups(index):
    # Retain exact direct calls separately, including repeated stages reached
    # from different functions. No control-flow order is inferred.
    groups = {}
    for owner, method in (
        (SEQUENCE, "DoBark"), (SEQUENCE + "+RuntimeSequenceData", "UpdateFromSparkBuffer"),
        (SEQUENCE, "_PlayNextSequenceSentence"), (SEQUENCE, "_OnSequenceEnded"),
        *((RESPONSE, name) for name in ("_HandleStateCheck", "_HandleRandom", "_HandleBandLimit",
                                        "_HandleCoolDown", "_HandleSelection", "_QueueResponse")),
    ):
        try:
            body = index.body(owner, method)
            calls = sorted({name for _, name in _calls(index, body)
                            if name.startswith((AUDIO + "Voice", "Beyond.Cfg.AudioSequenceDialogData",
                                                "Beyond.RandomUtils."))})
            if calls:
                groups[body.symbol] = calls
        except ERRORS:
            continue
    return groups


def voice_routes(index):
    result = {"calls": _call_groups(index)}
    try:
        args, return_type = _signature(index, AUDIO + "VoiceResponseUtils", "TryGetResponseData", 4)
        if args != ["Beyond.Cfg.ResponsiveDialogData+ResponseData", "string", "string",
                    "Beyond.GEnums.VoSentenceType"] or return_type != "bool":
            raise ValueError("unexpected response lookup signature")
        result["sentence"] = _enum(index, args[-1])
        result["sequence"] = _sequence_policy(index)
        try:
            result["playerGroups"] = _player_groups(index)
        except ERRORS as error:
            result["playerGroupsUnavailable"] = str(error)[:200]
    except ERRORS as error:
        result["sequence"] = {"status": "unavailable", "reason": str(error)[:200]}
    try:
        result["bark"] = _labels(index)
    except ERRORS as error:
        result["barkUnavailable"] = str(error)[:200]
    for field in ("voType", "devStage"):
        try:
            _, name = _signature(index, "Beyond.Cfg.VoiceData", "get_" + field, 0)
            if not name.startswith("Beyond.GEnums."):
                raise ValueError("unexpected VoiceData getter")
            result[field] = _enum(index, name)
        except ERRORS as error:
            result[field + "Unavailable"] = str(error)[:200]
    return result
