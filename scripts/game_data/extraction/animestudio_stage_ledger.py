"""Per-call completion ledger for AnimeStudio stage items, so a rerun skips finished calls.

A full installed-game extraction is a few hours of AnimeStudio calls. When one
call fails the run publishes nothing, and ``client_update --resume`` used to
redo every call. Convert shards already reuse per-asset results through
``animestudio_asset_cache.json``; this ledger covers the remaining calls (the
asset-map pass and every non-sharded JSON/Convert type item).

What a record proves
    A record says one AnimeStudio invocation exited cleanly and left exactly
    the recorded output files. It is reused only when all of these still hold:

    - the call's full argv is identical (types, filters, map ops, flags);
    - the CLI fingerprint (entry point plus every AnimeStudio assembly), the
      DummyDll signature and the installed-layer source fingerprint (primary
      layer, every fallback layer, overlay skip list) equal the recorded ones;
    - every input file the argv names (asset/CAB maps, filter files, skip
      lists, dependency files) has the recorded content SHA256, and for
      non-map stages so do the published asset and CAB maps;
    - every output footprint (type folder, document store, export manifest,
      object-index and diagnostics parts) has the recorded path, size and
      mtime, so a deleted, cleared or rewritten output withdraws the record.

    Missing signatures disable the ledger (fail closed); a rebuilt CLI, a game
    update or a changed option therefore reruns every call, unless the run is
    given the earlier CLI build's provenance explicitly
    (``--animestudio-accept-cli-signature``), when its records are re-keyed. Records never
    outlive their footprint: publication deletes JSON call stores, and the
    next run's check sees that.

What it does not prove
    Nothing about the decoded content: it is reuse of an identical call, not a
    second validation. The logs of a reused call are the stored copies of the
    original call's logs, copied to the current run's log names so log
    summaries and the export summary keep working.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LEDGER_SCHEMA = "endfield.animestudio-stage-item-ledger.v1"
LEDGER_FILE_NAME = "stage_item_ledger.json"
LEDGER_LOG_DIR_NAME = "stage_item_ledger_logs"


def _stamp_path(path: Path) -> list[Any]:
    """Size/mtime listing of a file or folder; an absent path is recorded as such."""
    if path.is_file():
        stat = path.stat()
        return [[".", stat.st_size, stat.st_mtime_ns]]
    if not path.is_dir():
        return []
    rows: list[Any] = []
    for dirpath, _dirnames, filenames in os.walk(path):
        for filename in filenames:
            child = Path(dirpath) / filename
            stat = child.stat()
            rows.append([child.relative_to(path).as_posix(), stat.st_size, stat.st_mtime_ns])
    rows.sort()
    return rows


@dataclass
class StageLedger:
    """Thread-safe ledger shared by every call of one extraction run."""

    path: Path
    enabled: bool = True
    _entries: dict[str, Any] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _digests: dict[tuple[str, int, int], str] = field(default_factory=dict)

    @classmethod
    def open(cls, work_dir: Path, *, enabled: bool) -> "StageLedger":
        path = work_dir / LEDGER_FILE_NAME
        ledger = cls(path=path, enabled=enabled)
        if not enabled or not path.is_file():
            return ledger
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ledger  # unreadable ledger = no reuse
        if payload.get("schema") == LEDGER_SCHEMA and isinstance(payload.get("entries"), dict):
            ledger._entries = payload["entries"]
        ledger.prune_logs()
        return ledger

    @property
    def log_dir(self) -> Path:
        return self.path.parent / LEDGER_LOG_DIR_NAME

    def _file_digest(self, path: Path) -> str:
        stat = path.stat()
        memo_key = (str(path), stat.st_size, stat.st_mtime_ns)
        with self._lock:
            cached = self._digests.get(memo_key)
        if cached is not None:
            return cached
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 22), b""):
                digest.update(chunk)
        value = digest.hexdigest().upper()
        with self._lock:
            self._digests[memo_key] = value
        return value

    def _input_digests(self, paths: list[Path]) -> list[Any]:
        rows: list[Any] = []
        for path in sorted(set(paths), key=str):
            if path.is_file():
                rows.append([str(path), self._file_digest(path)])
            elif path.is_dir():
                children = sorted(child for child in path.rglob("*") if child.is_file())
                rows.append([str(path), [[child.relative_to(path).as_posix(), self._file_digest(child)]
                                         for child in children]])
            else:
                rows.append([str(path), None])
        return rows

    def key(self, argv: list[str], input_paths: list[Path], signatures: dict[str, Any]) -> str | None:
        """Identity of one call, or None when it cannot be proven (ledger off or a signature missing)."""
        if not self.enabled or any(value is None for value in signatures.values()):
            return None
        payload = {
            "schema": LEDGER_SCHEMA,
            "argv": argv,
            "signatures": signatures,
            "inputs": self._input_digests(input_paths),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    @staticmethod
    def footprint(paths: list[Path]) -> list[Any]:
        return [[str(path), _stamp_path(path)] for path in sorted(set(paths), key=str)]

    def lookup(self, key: str, footprint_paths: list[Path]) -> dict[str, Any] | None:
        """The record for ``key`` if its outputs are still exactly what it left."""
        if not self.enabled:
            return None
        with self._lock:
            entry = self._entries.get(key)
        if not entry:
            return None
        if entry.get("footprint") != self.footprint(footprint_paths):
            return None
        for name in ("stdout", "stderr"):
            if not (self.log_dir / entry.get(name, "")).is_file():
                return None
        return entry

    def adopt(self, old_key: str, new_key: str, footprint_paths: list[Path]) -> dict[str, Any] | None:
        """Re-key a record made under an accepted earlier identity; see ``lookup``.

        Used only when the caller was told that a different CLI build's records
        stand for the current one. The footprint and stored logs are checked
        exactly as for an ordinary hit, and the old key is dropped.
        """
        entry = self.lookup(old_key, footprint_paths)
        if entry is None:
            return None
        with self._lock:
            self._entries[new_key] = entry
            self._entries.pop(old_key, None)
            self._save_locked()
        return entry

    def still_valid(self, entry: dict[str, Any], footprint_paths: list[Path]) -> bool:
        return entry.get("footprint") == self.footprint(footprint_paths)

    def record(
        self,
        key: str,
        *,
        name: str,
        footprint_paths: list[Path],
        stdout_log: Path,
        stderr_log: Path,
        duration_seconds: float,
    ) -> None:
        if not self.enabled:
            return
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stored = {}
        for stream, source in (("stdout", stdout_log), ("stderr", stderr_log)):
            target = self.log_dir / f"{key}.{stream}.log"
            if source.is_file():
                shutil.copyfile(source, target)
            else:
                target.write_text("", encoding="utf-8")
            stored[stream] = target.name
        entry = {
            "name": name,
            "duration_seconds": duration_seconds,
            "footprint": self.footprint(footprint_paths),
            **stored,
        }
        with self._lock:
            self._entries[key] = entry
            self._save_locked()

    def forget(self, key: str) -> None:
        with self._lock:
            if self._entries.pop(key, None) is not None:
                self._save_locked()

    def restore_logs(self, entry: dict[str, Any], stdout_log: Path, stderr_log: Path) -> None:
        stdout_log.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.log_dir / entry["stdout"], stdout_log)
        shutil.copyfile(self.log_dir / entry["stderr"], stderr_log)

    def prune_logs(self) -> None:
        """Drop stored logs that no record names."""
        if not self.log_dir.is_dir():
            return
        with self._lock:
            live = {entry.get(stream) for entry in self._entries.values() for stream in ("stdout", "stderr")}
        for path in self.log_dir.iterdir():
            if path.name not in live:
                path.unlink()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(
            json.dumps({"schema": LEDGER_SCHEMA, "entries": self._entries}, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temp, self.path)
