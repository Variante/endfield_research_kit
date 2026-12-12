#!/usr/bin/env python3
"""Build the WebUI update feed.

This builder compares WebUI-facing exported text JSON and exported assets
between two exported game-data trees, such as ``export_1d2/`` and
``export_full/``, and writes the resulting diff for the WebUI Updates tab. The
previous export is cached as the scanner baseline, then the current export is
scanned against that baseline using the same focused roots.

``--full-export-scan`` walks every file of both roots instead. A root's
SQLite stores are not compared as one file each: the scanner expands the Unity
object store (``game/Unity.sqlite``) into one entry per stored object at its
logical path ``game/Unity/<Type>/<name>``, and the packed game-file store
(``game/GameFiles.sqlite``, the ``PACKED_GAME_DIRS`` such as
``Json/LipSync``) into one entry per stored file at its ``game/<path>``, so
the broad audit reports per-file changes. The focused default scan does not
include a packed folder. ``--prune-previous-export-untracked`` never deletes a
store file, whatever its bytes: a store holds a whole family of the previous
export in one file.

Sprite images are left out on both sides, including a saved baseline: they
are crops of exported textures, so a Sprite changes when its Texture2D does,
and older exports kept them as PNGs no crop document can be compared with.
AnimeStudio ``object_index``/``field_index`` directories (with their
``parts``) and exporter index-only JSONL, compressed and temporary files are
excluded from every comparison and previous-export prune. The published feed
keeps every matching changed entry; ``--sample-limit N`` is an opt-in
diagnostic cap (``0`` is unlimited). Only an oversized text diff preview is
bounded, never the entry itself.

Asset identity follows the exported relative path, while container-only framing
and unpacker provenance changes (PNG ancillary chunks/deflate/filters, OBJ
comments and empty-Mesh VFS offsets, FBX SDK metadata, FLAC/WAV/MP4 container
headers) are suppressed fail-closed through ``asset_content``. For unmatched
add/delete pairs and changed unstable IDs (Unity ``_p<PathID>`` exports and
numeric Wwise ``wwise/<category>/<id>`` audio) the builder also recognizes
one-to-one Unity exports whose stable name differs only by the generated
``_p<PathID>`` suffix (disambiguating multi-instance stems by exact content or
semantic content digest), decoded audio whose bytes match exactly, and FLAC/WAV
files whose lossless PCM identity matches (so metadata, encoder, or Wwise Media
ID swaps and shifts are recognized without an external decoder). A shared
filename is preferred; duplicate-content buckets pair one-to-one only inside
the same unchanged parent folder, otherwise each byte or PCM identity must be
unique. A recognized relocation with unchanged content publishes no update; a
stable Unity identity whose content also changed publishes ``modified`` with
both paths and its match basis. Several identical candidates in one folder stay
separate ``added``/``deleted`` entries rather than being guessed. The same pass
drops obsolete numeric AudioDialog copies (see
``redundant_audio_dialog_copies``); any ambiguity keeps the original add/delete
entry visible.

Every comparison also writes ``webui/data/updates/characters.json`` through
``scripts.webui.updates.characters``, independently of the asset flags and
also under ``--text-only``. ``scripts.webui.updates.page_records`` publishes
``story.json``, ``map.json``, ``gameplay.json`` beside the feed, with the
same flag independence and export-only source-record evidence boundary.

Run from the repo root:
    python -m scripts.webui.updates.build_updates
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path, PurePosixPath
from typing import Any

if __package__ in {None, ""}:
    raise SystemExit(
        "Run this maintained entry point as: "
        "python -m scripts.webui.updates.build_updates"
    )

from scripts.common import (
    WEBUI_BUILD_DIR,
    EXPORT_ROOT,
    OUT_DIR,
    UPDATES_REPORTS_DIR,
    ROOT,
    display_extension,
    normalize_posix,
    path_id_export_base_stem,
    read_json,
    rel_requires_path_id_export_name,
    write_json,
)
from scripts.webui.assets.index import ASSET_KIND_BY_EXT, VIDEO_EXTENSIONS
from scripts.webui.audio.semantics.identifiers import (
    AUDIO_DUMPER_LANGUAGE_BY_CODE,
    audio_dialog_external_media_id,
)
from scripts.source_paths import (
    ASSET_SOURCE_UNITY,
    ExportLayout,
    ExportLayoutError,
    prune_nested_source_dirs,
    resolve_asset_source_roots,
)
from scripts.webui.updates.scanner import ScanConfig, is_export_store_relative_path, scan_export_changes
from scripts.webui.updates.characters import build_character_updates, comparison_character_catalog_dir
from scripts.webui.updates.page_records import build_page_updates
from scripts.webui.updates.model_materials import previous_model_materials
from scripts.webui.updates.asset_content import (
    asset_contents_equivalent,
    asset_semantic_digest,
    flac_pcm_identity,
    normalize_obj_bytes,
    wav_pcm_identity,
)
from scripts.webui.game_tables import is_activity_table
from scripts.game_data.unity_store import open_store_if_present
from scripts.game_data.fbx_normalize import normalize_fbx
from scripts.game_data.levelscript_reader_inputs import fresh_complete_reader_inputs, reader_input_changes
from scripts.export_run import export_run
from scripts.repo_paths import REPO_ROOT

DEFAULT_STATE_DIR = ROOT / ".game-data-tracker"
DEFAULT_EXPORT_ROOT = EXPORT_ROOT
DEFAULT_PREVIOUS_EXPORT_ROOT = ROOT / "export_full_1d4d1"
DEFAULT_OUT = OUT_DIR / "updates" / "latest.json"
DEFAULT_CHARACTERS_OUT = OUT_DIR / "updates" / "characters.json"
DEFAULT_REPORT_JSON = UPDATES_REPORTS_DIR / "game-data-change-summary.json"
DEFAULT_REPORT_MD = UPDATES_REPORTS_DIR / "game-data-change-summary.md"
SCHEMA_VERSION = 1
# v2: asset keys use layout-v2 source labels (Unity/, Game/, Audio/). A state
# cached under v1 labels (StreamingAssets/, Persistent-structured/) must not be
# reused, or every old asset appears deleted.
ASSET_STATE_SCHEMA_VERSION = 2
# v4: layout-v3 roots. A full-scan baseline now holds one entry per Unity
# store row (fingerprinted by its SHA256) instead of loose object files or the
# store as one opaque file, so an older cached baseline must be rebuilt.
# v5: layout-v4 roots. Files under PACKED_GAME_DIRS (Json/LipSync) are
# game-file store rows fingerprinted by SHA256, not loose files hashed with
# BLAKE2b; a v4 baseline would report every one of them as modified.
EXPORT_BASELINE_CONFIG_SCHEMA_VERSION = 5
STATUS_ORDER = {"added": 0, "modified": 1, "deleted": 2}
ASSET_HASH_CHUNK_SIZE = 1024 * 1024
ASSET_DEFAULT_FINGERPRINT_MODE = "size"
ASSET_HASH_FINGERPRINT_MODE = "content_hash"
AUDIO_EXTENSIONS = {
    ".flac",
    ".wav",
    ".wem",
}
AUDIO_EXPORT_RELATIVE_ROOT = "game/Audio"
AUDIO_SOURCE_LABEL = "Audio"
# Sprite images are crops of exported textures, kept as crop documents
# (scripts/game_data/sprite_crops.py): a Sprite changes when its Texture2D
# does, which the diff reports. Older exports kept them as PNG files, so the
# folder is left out on both sides, including a saved baseline.
SPRITE_ASSET_PREFIX = f"{ASSET_SOURCE_UNITY}/Sprite/"
PRUNE_SAMPLE_LIMIT = 200
PRUNED_EXPORT_MANIFEST_FILENAME = "pruned-previous-export.json"
IGNORED_GAME_PATH_PREFIXES = (
    # CrashSight writes local crash/telemetry state under the game install.
    # These files churn between runs but are not installed content updates.
    "plugins/x86_64/wesight/crashsight_data/",
)
# Layout v2: only game/ is game data. meta/ (indexes, asset maps, provenance)
# and the layout marker describe an export, so they never appear as updates.
EXPORT_METADATA_RELATIVE_PATHS = ("meta", "layout.json")
WEBUI_TEXT_JSON_RELATIVE_PATHS = (
    "game/Table",
    "game/Json/MissionRuntimeAsset",
    "game/Json/LevelData",
    "game/Json/LevelScriptData",
    "game/Json/LevelScriptTemplateData",
    "game/Json/GameplayConfig/DialogIdTable.json",
    "game/Json/GameplayConfig/MissionAreaTable.json",
    "game/Json/GameplayConfig/NpcProxyTable.json",
    "game/Json/GameplayConfig/NpcProxyExDataTable.json",
    "game/Json/GameplayConfig/AtmosphericNpcClusterDataTable.json",
)

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Build webui/data/updates/latest.json from focused exported text "
            "JSON and media asset diffs."
        ),
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=DEFAULT_STATE_DIR,
        help="Persistent scanner cache and feed-history directory. Keep this outside webui/.",
    )
    parser.add_argument(
        "--export-root",
        type=Path,
        default=DEFAULT_EXPORT_ROOT,
        help="Current exported game-data tree, usually export_full/.",
    )
    parser.add_argument(
        "--previous-export-root",
        type=Path,
        default=DEFAULT_PREVIOUS_EXPORT_ROOT,
        help="Previous exported game-data tree to compare against, usually export_1d2/.",
    )
    parser.add_argument(
        "--refresh-previous-export-baseline",
        action="store_true",
        help="Rebuild the cached scanner baseline for --previous-export-root before comparing.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="WebUI update feed JSON path.",
    )
    parser.add_argument(
        "--characters-out",
        type=Path,
        default=DEFAULT_CHARACTERS_OUT,
        help="Characters-page added/modified/deleted sidecar JSON path.",
    )
    parser.add_argument(
        "--report-json",
        type=Path,
        default=DEFAULT_REPORT_JSON,
        help="Raw scanner JSON report path.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=DEFAULT_REPORT_MD,
        help="Raw scanner Markdown report path.",
    )
    parser.add_argument(
        "--sample-limit",
        type=int,
        default=0,
        help="Maximum entries per status to publish; 0 (the default) keeps every entry.",
    )
    parser.add_argument(
        "--top-line-limit",
        type=int,
        default=50,
        help="Maximum line-delta entries to preserve in the raw scanner report.",
    )
    parser.add_argument(
        "--reset-baseline",
        action="store_true",
        help="Delete cached update-diff state before rebuilding the previous-export baseline.",
    )
    parser.add_argument(
        "--text-only",
        dest="skip_asset_updates",
        action="store_true",
        help=(
            "Skip the exported image/model/video/audio asset diff. By default "
            "Updates tracks media assets plus WebUI-facing text JSON."
        ),
    )
    parser.set_defaults(skip_asset_updates=False)
    parser.add_argument(
        "--full-export-scan",
        action="store_true",
        help=(
            "Use the older broad export-folder scan instead of the focused "
            "WebUI text JSON scan. The Unity object store (game/Unity.sqlite) "
            "is expanded into one entry per object at game/Unity/<Type>/<name>, "
            "and the packed game-file store (game/GameFiles.sqlite) into one "
            "entry per file at game/<path>."
        ),
    )
    parser.add_argument(
        "--exact",
        dest="hash_asset_updates",
        action="store_true",
        help=(
            "Hash exported asset contents when comparing assets. Slower, but "
            "detects same-size binary modifications."
        ),
    )
    parser.add_argument(
        "--no-audio",
        dest="skip_audio_updates",
        action="store_true",
        help=(
            "Skip decoded audio assets in the exported asset diff while still "
            "comparing images, models, and videos."
        ),
    )
    parser.set_defaults(skip_audio_updates=False)
    parser.add_argument(
        "--prune-previous-export-untracked",
        action="store_true",
        help=(
            "After a successful comparison, delete previous-export files that "
            "exist byte-identically at the same relative path in the current "
            "export root. The export stores (game/Unity.sqlite, "
            "game/GameFiles.sqlite) are never deleted."
        ),
    )
    parser.add_argument(
        "--dry-run-prune-previous-export-untracked",
        action="store_true",
        help=(
            "Report which previous-export files would be deleted by "
            "--prune-previous-export-untracked without deleting them."
        ),
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
        help="Do not write timestamped raw scanner history for this comparison.",
    )
    return parser.parse_args(argv)


def scanner_has_baseline(state_dir: Path) -> bool:
    db_path = state_dir / "state.sqlite3"
    if not db_path.exists():
        return False
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'files'"
            ).fetchone()
            if row is None:
                return False
            count = conn.execute("SELECT COUNT(*) FROM files").fetchone()
            return bool(count and int(count[0]) > 0)
    except sqlite3.Error:
        return False


def export_baseline_state_dir(state_dir: Path) -> Path:
    return state_dir / "previous-export-baseline"


def export_compare_state_dir(state_dir: Path) -> Path:
    return state_dir / "export-diff-work"


def export_baseline_config_path(state_dir: Path) -> Path:
    return export_baseline_state_dir(state_dir) / "baseline.json"


def normalized_relative_paths(paths: list[str] | tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for path in paths:
        normalized = normalize_posix(path)
        if normalized:
            out.append(normalized)
    return out


def export_baseline_config_matches(
    state_dir: Path,
    previous_export_root: Path,
    *,
    include_relative_paths: list[str],
) -> bool:
    config = read_json(export_baseline_config_path(state_dir), default={})
    if not isinstance(config, dict):
        return False
    return (
        int(config.get("schemaVersion") or 0) == EXPORT_BASELINE_CONFIG_SCHEMA_VERSION
        and normalize_posix(str(config.get("previousExportRoot") or ""))
        == normalize_posix(str(previous_export_root))
        and list(config.get("includeRelativePaths") or []) == normalized_relative_paths(include_relative_paths)
    )


def write_export_baseline_config(
    state_dir: Path,
    previous_export_root: Path,
    *,
    include_relative_paths: list[str],
) -> None:
    write_json(
        export_baseline_config_path(state_dir),
        {
            "schemaVersion": EXPORT_BASELINE_CONFIG_SCHEMA_VERSION,
            "source": "previous_export_root",
            "previousExportRoot": str(previous_export_root),
            "includeRelativePaths": normalized_relative_paths(include_relative_paths),
            "generated": int(time.time()),
            "generatedAt": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        },
        indent=2,
        compact=False,
    )


def classify_game_data_path(path: str) -> str:
    normalized = normalize_posix(path)
    lower = normalized.lower()
    parts = [part for part in lower.split("/") if part]
    if parts[:1] == ["game"]:
        if len(parts) == 3 and parts[1] == "table" and is_activity_table(parts[2].removesuffix(".json")):
            return "activities"
        if len(parts) > 2 and parts[1] == "unity":
            return f"unity_{parts[2]}"
        return f"game_{parts[1]}" if len(parts) > 1 else "game"
    if parts[:1] == ["meta"]:
        return "export_metadata"
    if lower.startswith("streamingassets/"):
        if "/vfs/" in lower:
            return "streaming_vfs"
        if "/aa/" in lower or "/bundles/" in lower:
            return "streaming_bundles"
        return "streaming_assets"
    if lower.startswith("persistent/"):
        if "/vfs/" in lower:
            return "persistent_vfs"
        return "persistent"
    if lower.startswith("managed/"):
        return "managed"
    if lower.startswith("plugins/"):
        return "plugins"
    if lower.startswith("resources/"):
        return "resources"
    if "/" not in lower:
        return "root"
    return lower.split("/", 1)[0] or "other"


def is_ignored_game_update_path(path: str) -> bool:
    lower = normalize_posix(path).lower()
    return any(lower.startswith(prefix) for prefix in IGNORED_GAME_PATH_PREFIXES) or is_ignored_export_metadata_path(lower)


def is_ignored_export_metadata_path(path: str) -> bool:
    """Exclude export metadata (meta/, layout.json); game/ is the only game data."""
    normalized = normalize_posix(path).lower().lstrip("/")
    return any(
        normalized == prefix or normalized.startswith(prefix + "/")
        for prefix in EXPORT_METADATA_RELATIVE_PATHS
    )


def normalized_entry(status: str, raw: dict[str, Any], *, domain: str = "game") -> dict[str, Any]:
    path = normalize_posix(str(raw.get("path") or ""))
    extension = str(raw.get("extension") or "")
    entry: dict[str, Any] = {
        "status": status,
        "domain": domain,
        "category": classify_game_data_path(path),
        "path": path,
        "extension": extension,
    }
    for key in (
        "old_size",
        "new_size",
        "size_delta",
        "old_line_count",
        "new_line_count",
        "line_delta",
        "old_digest",
        "new_digest",
    ):
        if raw.get(key) is not None:
            entry[key] = raw[key]
    if raw.get("text_kind"):
        entry["text_kind"] = raw["text_kind"]
    if raw.get("text_diff"):
        entry["text_diff"] = raw["text_diff"]
        if raw.get("text_diff_truncated"):
            entry["text_diff_truncated"] = True
    if raw.get("text_diff_note"):
        entry["text_diff_note"] = raw["text_diff_note"]
    return entry


def filtered_game_entries(
    samples: dict[str, Any],
    *,
    suppress_changes: bool,
    game_root: Path,
    previous_game_root: Path | None,
    domain: str = "game",
) -> tuple[list[dict[str, Any]], Counter[str]]:
    entries: list[dict[str, Any]] = []
    ignored_counts: Counter[str] = Counter()
    if suppress_changes:
        return entries, ignored_counts
    for status in ("added", "modified", "deleted"):
        for raw_entry in samples.get(status, []) or []:
            if not isinstance(raw_entry, dict):
                continue
            if is_ignored_game_update_path(str(raw_entry.get("path") or "")):
                ignored_counts[status] += 1
                continue
            entries.append(normalized_entry(status, raw_entry, domain=domain))
    return entries, ignored_counts


def asset_kind_for_suffix(suffix: str) -> str:
    lower = suffix.lower()
    if lower in AUDIO_EXTENSIONS:
        return "audio"
    if lower in VIDEO_EXTENSIONS:
        return "video"
    return ASSET_KIND_BY_EXT.get(lower, "")


def resolve_update_asset_source_roots(
    export_root: Path,
    *,
    include_audio: bool = True,
) -> list[tuple[str, Path]]:
    roots = list(resolve_asset_source_roots(export_root))
    audio_root = export_root / AUDIO_EXPORT_RELATIVE_ROOT
    if include_audio and audio_root.exists():
        roots.append((AUDIO_SOURCE_LABEL, audio_root))
    return roots


def asset_is_audio(asset: dict[str, Any]) -> bool:
    if str(asset.get("kind") or "") == "audio":
        return True
    if str(asset.get("source") or "") == AUDIO_SOURCE_LABEL:
        return True
    return str(asset.get("path") or "").startswith(f"{AUDIO_SOURCE_LABEL}/")


def hash_file(path: Path) -> str:
    digest = hashlib.blake2b(digest_size=16)
    with path.open("rb") as f:
        while True:
            chunk = f.read(ASSET_HASH_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def build_asset_snapshot(
    export_root: Path,
    prior_assets: dict[str, dict[str, Any]] | None = None,
    *,
    hash_contents: bool = False,
    preserve_missing_prior_assets: bool = False,
    include_audio: bool = True,
) -> dict[str, dict[str, Any]]:
    assets: dict[str, dict[str, Any]] = {}
    prior_assets = prior_assets or {}
    if not export_root.exists():
        return assets

    for source, source_root in resolve_update_asset_source_roots(export_root, include_audio=include_audio):
        if not source_root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(source_root):
            prune_nested_source_dirs(source, source_root, dirpath, dirnames)
            dirnames.sort()
            filenames.sort()
            base_dir = Path(dirpath)
            for filename in filenames:
                path = base_dir / filename
                suffix = path.suffix.lower()
                kind = asset_kind_for_suffix(suffix)
                if not kind:
                    continue
                rel_suffix = path.relative_to(source_root).as_posix()
                rel_path = f"{source}/{rel_suffix}" if rel_suffix else source
                if rel_path.startswith(SPRITE_ASSET_PREFIX):
                    continue
                if rel_requires_path_id_export_name(rel_path) and not path_id_export_base_stem(path.stem):
                    continue
                stat = path.stat()
                export_rel = path.relative_to(export_root).as_posix()
                old_asset = prior_assets.get(rel_path) or {}
                fingerprint_mode = ASSET_HASH_FINGERPRINT_MODE if hash_contents else ASSET_DEFAULT_FINGERPRINT_MODE
                if hash_contents:
                    old_mode = str(old_asset.get("fingerprintMode") or ASSET_HASH_FINGERPRINT_MODE)
                    digest = str(old_asset.get("digest") or "")
                    if (
                        old_mode != ASSET_HASH_FINGERPRINT_MODE
                        or not digest
                        or int(old_asset.get("size") or -1) != stat.st_size
                        or int(old_asset.get("mtime_ns") or -1) != stat.st_mtime_ns
                        or (suffix == ".fbx" and not old_asset.get("normalizedFbx"))
                    ):
                        digest = (hashlib.blake2b(normalize_fbx(path.read_bytes()), digest_size=16).hexdigest()
                                  if suffix == ".fbx" else hash_file(path))
                else:
                    digest = f"size:{stat.st_size}"
                if not digest:
                    digest = hash_file(path)
                assets[rel_path] = {
                    "kind": kind,
                    "source": source,
                    "path": rel_path,
                    "export_rel": export_rel,
                    "extension": suffix,
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "digest": digest,
                    "fingerprintMode": fingerprint_mode,
                    **({"normalizedFbx": True} if hash_contents and suffix == ".fbx" else {}),
                }
    # Packed Unity media retain the same logical paths as loose exports.
    store = open_store_if_present(export_root)
    if store is not None:
        for row in store.iter_rows("Animator"):
            suffix = PurePosixPath(row.name).suffix.lower()
            kind = asset_kind_for_suffix(suffix)
            if not kind:
                continue
            rel_path = f"Unity/Animator/{row.name}"
            if rel_path in assets:
                continue  # Loose files take precedence, as in the media resolver.
            digest = f"size:{row.size}"
            if hash_contents:
                digest = hashlib.blake2b(normalize_fbx(store.read_bytes(row.type, row.name)), digest_size=16).hexdigest()
            assets[rel_path] = {
                "kind": kind, "source": ASSET_SOURCE_UNITY, "path": rel_path,
                "export_rel": f"game/{rel_path}", "extension": suffix,
                "size": row.size, "mtime_ns": row.mtime_ns, "digest": digest,
                "fingerprintMode": ASSET_HASH_FINGERPRINT_MODE if hash_contents else ASSET_DEFAULT_FINGERPRINT_MODE,
                **({"normalizedFbx": True} if hash_contents and suffix == ".fbx" else {}),
            }
    if preserve_missing_prior_assets:
        for rel_path, old_asset in prior_assets.items():
            if rel_path in assets or not isinstance(old_asset, dict) or rel_path.startswith(SPRITE_ASSET_PREFIX):
                continue
            if not include_audio and asset_is_audio(old_asset):
                continue
            preserved = dict(old_asset)
            preserved["missing_on_disk"] = True
            assets[rel_path] = preserved
    return assets


def asset_source_roots_payload(export_root: Path, *, include_audio: bool = True) -> dict[str, str]:
    roots: dict[str, str] = {}
    for source, source_root in resolve_update_asset_source_roots(export_root, include_audio=include_audio):
        roots[source] = normalize_posix(str(source_root))
    return roots


def load_asset_state(path: Path, *, export_root: Path | None = None) -> dict[str, dict[str, Any]]:
    payload = read_json(path, default={})
    if int(payload.get("schemaVersion") or 0) != ASSET_STATE_SCHEMA_VERSION:
        return {}
    if export_root is not None:
        state_root = normalize_posix(str(payload.get("sourceRoot") or ""))
        expected_root = normalize_posix(str(export_root))
        if state_root and state_root.lower() != expected_root.lower():
            return {}
    assets = payload.get("assets")
    return assets if isinstance(assets, dict) else {}


def write_asset_state(path: Path, assets: dict[str, dict[str, Any]], *, export_root: Path) -> None:
    payload = {
        "schemaVersion": ASSET_STATE_SCHEMA_VERSION,
        "generated": int(time.time()),
        "generatedAt": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        "source": "exported_assets",
        "sourceRoot": str(export_root),
        "assets": assets,
    }
    write_json(path, payload)


def iter_existing_relative_files(root: Path) -> list[str]:
    out: list[str] = []
    if not root.exists():
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        base_dir = Path(dirpath)
        dirnames[:] = [
            dirname
            for dirname in dirnames
            if not is_ignored_game_update_path(
                (base_dir / dirname).relative_to(root).as_posix()
            )
        ]
        for filename in filenames:
            path = base_dir / filename
            if path.is_file():
                relative = path.relative_to(root).as_posix()
                if not is_ignored_game_update_path(relative):
                    out.append(relative)
    return out


def files_match_for_prune(previous_path: Path, current_path: Path) -> bool:
    try:
        previous_stat = previous_path.stat()
        current_stat = current_path.stat()
    except OSError:
        return False
    # Hard links to one file (client_update.py's archive) are equal by identity.
    if os.path.samestat(previous_stat, current_stat):
        return True
    if previous_stat.st_size != current_stat.st_size:
        return False
    try:
        with previous_path.open("rb") as previous_file, current_path.open("rb") as current_file:
            while True:
                previous_chunk = previous_file.read(ASSET_HASH_CHUNK_SIZE)
                current_chunk = current_file.read(ASSET_HASH_CHUNK_SIZE)
                if previous_chunk != current_chunk:
                    return False
                if not previous_chunk:
                    return True
    except OSError:
        return False


def is_never_pruned_relative_path(rel_path: str) -> bool:
    """Files the previous-export prune keeps regardless of their bytes.

    The Unity object store and the packed game-file store each hold a whole
    family of that export in one file (plus SQLite sidecars while open). A
    store is not a duplicate copy of one game file, byte-comparing two
    multi-gigabyte databases is not a cheap check, and deleting one would
    strip the previous export of every object or packed file it holds.

    The ``StringPool`` pages are kept for the same reason: the pool is one
    table split across pages, every pooled payload of that export resolves
    through all of them, and the reader refuses a pool with a missing page.
    Pruning the pages that happen to match the current export leaves the
    previous export unable to decode any pooled payload.
    """
    normalized = normalize_posix(rel_path).lstrip("/")
    return is_export_store_relative_path(rel_path) or normalized.lower().startswith(
        "game/json/stringpool/")


def collect_unchanged_current_relative_files(previous_root: Path, current_root: Path) -> set[str]:
    """Return previous files that current export already carries unchanged."""
    unchanged: set[str] = set()
    for rel_path in iter_existing_relative_files(previous_root):
        if is_never_pruned_relative_path(rel_path):
            continue
        previous_path = previous_root / rel_path
        current_path = current_root / rel_path
        try:
            if current_path.is_file() and files_match_for_prune(previous_path, current_path):
                unchanged.add(rel_path)
        except OSError:
            continue
    return unchanged


def assert_safe_previous_export_prune(previous_export_root: Path, current_export_root: Path) -> None:
    previous_resolved = previous_export_root.resolve()
    current_resolved = current_export_root.resolve()
    repo_root = ROOT.resolve()
    if previous_resolved == current_resolved:
        raise SystemExit(
            "--prune-previous-export-untracked refuses to delete from the current export root. "
            "Pass a distinct --previous-export-root."
        )
    if previous_resolved == repo_root:
        raise SystemExit("--prune-previous-export-untracked refuses to delete from the repository root.")
    if not previous_resolved.exists() or not previous_resolved.is_dir():
        raise SystemExit(f"Previous export root is not a directory: {previous_export_root}")
    try:
        ExportLayout(previous_resolved).require()
    except ExportLayoutError as exc:
        raise SystemExit(f"--prune-previous-export-untracked needs a complete current-layout export root: {exc}") from exc


def remove_empty_dirs(root: Path) -> int:
    removed = 0
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        path = Path(dirpath)
        if path == root:
            continue
        try:
            path.rmdir()
        except OSError:
            continue
        removed += 1
    return removed


def prune_previous_export_untracked(
    *,
    previous_export_root: Path,
    current_export_root: Path,
    dry_run: bool,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    assert_safe_previous_export_prune(previous_export_root, current_export_root)

    previous_resolved = previous_export_root.resolve()
    current_resolved = current_export_root.resolve()
    unchanged_current_paths = collect_unchanged_current_relative_files(previous_resolved, current_resolved)
    all_paths = set(iter_existing_relative_files(previous_resolved))
    delete_paths = sorted(unchanged_current_paths)

    deleted_files = 0
    bytes_deleted = 0
    actually_deleted: list[str] = []
    for rel_path in delete_paths:
        path = previous_resolved / rel_path
        try:
            resolved = path.resolve()
            resolved.relative_to(previous_resolved)
            size = resolved.stat().st_size
        except (OSError, ValueError):
            continue
        bytes_deleted += int(size)
        if not dry_run:
            resolved.unlink()
            actually_deleted.append(rel_path)
        deleted_files += 1

    empty_dirs_deleted = 0 if dry_run else remove_empty_dirs(previous_resolved)
    if not dry_run and state_dir is not None and actually_deleted:
        manifest_path = state_dir / PRUNED_EXPORT_MANIFEST_FILENAME
        prior = read_json(manifest_path, default={})
        merged = set(actually_deleted)
        if (
            isinstance(prior, dict)
            and normalize_posix(str(prior.get("previousExportRoot") or "")).lower() == normalize_posix(str(previous_resolved)).lower()
            and normalize_posix(str(prior.get("currentExportRoot") or "")).lower() == normalize_posix(str(current_resolved)).lower()
        ):
            merged.update(str(p) for p in (prior.get("deletedPaths") or []))
        write_json(
            manifest_path,
            {
                "schemaVersion": 1,
                "previousExportRoot": str(previous_resolved),
                "currentExportRoot": str(current_resolved),
                "deletedPaths": sorted(merged),
            },
        )
    return {
        "enabled": True,
        "dryRun": dry_run,
        "previousExportRoot": str(previous_export_root),
        "trackedFiles": len(all_paths),
        "unchangedCurrentFiles": len(unchanged_current_paths),
        "keptFiles": len(all_paths - unchanged_current_paths),
        "deletedFiles": deleted_files,
        "bytesDeleted": bytes_deleted,
        "emptyDirsDeleted": empty_dirs_deleted,
        "sampleLimit": PRUNE_SAMPLE_LIMIT,
        "sample": delete_paths[:PRUNE_SAMPLE_LIMIT],
    }


def asset_content_digest(asset: dict[str, Any] | None) -> str:
    if not isinstance(asset, dict):
        return ""
    if str(asset.get("fingerprintMode") or "") != ASSET_HASH_FINGERPRINT_MODE:
        return ""
    digest = str(asset.get("digest") or "")
    return "" if not digest or digest.startswith("size:") else digest

def asset_update_entry(
    status: str,
    asset: dict[str, Any],
    old_asset: dict[str, Any] | None = None,
    *,
    relocation_match: str = "",
) -> dict[str, Any]:
    rel_path = normalize_posix(str(asset.get("path") or (old_asset or {}).get("path") or ""))
    old_rel_path = normalize_posix(str((old_asset or {}).get("path") or ""))
    new_rel_path = normalize_posix(str(asset.get("path") or ""))
    old_export_rel = normalize_posix(str((old_asset or {}).get("export_rel") or ""))
    new_export_rel = normalize_posix(str(asset.get("export_rel") or ""))
    extension = str(asset.get("extension") or (old_asset or {}).get("extension") or "")
    kind = str(asset.get("kind") or (old_asset or {}).get("kind") or "asset")
    entry: dict[str, Any] = {
        "status": status,
        "domain": "asset",
        "category": f"asset_{kind}",
        "path": rel_path,
        "asset_rel": rel_path,
        "asset_kind": kind,
        "extension": extension,
    }
    if old_rel_path:
        entry["old_asset_rel"] = old_rel_path
    if new_rel_path:
        entry["new_asset_rel"] = new_rel_path
    if old_export_rel:
        entry["old_asset_export_rel"] = old_export_rel
    if new_export_rel:
        entry["new_asset_export_rel"] = new_export_rel
    old_size = None if status == "added" else (old_asset or {}).get("size")
    new_size = None if status == "deleted" else asset.get("size")
    if old_size is not None:
        entry["old_size"] = old_size
    if new_size is not None:
        entry["new_size"] = new_size
    if old_size is not None and new_size is not None:
        entry["size_delta"] = int(new_size) - int(old_size)
    old_digest = asset_content_digest(old_asset if status != "added" else None)
    new_digest = asset_content_digest(asset if status != "deleted" else None)
    if old_digest:
        entry["old_digest"] = old_digest
    if new_digest:
        entry["new_digest"] = new_digest
    if relocation_match:
        if relocation_match != "wwise_media_id":
            entry["change_kind"] = "relocated"
        entry["relocation_match"] = relocation_match
    return entry


def asset_is_modified(old_asset: dict[str, Any], new_asset: dict[str, Any]) -> bool:
    if old_asset.get("digest") == new_asset.get("digest"):
        return False
    if (
        old_asset.get("missing_on_disk")
        and old_asset.get("size") is not None
        and new_asset.get("size") is not None
        and int(old_asset.get("size") or -1) == int(new_asset.get("size") or -2)
    ):
        return False
    return True


def path_id_relocation_identity(asset: dict[str, Any]) -> str:
    rel_path = normalize_posix(str(asset.get("path") or ""))
    if not rel_path or not rel_requires_path_id_export_name(rel_path):
        return ""
    path = PurePosixPath(rel_path)
    base_stem = path_id_export_base_stem(path.stem)
    if not base_stem:
        return ""
    stable_path = str(path.with_name(f"{base_stem}{path.suffix.lower()}"))
    return "|".join((
        str(asset.get("kind") or ""),
        str(asset.get("extension") or "").lower(),
        stable_path.casefold(),
    ))


def unique_path_id_relocations(
    old_assets: dict[str, dict[str, Any]],
    new_assets: dict[str, dict[str, Any]],
    deleted_paths: set[str],
    added_paths: set[str],
) -> dict[str, tuple[str, str]]:
    old_by_identity: dict[str, list[str]] = {}
    new_by_identity: dict[str, list[str]] = {}
    for rel_path in deleted_paths:
        identity = path_id_relocation_identity(old_assets[rel_path])
        if identity:
            old_by_identity.setdefault(identity, []).append(rel_path)
    for rel_path in added_paths:
        identity = path_id_relocation_identity(new_assets[rel_path])
        if identity:
            new_by_identity.setdefault(identity, []).append(rel_path)

    matches: dict[str, tuple[str, str]] = {}
    for identity in sorted(set(old_by_identity) & set(new_by_identity)):
        old_paths = old_by_identity[identity]
        new_paths = new_by_identity[identity]
        if len(old_paths) == len(new_paths) == 1:
            matches[new_paths[0]] = (old_paths[0], "unity_path_id")
    return matches


def is_wwise_numeric_audio(asset: dict[str, Any]) -> bool:
    """True for ``Audio/<scope>/wwise/<category>/<digits>.<ext>`` Wwise media."""
    if not asset_is_audio(asset):
        return False
    parts = PurePosixPath(normalize_posix(str(asset.get("path") or ""))).parts
    return (
        len(parts) == 5
        and parts[0].casefold() == "audio"
        and parts[2].casefold() == "wwise"
        and PurePosixPath(parts[4]).stem.isdecimal()
    )


def resolve_path_id_relocations(
    old_assets: dict[str, dict[str, Any]],
    new_assets: dict[str, dict[str, Any]],
    deleted_paths: set[str],
    added_paths: set[str],
    common_modified_paths: set[str],
    *,
    previous_export_root: Path | None,
    current_export_root: Path | None,
) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    """Resolve ``_p<PathID>`` relocations into ``(modified_relocations, ignored_unchanged)``.

    Multi-instance prefabs/HLODs sharing one base stem and same-stem instances
    whose ``_p<PathID>`` values swapped or shifted are disambiguated by exact
    file hash (or normalized FBX content hash), while ambiguous duplicate
    contents fail closed.
    """
    if previous_export_root is None or current_export_root is None:
        return unique_path_id_relocations(old_assets, new_assets, deleted_paths, added_paths), {}

    active_common = {
        rel_path
        for rel_path in common_modified_paths
        if not old_assets[rel_path].get("missing_on_disk")
    }
    old_by_identity: dict[str, list[str]] = {}
    new_by_identity: dict[str, list[str]] = {}
    for rel_path in deleted_paths | active_common:
        identity = path_id_relocation_identity(old_assets[rel_path])
        if identity:
            old_by_identity.setdefault(identity, []).append(rel_path)
    for rel_path in added_paths | active_common:
        identity = path_id_relocation_identity(new_assets[rel_path])
        if identity:
            new_by_identity.setdefault(identity, []).append(rel_path)

    digest_cache: dict[tuple[str, str], str] = {}

    def relocation_digest(side: str, rel_path: str) -> str:
        cache_key = (side, rel_path)
        if cache_key in digest_cache:
            return digest_cache[cache_key]
        asset = old_assets[rel_path] if side == "old" else new_assets[rel_path]
        root = previous_export_root if side == "old" else current_export_root
        digest = ""
        if not asset.get("missing_on_disk"):
            if str(asset.get("extension") or "").lower() == ".fbx":
                content = model_content(root, asset)
                if content is not None:
                    digest = hashlib.blake2b(content, digest_size=16).hexdigest()
            else:
                path = asset_file_path(root, asset)
                if path is not None:
                    try:
                        digest = hash_file(path)
                    except OSError:
                        digest = ""
        digest_cache[cache_key] = digest
        return digest

    relocated_modified: dict[str, tuple[str, str]] = {}
    ignored_path_only: dict[str, tuple[str, str]] = {}
    semantic_cache: dict[tuple[str, str], str] = {}

    def semantic_digest(side: str, rel_path: str) -> str:
        cache_key = (side, rel_path)
        if cache_key in semantic_cache:
            return semantic_cache[cache_key]
        asset = old_assets[rel_path] if side == "old" else new_assets[rel_path]
        root = previous_export_root if side == "old" else current_export_root
        digest = ""
        if not asset.get("missing_on_disk"):
            ext = str(asset.get("extension") or "").lower()
            path = asset_file_path(root, asset)
            raw = None if path is not None else asset_store_bytes(root, asset)
            try:
                digest = asset_semantic_digest(ext, path=path, raw_bytes=raw)
            except OSError:
                digest = ""
        semantic_cache[cache_key] = digest
        return digest

    for identity in sorted(set(old_by_identity) & set(new_by_identity)):
        o_paths = sorted(old_by_identity[identity])
        n_paths = sorted(new_by_identity[identity])
        if len(o_paths) == len(n_paths) == 1:
            old_path, new_path = o_paths[0], n_paths[0]
            if old_path == new_path:
                continue
            if assets_have_equivalent_content(
                previous_export_root,
                old_assets[old_path],
                current_export_root,
                new_assets[new_path],
            ):
                ignored_path_only[new_path] = (old_path, "unity_path_id")
            else:
                relocated_modified[new_path] = (old_path, "unity_path_id")
            continue

        common_sizes = (
            {old_assets[p].get("size") for p in o_paths}
            & {new_assets[p].get("size") for p in n_paths}
        )
        common_sizes.discard(None)
        o_candidates = [p for p in o_paths if old_assets[p].get("size") in common_sizes]
        n_candidates = [p for p in n_paths if new_assets[p].get("size") in common_sizes]

        paired_o: set[str] = set()
        paired_n: set[str] = set()
        bucket_old_to_new: dict[str, str] = {}
        if o_candidates and n_candidates:
            o_by_digest: dict[str, list[str]] = {}
            n_by_digest: dict[str, list[str]] = {}
            for rel_path in o_candidates:
                digest = relocation_digest("old", rel_path)
                if digest:
                    o_by_digest.setdefault(digest, []).append(rel_path)
            for rel_path in n_candidates:
                digest = relocation_digest("new", rel_path)
                if digest:
                    n_by_digest.setdefault(digest, []).append(rel_path)
            for digest in sorted(set(o_by_digest) & set(n_by_digest)):
                for same_path in sorted(set(o_by_digest[digest]) & set(n_by_digest[digest])):
                    ignored_path_only[same_path] = (same_path, "unity_path_id")
                    paired_o.add(same_path)
                    paired_n.add(same_path)
                    bucket_old_to_new[same_path] = same_path
                rem_o = [p for p in o_by_digest[digest] if p not in paired_o]
                rem_n = [p for p in n_by_digest[digest] if p not in paired_n]
                if len(rem_o) == len(rem_n) == 1:
                    ignored_path_only[rem_n[0]] = (rem_o[0], "unity_path_id")
                    paired_o.add(rem_o[0])
                    paired_n.add(rem_n[0])
                    bucket_old_to_new[rem_o[0]] = rem_n[0]

        # Container framing or unpacker comments can change size/bytes without
        # changing decoded asset content; disambiguate remaining cross-path items.
        unpaired_o = [p for p in o_paths if p not in paired_o]
        unpaired_n = [p for p in n_paths if p not in paired_n]
        if unpaired_o and unpaired_n and not (len(unpaired_o) == len(unpaired_n) == 1 and unpaired_o[0] == unpaired_n[0]):
            if len(unpaired_o) * len(unpaired_n) <= 32:
                o_matches: dict[str, list[str]] = {}
                n_matches: dict[str, list[str]] = {}
                for op in unpaired_o:
                    for np in unpaired_n:
                        if op == np:
                            continue
                        if assets_have_equivalent_content(
                            previous_export_root,
                            old_assets[op],
                            current_export_root,
                            new_assets[np],
                        ):
                            o_matches.setdefault(op, []).append(np)
                            n_matches.setdefault(np, []).append(op)
                for op, nps in sorted(o_matches.items()):
                    if len(nps) == 1 and len(n_matches.get(nps[0], ())) == 1:
                        np = nps[0]
                        ignored_path_only[np] = (op, "unity_path_id")
                        paired_o.add(op)
                        paired_n.add(np)
                        bucket_old_to_new[op] = np
            else:
                o_by_sem: dict[str, list[str]] = {}
                n_by_sem: dict[str, list[str]] = {}
                for rel_path in unpaired_o:
                    sem = semantic_digest("old", rel_path)
                    if sem:
                        o_by_sem.setdefault(sem, []).append(rel_path)
                for rel_path in unpaired_n:
                    sem = semantic_digest("new", rel_path)
                    if sem:
                        n_by_sem.setdefault(sem, []).append(rel_path)
                for sem in sorted(set(o_by_sem) & set(n_by_sem)):
                    for same_path in sorted(set(o_by_sem[sem]) & set(n_by_sem[sem])):
                        ignored_path_only[same_path] = (same_path, "unity_path_id")
                        paired_o.add(same_path)
                        paired_n.add(same_path)
                        bucket_old_to_new[same_path] = same_path
                    rem_o = [p for p in o_by_sem[sem] if p not in paired_o]
                    rem_n = [p for p in n_by_sem[sem] if p not in paired_n]
                    if len(rem_o) == len(rem_n) == 1:
                        ignored_path_only[rem_n[0]] = (rem_o[0], "unity_path_id")
                        paired_o.add(rem_o[0])
                        paired_n.add(rem_n[0])
                        bucket_old_to_new[rem_o[0]] = rem_n[0]

        rem_o_set = {p for p in o_paths if p not in paired_o}
        rem_n_set = {p for p in n_paths if p not in paired_n}
        in_place_common = rem_o_set & rem_n_set
        for head in sorted(active_common & (rem_n_set - in_place_common)):
            cursor = head
            while cursor in bucket_old_to_new:
                cursor = bucket_old_to_new[cursor]
            if cursor != head and cursor in active_common and cursor in (rem_o_set - in_place_common):
                relocated_modified[head] = (cursor, "unity_path_id")
                paired_o.add(cursor)
                paired_n.add(head)

        rem_o_only = sorted({p for p in o_paths if p not in paired_o} - in_place_common)
        rem_n_only = sorted({p for p in n_paths if p not in paired_n} - in_place_common)
        if len(rem_o_only) == len(rem_n_only) == 1:
            relocated_modified[rem_n_only[0]] = (rem_o_only[0], "unity_path_id")

    return relocated_modified, ignored_path_only


def asset_file_path(export_root: Path, asset: dict[str, Any]) -> Path | None:
    export_rel = normalize_posix(str(asset.get("export_rel") or ""))
    if not export_rel:
        return None
    root = export_root.resolve()
    path = (root / export_rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path if path.is_file() else None


def asset_store_bytes(export_root: Path, asset: dict[str, Any]) -> bytes | None:
    """Read a packed Unity asset row when no loose file exists on disk."""
    parts = PurePosixPath(str(asset.get("export_rel") or "")).parts
    if len(parts) == 4 and parts[:2] == ("game", "Unity"):
        store = open_store_if_present(export_root)
        if store is not None and store.exists(parts[2], parts[3]):
            return store.read_bytes(parts[2], parts[3])
    return None


def model_content(export_root: Path, asset: dict[str, Any]) -> bytes | None:
    """Read a model through its logical identity, across store migrations."""
    path = asset_file_path(export_root, asset)
    raw = path.read_bytes() if path is not None else asset_store_bytes(export_root, asset)
    if raw is None:
        return None
    ext = str(asset.get("extension") or "").lower()
    if ext == ".obj":
        return normalize_obj_bytes(raw)
    return normalize_fbx(raw)


def assets_have_equivalent_content(
    old_root: Path,
    old_asset: dict[str, Any],
    new_root: Path,
    new_asset: dict[str, Any],
) -> bool:
    """True when two exported assets match byte-for-byte or in decoded game content."""
    if old_asset.get("missing_on_disk") or new_asset.get("missing_on_disk"):
        return False
    ext = str(new_asset.get("extension") or old_asset.get("extension") or "").lower()
    if (
        ext == ".fbx"
        and old_asset.get("size") is not None
        and new_asset.get("size") is not None
        and int(old_asset["size"]) != int(new_asset["size"])
    ):
        return False
    old_file = asset_file_path(old_root, old_asset)
    new_file = asset_file_path(new_root, new_asset)
    if old_file is not None and new_file is not None and files_match_for_prune(old_file, new_file):
        return True
    old_bytes = None if old_file is not None else asset_store_bytes(old_root, old_asset)
    new_bytes = None if new_file is not None else asset_store_bytes(new_root, new_asset)
    if (old_file is None and old_bytes is None) or (new_file is None and new_bytes is None):
        return False
    if old_bytes is not None or new_bytes is not None:
        b1 = old_bytes if old_bytes is not None else old_file.read_bytes()
        b2 = new_bytes if new_bytes is not None else new_file.read_bytes()
        if b1 == b2:
            return True
        return asset_contents_equivalent(ext, old_bytes=b1, new_bytes=b2)
    return asset_contents_equivalent(ext, old_path=old_file, new_path=new_file)


def add_unambiguous_audio_identity_matches(
    matches: dict[str, tuple[str, str]],
    old_by_identity: dict[Any, list[str]],
    new_by_identity: dict[Any, list[str]],
    *,
    name_method: str,
    parent_method: str,
    unique_method: str,
) -> None:
    """Pair identity buckets without guessing among duplicate audio files."""
    for identity in sorted(set(old_by_identity) & set(new_by_identity), key=str):
        old_paths = old_by_identity[identity]
        new_paths = new_by_identity[identity]
        old_by_scope_name: dict[tuple[str, str], list[str]] = {}
        new_by_scope_name: dict[tuple[str, str], list[str]] = {}
        for rel_path in old_paths:
            parts = PurePosixPath(rel_path).parts
            if len(parts) >= 2 and parts[0].casefold() == "audio":
                old_by_scope_name.setdefault((parts[1].casefold(), PurePosixPath(rel_path).name.casefold()), []).append(rel_path)
        for rel_path in new_paths:
            parts = PurePosixPath(rel_path).parts
            if len(parts) >= 2 and parts[0].casefold() == "audio":
                new_by_scope_name.setdefault((parts[1].casefold(), PurePosixPath(rel_path).name.casefold()), []).append(rel_path)
        paired_old: set[str] = set()
        paired_new: set[str] = set()
        for scope_name in sorted(set(old_by_scope_name) & set(new_by_scope_name)):
            if len(old_by_scope_name[scope_name]) == len(new_by_scope_name[scope_name]) == 1:
                old_path = old_by_scope_name[scope_name][0]
                new_path = new_by_scope_name[scope_name][0]
                matches[new_path] = (old_path, name_method)
                paired_old.add(old_path)
                paired_new.add(new_path)

        old_by_name: dict[str, list[str]] = {}
        new_by_name: dict[str, list[str]] = {}
        for rel_path in old_paths:
            if rel_path not in paired_old:
                old_by_name.setdefault(PurePosixPath(rel_path).name.casefold(), []).append(rel_path)
        for rel_path in new_paths:
            if rel_path not in paired_new:
                new_by_name.setdefault(PurePosixPath(rel_path).name.casefold(), []).append(rel_path)
        for name in sorted(set(old_by_name) & set(new_by_name)):
            if len(old_by_name[name]) == len(new_by_name[name]) == 1:
                old_path = old_by_name[name][0]
                new_path = new_by_name[name][0]
                matches[new_path] = (old_path, name_method)
                paired_old.add(old_path)
                paired_new.add(new_path)

        # Numeric Wwise media ids can change while the same decoded file is
        # exported into parallel category/unknown folders. The unchanged
        # parent folder resolves those duplicate-content buckets without
        # crossing categories or pairing multiple candidates in one folder.
        remaining_old = [path for path in old_paths if path not in paired_old]
        remaining_new = [path for path in new_paths if path not in paired_new]
        old_by_parent: dict[str, list[str]] = {}
        new_by_parent: dict[str, list[str]] = {}
        for rel_path in remaining_old:
            old_by_parent.setdefault(str(PurePosixPath(rel_path).parent).casefold(), []).append(rel_path)
        for rel_path in remaining_new:
            new_by_parent.setdefault(str(PurePosixPath(rel_path).parent).casefold(), []).append(rel_path)
        for parent in sorted(set(old_by_parent) & set(new_by_parent)):
            if len(old_by_parent[parent]) == len(new_by_parent[parent]) == 1:
                old_path = old_by_parent[parent][0]
                new_path = new_by_parent[parent][0]
                matches[new_path] = (old_path, parent_method)
                paired_old.add(old_path)
                paired_new.add(new_path)

        remaining_old = [path for path in old_paths if path not in paired_old]
        remaining_new = [path for path in new_paths if path not in paired_new]
        if len(remaining_old) == len(remaining_new) == 1:
            matches[remaining_new[0]] = (remaining_old[0], unique_method)


def exact_audio_relocations(
    old_assets: dict[str, dict[str, Any]],
    new_assets: dict[str, dict[str, Any]],
    deleted_paths: set[str],
    added_paths: set[str],
    *,
    previous_export_root: Path,
    current_export_root: Path,
) -> dict[str, tuple[str, str]]:
    old_by_shape: dict[tuple[str, int], list[str]] = {}
    new_by_shape: dict[tuple[str, int], list[str]] = {}
    for rel_path in deleted_paths:
        asset = old_assets[rel_path]
        if not asset_is_audio(asset) or asset.get("size") is None:
            continue
        key = (str(asset.get("extension") or "").lower(), int(asset["size"]))
        old_by_shape.setdefault(key, []).append(rel_path)
    for rel_path in added_paths:
        asset = new_assets[rel_path]
        if not asset_is_audio(asset) or asset.get("size") is None:
            continue
        key = (str(asset.get("extension") or "").lower(), int(asset["size"]))
        new_by_shape.setdefault(key, []).append(rel_path)

    digest_cache: dict[tuple[str, str], str] = {}

    def relocation_digest(side: str, rel_path: str) -> str:
        cache_key = (side, rel_path)
        if cache_key in digest_cache:
            return digest_cache[cache_key]
        asset = old_assets[rel_path] if side == "old" else new_assets[rel_path]
        root = previous_export_root if side == "old" else current_export_root
        path = asset_file_path(root, asset)
        try:
            digest = hash_file(path) if path is not None else ""
        except OSError:
            digest = ""
        digest_cache[cache_key] = digest
        return digest

    matches: dict[str, tuple[str, str]] = {}
    for shape in sorted(set(old_by_shape) & set(new_by_shape)):
        old_by_digest: dict[str, list[str]] = {}
        new_by_digest: dict[str, list[str]] = {}
        for rel_path in old_by_shape[shape]:
            digest = relocation_digest("old", rel_path)
            if digest:
                old_by_digest.setdefault(digest, []).append(rel_path)
        for rel_path in new_by_shape[shape]:
            digest = relocation_digest("new", rel_path)
            if digest:
                new_by_digest.setdefault(digest, []).append(rel_path)
        for digest in sorted(set(old_by_digest) & set(new_by_digest)):
            add_unambiguous_audio_identity_matches(
                matches,
                {digest: old_by_digest[digest]},
                {digest: new_by_digest[digest]},
                name_method="exact_content_and_name",
                parent_method="exact_content_and_parent",
                unique_method="unique_exact_content",
            )

    # Container metadata and encoder settings can change while the lossless
    # decoded signal stays identical. FLAC's STREAMINFO MD5 is defined over the
    # decoded PCM, so it is a stronger relocation identity than duration or a
    # fuzzy waveform comparison and does not require an external decoder.
    paired_new = set(matches)
    paired_old = {old_path for old_path, _method in matches.values()}
    old_by_pcm: dict[tuple[Any, ...], list[str]] = {}
    new_by_pcm: dict[tuple[Any, ...], list[str]] = {}
    old_by_wav: dict[tuple[Any, ...], list[str]] = {}
    new_by_wav: dict[tuple[Any, ...], list[str]] = {}
    for side, paths, assets, root, flac_grouped, wav_grouped in (
        ("old", deleted_paths - paired_old, old_assets, previous_export_root, old_by_pcm, old_by_wav),
        ("new", added_paths - paired_new, new_assets, current_export_root, new_by_pcm, new_by_wav),
    ):
        for rel_path in paths:
            asset = assets[rel_path]
            ext = str(asset.get("extension") or "").lower()
            path = asset_file_path(root, asset)
            if path is None:
                continue
            if ext == ".flac":
                identity = flac_pcm_identity(path)
                if identity is not None:
                    flac_grouped.setdefault(identity, []).append(rel_path)
            elif ext == ".wav":
                wav_ident = wav_pcm_identity(path)
                if wav_ident is not None:
                    wav_grouped.setdefault(wav_ident, []).append(rel_path)
    add_unambiguous_audio_identity_matches(
        matches,
        old_by_pcm,
        new_by_pcm,
        name_method="flac_pcm_and_name",
        parent_method="flac_pcm_and_parent",
        unique_method="unique_flac_pcm",
    )
    add_unambiguous_audio_identity_matches(
        matches,
        old_by_wav,
        new_by_wav,
        name_method="wav_pcm_and_name",
        parent_method="wav_pcm_and_parent",
        unique_method="unique_wav_pcm",
    )
    return matches


def audio_dialog_paths_by_external_id(export_root: Path) -> dict[tuple[str, int], list[str]]:
    table_path = ExportLayout(export_root).table_dir / "AudioDialog.json"
    payload = read_json(table_path, {})
    if not isinstance(payload, dict):
        return {}
    paths_by_id: dict[tuple[str, int], list[str]] = {}
    for row in payload.values():
        if not isinstance(row, dict):
            continue
        dialog_path = normalize_posix(str(row.get("path") or "")).strip()
        if not dialog_path:
            continue
        for language, dumper_language in AUDIO_DUMPER_LANGUAGE_BY_CODE.items():
            external_id = audio_dialog_external_media_id(dialog_path, dumper_language)
            paths_by_id.setdefault((language, external_id), []).append(dialog_path)
    return paths_by_id


def numeric_unknown_audio_identity(asset: dict[str, Any]) -> tuple[str, int] | None:
    rel_path = PurePosixPath(normalize_posix(str(asset.get("path") or "")))
    parts = rel_path.parts
    if (
        len(parts) != 5
        or parts[0].casefold() != "audio"
        or parts[2].casefold() != "wwise"
        or parts[3].casefold() != "unknown"
        or not rel_path.stem.isdigit()
    ):
        return None
    media_id = int(rel_path.stem)
    if media_id <= 0xFFFFFFFF:
        return None
    language = parts[1].upper()
    if language not in AUDIO_DUMPER_LANGUAGE_BY_CODE:
        return None
    return language, media_id


def authored_voice_candidates(
    assets: dict[str, dict[str, Any]],
) -> dict[tuple[str, str, str], list[str]]:
    candidates: dict[tuple[str, str, str], list[str]] = {}
    for rel_path, asset in assets.items():
        if not asset_is_audio(asset):
            continue
        parts = PurePosixPath(rel_path).parts
        if len(parts) < 4 or parts[0].casefold() != "audio" or parts[2].casefold() != "voice":
            continue
        key = (
            parts[1].upper(),
            PurePosixPath(rel_path).stem.casefold(),
            str(asset.get("extension") or "").lower(),
        )
        candidates.setdefault(key, []).append(rel_path)
    return candidates


def redundant_audio_dialog_copies(
    old_assets: dict[str, dict[str, Any]],
    new_assets: dict[str, dict[str, Any]],
    deleted_paths: set[str],
    added_paths: set[str],
    *,
    previous_export_root: Path,
    current_export_root: Path,
) -> tuple[set[str], set[str]]:
    """Find obsolete numeric copies when the authored voice file survives.

    A numeric ``wwise/unknown`` AKPK external-source id is joined to a current
    AudioDialog path only by its exact 64-bit FNV-1 path hash
    (``audio_dialog_external_media_id``). The authored basename must resolve
    to one canonical voice asset present in both exports, and the
    numeric/canonical files must be byte-identical. This records duplicate
    cleanup, not a deleted Story line; a repeated basename, missing peer, hash
    ambiguity or byte mismatch keeps the original add/delete entry.
    """

    dialog_paths = audio_dialog_paths_by_external_id(current_export_root)
    old_voice = authored_voice_candidates(old_assets)
    new_voice = authored_voice_candidates(new_assets)

    def exact_match(
        source_root: Path,
        source_asset: dict[str, Any],
        target_root: Path,
        target_asset: dict[str, Any],
    ) -> bool:
        return assets_have_equivalent_content(
            source_root,
            source_asset,
            target_root,
            target_asset,
        )

    ignored_deleted: set[str] = set()
    for rel_path in deleted_paths:
        asset = old_assets[rel_path]
        identity = numeric_unknown_audio_identity(asset)
        if identity is None:
            continue
        dialog_candidates = dialog_paths.get(identity, [])
        if len(dialog_candidates) != 1:
            continue
        key = (
            identity[0],
            PurePosixPath(dialog_candidates[0]).stem.casefold(),
            str(asset.get("extension") or "").lower(),
        )
        canonical_paths = new_voice.get(key, [])
        if len(canonical_paths) != 1 or canonical_paths[0] not in old_assets:
            continue
        canonical_path = canonical_paths[0]
        if exact_match(previous_export_root, asset, current_export_root, new_assets[canonical_path]):
            ignored_deleted.add(rel_path)

    ignored_added: set[str] = set()
    for rel_path in added_paths:
        asset = new_assets[rel_path]
        identity = numeric_unknown_audio_identity(asset)
        if identity is None:
            continue
        dialog_candidates = dialog_paths.get(identity, [])
        if len(dialog_candidates) != 1:
            continue
        key = (
            identity[0],
            PurePosixPath(dialog_candidates[0]).stem.casefold(),
            str(asset.get("extension") or "").lower(),
        )
        canonical_paths = old_voice.get(key, [])
        if len(canonical_paths) != 1 or canonical_paths[0] not in new_assets:
            continue
        canonical_path = canonical_paths[0]
        if exact_match(current_export_root, asset, previous_export_root, old_assets[canonical_path]):
            ignored_added.add(rel_path)
    return ignored_deleted, ignored_added


def pruned_and_dialog_audio_relocations(
    old_assets: dict[str, dict[str, Any]],
    new_assets: dict[str, dict[str, Any]],
    deleted_paths: set[str],
    added_paths: set[str],
    *,
    previous_export_root: Path,
    current_export_root: Path,
) -> dict[str, tuple[str, str]]:
    """Recognize unchanged audio relocations when the prior archive was pruned or cross-language External Source voice moved."""
    matches: dict[str, tuple[str, str]] = {}
    paired_old: set[str] = set()
    paired_new: set[str] = set()

    # 1. Pruned Wwise category relocations: ``Audio/<scope>/wwise/<old_cat>/<id>.<ext>``
    #    where ``missing_on_disk`` is True (deleted during unchanged-file archive pruning)
    #    and a unique new ``Audio/<scope>/wwise/<new_cat>/<id>.<ext>`` has equal byte size.
    pruned_old_by_wwise_key: dict[tuple[str, str, int], list[str]] = {}
    new_by_wwise_key: dict[tuple[str, str, int], list[str]] = {}
    for rel_path in deleted_paths:
        old_asset = old_assets[rel_path]
        if not old_asset.get("missing_on_disk") or not is_wwise_numeric_audio(old_asset) or old_asset.get("size") is None:
            continue
        parts = PurePosixPath(normalize_posix(rel_path)).parts
        pruned_old_by_wwise_key.setdefault(
            (parts[1].casefold(), parts[4].casefold(), int(old_asset["size"])),
            [],
        ).append(rel_path)
    for rel_path in added_paths:
        new_asset = new_assets[rel_path]
        if not is_wwise_numeric_audio(new_asset) or new_asset.get("size") is None:
            continue
        parts = PurePosixPath(normalize_posix(rel_path)).parts
        new_by_wwise_key.setdefault(
            (parts[1].casefold(), parts[4].casefold(), int(new_asset["size"])),
            [],
        ).append(rel_path)
    for key in sorted(set(pruned_old_by_wwise_key) & set(new_by_wwise_key)):
        o_list = pruned_old_by_wwise_key[key]
        n_list = new_by_wwise_key[key]
        if len(o_list) == len(n_list) == 1 and o_list[0] != n_list[0]:
            matches[n_list[0]] = (o_list[0], "pruned_wwise_category")
            paired_old.add(o_list[0])
            paired_new.add(n_list[0])

    # 2. Exact 64-bit FNV-1 AudioDialog External Source relocations (including shared
    #    cross-language hotfix voice ``Audio/shared/wwise/unknown/<uint64>.<ext>`` ->
    #    ``Audio/shared/voice/<lang>/.../<stem>.<ext>``).
    dialog_by_ext_id: dict[int, list[tuple[str, str]]] = {}
    for (lang_code, ext_id), dialog_paths in audio_dialog_paths_by_external_id(current_export_root).items():
        for dialog_path in dialog_paths:
            dialog_by_ext_id.setdefault(ext_id, []).append((lang_code, dialog_path))

    new_voice_by_key: dict[tuple[str, str, str, str], list[str]] = {}
    for rel_path in added_paths - paired_new:
        new_asset = new_assets[rel_path]
        if not asset_is_audio(new_asset):
            continue
        parts = PurePosixPath(normalize_posix(rel_path)).parts
        if len(parts) < 4 or parts[0].casefold() != "audio" or parts[2].casefold() != "voice":
            continue
        scope = parts[1].casefold()
        lang_tag = parts[3].upper() if scope == "shared" and len(parts) >= 5 else parts[1].upper()
        stem = PurePosixPath(parts[-1]).stem.casefold()
        ext = str(new_asset.get("extension") or "").lower()
        new_voice_by_key.setdefault((scope, lang_tag, stem, ext), []).append(rel_path)

    for old_path in sorted(deleted_paths - paired_old):
        old_asset = old_assets[old_path]
        if not asset_is_audio(old_asset):
            continue
        parts = PurePosixPath(normalize_posix(old_path)).parts
        stem_str = PurePosixPath(old_path).stem
        if (
            len(parts) != 5
            or parts[0].casefold() != "audio"
            or parts[2].casefold() != "wwise"
            or parts[3].casefold() != "unknown"
            or not stem_str.isdigit()
        ):
            continue
        ext_id = int(stem_str)
        if ext_id <= 0xFFFFFFFF:
            continue
        scope = parts[1].casefold()
        candidates = [
            (lang_code, dpath)
            for lang_code, dpath in dialog_by_ext_id.get(ext_id, ())
            if scope == "shared" or lang_code == scope.upper()
        ]
        unique_targets = {(lang_code, PurePosixPath(dpath).stem.casefold()) for lang_code, dpath in candidates}
        if len(unique_targets) != 1:
            continue
        target_lang, target_stem = next(iter(unique_targets))
        ext = str(old_asset.get("extension") or "").lower()
        new_candidates = [
            np for np in new_voice_by_key.get((scope, target_lang, target_stem, ext), ())
            if np not in paired_new
        ]
        if len(new_candidates) != 1:
            continue
        new_path = new_candidates[0]
        new_asset = new_assets[new_path]
        equivalent = (
            old_asset.get("size") is not None
            and new_asset.get("size") is not None
            and int(old_asset["size"]) == int(new_asset["size"])
            if old_asset.get("missing_on_disk")
            else assets_have_equivalent_content(
                previous_export_root, old_asset, current_export_root, new_asset
            )
        )
        if equivalent:
            method = "pruned_audio_dialog_path" if old_asset.get("missing_on_disk") else "audio_dialog_external_id"
            matches[new_path] = (old_path, method)
            paired_old.add(old_path)
            paired_new.add(new_path)

    return matches


def modified_wwise_media_relocations(
    old_assets: dict[str, dict[str, Any]],
    new_assets: dict[str, dict[str, Any]],
    unmatched_deleted_paths: set[str],
    unmatched_added_paths: set[str],
) -> dict[str, tuple[str, str]]:
    """Pair modified numeric Wwise files whose category folder also changed."""
    old_by_id: dict[tuple[str, str], list[str]] = {}
    new_by_id: dict[tuple[str, str], list[str]] = {}
    for rel_path in unmatched_deleted_paths:
        old_asset = old_assets[rel_path]
        if old_asset.get("missing_on_disk") or not is_wwise_numeric_audio(old_asset):
            continue
        parts = PurePosixPath(normalize_posix(rel_path)).parts
        old_by_id.setdefault((parts[1].casefold(), parts[4].casefold()), []).append(rel_path)
    for rel_path in unmatched_added_paths:
        new_asset = new_assets[rel_path]
        if not is_wwise_numeric_audio(new_asset):
            continue
        parts = PurePosixPath(normalize_posix(rel_path)).parts
        new_by_id.setdefault((parts[1].casefold(), parts[4].casefold()), []).append(rel_path)

    matches: dict[str, tuple[str, str]] = {}
    for key in sorted(set(old_by_id) & set(new_by_id)):
        o_list = old_by_id[key]
        n_list = new_by_id[key]
        if len(o_list) == len(n_list) == 1 and o_list[0] != n_list[0]:
            matches[n_list[0]] = (o_list[0], "wwise_media_id")
    return matches


def build_asset_diff(
    old_assets: dict[str, dict[str, Any]],
    new_assets: dict[str, dict[str, Any]],
    *,
    sample_limit: int,
    previous_export_root: Path | None = None,
    current_export_root: Path | None = None,
) -> dict[str, Any]:
    added: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    deleted: list[dict[str, Any]] = []

    old_paths = set(old_assets)
    new_paths = set(new_assets)
    added_paths = new_paths - old_paths
    deleted_paths = old_paths - new_paths
    ignored_deleted_paths: set[str] = set()
    ignored_added_paths: set[str] = set()
    classified_audio_copies = 0
    if previous_export_root is not None and current_export_root is not None:
        ignored_deleted_paths, ignored_added_paths = redundant_audio_dialog_copies(
            old_assets,
            new_assets,
            deleted_paths,
            added_paths,
            previous_export_root=previous_export_root,
            current_export_root=current_export_root,
        )
        # Wwise classification can replace an unknown copy with the same media
        # ID under a classified category, even when that copy already existed
        # before. Require the same numeric ID and exact lossless PCM identity.
        classified_by_name: dict[str, list[str]] = {}
        for target in sorted(new_assets):
            parts = PurePosixPath(target).parts
            if (len(parts) == 5 and parts[0] == AUDIO_SOURCE_LABEL
                    and parts[2] == "wwise" and parts[3] != "unknown"
                    and PurePosixPath(parts[4]).stem.isdecimal()
                    and PurePosixPath(parts[4]).suffix.lower() == ".flac"):
                classified_by_name.setdefault(parts[4], []).append(target)
        for old_path in sorted(deleted_paths - ignored_deleted_paths):
            parts = PurePosixPath(old_path).parts
            if (len(parts) != 5 or parts[0] != AUDIO_SOURCE_LABEL
                    or parts[2:4] != ("wwise", "unknown")
                    or not PurePosixPath(parts[4]).stem.isdecimal()
                    or PurePosixPath(parts[4]).suffix.lower() != ".flac"):
                continue
            old_file = asset_file_path(previous_export_root, old_assets[old_path])
            old_pcm = flac_pcm_identity(old_file) if old_file is not None else None
            matches = []
            for target in classified_by_name.get(parts[4], []):
                new_file = asset_file_path(current_export_root, new_assets[target])
                new_pcm = flac_pcm_identity(new_file) if new_file is not None else None
                if old_pcm is not None and old_pcm == new_pcm:
                    matches.append(target)
            if matches:
                classified_audio_copies += 1
                ignored_deleted_paths.add(old_path)
                ignored_added_paths.update(target for target in matches if target in added_paths)
    effective_added_paths = added_paths - ignored_added_paths
    effective_deleted_paths = deleted_paths - ignored_deleted_paths
    common_modified_paths = {
        rel_path
        for rel_path in (old_paths & new_paths)
        if asset_is_modified(old_assets[rel_path], new_assets[rel_path])
        and not (
            previous_export_root is not None
            and current_export_root is not None
            and assets_have_equivalent_content(
                previous_export_root,
                old_assets[rel_path],
                current_export_root,
                new_assets[rel_path],
            )
        )
    }
    relocation_matches, ignored_path_only_relocations = resolve_path_id_relocations(
        old_assets,
        new_assets,
        effective_deleted_paths,
        effective_added_paths,
        common_modified_paths,
        previous_export_root=previous_export_root,
        current_export_root=current_export_root,
    )
    if previous_export_root is not None and current_export_root is not None:
        path_id_added = set(relocation_matches) | set(ignored_path_only_relocations)
        path_id_deleted = (
            {old_path for old_path, _method in relocation_matches.values()}
            | {old_path for old_path, _method in ignored_path_only_relocations.values()}
        )
        ignored_path_only_relocations.update(pruned_and_dialog_audio_relocations(
            old_assets,
            new_assets,
            effective_deleted_paths - path_id_deleted,
            effective_added_paths - path_id_added,
            previous_export_root=previous_export_root,
            current_export_root=current_export_root,
        ))
        after_pruned_added = set(relocation_matches) | set(ignored_path_only_relocations)
        after_pruned_deleted = (
            {old_path for old_path, _method in relocation_matches.values()}
            | {old_path for old_path, _method in ignored_path_only_relocations.values()}
        )
        common_modified_audio_paths = {
            rel_path
            for rel_path in common_modified_paths
            if rel_path not in after_pruned_added
            and rel_path not in after_pruned_deleted
            and not old_assets[rel_path].get("missing_on_disk")
            and is_wwise_numeric_audio(new_assets[rel_path])
        }
        ignored_path_only_relocations.update(exact_audio_relocations(
            old_assets,
            new_assets,
            (effective_deleted_paths - after_pruned_deleted) | common_modified_audio_paths,
            (effective_added_paths - after_pruned_added) | common_modified_audio_paths,
            previous_export_root=previous_export_root,
            current_export_root=current_export_root,
        ))
        after_exact_added = set(relocation_matches) | set(ignored_path_only_relocations)
        after_exact_deleted = (
            {old_path for old_path, _method in relocation_matches.values()}
            | {old_path for old_path, _method in ignored_path_only_relocations.values()}
        )
        relocation_matches.update(modified_wwise_media_relocations(
            old_assets,
            new_assets,
            (effective_deleted_paths - after_exact_deleted) | (
                (common_modified_audio_paths & after_exact_added) - after_exact_deleted
            ),
            (effective_added_paths - after_exact_added) | (
                (common_modified_audio_paths & after_exact_deleted) - after_exact_added
            ),
        ))
    ignored_relocation_added_paths = set(ignored_path_only_relocations)
    ignored_relocation_deleted_paths = {
        old_path for old_path, _method in ignored_path_only_relocations.values()
    }
    relocated_added_paths = set(relocation_matches)
    relocated_deleted_paths = {
        old_path for old_path, _method in relocation_matches.values()
    }
    matched_new_paths = relocated_added_paths | ignored_relocation_added_paths
    matched_old_paths = relocated_deleted_paths | ignored_relocation_deleted_paths

    unmatched_added_paths = (effective_added_paths - matched_new_paths) | (
        (common_modified_paths & matched_old_paths) - matched_new_paths
    )
    unmatched_deleted_paths = (effective_deleted_paths - matched_old_paths) | (
        (common_modified_paths & matched_new_paths) - matched_old_paths
    )

    for rel_path in sorted(unmatched_added_paths):
        added.append(asset_update_entry("added", new_assets[rel_path]))
    for rel_path in sorted(unmatched_deleted_paths):
        old_asset = old_assets[rel_path]
        deleted.append(asset_update_entry("deleted", old_asset, old_asset))
    for new_path in sorted(relocation_matches):
        old_path, match_method = relocation_matches[new_path]
        modified.append(asset_update_entry(
            "modified",
            new_assets[new_path],
            old_assets[old_path],
            relocation_match=match_method,
        ))
    for rel_path in sorted(common_modified_paths - matched_old_paths - matched_new_paths):
        modified.append(asset_update_entry("modified", new_assets[rel_path], old_assets[rel_path]))

    totals = {
        "added": len(added),
        "modified": len(modified),
        "deleted": len(deleted),
    }
    totals["changed"] = totals["added"] + totals["modified"] + totals["deleted"]

    published_entries: list[dict[str, Any]] = []
    truncated: dict[str, int] = {}
    for status, entries in (("added", added), ("modified", modified), ("deleted", deleted)):
        status_entries = entries if sample_limit == 0 else entries[:sample_limit]
        published_entries.extend(status_entries)
        truncated[status] = len(entries) - len(status_entries)

    kinds = Counter(str(entry.get("asset_kind") or "asset") for entry in published_entries)
    extensions = Counter(display_extension(str(entry.get("extension") or "")) for entry in published_entries)
    return {
        "totals": totals,
        "entries": published_entries,
        "truncated": truncated,
        "breakdown": {
            "byKind": dict(kinds.most_common()),
            "byExtension": dict(extensions.most_common()),
        },
        "ignoredStructuredSourceRelocations": {
            "added": 0,
            "deleted": 0,
        },
        "recognizedRelocations": {
            "total": len(relocation_matches),
            "byMethod": dict(Counter(
                method for _old_path, method in relocation_matches.values()
            ).most_common()),
        },
        "ignoredPathOnlyRelocations": {
            "total": len(ignored_path_only_relocations),
            "byMethod": dict(Counter(
                method for _old_path, method in ignored_path_only_relocations.values()
            ).most_common()),
        },
        "ignoredRedundantAudioCopies": {
            "total": len(ignored_deleted_paths) + len(ignored_added_paths),
            "added": len(ignored_added_paths),
            "deleted": len(ignored_deleted_paths),
            "matchMethod": "exactAudioDialogExternalPathHashAndContentOrSameWwiseIdAndFlacPcm",
            "classifiedUnknownCopies": classified_audio_copies,
        },
    }


def zero_totals() -> dict[str, int]:
    return {"added": 0, "modified": 0, "deleted": 0, "changed": 0}


def total_reported_changes(payload: dict[str, Any]) -> int:
    totals = payload.get("totals") or payload.get("gameTotals") or {}
    return int(totals.get("changed") or 0)


def write_update_feed_history(payload: dict[str, Any], state_dir: Path) -> Path | None:
    if total_reported_changes(payload) <= 0:
        return None
    history_dir = state_dir / "history"
    stamp = dt.datetime.now(dt.timezone.utc).astimezone().strftime("%Y%m%d-%H%M%S")
    history_path = history_dir / f"update-feed-{stamp}.json"
    write_json(history_path, payload, indent=2, compact=False)
    return history_path


def combine_totals(*totals_list: dict[str, Any]) -> dict[str, int]:
    combined = {"added": 0, "modified": 0, "deleted": 0}
    for totals in totals_list:
        for status in combined:
            combined[status] += int((totals or {}).get(status) or 0)
    combined["changed"] = combined["added"] + combined["modified"] + combined["deleted"]
    return combined


def build_update_payload(
    raw_payload: dict[str, Any],
    *,
    game_root: Path,
    previous_game_root: Path | None = None,
    baseline_initialized: bool,
    sample_limit: int,
    scan_scope: str,
    include_relative_paths: list[str],
) -> dict[str, Any]:
    changes = raw_payload.get("changes") or {}
    samples = raw_payload.get("samples") or {}
    now = dt.datetime.now(dt.timezone.utc).astimezone()
    suppress_changes = baseline_initialized

    entry_domain = "text" if scan_scope == "webui_text_json" else "game"
    entries, ignored_counts = filtered_game_entries(
        samples,
        suppress_changes=suppress_changes,
        game_root=game_root,
        previous_game_root=previous_game_root,
        domain=entry_domain,
    )

    entries.sort(key=lambda entry: (STATUS_ORDER.get(str(entry.get("status")), 99), str(entry.get("path", "")).lower()))

    totals = {
        status: max(
            0,
            0 if suppress_changes else int(changes.get(status) or 0) - int(ignored_counts.get(status) or 0),
        )
        for status in ("added", "modified", "deleted")
    }
    totals["changed"] = totals["added"] + totals["modified"] + totals["deleted"]

    captured = Counter(str(entry.get("status") or "") for entry in entries)
    categories = Counter(str(entry.get("category") or "other") for entry in entries)
    extensions = Counter(str(entry.get("extension") or "[no extension]") for entry in entries)

    truncated = {
        status: max(0, totals[status] - captured.get(status, 0))
        for status in ("added", "modified", "deleted")
    }

    game_totals = dict(totals)
    if scan_scope == "webui_text_json":
        source = "webui_text_json_export_diff"
    else:
        source = "export_folder_diff" if previous_game_root is not None else "original_game_data"
    tracker_payload = {
        "startedAt": raw_payload.get("started_at"),
        "finishedAt": raw_payload.get("finished_at"),
        "durationSeconds": raw_payload.get("duration_seconds"),
        "scannedFiles": raw_payload.get("scanned_files"),
        "scanScope": scan_scope,
        "includeRelativePaths": normalized_relative_paths(include_relative_paths),
        "metadataOnlyUpdates": 0 if suppress_changes else int(changes.get("metadata_only_updates") or 0),
        "poolRenumberedOnly": 0 if suppress_changes else int(changes.get("pool_renumbered_only") or 0),
        "reusedMetadataMatches": int(changes.get("reused_metadata_matches") or 0),
        "sampleLimit": sample_limit,
        "truncated": truncated,
        "ignoredVolatileChanges": dict(ignored_counts),
        "ignoredVolatilePathPrefixes": list(IGNORED_GAME_PATH_PREFIXES),
        "suppressedInitialAdded": int(changes.get("added") or 0) if baseline_initialized else 0,
    }
    if previous_game_root is not None:
        tracker_payload.update(
            {
                "comparisonMode": "export_folder_diff",
                "previousSourceRoot": str(previous_game_root),
                "currentSourceRoot": str(game_root),
            }
        )

    payload = {
        "schemaVersion": SCHEMA_VERSION,
        "generated": int(time.time()),
        "generatedAt": now.isoformat(),
        "generatedBy": "scripts/webui/updates/build_updates.py",
        "source": source,
        "sourceRoot": str(game_root),
        "baselineInitialized": baseline_initialized,
        "gameTotals": game_totals,
        "textTotals": game_totals if entry_domain == "text" else zero_totals(),
        "totals": totals,
        "tracker": tracker_payload,
        "breakdown": {
            "byCategory": dict(categories.most_common()),
            "byExtension": dict(extensions.most_common()),
            "rawByExtension": raw_payload.get("breakdown") or {},
        },
        "entries": entries,
    }
    if previous_game_root is not None:
        payload["previousSourceRoot"] = str(previous_game_root)
    return payload


def attach_asset_updates(
    payload: dict[str, Any],
    *,
    export_root: Path,
    previous_export_root: Path | None = None,
    state_dir: Path,
    sample_limit: int,
    skip_asset_updates: bool = False,
    hash_asset_updates: bool = False,
    skip_audio_updates: bool = False,
) -> None:
    include_audio_updates = not skip_audio_updates
    asset_state_path = state_dir / "asset-state.json"
    old_assets = load_asset_state(asset_state_path, export_root=export_root)
    asset_scan_available = export_root.exists()
    asset_source_roots = asset_source_roots_payload(export_root, include_audio=include_audio_updates)
    previous_asset_source_roots = (
        asset_source_roots_payload(previous_export_root, include_audio=include_audio_updates)
        if previous_export_root is not None
        else {}
    )
    if skip_asset_updates:
        payload["assetTotals"] = zero_totals()
        payload["totals"] = combine_totals(payload.get("gameTotals") or zero_totals())
        payload["assets"] = {
            "source": "exported_assets",
            "sourceRoot": str(export_root),
            "previousSourceRoot": str(previous_export_root) if previous_export_root is not None else None,
            "sourceRoots": asset_source_roots,
            "previousSourceRoots": previous_asset_source_roots,
            "statePath": str(asset_state_path),
            "available": asset_scan_available,
            "skipped": True,
            "skipReason": "skip_asset_updates",
            "stateUpdated": False,
            "baselineInitialized": False,
            "existingBaseline": bool(old_assets),
            "reported": False,
            "reportedOnlyWhenGameDataChanges": previous_export_root is None,
            "comparisonMode": "export_folder_diff" if previous_export_root is not None else "stateful_exported_assets",
            "scannedAssets": 0,
            "sampleLimit": sample_limit,
            "totals": zero_totals(),
            "truncated": {"added": 0, "modified": 0, "deleted": 0},
            "breakdown": {"byKind": {}, "byExtension": {}},
        }
        return

    if previous_export_root is not None:
        previous_asset_scan_available = previous_export_root.exists()
        if not asset_scan_available or not previous_asset_scan_available:
            payload["assetTotals"] = zero_totals()
            payload["totals"] = combine_totals(payload.get("gameTotals") or zero_totals())
            payload["assets"] = {
                "source": "exported_assets",
                "sourceRoot": str(export_root),
                "previousSourceRoot": str(previous_export_root),
                "sourceRoots": asset_source_roots,
                "previousSourceRoots": previous_asset_source_roots,
                "statePath": str(asset_state_path),
                "available": False,
                "previousAvailable": previous_asset_scan_available,
                "baselineInitialized": False,
                "reported": False,
                "reportedOnlyWhenGameDataChanges": False,
                "comparisonMode": "export_folder_diff",
                "scannedAssets": 0,
                "previousScannedAssets": 0,
                "sampleLimit": sample_limit,
                "totals": zero_totals(),
                "truncated": {"added": 0, "modified": 0, "deleted": 0},
                "breakdown": {"byKind": {}, "byExtension": {}},
            }
            return

        previous_asset_state_path = state_dir / "asset-state-previous-export.json"
        current_asset_state_path = state_dir / "asset-state-current-export.json"
        old_assets = build_asset_snapshot(
            previous_export_root,
            load_asset_state(previous_asset_state_path, export_root=previous_export_root),
            hash_contents=hash_asset_updates,
            preserve_missing_prior_assets=True,
            include_audio=include_audio_updates,
        )
        new_assets = build_asset_snapshot(
            export_root,
            load_asset_state(current_asset_state_path, export_root=export_root),
            hash_contents=hash_asset_updates,
            include_audio=include_audio_updates,
        )
        diff = build_asset_diff(
            old_assets,
            new_assets,
            sample_limit=sample_limit,
            previous_export_root=previous_export_root,
            current_export_root=export_root,
        )
        asset_totals = diff["totals"]
        asset_entries = diff["entries"]
        write_asset_state(previous_asset_state_path, old_assets, export_root=previous_export_root)
        write_asset_state(current_asset_state_path, new_assets, export_root=export_root)

        payload["assetTotals"] = asset_totals
        payload["totals"] = combine_totals(payload.get("gameTotals") or zero_totals(), asset_totals)
        payload["assets"] = {
            "source": "exported_assets",
            "sourceRoot": str(export_root),
            "previousSourceRoot": str(previous_export_root),
            "sourceRoots": asset_source_roots,
            "previousSourceRoots": previous_asset_source_roots,
            "statePath": str(current_asset_state_path),
            "previousStatePath": str(previous_asset_state_path),
            "available": True,
            "previousAvailable": True,
            "stateUpdated": True,
            "baselineInitialized": False,
            "reported": bool(asset_entries),
            "reportedOnlyWhenGameDataChanges": False,
            "comparisonMode": "export_folder_diff",
            "scannedAssets": len(new_assets),
            "previousScannedAssets": len(old_assets),
            "sampleLimit": sample_limit,
            "fingerprintMode": ASSET_HASH_FINGERPRINT_MODE if hash_asset_updates else ASSET_DEFAULT_FINGERPRINT_MODE,
            "totals": asset_totals,
            "truncated": diff["truncated"],
            "breakdown": diff["breakdown"],
            "ignoredStructuredSourceRelocations": diff["ignoredStructuredSourceRelocations"],
            "recognizedRelocations": diff["recognizedRelocations"],
            "ignoredPathOnlyRelocations": diff["ignoredPathOnlyRelocations"],
            "ignoredRedundantAudioCopies": diff["ignoredRedundantAudioCopies"],
        }
        previous_materials = previous_model_materials(previous_export_root, old_assets, asset_entries, asset_file_path)
        if previous_materials:
            payload["assets"]["previousModelMaterials"] = previous_materials
        payload.setdefault("entries", []).extend(asset_entries)
        payload["entries"].sort(key=lambda entry: (
            0 if str(entry.get("domain") or "game") != "asset" else 1,
            STATUS_ORDER.get(str(entry.get("status")), 99),
            str(entry.get("path", "")).lower(),
        ))
        return

    if not asset_scan_available:
        payload["assetTotals"] = zero_totals()
        payload["totals"] = combine_totals(payload.get("gameTotals") or zero_totals())
        payload["assets"] = {
            "source": "exported_assets",
            "sourceRoot": str(export_root),
            "sourceRoots": asset_source_roots,
            "statePath": str(asset_state_path),
            "available": False,
            "baselineInitialized": not old_assets,
            "reported": False,
            "reportedOnlyWhenGameDataChanges": True,
            "scannedAssets": 0,
            "sampleLimit": sample_limit,
            "totals": zero_totals(),
            "truncated": {"added": 0, "modified": 0, "deleted": 0},
            "breakdown": {"byKind": {}, "byExtension": {}},
        }
        return

    new_assets = build_asset_snapshot(
        export_root,
        old_assets,
        hash_contents=hash_asset_updates,
        include_audio=include_audio_updates,
    )
    asset_baseline_initialized = not old_assets
    game_changed = int((payload.get("gameTotals") or {}).get("changed") or 0) > 0
    game_baseline_initialized = bool(payload.get("baselineInitialized"))

    asset_totals = zero_totals()
    asset_entries: list[dict[str, Any]] = []
    asset_truncated = {"added": 0, "modified": 0, "deleted": 0}
    asset_breakdown = {"byKind": {}, "byExtension": {}}

    if old_assets and game_changed and not game_baseline_initialized:
        diff = build_asset_diff(old_assets, new_assets, sample_limit=sample_limit)
        asset_totals = diff["totals"]
        asset_entries = diff["entries"]
        asset_truncated = diff["truncated"]
        asset_breakdown = diff["breakdown"]

    write_asset_state(asset_state_path, new_assets, export_root=export_root)

    payload["assetTotals"] = asset_totals
    payload["totals"] = combine_totals(payload.get("gameTotals") or zero_totals(), asset_totals)
    payload["assets"] = {
        "source": "exported_assets",
        "sourceRoot": str(export_root),
        "sourceRoots": asset_source_roots,
        "statePath": str(asset_state_path),
        "available": True,
        "baselineInitialized": asset_baseline_initialized,
        "reported": bool(asset_entries),
        "reportedOnlyWhenGameDataChanges": True,
        "scannedAssets": len(new_assets),
        "sampleLimit": sample_limit,
        "fingerprintMode": ASSET_HASH_FINGERPRINT_MODE if hash_asset_updates else ASSET_DEFAULT_FINGERPRINT_MODE,
        "totals": asset_totals,
        "truncated": asset_truncated,
        "breakdown": asset_breakdown,
        "recognizedRelocations": (
            diff.get("recognizedRelocations")
            if old_assets and game_changed and not game_baseline_initialized
            else {"total": 0, "byMethod": {}}
        ),
        "ignoredPathOnlyRelocations": (
            diff.get("ignoredPathOnlyRelocations")
            if old_assets and game_changed and not game_baseline_initialized
            else {"total": 0, "byMethod": {}}
        ),
        "ignoredRedundantAudioCopies": (
            diff.get("ignoredRedundantAudioCopies")
            if old_assets and game_changed and not game_baseline_initialized
            else {
                "total": 0,
                "added": 0,
                "deleted": 0,
                "matchMethod": "exactAudioDialogExternalPathHashAndContent",
            }
        ),
    }
    payload.setdefault("entries", []).extend(asset_entries)
    payload["entries"].sort(key=lambda entry: (
        0 if str(entry.get("domain") or "game") != "asset" else 1,
        STATUS_ORDER.get(str(entry.get("status")), 99),
        str(entry.get("path", "")).lower(),
    ))
    return


def scan_export_tree(
    *,
    export_root: Path,
    state_dir: Path,
    report_json: Path,
    report_md: Path,
    sample_limit: int,
    top_line_limit: int,
    write_history: bool,
    include_relative_paths: list[str],
    previous_root: Path | None = None,
) -> dict[str, object]:
    result = scan_export_changes(
        ScanConfig(
            root=export_root,
            state_dir=state_dir,
            summary_json=report_json,
            summary_md=report_md,
            history_dir=state_dir / "history" if write_history else None,
            sample_limit=sample_limit,
            top_line_limit=top_line_limit,
            ignore_relative_paths=EXPORT_METADATA_RELATIVE_PATHS,
            include_relative_paths=tuple(normalized_relative_paths(include_relative_paths)),
            previous_root=previous_root,
        )
    )
    return result.payload


def prepare_export_diff_scanner_state(
    *,
    previous_export_root: Path,
    state_dir: Path,
    sample_limit: int,
    top_line_limit: int,
    refresh_previous_baseline: bool,
    include_relative_paths: list[str],
) -> tuple[Path, bool]:
    previous_state_dir = export_baseline_state_dir(state_dir)
    compare_state_dir = export_compare_state_dir(state_dir)
    previous_baseline_ready = (
        scanner_has_baseline(previous_state_dir)
        and export_baseline_config_matches(
            state_dir,
            previous_export_root,
            include_relative_paths=include_relative_paths,
        )
    )
    rebuilt_previous_baseline = False

    if refresh_previous_baseline or not previous_baseline_ready:
        if previous_state_dir.exists():
            shutil.rmtree(previous_state_dir)
        scan_export_tree(
            export_root=previous_export_root,
            state_dir=previous_state_dir,
            report_json=previous_state_dir / "previous-export-baseline-summary.json",
            report_md=previous_state_dir / "previous-export-baseline-summary.md",
            sample_limit=sample_limit,
            top_line_limit=top_line_limit,
            write_history=False,
            include_relative_paths=include_relative_paths,
        )
        write_export_baseline_config(
            state_dir,
            previous_export_root,
            include_relative_paths=include_relative_paths,
        )
        rebuilt_previous_baseline = True

    if compare_state_dir.exists():
        shutil.rmtree(compare_state_dir)
    shutil.copytree(previous_state_dir, compare_state_dir)
    return compare_state_dir, rebuilt_previous_baseline


def main(argv: list[str] | None = None) -> int:
    # Decoding LevelScript payloads for the diff text runs the reader's native
    # proofs. Inside one export run they are derived once and the reader
    # snapshot is taken twice; outside a run every decoded file repeats both.
    with export_run(REPO_ROOT / "webui" / "data" / "_build" / "export_run",
                    reader_snapshot_fresh=fresh_complete_reader_inputs,
                    reader_changes=reader_input_changes):
        return _main(argv)


def _main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    state_dir = args.state_dir.resolve()
    export_root = args.export_root.resolve()
    previous_export_root = args.previous_export_root.resolve()
    out_path = args.out.resolve()
    characters_out_path = args.characters_out.resolve()
    report_json = args.report_json.resolve()
    report_md = args.report_md.resolve()

    if args.reset_baseline and state_dir.exists():
        shutil.rmtree(state_dir)

    for label, root in (("current", export_root), ("previous", previous_export_root)):
        try:
            ExportLayout(root).require()
        except ExportLayoutError as exc:
            raise SystemExit(f"{label} export root: {exc}") from exc
    if not export_root.exists():
        raise SystemExit(f"Current export root does not exist: {export_root}")
    if not export_root.is_dir():
        raise SystemExit(f"Current export root is not a directory: {export_root}")

    previous_baseline_rebuilt = False
    scan_scope = "full_export" if args.full_export_scan else "webui_text_json"
    include_relative_paths = [] if args.full_export_scan else list(WEBUI_TEXT_JSON_RELATIVE_PATHS)
    prune_requested = bool(args.prune_previous_export_untracked or args.dry_run_prune_previous_export_untracked)
    if prune_requested:
        assert_safe_previous_export_prune(previous_export_root, export_root)
    if not previous_export_root.exists():
        raise SystemExit(f"Previous export root does not exist: {previous_export_root}.")
    if not previous_export_root.is_dir():
        raise SystemExit(f"Previous export root is not a directory: {previous_export_root}")
    compare_state_dir, previous_baseline_rebuilt = prepare_export_diff_scanner_state(
        previous_export_root=previous_export_root,
        state_dir=state_dir,
        sample_limit=args.sample_limit,
        top_line_limit=args.top_line_limit,
        refresh_previous_baseline=bool(args.refresh_previous_export_baseline),
        include_relative_paths=include_relative_paths,
    )
    raw_payload = scan_export_tree(
        export_root=export_root,
        state_dir=compare_state_dir,
        report_json=report_json,
        report_md=report_md,
        sample_limit=args.sample_limit,
        top_line_limit=args.top_line_limit,
        write_history=bool(not args.no_history),
        include_relative_paths=include_relative_paths,
        previous_root=previous_export_root,
    )

    webui_payload = build_update_payload(
        raw_payload,
        game_root=export_root,
        previous_game_root=previous_export_root,
        baseline_initialized=False,
        sample_limit=args.sample_limit,
        scan_scope=scan_scope,
        include_relative_paths=include_relative_paths,
    )
    attach_asset_updates(
        webui_payload,
        export_root=export_root,
        previous_export_root=previous_export_root,
        state_dir=state_dir,
        sample_limit=args.sample_limit,
        skip_asset_updates=bool(args.skip_asset_updates),
        hash_asset_updates=bool(args.hash_asset_updates),
        skip_audio_updates=bool(args.skip_audio_updates),
    )
    character_updates = build_character_updates(
        comparison_character_catalog_dir(previous_export_root, state_dir),
        comparison_character_catalog_dir(export_root, state_dir),
        previous_source_root=previous_export_root,
        source_root=export_root,
    )
    page_updates = build_page_updates(
        previous_export_root,
        export_root,
        scan_entries=webui_payload["entries"],
        state_dir=state_dir,
    )

    prune_result: dict[str, Any] | None = None
    if prune_requested:
        prune_result = prune_previous_export_untracked(
            previous_export_root=previous_export_root,
            current_export_root=export_root,
            dry_run=bool(args.dry_run_prune_previous_export_untracked),
            state_dir=state_dir,
        )
        webui_payload["previousExportPrune"] = prune_result

    # Browser feeds are parsed on page entry; indentation alone nearly tripled
    # reference.json, so they are written compact.
    write_json(out_path, webui_payload)
    write_json(characters_out_path, character_updates)
    for page, payload in page_updates.items():
        sidecar_path = out_path.parent / f"{page}.json"
        write_json(sidecar_path, payload)
        summary = payload["totals"] if payload["available"] else payload.get("diagnostics")
        print(f"[build_updates] {page.title()} changes: {summary}; sidecar: {sidecar_path}")
    write_update_feed_history(webui_payload, state_dir)

    totals = webui_payload["gameTotals"]
    label = "Full export diff" if args.full_export_scan else "WebUI text JSON diff"
    scope_note = "" if args.full_export_scan else f"; scan_roots={len(include_relative_paths)}"
    print(
        f"[build_updates] {label}:"
        f" previous={previous_export_root}, current={export_root};"
        f" added={totals['added']}, modified={totals['modified']}, deleted={totals['deleted']}"
        f"{scope_note}"
    )

    if previous_baseline_rebuilt:
        print(f"[build_updates] Cached previous-export baseline rebuilt from {previous_export_root}")
    asset_totals = webui_payload.get("assetTotals") or {}
    if (webui_payload.get("assets") or {}).get("skipped"):
        print("[build_updates] Asset changes: skipped (--text-only)")
    else:
        if args.skip_audio_updates:
            print("[build_updates] Audio asset changes: skipped (--no-audio)")
        print(
            "[build_updates] Asset changes:"
            f" added={int(asset_totals.get('added') or 0)},"
            f" modified={int(asset_totals.get('modified') or 0)},"
            f" deleted={int(asset_totals.get('deleted') or 0)}"
        )
    if prune_result:
        verb = "would delete" if prune_result.get("dryRun") else "deleted"
        print(
            f"[build_updates] Previous export prune: {verb} "
            f"{int(prune_result.get('deletedFiles') or 0)} file(s), "
            f"{int(prune_result.get('bytesDeleted') or 0)} byte(s)"
        )
        unchanged_current = int(prune_result.get("unchangedCurrentFiles") or 0)
        tracked_files = int(prune_result.get("trackedFiles") or 0)
        if unchanged_current:
            print(
                "[build_updates] Previous export byte-identical matches:"
                f" {unchanged_current}/{tracked_files} file(s)"
            )
    print(f"[build_updates] WebUI feed: {out_path}")
    character_totals = character_updates["totals"]
    if character_updates.get("available"):
        print(
            "[build_updates] Character changes:"
            f" added={character_totals['added']},"
            f" modified={character_totals['modified']},"
            f" deleted={character_totals['deleted']}"
        )
    else:
        print(f"[build_updates] Character changes: skipped ({character_updates.get('skipReason')})")
    print(f"[build_updates] Character change sidecar: {characters_out_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(1)
