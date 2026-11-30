"""Split an owned code range from MSVC image-base-relative switch tables at its tail.

MSVC x64 emits a dense ``switch`` as::

    lea  R, [rip -> ImageBase]
    mov  r32, [R + idx*4 + TABLE_RVA]
    add  r64, R            ; or folded into the indexed load
    jmp  r64

and places the 4-byte RVA tables after the function's last instruction but
inside its unwind range. A linear decode of the whole range then reads table
entries as instructions and can run off the range end.

``code_ranges`` proves the tables and returns the ranges with the trailing
table bytes removed. It is exact or refuses: every indexed load must use a
register just loaded with the image base; table RVAs must lie in the last
range and, sorted, tile ``[first table, range end)`` with 4-byte entries; every
entry must be the RVA of an instruction decoded from the remaining code bytes
of the same owned family. A table anywhere other than the tail is refused, so
code after a table is never silently dropped. Ranges without such a load are
returned unchanged.
"""
import re

_LEA = re.compile(r'^lea (r[a-z0-9]+), \[rip[+-]0x[0-9a-f]+ => (0x[0-9a-f]+)\]$')
_LOAD = re.compile(r'^mov e?[a-z0-9]+, (?:dword )?\[(r[a-z0-9]+)\+r[a-z0-9]+\*4\+(0x[0-9a-f]+)\]$')


def _fail(check, detail):
    raise ValueError(f'trailingJumpTables.{check}: {str(detail)[:300]}')


def code_ranges(image, ranges, decode):
    """``ranges`` are ``(startRva, endRva)``; ``decode(mapper, raw, va)`` returns rows."""
    base = image.pe.image_base
    ranges = [tuple(r) for r in ranges]
    image_base_regs = {}
    tables = []
    for a, z in ranges:
        # Discovery only: the padding lets the sweep finish over table bytes;
        # nothing decoded from padding or table bytes is returned.
        rows = decode(image.mapper, image.pe.bytes_at_va(base + a, z - a) + b'\xcc' * 16, base + a)
        for row in rows:
            if int(row['va'], 16) >= base + z:
                break
            lea = _LEA.match(row['text'])
            if lea:
                if int(lea.group(2), 16) == base:
                    image_base_regs[lea.group(1)] = True
                else:
                    image_base_regs.pop(lea.group(1), None)
                continue
            load = _LOAD.match(row['text'])
            if load:
                if not image_base_regs.get(load.group(1)):
                    _fail('index-base-not-image-base', row['text'])
                tables.append(int(load.group(2), 16))
    if not tables:
        return ranges
    tables = sorted(set(tables))
    a, z = ranges[-1]
    if not (a < tables[0] and tables[-1] < z):
        _fail('table-outside-last-range', [hex(t) for t in tables] + [hex(a), hex(z)])
    if (z - tables[0]) % 4:
        _fail('table-tail-not-4-byte-entries', [hex(tables[0]), hex(z)])
    cut = ranges[:-1] + [(a, tables[0])]
    starts = set()
    for s, e in cut:
        starts |= {int(r['va'], 16) - base for r in decode(image.mapper, image.pe.bytes_at_va(base + s, e - s), base + s)}
    raw = image.pe.bytes_at_va(base + tables[0], z - tables[0])
    for offset in range(0, len(raw), 4):
        entry = int.from_bytes(raw[offset:offset + 4], 'little')
        if entry not in starts:
            _fail('entry-not-owned-instruction', [hex(tables[0] + offset), hex(entry)])
    return cut
