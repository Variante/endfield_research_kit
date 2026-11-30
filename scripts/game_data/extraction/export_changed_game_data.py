#!/usr/bin/env python3
"""Incrementally refresh locally exported VFS files without touching Updates.

The prepare phase compares authenticated VFS metadata against the last local
snapshot, stages only added/modified logical files, applies removals, and
writes a pending manifest.  The finalize phase advances the local snapshot
only after export.bat has completed every WebUI builder.

The snapshot is private to the export root and compares each logical file's
decoded FileDataMd5 plus its length, type, path and encryption identity.
Changed structured files are dumped with exact full-path filters, the staged
output set is validated, and deletions are applied explicitly. The first run
after a client update may seed the old side only from a certified VFS audit
ledger whose input set and physical inventory bind to the previous export
summary; otherwise it fails closed and requires a full export. Bundle-derived
outputs are refreshed by the WebUI synchronization orchestrator, because a
changed bundle does not prove per-output ownership. This low-level structured
phase never reads or writes Updates state.

CLI exit code 1 permits the wrapper to repair unavailable delta evidence with
a full export. Reader-command failures use exit code 2 and must stop instead.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Iterator

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

if __package__ in {None, ""}:
    raise SystemExit(
        "Run this maintained entry point as: "
        "python -m scripts.game_data.extraction.export_changed_game_data"
    )

from scripts.common import ROOT, read_json
from scripts.source_paths import ExportLayout, ExportLayoutError, packed_game_dir
from scripts.game_data.game_file_store import GameFileStore, GameFileStoreWriter
from scripts.game_data.extraction.export_full_from_game import (
    DEFAULT_ANIMESTUDIO,
    DEFAULT_GAME_ROOT,
    DEFAULT_OUTPUT,
    DEFAULT_REPORTS,
    SOURCE_FINGERPRINT_EXCLUDED_TOP_LEVEL,
    SOURCES,
    collect_source_sizes,
)
from scripts.game_data.extraction.scope import FOCUSED_STRUCTURED_BLOCKS, STRUCTURED_LEVELS, TERRAIN_HEIGHT_FILE_REGEX
from scripts.game_data.jsondata_blocks import JSON_BLOCKS, JSON_LIP_LANGUAGES


SCHEMA_VERSION = 1
DEFAULT_AUDIT_LEDGER = ExportLayout.configured().evidence_dir / 'animestudio/vfs_understanding_files_latest.jsonl.gz'
DEFAULT_AUDIT_SUMMARY = ExportLayout.configured().evidence_dir / 'animestudio/vfs_understanding_latest.json'
DEFAULT_EXPORT_SUMMARY = ExportLayout.configured().export_summary_path
DEFAULT_REPORT = DEFAULT_REPORTS / "local_changed_export_latest.json"
def _state_root(output_root: Path) -> Path:
    return ExportLayout(output_root).extraction_incremental_dir


def _effective_layer(game_root: Path) -> str:
    """The layer whose dump, with the other as fallback, is the client's view."""
    for layer in reversed(SOURCES):
        if (game_root / layer / "VFS").is_dir():
            return layer
    raise ChangedExportError(f"no installed VFS layer under {game_root}")
MAX_REGEX_CHARS = 6000
LOCK_BYTE_COUNT = 1


class ChangedExportError(RuntimeError):
    pass


class ChangedExportCommandError(ChangedExportError):
    """Extraction failed; a full scan cannot repair a failed reader command."""


COMMAND_FAILURE_EXIT_CODE = 2


def _acquire_workflow_lock(descriptor: int) -> None:
    """Take the advisory lock byte without blocking.

    Never replace this with a liveness probe of the recorded pid: on Windows
    ``os.kill(pid, 0)`` does not test liveness, it opens the process and calls
    TerminateProcess, so a staleness check written that way kills the running
    export instead of detecting it.
    """

    if msvcrt is not None:
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    elif fcntl is not None:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:  # pragma: no cover - every supported interpreter ships one of the two
        raise ChangedExportError("no advisory file-locking primitive is available")


def _release_workflow_lock(descriptor: int) -> None:
    if msvcrt is not None:
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    elif fcntl is not None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def _workflow_lock_holder(lock: Path) -> str:
    """Best-effort description of the holder, for the refusal message only."""

    try:
        with lock.open("rb") as stream:
            stream.seek(LOCK_BYTE_COUNT)
            recorded = stream.read(64).decode("ascii", "replace").strip()
    except OSError:
        return "holder unknown"
    return recorded or "holder unknown"


@contextmanager
def exclusive_workflow_lock(output_root: Path, *, state_root: Path | None = None) -> Iterator[None]:
    """Serialize the workflow on a lock the OS releases when its holder dies.

    The lock is a byte-range lock rather than the lock file's existence, so a
    crashed or killed run cannot leave a stale lock that blocks every later
    export until someone deletes the file by hand.  The file is kept on disk
    and records the holder's pid past the locked byte, where another process
    can still read it for diagnostics.
    """

    state_root = state_root or _state_root(output_root)
    state_root.mkdir(parents=True, exist_ok=True)
    lock = state_root / "workflow.lock"
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR)
    try:
        try:
            _acquire_workflow_lock(descriptor)
        except OSError as exc:
            raise ChangedExportError(
                f"another local changed-only export is holding {lock} ({_workflow_lock_holder(lock)})"
            ) from exc
        try:
            os.lseek(descriptor, LOCK_BYTE_COUNT, os.SEEK_SET)
            os.write(descriptor, f"pid={os.getpid()}\n".encode("ascii"))
            os.truncate(descriptor, LOCK_BYTE_COUNT + len(f"pid={os.getpid()}\n"))
            yield
        finally:
            _release_workflow_lock(descriptor)
    finally:
        os.close(descriptor)


def _slash(path: str | Path) -> str:
    return str(path).replace("\\", "/")


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, raw = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(descriptor)
    temporary = Path(raw)
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_snapshot(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, raw = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(descriptor)
    temporary = Path(raw)
    try:
        with temporary.open("wb") as output:
            with gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as compressed:
                compressed.write((json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_snapshot(path: Path) -> dict[str, Any]:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise ChangedExportError(f"invalid local incremental snapshot {path}: {exc}") from exc
    if payload.get("schemaVersion") != SCHEMA_VERSION or not isinstance(payload.get("files"), list):
        raise ChangedExportError(f"unsupported local incremental snapshot: {path}")
    return payload


def structured_steps(mode: str) -> list[dict[str, Any]]:
    if mode not in {"focused", "default"}:
        raise ChangedExportError("--changed-only supports focused or default structured mode, not debug")
    steps = [{"name": "required", "blocks": FOCUSED_STRUCTURED_BLOCKS, "regexes": ()}]
    if mode == "default":
        steps.append({"name": "terrain_height", "blocks": ("terrain",), "regexes": (TERRAIN_HEIGHT_FILE_REGEX,)})
    return steps


def _run(command: list[str], *, cwd: Path = ROOT) -> None:
    try:
        subprocess.run(command, cwd=cwd, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ChangedExportCommandError(f"command failed: {command[0]} ({exc})") from exc


def _load_index_rows(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    files: list[dict[str, Any]] = []
    summary: dict[str, Any] | None = None
    seen: set[str] = set()
    language_chunks: dict[str, dict[str, bool]] = {}
    language_blocks = {JSON_BLOCKS[block] for block in JSON_LIP_LANGUAGES}
    try:
        with path.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                record_type = row.get("recordType")
                if record_type == "file":
                    logical_id = str(row.get("logicalId") or "")
                    if not logical_id or logical_id in seen:
                        raise ChangedExportError(f"duplicate/empty logicalId at {path}:{line_number}: {logical_id!r}")
                    seen.add(logical_id)
                    block = row.get("blockName")
                    language = JSON_LIP_LANGUAGES.get(row.get("fileBlockTypeValue"))
                    if language or block in language_blocks:
                        chunk, exists = row.get("chunkFile"), row.get("chunkExists")
                        if (not language or block != "JsonLip" + language
                                or type(exists) is not bool or not isinstance(chunk, str) or not chunk):
                            raise ChangedExportError(f"invalid JsonLip chunk identity at {path}:{line_number}")
                        chunks = language_chunks.setdefault(block, {})
                        if chunk in chunks and chunks[chunk] != exists:
                            raise ChangedExportError(f"conflicting JsonLip chunk state at {path}:{line_number}")
                        chunks[chunk] = exists
                    files.append({
                        "logicalId": logical_id,
                        "blockName": str(row.get("blockName") or ""),
                        "blockTypeValue": int(row.get("fileBlockTypeValue")),
                        "virtualPath": str(row.get("fileName") or ""),
                        "fileDataMd5DisplayHex": str(row.get("fileDataMd5") or "").upper(),
                        "length": int(row.get("length")),
                        "encrypted": bool(row.get("encrypted")),
                    })
                elif record_type == "summary":
                    summary = row
    except ChangedExportError:
        raise
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ChangedExportError(f"invalid VFS index {path}: {exc}") from exc
    if summary is None:
        raise ChangedExportError(f"VFS index has no terminal summary: {path}")
    # An optional language may be wholly undownloaded, but a partly missing
    # block must fail even if its summary incorrectly reports no missing chunks.
    for block, chunks in language_chunks.items():
        if any(chunks.values()) and not all(chunks.values()):
            raise ChangedExportError(f"VFS index contains partially missing {block} chunks: {path}")
    excluded = {name: chunks for name, chunks in language_chunks.items() if not any(chunks.values())}
    if int(summary.get("missingChunkCount") or 0) != sum(map(len, excluded.values())):
        raise ChangedExportError(f"VFS index contains missing chunks: {path}")
    if int(summary.get("fileCount") or 0) != len(files):
        raise ChangedExportError(
            f"VFS index count mismatch for {path}: expected={summary.get('fileCount')}, actual={len(files)}"
        )
    return [row for row in files if row["blockName"] not in excluded], summary


def scan_source(
    *, executable: Path, game_root: Path, source: str, mode: str, work: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    primary = game_root / source
    fallback_name = "Persistent" if source == "StreamingAssets" else "StreamingAssets"
    fallback = game_root / fallback_name
    combined: dict[str, dict[str, Any]] = {}
    summaries: list[dict[str, Any]] = []
    for index, step in enumerate(structured_steps(mode)):
        output = work / f"{source}-{index}-{step['name']}.jsonl"
        command = [str(executable), "vfs-index", "--jsonl", "-s", str(primary), "-o", str(output)]
        if fallback.is_dir():
            command.extend(["--fallback-assets", str(fallback)])
        for block in step["blocks"]:
            command.extend(["--block-type", str(block)])
        for pattern in step["regexes"]:
            command.extend(["--file-regex", str(pattern)])
        _run(command)
        rows, summary = _load_index_rows(output)
        summaries.append(summary)
        for row in rows:
            logical_id = row["logicalId"]
            if logical_id in combined:
                raise ChangedExportError(f"logical file appears in multiple structured steps: {logical_id}")
            combined[logical_id] = row
    return [combined[key] for key in sorted(combined)], summaries


def _file_map(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        logical_id = str(row["logicalId"])
        if logical_id in result:
            raise ChangedExportError(f"duplicate baseline logicalId: {logical_id}")
        result[logical_id] = row
    return result


def classify_changes(
    previous: Iterable[dict[str, Any]], current: Iterable[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    old = _file_map(previous)
    new = _file_map(current)
    added = [new[key] for key in sorted(new.keys() - old.keys())]
    deleted = [old[key] for key in sorted(old.keys() - new.keys())]
    modified: list[dict[str, Any]] = []
    unchanged: list[dict[str, Any]] = []
    identity_fields = ("blockTypeValue", "virtualPath", "fileDataMd5DisplayHex", "length", "encrypted")
    for key in sorted(old.keys() & new.keys()):
        target = modified if any(old[key].get(field) != new[key].get(field) for field in identity_fields) else unchanged
        target.append(new[key])
    return {"added": added, "modified": modified, "deleted": deleted, "unchanged": unchanged}


def _audit_seed_rows(path: Path, mode: str) -> tuple[list[dict[str, Any]], str]:
    allowed_blocks = {"Table", "Video", "AuditVideo", *JSON_BLOCKS.values()}
    terrain_re = re.compile(TERRAIN_HEIGHT_FILE_REGEX) if mode == "default" else None
    rows: dict[str, dict[str, Any]] = {}
    input_set = ""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if row.get("recordType") != "file" or row.get("boundaryStatus") != "boundary_verified":
                    continue
                block = str(row.get("blockName") or "")
                virtual_path = str(row.get("virtualPath") or "")
                if block == "Terrain" and terrain_re is not None and terrain_re.fullmatch(virtual_path):
                    pass
                elif block not in allowed_blocks:
                    continue
                logical_id = f"{block}/{virtual_path.lstrip('/')}"
                if logical_id in rows:
                    raise ChangedExportError(f"duplicate logical file in audit seed: {logical_id}")
                input_set = input_set or str(row.get("inputSetSha256") or "")
                if input_set != str(row.get("inputSetSha256") or ""):
                    raise ChangedExportError("audit seed mixes input-set fingerprints")
                rows[logical_id] = {
                    "logicalId": logical_id,
                    "blockName": block,
                    "blockTypeValue": int(row.get("blockTypeValue")),
                    "virtualPath": virtual_path,
                    "fileDataMd5DisplayHex": str(row.get("declaredFileDataMd5DisplayHex") or "").upper(),
                    "length": int(row.get("length")),
                    "encrypted": bool(row.get("encrypted")),
                }
    except ChangedExportError:
        raise
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ChangedExportError(f"invalid audit seed {path}: {exc}") from exc
    if not rows or not input_set:
        raise ChangedExportError(f"audit seed contains no usable verified files: {path}")
    return [rows[key] for key in sorted(rows)], input_set


def validate_audit_seed_summary(
    path: Path,
    *,
    ledger_input_set: str,
    game_root: Path,
    previous_source: dict[str, Any],
) -> None:
    """Bind the certified Persistent ledger to the export being refreshed.

    The audit inventories every old VFS metadata (``.blc``) file, which with
    the non-VFS files is what the source fingerprint counts. Files outside VFS
    are small launcher/config companions; their current count binds the audit
    to the previous source file count, while the previous byte total must still
    contain every certified VFS byte. Companion files may change independently
    during the same client patch, so their old byte total cannot be inferred
    from the current copies.
    """

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ChangedExportError(f"invalid audit summary {path}: {exc}") from exc
    if payload.get("inputSetSha256") != ledger_input_set:
        raise ChangedExportError("audit summary and ledger input-set fingerprints differ")
    expected_primary = (game_root / "Persistent").resolve()
    actual_primary = Path(str(payload.get("primaryAssets") or "")).resolve()
    if os.path.normcase(str(actual_primary)) != os.path.normcase(str(expected_primary)):
        raise ChangedExportError(
            f"audit primary root mismatch: expected={expected_primary}, actual={actual_primary}"
        )
    inventory: dict[str, int] = {}
    # Chunk files do not enter the source fingerprint (see
    # counts_toward_source_fingerprint); the catalogs that select them do.
    for collection in (payload.get("sourceFingerprints"),):
        if not isinstance(collection, list):
            raise ChangedExportError(f"audit summary has no complete VFS inventory: {path}")
        for row in collection:
            if not isinstance(row, dict) or row.get("role") != "primary":
                continue
            item_path = os.path.normcase(str(Path(str(row.get("path") or "")).resolve()))
            if not item_path or item_path in inventory:
                raise ChangedExportError(f"duplicate/empty primary VFS inventory path in {path}: {item_path!r}")
            inventory[item_path] = int(row.get("length"))
    if not inventory:
        raise ChangedExportError(f"audit summary has no primary VFS inventory: {path}")

    non_vfs_files = 0
    excluded = SOURCE_FINGERPRINT_EXCLUDED_TOP_LEVEL.get("Persistent", frozenset())
    for item in expected_primary.rglob("*"):
        if not item.is_file():
            continue
        relative = item.relative_to(expected_primary)
        if relative.parts and (relative.parts[0] in excluded or relative.parts[0].lower() == "vfs"):
            continue
        non_vfs_files += 1
    reconstructed_files = len(inventory) + non_vfs_files
    certified_vfs_bytes = sum(inventory.values())
    expected = {key: int(previous_source.get(key) or -1) for key in ("files", "bytes")}
    if expected["files"] != reconstructed_files or expected["bytes"] < certified_vfs_bytes:
        raise ChangedExportError(
            "certified audit does not describe the previous exported Persistent source: "
            f"expected={expected}, reconstructedFiles={reconstructed_files}, "
            f"certifiedVfsBytes={certified_vfs_bytes}"
        )


def output_relative_path(row: dict[str, Any]) -> PurePosixPath:
    block = str(row["blockName"])
    raw_virtual_path = str(row["virtualPath"]).replace("\\", "/")
    if raw_virtual_path.startswith("/") or re.match(r"^[A-Za-z]:", raw_virtual_path):
        raise ChangedExportError(f"unsafe logical output path: {raw_virtual_path}")
    virtual_path = raw_virtual_path
    source = PurePosixPath(virtual_path)
    if not virtual_path or ".." in source.parts or source.is_absolute():
        raise ChangedExportError(f"unsafe logical output path: {virtual_path}")
    if block == "Table":
        return PurePosixPath("Table") / f"{source.stem}.json"
    if block == "Lua":
        name = virtual_path
        if not name.endswith(".lua"):
            suffix = ".lua.enc"
            while name.endswith(suffix):
                name = name[: -len(suffix)]
            name += ".lua"
        return PurePosixPath("Lua") / name
    if block in {"Video", "AuditVideo"} and virtual_path.endswith(".usm"):
        return PurePosixPath(virtual_path[:-4] + ".mp4")
    return source


def _regex_batches(rows: list[dict[str, Any]]) -> list[str]:
    batches: list[str] = []
    current: list[str] = []
    current_length = 5
    for row in rows:
        item = re.escape(str(row["virtualPath"]).replace("\\", "/"))
        added = len(item) + (1 if current else 0)
        if current and current_length + added > MAX_REGEX_CHARS:
            batches.append(r"^(?:" + "|".join(current) + r")$")
            current = []
            current_length = 5
        current.append(item)
        current_length += added
    if current:
        batches.append(r"^(?:" + "|".join(current) + r")$")
    return batches


@dataclass(frozen=True)
class StagedPackedFile:
    store: Path
    game_path: str


def stage_changed_files(
    *, executable: Path, game_root: Path, source: str, rows: list[dict[str, Any]], stage: Path
) -> dict[PurePosixPath, Path | StagedPackedFile]:
    primary = game_root / source
    fallback_name = "Persistent" if source == "StreamingAssets" else "StreamingAssets"
    fallback = game_root / fallback_name
    by_block: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_block.setdefault(str(row["blockName"]), []).append(row)
    packed_stores: list[Path] = []
    for block, block_rows in sorted(by_block.items()):
        for pattern in _regex_batches(block_rows):
            command = [
                str(executable), "dump", "-s", str(primary), "-o", str(stage),
                "--block-type", block, "--file-regex", pattern, "--verify-md5",
            ]
            if block in JSON_BLOCKS.values():
                packed_store = stage / f"_packed_{len(packed_stores)}.sqlite"
                packed_stores.append(packed_store)
                command.extend(["--packed-game-store", str(packed_store)])
            if fallback.is_dir():
                command.extend(["--fallback-assets", str(fallback)])
            _run(command)
    packed_rows: dict[PurePosixPath, StagedPackedFile] = {}
    for packed_store in packed_stores:
        reader = GameFileStore(packed_store)
        try:
            for packed_row in reader.rows("Json/LipSync"):
                relative = PurePosixPath("Data") / packed_row.path
                if relative in packed_rows:
                    raise ChangedExportError(f"multiple changed logical files map to {relative}")
                packed_rows[relative] = StagedPackedFile(packed_store, packed_row.path)
        finally:
            reader.close()
    expected: dict[PurePosixPath, Path | StagedPackedFile] = {}
    for row in rows:
        relative = output_relative_path(row)
        staged = stage.joinpath(*relative.parts)
        if relative in expected:
            raise ChangedExportError(f"multiple changed logical files map to {relative}")
        if relative in packed_rows:
            expected[relative] = packed_rows[relative]
        elif staged.is_file():
            expected[relative] = staged
        else:
            raise ChangedExportError(f"changed logical file produced no expected output: {row['logicalId']} -> {relative}")
    actual = {
        PurePosixPath(item.relative_to(stage).as_posix())
        for item in stage.rglob("*")
        if item.is_file() and item not in packed_stores
    } | set(packed_rows)
    if actual != set(expected):
        extra = sorted(str(item) for item in actual - set(expected))[:8]
        missing = sorted(str(item) for item in set(expected) - actual)[:8]
        raise ChangedExportError(f"staged output mismatch: extra={extra}, missing={missing}")
    return expected


class PublishJournal:
    """Undo log for one publication, spanning every source it covers.

    A prepare publishes StreamingAssets and Persistent as a single transaction.
    Unwinding only the failing source would leave export_full/ half-updated
    with nothing on disk recording it: no manifest is written, so the next
    changed-only run correctly redoes the work, but a plain export.bat run in
    between would build WebUI data from the mixed tree while
    verify_export_freshness still reported fresh, because it compares the
    recorded source fingerprints against the client and never the export
    contents.
    """

    def __init__(self) -> None:
        self._moved_backups: list[tuple[Path, Path]] = []
        self._published: list[Path] = []
        # (store, game/-relative path, previous bytes or None)
        self._store_changes: list[tuple[Path, str, bytes | None]] = []

    def record_backup(self, backup_path: Path, destination: Path) -> None:
        self._moved_backups.append((backup_path, destination))

    def record_publish(self, destination: Path) -> None:
        self._published.append(destination)

    def record_store_change(self, store: Path, game_path: str, previous: bytes | None) -> None:
        """Record a packed file about to change: rollback restores its bytes or drops the row."""
        self._store_changes.append((store, game_path, previous))

    def roll_back(self) -> None:
        if self._store_changes:
            by_store: dict[Path, list[tuple[str, bytes | None]]] = {}
            for store, game_path, previous in self._store_changes:
                by_store.setdefault(store, []).append((game_path, previous))
            for store, changes in by_store.items():
                with GameFileStoreWriter(store) as writer:
                    for game_path, previous in reversed(changes):
                        if previous is not None:
                            writer.put(game_path, previous)
                        else:
                            writer.delete(game_path)
            self._store_changes.clear()
        for destination in reversed(self._published):
            destination.unlink(missing_ok=True)
        self._published.clear()
        for backup_path, destination in reversed(self._moved_backups):
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(backup_path, destination)
        self._moved_backups.clear()


def publish_transaction(
    *,
    output_root: Path,
    source: str,
    staged: dict[PurePosixPath, Path | StagedPackedFile],
    deleted: list[dict[str, Any]],
    backup: Path,
    journal: PublishJournal | None = None,
) -> None:
    """Publish one source's changed files.

    Pass a shared ``journal`` to enlist in a multi-source transaction; the
    caller then owns rollback for every source.  Omitting it keeps the call
    self-contained and rolls itself back on failure.
    """

    layout = ExportLayout(output_root)
    destination_root = layout.game.resolve()
    destination_root.mkdir(parents=True, exist_ok=True)
    actions: dict[PurePosixPath, Path | StagedPackedFile | None] = dict(staged)
    for row in deleted:
        relative = output_relative_path(row)
        if relative in actions:
            raise ChangedExportError(f"delete/write collision for structured output {relative}")
        actions[relative] = None
    owned = journal is None
    active = PublishJournal() if journal is None else journal
    store_writer: GameFileStoreWriter | None = None
    staged_readers: dict[Path, GameFileStore] = {}
    try:
        for relative, staged_path in sorted(actions.items(), key=lambda item: str(item[0])):
            try:
                destination = layout.game_file(relative.as_posix()).resolve()
            except ExportLayoutError as exc:
                raise ChangedExportError(str(exc)) from exc
            try:
                destination.relative_to(destination_root)
            except ValueError as exc:
                raise ChangedExportError(f"structured destination escapes output root: {destination}") from exc
            game_path = destination.relative_to(destination_root).as_posix()
            if packed_game_dir(game_path) is not None:
                # Layout v4 keeps this folder in game/GameFiles.sqlite.
                if store_writer is None:
                    store_writer = GameFileStoreWriter(layout.game_file_store_path)
                current = store_writer.read_existing(game_path)
                if staged_path is None and current is None:
                    continue
                active.record_store_change(layout.game_file_store_path, game_path, current)
                if staged_path is not None:
                    if isinstance(staged_path, StagedPackedFile):
                        reader = staged_readers.get(staged_path.store)
                        if reader is None:
                            reader = GameFileStore(staged_path.store)
                            staged_readers[staged_path.store] = reader
                        store_writer.put(game_path, reader.read_bytes(staged_path.game_path))
                    else:
                        store_writer.put(game_path, staged_path.read_bytes(), mtime_ns=staged_path.stat().st_mtime_ns)
                        staged_path.unlink()
                else:
                    store_writer.delete(game_path)
                continue
            # A previous failed wrapper run may already have applied this
            # deletion while deliberately leaving the baseline unadvanced.
            # Treat that state as retryable; the old snapshot still proves
            # that this path is the deletion target.
            if staged_path is None and not destination.is_file():
                continue
            if destination.exists():
                backup_path = backup.joinpath(*relative.parts)
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(destination, backup_path)
                active.record_backup(backup_path, destination)
            if staged_path is not None:
                if isinstance(staged_path, StagedPackedFile):
                    raise ChangedExportError(f"packed staged row does not map to a packed path: {game_path}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged_path, destination)
                active.record_publish(destination)
    except Exception:
        if store_writer is not None:
            store_writer.close()
            store_writer = None
        if owned:
            active.roll_back()
        raise
    finally:
        if store_writer is not None:
            store_writer.close()
        for reader in staged_readers.values():
            reader.close()


def _snapshot_path(output_root: Path, source: str) -> Path:
    return _state_root(output_root) / f"{source.lower()}_structured_vfs.json.gz"


def _pending_snapshot_path(output_root: Path, source: str) -> Path:
    return _state_root(output_root) / f"pending_{source.lower()}_structured_vfs.json.gz"


def _fingerprint_equal(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return all(left.get(key) == right.get(key) for key in ("files", "bytes", "fingerprint", "latest_mtime_ns"))


def can_retry_applied_abort(
    manifest: dict[str, Any],
    *,
    game_root: Path,
    output_root: Path,
    mode: str,
    current_sizes: dict[str, dict[str, Any]],
) -> bool:
    """Accept only an exact retry of files published by a completed prepare."""

    if not (
        manifest.get("schemaVersion") == SCHEMA_VERSION
        and manifest.get("complete") is True
        and manifest.get("aborted") is True
        and manifest.get("structuredFilesApplied") is True
        and manifest.get("structuredDumpMode") == mode
    ):
        return False
    try:
        manifest_game_root = Path(str(manifest["gameRoot"])).resolve()
        manifest_output_root = Path(str(manifest["outputRoot"])).resolve()
    except (KeyError, TypeError, OSError):
        return False
    if os.path.normcase(str(manifest_game_root)) != os.path.normcase(str(game_root)):
        return False
    if os.path.normcase(str(manifest_output_root)) != os.path.normcase(str(output_root)):
        return False
    manifest_sizes = manifest.get("sourceFingerprints") or {}
    return all(_fingerprint_equal(manifest_sizes.get(source) or {}, current_sizes[source]) for source in SOURCES)


def validate_full_export_seed(
    args: argparse.Namespace, summary: dict[str, Any], current_sizes: dict[str, dict[str, Any]],
) -> None:
    """Reset private delta evidence only from a current complete structured export."""
    if summary.get("command_failure_count") or summary.get("structured_incremental") or summary.get("structured_source_sizes_preserved"):
        raise ChangedExportError("delta initialization requires a successful full structured export")
    if any(not _fingerprint_equal((summary.get("source_sizes") or {}).get(source) or {}, current_sizes[source]) for source in SOURCES):
        raise ChangedExportError("delta initialization full-export source fingerprints are not current")
    layer = _effective_layer(args.game_root)
    structured = (summary.get("structured") or {}).get(layer) or {}
    blocks = set(structured.get("blocks") or ())
    if "terrain" in blocks:
        blocks.add("terrain-height")
    missing = set(STRUCTURED_LEVELS[args.structured_dump_mode]) - blocks
    if structured.get("returncode") != 0 or missing:
        raise ChangedExportError(f"delta initialization full-export scope is incomplete for {layer}: missing={sorted(missing)}")
    from scripts.game_data.extraction.verify_export_freshness import build_report, Requirements
    report = build_report(
        game_root=args.game_root, output_root=args.output, summary_path=args.export_summary,
        sources=SOURCES, requirements=Requirements(STRUCTURED_LEVELS[args.structured_dump_mode]),
    )
    if report.get("fresh") is not True:
        failures = (report.get("missingOutputs") or []) + (report.get("staleOutputs") or [])
        raise ChangedExportError(f"delta initialization full-export freshness failed: {failures[:3]}")


def prepare(args: argparse.Namespace) -> dict[str, Any]:
    game_root = args.game_root.resolve()
    output_root = args.output.resolve()
    executable = args.animestudio.resolve()
    previous_summary = read_json(args.export_summary, {})
    if not game_root.is_dir() or not output_root.is_dir():
        raise ChangedExportError(f"game/export root missing: game={game_root}, output={output_root}")
    try:
        # Only a complete layout-v2 root may be patched in place.
        ExportLayout(output_root).require()
    except ExportLayoutError as exc:
        raise ChangedExportError(str(exc)) from exc
    if not executable.is_file():
        raise ChangedExportError(f"AnimeStudio CLI not found: {executable}")
    previous_game_root = Path(str(previous_summary.get("game_root") or "")).resolve()
    previous_output_root = Path(str(previous_summary.get("output_root") or "")).resolve()
    if os.path.normcase(str(previous_game_root)) != os.path.normcase(str(game_root)):
        raise ChangedExportError(
            f"previous export summary game root mismatch: expected={game_root}, actual={previous_game_root}"
        )
    if os.path.normcase(str(previous_output_root)) != os.path.normcase(str(output_root)):
        raise ChangedExportError(
            f"previous export summary output root mismatch: expected={output_root}, actual={previous_output_root}"
        )
    existing_manifest = read_json(args.manifest, {})
    if (
        existing_manifest.get("applied") is True
        and existing_manifest.get("baselineAdvanced") is not True
        and existing_manifest.get("aborted") is not True
    ):
        raise ChangedExportError(
            f"an earlier changed-only export is still pending: {args.manifest}; "
            "run the abort action before retrying"
        )
    previous_sizes = previous_summary.get("source_sizes") or {}
    current_sizes = collect_source_sizes(game_root, SOURCES)
    if args.initialize_from_full_export:
        validate_full_export_seed(args, previous_summary, current_sizes)
    retry_applied_abort = can_retry_applied_abort(
        existing_manifest,
        game_root=game_root,
        output_root=output_root,
        mode=args.structured_dump_mode,
        current_sizes=current_sizes,
    )
    if not previous_sizes:
        raise ChangedExportError("previous export summary has no source_sizes; run one full export first")

    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    work_parent = ExportLayout(output_root).work_dir / "changed"
    work_parent.mkdir(parents=True, exist_ok=True)
    state_rows: list[dict[str, Any]] = []
    audit_seed: tuple[list[dict[str, Any]], str] | None = None
    with tempfile.TemporaryDirectory(prefix="changed-export-", dir=work_parent) as raw_work:
        work = Path(raw_work)
        prepared: list[tuple[str, dict[PurePosixPath, Path | StagedPackedFile], list[dict[str, Any]], list[dict[str, Any]]]] = []
        for source in SOURCES:
            current_rows, scan_summaries = scan_source(
                executable=executable, game_root=game_root, source=source, mode=args.structured_dump_mode, work=work
            )
            baseline_path = _snapshot_path(output_root, source)
            baseline_kind = "local_snapshot"
            if args.initialize_from_full_export:
                previous_rows = current_rows
                baseline_kind = "current_full_export_initialized"
            elif retry_applied_abort:
                previous_rows = current_rows
                baseline_kind = "applied_aborted_retry"
            elif baseline_path.is_file():
                baseline = _read_snapshot(baseline_path)
                if baseline.get("structuredDumpMode") != args.structured_dump_mode:
                    raise ChangedExportError(
                        f"local snapshot mode mismatch for {source}: "
                        f"snapshot={baseline.get('structuredDumpMode')}, requested={args.structured_dump_mode}; "
                        "run a full export before changing structured dump modes"
                    )
                previous_rows = baseline["files"]
            elif _fingerprint_equal(previous_sizes.get(source) or {}, current_sizes[source]):
                previous_rows = current_rows
                baseline_kind = "unchanged_source_initialized"
            elif source == "Persistent" and args.audit_ledger.is_file():
                if audit_seed is None:
                    audit_seed = _audit_seed_rows(args.audit_ledger, args.structured_dump_mode)
                    validate_audit_seed_summary(
                        args.audit_summary,
                        ledger_input_set=audit_seed[1],
                        game_root=game_root,
                        previous_source=previous_sizes.get(source) or {},
                    )
                previous_rows = audit_seed[0]
                baseline_kind = "certified_outer_audit"
            else:
                raise ChangedExportError(
                    f"no trustworthy pre-update local snapshot for changed source {source}; run a full export once"
                )
            changes = classify_changes(previous_rows, current_rows)
            changed_rows = changes["added"] + changes["modified"]
            staged: dict[PurePosixPath, Path | StagedPackedFile] = {}
            if changed_rows and not args.check:
                stage = work / "stage" / source
                stage.mkdir(parents=True, exist_ok=True)
                staged = stage_changed_files(
                    executable=executable, game_root=game_root, source=source, rows=changed_rows, stage=stage
                )
            prepared.append((source, staged, changes["deleted"], current_rows))
            change_ledger = {
                kind: [
                    {
                        key: row[key]
                        for key in (
                            "logicalId",
                            "blockName",
                            "blockTypeValue",
                            "virtualPath",
                            "fileDataMd5DisplayHex",
                            "length",
                            "encrypted",
                        )
                    }
                    for row in changes[kind]
                ]
                for kind in ("added", "modified", "deleted")
            }
            state_rows.append({
                "source": source,
                "baselineKind": baseline_kind,
                "previousFileCount": len(previous_rows),
                "currentFileCount": len(current_rows),
                "added": len(changes["added"]),
                "modified": len(changes["modified"]),
                "deleted": len(changes["deleted"]),
                "unchanged": len(changes["unchanged"]),
                "changedFiles": change_ledger,
                "scanSummaries": scan_summaries,
            })

        if not args.check:
            # Publication and its pending snapshots are one transaction across
            # every source: a failure anywhere must leave export_full/ exactly
            # as it was, because nothing else on disk would record a partial
            # apply.
            journal = PublishJournal()
            layout = ExportLayout(output_root)
            layout.begin_write(producer="export_changed_game_data")
            try:
                effective_layer = _effective_layer(game_root)
                for source, staged, deleted, _current_rows in prepared:
                    if source != effective_layer:
                        # The base layer is scanned only to keep its snapshot
                        # current; game/ holds the effective view alone.
                        continue
                    publish_transaction(
                        output_root=output_root,
                        source=source,
                        staged=staged,
                        deleted=deleted,
                        backup=work / "backup" / source,
                        journal=journal,
                    )
                for source, _staged, _deleted, current_rows in prepared:
                    _write_snapshot(_pending_snapshot_path(output_root, source), {
                        "schemaVersion": SCHEMA_VERSION,
                        "source": source,
                        "structuredDumpMode": args.structured_dump_mode,
                        "sourceFingerprint": current_sizes[source],
                        "files": current_rows,
                    })
            except Exception:
                for source in SOURCES:
                    _pending_snapshot_path(output_root, source).unlink(missing_ok=True)
                journal.roll_back()
                # The journal restored every file, so the root is whole again.
                layout.finish_write(producer="export_changed_game_data", rolledBack=True)
                raise
            layout.finish_write(producer="export_changed_game_data")

    payload = {
        "schemaVersion": SCHEMA_VERSION,
        "mode": "check" if args.check else "prepare",
        "complete": True,
        "applied": not args.check,
        "structuredFilesApplied": not args.check,
        "updatesIntegration": "disabled",
        "gameRoot": str(game_root),
        "outputRoot": str(output_root),
        "structuredDumpMode": args.structured_dump_mode,
        "sourceFingerprints": current_sizes,
        "sources": state_rows,
        "pendingSnapshots": {
            source: _slash(_pending_snapshot_path(output_root, source)) for source in SOURCES
        },
        "auditSeedInputSetSha256": audit_seed[1] if audit_seed else None,
        "baselineAdvanced": False,
    }
    _write_json_atomic(args.report, payload)
    if not args.check:
        _write_json_atomic(args.manifest, payload)
    return payload


def finalize(args: argparse.Namespace) -> dict[str, Any]:
    manifest = read_json(args.manifest, {})
    if manifest.get("schemaVersion") != SCHEMA_VERSION or manifest.get("complete") is not True or manifest.get("applied") is not True:
        raise ChangedExportError(f"incremental manifest is not a completed prepare result: {args.manifest}")
    output_root = Path(manifest["outputRoot"]).resolve()
    for source in SOURCES:
        pending = _pending_snapshot_path(output_root, source)
        if not pending.is_file():
            raise ChangedExportError(f"pending local snapshot missing: {pending}")
    state_root = _state_root(output_root)
    with tempfile.TemporaryDirectory(prefix="finalize-", dir=state_root) as raw_backup:
        backup_root = Path(raw_backup)
        replaced: list[tuple[Path, Path | None]] = []
        try:
            for source in SOURCES:
                baseline = _snapshot_path(output_root, source)
                baseline.parent.mkdir(parents=True, exist_ok=True)
                backup = backup_root / baseline.name if baseline.exists() else None
                if backup is not None:
                    os.replace(baseline, backup)
                replaced.append((baseline, backup))
                os.replace(_pending_snapshot_path(output_root, source), baseline)
        except Exception:
            for baseline, backup in reversed(replaced):
                baseline.unlink(missing_ok=True)
                if backup is not None and backup.exists():
                    os.replace(backup, baseline)
            raise
    manifest["mode"] = "finalized"
    manifest["baselineAdvanced"] = True
    manifest["aborted"] = False
    _write_json_atomic(args.report, manifest)
    _write_json_atomic(args.manifest, manifest)
    return manifest


def abort(args: argparse.Namespace) -> dict[str, Any]:
    manifest = read_json(args.manifest, {})
    if manifest.get("schemaVersion") != SCHEMA_VERSION:
        raise ChangedExportError(f"incremental manifest is unavailable or unsupported: {args.manifest}")
    if manifest.get("baselineAdvanced") is True:
        raise ChangedExportError("cannot abort a finalized changed-only export")
    try:
        output_root = Path(manifest["outputRoot"]).resolve()
    except (KeyError, TypeError) as exc:
        raise ChangedExportError(f"incremental manifest has no valid output root: {args.manifest}") from exc
    for source in SOURCES:
        _pending_snapshot_path(output_root, source).unlink(missing_ok=True)
    manifest["structuredFilesApplied"] = bool(
        manifest.get("structuredFilesApplied") is True or manifest.get("applied") is True
    )
    manifest["mode"] = "aborted"
    manifest["applied"] = False
    manifest["aborted"] = True
    _write_json_atomic(args.report, manifest)
    _write_json_atomic(args.manifest, manifest)
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "finalize", "abort"))
    parser.add_argument("--game-root", type=Path, default=DEFAULT_GAME_ROOT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--animestudio", type=Path, default=DEFAULT_ANIMESTUDIO)
    parser.add_argument("--structured-dump-mode", choices=("focused", "default"), default="focused")
    parser.add_argument("--export-summary", type=Path, default=DEFAULT_EXPORT_SUMMARY)
    parser.add_argument("--audit-ledger", type=Path, default=DEFAULT_AUDIT_LEDGER)
    parser.add_argument("--audit-summary", type=Path, default=DEFAULT_AUDIT_SUMMARY)
    parser.add_argument("--manifest", type=Path, default=ExportLayout(DEFAULT_OUTPUT).extraction_incremental_dir / "pending_manifest.json")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--initialize-from-full-export", action="store_true",
                        help="Initialize private delta snapshots from a freshly validated full export, replacing obsolete delta evidence")
    args = parser.parse_args(argv)
    if args.action != "prepare" and args.check:
        parser.error("--check is only valid with prepare")
    if args.initialize_from_full_export and (args.action != "prepare" or args.check):
        parser.error("--initialize-from-full-export is only valid with a publishing prepare")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.action == "prepare":
            output_root = args.output.resolve()
            operation = prepare
        else:
            preview = read_json(args.manifest, {})
            output_root = Path(preview.get("outputRoot") or args.output).resolve()
            operation = finalize if args.action == "finalize" else abort
        with exclusive_workflow_lock(output_root):
            payload = operation(args)
    except ChangedExportCommandError as exc:
        print(f"[changed-export] {exc}; stopping without a full-extraction fallback", file=sys.stderr)
        return COMMAND_FAILURE_EXIT_CODE
    except ChangedExportError as exc:
        print(f"[changed-export] {exc}", file=sys.stderr)
        return 1
    totals = {
        key: sum(int(row.get(key) or 0) for row in payload.get("sources") or [])
        for key in ("added", "modified", "deleted", "unchanged")
    }
    print(f"[changed-export] {payload['mode']}: {totals}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
