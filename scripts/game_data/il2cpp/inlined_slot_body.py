"""Speculatively devirtualized slot call whose inlined fast path reaches the selected callback.

A slot dispatcher compiled with guarded devirtualization compares the loaded
slot callback against a few known targets and, on a match, runs an inlined copy
of that target instead of ``call reg``. When the selected callback is one of
those targets, a proof of the indirect path alone no longer covers what runs.

This module proves one such fast path equal to the callback. On the builds seen
so far the inlined copy is a lazy-static-initialization prologue followed by a
direct call to an outlined clone of the callback body. The proof is:

* the fast path, decoded within ``[start, end)`` of the dispatcher, has exactly
  one exit, the instruction after the dispatcher's own ``call reg``;
* its ordered events are one guard-flag compare, accesses to one static cell,
  one class-initialization call, then one call to the clone, in that order
  (the initialization may be inlined ``lock``/``xchg`` code or a helper call);
* the callback's normal-path events (up to its first ``ret``) begin with a prologue naming the same guard
  flag, static cell and class-initialization call, and the rest of its events
  equal the clone's normal-path events in order; the cold-path event sets
  of both bodies are equal.

Evidence tier: ``direct`` structural. Equal ordered event sequences show the
fast path reaches the same helpers, cells and callees in the same order as the
callback. They do not prove register dataflow or cold-path parity; a refusal
proves nothing.
"""
from __future__ import annotations

import re
from typing import Any

from scripts.game_data.il2cpp.string_source_instructions import decode_string_source_instructions

_CALL = re.compile(r'^(call|jmp) 0x([0-9a-f]+)$')
_JCC = re.compile(r'^j(?!mp)\w+ 0x([0-9a-f]+)$')
_ICALL = re.compile(r'^call \[rip[^\]]*=> 0x([0-9a-f]+)\]')
_CELL = re.compile(r'=> 0x([0-9a-f]+)\]')


class Refused(ValueError):
    pass


class _Decoder:
    """One instruction at a time; a range end or an unsupported neighbour does not poison it."""

    def __init__(self, image: Any) -> None:
        self.image = image
        self.base = image.pe.image_base
        self.rows: dict[int, tuple[str, int]] = {}

    def one(self, rva: int) -> tuple[str, int]:
        if rva not in self.rows:
            raw = self.image.pe.bytes_at_va(self.base + rva, 15)
            for size in range(15, 0, -1):
                try:
                    rows = decode_string_source_instructions(self.image.mapper, raw[:size], self.base + rva)
                except Exception:
                    continue
                if rows:
                    row = rows[0]
                    self.rows[rva] = (str(row['text']), len(bytes.fromhex(str(row['bytes']).replace(' ', ''))))
                    break
            else:
                raise Refused(f'inlinedSlot.undecodable:{rva:#x}')
        return self.rows[rva]

    def walk(self, lo: int, hi: int) -> tuple[list[tuple], set[int]]:
        """Ordered events of every path from ``lo`` that stays inside ``[lo, hi)``, plus its exits."""
        seen: set[int] = set()
        work = [lo]
        events: list[tuple] = []
        exits: set[int] = set()
        while work:
            at = work.pop()
            while True:
                if not lo <= at < hi:
                    exits.add(at)
                    break
                if at in seen:
                    break
                seen.add(at)
                text, size = self.one(at)
                after = at + size
                if text.startswith('ret'):
                    events.append((at, 'ret'))
                    break
                match = _CALL.match(text)
                if match:
                    target = int(match.group(2), 16) - self.base
                    if match.group(1) == 'jmp':
                        at = target
                        continue
                    events.append((at, 'call', target))
                    at = after
                    continue
                match = _JCC.match(text)
                if match:
                    work.append(int(match.group(1), 16) - self.base)
                    at = after
                    continue
                match = _ICALL.search(text)
                if match:
                    events.append((at, 'icall', int(match.group(1), 16) - self.base))
                elif text.startswith('call r'):
                    events.append((at, 'callreg'))
                else:
                    for cell in _CELL.findall(text):
                        events.append((at, 'cell', int(cell, 16) - self.base))
                at = after
        return sorted(events), exits


def _family_events(image: Any, decoder: _Decoder, rva: int) -> tuple[list[tuple], set[tuple]]:
    """Ordered events up to the first ``ret``, and the set of the remaining (cold) events.

    The compiler lays out cold fragments in no fixed order across clones, so
    only the normal path keeps its order; cold paths are compared as sets.
    """
    ranges = sorted(tuple(r['runtimeTriple'][:2]) for r in image.unwind_index.family(rva)['ranges'])
    events: list[tuple] = []
    for lo, hi in ranges:
        events += decoder.walk(lo, hi)[0]
    events = sorted(set(events))
    cut = next((i + 1 for i, e in enumerate(events) if e[1] == 'ret'), len(events))
    return [e[1:] for e in events[:cut]], {e[1:] for e in events[cut:]}


def prove(image: Any, *, start: int, end: int, resume: int, callback: int) -> dict[str, Any]:
    """Prove the dispatcher fast path ``[start, end)`` (RVAs) runs ``callback`` (RVA)."""
    decoder = _Decoder(image)
    events, exits = decoder.walk(start, end)
    if exits != {resume}:
        raise Refused(f'inlinedSlot.exits:{sorted(hex(x) for x in exits)}!={resume:#x}')
    calls = [e[2] for e in events if e[1] == 'call']
    if len(calls) < 2 or any(e[1] in ('icall', 'callreg', 'ret') for e in events):
        raise Refused('inlinedSlot.fast-path-shape')
    clone, class_init = calls[-1], calls[-2]
    if events[-1][1:] != ('call', clone):
        raise Refused('inlinedSlot.clone-call-not-last')
    cells = {e[2] for e in events if e[1] == 'cell' and e[2] != 0}
    fast_helpers = set(calls[:-2])

    registered, registered_cold = _family_events(image, decoder, callback)
    cloned, cloned_cold = _family_events(image, decoder, clone)
    try:
        cut = registered.index(('call', class_init)) + 1
    except ValueError:
        raise Refused('inlinedSlot.callback-lacks-class-init') from None
    prologue, rest = registered[:cut], registered[cut:]
    prologue_cells = {e[1] for e in prologue if e[0] == 'cell'}
    prologue_helpers = {e[1] for e in prologue if e[0] == 'call'} - {class_init}
    if prologue_cells != cells:
        raise Refused(f'inlinedSlot.prologue-cells:{sorted(map(hex, prologue_cells))}!={sorted(map(hex, cells))}')
    if len(prologue_helpers) > 1 or len(fast_helpers) > 1:
        raise Refused('inlinedSlot.prologue-helpers')
    if rest != cloned:
        raise Refused(f'inlinedSlot.clone-events-differ:{len(rest)}!={len(cloned)}')
    if registered_cold != cloned_cold:
        raise Refused(f'inlinedSlot.cold-events-differ:{sorted(map(str, registered_cold ^ cloned_cold))[:6]}')
    return dict(
        profile='inlined-slot-prologue-plus-outlined-clone.v1',
        fastPathRva=[start, end],
        resumeRva=resume,
        callbackRva=callback,
        cloneRva=clone,
        classInitializationRva=class_init,
        staticCellRvas=sorted(cells),
        clonedEventCount=len(cloned),
        evidenceBoundary='direct',
        note='Fast path = callback prologue (same guard flag, static cell and class init) then a direct call to an outlined clone whose ordered events equal the rest of the callback.',
    )
