"""Codegen-agnostic element program for ``LevelInteractiveData`` Deserialize.

Replaces the byte template ``levelscript_interactive_sources.element_program``
for the field-read half of the proof. ``field_events.store_events`` reports
every store into the two metadata-owned holders (``LevelEntityData`` through
the wrapper base holder, ``LevelInteractiveData`` through the cache holder or
``GetValue``); this module requires that those stores are exactly the declared
MemoryPack members, in declared wire order, each with the width of its field
type and a source compatible with that type:

=================  ==============================================  ===========
declared kind      admitted source                                  wire bytes
=================  ==============================================  ===========
4-byte enum        inline 4-byte span                               4
``scalar64``       inline 8-byte span or the ``qword`` helper       8
``string``         the pooled-string helper (``pool``)              4
``bool``           inline 1-byte span normalized ``!= 0`` or
                   the ``bool`` helper                              1
``float32``        the ``float`` helper or an inline 4-byte span    4
``Vector3``        one inline 12-byte span stored as 8 + 4 bytes    12
reference          ``ReadPackable``/``ReadValue`` clone with the
                   ``rdx`` type cell loaded for it                  reference
=================  ==============================================  ===========

The rows keep the v2 ``fields``/``typedUsages`` vocabulary, so the typed-child
joins (usage context of each cell, reader-clone target) are unchanged.

Evidence tier: ``direct`` structural over the selected body. It proves
destination, order, width and source family of each store on the normal
path. It does not prove the null/new-wrapper prologue branches or cold
failure paths; those remain with the wrapper-constructor/create joins.
"""
from __future__ import annotations

from typing import Any

from scripts.game_data.il2cpp.field_events import classify, store_events

BOUNDARY = ('Ordered metadata-owned holder stores of the selected Deserialize family, each with its '
            'declared width and source family (inline span, scalar helper, pooled string, typed reader '
            'clone). Wrapper null/new branches, cold paths and helper bodies are proved by their own joins.')


def _fail(check: str, detail: Any) -> None:
    raise ValueError(f'levelscriptInteractiveEvents.{check}: {str(detail)[:400]}')


def _row(field: dict[str, Any], events: list[dict[str, Any]], symbols: dict[str, int], base: int) -> tuple[dict[str, Any], dict[str, Any] | None]:
    name, kind, type_name = field['name'], field['kind'], field['typeName']
    cls = [classify(e, symbols) for e in events]
    first = cls[0]
    call = (lambda c: {'sourceCall': c['sourceCall']} if 'sourceCall' in c else {})
    if type_name == 'UnityEngine.Vector3':
        ok = (len(events) == 2 and [e['width'] for e in events] == [8, 4]
              and all(c['sourceKind'] == 'inline' and c['spanWidth'] == 12 for c in cls)
              and [c['spanOffset'] for c in cls] == [0, 8] and cls[0]['spanCheck'] == cls[1]['spanCheck'])
        if not ok:
            _fail('vector3-source', (name, cls))
        return {'field': name, 'sourceKind': 'rawVector3', 'wireBytes': 12}, None
    if len(events) != 1:
        _fail('store-count', (name, len(events)))
    width = events[0]['width']
    sk = first['sourceKind']
    if kind == 'enum' and width == 4 and sk == 'inline' and first['spanWidth'] == 4 and first['readWidth'] == 4:
        return {'field': name, 'sourceKind': 'rawDword', 'wireBytes': 4}, None
    if kind == 'scalar64' and width == 8 and (sk == 'qword' or sk == 'inline' and first['spanWidth'] == 8 and first['readWidth'] == 8):
        return {'field': name, **call(first), 'sourceKind': 'qword', 'wireBytes': 8}, None
    if kind == 'string' and width == 8 and sk == 'pool':
        return {'field': name, **call(first), 'sourceKind': 'pool', 'wireBytes': 4}, None
    if kind == 'bool' and width == 1 and (sk == 'bool' or sk == 'inline' and first['spanWidth'] == 1
                                          and first['readWidth'] == 1 and first.get('normalize') == 'nonzero'):
        return {'field': name, **call(first), 'sourceKind': 'bool', 'wireBytes': 1}, None
    if kind == 'float32' and width == 4 and (sk == 'float' or sk == 'inline' and first['spanWidth'] == 4):
        return {'field': name, **call(first), 'sourceKind': 'float', 'wireBytes': 4}, None
    if kind in ('list', 'object') and width == 8 and sk in ('packable', 'condition'):
        if 'cell' not in first:
            _fail('typed-cell-missing', name)
        usage = {'field': name, 'instruction': first['cellInstruction'], 'cell': base + first['cell'],
                 'call': first['sourceCall'], 'kind': sk}
        return {'field': name, 'sourceKind': sk, 'wireBytes': None}, usage
    _fail('source-kind', (name, kind, type_name, width, first))
    raise AssertionError


def element_events_program(image: Any, entry_rva: int, fields: list[dict[str, Any]], symbols: dict[str, int], *,
                           reader: dict[str, int], holder_base: int, holder_cache: int,
                           cache_getter: int, base_owner: str, cache_owner: str) -> dict[str, Any]:
    """The v3 element program; ``symbols`` are RVAs of the scalar helpers and reader clones."""
    base = image.pe.image_base
    events = store_events(image, entry_rva, reader=reader, holder_base=holder_base,
                          holder_cache=holder_cache, cache_getters=(cache_getter,))
    holder_of = {base_owner: 'base', cache_owner: 'cache'}
    expected = []
    for f in fields:
        owner, _type, offset = f['field']
        if owner not in holder_of:
            _fail('field-owner', f['name'])
        if f['typeName'] == 'UnityEngine.Vector3':
            expected += [(holder_of[owner], offset, f['name']), (holder_of[owner], offset + 8, f['name'])]
        else:
            expected.append((holder_of[owner], offset, f['name']))
    actual = [(e['holder'], e['offset']) for e in events]
    if actual != [(h, o) for h, o, _ in expected]:
        _fail('store-order', {'expected': [(h, o) for h, o, _ in expected], 'actual': actual})
    by_field: dict[str, list[dict[str, Any]]] = {}
    for (_h, _o, name), e in zip(expected, events):
        by_field.setdefault(name, []).append(e)
    rows, usages = [], []
    for f in fields:
        row, usage = _row(f, by_field[f['name']], symbols, base)
        rows.append(row)
        if usage:
            usages.append(usage)
    return {'fields': rows, 'typedUsages': usages, 'storeInstructions': [e['va'] for e in events],
            'memberCount': len(fields), 'wrapperBaseHolder': holder_base, 'wrapperCacheHolder': holder_cache,
            'boundary': BOUNDARY}
