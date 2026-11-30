"""Ordered field-store program for wrapper ``Deserialize`` bodies whose base setters are inlined.

Older client builds called one generated ``set___X__`` per member, so the byte
templates in the ``*_sources`` modules pinned each call. Newer builds inline
those setters (and some scalar or vector reads) into ``Deserialize``. This
module proves the same facts from :func:`field_events.store_events`: every
planned member is stored once, in wire order, at its exact original offset and
width, from the direct result of one reader helper call per value kind, a
Vector2 from the x/y halves of one call, or a Vector3 from one inline 12-byte
span read. Typed requests keep their RDX cell for the caller's typed-usage gate.

Evidence tier: ``direct`` structural for the normal (existing or new wrapper)
path. The null path, cold failure paths and helper bodies are not claimed here;
callers keep their own gates for helpers, allocations and typed requests.
"""
from __future__ import annotations

from typing import Any

# declared type -> (value kind, store width per event, typed request expected)
KINDS = {
    'bool': ('bool', 1, False), 'float': ('single', 4, False), 'int': ('int32', 4, False),
    'uint': ('uint32', 4, False), 'ulong': ('uint64', 8, False), 'long': ('int64', 8, False),
    'string': ('pool', 8, False), 'UnityEngine.Vector2': ('vector2', 4, True),
    'UnityEngine.Vector3': ('vector3', None, False),
}


def _kind(type_name: str, references: dict[str, str]) -> tuple[str, int | None, bool]:
    if type_name in KINDS:
        return KINDS[type_name]
    if type_name.startswith('System.Collections.Generic.List`1<'):
        return ('list', 8, True)
    if type_name in references:
        return (references[type_name], 8, True)
    raise ValueError(f'inlinedSetterEvents.kind:{type_name}')


def _fail(label: str, check: str, detail: Any = '') -> None:
    raise ValueError(f'{label}.events.{check}:{str(detail)[:400]}')


def ordered_store_program(image: Any, entry_rva: int, plan: list[tuple[str, str, int]], *, allocate: int,
                          label: str, references: dict[str, str] | None = None,
                          holder_base: int = 16) -> dict[str, Any]:
    """Prove ``plan`` = ``[(member, declared type, original offset), ...]`` in wire order.

    ``references`` maps a declared reference type to its read kind (e.g. a
    nested record read through ``ReadPackable`` -> ``'reference'``).
    ``allocate`` is the absolute allocation helper VA; the single new-wrapper
    allocation site that loads its class cell into RCX is returned.
    """
    from scripts.game_data.il2cpp.field_events import family_rows, store_events
    from scripts.game_data.memorypack import scalar_param_native as scalar
    base = image.pe.image_base
    o = scalar.reader_offsets(image, label)
    events = store_events(image, entry_rva, reader=dict(currentPtr=o['currentPtr'], bufferLength=o['bufferLength']),
                          holder_base=holder_base, holder_cache=-1)
    expected = []
    for name, type_name, offset in plan:
        kind, width, typed = _kind(type_name, references or {})
        if kind == 'vector2':
            expected += [(name, kind, offset + 4 * i, 4, typed, i) for i in range(2)]
        elif kind == 'vector3':
            # one inline 12-byte span: qword x/y then dword z
            expected += [(name, kind, offset, 8, typed, 0), (name, kind, offset + 8, 4, typed, 1)]
        else:
            expected.append((name, kind, offset, width, typed, None))
    actual = [(e['holder'], e['offset'], e['width']) for e in events]
    if actual != [('base', x[2], x[3]) for x in expected]:
        _fail(label, 'store-order', {'expected': [(x[2], x[3]) for x in expected], 'actual': actual})
    reads: list[dict[str, Any]] = []
    targets: dict[str, int] = {}
    previous: Any = None
    for (name, kind, _offset, _width, typed, part), e in zip(expected, events):
        src = e['source']
        if kind == 'vector3':
            if not (isinstance(src, tuple) and src[0] == 'inline' and src[1] == 12
                    and src[2] == (0, 8)[part] and src[3] == (8, 4)[part]):
                _fail(label, 'vector3-inline-span', (name, src))
            if part == 1:
                if src[4] != previous:
                    _fail(label, 'vector3-same-span', name)
                continue
            previous = src[4]
            reads.append(dict(fieldName=name, kind=kind, inlineSpan=dict(bytes=12, cursorLoad=src[4]),
                              sourceCall=None, sourceTarget=None, typedUsage=None))
            continue
        if part is not None:
            if not (isinstance(src, tuple) and src[0] == 'part' and src[2] == part):
                _fail(label, 'vector2-part', name)
            src = src[1]
            if part == 1:
                if src != previous:
                    _fail(label, 'vector2-same-call', name)
                continue
        if not (isinstance(src, tuple) and src[0] == 'call'):
            _fail(label, 'direct-call-source', (name, src))
        previous = src
        _c, target, call, cell = src
        if targets.setdefault(kind, target) != target:
            _fail(label, 'one-helper-per-kind', kind)
        if typed != (cell is not None):
            _fail(label, 'typed-request', name)
        reads.append(dict(fieldName=name, kind=kind, sourceCall=call, sourceTarget=base + target,
                          typedUsage=dict(instruction=cell['instruction'], cell=base + cell['cell']) if typed else None))
    rows = family_rows(image, entry_rva)
    allocation = None
    for prev, row in zip(rows, rows[1:]):
        if str(row['text']) == f'call {allocate:#x}' and str(prev['text']).startswith('mov rcx, [rip'):
            if allocation is not None:
                _fail(label, 'one-wrapper-allocation')
            va = int(prev['va'], 16) if isinstance(prev['va'], str) else prev['va']
            allocation = dict(instruction=va, cell=int(str(prev['text']).rsplit('=> ', 1)[1].rstrip(']'), 16))
    if allocation is None:
        _fail(label, 'wrapper-allocation')
    return dict(proofKind='ordered-field-events', typedAllocation=allocation, orderedReads=reads,
                storeInstructions=[e['va'] for e in events], symbols={k: base + v for k, v in targets.items()},
                recordMemberCount=len(plan), normalReturn=True, nullPathClaimed=False, childGrammarAdmitted=False,
                wholeOwnerAdmitted=False, liveFormatterSelectionObserved=False)
