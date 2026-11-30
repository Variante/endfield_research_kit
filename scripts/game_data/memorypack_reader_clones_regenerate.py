"""Regenerate ``memorypack_reader_clones_native.json`` on the selected build.

Each reviewed clone names an optimized, unregistered ``MemoryPackReader``
body (``targetRva``) and the registered generic instance it equals. A client
update moves both, so this tool re-proves every clone from a candidate target
on the installed image instead of carrying addresses forward:

* the registered equivalent is the unique value-returning ``names_by_pointer``
  row whose type/method equal the claim and whose method-instantiation
  argument type names equal the reviewed ``equivalentArgument``;
* the target and that equivalent must be inline-expansion event equivalent
  (``scripts.game_data.il2cpp.inline_equivalence``);
* ``bodyRoots`` are the target, the equivalent, every body inlined on either
  side and every resolved code pointer; ``codeWindows`` are their complete pdata
  bodies plus chained fragments, exactly as the consumers re-check them;
* ``instructions`` are the event-bearing instruction rows of target and
  equivalent, so the byte check covers every call, cell and dispatch.

Evidence tier: ``direct`` structural equivalence (same helpers, cells and
dispatch targets after inlining). It does not prove register dataflow or
error-path parity; the ``proof`` dict records that boundary. Candidates come
from the operator (an old->new correspondence is a hint, never evidence).

Usage (repository root)::

    python -m scripts.game_data.memorypack_reader_clones_regenerate \
        --candidate "MemoryPack.MemoryPackReader.ReadValue" reference 0x407e550 [--write]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from typing import Any

from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.il2cpp.inline_equivalence import EventIndex, compare
from scripts.game_data.levelscript_two_routes_native import RouteRefused, open_selected_build

PATH = CONTRACTS_DIR / 'memorypack_reader_clones_native.json'
SCHEMA = 'endfield.memorypack-reader-clones-native.v3'
ABIS = ('reference', 'hidden-output-16', 'hidden-output-40')
_EVENT = re.compile(r'^(call|jmp) |=> 0x[0-9a-f]+\]|^mov ecx, 0x5$')


def _args(row: dict[str, Any]) -> list[str]:
    inst = row.get('methodInstantiation') or {}
    return [a.get('typeName') for a in inst.get('arguments') or []]


def _equivalent(image: Any, claim: str, argument: list[str]) -> tuple[int, dict[str, Any]]:
    owner, _, method = claim.rpartition('.')
    hits = [(va, row) for va, rows in image.body_index.names_by_pointer.items() for row in rows
            if isinstance(row, dict) and row.get('type') == owner and row.get('method') == method
            and row.get('methodSpecIndex') is not None and _args(row) == argument
            # every clone ABI returns the read value; the void ``ReadValue<T>(ref T)``
            # overload is a different method and is never an equivalent.
            and row.get('returnTypeName') != 'System.Void']
    if len({va for va, _ in hits}) != 1:
        raise RouteRefused(f'reader-clone:{claim}<{",".join(argument)}>:equivalent-count={len(hits)}')
    return hits[0]


def _windows(image: Any, roots: list[int]) -> list[dict[str, Any]]:
    base, body, out = image.pe.image_base, image.body_index, []
    for root in roots:
        start = base + root
        spans = [(start, body.extents[start])] + [(va, va + size) for va, size in body.chained_fragments.get(start, ())]
        for a, b in spans:
            out.append({'startRva': a - base, 'endRva': b - base,
                        'sha256': hashlib.sha256(image.pe.bytes_at_va(a, b - a)).hexdigest().upper(),
                        'boundary': 'complete pdata body or chained fragment'})
    return out


def _instructions(index: EventIndex, roots: list[int], role: str) -> list[list[Any]]:
    rows = []
    for root in roots:
        for _start, _end, decoded in index.ranges(root):
            for row in decoded:
                if _EVENT.search(str(row.get('text') or '')):
                    rows.append([int(row['va'], 16) - index.base, str(row['bytes']).replace(' ', '').upper(),
                                 f'{role}: {row["text"]}'])
    return rows


def derive_clone(image: Any, index: EventIndex, reviewed: dict[str, Any], target: int) -> dict[str, Any]:
    claim, abi = reviewed['claim'], reviewed['resultAbi']
    if abi not in ABIS:
        raise RouteRefused(f'reader-clone:unsupported-result-ABI:{abi}')
    argument = reviewed.get('equivalentArgument')
    if not argument:
        raise RouteRefused(f'reader-clone:{claim}:{abi}:equivalentArgument-unreviewed')
    base = image.pe.image_base
    va, row = _equivalent(image, claim, argument)
    equivalent = va - base
    result = compare(index, target, equivalent)
    if not result['equivalent']:
        raise RouteRefused(f'reader-clone:{claim}:{abi}:not-equivalent:onlyClone={result["onlyClone"][:6]}'
                           f':onlyRegistered={result["onlyRegistered"][:6]}')
    roots = list(dict.fromkeys([target, equivalent, *result['inlinedIntoClone'],
                                *result['inlinedIntoRegistered'], *result['codePointers']]))
    image.validate_method_row([row['methodIndex'], row['type'], row['method']])
    return {
        'claim': claim, 'resultAbi': abi, 'targetRva': target,
        'equivalentMethod': [row['methodIndex'], row['type'], row['method']],
        'equivalentArgument': argument,
        'equivalentBody': {'rva': equivalent, 'methodSpecIndex': row['methodSpecIndex'],
                           'genericMethodPointerSlot': row['genericMethodPointerSlot']},
        'bodyRoots': roots,
        'proof': {
            'method': 'inline-expansion-event-equivalence',
            'commonEvents': result['commonEvents'],
            'inlinedIntoClone': result['inlinedIntoClone'],
            'inlinedIntoRegistered': result['inlinedIntoRegistered'],
            'codePointers': result['codePointers'],
            'boundary': 'Same helper calls, RIP cells and dispatch targets after inlining; '
                        'register dataflow and error-path parity are not proved.',
        },
        'codeWindows': _windows(image, roots),
        'instructions': _instructions(index, [target], 'clone') + _instructions(index, [equivalent], 'registered'),
    }


def regenerate(candidates: dict[tuple[str, str], int]) -> dict[str, Any]:
    image, inputs = open_selected_build()
    reviewed = json.loads(PATH.read_bytes())
    if reviewed.get('schema') != SCHEMA:
        raise RouteRefused('reader-clone:unsupported-reviewed-fact')
    index, clones = EventIndex(image), []
    for clone in reviewed['clones']:
        key = (clone['claim'], clone['resultAbi'])
        if key not in candidates:
            raise RouteRefused(f'reader-clone:{key}:no-candidate')
        clones.append(derive_clone(image, index, clone, candidates[key]))
    out = dict(reviewed)
    out.update(status='exact-current-build', nativeInputs=inputs, clones=clones)
    out['evidenceBoundary'] = dict(reviewed['evidenceBoundary'])
    out['evidenceBoundary']['direct'] = ('Inline-expansion event equivalence to the registered generic '
                                         'ReadValue/ReadArray/ReadPackable instances; only these exact targets are admitted.')
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--candidate', nargs=3, action='append', metavar=('CLAIM', 'ABI', 'TARGET_RVA'), required=True)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args(argv)
    out = regenerate({(c, a): int(t, 0) for c, a, t in args.candidate})
    summary = [(c['claim'], c['resultAbi'], hex(c['targetRva']), hex(c['equivalentBody']['rva']),
                len(c['bodyRoots']), len(c['codeWindows']), len(c['instructions'])) for c in out['clones']]
    print(json.dumps(summary))
    if args.write:
        PATH.write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    return 0


if __name__ == '__main__':
    if not __package__:
        raise SystemExit('run as: python -m scripts.game_data.memorypack_reader_clones_regenerate')
    raise SystemExit(main())
