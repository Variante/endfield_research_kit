"""Address-ordered normal-path events of one method family, matched symbolically.

A byte template pins one register allocation and instruction schedule; a client
rebuild that reallocates registers refuses it even when the method calls the
same helpers through the same metadata cells in the same order. This module
reduces a body to its ordered external events and matches them against a
symbolic pattern:

* ``('call', VA)`` / ``('jmp', VA)`` -- a direct call, or a jump to a VA;
* ``('icall', cell)`` -- an indirect call through a RIP-relative cell;
* ``(mnemonic, cell)`` -- any other instruction touching a RIP-relative cell
  (``mov``, ``cmp``, ``lea`` ...);
* ``('imm', reg, value)`` -- ``mov ecx/edx, imm32`` (dispatch selectors and
  flag arguments);
* ``('ret',)``.

``normal_events`` keeps the events of the entry's primary range in address
order up to and including its first ``ret``. That is the normal path of the
methods this is used on (the compiler places cold paths after the epilogue);
a pattern that names every event of that prefix therefore pins the order of
the normal path's helper calls and cell reads.

Evidence tier: ``direct`` structural. A match proves which helpers and
metadata cells the normal path reaches, in order. It does not prove register
dataflow, branch predicates or cold-path parity; a consumer that needs those
keeps its own bounded claims.
"""
from __future__ import annotations

import re
from typing import Any

from scripts.game_data.il2cpp.string_source_instructions import decode_string_source_instructions

_CALL = re.compile(r'^(call|jmp) 0x([0-9a-f]+)$')
_CELL = re.compile(r'=> 0x([0-9a-f]+)\]')
_IMM = re.compile(r'^mov (ecx|edx), 0x([0-9a-f]+)$')


def events_from_rows(rows: list[dict[str, Any]], *, label: str = 'orderedEvents') -> list[tuple]:
    out: list[tuple] = []
    for row in rows:
        text = str(row['text'])
        m = _CALL.match(text)
        if m:
            out.append((m.group(1), int(m.group(2), 16)))
            continue
        m = _CELL.search(text)
        if m:
            out.append(('icall' if text.startswith('call') else text.split()[0], int(m.group(1), 16)))
            continue
        if text.startswith('ret'):
            out.append(('ret',))
            return out
        m = _IMM.match(text)
        if m:
            out.append(('imm', m.group(1), int(m.group(2), 16)))
    raise ValueError(f'{label}.no-normal-return')


def normal_events(image: Any, entry_rva: int, *, whole_family: bool = False) -> list[tuple]:
    """Ordered events of the primary range of ``entry_rva`` through its first ``ret``.

    ``whole_family`` reads the address-ordered rows of the complete unwind
    family instead, for bodies whose unwind info splits the normal path
    before its ``ret`` (a mid-body prologue change opens a new range).
    """
    base = image.pe.image_base
    if whole_family:
        from scripts.game_data.il2cpp.field_events import family_rows
        rows = family_rows(image, entry_rva)
    else:
        family = image.unwind_index.family(entry_rva)['ranges']
        primary = [r['runtimeTriple'][:2] for r in family if r['runtimeTriple'][0] == entry_rva]
        if len(primary) != 1:
            raise ValueError(f'orderedEvents.primary-range-missing: {entry_rva:#x}')
        start, end = primary[0]
        rows = decode_string_source_instructions(image.mapper, image.pe.bytes_at_va(base + start, end - start), base + start)
    try:
        return events_from_rows(rows)
    except ValueError:
        raise ValueError(f'orderedEvents.no-normal-return: {entry_rva:#x}') from None


def match(events: list[tuple], pattern: list[tuple], *, label: str) -> dict[str, int]:
    """Match ``events`` exactly against ``pattern``; return the captured cells.

    A pattern item is an event tuple whose last element is either a concrete
    value or a capture name (``str`` beginning with ``'$'``). A capture used
    twice must bind the same value both times.
    """
    if len(events) != len(pattern):
        raise ValueError(f'{label}.event-count: expected={len(pattern)} actual={len(events)} '
                         f'events={[_show(e) for e in events][:40]}')
    captured: dict[str, int] = {}
    for i, (event, want) in enumerate(zip(events, pattern)):
        if len(event) != len(want) or event[:-1] != want[:-1]:
            raise ValueError(f'{label}.event[{i}]: expected={want} actual={_show(event)}')
        value, slot = event[-1], want[-1]
        if isinstance(slot, str) and slot.startswith('$'):
            if captured.setdefault(slot[1:], value) != value:
                raise ValueError(f'{label}.capture-mismatch[{i}]: {slot} {captured[slot[1:]]:#x} != {value:#x}')
        elif value != slot:
            raise ValueError(f'{label}.event[{i}]: expected={_show(want)} actual={_show(event)}')
    return captured


def _show(event: tuple) -> str:
    return ' '.join(hex(x) if isinstance(x, int) else str(x) for x in event)


def leaf_rows(image: Any, rva: int, *, limit: int = 0x400) -> list[dict[str, Any]]:
    """Decoded rows of a leaf body with no unwind entry, through its last ``ret``.

    A leaf (no stack frame) has no ``.pdata`` entry, so its extent is the
    shortest decodable prefix that ends in ``ret`` and whose every branch
    target lies inside it.
    """
    base = image.pe.image_base
    raw = image.pe.bytes_at_va(base + rva, limit)
    for n in range(1, limit + 1):
        if raw[n - 1] != 0xC3:
            continue
        try:
            rows = decode_string_source_instructions(image.mapper, raw[:n], base + rva)
        except (ValueError, IndexError):
            continue
        targets = [int(m.group(2), 16) for r in rows if (m := re.match(r'^(j\w+|jcc) 0x([0-9a-f]+)$', str(r['text'])))]
        if str(rows[-1]['text']).startswith('ret') and all(base + rva <= t < base + rva + n for t in targets):
            return rows
    raise ValueError(f'orderedEvents.leaf-extent: {rva:#x}')
