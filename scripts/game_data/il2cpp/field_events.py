"""Codegen-agnostic field-store events of one MemoryPack ``Deserialize`` body.

The byte templates in ``memorypack/*_sources.py`` pin one compiler output, so a
client rebuild that renames registers, inlines a scalar helper or changes the
write-barrier sequence refuses them even when the stored layout is unchanged.
This module instead runs a small abstract interpreter over the complete unwind
family of an entry, in address order, and reports what each field store reads:

* ``inline:W``   -- an inline ``MemoryPackReader`` span read of ``W`` bytes:
  ``cmp dword [reader+bufferLength], W`` .. load ``[reader+currentPtr]`` ..
  ``add qword [reader+currentPtr], W`` (12-byte reads split into a qword and a
  dword of the same span);
* ``call:RVA``   -- the value returned by a direct call (``rax``/``xmm0``),
  with the ``rdx`` RIP cell loaded for it (``cell``) when one was loaded;
* stores are attributed to a *holder*: ``base`` = ``[[valueRef]+holderBase]``,
  ``cache`` = ``[[valueRef]+holderCache]`` or the instance returned by a
  call whose ``rcx`` was the wrapper (``GetValue``).

Evidence tier: ``direct`` structural. It proves which source each in-order
store of a selected holder offset takes and its width; it does not prove the
cold failure paths, branch predicates or helper bodies (those keep their own
gates). Values flow only through register copies the interpreter models;
anything else is ``unknown`` and refuses at the consumer.
"""
from __future__ import annotations

import re
from typing import Any

from scripts.game_data.il2cpp.string_source_instructions import decode_string_source_instructions

_REG64 = {
    'rax': 'rax', 'eax': 'rax', 'ax': 'rax', 'al': 'rax', 'rbx': 'rbx', 'ebx': 'rbx', 'bl': 'rbx',
    'rcx': 'rcx', 'ecx': 'rcx', 'cl': 'rcx', 'rdx': 'rdx', 'edx': 'rdx', 'dl': 'rdx',
    'rsi': 'rsi', 'esi': 'rsi', 'sil': 'rsi', 'rdi': 'rdi', 'edi': 'rdi', 'dil': 'rdi',
    'rbp': 'rbp', 'ebp': 'rbp', 'bpl': 'rbp', 'rsp': 'rsp',
}
for _n in range(8, 16):
    for _s in ('', 'd', 'w', 'b'):
        _REG64[f'r{_n}{_s}'] = f'r{_n}'
for _n in range(16):
    _REG64[f'xmm{_n}'] = f'xmm{_n}'
_WIDTH = {'b': 1, 'l': 1, 'w': 2, 'd': 4}
VOLATILE = ('rax', 'rcx', 'rdx', 'r8', 'r9', 'r10', 'r11', 'xmm0', 'xmm1', 'xmm2', 'xmm3', 'xmm4', 'xmm5')
_MEM = re.compile(r'^(?:(byte|word|dword|qword) )?\[(\w+)(?:\+0x([0-9a-f]+))?\]$')
_RIP = re.compile(r'=> 0x([0-9a-f]+)\]')
_CALL = re.compile(r'^call 0x([0-9a-f]+)')


def _width(reg: str) -> int:
    if reg.startswith('xmm'):
        return 0
    if reg in ('al', 'bl', 'cl', 'dl', 'sil', 'dil', 'bpl') or reg.endswith('b') and reg.startswith('r'):
        return 1
    if reg in ('ax',) or reg.endswith('w') and reg.startswith('r') and reg[1:-1].isdigit():
        return 2
    if reg.startswith('e') or reg.endswith('d') and reg.startswith('r') and reg[1:-1].isdigit():
        return 4
    return 8


def _ops(text: str) -> tuple[str, list[str]]:
    mnem, _, rest = text.partition(' ')
    ops, depth, cur = [], 0, ''
    for ch in rest:
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
        if ch == ',' and depth == 0:
            ops.append(cur.strip())
            cur = ''
        else:
            cur += ch
    if cur.strip():
        ops.append(cur.strip())
    return mnem, ops


def family_rows(image: Any, entry_rva: int) -> list[dict[str, Any]]:
    """Decoded rows of the complete unwind family of ``entry_rva``, in address order."""
    base = image.pe.image_base
    ranges = sorted(tuple(r['runtimeTriple'][:2]) for r in image.unwind_index.family(entry_rva)['ranges'])
    rows: list[dict[str, Any]] = []
    covered = 0
    for start, end in ranges:
        try:
            decoded = decode_string_source_instructions(image.mapper, image.pe.bytes_at_va(base + start, end - start), base + start)
        except ValueError:
            # a range that does not decode as one instruction stream (an inline
            # jump table) carries no stores; consumers still pin the family windows.
            continue
        for row in decoded:
            va = int(row['va'], 16) if isinstance(row['va'], str) else row['va']
            # overlapping unwind ranges re-decode the same bytes; keep one aligned stream
            if va < covered:
                continue
            covered = va + len(str(row['bytes']).replace(' ', '')) // 2
            rows.append(row)
    return rows


def store_events(image: Any, entry_rva: int, *, reader_reg: str = 'rcx', value_reg: str = 'rdx',
                 reader: dict[str, int], holder_base: int, holder_cache: int,
                 cache_getters: tuple[int, ...] = ()) -> list[dict[str, Any]]:
    """Ordered field-store events of the body; see the module docstring.

    ``reader`` gives the ``MemoryPackReader`` field offsets (``currentPtr``,
    ``bufferLength``) proved by the caller; ``cache_getters`` are RVAs of
    calls that return the cache holder of their ``rcx`` wrapper.
    """
    base = image.pe.image_base
    st: dict[str, Any] = {reader_reg: ('reader',), value_reg: ('valueRef',)}
    span: dict[str, Any] | None = None
    pending_cell: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    tested: Any = None
    # Local frame spills (``mov [rsp+X], reg``) keep the spilled value; a
    # narrower reload names its part (e.g. the x/y floats of a Vector2 returned
    # in RAX). Calls may clobber only the 0x20-byte home area.
    stack: dict[int, tuple[Any, int]] = {}
    trace = __import__('os').environ.get('FIELD_EVENTS_TRACE')
    for row in family_rows(image, entry_rva):
        va = int(row['va'], 16) if isinstance(row['va'], str) else row['va']
        text = str(row['text'])
        mnem, ops = _ops(text)
        if trace and f'{va - base:#x}' in trace:
            print(f'{va - base:#x}', text, {k: v for k, v in st.items()})
        m = _CALL.match(text)
        if m:
            target = int(m.group(1), 16) - base
            rcx = st.get('rcx')
            setter = setter_store(image, target, holder_base, holder_cache) if rcx == ('wrapper',) and target not in cache_getters else None
            if setter:
                events.append({'va': va, 'holder': setter['holder'], 'offset': setter['offset'], 'width': setter['width'],
                               'source': st.get(setter['argument']), 'setter': target})
            if target in cache_getters and rcx == ('wrapper',):
                result: Any = ('holder', 'cache')
            else:
                result = ('call', target, va, pending_cell.get('rdx') if st.get('rdx', ('',))[0] == 'cell' else None)
            outrefs = [(r, st[r][1]) for r in ('rcx', 'rdx', 'r8', 'r9') if st.get(r, ('',))[0] == 'stackaddr']
            cell = next((pending_cell[r] for r in ('r8', 'rdx') if st.get(r, ('',))[0] == 'cell' and r in pending_cell), None)
            for r in VOLATILE:
                st.pop(r, None)
            for off in [o for o in stack if o < 0x20]:
                stack.pop(off)
            # A frame slot whose address the call received is written by the
            # callee (an ``out`` argument or a hidden struct-return buffer):
            # only a reload inside it after the call names that output.
            for reg, off in outrefs:
                for o in [o for o in stack if o == off]:
                    stack.pop(o)
                stack[off] = (('outref', target, va, cell, reg), None)
            pending_cell = {}
            st['rax'] = result
            st['xmm0'] = result
            continue
        if mnem == 'cmp' and len(ops) == 2:
            mm = _MEM.match(ops[0])
            if mm and st.get(_REG64.get(mm.group(2), '')) == ('reader',) and int(mm.group(3) or '0', 16) == reader['bufferLength'] and ops[1].startswith('0x'):
                span = {'width': int(ops[1], 16), 'at': va, 'parts': 0}
            continue
        if mnem in ('mov', 'movsd', 'movss', 'movzx', 'movsx', 'movsxd', 'movaps', 'movups', 'movdqu', 'movq', 'movd', 'lea') and len(ops) == 2:
            dst, src = ops
            md, ms = _MEM.match(dst), _MEM.match(src)
            if md and not ms and md.group(2) == 'rsp':
                reg = _REG64.get(src)
                off = int(md.group(3) or '0', 16)
                width = {'byte': 1, 'word': 2, 'dword': 4, 'qword': 8}.get(md.group(1) or '') or (
                    8 if mnem == 'movsd' else 4 if mnem == 'movss' else 16 if mnem in ('movups', 'movdqu') else _width(src) if reg else 0)
                for o in [o for o, (_v, w) in stack.items() if o < off + max(width, 1) and off < o + (w or 1)]:
                    stack.pop(o)
                if reg and reg in st and width:
                    stack[off] = (st[reg], width)
                continue
            if md and not ms:
                reg = _REG64.get(src)
                holder = st.get(_REG64.get(md.group(2), ''))
                if reg and holder and holder[0] == 'holder':
                    width = {'byte': 1, 'word': 2, 'dword': 4, 'qword': 8}.get(md.group(1) or '') or (
                        8 if mnem == 'movsd' else 4 if mnem == 'movss' else 16 if mnem in ('movups', 'movdqu') else _width(src))
                    events.append({'va': va, 'holder': holder[1], 'offset': int(md.group(3) or '0', 16),
                                   'width': width, 'source': st.get(reg)})
                continue
            dreg = _REG64.get(dst)
            if not dreg:
                continue
            if mnem == 'lea':
                ml = _MEM.match(src)
                if ml and ml.group(2) == 'rsp':
                    st[dreg] = ('stackaddr', int(ml.group(3) or '0', 16))
                else:
                    st.pop(dreg, None)
                continue
            rip = _RIP.search(src)
            if rip and src.startswith(('[rip', 'qword [rip')):
                cell = int(rip.group(1), 16) - base
                st[dreg] = ('cell', cell)
                pending_cell[dreg] = {'instruction': va, 'cell': cell}
                continue
            if ms:
                sreg = _REG64.get(ms.group(2), '')
                off = int(ms.group(3) or '0', 16)
                rip = _RIP.search(src)
                cur = st.get(sreg)
                if sreg == 'rsp':
                    width = {'byte': 1, 'word': 2, 'dword': 4, 'qword': 8}.get(ms.group(1) or '') or (
                        8 if mnem == 'movsd' else 4 if mnem == 'movss' else 16 if mnem in ('movups', 'movdqu') else _width(dst))
                    hit = [(o, v, w) for o, (v, w) in stack.items() if o <= off and off + width <= o + (w or width)]
                    if hit and hit[0][2] is None:
                        st[dreg] = hit[0][1] if hit[0][0] == off else ('part', hit[0][1], off - hit[0][0])
                    elif hit and hit[0][2] == width and hit[0][0] == off:
                        st[dreg] = hit[0][1]
                    elif hit and width == 4 and hit[0][2] == 8:
                        st[dreg] = ('part', hit[0][1], (off - hit[0][0]) // 4)
                    else:
                        st.pop(dreg, None)
                elif rip and ms.group(2).startswith('rip'):
                    st[dreg] = ('cell', int(rip.group(1), 16) - base)
                    pending_cell[dreg] = {'instruction': va, 'cell': int(rip.group(1), 16) - base}
                elif sreg == 'rip':
                    st.pop(dreg, None)
                elif cur == ('valueRef',) and off == 0:
                    st[dreg] = ('wrapper',)
                elif cur == ('wrapper',) and off == holder_base:
                    st[dreg] = ('holder', 'base')
                elif cur == ('wrapper',) and off == holder_cache:
                    st[dreg] = ('holder', 'cache')
                elif cur == ('reader',) and off == reader['currentPtr']:
                    st[dreg] = ('cursor',)
                elif cur == ('cursor',) and span is not None:
                    width = {'byte': 1, 'word': 2, 'dword': 4, 'qword': 8}.get(ms.group(1) or '') or (
                        8 if mnem == 'movsd' else 4 if mnem == 'movss' else _width(dst))
                    st[dreg] = ('inline', span['width'], off, width, span['at'])
                else:
                    st.pop(dreg, None)
                continue
            sreg = _REG64.get(src)
            if sreg:
                if sreg in st:
                    st[dreg] = st[sreg]
                else:
                    st.pop(dreg, None)
            else:
                st.pop(dreg, None)
            continue
        if mnem == 'test' and len(ops) == 2 and ops[0] == ops[1]:
            r = _REG64.get(ops[0])
            tested = st.get(r) if r else None
            continue
        if mnem == 'setne' and ops:
            r = _REG64.get(ops[0])
            if r:
                if tested and tested[0] == 'inline':
                    st[r] = ('inline',) + tuple(tested[1:]) + ('nonzero',)
                else:
                    st.pop(r, None)
            continue
        if mnem in ('xor',) and len(ops) == 2 and ops[0] == ops[1]:
            r = _REG64.get(ops[0])
            if r:
                st[r] = ('zero',)
            continue
        if mnem in ('add', 'sub', 'and', 'or', 'shr', 'shl', 'bts', 'inc', 'dec', 'imul', 'neg', 'not', 'sar', 'xchg', 'cmpxchg', 'pop', 'setne', 'sete', 'cmovne', 'cmove'):
            if ops:
                r = _REG64.get(ops[0])
                if r:
                    st.pop(r, None)
                if mnem == 'xchg' and len(ops) == 2 and _REG64.get(ops[1]):
                    st.pop(_REG64[ops[1]], None)
    return events


_SETTERS: dict[tuple[int, int, int], Any] = {}


def setter_store(image: Any, entry_rva: int, holder_base: int, holder_cache: int | None = None) -> dict[str, Any] | None:
    """Decode a generated named setter that stores its value argument into its base holder.

    Accepted shape (any registers): optional ``sub rsp``; load ``[rcx+holder_base]``
    into H; null test of H whose taken/fall-through edge reaches a no-return
    throw call; exactly one store ``[H+off]`` of ``rdx`` (any width) or
    ``xmm1`` (``movss``/``movsd``); then ``ret`` or a tail ``jmp`` (write
    barrier, after ``add H, off``). Returns ``offset``, ``width`` and the
    argument register, or ``None`` when the body is anything else, so a
    non-setter call stays an ordinary call. Evidence tier ``direct`` structural
    for the normal path; the null-holder throw is not claimed.
    """
    key = (id(image), entry_rva, holder_base, holder_cache)
    if key in _SETTERS:
        return _SETTERS[key]
    out = None
    try:
        rows = family_rows(image, entry_rva)
    except ValueError:
        rows = []
    texts = [str(r['text']) for r in rows][:16]
    holder = None
    stores = []
    end = None
    for t in texts:
        mnem, ops = _ops(t)
        if holder is None and mnem == 'mov' and len(ops) == 2 and ops[1] == f'[rcx+{holder_base:#x}]' and _REG64.get(ops[0]):
            holder = _REG64[ops[0]]
            continue
        if holder and mnem in ('mov', 'movss', 'movsd') and len(ops) == 2:
            md = _MEM.match(ops[0])
            if md and _REG64.get(md.group(2), '') == holder:
                arg = _REG64.get(ops[1])
                if arg in ('rdx', 'xmm1'):
                    width = {'byte': 1, 'word': 2, 'dword': 4, 'qword': 8}.get(md.group(1) or '') or (
                        8 if mnem == 'movsd' else 4 if mnem == 'movss' else _width(ops[1]))
                    stores.append({'offset': int(md.group(3) or '0', 16), 'width': width, 'argument': arg})
                else:
                    stores = None
                    break
                continue
        if mnem in ('ret', 'jmp') and holder and stores:
            end = mnem
            break
        if mnem == 'call' or (mnem.startswith('mov') and ops and _REG64.get(ops[0]) in ('rdx', 'xmm1')):
            if mnem == 'call' and not stores:
                continue  # cold throw before the store
            stores = None
            break
    if holder and stores and len(stores) == 1 and end:
        out = dict(stores[0], holder='base')
    if out is None and holder_cache is not None:
        out = _getter_setter(image, rows, holder_cache)
    _SETTERS[key] = out
    return out


def cache_getter(image: Any, entry_rva: int, holder_cache: int) -> bool:
    """Whether ``entry_rva`` is a generated cached-holder getter of its ``rcx`` wrapper.

    Accepted shape: ``rcx`` copied to R; ``cmp qword [R+cache], 0``; on the hot
    path ``mov rax, [R+cache]`` reaches ``ret``. Only that hot return of the
    current cache cell is claimed; the slow path that refills it (cast of the
    base holder plus write barrier) is not.
    """
    try:
        texts = [str(r['text']) for r in family_rows(image, entry_rva)][:16]
    except ValueError:
        return False
    reg = 'rcx'
    probe = load = False
    for i, t in enumerate(texts):
        mnem, ops = _ops(t)
        if mnem == 'mov' and ops == [ops[0], 'rcx'] and _REG64.get(ops[0]) and not probe:
            reg = _REG64[ops[0]]
        elif t == f'cmp qword [{reg}+{holder_cache:#x}], 0x0':
            probe = True
        elif probe and t == f'mov rax, [{reg}+{holder_cache:#x}]':
            load = True
        elif load and mnem == 'ret':
            return True
    return False


def _getter_setter(image: Any, rows: list[dict[str, Any]], holder_cache: int) -> dict[str, Any] | None:
    """Setter that saves its value, calls the cached-holder getter of ``rcx`` and stores into it.

    Shape (any saved register): ``mov/movzx R, edx|dl|rdx`` or
    ``movaps xmmN, xmm1``; ``xor edx, edx``; ``call G`` with ``rcx`` untouched
    and G a :func:`cache_getter`; a null test of ``rax`` whose other edge is a
    cold throw; exactly one ``[rax+off]`` store of R; ``ret`` or a write-barrier
    tail ``jmp``. Returns holder ``cache``.
    """
    base = image.pe.image_base
    texts = [str(r['text']) for r in rows][:18]
    saved: dict[str, tuple[str, int]] = {}
    getter = None
    stores: list[dict[str, Any]] = []
    for t in texts:
        mnem, ops = _ops(t)
        if getter is None:
            if mnem in ('mov', 'movzx', 'movaps') and len(ops) == 2 and _REG64.get(ops[1]) in ('rdx', 'xmm1') and _REG64.get(ops[0]) not in (None, 'rcx', 'rdx'):
                src = ops[1]
                saved[_REG64[ops[0]]] = (_REG64[src], 8 if mnem == 'movaps' and False else _width(src) if not src.startswith('xmm') else 0)
                continue
            if mnem == 'call':
                target = int(_CALL.match(t).group(1), 16) - base
                if not saved or not cache_getter(image, target, holder_cache):
                    return None
                getter = target
                continue
            if t == 'xor edx, edx' or mnem in ('push', 'sub') or (mnem in ('mov', 'movaps') and ops and ops[0].startswith('[rsp')):
                continue
            if mnem == 'mov' and len(ops) == 2 and _REG64.get(ops[0]) == 'rdx':
                return None
            continue
        md = _MEM.match(ops[0]) if mnem in ('mov', 'movss', 'movsd') and len(ops) == 2 else None
        if md and md.group(2) == 'rax':
            reg = _REG64.get(ops[1])
            if reg not in saved:
                return None
            arg = saved[reg][0]
            width = {'byte': 1, 'word': 2, 'dword': 4, 'qword': 8}.get(md.group(1) or '') or (
                8 if mnem == 'movsd' else 4 if mnem == 'movss' else _width(ops[1]))
            stores.append({'offset': int(md.group(3) or '0', 16), 'width': width, 'argument': arg})
            continue
        if mnem in ('ret', 'jmp') and stores:
            break
        if mnem == 'call' and stores:
            return None
    if getter is not None and len(stores) == 1:
        return dict(stores[0], holder='cache', getter=getter)
    return None


def classify(event: dict[str, Any], symbols: dict[str, int]) -> dict[str, Any]:
    """Name an event source: ``inline`` span width, or the symbol a call targets."""
    src = event['source']
    by_rva = {v: k for k, v in symbols.items()}
    if not src:
        return {'sourceKind': 'unknown'}
    if src[0] == 'inline':
        out = {'sourceKind': 'inline', 'spanWidth': src[1], 'spanOffset': src[2], 'readWidth': src[3], 'spanCheck': src[4]}
        if len(src) > 5:
            out['normalize'] = src[5]
        return out
    if src[0] == 'call':
        out = {'sourceKind': by_rva.get(src[1], f'call:{src[1]:#x}'), 'sourceCall': src[2]}
        if src[3]:
            out.update(cellInstruction=src[3]['instruction'], cell=src[3]['cell'])
        return out
    return {'sourceKind': src[0]}


def setter_transfer(image: Any, entry_rva: int, usage_rva: int, *, reader_reg: str = 'rcx', value_reg: str = 'rdx',
                    read_target: int, holder: int) -> dict[str, Any]:
    """One typed read in a generated ``Deserialize`` handed to a generated setter.

    Newer IL2CPP output reads a member and passes it to the wrapper's
    ``set___name__(value)`` instead of storing it inline. This follows the
    caller from its entry to the typed usage load at ``usage_rva`` and proves:
    the next call is ``read_target`` with ``rcx`` = the incoming reader and
    ``rdx`` = the loaded usage cell; the following call receives ``rcx`` = the
    wrapper loaded from the incoming value reference and ``rdx`` = that read's
    result. It then proves the callee body loads ``[rcx+holder]``, stores
    ``rdx`` at one field offset of it, and tail-jumps to the write barrier with
    the stored slot address. The setter may be folded across several generated
    types; only its behaviour is claimed, not its name.

    Evidence tier: ``direct`` structural for the normal path (null holder
    reaches the setter's cold throw and is not claimed).
    """
    base = image.pe.image_base
    st: dict[str, Any] = {reader_reg: ('reader',), value_reg: ('valueRef',)}
    phase, read_call, cell, result = 0, None, None, None
    for row in family_rows(image, entry_rva):
        va = int(row['va'], 16) if isinstance(row['va'], str) else row['va']
        text = str(row['text'])
        mnem, ops = _ops(text)
        if va - base == usage_rva:
            rip = _RIP.search(text)
            if mnem != 'mov' or _REG64.get(ops[0]) != 'rdx' or not rip:
                raise ValueError(f'setterTransfer.usage-load: {text}')
            cell = int(rip.group(1), 16) - base
            st['rdx'] = ('cell', cell)
            phase = 1
            continue
        m = _CALL.match(text)
        if m:
            target = int(m.group(1), 16) - base
            if phase == 1:
                if target != read_target or st.get('rcx') != ('reader',) or st.get('rdx') != ('cell', cell):
                    raise ValueError(f'setterTransfer.read-call: {text} rcx={st.get("rcx")} rdx={st.get("rdx")}')
                read_call, phase = va, 2
                for r in VOLATILE:
                    st.pop(r, None)
                st['rax'] = result = ('result', va)
                continue
            if phase == 2:
                if st.get('rcx') != ('wrapper',) or st.get('rdx') != result:
                    raise ValueError(f'setterTransfer.setter-arguments: {text} rcx={st.get("rcx")} rdx={st.get("rdx")}')
                body = _setter_body(image, target, holder)
                return dict(readCall=read_call, typeUsageCell=base + cell, setterCall=va, setterEntry=target, **body)
            for r in VOLATILE:
                st.pop(r, None)
            continue
        if mnem == 'mov' and len(ops) == 2:
            dreg = _REG64.get(ops[0])
            if not dreg:
                continue
            ms = _MEM.match(ops[1])
            if ms:
                cur = st.get(_REG64.get(ms.group(2), ''))
                st[dreg] = ('wrapper',) if cur == ('valueRef',) and not ms.group(3) else None
                if st[dreg] is None:
                    st.pop(dreg)
            elif _REG64.get(ops[1]) in st:
                st[dreg] = st[_REG64[ops[1]]]
            else:
                st.pop(dreg, None)
            continue
        if ops and mnem not in ('cmp', 'test', 'push') and not mnem.startswith('j'):
            r = _REG64.get(ops[0])
            if r:
                st.pop(r, None)
    raise ValueError(f'setterTransfer.incomplete: phase={phase}')


def _setter_body(image: Any, entry_rva: int, holder: int) -> dict[str, Any]:
    base = image.pe.image_base
    rows = [(int(r['va'], 16) - base, str(r['text'])) for r in family_rows(image, entry_rva)]
    texts = [t for _, t in rows]
    # sub rsp / mov rcx,[rcx+H] / test rcx,rcx / je cold / mov [rcx+OFF],rdx / add rcx,OFF / add rsp / jmp barrier
    if texts[1] != f'mov rcx, [rcx+{holder:#x}]' or texts[2] != 'test rcx, rcx' or not texts[3].startswith('je '):
        raise ValueError(f'setterTransfer.setter-holder: {texts[:4]}')
    m = re.match(r'^mov \[rcx\+0x([0-9a-f]+)\], rdx$', texts[4])
    if not m or texts[5] != f'add rcx, 0x{m.group(1)}' or not texts[0].startswith('sub rsp') or not texts[6].startswith('add rsp'):
        raise ValueError(f'setterTransfer.setter-store: {texts[4:7]}')
    j = re.match(r'^jmp 0x([0-9a-f]+)$', texts[7])
    if not j:
        raise ValueError(f'setterTransfer.setter-barrier: {texts[7]}')
    return dict(fieldOffset=int(m.group(1), 16), barrier=int(j.group(1), 16) - base, setterHolder=holder)
