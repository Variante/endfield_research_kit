"""Render a serialized export payload as the text a diff can read.

Most of the export's ``game/Json`` tree is not JSON text. LevelData,
LevelScriptData and LevelScriptTemplateData carry MemoryPack payloads under a
``.json`` name, and so does ``GameplayConfig/DialogIdTable.json``. Decoding
those bytes as UTF-8 with replacement characters and diffing the result
produces mojibake that says nothing about what changed, so this module routes a
path to the maintained ``scripts.game_data`` reader that already owns it and
renders the reader's own result instead.

A path no reader routes returns ``None``. That is the honest outcome for an
opaque payload: no text, rather than noise that looks like text. The reader is
never widened here -- routing only reaches readers that exist.

The page builders keep their own routing tables where a record needs page
shape (``scripts.webui.data_inspector`` carries a kind and a lane per table).
This module exists for the consumers that only need the payload rendered as
comparable text, and both reach the same ``scripts.game_data`` readers.
"""

from __future__ import annotations

import dataclasses
import json
import os
import struct
import threading
from pathlib import Path
from typing import Any, Callable

from scripts.game_data.leveldata_binary import frame_leveldata_named_prefix
from scripts.game_data.levelscript_binary import frame_levelscript_named
from scripts.game_data.levelscript_template_binary import frame_levelscript_template
from scripts.game_data.memorypack.tables import (
    DIALOG_ID_TABLE_REL,
    decode_dialog_id_table_memorypack,
)
from scripts.game_data.string_pool import (
    StringPool,
    StringPoolDecodeError,
    differs_only_by_pool_renumbering,
    export_string_pool,
)


# What a reader raises when the payload is not the shape it proves. Anything
# else is a defect in the reader and must not be swallowed here.
READER_ERRORS = (IndexError, KeyError, TypeError, ValueError, struct.error)

JSON_ROOT = "game/Json/"


_POOLS: dict[str, tuple[tuple, StringPool | None]] = {}
_POOLS_LOCK = threading.Lock()


def _pool_pages_fingerprint(pool_dir: Path) -> tuple:
    try:
        with os.scandir(pool_dir) as entries:
            return tuple(sorted(
                (entry.name, stat.st_size, stat.st_mtime_ns)
                for entry in entries
                if entry.is_file() and (stat := entry.stat())
            ))
    except FileNotFoundError:
        return ()


def _export_pool(export_root: Path) -> StringPool | None:
    """The export's string pool, reused while its page files are unchanged.

    Opening a pool reads every page header and each decoded page again, so a
    fresh pool per payload made one Updates scan read the whole pool once per
    file. The pool is reopened when any page's name, size or mtime changes, so
    a rewritten pool is never served from the cache.
    """

    json_dir = Path(export_root) / "game" / "Json"
    fingerprint = _pool_pages_fingerprint(json_dir / "StringPool")
    key = os.path.normcase(os.path.abspath(json_dir))
    with _POOLS_LOCK:
        cached = _POOLS.get(key)
        if cached is not None and cached[0] == fingerprint:
            return cached[1]
        pool = export_string_pool(json_dir)
        _POOLS[key] = (fingerprint, pool)
        return pool


@dataclasses.dataclass(frozen=True, slots=True)
class DecodedText:
    """One payload rendered as diffable text, with its own evidence bounds."""

    text: str
    decoder: str
    coverage: str  # "whole_file" or "partial"


def _leveldata(rel_path: str, data: bytes, strings: StringPool | None) -> dict[str, Any]:
    return frame_leveldata_named_prefix(data, strings=strings)


def _levelscript(rel_path: str, data: bytes, strings: StringPool | None) -> dict[str, Any]:
    return frame_levelscript_named(data, source=rel_path, strings=strings)


def _levelscript_template(
    rel_path: str, data: bytes, strings: StringPool | None
) -> dict[str, Any]:
    return frame_levelscript_template(data, strings=strings)


def _dialog_id_table(rel_path: str, data: bytes, strings: StringPool | None) -> dict[str, Any]:
    return decode_dialog_id_table_memorypack(
        DIALOG_ID_TABLE_REL, data, len(data), strings=strings
    )


# Export-relative path prefix -> (dotted reader name, call). A prefix ending in
# ``/`` routes a whole family; one ending in ``.json`` routes a single file.
# Each call receives the owning export's string pool. A missing pool never
# selects an alternative wire format.
RouteCall = Callable[[str, bytes, StringPool | None], dict[str, Any]]
ROUTES: tuple[tuple[str, str, RouteCall], ...] = (
    (
        JSON_ROOT + "LevelData/",
        "scripts.game_data.leveldata_binary.frame_leveldata_named_prefix",
        _leveldata,
    ),
    (
        JSON_ROOT + "LevelScriptData/",
        "scripts.game_data.levelscript_binary.frame_levelscript_named",
        _levelscript,
    ),
    (
        JSON_ROOT + "LevelScriptTemplateData/",
        "scripts.game_data.levelscript_template_binary.frame_levelscript_template",
        _levelscript_template,
    ),
    (
        JSON_ROOT + "GameplayConfig/DialogIdTable.json",
        "scripts.game_data.memorypack.tables.decode_dialog_id_table_memorypack",
        _dialog_id_table,
    ),
)


def _route(rel_path: str) -> tuple[str, RouteCall] | None:
    normalized = rel_path.replace("\\", "/")
    for prefix, decoder, call in ROUTES:
        if normalized.startswith(prefix):
            return decoder, call
    return None


def pool_renumbering_only(
    rel_path: str, old: bytes, new: bytes, *, old_root: Path, new_root: Path
) -> bool:
    """True when a routed payload changed only by renumbered ``StringPool`` indices.

    The Updates feed compares decoded content, and a pool rebuild changes the
    bytes of every pooled payload whose strings moved without changing what
    any of them says. Only paths a reader routes are pooled payloads; each
    side resolves against its own export's pool, and an unreadable pool
    answers ``False`` so the change stays visible.
    """

    if _route(rel_path) is None:
        return False
    try:
        return differs_only_by_pool_renumbering(
            old, new, _export_pool(old_root), _export_pool(new_root)
        )
    except StringPoolDecodeError:
        return False


# Reader provenance that hashes the payload's raw bytes. It changes whenever
# the bytes do, so it is not decoded content and a rendering for comparison
# leaves it out.
RAW_PROVENANCE_KEYS = frozenset({"sourceSha256"})


def _without_raw_provenance(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _without_raw_provenance(item) for key, item in value.items()
                if key not in RAW_PROVENANCE_KEYS}
    if isinstance(value, (list, tuple)):
        return [_without_raw_provenance(item) for item in value]
    return value


def render_decoded_payload(
    rel_path: str, data: bytes, *, export_root: Path | None = None
) -> DecodedText | None:
    """Render ``data`` through the reader that owns ``rel_path``.

    Returns ``None`` when no reader routes the path, when the reader rejects
    the payload, or when it decodes nothing. The first line of the rendered
    text names the reader and how much of the file it read, so a reader that
    covers only part of a payload cannot be mistaken for a complete view of it.
    Raw-byte provenance (``RAW_PROVENANCE_KEYS``) is left out: the text is
    what the Updates feed compares, and it must change only with content.

    ``export_root`` names the export that holds ``rel_path``; its
    ``game/Json/StringPool`` supplies the selected pool. Each reader owns its
    wire format and refuses any pooled index that requires an unavailable pool.
    """

    route = _route(rel_path)
    if route is None:
        return None
    decoder, call = route
    try:
        strings = _export_pool(export_root) if export_root is not None else None
        result = call(rel_path, data, strings)
    except READER_ERRORS:
        return None
    if not isinstance(result, dict) or not result:
        return None
    consumed = result.get("bytesConsumed")
    whole = type(consumed) is int and consumed == len(data) and result.get("schemaStatus") in {"exact", "named_exact"}
    coverage = "whole_file" if whole else "partial"
    read = (
        f"{consumed} of {len(data)} bytes read"
        if isinstance(consumed, int)
        else f"{len(data)} bytes, read extent not recorded"
    )
    header = f"# {decoder}: {coverage}, {read}"
    body = json.dumps(_without_raw_provenance(result), indent=2, ensure_ascii=False, default=str, sort_keys=True)
    return DecodedText(text=f"{header}\n{body}", decoder=decoder, coverage=coverage)
