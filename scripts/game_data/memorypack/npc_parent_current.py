"""Current-codegen field transfers of the mixed NPC parent ``Deserialize``.

Older client builds compiled ``NpcRuntimeProxyDataForMemoryPack.Deserialize``
as a run of generated setter calls between a ``cmp r14b, <memberCount>``
header and the last root store, and :mod:`npc_parent_programs` pins those
byte programs. Newer builds inline every setter and most scalar reads into the
body, so no setter, copy forwarder or array-entry call remains. This module
proves the same per-member facts from :func:`field_events.store_events`:

* the three holders are the selected ``__instance``/``__realInstance`` fields
  of the wrapper chain (the ``LevelEntityData`` base slot, the
  ``LevelNpcData`` instance returned by that wrapper's ``get___instance``,
  and the root ``NpcRuntimeProxyData`` cache slot);
* every wrapper member is stored exactly once (a Vector3 as one 12-byte inline
  span split into a qword and a dword) at its exact metadata field offset and
  width, in wire order, and nothing else is stored into those holders;
* each value comes from the kind's single reader source: one shared helper per
  primitive kind (proved by the caller with the maintained scalar provers), a
  4-byte inline span for enums and nominal int32 values, a typed
  ``MemoryPackReader`` request whose RDX/R8 context cell resolves to the
  member's closed method, or an out-reference written by a typed call
  (``ReadValue<LangKey>`` 16-byte struct return, the AI dictionary
  ``DeserializeV2`` out argument);
* the property-count header compares the member count.

Rows keep the legacy ``fieldTransfers`` shape (``field``, ``mode``,
``sourceCall``, ``target``, ``contextLoad``, ``startVA``, ``endVA``) so the
NPC battle/extra/runtime consumers read them unchanged.

Evidence tier: ``direct`` structural for the normal existing-or-new wrapper
path. Cold failure paths, the null path and helper bodies are not claimed here.
"""
from __future__ import annotations

from typing import Any

from scripts.game_data.il2cpp.field_events import family_rows, store_events

_PRIMITIVE = {'bool': 1, 'scalar32': 4, 'scalar64': 8, 'float32': 4}


def _fail(check: str, detail: Any = '') -> None:
    raise ValueError(f'npcParent.current.{check}:{str(detail)[:600]}')


def _va(value: Any) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


def mode_for(member: Any) -> str:
    if member.name == 'overrideAIBehaviorDataDictionary':
        return 'outref-dictionary'
    if member.declared_type == 'int[]':
        return 'int32-array'
    if member.declared_type == 'UnityEngine.Vector3':
        return 'vector12'
    if member.declared_type in ('Beyond.Gameplay.Core.GameplayTag', 'Beyond.Audio.AudioId'):
        return 'inline4'
    if member.declared_type == 'Beyond.LangKey':
        return 'hidden16'
    return 'ordinary'


def has_header(image: Any, pointer_rva: int, count: int) -> bool:
    """The current property-count header: one ``cmp <byte reg>, count`` in the family."""
    want = f', {count:#x}'
    return sum(1 for r in family_rows(image, pointer_rva)
               if str(r['text']).startswith('cmp ') and str(r['text']).endswith(want)
               and str(r['text']).split()[1].rstrip(',') in ('dil', 'sil', 'bpl', 'bl', 'cl', 'dl', 'al')
               or str(r['text']).startswith('cmp r') and str(r['text']).split()[1].rstrip(',').endswith('b')
               and str(r['text']).endswith(want)) == 1


def field_transfers(image: Any, ctx: Any, build: Any, wrapper: Any, pointer_rva: int,
                    offsets: dict[str, int]) -> dict[str, Any]:
    base = image.pe.image_base
    entity = 'Beyond.MemoryPack.Beyond_Gameplay_LevelEntityDataForMemoryPack'
    npc = 'Beyond.MemoryPack.Beyond_Gameplay_LevelNpcDataForMemoryPack'
    if not has_header(image, pointer_rva, len(wrapper.members)):
        _fail('property-count-header', len(wrapper.members))
    entity_slot = ctx.field(entity + '::__instance')
    npc_slot = ctx.field(npc + '::__realInstance')
    root_slot = ctx.field(wrapper.name + '::__realInstance')
    if (entity_slot[1], npc_slot[1], root_slot[1]) != (
            'Beyond.Gameplay.LevelEntityData', 'Beyond.Gameplay.LevelNpcData', wrapper.wrapped_type):
        _fail('holder-types', (entity_slot, npc_slot, root_slot))
    getter = image.body_index.body(npc, 'get___instance').pointer - base
    reader = dict(currentPtr=offsets['currentPtr'], bufferLength=offsets['bufferLength'])
    owners = {'Beyond.Gameplay.LevelEntityData': 'entity', 'Beyond.Gameplay.LevelNpcData': 'npc',
              wrapper.wrapped_type: 'root'}
    events = [dict(e, holder='entity') for e in store_events(
        image, pointer_rva, reader=reader, holder_base=entity_slot[2], holder_cache=-1) if e['holder'] == 'base']
    events += [dict(e, holder='root') for e in store_events(
        image, pointer_rva, reader=reader, holder_base=-1, holder_cache=root_slot[2]) if e['holder'] == 'cache']
    events += [dict(e, holder='npc') for e in store_events(
        image, pointer_rva, reader=reader, holder_base=-1, holder_cache=-2, cache_getters=(getter,))
        if e['holder'] == 'cache']
    events.sort(key=lambda e: _va(e['va']))
    expected = []
    for m in wrapper.members:
        owner = build.wrappers[m.declaring_wrapper].wrapped_type
        field = ctx.field(owner + '::' + m.name)
        if field[1] != m.declared_type and not (m.kind == 'array' and field[1] == m.declared_type):
            _fail('field-type', (m.name, field))
        holder = owners.get(owner) or _fail('field-owner', (m.name, owner))
        mode = mode_for(m)
        if mode == 'vector12':
            expected += [(m, mode, holder, field[2], 8, 0), (m, mode, holder, field[2] + 8, 4, 1)]
        elif mode == 'hidden16':
            expected.append((m, mode, holder, field[2], 16, None))
        elif mode == 'inline4' or m.kind == 'enum':
            expected.append((m, mode, holder, field[2], 4, None))
        elif m.kind in _PRIMITIVE:
            expected.append((m, mode, holder, field[2], _PRIMITIVE[m.kind], None))
        else:
            expected.append((m, mode, holder, field[2], 8, None))
    actual = [(e['holder'], e['offset'], e['width']) for e in events]
    if actual != [(x[2], x[3], x[4]) for x in expected]:
        diff = next((i for i, (a, x) in enumerate(zip(actual, expected)) if a != (x[2], x[3], x[4])), min(len(actual), len(expected)))
        _fail('store-order', dict(index=diff, actual=actual[diff:diff + 3],
                                  expected=[(x[0].name, x[2], x[3], x[4]) for x in expected[diff:diff + 3]],
                                  counts=(len(actual), len(expected))))
    rows: list[dict[str, Any]] = []
    helpers: dict[str, int] = {}
    span = None
    for (m, mode, _holder, _offset, _width, part), e in zip(expected, events):
        src = e['source']
        store = _va(e['va'])
        if mode == 'vector12':
            if not (src[0] == 'inline' and src[1] == 12 and (src[2], src[3]) == ((0, 8), (8, 4))[part]):
                _fail('vector3-inline-span', (m.name, src))
            if part == 1:
                if src[4] != span:
                    _fail('vector3-same-span', m.name)
                rows[-1]['endVA'] = store
                continue
            span = src[4]
            rows.append(dict(field=m.name, mode=mode, sourceCall=None, target=None, contextLoad=None,
                             inlineSpan=dict(bytes=12, cursorLoad=src[4]), startVA=src[4], endVA=store))
            continue
        if mode == 'inline4' or m.kind == 'enum':
            if not (src[0] == 'inline' and src[1:4] == (4, 0, 4)):
                _fail('inline4-span', (m.name, src))
            rows.append(dict(field=m.name, mode=mode, sourceCall=None, target=None, contextLoad=None,
                             inlineSpan=dict(bytes=4, cursorLoad=src[4]), startVA=src[4], endVA=store))
            continue
        if mode in ('hidden16', 'outref-dictionary'):
            reg = 'rcx' if mode == 'hidden16' else 'rdx'
            if not (src[0] == 'outref' and src[4] == reg and src[3]):
                _fail('outref-source', (m.name, src))
        elif src[0] != 'call':
            _fail('call-source', (m.name, src))
        target, call, cell = src[1], src[2], src[3]
        typed = m.kind in ('object', 'list', 'array') or mode in ('hidden16', 'outref-dictionary')
        if typed != bool(cell):
            _fail('typed-request', (m.name, cell))
        if not typed:
            key = m.kind
            if helpers.setdefault(key, target) != target:
                _fail('one-helper-per-kind', (key, m.name))
        rows.append(dict(field=m.name, mode=mode, sourceCall=call, target=base + target,
                         contextLoad=dict(va=f'{cell["instruction"]:#x}') if cell else None,
                         startVA=call, endVA=store))
    return dict(fieldTransfers=rows, helpers={k: base + v for k, v in helpers.items()},
                getter=base + getter, storeInstructions=[_va(e['va']) for e in events])
