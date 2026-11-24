"""Re-derive the managed audio callsite catalog on the installed build by name.

``scripts/game_data/contracts/audio_native.json``
(``endfield.audio-native-catalog.v3``) records, for each Wwise Event literal,
the managed method that plays it, how the literal reaches the call, and the
playback path, by type and method name only. Every build field (method index,
token, address, offset, body hash) is present as ``null``: the loader refuses a
contract that carries one, so no value of the reviewed build can leak into a
published row. This module re-checks every row on whichever build the gate
measured and publishes only the rows whose claims still hold, with that build's
addresses; there is no pinned build and no unverified shortcut:

* the consumer method resolves by type and method name;
* the literal is loaded by the consumer itself (its body, split-off ``.pdata``
  fragments or unnamed helpers), by a named method the consumer reaches, or --
  for a selector row -- by an initializer of the selector's type while the
  consumer reads the selector field;
* the playback sink (or the switch method, for custom-state rows) is called by
  the consumer or a method it reaches.

A row that fails a claim is withheld with the reason; it needs a fresh reading,
not a looser check. Instruction addresses that cannot be re-derived by name are
left empty rather than carried over. The reviewed prose beside a row (trigger
role, branch condition) is a reading of the previous build; a verified row
proves the literal and the playback path, not that prose.

Every operation re-proves the catalog against its selected native pair. A
report records the evaluation and is never reused as proof. Audio shares one
explicit lexical operation; standalone callers evaluate afresh.

The same by-name re-derivation covers the contract's other routes:
SwitchAudioCustomState callsites and voice-response
triggers, the AnimatorMono, enemy voice-action and AI-bark routes, the Wwise
music state groups (setter, enum members from the installed metadata, and
each callsite that still loads its value and calls the setter), and the
native selector setters. The selector catalog once published the music
setters and selector callsites with no build gate at all; with no measured
build it carries no native field. ModelView routes re-derive the same way:
the consumer must still call each target, and a target whose owner changed
(the handler registry moved into ``ModelAnimatorContext``) is an explicit
reviewed re-reading in ``_MODEL_VIEW_TARGET_CANDIDATES``, not a loosened
check.

Runtime-system anchors (``runtimeAnchors``) publish a method only when its
exact type and name resolve to one pointer and each listed ``calls`` /
``loadsImmediates`` claim holds on that body; an ambiguous name (two
overload pointers) is withheld with the reason.

The dialog lifecycle route (``dialogLifecycle``) proves that the consumer's
dialog entry method reads every ``AudioDialogCustomEventData`` lifecycle array
and passes the row to its event-data setter, and publishes the shared cinematic
phase handlers whose own call claims hold. The handlers serve dialog, cutscene,
FMV and level-sequence alike, so which one consumes which lifecycle array is
``pendingReview``; a row names the entry method, never a per-phase handler.

Music transition registrations are read from each ``RegisterTransitionAction``
call's own arguments (state mask, enter/leave, action order, delegate target).
On the current build every state registers an ``_OnEnter*``/``_OnLeave*``
pair, and none matches the reviewed pairing, which the previous build can no
longer confirm. Playback call chains stay withheld: their links include
delegate callbacks and native engine stages a call-graph check cannot prove,
and sibling entry points are listed as sequential stages, not a chain. The
contract keeps them under ``pendingReview`` (names, prose relations and the
runtime systems they belong to, no address); the runtime model publishes only
their ids and that status.
Authored and HIRC evidence is unaffected by any withheld row.
"""
from __future__ import annotations

import bisect
import copy
import functools
import hashlib
import json
import re
import struct
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Iterable, Mapping

from scripts.common import check_installed_native_inputs, write_canonical_json
from scripts.repo_paths import REPO_ROOT
from scripts.game_data.contracts import CONTRACTS_DIR

SCHEMA = "audioNativeCallsiteRederivation.v1"
DEFAULT_REPORT = REPO_ROOT / "reports" / "audio" / "native_callsite_rederivation.json"
CURRENT_PROGRAMS = CONTRACTS_DIR / "audio_current_callsite_programs.json"
CATALOG_CONTRACT = CONTRACTS_DIR / "audio_native.json"
CATALOG_SCHEMA = "endfield.audio-native-catalog.v3"
MAX_HELPER_BYTES = 0x800
INITIALIZER_METHODS = (".ctor", ".cctor", "_Init", "Init", "Setup", "Awake", "OnValidate")
_BRANCH = re.compile(r"(?:call|jmp|j[a-z]{1,3}|jcc) 0x([0-9a-f]+)$")
_CALL = re.compile(r"call 0x([0-9a-f]+)$")
# Addresses the verifier re-derives; every other ``*Va`` field of a verified row
# is cleared, because it belongs to the build the row was reviewed on.
_REDERIVED_ADDRESSES = ("methodVa", "literalLoadVa", "playbackCallVa", "playbackSinkVa",
                        "switchMethodVa", "playbackHashCallVa")


def _full(type_name: str, method: str) -> str:
    return f"{type_name}.{method}"


def _split(full: str) -> tuple[str, str]:
    """``Type.Method`` apart, keeping ``.ctor``/``.cctor`` whole."""
    for constructor in (".cctor", ".ctor"):
        if full.endswith("." + constructor):
            return full[: -len(constructor) - 1], constructor
    type_name, _, method = full.rpartition(".")
    return type_name, method


class _Build:
    """Name-addressed bodies plus every audio literal load, for one build."""

    def __init__(self, index: Any) -> None:
        self.index = index
        self.starts = index.sorted_pointers
        self.loads = self._literal_loads()
        self._calls: dict[str, list[tuple[int, list[str]]]] = {}
        # Split-off cold paths belong to the function whose chained unwind info
        # they carry (``BodyIndex.chained_fragments``).
        self.fragments = index.chained_fragments
        self.fragment_owner = {
            fragment: owner for owner, spans in self.fragments.items() for fragment, _size in spans
        }
        self.function_starts = sorted(index.extents)

    def owner_of(self, va: int) -> int | None:
        """The function start that owns ``va``, through chained fragments."""
        position = bisect.bisect_right(self.function_starts, va) - 1
        if position < 0:
            return None
        start = self.function_starts[position]
        if va >= self.index.extents[start]:
            return None
        return self.fragment_owner.get(start, start)

    def literal_at(self, cell: int) -> str | None:
        pe, metadata = self.index.pe, self.index.metadata
        literal_section = metadata.sections["stringLiteral"]
        data_section = metadata.sections["stringLiteralData"]
        try:
            word = pe.u64_at_va(cell)
        except (ValueError, IndexError, struct.error):
            return None
        if word > 0xFFFFFFFF or not word & 1 or word >> 29 != 5:
            return None
        literal_index = (word >> 1) & 0x0FFFFFFF
        if literal_index >= literal_section.size // 8:
            return None
        length, start = struct.unpack_from("<ii", metadata.buf, literal_section.offset + literal_index * 8)
        if not 0 <= start <= start + length <= data_section.size:
            return None
        return metadata.buf[data_section.offset + start:data_section.offset + start + length].decode("utf-8", "replace").lower()

    def _literal_loads(self) -> dict[str, list[int]]:
        """``literal -> [instruction VA]`` for every ``mov r64, [rip+cell]`` of a string literal."""
        pe = self.index.pe
        pattern = re.compile(rb"[\x48\x4c]\x8b[\x05\x0d\x15\x1d\x25\x2d\x35\x3d]")
        loads: dict[str, list[int]] = defaultdict(list)
        for section in pe.sections:
            if section["name"] not in (".text", "il2cpp"):
                continue
            base = pe.image_base + section["virtualAddress"]
            raw = bytes(pe.buf[section["rawPointer"]:section["rawPointer"] + section["rawSize"]])
            for match in pattern.finditer(raw):
                offset = match.start()
                if offset + 7 > len(raw):
                    continue
                cell = base + offset + 7 + struct.unpack_from("<i", raw, offset + 3)[0]
                literal = self.literal_at(cell)
                if literal is not None:
                    loads[literal].append(base + offset)
        return loads

    def spans(self, full: str) -> list[tuple[int, int]]:
        """Every overload body of ``full`` with its fragments and unnamed helpers."""
        spans: list[tuple[int, int]] = []
        type_name, method = _split(full)
        for body in self.index.overload_bodies(type_name, method):
            spans.append((body.pointer, body.size))
            spans.extend(self.fragments.get(body.pointer, ()))
            for row in body.rows:
                match = _BRANCH.search(str(row.get("text") or ""))
                if not match:
                    continue
                target = int(match.group(1), 16)
                if body.pointer <= target < body.pointer + body.size or target in self.index.names_by_pointer:
                    continue
                if target in self.index.extents and self.index.extents[target] - target <= MAX_HELPER_BYTES:
                    spans.append((target, self.index.extents[target] - target))
        return spans

    def calls(self, full: str) -> list[tuple[int, list[str]]]:
        """``(call VA, callee names)`` across ``full``'s spans; unnamed helpers expose their callees."""
        if full in self._calls:
            return self._calls[full]
        found: list[tuple[int, list[str]]] = []
        for start, size in self.spans(full):
            for row in self.index._decode(start, size):
                match = _CALL.search(str(row.get("text") or ""))
                if not match:
                    continue
                target = int(match.group(1), 16)
                names = self.index.names_of(target)
                if not names and target in self.index.extents and self.index.extents[target] - target <= MAX_HELPER_BYTES:
                    names = sorted({name for _o, name in self.index.callees(self.index._decode(target, self.index.extents[target] - target))})
                found.append((int(str(row.get("va") or "0"), 16), names))
        self._calls[full] = found
        return found

    def reach(self, full: str) -> set[str]:
        """Methods ``full`` calls, and the methods those call."""
        first = {name for _va, names in self.calls(full) for name in names}
        second: set[str] = set()
        for name in first:
            if name in self.index.pointers_by_name:
                second |= {callee for _va, names in self.calls(name) for callee in names}
        return first | second

    def load_in(self, literal: str, full: str) -> int | None:
        spans = self.spans(full)
        for va in self.loads.get(literal.lower(), []):
            if any(start <= va < start + size for start, size in spans):
                return va
        return None

    def loader_methods(self, literal: str) -> set[str]:
        """Named methods whose own body span holds a load of ``literal``."""
        owners = set()
        for va in self.loads.get(literal.lower(), []):
            owner = self.owner_of(va)
            if owner is not None:
                owners.update(self.index.names_of(owner))
                continue
            position = bisect.bisect_right(self.starts, va) - 1
            if position >= 0 and va < self.starts[position] + self.index._extent(self.starts[position]):
                owners.update(self.index.names_of(self.starts[position]))
        return owners


def _method_index(index: Any, full: str) -> int | None:
    pointers = sorted(index.pointers_by_name.get(full) or [])
    if len(pointers) != 1:
        return None
    return (index.names_by_pointer[pointers[0]][0]).get("methodIndex")


def _address(index: Any, full: str | None) -> str | None:
    pointers = sorted(index.pointers_by_name.get(full or "") or [])
    return f"0x{pointers[0]:x}" if len(pointers) == 1 else None


# Compiler-generated names carry a per-build ordinal (``<M>d__106``,
# ``<>c__DisplayClass136_0``, ``<M>b__12_0``) that renumbers when any sibling
# closure or iterator is added; the part before it is the source method.
_GENERATED_ORDINAL = re.compile(r"(d__|DisplayClass|b__|g__[^|]*\|)\d+(?:_\d+)?")


def _without_ordinals(name: str) -> str:
    return _GENERATED_ORDINAL.sub(lambda match: match.group(1) + "#", name)


def _generated_name_index(index: Any) -> dict[str, list[str]]:
    cached = getattr(index, "_generated_name_index", None)
    if cached is None:
        cached = defaultdict(list)
        for full in index.pointers_by_name:
            if "<" in full:
                cached[_without_ordinals(full)].append(full)
        try:
            index._generated_name_index = cached
        except AttributeError:
            pass
    return cached


def _resolve_consumer(
    index: Any, type_name: str, method: str, candidates: Iterable[str] = ()
) -> str | None:
    """The consumer's full name on this build.

    In order: the recorded name; a reviewed candidate the row lists for a
    consumer that moved; the same compiler-generated name with its ordinals
    renumbered; and a type that moved namespace by its unique ``Outer+Inner``
    suffix. Every route is a unique match, and the literal and playback claims
    still have to hold on the body it finds.
    """
    full = _full(type_name, method)
    if full in index.pointers_by_name:
        return full
    for candidate in candidates:
        if candidate in index.pointers_by_name:
            return candidate
    if "<" in full:
        renumbered = _generated_name_index(index).get(_without_ordinals(full)) or []
        if len(renumbered) == 1:
            return renumbered[0]
    resolve = getattr(index, "resolve", None)
    short_type = type_name.rsplit(".", 1)[-1]
    if resolve is None or not short_type:
        return None
    return resolve(f"{short_type.replace('+', '.')}.{method}")


def _conditional_literal_call(build: _Build, consumer: str, event: str, sink: str) -> tuple[int, int] | None:
    """Join the Sapling conditional string selection to its own typed call."""
    matches = set()
    predicate = _full(_split(consumer)[0], "get_canBreak")
    for start, size in build.spans(consumer):
        rows = build.index._decode(start, size)
        for before, default, test, select, zero, receiver, post in zip(
            rows, rows[1:], rows[2:], rows[3:], rows[4:], rows[5:], rows[6:],
        ):
            if test["text"] != "test al, al" or zero["text"] != "xor r8d, r8d" or receiver["text"] != "mov rcx, rbx":
                continue
            getter = _CALL.fullmatch(before["text"])
            call = _CALL.fullmatch(post["text"])
            if not getter or not call:
                continue
            if predicate not in build.index.names_of(int(getter[1], 16)) or sink not in build.index.names_of(int(call[1], 16)):
                continue
            idle = re.fullmatch(r"mov rdx, \[rip[^]]* => (0x[0-9a-f]+)\]", default["text"])
            chosen = re.fullmatch(r"cmovne rdx, \[rip[^]]* => (0x[0-9a-f]+)\]", select["text"])
            if not idle or not chosen:
                continue
            idle_event = build.literal_at(int(idle[1], 16))
            if idle_event != event.replace("brokensapling", "idlesapling"):
                continue
            if build.literal_at(int(chosen[1], 16)) == event:
                matches.add((int(select["va"], 16), int(post["va"], 16)))
    return next(iter(matches)) if len(matches) == 1 else None


def _proved_current_program(build: _Build, event: str, row: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Replay the reviewed argument flow on the exact selected instruction bytes."""
    from scripts.game_data.il2cpp.body_claims import ClaimError

    program = build.current_programs["events"][event]
    index = build.index
    selected = []
    for key in program["windows"]:
        window = build.current_programs["windows"][key]
        start, end = int(window["start"], 16), int(window["end"], 16)
        method = window["method"]
        if method is not None:
            owner_spans = []
            for body in index.overload_bodies(*_split(method)):
                owner_spans.append((body.pointer, body.size))
                owner_spans.extend(index.chained_fragments.get(body.pointer, ()))
            if not any(begin <= start < end <= begin + size for begin, size in owner_spans):
                return None, "current-program-owner-mismatch"
        if hashlib.sha256(index.pe.bytes_at_va(start, end - start)).hexdigest() != window["sha256"]:
            return None, "current-program-byte-mismatch"
        selected.append((start, end, method))

    field = program.get("field")
    if field:
        try:
            offset = index.field_offset(f"{field['owner']}::{field['name']}")
        except ClaimError:
            return None, "current-program-field-missing"
        if offset != field["offset"]:
            return None, "current-program-field-mismatch"

    load = int(program["literalLoad"], 16)
    owners = [owner for start, end, owner in selected if start <= load < end and owner]
    if len(owners) != 1 or load not in build.loads.get(event, ()):
        return None, "current-program-literal-mismatch"
    playback = int(program["playbackCall"], 16)
    consumers = [owner for start, end, owner in selected if start <= playback < end and owner]
    if len(consumers) != 1:
        return None, "current-program-playback-owner-mismatch"
    for site, target in [
        (playback, None),
        *((int(link["site"], 16), int(link["target"], 16)) for link in program.get("directLinks", ())),
    ]:
        if not any(start <= site and site + 5 <= end for start, end, _ in selected):
            return None, "current-program-call-outside-window"
        raw = index.pe.bytes_at_va(site, 5)
        if raw[0] != 0xe8:
            return None, "current-program-direct-call-missing"
        actual = site + 5 + struct.unpack_from("<i", raw, 1)[0]
        if target is None:
            if program["sink"] not in index.names_of(actual):
                return None, "current-program-sink-mismatch"
        elif actual != target:
            return None, "current-program-link-mismatch"

    consumer = consumers[0]
    current = {
        key: value for key, value in _clear_addresses(row).items()
        if key not in {"callsiteOffset", "metadataUsageWord", "metadataStringLiteralIndex",
                       "literalArgumentInstruction", "literalArgumentRegister",
                       "playbackHashCall", "additionalPlaybackCall"}
    }
    current.update(
        consumerType=_split(consumer)[0], consumerMethod=_split(consumer)[1],
        methodIndex=_method_index(index, consumer), methodVa=_address(index, consumer),
        literalLoadVa=program["literalLoad"], playbackCallVa=program["playbackCall"],
        playbackCall=program["sink"], playbackSink=program["sink"],
        nativeRederivation={
            "status": "verified", "literalSource": "reviewedCurrentProgram",
            "literalLoader": owners[0], "branchConditionStatus": "reviewedOnPreviousBuild",
            "boundary": program["boundary"], "instructionWindows": program["windows"],
        },
    )
    if field:
        current.update(selectorType=field["owner"], selectorMethod=field["name"],
                       selectorField=field["name"], selectorFieldOffset=hex(field["offset"]))
    return current, "verified"


def verify_row(build: _Build, event: str, row: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Return the row with this build's addresses, or ``None`` and the reason it is withheld."""
    programs = getattr(build, "current_programs", None)
    if programs and event in programs["events"]:
        return _proved_current_program(build, event, row)
    index = build.index
    consumer_type = str(row.get("consumerType") or "")
    # A reviewed row may name alternative methods as ``A / B``; each is a candidate.
    alternatives = [part.split("(")[0].strip() for part in str(row.get("consumerMethod") or "").split(" / ")]
    consumer = _resolve_consumer(
        index, consumer_type, alternatives[0],
        [*(row.get("consumerCandidates") or ()), *(_full(consumer_type, name) for name in alternatives[1:])],
    )
    if consumer is None:
        return None, "consumer-missing"
    literal = str(row.get("customStateName") or event)
    source, loader, load_va = "direct", consumer, build.load_in(literal, consumer)
    conditional_call = None
    if row.get("literalArgumentInstruction") == "cmovne":
        conditional_call = _conditional_literal_call(build, consumer, literal, str(row.get("playbackCall") or ""))
        if conditional_call is None:
            return None, "conditional-literal-call-not-proved"
        load_va, _ = conditional_call
    if load_va is None:
        owners = build.loader_methods(literal)
        reached = sorted(owners & build.reach(consumer))
        selector_type, selector_field = row.get("selectorType"), row.get("selectorField")
        initializers = sorted(
            owner for owner in owners
            if selector_type and _split(owner)[0] in {selector_type, str(selector_type).split("+")[0]}
            and _split(owner)[1] in INITIALIZER_METHODS
        )
        if reached:
            source, loader = "helper", reached[0]
        elif initializers and selector_field:
            try:
                offset = index.field_offset(f"{selector_type}::{selector_field}")
            except Exception:  # the selector field is gone on this build
                return None, "selector-field-missing"
            pattern = re.compile(rf"\[\w+\+0x{offset:x}\]")
            texts = [str(row.get("text") or "") for start, size in build.spans(consumer) for row in index._decode(start, size)]
            if not any(pattern.search(text) and not text.startswith("lea ") for text in texts):
                return None, "selector-field-not-read"
            source, loader = "selectorInitializer", initializers[0]
        else:
            return None, "literal-not-loaded" if not owners else "literal-loaded-elsewhere"
    sink = row.get("switchMethod") or row.get("playbackSink")
    if not sink and "." in str(row.get("playbackCall") or ""):
        sink = row.get("playbackCall")
    call_va = None
    if conditional_call is not None:
        call_va = conditional_call[1]
    elif sink:
        direct = [va for va, names in build.calls(consumer) if sink in names]
        if direct:
            call_va = direct[0]
        elif sink not in build.reach(consumer):
            return None, "sink-not-reached"
    current = dict(row)
    for key in list(current):
        if key.endswith("Va") and key not in _REDERIVED_ADDRESSES:
            current[key] = None
    current.update({
        "methodIndex": _method_index(index, consumer),
        "methodVa": _address(index, consumer),
        "literalLoadVa": f"0x{load_va:x}" if load_va is not None and source == "direct" else None,
        "playbackCallVa": f"0x{call_va:x}" if call_va is not None else None,
        "playbackSinkVa": _address(index, row.get("playbackSink")),
        "switchMethodVa": _address(index, row.get("switchMethod")),
        "playbackHashCallVa": _address(index, row.get("playbackHashCall")),
        "consumerType": _split(consumer)[0],
        "consumerMethod": _split(consumer)[1] if len(alternatives) == 1 else row.get("consumerMethod"),
        "nativeRederivation": {
            "status": "verified",
            **({"consumerMovedFrom": _full(consumer_type, str(row.get("consumerMethod")))}
               if consumer not in {_full(consumer_type, name) for name in alternatives} else {}),
            "literalSource": source,
            "literalLoader": loader,
            "branchConditionStatus": "reviewedOnPreviousBuild",
        },
    })
    for key in ("callsiteOffset", "metadataUsageWord", "metadataStringLiteralIndex", "additionalMethodIndex"):
        current.pop(key, None)
    return current, "verified"


# Every spelling a reviewed row uses for a fact of the build it was read on.
_BUILD_KEY_SUFFIXES = ("Va", "VirtualAddress", "MethodIndex", "Token", "Sha256")
_BUILD_KEYS = frozenset({"methodIndex", "token", "virtualAddress", "bodyLength"})


def _clear_addresses(spec: Mapping[str, Any]) -> dict[str, Any]:
    """A copy with every build address and fingerprint of the reviewed build removed."""
    current: dict[str, Any] = {}
    for key, value in spec.items():
        if isinstance(value, Mapping):
            current[key] = _clear_addresses(value)
        elif isinstance(value, list):
            current[key] = [_clear_addresses(item) if isinstance(item, Mapping) else item for item in value]
        elif key.endswith(_BUILD_KEY_SUFFIXES) or key in _BUILD_KEYS:
            current[key] = None
        else:
            current[key] = value
    return current


def _integer_string_dictionary_rows(
    build: _Build, constructor: str, literals: Iterable[str],
) -> list[dict[str, Any]] | None:
    """Read bounded Dictionary.Add argument windows, never infer keys from order.

    The reviewed x64 shape loads MethodInfo, an immediate integer key, a string
    literal value and one common receiver immediately before Add. Any other
    argument shape is unresolved rather than approximated by nearby loads.
    """
    calls = {va for va, names in build.calls(constructor)
             if "System.Collections.Generic.Dictionary`2.Add" in names}
    loads = {va: literal for literal in literals for va in build.loads.get(literal.lower(), [])}
    found: dict[int, dict[str, Any]] = {}
    receivers = set()
    for start, size in build.spans(constructor):
        instructions = build.index._decode(start, size)
        for i, instruction in enumerate(instructions):
            va = int(str(instruction.get("va") or "0"), 16)
            if va not in calls or va in found:
                continue
            if i < 4:
                return None
            window = instructions[i - 4:i]
            texts = [str(row.get("text") or "") for row in window]
            key = re.fullmatch(r"mov edx, (0x[0-9a-f]+|[0-9]+)", texts[1])
            receiver = re.fullmatch(r"mov rcx, (rbx|rbp|rsi|rdi|r12|r13|r14|r15)", texts[3])
            literal_va = int(str(window[2].get("va") or "0"), 16)
            if (not texts[0].startswith("mov r9, [rip+")
                    or not (key or texts[1] == "xor edx, edx")
                    or not texts[2].startswith("mov r8, [rip+")
                    or literal_va not in loads or receiver is None):
                return None
            receivers.add(receiver.group(1))
            found[va] = {"voiceType": int(key.group(1), 0) if key else 0,
                         "triggerKey": loads[literal_va],
                         "literalLoadVa": f"0x{literal_va:x}",
                         "mappingAddInvocationVa": f"0x{va:x}"}
    if not calls or set(found) != calls or len(receivers) != 1:
        return None
    return list(found.values())


def verify_enemy_voice_action(build: _Build, spec: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Reprove integer/string dictionary additions and the consumer's playback reach."""
    index = build.index
    consumer = _resolve_consumer(index, str(spec.get("consumerType") or ""), str(spec.get("consumerMethod") or ""))
    if consumer is None:
        return None, "consumer-missing"
    type_name = _split(consumer)[0]
    constructor = f"{type_name}..cctor"
    rows = list(spec.get("voiceTypes") or [])
    additions = _integer_string_dictionary_rows(build, constructor, [str(row["triggerKey"]) for row in rows])
    expected = {(row["voiceType"], row["triggerKey"]) for row in rows}
    if (not additions or len(additions) != len(rows) or len(expected) != len(rows)
            or {(row["voiceType"], row["triggerKey"]) for row in additions} != expected):
        return None, "trigger-dictionary-arguments-unproved"
    if spec.get("playbackCall") not in build.reach(consumer):
        return None, "sink-not-reached"
    current = _clear_addresses(spec)
    current.update({
        "consumerType": type_name,
        "methodIndex": _method_index(index, consumer),
        "methodVa": _address(index, consumer),
        "playbackCallVa": _address(index, spec.get("playbackCall")),
        "mappingConstructorMethodVa": _address(index, constructor),
    })
    current["voiceTypes"] = sorted(additions, key=lambda row: row["voiceType"])
    current["evidenceBoundary"] = (
        "The selected constructor passes each recorded integer key and string literal "
        "to Dictionary.Add on one receiver. The named consumer reaches ResponseOnEntity. "
        "Consumer dictionary selection, argument transport, action ownership and live execution "
        "are not established by this callsite proof."
    )
    current["nativeRederivation"] = {"status": "verified", "claims": [
        "the static constructor supplies each voiceType/triggerKey pair as Dictionary.Add arguments",
        "the consumer reaches playbackCall",
    ], "consumerArgumentFlowStatus": "notReprovedOnSelectedBuild"}
    return current, "verified"


def verify_method_chain(
    build: _Build, spec: Mapping[str, Any], keys: tuple[str, ...]
) -> tuple[dict[str, Any] | None, str]:
    """Prove each adjacent named call, including the caller's bounded helpers.

    A common ancestor or an iFix patch marker alone cannot establish a link.
    These callsites do not establish argument transport or live execution.
    """
    index = build.index
    chain = [str(spec.get(key) or "") for key in keys]
    missing = [name for name in chain if name not in index.pointers_by_name]
    if missing:
        return None, f"method-missing:{missing[0]}"
    links = []
    for before, after in zip(chain, chain[1:]):
        calls = sorted({va for va, names in build.calls(before) if after in names})
        if not calls:
            return None, f"link-missing:{before}->{after}"
        links.append({"from": before, "to": after,
                      "callsiteVas": [f"0x{va:x}" for va in calls]})
    # Publish only freshly proved identities and edges, not reviewed guards or
    # transport prose that a call graph cannot re-establish on this build.
    current = {key: name for key, name in zip(keys, chain)}
    for key, name in zip(keys, chain):
        current[f"{key}Index"] = _method_index(index, name)
        current[f"{key}Va"] = _address(index, name)
    current["evidenceBoundary"] = (
        "Each adjacent method has a named callsite in the preceding method's "
        "body, fragments or bounded helper. Argument transport, branch selection, "
        "runtime ownership and live execution are not established by these calls."
    )
    current["nativeRederivation"] = {
        "status": "verified", "claims": ["each adjacent method has a named callsite"],
        "links": links, "argumentFlowStatus": "notReprovedOnSelectedBuild",
    }
    return current, "verified"


def verify_overloads_call(build: _Build, spec: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Every overload of a composite consumer (``M(a) / M(b)``) calls the playback method."""
    index = build.index
    first = str(spec.get("consumerMethod") or "").split(" / ")[0]
    method = first.split("(")[0].strip()
    consumer = _resolve_consumer(index, str(spec.get("consumerType") or ""), method)
    if consumer is None:
        return None, "consumer-missing"
    bodies = index.overload_bodies(*_split(consumer))
    if len(bodies) < 2:
        return None, "overload-missing"
    for body in bodies:
        rows = index.body_with_fragments(body)
        if spec.get("playbackCall") not in {name for _offset, name in index.callees(rows)}:
            return None, "sink-not-reached"
    current = _clear_addresses(spec)
    current.update({
        "consumerType": _split(consumer)[0],
        "methodVa": f"0x{bodies[0].pointer:x}",
        "additionalMethodVa": f"0x{bodies[1].pointer:x}",
        "playbackCallVa": _address(index, spec.get("playbackCall")),
        "nativeRederivation": {"status": "verified", "claims": ["every overload calls playbackCall"]},
    })
    return current, "verified"


def _verify_ai_bark(build: _Build, spec: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    return verify_method_chain(build, spec, (
        "barkSystemMethod", "postActionMethod", "managerPostMethod",
        "managerDispatchMethod", "voicePostMethod", "voiceBarkEntryMethod",
    ))


def _token(index: Any, full: str | None) -> str | None:
    pointers = sorted(index.pointers_by_name.get(full or "") or [])
    return str(index.names_by_pointer[pointers[0]][0].get("token") or "") or None if len(pointers) == 1 else None


def _immediate_loaded(build: _Build, full: str, value: int) -> bool:
    """Whether ``full`` (with fragments and helpers) moves ``value`` into a register."""
    wanted = {f"0x{value & 0xFFFFFFFF:x}", str(value)}
    for start, size in build.spans(full):
        for row in build.index._decode(start, size):
            parts = str(row.get("text") or "").split(", ")
            if len(parts) == 2 and parts[0].startswith("mov ") and parts[1] in wanted:
                return True
    return False


def _call_to(build: _Build, caller: str, target: str) -> int | None:
    for va, names in build.calls(caller):
        if target in names:
            return va
    return None


def _enum_members(build: _Build, enum_type: str) -> list[str] | None:
    index = build.index
    type_def = index.types.get(enum_type)
    if type_def is None:
        return None
    fields = index.metadata.fields_for(type_def) if hasattr(index.metadata, "fields_for") else None
    if fields is None:
        return None
    names = [index.metadata.string(field.name_index) for field in fields]
    return [name for name in names if name != "value__"]


def _fnv1_lower(name: str) -> int:
    value = 0x811C9DC5
    for code_unit in name.lower().encode("utf-16-le")[::2]:
        value = ((value * 0x01000193) & 0xFFFFFFFF) ^ code_unit
    return value


def verify_music_state_groups(build: _Build, groups: Any) -> tuple[list[dict[str, Any]], str]:
    """Each group's setter by name, its enum members from metadata, its callsites by body.

    A static callsite holds when its caller moves the value id into a register
    and calls the setter; a runtime callsite when the caller calls the setter.
    A callsite that no longer holds is dropped, and a group whose setter is gone
    keeps its enum values but carries no native fields.
    """
    index = build.index
    current_groups: list[dict[str, Any]] = []
    for group in groups:
        row = _clear_addresses(group)
        row.pop("binaryEvidence", None)
        owner = str(group.get("enumType") or "").split("+")[0]
        setter = f"{owner}.{group.get('setterMethod')}"
        members = _enum_members(build, str(group.get("enumType") or ""))
        if members is not None:
            reviewed = {value["member"]: value for value in group.get("values") or ()}
            row["values"] = [
                dict(reviewed[name]) if name in reviewed and reviewed[name].get("valueId") == _fnv1_lower(name)
                else {"member": name, "hashInput": name.lower(), "valueId": _fnv1_lower(name),
                      "valueIdHex": f"0x{_fnv1_lower(name):08x}",
                      "resolution": "exactCurrentMetadataEnumMemberFNV1Utf16Hash"}
                for name in members
            ]
        if setter not in index.pointers_by_name:
            row.update({"staticValueCallsites": [], "runtimeValueCallsites": [],
                        "nativeRederivation": {"status": "setter-missing"}})
            current_groups.append(row)
            continue
        row.update({"methodIndex": _method_index(index, setter), "token": _token(index, setter),
                    "virtualAddress": _address(index, setter)})
        static_rows, dropped = [], 0
        for callsite in group.get("staticValueCallsites") or ():
            caller = f"{owner}.{callsite.get('callerMethod')}"
            call_va = _call_to(build, caller, setter) if caller in index.pointers_by_name else None
            if call_va is None or not _immediate_loaded(build, caller, int(callsite.get("valueId") or 0)):
                dropped += 1
                continue
            static_rows.append({**_clear_addresses(callsite), "callerMethodIndex": _method_index(index, caller),
                                "callVirtualAddress": f"0x{call_va:x}"})
        runtime_rows = []
        for callsite in group.get("runtimeValueCallsites") or ():
            caller = f"{owner}.{callsite.get('callerMethod')}"
            call_va = _call_to(build, caller, setter) if caller in index.pointers_by_name else None
            if call_va is None:
                dropped += 1
                continue
            runtime_rows.append({**_clear_addresses(callsite), "callerMethodIndex": _method_index(index, caller),
                                 "callVirtualAddress": f"0x{call_va:x}"})
        row.update({"staticValueCallsites": static_rows, "runtimeValueCallsites": runtime_rows,
                    "nativeRederivation": {"status": "verified", "droppedCallsites": dropped,
                                           "enumMembers": "installedMetadata" if members is not None else "reviewed"}})
        current_groups.append(row)
    return current_groups, "verified"


def verify_selector_groups(build: _Build, groups: Any) -> tuple[list[dict[str, Any]], str]:
    """Re-prove each selector group's native setter; drop the setter when it no longer holds."""
    index = build.index
    current_groups: list[dict[str, Any]] = []
    for group in groups:
        setter_spec = group.get("runtimeSetter")
        if not setter_spec:
            current_groups.append(dict(group))
            continue
        row = dict(group)
        caller_type = str(setter_spec.get("callerType") or "")
        setter = str(setter_spec.get("setter") or "").split("(")[0]
        current = _clear_addresses(setter_spec)
        holds = setter in index.pointers_by_name
        if holds and setter_spec.get("callerMethod"):
            caller = f"{caller_type}.{setter_spec['callerMethod']}"
            call_va = _call_to(build, caller, setter) if caller in index.pointers_by_name else None
            holds = call_va is not None
            if holds:
                current.update({"callerMethodIndex": _method_index(index, caller), "callerToken": _token(index, caller),
                                "setSwitchCallVirtualAddress": f"0x{call_va:x}"})
                source = setter_spec.get("audioObjectIdSource") or {}
                if source.get("method") in index.pointers_by_name:
                    current["audioObjectIdSource"] = {**_clear_addresses(source),
                                                      "methodIndex": _method_index(index, source["method"]),
                                                      "token": _token(index, source["method"]),
                                                      "virtualAddress": _address(index, source["method"])}
        if holds and setter_spec.get("calls"):
            calls = []
            for call in setter_spec["calls"]:
                caller = f"{caller_type}.{call.get('method')}"
                reached = caller in index.pointers_by_name and setter in build.reach(caller)
                if not reached or not _immediate_loaded(build, caller, int(call.get("valueId") or 0)):
                    holds = False
                    break
                call_va = _call_to(build, caller, setter)
                calls.append({**_clear_addresses(call),
                              "setStateCallVirtualAddress": f"0x{call_va:x}" if call_va is not None else None})
            if holds:
                current["calls"] = calls
                current.update({"setterMethodIndex": _method_index(index, setter), "setterToken": _token(index, setter),
                                "setterVirtualAddress": _address(index, setter)})
        resolver = group.get("valueResolver")
        if holds and resolver:
            full = f"{caller_type}.{resolver.get('method')}"
            row["valueResolver"] = ({**_clear_addresses(resolver), "methodIndex": _method_index(index, full),
                                     "token": _token(index, full), "virtualAddress": _address(index, full)}
                                    if full in index.pointers_by_name else None)
        if holds:
            row["runtimeSetter"] = {**current, "nativeRederivation": {"status": "verified"}}
        else:
            row.pop("runtimeSetter", None)
            row.pop("valueResolver", None)
            row["runtimeObservationStatus"] = "nativeSetterNotReprovedOnInstalledBuild"
        current_groups.append(row)
    return current_groups, "verified"


def _type_token(index: Any, type_name: str) -> str | None:
    type_def = index.types.get(type_name)
    return f"0x{type_def.token:08x}" if type_def is not None else None


# Which method each timeline ``nativeEvidence`` address names, on which side.
_TIMELINE_EVIDENCE_METHODS = {
    "createPlayableVa": ("type", "CreatePlayable"),
    "processFrameVa": ("behaviourType", "ProcessFrame"),
    "stopPlayingVa": ("behaviourType", "_StopPlaying"),
}


def verify_timeline_contracts(build: _Build, contracts: Any) -> tuple[dict[str, Any], str]:
    """Type and method tokens by name; native addresses and the stop claim by body."""
    index = build.index
    current: dict[str, Any] = {}
    for key, contract in contracts.items():
        row = _clear_addresses(contract)
        types = {side: str(contract.get(side) or "") for side in ("type", "behaviourType")}
        row["assetToken"] = _type_token(index, types["type"])
        row["behaviourToken"] = _type_token(index, types["behaviourType"])
        for list_key, methods in contract.items():
            if not (list_key.endswith("Methods") and isinstance(methods, list)):
                continue
            resolved = []
            for method in methods:
                full = next((f"{types[side]}.{method['name']}" for side in ("behaviourType", "type")
                             if f"{types[side]}.{method['name']}" in index.pointers_by_name), None)
                if full is not None:
                    resolved.append({**method, "token": _token(index, full)})
            row[list_key] = resolved
        evidence = dict(contract.get("nativeEvidence") or {})
        if evidence:
            for evidence_key, (side, method) in _TIMELINE_EVIDENCE_METHODS.items():
                if evidence_key in evidence:
                    evidence[evidence_key] = _address(index, f"{types[side]}.{method}")
            behaviour = types["behaviourType"]
            if "onClipDisableCallsStopPlaying" in evidence:
                evidence["onClipDisableCallsStopPlaying"] = (
                    _call_to(build, f"{behaviour}.OnClipDisable", f"{behaviour}._StopPlaying") is not None
                    if f"{behaviour}.OnClipDisable" in index.pointers_by_name else False
                )
            resolver = evidence.get("processFrameAudioObjectResolver")
            if resolver and resolver not in build.reach(f"{behaviour}.ProcessFrame"):
                evidence["processFrameAudioObjectResolver"] = None
            row["nativeEvidence"] = evidence
        row["nativeRederivation"] = {"status": "verified" if row["assetToken"] and row["behaviourToken"] else "type-missing"}
        current[key] = row
    return current, "verified"


def _unique_type(index: Any, short: str) -> str | None:
    hits = [name for name in index.types if name == short or name.endswith(("." + short, "+" + short))]
    return hits[0] if len(hits) == 1 else None


def verify_custom_footstep(build: _Build, spec: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    """Method anchors by their short type name; field anchors' token and offset from metadata."""
    index = build.index
    anchors, fields = [], []
    for anchor in spec.get("nativeAnchors") or ():
        full = index.resolve(f"{anchor['type']}.{anchor['method']}") if hasattr(index, "resolve") else None
        if full is None:
            continue
        anchors.append({**_clear_addresses(anchor), "token": _token(index, full),
                        "virtualAddress": _address(index, full), "evidence": "rederivedByNameOnInstalledBuild"})
    for anchor in spec.get("fieldAnchors") or ():
        type_name = _unique_type(index, str(anchor["type"]))
        type_def = index.types.get(type_name) if type_name else None
        if type_def is None:
            continue
        tokens = {index.metadata.string(field.name_index): field.token for field in index.metadata.fields_for(type_def)}
        if anchor["field"] not in tokens:
            continue
        try:
            offset = index.field_offset(f"{type_name}::{anchor['field']}")
        except Exception:
            continue
        fields.append({**anchor, "token": f"0x{tokens[anchor['field']]:08x}", "offset": f"0x{offset:x}"})
    return {"nativeAnchors": anchors, "fieldAnchors": fields,
            "droppedAnchors": len(spec.get("nativeAnchors") or ()) - len(anchors),
            "droppedFieldAnchors": len(spec.get("fieldAnchors") or ()) - len(fields)}, "verified"


def _callees_by_offset(build: _Build, full: str) -> list[tuple[int, list[str]]]:
    start = min(build.index.pointers_by_name[full])
    return [(va - start, names) for va, names in build.calls(full)]


def _endpoint_row(build: _Build, endpoint: Mapping[str, Any], default_type: str | None) -> dict[str, Any] | None:
    index = build.index
    target_type = str(endpoint.get("targetType") or default_type or "")
    full = _resolve_consumer(index, target_type, str(endpoint.get("targetMethod") or ""))
    if full is None:
        return None
    # Resolving a method and listing its callees does not re-prove an old
    # endpoint's return, branch, tail-transfer or async preparation assertions.
    return {
        "targetType": _split(full)[0],
        "targetMethod": _split(full)[1],
        "targetMethodIndex": _method_index(index, full),
        "targetToken": _token(index, full),
        "targetVirtualAddress": _address(index, full),
        "callees": sorted({name for _offset, names in _callees_by_offset(build, full) for name in names}),
        "evidence": "currentMethodIdentityAndListedCallees",
    }


# Reviewed re-readings of ModelView call targets whose owner changed on a later
# build: the handler registry moved into the nested ModelAnimatorContext, the
# game object comes from that context instead of Entity, the audio id is an
# AudioId conversion, and the transform is read from the GameObject. The
# consumer must still call the candidate.
_MODEL_VIEW_TARGET_CANDIDATES = {
    "Beyond.Gameplay.Core.ModelViewStateController.RegisterAudioBehaviorHandler": (
        "Beyond.Gameplay.Core.ModelViewStateController.ModelAnimatorContext.RegisterAudioBehaviorHandler",
    ),
    "Beyond.Gameplay.Core.Entity.TryGetGameObject": (
        "Beyond.Gameplay.Core.ModelViewStateController.ModelAnimatorContext.TryGetGameObject",
    ),
    "Beyond.Gameplay.Core.Entity.get_AudioId": ("Beyond.Audio.AudioId.op_Implicit",),
    "UnityEngine.Component.get_transform": ("UnityEngine.GameObject.get_transform",),
}


def verify_model_view_route(build: _Build, route: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """The consumer by name, each direct call target called by it, endpoints by name.

    Call offsets are re-read from the consumer; endpoint callees are listed by
    name from each endpoint's own body. A field contract keeps only what a name
    re-proves (the ``m_audioHandle`` store); unnamed offsets are cleared and the
    old branch guards and endpoint/async assertions are withheld.
    """
    index = build.index
    consumer_spec = route.get("consumer") or {}
    consumer = _resolve_consumer(index, str(consumer_spec.get("type") or ""), str(consumer_spec.get("method") or ""))
    if consumer is None:
        return None, "consumer-missing"
    calls = _callees_by_offset(build, consumer)
    direct = []
    used: set[int] = set()
    for target in route.get("directCalls") or ():
        name = f"{target.get('targetType')}.{target.get('targetMethod')}"
        resolved = _resolve_consumer(index, str(target.get("targetType") or ""), str(target.get("targetMethod") or ""))
        # A target called twice is recorded twice: each record takes the next call.
        offsets = [offset for offset, names in calls if resolved and resolved in names and offset not in used]
        if not offsets:
            for candidate in _MODEL_VIEW_TARGET_CANDIDATES.get(name, ()):
                offsets = [offset for offset, names in calls if candidate in names and offset not in used]
                if offsets:
                    resolved = candidate
                    break
        if not offsets:
            return None, f"direct-call-missing:{name}"
        used.add(offsets[0])
        direct.append({
            **_clear_addresses(target),
            **({"targetType": _split(resolved)[0], "targetMethod": _split(resolved)[1], "targetMovedFrom": name}
               if resolved != name else {}),
            "offset": f"0x{offsets[0]:x}",
            "targetMethodIndex": _method_index(index, resolved),
            "targetToken": _token(index, resolved),
            "targetVirtualAddress": _address(index, resolved),
        })
    # Build a fresh proof surface. Clearing addresses on the old route alone
    # would still inherit its stronger endpoint/async/branch status strings.
    current = {"nativeMappingId": route.get("nativeMappingId")}
    current["consumer"] = {
        **_clear_addresses(consumer_spec),
        "type": _split(consumer)[0],
        "methodIndex": _method_index(index, consumer),
        "token": _token(index, consumer),
        "virtualAddress": _address(index, consumer),
    }
    current["directCalls"] = direct
    if route.get("endpointAudits"):
        endpoints = []
        for endpoint in route["endpointAudits"]:
            row = _endpoint_row(build, endpoint, "Beyond.Gameplay.Actions.GameAction")
            if row is not None:
                endpoints.append(row)
        current["endpointAudits"] = endpoints
    contract = route.get("fieldContract")
    if contract:
        fields = {}
        handle = dict(contract.get("audioHandleWrite") or {})
        if handle:
            try:
                offset = index.field_offset(f"{_split(consumer)[0]}::{handle['field']}")
            except Exception:
                offset = None
            texts = [str(row.get("text") or "") for start, size in build.spans(consumer)
                     for row in index._decode(start, size)]
            stored = offset is not None and any(
                re.fullmatch(rf"mov (?:dword ptr )?\[\w+\+0x{offset:x}\], \w+", text) for text in texts
            )
            fields["audioHandleWrite"] = {
                "field": handle["field"],
                "offset": f"0x{offset:x}" if offset is not None else None,
                "status": "verified" if stored else "not-reproved",
            }
        fields["guardsStatus"] = "notReprovedOnSelectedBuild"
        current["fieldContract"] = fields
    current["evidence"] = "rederivedByNameOnInstalledBuild"
    current["nativeRederivation"] = {
        "status": "verified", "scope": "consumerCallsitesAndNamedFieldStore" if contract else "consumerCallsites",
        "claims": ["consumer identity", "each listed consumer callsite"],
        "unresolved": ["branch guards", "endpoint argument/return flow",
                       "managed adapter connection", "async preparation", "execution"],
    }
    for key in ("endpointAuditStatus", "postAndForgetToAudioAdapterConnectionStatus",
                "postEventRuntimeStatus", "asyncBoundaryStatus"):
        if key in route:
            current[key] = "notReprovedOnSelectedBuild"
    return current, "verified"


def _method_reference_loads(build: _Build, full: str) -> list[tuple[int, str]]:
    """``(load VA, method name)`` for each MethodDef metadata-usage cell the body loads.

    A delegate is created from the MethodInfo its ``mov r64, [rip+cell]``
    loads; the cell holds ``3 << 29 | methodDefIndex << 1 | 1``.
    """
    index = build.index
    by_method_index = getattr(build, "_by_method_index", None)
    if by_method_index is None:
        by_method_index = {}
        for rows in index.names_by_pointer.values():
            for row in rows:
                if isinstance(row.get("methodIndex"), int):
                    by_method_index.setdefault(row["methodIndex"], f"{row.get('type')}.{row.get('method')}")
        build._by_method_index = by_method_index
    found = []
    for start, size in build.spans(full):
        body = index.pe.bytes_at_va(start, size)
        for offset in range(max(0, size - 6)):
            if body[offset] not in (0x48, 0x4C) or body[offset + 1] != 0x8B or (body[offset + 2] & 0xC7) != 0x05:
                continue
            cell = start + offset + 7 + struct.unpack_from("<i", body, offset + 3)[0]
            try:
                word = index.pe.u64_at_va(cell)
            except (ValueError, IndexError, struct.error):
                continue
            if word > 0xFFFFFFFF or not word & 1 or word >> 29 != 3:
                continue
            name = by_method_index.get((word >> 1) & 0x0FFFFFFF)
            if name:
                found.append((start + offset, name))
    return sorted(found)


_REGISTER_TRANSITION = "Beyond.Gameplay.Audio.AudioStateSystem.RegisterTransitionAction"
_IMMEDIATE_STORE = re.compile(r"mov (?:dword ptr |qword ptr )?\[(\w+)\+(0x[0-9a-f]+)\], (0x[0-9a-f]+)$")


def _registration_rows(build: _Build, registration: str) -> list[dict[str, Any]]:
    """Every RegisterTransitionAction call of ``registration``, read from its arguments.

    Between two register calls the body builds the condition object (state mask
    stored at ``+0x10``, condition type at ``+0x14``; a zero type is the default
    and not written), creates ``new Action(this, callback)`` from the callback's
    MethodInfo, and passes the action order as the stack argument ``[rsp+0x20]``.
    """
    index = build.index
    start = min(index.pointers_by_name[registration])
    loads = dict(_method_reference_loads(build, registration))
    rows = []
    for body_start, size in build.spans(registration)[:1]:
        rows = index._decode(body_start, size)
    registrations, window = [], []
    for row in rows:
        text = str(row.get("text") or "")
        va = int(str(row.get("va") or "0"), 16)
        window.append((va, text))
        match = _CALL.search(text)
        if not match or _REGISTER_TRANSITION not in index.names_of(int(match.group(1), 16)):
            continue
        callback = next((loads[v] for v, _t in reversed(window) if v in loads), None)
        stores = [_IMMEDIATE_STORE.search(t) for _v, t in window]
        stores = [m for m in stores if m]
        order = next((int(m.group(3), 16) for m in reversed(stores) if m.group(1) == "rsp" and m.group(2) == "0x20"), None)
        mask = next((int(m.group(3), 16) for m in reversed(stores) if m.group(2) == "0x10" and m.group(1) != "rsp"), None)
        condition = next((int(m.group(3), 16) for m in reversed(stores) if m.group(2) == "0x14" and m.group(1) != "rsp"), 0)
        registrations.append({
            "registrationCallOffset": f"0x{va - start:x}",
            "callbackMethod": callback.rsplit(".", 1)[-1] if callback else None,
            "callbackFull": callback,
            "actionOrder": order,
            "stateMask": mask,
            "conditionTypeRaw": condition,
        })
        window = []
    return registrations


def verify_music_transitions(build: _Build, transitions: Any) -> tuple[list[dict[str, Any]], str]:
    """Read every music transition registration from the registration body.

    Each registration is taken from its own call's arguments (state mask,
    condition type, action order, delegate target), so the rows describe this
    build rather than confirm a reviewed pairing; a row that disagrees with the
    reviewed one says so. State names come from the reviewed rows by state mask.
    """
    index = build.index
    owner = "Beyond.Gameplay.Audio.AudioMusicSystem"
    registration = f"{owner}._RegisterStateTransitionActions"
    if registration not in index.pointers_by_name:
        return [], "registration-method-missing"
    reviewed = {int(row["stateMask"]): row for row in transitions}
    by_mask: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in _registration_rows(build, registration):
        if row["stateMask"] is not None and row["callbackFull"]:
            by_mask[row["stateMask"]].append(row)
    current = []
    for mask, rows in by_mask.items():
        base = reviewed.get(mask) or {}
        reviewed_pairs = [(r.get("callbackMethod"), r.get("conditionTypeRaw"), r.get("actionOrder"))
                          for r in base.get("registrations") or ()]
        registrations = []
        for row in rows:
            name = row["callbackFull"]
            registrations.append({
                "registrationCallOffset": row["registrationCallOffset"],
                "actionOrder": row["actionOrder"],
                "conditionTypeRaw": row["conditionTypeRaw"],
                "conditionType": {0: "enter", 1: "leave"}.get(row["conditionTypeRaw"], "unknown"),
                "callbackMethod": row["callbackMethod"],
                "callbackMethodIndex": _method_index(index, name),
                "callbackToken": _token(index, name),
                "callbackVirtualAddress": _address(index, name),
                "callbackEvidence": "delegateMethodInfoLoadedBeforeRegisterTransitionAction",
                "directStateSetters": sorted(
                    callee.rsplit(".", 1)[-1] for callee in build.reach(name)
                    if callee.startswith(f"{owner}._SetWwise")
                ),
            })
        pairs = [(r["callbackMethod"], r["conditionTypeRaw"], r["actionOrder"]) for r in registrations]
        current.append({
            "stateMask": mask,
            "stateMaskHex": f"0x{mask:08x}",
            "stateNames": list(base.get("stateNames") or ()),
            "registrationMethod": "_RegisterStateTransitionActions",
            "registrationMethodIndex": _method_index(index, registration),
            "registrationToken": _token(index, registration),
            "registrationVirtualAddress": _address(index, registration),
            "registerMethod": _REGISTER_TRANSITION,
            "registerVirtualAddress": _address(index, _REGISTER_TRANSITION),
            "registrationCallOffsets": [r["registrationCallOffset"] for r in registrations],
            "registrationCount": len(registrations),
            "actionOrders": [r["actionOrder"] for r in registrations],
            "registrations": registrations,
            "runtimeObservationStatus": "staticRegistrationNotLiveStateTrace",
            "nativeRederivation": {
                "status": "readFromRegistrationBody",
                "matchesReviewedPairing": pairs == reviewed_pairs,
            },
        })
    return sorted(current, key=lambda row: row["registrationCallOffsets"][0] if row["registrationCallOffsets"] else ""), "verified"


def _anchor_failure(build: _Build, full: str, claims: Mapping[str, Any]) -> str:
    """Why ``full`` cannot be published by name on this build; empty when it can.

    The name must resolve to exactly one method pointer, each ``calls`` name
    must be a callee of that body, and each ``loadsImmediates`` value must be
    moved into a register.
    """
    pointers = build.index.pointers_by_name.get(full) or ()
    if len(pointers) != 1:
        return "missing-method" if not pointers else f"ambiguous-method:{len(pointers)}-pointers"
    callees = {name for _va, names in build.calls(full) for name in names}
    missing = [name for name in claims.get("calls") or () if name not in callees]
    if missing:
        return "call-claim-failed:" + ",".join(missing)
    unloaded = [f"0x{int(value) & 0xFFFFFFFF:x}" for value in claims.get("loadsImmediates") or ()
                if not _immediate_loaded(build, full, int(value))]
    return "immediate-claim-failed:" + ",".join(unloaded) if unloaded else ""


def verify_runtime_anchors(build: _Build, spec: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    """Runtime-system anchors by exact type and method, with their listed claims.

    An anchor publishes only when its name resolves to one method pointer on
    this build and every listed claim holds on that body: each ``calls`` name
    is a callee, each ``loadsImmediates`` value is moved into a register.
    Ambiguous or missing names and failed claims are withheld with the reason.
    """
    index = build.index
    systems: dict[str, list[dict[str, Any]]] = {}
    withheld: dict[str, list[dict[str, str]]] = {}
    for system, anchors in spec.items():
        for anchor in anchors:
            full = _full(str(anchor["type"]), str(anchor["method"]))
            reason = _anchor_failure(build, full, anchor.get("claims") or {})
            if reason:
                withheld.setdefault(system, []).append({"role": str(anchor["role"]), "method": full, "reason": reason})
                continue
            systems.setdefault(system, []).append({
                **anchor, "methodIndex": _method_index(index, full), "token": _token(index, full),
                "virtualAddress": _address(index, full), "evidence": "rederivedByNameOnInstalledBuild",
            })
    return {"systems": systems, "withheld": withheld}, "verified"


def verify_dialog_lifecycle(build: _Build, spec: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """The AudioDialogCustomEventTable consumer, re-proved by name on this build.

    Proves, as ``direct`` call claims, that the dialog entry method of the
    consumer type resolves to one body that reads every authored lifecycle
    array through its ``AudioDialogCustomEventData`` getter and hands the row to
    the consumer's event-data setter. The shared cinematic phase handlers are
    published individually, each only when its own call claims hold; a handler
    that does not hold is withheld with the reason. Which handler consumes which
    lifecycle array is not proved here: the handlers are shared by dialog,
    cutscene, FMV and level-sequence contexts, so that mapping stays in the
    contract's ``pendingReview``. Without the entry the whole route is withheld.
    """
    index = build.index
    consumer = str(spec["consumer"]["type"])
    entry = spec["entry"]
    entry_full = _full(consumer, str(entry["method"]))
    getters = [str(phase["getter"]) for phase in spec["phases"].values()]
    claims = dict(entry.get("claims") or {})
    claims["calls"] = [*getters, *(claims.get("calls") or ())]
    reason = _anchor_failure(build, entry_full, claims)
    if reason:
        return None, "entry-" + reason
    handlers: list[dict[str, Any]] = []
    withheld: list[dict[str, str]] = []
    for handler in spec.get("sharedHandlers") or ():
        full = _full(consumer, str(handler["method"]))
        failure = _anchor_failure(build, full, handler.get("claims") or {})
        if failure:
            withheld.append({"role": str(handler["role"]), "method": full, "reason": failure})
            continue
        handlers.append({**handler, "methodIndex": _method_index(index, full), "token": _token(index, full),
                         "virtualAddress": _address(index, full), "evidence": "rederivedByNameOnInstalledBuild"})
    return {
        "consumer": {**spec["consumer"], "typeToken": _type_token(index, consumer)},
        "entry": {**entry, "methodIndex": _method_index(index, entry_full), "token": _token(index, entry_full),
                  "virtualAddress": _address(index, entry_full), "evidence": "rederivedByNameOnInstalledBuild"},
        "phases": copy.deepcopy(dict(spec["phases"])),
        "sharedHandlers": handlers,
        "withheldHandlers": withheld,
        "evidenceBoundary": spec.get("evidenceBoundary"),
    }, "verified"


ROUTE_VERIFIERS = {
    "musicTransitions": verify_music_transitions,
    "modelViewState": verify_model_view_route,
    "modelViewPositioned": verify_model_view_route,
    "timelineContracts": verify_timeline_contracts,
    "customFootstep": verify_custom_footstep,
    "musicStateGroups": verify_music_state_groups,
    "selectorGroups": verify_selector_groups,
    "enemyVoiceAction": verify_enemy_voice_action,
    "aiBark": _verify_ai_bark,
    "animationVoiceTrigger": verify_overloads_call,
    "runtimeAnchors": verify_runtime_anchors,
    "dialogLifecycle": verify_dialog_lifecycle,
}


def _catalog_digest(catalogs: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(catalogs, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def rederive_catalogs(
    catalogs: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    routes: Mapping[str, Mapping[str, Any]] | None = None,
    report_path: Path | None = DEFAULT_REPORT,
    index_factory: Any = None,
    gameassembly_path: Path | None = None,
    metadata_path: Path | None = None,
) -> dict[str, Any]:
    """Verified rows per catalog plus the audit, for the installed build.

    ``catalogs`` maps a catalog name to its ``{event: row}`` table. Without an
    installed build nothing is verified and every catalog is empty.
    """
    if gameassembly_path is None or metadata_path is None:
        return {"status": "missing", "detail": "explicit GameAssembly and metadata paths required",
                "catalogs": {name: {} for name in catalogs},
                "routes": {name: None for name in routes or {}}, "withheld": {}}
    native = check_installed_native_inputs(gameassembly=gameassembly_path, metadata=metadata_path)
    if not native.validated:
        return {"status": native.status, "detail": native.detail, "catalogs": {name: {} for name in catalogs},
                "routes": {name: None for name in routes or {}}, "withheld": {}}
    key = {
        "_schema": SCHEMA,
        "catalogSha256": _catalog_digest({"catalogs": catalogs, "routes": routes or {}}),
        # The verifier is an input of the report too: a changed rule re-evaluates.
        "verifierSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "gameAssemblySha256": native.gameassembly_sha256.upper(),
        "globalMetadataSha256": native.metadata_sha256.upper(),
    }
    source_inputs = _source_inputs()
    if index_factory is None:
        from scripts.game_data.il2cpp.body_claims import BodyIndex
        from scripts.game_data.il2cpp.native_image import open_native_image

        def index_factory():
            return BodyIndex(open_native_image(native.gameassembly, native.metadata))
    build = _Build(index_factory())
    programs = json.loads(CURRENT_PROGRAMS.read_bytes())
    if programs.get("schema") != "endfield.audio-current-callsite-programs.v1":
        raise ValueError("audioNativeCatalog.current-program-schema")
    expected = programs["nativeInputs"]
    if (expected["gameAssemblySha256"].casefold() == native.gameassembly_sha256.casefold()
            and expected["metadataSha256"].casefold() == native.metadata_sha256.casefold()):
        build.current_programs = programs
    verified: dict[str, dict[str, Any]] = {}
    withheld: dict[str, dict[str, str]] = {}
    for name, rows in catalogs.items():
        verified[name], withheld[name] = {}, {}
        for event, row in rows.items():
            current, reason = verify_row(build, event, row)
            if current is None:
                withheld[name][event] = reason
            else:
                verified[name][event] = current
    current_routes: dict[str, Any] = {}
    for name, spec in (routes or {}).items():
        current, reason = ROUTE_VERIFIERS[name](build, spec)
        current_routes[name] = current
        if current is None:
            withheld.setdefault("routes", {})[name] = reason
    result = {**key, "catalogs": verified, "routes": current_routes, "withheld": withheld}
    detail = _exit_detail(native.gameassembly, native.metadata, key, source_inputs, catalogs, routes)
    if detail:
        return {"status": "mismatched", "detail": detail,
                "catalogs": {name: {} for name in catalogs}, "routes": {name: None for name in routes or {}},
                "withheld": {"operation": {"exit": detail}}}
    if report_path is not None:write_canonical_json(Path(report_path), result)
    return {"status": "validated", **result}


def _positioned_recipe(path: Path = CONTRACTS_DIR / "audio_model_view_consumers.json") -> dict[str, Any]:
    """Current named call interfaces, with no inherited guard or owner claims."""
    fact = json.loads(Path(path).read_bytes())
    if set(fact) != {"schema", "status", "methods", "evidenceBoundary"} or (fact["schema"], fact["status"]) != ("endfield.audio-native-consumer-claims.v1", "reviewed"):
        raise ValueError("modelViewPositioned:invalid-claims-contract")
    method, = fact["methods"].values()
    if set(method) != {"type", "method", "contract", "claims"} or len(method["claims"]) != 1 or set(method["claims"][0]) != {"calls"}:
        raise ValueError("modelViewPositioned:unsupported-claims")
    calls = method["claims"][0]["calls"]
    if not calls or len(set(calls)) != len(calls):raise ValueError("modelViewPositioned:empty-or-duplicate-calls")
    return {"nativeMappingId": "model-view-positioned-current-call-interfaces", "consumer": {"type": method["type"], "method": method["method"]},
            "directCalls": [{"targetType": _split(name)[0], "targetMethod": _split(name)[1]} for name in calls]}


def _carried_build_fields(value: Any, rule: Mapping[str, Any], path: str = "") -> list[str]:
    """Paths of build fields that carry a value; the contract records none."""
    found: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            if (key.endswith(tuple(rule["suffixes"])) or key in rule["keys"]) and item is not None:
                found.append(here)
            else:
                found.extend(_carried_build_fields(item, rule, here))
    elif isinstance(value, list):
        for position, item in enumerate(value):
            found.extend(_carried_build_fields(item, rule, f"{path}[{position}]"))
    return found


_CONTRACT_KEYS = frozenset({"schema", "status", "evidenceBoundary", "notes", "buildFieldRule",
                            "catalogs", "routes", "runtimeAnchors", "pendingReview"})


@functools.lru_cache(maxsize=4)
def _contract(path: Path) -> dict[str, Any]:
    fact = json.loads(Path(path).read_bytes())
    if set(fact) != _CONTRACT_KEYS or (fact["schema"], fact["status"]) != (CATALOG_SCHEMA, "reviewed"):
        raise ValueError("audioNativeCatalog.contract:unsupported-schema-or-status")
    rule = fact["buildFieldRule"]
    # The code's own rule is the floor; the contract may only widen it.
    if not (set(_BUILD_KEY_SUFFIXES) <= set(rule["suffixes"]) and _BUILD_KEYS <= set(rule["keys"])):
        raise ValueError("audioNativeCatalog.contract:build-field-rule-narrower-than-code")
    carried = _carried_build_fields(
        {name: fact[name] for name in ("catalogs", "routes", "runtimeAnchors", "pendingReview")}, rule)
    if carried:
        raise ValueError("audioNativeCatalog.contract:build-field-carried:" + ",".join(carried[:5]))
    unknown = sorted(set(fact["routes"]) - set(ROUTE_VERIFIERS) | set(fact["routes"]) & {"modelViewPositioned", "runtimeAnchors"})
    if unknown:
        raise ValueError("audioNativeCatalog.contract:unknown-route:" + ",".join(unknown))
    for chain in fact["pendingReview"]["playbackCallChains"]["chains"].values():
        if not chain.get("id") or not chain.get("systems"):
            raise ValueError("audioNativeCatalog.contract:pending-chain-without-id-or-systems")
    return fact


def reviewed_contract(path: Path = CATALOG_CONTRACT) -> dict[str, Any]:
    """The reviewed by-name catalog (``audio_native.json``), validated and copied."""
    return copy.deepcopy(_contract(Path(path)))


def reviewed_routes() -> dict[str, Mapping[str, Any]]:
    """The native routes and group catalogs this module re-derives, as reviewed."""
    fact = _contract(CATALOG_CONTRACT)
    routes = copy.deepcopy(fact["routes"])
    routes["modelViewPositioned"] = _positioned_recipe()
    routes["runtimeAnchors"] = copy.deepcopy(fact["runtimeAnchors"])
    return routes


def reviewed_catalogs() -> dict[str, Mapping[str, Mapping[str, Any]]]:
    """Every callsite catalog this module re-derives, as reviewed."""
    return copy.deepcopy(_contract(CATALOG_CONTRACT)["catalogs"])


def reviewed_route(name: str) -> dict[str, Any]:
    """One reviewed route by name: ids, labels and semantics, no build field."""
    return copy.deepcopy(_contract(CATALOG_CONTRACT)["routes"][name])


def pending_review() -> dict[str, Any]:
    """Rows never published, each with the reason it cannot be re-proved."""
    return copy.deepcopy(_contract(CATALOG_CONTRACT)["pendingReview"])


def _source_inputs():
    from scripts.game_data.levelscript_reader_inputs import snapshot_complete_reader_inputs
    return snapshot_complete_reader_inputs()


def _exit_detail(gameassembly, metadata, key, source_inputs, catalogs, routes):
    native = check_installed_native_inputs(key["gameAssemblySha256"], key["globalMetadataSha256"],
                                          gameassembly=gameassembly, metadata=metadata)
    if native.status != "validated":return "audioNativeCatalog.native-exit:" + native.status + ":" + str(native.detail)[:500]
    if _source_inputs() != source_inputs:return "audioNativeCatalog.source-exit:complete reader/dependency bytes changed"
    if _catalog_digest({"catalogs": catalogs, "routes": routes or {}}) != key["catalogSha256"]:
        return "audioNativeCatalog.catalog-exit:reviewed catalog or route inputs changed"
    return ""


class _CurrentCatalogs:
    def __init__(self,result):self.result=result;self.owner=None;self.active=True
    def read(self,owner):
        if not self.active or owner is not self.owner:raise ValueError("audioNativeCatalog.inactive-or-wrong-owner")
        return copy.deepcopy(self.result)


@contextmanager
def current_catalogs_operation(native_context, *, report_path=DEFAULT_REPORT):
    """One explicit Audio owner; no saved success or cross-operation admission."""
    if getattr(native_context,"catalog_operation",None) is not None:
        raise ValueError("audioNativeCatalog.nested-or-leaked-operation")
    if not(native_context.gate_verified and native_context.status=="validated"):
        yield native_context
        return
    catalogs=reviewed_catalogs();routes=reviewed_routes();source_inputs=_source_inputs()
    key={"gameAssemblySha256":native_context.gameassembly_sha256.upper(),
         "globalMetadataSha256":native_context.metadata_sha256.upper(),
         "catalogSha256":_catalog_digest({"catalogs":catalogs,"routes":routes})}
    detail=_exit_detail(native_context.gameassembly_path,native_context.metadata_path,key,source_inputs,catalogs,routes)
    if detail:raise ValueError("audioNativeCatalog.entry:"+detail)
    result=rederive_catalogs(catalogs,routes=routes,report_path=None,
                            gameassembly_path=native_context.gameassembly_path,metadata_path=native_context.metadata_path)
    if result.get("status")!="validated":raise ValueError("audioNativeCatalog.proof:"+str(result.get("detail")or result.get("status"))[:500])
    proof=_CurrentCatalogs(result);owner=replace(native_context,catalog_operation=proof);proof.owner=owner
    try:
        yield owner
        detail=_exit_detail(owner.gameassembly_path,owner.metadata_path,key,source_inputs,catalogs,routes)
        if detail:raise ValueError(detail)
        if report_path is not None:write_canonical_json(Path(report_path),result)
    finally:
        proof.active=False;proof.result=None;proof.owner=None


def current_catalogs(native_context: Any) -> dict[str, dict[str, Any]]:
    """The callsite rows to publish for the build ``native_context`` measured.

    The rows re-derived by name on the build the gate measured; otherwise
    none. No reviewed row is published unverified. All catalogs are evaluated once in an explicit Audio operation; standalone
    callers re-prove them on every call.
    """
    catalogs = reviewed_catalogs()
    operation=getattr(native_context,"catalog_operation",None)
    if operation is not None:return {name:dict((operation.read(native_context).get("catalogs")or{}).get(name)or{})for name in catalogs}
    if not (native_context.gate_verified and native_context.validated):
        return {name: {} for name in catalogs}
    result = rederive_catalogs(catalogs, routes=reviewed_routes(),
                              gameassembly_path=native_context.gameassembly_path,
                              metadata_path=native_context.metadata_path)
    return {name: dict((result.get("catalogs") or {}).get(name) or {}) for name in catalogs}


def current_routes(native_context: Any) -> dict[str, dict[str, Any] | None]:
    """The native voice routes to publish; ``None`` for a route that does not hold.

    Shares only the same active explicit operation as ``current_catalogs``.
    """
    routes = reviewed_routes()
    operation=getattr(native_context,"catalog_operation",None)
    if operation is not None:return {name:(operation.read(native_context).get("routes")or{}).get(name)for name in routes}
    if not (native_context.gate_verified and native_context.validated):
        return {name: None for name in routes}
    result = rederive_catalogs(reviewed_catalogs(), routes=routes,
                              gameassembly_path=native_context.gameassembly_path,
                              metadata_path=native_context.metadata_path)
    return {name: (result.get("routes") or {}).get(name) for name in routes}


def overlay_runtime_model(runtime_model: dict[str, Any], native_context: Any) -> dict[str, Any]:
    """Attach the native rows re-derived on the measured build to the runtime model.

    The metadata runtime model carries no build field. Each declared system
    gains its runtime anchors, and AudioMusicSystem its music state groups and
    transitions, as re-proved by name; a system whose playback call chains are
    pending review records that status and the chain ids instead of chains.
    """
    chain_systems: dict[str, list[str]] = defaultdict(list)
    for chain in pending_review()["playbackCallChains"]["chains"].values():
        for system_type in chain["systems"]:
            chain_systems[system_type].append(chain["id"])
    routes = current_routes(native_context) if native_context is not None else {}
    anchors = routes.get("runtimeAnchors") or {}
    groups, transitions = routes.get("musicStateGroups"), routes.get("musicTransitions")
    declared = _contract(CATALOG_CONTRACT)["runtimeAnchors"]
    for system in runtime_model.get("systems") or ():
        system_type = system.get("type")
        if system_type in declared:
            found = (anchors.get("systems") or {}).get(system_type)
            if found:
                system["nativeAnchors"] = found
            system["nativeAnchorStatus"] = "rederivedByNameOnInstalledBuild" if found else "nativeAnchorsUnavailable"
            if (anchors.get("withheld") or {}).get(system_type):
                system["withheldNativeAnchors"] = anchors["withheld"][system_type]
        if system_type in chain_systems:
            system["nativeCallChainStatus"] = "pendingReview"
            system["pendingNativeCallChains"] = sorted(chain_systems[system_type])
        if system_type != "Beyond.Gameplay.Audio.AudioMusicSystem":
            continue
        system["nativeStateGroupStatus"] = "rederivedByNameOnInstalledBuild" if groups else "nativeStateGroupsUnavailable"
        system["nativeStateTransitionStatus"] = (
            "rederivedByNameOnInstalledBuild" if transitions else "nativeStateTransitionsUnavailable")
        if groups:
            system["nativeStateGroups"] = groups
        if transitions:
            system["nativeStateTransitions"] = transitions
    return runtime_model


def withheld_summary(result: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for name, rows in (result.get("withheld") or {}).items():
        counts: dict[str, int] = defaultdict(int)
        for reason in rows.values():
            counts[reason] += 1
        summary[name] = dict(sorted(counts.items()))
    return summary


__all__ = ["pending_review", "rederive_catalogs", "reviewed_catalogs", "reviewed_contract",
           "reviewed_route", "reviewed_routes", "verify_row", "withheld_summary"]
