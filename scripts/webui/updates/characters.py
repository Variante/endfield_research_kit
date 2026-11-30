"""Build a fail-closed final-catalog diff for the Characters page.

Every Characters build saves its final catalog under
``webui/data/_build/characters/<LANG>.json``. The Updates diff does not read
that snapshot: it builds two catalogs itself, one per export, with the current
Characters builder, cached in ``.game-data-tracker/``, each from that export's
own tables, explicit NPC proxy name references and converted media, without
generated Story outputs. Builder changes therefore never appear as game
updates; the comparison covers story speaker Tables and exported-asset
identities, not only ``CharacterTable``. Only languages present on both sides participate. It
reports ``added``, ``modified`` and ``deleted``. Missing, invalid, empty or
legacy exports publish an unavailable empty sidecar instead of treating the
current roster as entirely new; the sidecar does not alter recovery or
grouping.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath
from typing import Any

from scripts.common import ROOT, WEBUI_BUILD_DIR, normalize_posix, path_id_export_base_stem, read_json, rel_path, write_json
from scripts.game_data.unity_store import UnityObjectStore, open_store_if_present
from scripts.source_paths import ExportLayout
from scripts.webui.characters.build_character_data import CONVERTED_MEDIA_TYPES
from scripts.webui.updates.asset_content import asset_semantic_digest
from scripts.webui.updates.details import source_changes


SCHEMA_VERSION = 5
CHARACTER_BUILDER_MODULE = "scripts.webui.characters.build_character_data"
CHARACTER_BUILDER_SOURCE = ROOT / "scripts" / "webui" / "characters" / "build_character_data.py"


def _export_was_pruned(export_root: Path, state_dir: Path) -> bool:
    norm_root = normalize_posix(str(export_root.resolve())).lower()
    pruned_manifest = read_json(state_dir / "pruned-previous-export.json", default={})
    if (
        isinstance(pruned_manifest, dict)
        and normalize_posix(str(pruned_manifest.get("previousExportRoot") or "")).lower() == norm_root
        and pruned_manifest.get("deletedPaths")
    ):
        return True
    prev_asset_state = read_json(state_dir / "asset-state-previous-export.json", default={})
    if (
        isinstance(prev_asset_state, dict)
        and normalize_posix(str(prev_asset_state.get("sourceRoot") or "")).lower() == norm_root
    ):
        assets = prev_asset_state.get("assets")
        if isinstance(assets, dict) and any(
            isinstance(v, dict) and v.get("missing_on_disk") for v in assets.values()
        ):
            return True
    return False


def comparison_character_catalog_dir(export_root: Path, state_dir: Path) -> Path:
    """Build one export's Characters catalog for the Updates diff, cached.

    Both sides of the diff are built here by the same builder from the same
    kinds of input: that export's tables, optional NPC proxy Json and its own
    converted media (no shared asset index or generated Story outputs).
    A builder change therefore never shows up as a game update. The cache key
    covers the builder package, the tables, the optional proxy Json, the media
    folders it scans, and the same types' object documents in game/Unity.sqlite
    (name, size, SHA256).
    """
    layout = ExportLayout(export_root)
    builder_hasher = hashlib.sha256()
    for path in sorted(CHARACTER_BUILDER_SOURCE.parent.glob("*.py")):
        builder_hasher.update(path.name.encode("utf-8"))
        builder_hasher.update(path.read_bytes())
    builder_digest = builder_hasher.hexdigest()[:16]
    resolved_root = layout.root.resolve()
    norm_root = normalize_posix(str(resolved_root)).lower()
    root_index_path = state_dir / "characters" / "root-catalogs.json"
    is_pruned = _export_was_pruned(resolved_root, state_dir)
    if is_pruned:
        root_index = read_json(root_index_path, default={})
        if isinstance(root_index, dict):
            saved_key = root_index.get(f"{norm_root}|{builder_digest}")
            if isinstance(saved_key, str) and saved_key:
                saved_catalog = state_dir / "characters" / saved_key / "catalog"
                if saved_catalog.is_dir() and any(saved_catalog.glob("*.json")):
                    return saved_catalog

    digest = hashlib.sha256()
    digest.update(builder_hasher.digest())
    digest.update(str(resolved_root).encode("utf-8"))
    for path in sorted(layout.table_dir.glob("*.json")):
        stat = path.stat()
        digest.update(f"{path.name}|{stat.st_size}|{stat.st_mtime_ns};".encode("utf-8"))
    for name in ("NpcProxyTable", "NpcProxyExDataTable"):
        path = layout.json_dir / "GameplayConfig" / (name + ".json")
        if path.is_file():
            stat = path.stat()
            digest.update(f"{name}|{stat.st_size}|{stat.st_mtime_ns};".encode("utf-8"))
    for type_name in CONVERTED_MEDIA_TYPES:
        type_dir = layout.unity_type_dir(type_name)
        # A folder's mtime changes when a file is added, removed, or renamed.
        stamp = type_dir.stat().st_mtime_ns if type_dir.is_dir() else 0
        digest.update(f"{type_name}|{stamp};".encode("utf-8"))
    store = open_store_if_present(export_root)
    if store is not None:
        for type_name in CONVERTED_MEDIA_TYPES:
            for row in store.rows(type_name, "*.json"):
                digest.update(f"{type_name}/{row.name}|{row.size}|{row.sha256};".encode("utf-8"))
    cache_key = digest.hexdigest()[:16]
    cache_dir = state_dir / "characters" / cache_key
    catalog_dir = cache_dir / "catalog"
    if catalog_dir.is_dir() and any(catalog_dir.glob("*.json")):
        if not is_pruned:
            root_index = read_json(root_index_path, default={})
            if not isinstance(root_index, dict):
                root_index = {}
            if root_index.get(f"{norm_root}|{builder_digest}") != cache_key:
                root_index[f"{norm_root}|{builder_digest}"] = cache_key
                write_json(root_index_path, root_index)
        return catalog_dir
    languages = sorted(path.stem.upper() for path in (WEBUI_BUILD_DIR / "characters").glob("*.json")) or ["CN"]
    command = [
        sys.executable, "-m", CHARACTER_BUILDER_MODULE,
        "--export-root", str(export_root),
        "--out-dir", str(cache_dir / "lang"),
        "--snapshot-dir", str(catalog_dir),
        # No index file: the builder scans this export's own converted media.
        "--asset-index", str(cache_dir / "no-asset-index.json"),
        "--languages", *languages,
    ]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        # An unavailable catalog makes the diff unavailable, never "all added".
        print(
            f"[build_updates] character catalog build for {export_root} failed ({result.returncode}): "
            f"{result.stderr.strip()[-400:]}",
            file=sys.stderr,
        )
    elif not is_pruned and catalog_dir.is_dir() and any(catalog_dir.glob("*.json")):
        root_index = read_json(root_index_path, default={})
        if not isinstance(root_index, dict):
            root_index = {}
        root_index[f"{norm_root}|{builder_digest}"] = cache_key
        write_json(root_index_path, root_index)
    return catalog_dir


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load_catalogs(root: Path) -> tuple[dict[str, dict[str, Any]], list[str], list[str]]:
    catalogs: dict[str, dict[str, Any]] = {}
    sources: list[str] = []
    invalid: list[str] = []
    if not root.is_dir():
        return catalogs, sources, invalid
    for path in sorted(root.glob("*.json"), key=lambda item: item.name.casefold()):
        relative = rel_path(path)
        payload = read_json(path)
        records = payload.get("records") if isinstance(payload, dict) else None
        if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
            invalid.append(relative)
            continue
        language = str(payload.get("language") or path.stem).upper()
        catalogs[language] = payload
        sources.append(relative)
    return catalogs, sources, invalid


def _catalog_rows(catalogs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for language, payload in sorted(catalogs.items()):
        for row in payload.get("records", []):
            key = str(row.get("id") or "").strip()
            if not key:
                continue
            snapshot = rows.setdefault(key, {"id": key, "languages": {}})
            snapshot["languages"][language] = row
    return rows


def _record_names(snapshot: dict[str, Any] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for language, row in (snapshot or {}).get("languages", {}).items():
        name = str(row.get("primaryName") or "").strip()
        if name:
            result[language] = name
    return result


def _comparison_snapshot(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    """Compare owned evidence by source identity, not catalog list positions.

    Raw snapshots remain available for previous-version display. Published
    sidecar paths are generated navigation, not an authored character change.
    """
    if snapshot is None:
        return None

    def string_set(values):
        return {str(value): value for value in values}

    def indexed(rows, fields, *, assets=False):
        result = {}
        for raw in rows:
            row = dict(raw)
            key = ' / '.join(str(row.get(field) or '') for field in fields)
            if assets:
                for field in ('paths', 'pathIds'):
                    if isinstance(row.get(field), list):
                        row[field] = string_set(row[field])
            result.setdefault(key, []).append(row)
        return {key: sorted(values, key=_canonical) for key, values in result.items()}

    languages = {}
    for language, raw in snapshot.get('languages', {}).items():
        row = {key: value for key, value in raw.items() if key != 'appearancesPath'}
        for field in ('aliases', 'appearanceSources', 'sourceTypes'):
            if isinstance(row.get(field), list):
                row[field] = string_set(row[field])
        row['names'] = indexed(row.get('names', []), ('source', 'key', 'language'))
        row['evidence'] = indexed(row.get('evidence', []), ('source', 'type', 'key', 'assetKind'), assets=True)
        languages[language] = row
    return {'id': snapshot['id'], 'languages': languages}


def _character_asset_digest(
    root: Path,
    store: UnityObjectStore | None,
    unity_rel_path: str,
    cache: dict[str, str],
) -> str:
    if unity_rel_path in cache:
        return cache[unity_rel_path]
    rel = PurePosixPath(unity_rel_path.replace("\\", "/"))
    suffix = rel.suffix.lower()
    digest = ""
    for candidate in (root / "game" / "Unity" / rel, root / "game" / rel, root / rel):
        if candidate.is_file():
            try:
                digest = asset_semantic_digest(suffix, path=candidate)
            except OSError:
                digest = ""
            break
    if not digest and store is not None and len(rel.parts) == 2:
        kind, name = rel.parts
        if kind == "Sprite" and suffix == ".png":
            crop_name = f"{rel.stem}.json"
            if store.exists("Sprite", crop_name):
                try:
                    crop_doc = json.loads(store.read_bytes("Sprite", crop_name))
                except (UnicodeDecodeError, ValueError, OSError):
                    crop_doc = None
                if isinstance(crop_doc, dict):
                    tex_file = str((crop_doc.get("texture") or {}).get("file") or "")
                    tex_digest = (
                        _character_asset_digest(root, store, f"Texture2D/{tex_file}", cache)
                        if tex_file
                        else ""
                    )
                    if tex_digest:
                        crop_shape = {
                            k: crop_doc.get(k)
                            for k in ("schema", "width", "height", "scale", "crop", "transform", "clear", "zero")
                        }
                        digest = "sprite:" + hashlib.blake2b(
                            (_canonical(crop_shape) + "|" + tex_digest).encode("utf-8"),
                            digest_size=16,
                        ).hexdigest()
        elif store.exists(kind, name):
            try:
                digest = asset_semantic_digest(suffix, raw_bytes=store.read_bytes(kind, name))
            except OSError:
                digest = ""
    cache[unity_rel_path] = digest
    return digest


def _reconcile_unchanged_asset_relocations(
    old_comparison: dict[str, Any] | None,
    new_comparison: dict[str, Any] | None,
    *,
    previous_source_root: Path,
    source_root: Path,
    old_store: UnityObjectStore | None,
    new_store: UnityObjectStore | None,
    old_digest_cache: dict[str, str],
    new_digest_cache: dict[str, str],
) -> None:
    """Suppress ``_p<PathID>``-only churn in character asset evidence when content matches."""
    if old_comparison is None or new_comparison is None:
        return
    old_langs = old_comparison.get("languages") or {}
    new_langs = new_comparison.get("languages") or {}
    for language in sorted(set(old_langs) & set(new_langs)):
        old_ev = (old_langs[language] or {}).get("evidence") or {}
        new_ev = (new_langs[language] or {}).get("evidence") or {}
        for ev_key in sorted(set(old_ev) & set(new_ev)):
            old_list = old_ev[ev_key]
            new_list = new_ev[ev_key]
            if len(old_list) != 1 or len(new_list) != 1:
                continue
            old_paths = old_list[0].get("paths")
            new_paths = new_list[0].get("paths")
            if not isinstance(old_paths, dict) or not isinstance(new_paths, dict) or old_paths == new_paths:
                continue
            only_old = sorted(set(old_paths) - set(new_paths))
            only_new = sorted(set(new_paths) - set(old_paths))
            if not only_old or not only_new:
                continue
            old_by_stem: dict[tuple[str, str, str], list[str]] = {}
            new_by_stem: dict[tuple[str, str, str], list[str]] = {}
            for p in only_old:
                pp = PurePosixPath(p.replace("\\", "/"))
                base_stem = path_id_export_base_stem(pp.stem)
                if base_stem:
                    old_by_stem.setdefault((pp.parent.as_posix().casefold(), base_stem.casefold(), pp.suffix.lower()), []).append(p)
            for p in only_new:
                pp = PurePosixPath(p.replace("\\", "/"))
                base_stem = path_id_export_base_stem(pp.stem)
                if base_stem:
                    new_by_stem.setdefault((pp.parent.as_posix().casefold(), base_stem.casefold(), pp.suffix.lower()), []).append(p)
            changed_bucket = False
            for stem_key in sorted(set(old_by_stem) & set(new_by_stem)):
                o_by_digest: dict[str, list[str]] = {}
                n_by_digest: dict[str, list[str]] = {}
                for p in old_by_stem[stem_key]:
                    d = _character_asset_digest(previous_source_root, old_store, p, old_digest_cache)
                    if d:
                        o_by_digest.setdefault(d, []).append(p)
                for p in new_by_stem[stem_key]:
                    d = _character_asset_digest(source_root, new_store, p, new_digest_cache)
                    if d:
                        n_by_digest.setdefault(d, []).append(p)
                for d in sorted(set(o_by_digest) & set(n_by_digest)):
                    if len(o_by_digest[d]) == len(n_by_digest[d]):
                        for old_p, new_p in zip(sorted(o_by_digest[d]), sorted(n_by_digest[d])):
                            new_paths.pop(new_p, None)
                            new_paths[old_p] = old_p
                            changed_bucket = True
            if changed_bucket:
                new_ev[ev_key] = sorted(new_list, key=_canonical)


def build_character_updates(
    previous_catalog_dir: Path,
    catalog_dir: Path,
    *,
    previous_source_root: Path,
    source_root: Path,
) -> dict[str, Any]:
    """Compare the versioned final character catalogs used by the Characters page.

    Missing or invalid catalogs on either side produce an unavailable empty payload,
    so a legacy or partial export can never label every character added.
    """
    old_catalogs, old_sources, old_invalid = _load_catalogs(previous_catalog_dir)
    new_catalogs, new_sources, new_invalid = _load_catalogs(catalog_dir)
    old_languages = set(old_catalogs)
    new_languages = set(new_catalogs)
    common_languages = sorted(old_languages & new_languages)
    base: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "generated": int(time.time()),
        "source": "final_character_catalog_diff",
        "previousSourceRoot": str(previous_source_root),
        "sourceRoot": str(source_root),
        "sourceFiles": {"previous": old_sources, "current": new_sources},
        "invalidSourceFiles": {"previous": old_invalid, "current": new_invalid},
        "available": False,
        "totals": {"added": 0, "modified": 0, "deleted": 0, "changed": 0},
        "entries": [],
        "localization": {
            "comparedLanguages": common_languages,
            "skippedLanguages": [
                {"language": language, "reason": "missing_on_one_side"}
                for language in sorted(old_languages ^ new_languages)
            ],
        },
    }
    if old_invalid or new_invalid or not common_languages:
        diagnostics = []
        if not old_sources:
            diagnostics.append("previous final character catalog missing")
        if not new_sources:
            diagnostics.append("current final character catalog missing")
        if old_invalid:
            diagnostics.append("previous final character catalog invalid")
        if new_invalid:
            diagnostics.append("current final character catalog invalid")
        if old_sources and new_sources and not common_languages:
            diagnostics.append("no common final character catalog language")
        base["skipReason"] = "missing_or_invalid_character_catalog"
        base["diagnostics"] = diagnostics
        return base

    old = _catalog_rows({language: old_catalogs[language] for language in common_languages})
    new = _catalog_rows({language: new_catalogs[language] for language in common_languages})
    if not old or not new:
        base["skipReason"] = "missing_or_invalid_character_catalog"
        base["diagnostics"] = ["final character catalog has no valid records on one or both sides"]
        return base

    entries: list[dict[str, Any]] = []
    old_store = open_store_if_present(previous_source_root)
    new_store = open_store_if_present(source_root)
    old_digest_cache: dict[str, str] = {}
    new_digest_cache: dict[str, str] = {}
    try:
        for key in sorted(set(old) | set(new), key=str.casefold):
            old_row = old.get(key)
            new_row = new.get(key)
            old_comparison = _comparison_snapshot(old_row)
            new_comparison = _comparison_snapshot(new_row)
            if old_row is None:
                status = "added"
            elif new_row is None:
                status = "deleted"
            else:
                if _canonical(old_comparison) != _canonical(new_comparison):
                    _reconcile_unchanged_asset_relocations(
                        old_comparison,
                        new_comparison,
                        previous_source_root=previous_source_root,
                        source_root=source_root,
                        old_store=old_store,
                        new_store=new_store,
                        old_digest_cache=old_digest_cache,
                        new_digest_cache=new_digest_cache,
                    )
                if _canonical(old_comparison) != _canonical(new_comparison):
                    status = "modified"
                else:
                    continue
            entry: dict[str, Any] = {
                "status": status,
                "characterKey": key,
                "characterId": key,
                "changes": source_changes(
                    {f"Characters/{key}": old_comparison} if old_row is not None else None,
                    {f"Characters/{key}": new_comparison} if new_row is not None else None,
                ),
            }
            old_names = _record_names(old_row)
            new_names = _record_names(new_row)
            if old_names:
                entry["oldNames"] = old_names
            if new_names:
                entry["newNames"] = new_names
            if old_row is not None:
                entry["oldRecord"] = old_row
            if new_row is not None:
                entry["newRecord"] = new_row
            if status == "modified":
                entry["changedFields"] = ["finalRecord"]
            entries.append(entry)
    finally:
        for store in (old_store, new_store):
            if store is not None:
                store.close()

    totals = {status: sum(entry["status"] == status for entry in entries) for status in ("added", "modified", "deleted")}
    totals["changed"] = sum(totals.values())
    base.update({"available": True, "totals": totals, "entries": entries})
    return base
