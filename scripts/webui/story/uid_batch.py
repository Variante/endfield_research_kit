"""Own Story's source-backed UID reads until all batch exit proofs pass.

The installed-format reader remains in game_data. These operations select
current source files and the explicit native build; they grant no owner EOF
or corpus authority. Outside an ``export.bat`` run they keep no native proof
across calls; inside one, proofs are shared for the rest of that run only
(``scripts.export_run``).

Current-owner reads may reuse rows an earlier fully verified batch decoded
from the same inputs (see ``uid_source_store``): the decoded rows are kept,
never a proof, and each reuse re-authenticates the selected source inventory
and re-measures every decode input before and after projecting.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import pickle
import sys

from scripts.common import resolve_installed_native_inputs
from scripts.game_data.codecs.levelscript.uid_records import (
    extract_levelscript_uid_records as _extract,
    levelscript_uid_records_require_native,
    project_current_framed_uid_records,
)
from scripts.game_data.levelscript_binary import levelscript_action_map_membership
from scripts.game_data.memorypack.levelscript_decode_batch import (
    LevelScriptDecodeBatchError, decode_levelscript_batch, measure_batch_inputs,
    verified_projection_scope,
)
from scripts.webui.story import uid_source_store


@dataclass(frozen=True)
class UidSource:
    data: bytes
    records: list
    membership: dict
    failure: dict | None = None


def _json_root(path):
    roots = [parent for parent in path.parents if parent.name == 'Json']
    if len(roots) != 1:
        raise LevelScriptDecodeBatchError('source-json-root', path,
            'one selected Json ancestor', len(roots))
    return roots[0]


def _source_note(error, path, raw):
    error.add_note(f'Story UID source: {path}; sha256={hashlib.sha256(raw).hexdigest().upper()}')


def _read(path):
    try:
        return path.read_bytes()
    except OSError as error:
        raise LevelScriptDecodeBatchError('selected-source-read', path,
            'readable current source', str(error)[:1000]) from error


def _signature(raw):
    return dict(length=len(raw), sha256=hashlib.sha256(raw).hexdigest().upper())


def _replay_stored_sources(store, owner, *, family, pool_root, game_root, wanted, entry,
                           project, progress):
    """Project rows a verified batch already decoded from these exact inputs.

    Returns ``None`` when the fresh decode must run instead: nothing has been
    projected at that point, so the caller's state is untouched. Once
    projection has started every failure raises, exactly as a drifting fresh
    batch would, and no result is returned before the exit measurements.
    """
    def note(text):
        if progress:
            progress(text)

    code_paths = store.recorded_code()
    if code_paths is None:
        note('verified UID source store: no usable store; decoding afresh')
        return None

    def measure():
        inputs = measure_batch_inputs(game_root, pool_root)
        return inputs, dict(
            key=uid_source_store.key_inputs(family=family, pool_root=pool_root,
                game_root=game_root, batch_inputs=inputs, code_paths=code_paths),
            reader=uid_source_store.canonical_digest(inputs['reader']),
            sourceFiles=uid_source_store.source_files(owner.summary, owner.ledger))

    try:
        inputs, before = measure()
    except (OSError, ValueError):
        return None  # the fresh batch reports the unusable input with its own gate
    reader, reason = store.lookup(before['key'], entry)
    if reader is None:
        note(f'verified UID source store: {reason}; decoding afresh')
        return None
    try:
        reader.verify(wanted)
    except (OSError, LookupError, EOFError, ValueError, pickle.UnpicklingError) as error:
        note(f'verified UID source store unreadable ({str(error)[:200]}); decoding afresh')
        return None
    try:
        receipt = uid_source_store.canonical_digest(owner.authenticate_selected_source())
    except (OSError, ValueError):
        return None  # the fresh batch raises the source gate's own diagnostic
    if receipt != reader.source_receipt:
        note('verified UID source store: source inventory receipt changed; decoding afresh')
        return None
    note(f'reusing {len(wanted)} verified UID sources; reader, native, StringPool and '
         'source inventory re-authenticated')
    accepted = {}
    with verified_projection_scope(game_root, inputs):
        for path in wanted:
            raw = _read(path)
            if entry[path] != _signature(raw):
                raise LevelScriptDecodeBatchError('selected-source-read-drift', path,
                    entry[path], _signature(raw))
            try:
                records, membership = pickle.loads(reader.payload(path, entry[path]))
            except (OSError, LookupError, EOFError, ValueError, pickle.UnpicklingError) as error:
                raise LevelScriptDecodeBatchError('reused-source-row', path,
                    'the stored row verified at entry', str(error)[:1000]) from error
            source = UidSource(raw, records, membership)
            accepted[path] = source if project is None else project(path, source)
    _inputs, after = measure()
    if after != before:
        raise LevelScriptDecodeBatchError('reused-source-input-drift', pool_root,
            'unchanged reader, native, StringPool and source inventory inputs',
            sorted(group if not isinstance(before[group], dict) else f'{group}.{name}'
                   for group in before if before[group] != after[group]
                   for name in (before[group] if isinstance(before[group], dict) else (group,))
                   if not isinstance(before[group], dict) or before[group][name] != after[group].get(name)))
    for path in wanted:
        current = _signature(_read(path))
        if entry[path] != current:
            raise LevelScriptDecodeBatchError('selected-source-read-drift', path, entry[path], current)
    note(f'reused {len(accepted)} verified UID sources; entry/exit input checks passed')
    return accepted


def load_uid_sources(paths, *, game_root=None, expected_data=None, progress=None,
                     preserve_failures=False, project=None, _current_sources=False):
    """Decode selected files together, returning nothing before exit checks.

    A family's common directory is the proof roster; unrelated files in it
    are hashed but not decoded or claimed as decoded. Separate families and
    Json roots never share a scope. The pool always comes from that selected
    source root. Empty/null action maps need neither a native installation
    nor a string-pool proof, since they contain no child records. An audit
    may explicitly preserve bounded per-file refusals; such a row has no
    decoded records and never grants successful child or owner coverage.
    ``project(path, source)`` may derive page-local results inside the same
    scope. Its results remain private until every source/native exit check
    succeeds; projection errors are never reclassified as decoder refusals.
    """
    if _current_sources and preserve_failures:
        raise ValueError('current Story owners cannot preserve incomplete decodes as unavailable rows')
    selected_paths = sorted({Path(path).resolve() for path in paths})
    expected = {Path(path).resolve(): _signature(bytes(raw))
                for path, raw in (expected_data or {}).items()}
    groups = defaultdict(list)
    for path in selected_paths:
        root = _json_root(path)
        relative = path.relative_to(root)
        family = relative.parts[0] if len(relative.parts) > 1 else ''
        groups[root, family].append(path)
    result = {}
    for (pool_root, _family), wanted in sorted(groups.items()):
        entry = {}
        refused = set()
        owner = None
        writer = None
        needs_native = _current_sources
        for path in wanted:
            raw = _read(path)
            entry[path] = _signature(raw)
            if path in expected and expected[path] != entry[path]:
                raise LevelScriptDecodeBatchError('caller-source-bytes', path,
                    expected[path], entry[path])
            if not needs_native:
                try:
                    needs_native = levelscript_uid_records_require_native(raw)
                except ValueError as error:
                    _source_note(error, path, raw)
                    if not preserve_failures:
                        raise
                    # The guarded decoder records this refusal; the probe
                    # never grants a successful framing or native result.
                    needs_native = True
        # Retain fingerprints, not a second copy of all selected payloads.
        del raw

        def decode(path, raw, selected_strings, selected_root):
            path = path.resolve()
            if path not in entry:
                return None
            if entry[path] != _signature(raw):
                raise LevelScriptDecodeBatchError('selected-source-read-drift', path,
                    entry[path], _signature(raw))
            try:
                if owner is None:
                    records = _extract(raw, source_path=path, strings=selected_strings,
                        game_root=selected_root)
                else:
                    if _family == 'LevelScriptTemplateData':
                        owner.prepare_template()
                    frame = (owner.frame_template if _family == 'LevelScriptTemplateData'
                             else owner.frame)(path, raw)
                    records = project_current_framed_uid_records(raw, frame)
                _map, membership = levelscript_action_map_membership(raw, records)
            except ValueError as error:
                _source_note(error, path, raw)
                if preserve_failures:
                    failure = dict(detail=str(error)[:1000],
                        diagnostics=getattr(error, 'diagnostics', getattr(error, 'diagnostic', None)),
                        sourceSha256=hashlib.sha256(raw).hexdigest().upper())
                    source = UidSource(raw, [], {}, failure)
                    refused.add(path)
                else:
                    raise
            else:
                if writer is not None:
                    # Staged before projection, so a later reader receives the
                    # row exactly as the decoder produced it.
                    writer.add(path, entry[path], records, membership)
                source = UidSource(raw, records, membership)
            if selected_root is None and source.records:
                raise LevelScriptDecodeBatchError('empty-source-child-records', pool_root,
                    'no child records without native proofs', 'unexpected decoded children')
            return path, source if project is None else project(path, source)

        if needs_native:
            selected_root = (Path(game_root) if game_root is not None else
                             resolve_installed_native_inputs()[1].parents[2])
            source_root = Path(os.path.commonpath([str(path.parent) for path in wanted]))
            if _current_sources:
                from scripts.game_data.memorypack.levelscript_current_source import CurrentLevelScriptSource
                export_root = pool_root.parent.parent
                if (pool_root != export_root / 'game/Json'
                        or _family not in ('LevelScriptData', 'LevelScriptTemplateData')):
                    raise LevelScriptDecodeBatchError('current-selected-source-layout', pool_root,
                        '<selected export>/game/Json/{LevelScriptData,LevelScriptTemplateData}', _family)
                evidence = export_root / 'meta/evidence/animestudio'
                owner = CurrentLevelScriptSource.from_source_inventory(pool_root,
                    gameassembly=selected_root.parent / 'GameAssembly.dll',
                    metadata=selected_root / 'il2cpp_data/Metadata/global-metadata.dat',
                    summary_path=evidence / 'jsondata_source_current.json',
                    ledger_path=evidence / 'jsondata_source_files_current.jsonl.gz')
                store = (uid_source_store.UidSourceStore(pool_root, _family)
                         if uid_source_store.enabled() else None)
                if store is not None:
                    reused = _replay_stored_sources(store, owner, family=_family,
                        pool_root=pool_root, game_root=selected_root, wanted=wanted,
                        entry=entry, project=project, progress=progress)
                    if reused is not None:
                        result.update(reused)
                        continue
                    writer = store.writer()
                try:
                    rows, audit = decode_levelscript_batch(source_root, decode,
                        game_root=selected_root, json_root=pool_root, progress=progress,
                        operation=owner)
                    closed = (len(owner.template_closed) if _family == 'LevelScriptTemplateData'
                              else len(owner.closed))
                    audit['nativeValidationReuse'] = owner.native_validation_reuse
                    if closed != len(wanted):
                        raise LevelScriptDecodeBatchError('current-owner-physical-EOF', pool_root,
                            len(wanted), closed)
                except BaseException:
                    if writer is not None:
                        writer.discard()
                    raise
                if progress:
                    progress(f'current native owners at physical EOF: {closed}; source/native exit proofs passed')
                if writer is not None:
                    # Keyed by the batch's own bookends: the inputs these rows
                    # were decoded from, not a later measurement.
                    code_paths = uid_source_store.loaded_reader_code(audit['inputs'])
                    skipped = writer.commit(
                        uid_source_store.key_inputs(family=_family, pool_root=pool_root,
                            game_root=selected_root, batch_inputs=audit['inputs'],
                            code_paths=code_paths),
                        uid_source_store.canonical_digest(owner.receipt_before), code_paths)
                    if progress:
                        progress('verified UID source store '
                            + ('updated' if skipped is None else f'not updated ({skipped})'))
            else:
                rows, audit = decode_levelscript_batch(source_root, decode,
                    game_root=selected_root, json_root=pool_root, progress=progress)
            accepted = dict(row for row in rows if row is not None)
            if progress:
                reuse = audit['nativeValidationReuse']
                progress(f'decoded {len(accepted)-len(refused)} selected UID sources, refusals={len(refused)}; '
                    f'native proof hits={reuse["hits"]}, misses={reuse["misses"]}; '
                    'entry/exit proofs passed')
        else:
            accepted = dict(decode(path, _read(path), {}, None) for path in entry)
            for path, before in entry.items():
                after = _signature(_read(path))
                if before != after:
                    raise LevelScriptDecodeBatchError('empty-source-read-drift', path,
                        before, after)
        if set(accepted) != set(wanted):
            raise LevelScriptDecodeBatchError('selected-source-roster', pool_root,
                dict(count=len(wanted), first=[str(path) for path in wanted[:4]]),
                dict(count=len(accepted), missing=[str(path) for path in sorted(set(wanted)-set(accepted))][:4],
                     extra=[str(path) for path in sorted(set(accepted)-set(wanted))][:4]))
        result.update(accepted)
    return result


_NATIVE_SKIPS: dict[str, dict] = {}


def native_skips() -> list[dict]:
    """Selected-build refusals that left current UID reads empty this process."""
    return list(_NATIVE_SKIPS.values())


def _selected_native_skip(game_root):
    """Return the recorded skip when the reviewed owner pins another build.

    Only the cheap selected-pair preflight is consulted. A ``mismatched`` or
    ``missing`` build skips the LevelScript-derived projections (fail closed:
    no records, never unvalidated rows) unless
    ``ENDFIELD_REQUIRE_NATIVE_EVIDENCE`` asks for the hard failure. Any other
    refusal still raises from the owner itself.
    """
    from scripts.common import REQUIRE_NATIVE_EVIDENCE_ENV
    from scripts.game_data.memorypack.levelscript_current_source import (
        CurrentLevelScriptSourceError, _reviewed_native_identity,
    )
    selected_root = (Path(game_root) if game_root is not None else
                     resolve_installed_native_inputs()[1].parents[2])
    key = str(selected_root.resolve())
    if key in _NATIVE_SKIPS:
        return _NATIVE_SKIPS[key]
    try:
        _reviewed_native_identity(gameassembly=selected_root.parent / 'GameAssembly.dll',
            metadata=selected_root / 'il2cpp_data/Metadata/global-metadata.dat')
    except CurrentLevelScriptSourceError as error:
        diagnostic = getattr(error, 'diagnostic', {}) or {}
        actual = diagnostic.get('actual') if isinstance(diagnostic.get('actual'), dict) else {}
        status = actual.get('status')
        if (diagnostic.get('gate') != 'selected-native-preflight'
                or status not in ('mismatched', 'missing')
                or os.environ.get(REQUIRE_NATIVE_EVIDENCE_ENV)):
            raise
        skip = dict(status='skipped_native_build', validator='levelscriptCurrentOwnerSource',
            gate='selected-native-preflight', nativeStatus=status,
            detail=str(actual.get('detail') or '')[:600], gameRoot=key)
        _NATIVE_SKIPS[key] = skip
        print(f"[story:levelscript] skipped LevelScript-derived projections: reviewed "
              f"owner contract does not match the selected build ({status}); "
              f"set {REQUIRE_NATIVE_EVIDENCE_ENV}=1 to fail instead", file=sys.stderr, flush=True)
        return skip
    return None


def load_current_uid_sources(paths, *, game_root=None, expected_data=None,
                             progress=None, project=None):
    """Ordinary Story reads use the same fresh current owner as Data.

    The selected source inventory, complete root grammar and independent
    current node values are mandatory. Unknown routes and missing evidence
    abort the operation; they never become unavailable replacement rows.
    The one exception is the selected build itself: when the reviewed owner
    contract is ``mismatched``/``missing`` for it, every source is returned
    with no records (see ``_selected_native_skip``) and the reason is kept
    in ``native_skips()``.
    """
    paths = [Path(path).resolve() for path in paths]
    if paths and _selected_native_skip(game_root) is not None:
        result = {}
        for path in paths:
            raw = (expected_data or {}).get(path)
            source = UidSource(path.read_bytes() if raw is None else raw, [], {})
            result[path] = source if project is None else project(path, source)
        return result
    return load_uid_sources(paths, game_root=game_root, expected_data=expected_data,
        progress=progress, project=project, _current_sources=True)


def extract_uid_records(data, *, source_path=None, strings=None, game_root=None, **parameters):
    """Source-backed single-file operations also share child proofs safely.

    Byte-only and explicitly prepared/pool-backed calls keep the format
    reader's original behavior and their caller's existing proof scope.
    Unprepared source-backed exports use the guarded operation.
    Bulk callers use load_uid_sources rather than opening one scope per file.
    """
    if source_path is None or strings is not None or any(value is not None for value in parameters.values()):
        return _extract(data, source_path=source_path, strings=strings,
            game_root=game_root, **parameters)
    path = Path(source_path).resolve()
    return load_current_uid_sources([path], game_root=game_root, expected_data={path: data})[path].records
