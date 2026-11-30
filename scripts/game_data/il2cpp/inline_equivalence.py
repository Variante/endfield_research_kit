"""Inline-expansion event equivalence between an optimized clone and a registered body.

IL2CPP emits specialized copies of shared generic methods (for example an
optimized ``MemoryPackReader.ReadValue`` with its formatter provider inlined)
that have no metadata registration of their own. This module compares such a
clone with the registered generic body it is claimed to equal.

Each body's *events* are its observable external effects as decoded from the
complete pdata family (primary range plus chained fragments):

* ``('call', rva)`` -- a direct call, or a jump that leaves the family;
* ``('icall', cell)`` -- an indirect call through a RIP-relative cell;
* ``('callreg',)`` -- a register call;
* ``('cell', rva)`` -- any other RIP-relative memory reference.

A ``lea`` of a pdata entry is a code pointer, not a cell. ``expand`` inlines a
callee only when the opposite side does not call it, recursively, and resolves
a ``call reg`` to the code pointers the inlined caller supplied. Two bodies are
*event-equivalent* when both expansions reach the same event set.

Evidence tier: ``direct`` structural equivalence. Equal event sets show both
bodies reach the same helpers, metadata/usage cells and dispatch targets on the
selected image; they do not prove register dataflow, argument order or
error-path parity, which callers must still bound with their own instruction
windows. A refusal (non-empty difference or expansion limit) proves nothing.
"""
from __future__ import annotations

import re
from typing import Any

from scripts.game_data.il2cpp.string_source_instructions import decode_string_source_instructions

_CALL = re.compile(r'^(call|jmp) 0x([0-9a-f]+)$')
_ICALL = re.compile(r'^call \[rip[^\]]*=> 0x([0-9a-f]+)\]')
_CELL = re.compile(r'=> 0x([0-9a-f]+)\]')


class EventIndex:
    """Decoded event sets of pdata families in one selected image."""

    def __init__(self, image: Any) -> None:
        self.image = image
        self.base = image.pe.image_base
        self._events: dict[int, tuple[frozenset, frozenset]] = {}
        self._rows: dict[int, list] = {}

    def ranges(self, rva: int) -> list[tuple[int, int, list[dict[str, Any]]]]:
        if rva not in self._rows:
            out = []
            for part in self.image.unwind_index.family(rva)['ranges']:
                start, end = part['runtimeTriple'][:2]
                rows = decode_string_source_instructions(
                    self.image.mapper, self.image.pe.bytes_at_va(self.base+start, end-start), self.base+start)
                out.append((start, end, rows))
            self._rows[rva] = out
        return self._rows[rva]

    def is_entry(self, rva: int) -> bool:
        try:
            return self.image.unwind_index.resolve(rva) == rva
        except Exception:
            return False

    def events(self, rva: int) -> tuple[frozenset, frozenset]:
        if rva in self._events:
            return self._events[rva]
        events: set = set()
        pointers: set = set()
        ranges = self.ranges(rva)
        inside = lambda target: any(a <= target < b for a, b, _ in ranges)
        for _start, _end, rows in ranges:
            for row in rows:
                text = row['text']
                match = _CALL.search(text)
                if match:
                    target = int(match.group(2), 16)-self.base
                    if match.group(1) == 'call' or not inside(target):
                        events.add(('call', target))
                    continue
                match = _ICALL.search(text)
                if match:
                    events.add(('icall', int(match.group(1), 16)-self.base))
                    continue
                if text.startswith('call r'):
                    events.add(('callreg',))
                    continue
                for cell in _CELL.findall(text):
                    cell = int(cell, 16)-self.base
                    if text.startswith('lea') and self.is_entry(cell):
                        pointers.add(cell)
                    else:
                        events.add(('cell', cell))
        self._events[rva] = (frozenset(events), frozenset(pointers))
        return self._events[rva]

    def expand(self, root: int, opposite: set, *, limit: int = 32) -> tuple[set, list, bool]:
        """Inline callees absent from ``opposite``; ``complete`` is False at the limit."""
        events, pointers = self.events(root)
        events, pointers, inlined = set(events), set(pointers), []
        for _ in range(limit):
            if ('callreg',) in events and ('callreg',) not in opposite and pointers:
                events.discard(('callreg',))
                events |= {('call', p) for p in pointers}
                inlined.append(('codePointer', sorted(pointers)))
            candidates = sorted(e for e in events if e[0] == 'call' and e not in opposite and self.is_entry(e[1]))
            if not candidates:
                return events, inlined, True
            event = candidates[0]
            events.discard(event)
            sub, sub_pointers = self.events(event[1])
            events |= sub
            pointers |= sub_pointers
            inlined.append(event[1])
        return events, inlined, False


def compare(index: EventIndex, clone: int, registered: int) -> dict[str, Any]:
    """Expand both sides toward each other and report the residual difference."""
    clone_events = set(index.events(clone)[0])
    registered_events, into_registered, ok1 = index.expand(registered, clone_events)
    clone_events, into_clone, ok2 = index.expand(clone, registered_events)
    registered_events, more, ok3 = index.expand(registered, clone_events)
    return dict(
        equivalent=ok1 and ok2 and ok3 and clone_events == registered_events,
        complete=ok1 and ok2 and ok3,
        onlyClone=sorted(clone_events-registered_events, key=str),
        onlyRegistered=sorted(registered_events-clone_events, key=str),
        inlinedIntoClone=[x for x in into_clone if isinstance(x, int)],
        inlinedIntoRegistered=[x for x in into_registered+more if isinstance(x, int)],
        codePointers=sorted({p for x in into_clone+into_registered+more if isinstance(x, tuple) for p in x[1]}),
        commonEvents=len(clone_events & registered_events),
    )
