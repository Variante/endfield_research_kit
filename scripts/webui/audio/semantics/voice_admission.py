"""Re-derive the ordinary response checks and channel comparisons.

The selected Audio operation owns the image and its entry/exit checks. These
are conditional paths through the unpatched native bodies. They cannot tell
whether a request reached a handler, which channel it got or what was audible.
"""
from __future__ import annotations

import re
import struct

from scripts.webui.audio.semantics.voice_native import AUDIO, ERRORS, RESPONSE, _enum, _signature, _type

SPEAK = AUDIO + "VoiceSpeakChannelProcessor"
VOICE = AUDIO + "VoiceContext"
CHANNEL = AUDIO + "ChannelData"
TRIGGER = "Beyond.Cfg.ResponsiveDialogTriggerData"
POSSIBLE = AUDIO + "PossibleResponses"
STATUS = AUDIO + "VoiceResponseTriggerStatusContainer"
INTERRUPT = "Beyond.GEnums.VoiceInterrputType"


def _require(ok, detail):
    if not ok:
        raise ValueError(detail)


def _field(index, owner, name, expected):
    field, = (f for f in index.metadata.fields_for(index.types[owner])
              if index.metadata.string(f.name_index) == name)
    _require(_type(index, field.type_index) == expected, name + " type")
    return index.field_offset(owner + "::" + name)


class _Body:
    """Match instruction windows and resolve branches by destination, including cold blocks."""

    def __init__(self, index, owner, name, args=None, result="void"):
        if args is None:
            args = [VOICE] if owner == SPEAK else []
        _require(_signature(index, owner, name, len(args)) == (args, result), name + " signature")
        self.index = index
        self.name = name
        body = index.body(owner, name, parameters=args)
        self.pointer = body.pointer
        self.rows = body.rows
        self.by_va = {r["va"]: r for r in index.body_with_fragments(body)}

    def match(self, start, *ops):
        for i, expected in enumerate(ops, start):
            actual = self.rows[i]["text"]
            _require(actual == expected, f"{self.name} instruction {i}: expected {expected}, got {actual}")

    def transfer(self, i, name, op="call"):
        kind, address = self.rows[i]["text"].split()
        _require(kind == op and self.index.names_of(int(address, 16)) == [name],
                 f"{self.name} instruction {i}: expected {op} {name}")

    def branch(self, i, opcode, target):
        row = self.rows[i]
        _require(row["bytes"].startswith(opcode + " ") and row["text"].split()[-1] == self.rows[target]["va"],
                 f"{self.name} branch {i} to instruction {target}")

    def follow(self, i, opcode, length):
        row = self.rows[i]
        _require(row["bytes"].startswith(opcode + " "), f"{self.name} branch {i} opcode")
        va = int(row["text"].split()[-1], 16)
        start = len(self.rows)
        self.rows = list(self.rows)
        for _ in range(length):
            item = self.by_va[hex(va)]
            self.rows.append(item)
            va += len(bytes.fromhex(item["bytes"]))
        return start

    def getter(self, i, field, skip=0):
        getter = self.index.body(TRIGGER, "get_" + field)
        read, jump = [r["text"] for r in getter.rows[:2]]
        _require(re.fullmatch("mov edx, 0x[0-9a-f]+", read) and jump.startswith("jmp "), field + " getter")
        self.match(i, read)
        self.match(i + 1 + skip, "call " + jump[4:])

    def failure(self, i, code, reason):
        self.transfer(i, RESPONSE + "._RemoveResponseQuest")
        self.match(i + 13, f"mov r9b, {code:#x}", "xor r8d, r8d", "mov [rsp+0x20], 0x0")
        kind, target = self.rows[i + 16]["text"].split()
        _require(kind == "call", reason + " callback")
        return target


def _response(index):
    current = _field(index, RESPONSE, "m_currentPossibleResponse", POSSIBLE)
    data = _field(index, POSSIBLE, "triggerData", TRIGGER)
    reason_type = RESPONSE + "+EResponseDecideReason"
    _field(index, RESPONSE, "OnResponseDecidedEvent", "System.Action`3<uint,uint," + reason_type + ">")
    reasons = {name: index.enum_member_id(reason_type, name) for name in (
        "STATE_CHECK_FAILED", "RANDOM_FAILED", "BAND_LIMIT_FAILED", "COOL_DOWN_FAILED")}
    callbacks = set()

    def failure(body, i, name):
        callbacks.add(body.failure(i, reasons[name], name))

    state = _Body(index, RESPONSE, "_HandleStateCheck")
    state.match(8, f"mov rbx, [rdi+{current:#x}]")
    state.match(14, f"lea rcx, [rbx+{data:#x}]")
    state.getter(15, "invalidStates")
    state.match(17, "test eax, eax")
    state.branch(18, "74", 23)
    state.match(21, "test [rdx+0x8], eax")
    reject = state.follow(22, "0f 85", 30)
    state.match(23, "xor edx, edx", "mov rcx, rdi")
    state.transfer(25, RESPONSE + "._HandleRandom")
    failure(state, reject + 13, "STATE_CHECK_FAILED")

    random = _Body(index, RESPONSE, "_HandleRandom")
    for i in (8, 18):
        random.match(i, f"mov rdi, [rbx+{current:#x}]")
    for i in (14, 26):
        random.match(i, f"lea rcx, [rdi+{data:#x}]")
        random.getter(i + 1, "probability")
    compare = random.rows[17]["text"]
    _require(compare.startswith("comiss xmm0, [rip"), "probability threshold")
    va = int(compare.split("=> ")[1][:-1], 16)
    threshold, = struct.unpack("<f", index.pe.bytes_at_va(va, 4))
    _require(threshold == 1.0, "probability bypass changed")
    random.branch(19, "73", 40)
    random.match(30, "movaps xmm6, xmm0")
    random.match(33, "xor edx, edx", "movaps xmm0, xmm6")
    random.transfer(35, "Beyond.RandomUtils.Dice")
    random.match(38, "test al, al")
    random.branch(39, "74", 56)
    failure(random, 67, "RANDOM_FAILED")
    band = index.enum_member_id("Beyond.GEnums.VoLimitType", "Band")
    random.match(45, f"lea rcx, [rdi+{data:#x}]")
    random.getter(46, "voLimitType")
    random.match(48, "xor edx, edx", "mov rcx, rbx", f"cmp eax, {band:#x}")
    random.branch(51, "0f 84", 88)
    for i, target in ((52, "_HandleCoolDown"), (88, "_HandleBandLimit")):
        random.match(i, "mov rdi, [rsp+0x50]", "add rsp, 0x40", "pop rbx")
        random.transfer(i + 3, RESPONSE + "." + target, "jmp")

    limit = _Body(index, RESPONSE, "_HandleBandLimit")
    limit.match(11, f"mov rcx, [rbx+{current:#x}]", "xor edx, edx")
    limit.transfer(13, STATUS + ".GetBandLimitRemain")
    limit.match(14, "test eax, eax")
    limit.branch(15, "7e", 23)
    limit.match(16, "xor edx, edx", "mov rcx, rbx")
    limit.transfer(18, RESPONSE + "._HandleCoolDown")
    failure(limit, 35, "BAND_LIMIT_FAILED")

    cooldown = _Body(index, RESPONSE, "_HandleCoolDown")
    cooldown.match(7, f"mov rcx, [rbx+{current:#x}]")
    cooldown.transfer(12, STATUS + ".GetLastTriggerTime")
    cooldown.match(14, "movaps xmm7, xmm0")
    cooldown.match(18, f"mov rdi, [rbx+{current:#x}]", "movsd xmm6, [rax+0x20]")
    cooldown.match(25, f"lea rcx, [rdi+{data:#x}]")
    cooldown.getter(26, "cdTime", skip=1)
    cooldown.match(27, "subsd xmm6, xmm7")
    cooldown.match(29, "xorps xmm1, xmm1", "cvtss2sd xmm1, xmm0", "comisd xmm1, xmm6")
    cooldown.branch(32, "77", 42)
    cooldown.match(33, "xor edx, edx", "mov rcx, rbx")
    cooldown.transfer(35, RESPONSE + "._HandleSelection")
    failure(cooldown, 54, "COOL_DOWN_FAILED")
    _require(len(callbacks) == 1, "different decision callbacks")
    return {"status": "validated", "band": band, "reasons": reasons, "probabilityBypass": threshold}


def _channel(index):
    current = _field(index, RESPONSE, "m_currentPossibleResponse", POSSIBLE)
    data = _field(index, POSSIBLE, "triggerData", TRIGGER)
    channel = _field(index, VOICE, "voiceChannel", CHANNEL)
    priority = _field(index, VOICE, "priority", "int")
    interrupt = _field(index, VOICE, "interruptType", INTERRUPT)
    tie = _field(index, VOICE, "samePriorityInterrupt", "bool")
    cd = _field(index, VOICE, "cdTime", "float")
    previous = _field(index, CHANNEL, "currentPriority", "int")
    active = _field(index, CHANNEL, "currentInterruptType", INTERRUPT)
    handle = _field(index, CHANNEL, "currentVoHandleId", "uint")
    enum = "Beyond.GEnums.VoChannelStatus"
    status = _field(index, CHANNEL, "status", enum)
    abandoned = index.enum_member_id(INTERRUPT, "Abandoned")
    enabled = index.enum_member_id(INTERRUPT, "Interruptable")
    states = _enum(index, enum)["values"]
    _require([states[str(i)] for i in range(3)] == ["Idle", "Speaking", "InChat"], "channel status values")

    # Recover the association from the inline getter and destination store,
    # independent of config field order and the coincidence of field names.
    queue = _Body(index, RESPONSE, "_QueueResponse")
    for i, field, store in (
        (167, "cdTime", f"movss [rdi+{cd:#x}], xmm0"),
        (177, "interruptType", f"mov [rdi+{interrupt:#x}], eax"),
        (187, "samePriorityInterrupt", f"mov [rdi+{tie:#x}], al"),
        (197, "priority", f"mov [rdi+{priority:#x}], eax"),
    ):
        queue.match(i - 5, f"mov rcx, [rbx+{current:#x}]", "mov rdi, [rbp+0x77]", "test rcx, rcx")
        queue.match(i - 1, f"add rcx, {data:#x}")
        queue.getter(i, field)
        queue.match(i + 2, "test rdi, rdi")
        queue.match(i + 4, store)
    queue.transfer(238, AUDIO + "VoiceRequestCache.Enqueue")

    dispatch = _Body(index, SPEAK, "_HandleSpeakChannelStatus")
    dispatch.match(6, "mov rax, [rdx]", "test rax, rax")
    dispatch.match(9, f"mov rcx, [rax+{channel:#x}]", "test rcx, rcx")
    dispatch.match(12, f"mov r8d, [rcx+{status:#x}]", "test r8d, r8d")
    dispatch.branch(14, "75", 21)
    dispatch.transfer(18, SPEAK + "._HandleChannelCdTime", "jmp")
    dispatch.match(21, "sub r8d, 0x1")
    dispatch.branch(22, "75", 29)
    dispatch.transfer(26, SPEAK + "._HandleInterrupt", "jmp")
    dispatch.match(29, "cmp r8d, 0x1")
    dispatch.branch(30, "74", 23)
    other = dispatch.follow(31, "e9", 4)
    dispatch.transfer(other + 3, SPEAK + "._DiscardVoice")

    # The idle path has independent elapsed-time checks, proved separately.
    check = _Body(index, SPEAK, "_HandleInterrupt")
    check.match(6, "mov rax, [rdx]", "test rax, rax")
    check.match(9, f"mov r9, [rax+{channel:#x}]", f"mov r11d, [rax+{interrupt:#x}]", "test r9, r9")
    check.match(13, "xor r8d, r8d", f"cmp r11d, {abandoned:#x}", "mov ecx, r8d", "mov eax, r8d",
                "setne cl", f"cmp [r9+{active:#x}], {abandoned:#x}", "cmove eax, ecx",
                f"cmp r11d, {enabled:#x}", "mov rcx, r10", "sete r8b")
    # The small shared decoder currently splits 'or eax, r8d'. Require the
    # instruction bytes between SETE and JNE, never infer from their proximity.
    begin = int(check.rows[22]["va"], 16) + len(bytes.fromhex(check.rows[22]["bytes"]))
    end = int(check.rows[26]["va"], 16)
    _require(end - begin == 3 and index.pe.bytes_at_va(begin, 3) == b"\x41\x0b\xc0", "interrupt OR")
    check.branch(26, "75", 35)
    check.match(27, "mov rdx, [rdx]", "xor r8d, r8d", "add rsp, 0x28")
    check.transfer(30, SPEAK + "._DiscardVoice", "jmp")
    check.match(35, "xor r8d, r8d", "add rsp, 0x28")
    check.transfer(37, SPEAK + "._HandlePriority", "jmp")

    compare = _Body(index, SPEAK, "_HandlePriority")
    compare.match(6, "mov rbx, rdx")
    compare.match(16, "mov rax, [rbx]", "test rax, rax")
    compare.branch(18, "75", 21)
    compare.match(21, f"mov rcx, [rax+{channel:#x}]", "test rcx, rcx")
    read = f"mov edx, [rcx+{previous:#x}]"
    cmp = f"cmp edx, [rax+{priority:#x}]"
    compare.match(24, read, "test rax, rax")
    compare.match(27, cmp)
    cold = compare.follow(28, "0f 8d", 12)
    compare.match(cold, f"cmp [rax+{tie:#x}], 0x0")
    compare.branch(cold + 1, "74", cold + 8)
    compare.match(cold + 2, read, cmp)
    compare.branch(cold + 4, "75", cold + 8)
    compare.match(cold + 5, "test rax, rax")
    compare.branch(cold + 6, "0f 84", 19)
    compare.branch(cold + 7, "e9", 29)
    compare.transfer(cold + 11, SPEAK + "._DiscardVoice")
    compare.match(29, "test rcx, rcx")
    compare.match(31, f"mov edi, [rcx+{handle:#x}]")
    compare.match(38, "mov ecx, edi")
    compare.transfer(39, AUDIO + "VoicePlayer.StopVoice")
    compare.match(40, "mov rdx, [rbx]", "xor r8d, r8d", "mov rcx, rsi")
    compare.transfer(43, SPEAK + "._PlayVoice")
    return {"status": "validated", "interruptable": enabled, "abandoned": abandoned, "states": states}


def _idle(index):
    channel = _field(index, VOICE, "voiceChannel", CHANNEL)
    cd = _field(index, VOICE, "cdTime", "float")
    vid = _field(index, VOICE, "voId", "int")
    channel_cd = _field(index, CHANNEL, "cdTime", "float")
    last = _field(index, CHANNEL, "lastPlayTime", "double")

    def float_conversion(body, i):
        # cvtps2pd xmm0, xmm0 may be split by the small decoder.
        begin = int(body.rows[i]["va"], 16)
        end = int(body.rows[i + 3]["va"], 16)
        _require(end - begin == 3 and index.pe.bytes_at_va(begin, 3) == b"\x0f\x5a\xc0",
                 body.name + " cooldown conversion")

    group = _Body(index, SPEAK, "_HandleChannelCdTime")
    group.match(13, "movsd xmm1, [rax+0x20]", "mov rax, [rbx]", "test rax, rax")
    group.match(17, f"mov rdx, [rax+{channel:#x}]", "test rdx, rdx")
    group.match(20, f"movss xmm0, [rdx+{channel_cd:#x}]", f"subsd xmm1, [rdx+{last:#x}]")
    float_conversion(group, 22)
    group.match(25, "xor r8d, r8d", "mov rdx, rbx", "comisd xmm0, xmm1", "mov rcx, rdi")
    group.branch(29, "77", 35)
    group.transfer(30, SPEAK + "._HandleVoiceCdTime")
    group.transfer(38, SPEAK + "._HandleInterrupt", "jmp")

    voice = _Body(index, SPEAK, "_HandleVoiceCdTime")
    voice.match(9, "mov rax, [rdx]", "xorps xmm0, xmm0", "movsd [rsp+0x48], xmm0")
    voice.match(14, f"movss xmm1, [rax+{cd:#x}]", "comiss xmm1, xmm0")
    voice.branch(16, "72", 48)
    voice.match(22, "mov rax, [rbx]")
    voice.match(28, "lea r8, [rsp+0x48]", f"mov edx, [rax+{vid:#x}]")
    voice.transfer(30, "System.Collections.Generic.Dictionary`2.TryGetValue")
    voice.match(31, "test al, al")
    voice.branch(32, "74", 48)
    voice.match(37, "movsd xmm1, [rax+0x20]", "mov rax, [rbx]", "test rax, rax")
    voice.match(41, f"movss xmm0, [rax+{cd:#x}]", "subsd xmm1, [rsp+0x48]")
    float_conversion(voice, 43)
    voice.match(46, "comisd xmm0, xmm1")
    voice.branch(47, "77", 62)
    voice.transfer(51, SPEAK + "._PlayVoice")
    voice.transfer(68, SPEAK + "._HandleInterrupt", "jmp")
    return {"status": "validated"}


def response_lookup(index):
    """Check the ordinary queued request, both lookups and their common rejection."""
    try:
        ctx = AUDIO + "ResponseContext"
        utils = AUDIO + "VoiceResponseUtils"
        speaker, sentence = "Beyond.GEnums.VoSpeakerType", "Beyond.GEnums.VoSentenceType"
        data = "Beyond.Cfg.ResponsiveDialogData+ResponseData"
        kind = _field(index, ctx, "speakerType", speaker)
        key = _field(index, ctx, "triggerKey", "string")
        who = _field(index, ctx, "speakerId", "string")
        sent = _field(index, ctx, "sentenceType", sentence)
        blocked = _field(index, ctx, "blockedByRuntimeRule", "bool")
        send = _Body(index, RESPONSE, "Response", ["string", "ulong", "string", speaker, sentence], "uint")
        send.match(1, "push rdi", "push r14", "push r15", "sub rsp, 0x50")
        send.match(7, "mov r14d, r9d", "mov rdi, r8")
        send.transfer(25, AUDIO + "VoiceTriggerRuntimeRuleUtils.TryRoute")
        send.match(28, "mov rbp, [rsp+0x40]")
        send.match(33, "xor r8b, r8b", "mov eax, [rsp+0x90]", "mov r9, r15",
                   "mov [rsp+0x38], r12", "mov rdx, rbp", "mov [rsp+0x30], eax",
                   "mov rcx, rsi", "mov [rsp+0x28], r14d", "mov [rsp+0x20], rdi")
        queue = _Body(index, AUDIO + "VoiceResponseContainer", "QueueRequest",
                      ["string", "string", "bool", "ulong", "string", speaker, sentence], "uint")
        send.match(42, f"call {queue.pointer:#x}")
        queue.match(1, "push r12", "push r14", "push r15", "sub rsp, 0x50")
        queue.match(7, "movzx r14d, r8b", "mov r15, rdx")
        queue.match(22, "mov rdi, [rsp+0x90]")
        queue.match(60, "mov eax, [rsp+0xa0]")
        queue.match(62, f"mov [r9+{sent:#x}], eax")
        queue.match(66, f"mov [r9+{key:#x}], r15")
        queue.match(69, f"mov [r9+{blocked:#x}], r14b", f"mov [r9+{who:#x}], rdi")
        queue.match(72, "mov r10d, [rsp+0x98]")
        queue.match(76, f"mov [r9+{kind:#x}], r10d")

        response = _Body(index, utils, "TryGetResponseData", [data, "string", "string", sentence], "bool")
        response.match(6, "mov edi, r9d", "mov rsi, rdx")
        response.match(20, "mov rcx, r8")
        response.transfer(23, AUDIO + "VoiceUtilsInternal.GetMappedSpeakerName")
        response.match(25, "mov rbp, rax")
        response.match(36, "mov edx, edi")
        response.transfer(47, "Beyond.Cfg.ResponsiveDialogSpeakerMap.get_speakers")
        response.match(50, "mov rdx, rbp")
        response.transfer(71, "Beyond.Cfg.ResponsiveDialogData.get_triggers")
        response.match(75, "mov rdx, rsi")

        policy = _Body(index, utils, "TryGetTriggerData", [TRIGGER, "int", speaker], "bool")
        policy.match(6, "mov edi, r8d", "mov esi, edx")
        policy.match(29, "mov edx, edi")
        policy.transfer(40, "Beyond.Cfg.ResponsiveTriggerTypeData.get_triggerTypes")
        policy.match(44, "mov edx, esi")
        for body, reads, miss, done in ((response, [(38, "I"), (62, "S"), (86, "S")], 97, 90),
                                        (policy, [(31, "I"), (55, "I")], 71, 59)):
            for pos, key_type in reads:
                body.transfer(pos, f"Beyond.SparkBuffer.Runtime.Wrapper.{key_type}2BeanMap`1.TryGetValue")
                body.match(pos + 1, "test al, al")
                body.branch(pos + 2, "74" if pos == done - 4 else "0f 84", miss)
            body.match(done - 1, "mov al, 0x1")
            body.match(miss, "xor al, al")
            body.branch(miss + 1, "eb", done)

        resolve = _Body(index, RESPONSE, "_ResolveTrigger", [ctx])
        resolve.match(7, "mov rbx, rdx")
        resolve.match(22, f"cmp [rdx+{blocked:#x}], cl")
        resolve.match(25, f"mov rdx, [rdx+{key:#x}]", f"mov r8, [rbx+{who:#x}]",
                      f"mov esi, [rbx+{kind:#x}]", f"mov r9d, [rbx+{sent:#x}]")
        resolve.match(32, "lea rcx, [rbp-0x41]", "mov [rsp+0x20], r14",
                      f"call {response.pointer:#x}", "test al, al")
        resolve.branch(36, "0f 84", 101)
        read, jump = [r["text"] for r in index.body(data, "get_triggerTypeId").rows[:2]]
        _require(read.startswith("mov edx, ") and jump.startswith("jmp "), "trigger ID getter")
        resolve.match(40, read, "lea rcx, [rbp-0x41]", "call " + jump[4:], "xor r9d, r9d",
                      "lea rcx, [rbp-0x59]", "mov r8d, esi", "mov edx, eax",
                      f"call {policy.pointer:#x}", "test al, al")
        resolve.branch(49, "0f 84", 108)
        _require(not any(r["text"].startswith(("j", "call", "ret")) for r in resolve.rows[101:108]),
                 "response miss does not reach policy miss")
        resolve.match(109, f"mov edi, [rbx+{_field(index, ctx, 'requestId', 'uint'):#x}]")
        resolve.match(113, "mov ecx, edi")
        resolve.transfer(114, RESPONSE + "._RemoveResponseQuest")
        return {"status": "validated", "policy": "requestSpeakerType", "onMiss": "removeRequest"}
    except ERRORS as exc:
        return {"status": "unavailable", "reason": str(exc)[:180]}


def delay_queue(index):
    """Prove the positive-delay branch, heap deadline and future-time guard."""
    try:
        container = AUDIO + "VoiceResponseContainer"
        resolve = index.body(RESPONSE, "_ResolveTrigger")
        queue = index.body(container, "QueueDelayRequest")
        drain = index.body(container, "ResolveDelayingRequests")
        getter = index.body(TRIGGER, "get_delay")
        read, jump = [r["text"] for r in getter.rows[:2]]
        _require(_signature(index, TRIGGER, "get_delay", 0) == ([], "float")
                 and read.startswith("mov edx, ") and jump.startswith("jmp "), "delay getter")
        call = "call " + jump[4:]
        before, push, pop = ([r["text"] for r in b.rows] for b in (resolve, queue, drain))
        i, = (i for i, s in enumerate(before) if s == call and before[i-2] == read)
        _require(before[i+1:i+3] == ["xorps xmm1, xmm1", "comiss xmm0, xmm1"]
                 and resolve.rows[i+3]["bytes"].startswith("0f 87 "), "positive delay branch")
        cold = {r["va"]: r for r in index.body_with_fragments(resolve)}
        va = int(before[i+3].split()[-1], 16)
        for _ in range(32):
            row = cold[hex(va)]
            if row["text"] == f"call {queue.pointer:#x}":
                break
            _require(not row["text"].startswith(("ret", "jmp ")), "delay path ended before queue")
            va += len(bytes.fromhex(row["bytes"]))
        else:
            raise ValueError("delay queue transfer missing")
        j, = (j for j, s in enumerate(push) if s == call and push[j-2] == read)
        _require(push[j+2] == "movaps xmm6, xmm0" and push[j+3].startswith("call ")
                 and push[j+7:j+9] == ["cvtss2sd xmm0, xmm6", "addsd xmm0, [rax+0x20]"]
                 and push[j+10] == "movsd [rbx+0x30], xmm0", "delay deadline")
        _require(push[j+1].split("=>")[-1] == pop[21].split("=>")[-1]
                 and push[j+3] == pop[22] and pop[25] == "movsd xmm6, [rax+0x20]"
                 and pop[58:60] == ["movsd xmm0, [rax+0x30]", "comisd xmm0, xmm6"]
                 and drain.rows[60]["bytes"].startswith("0f 87 ")
                 and pop[60].split()[-1] == drain.rows[14]["va"]
                 and pop[18] == "ret", "delay heap clock comparison")
        _require(push[163] == "mov rdx, rbx" and push[164].startswith("call ")
                 and pop[54].startswith("call ") and pop[73].startswith("call "), "delay heap operations")
        for op, name in ((push[164], "Push"), (pop[54], "Peek"), (pop[73], "Pop")):
            _require(index.names_of(int(op.split()[-1], 16)) == ["Beyond.Heap`1." + name], "heap " + name)
        return {"status": "validated", "positiveDelay": "deferUntilDeadline"}
    except ERRORS as exc:
        return {"status": "unavailable", "reason": str(exc)[:180]}


def admission_checks(index):
    """Withhold only the affected comparison when its checks no longer hold."""
    checks = {}
    for name, derive in (("response", _response), ("channel", _channel), ("idle", _idle)):
        try:
            checks[name] = derive(index)
        except ERRORS as error:
            checks[name] = {"status": "unavailable", "reason": str(error)[:200]}
    return checks
