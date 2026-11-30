"""Export-only source-record comparisons for semantic page badges.

These are authored-source changes, not diffs of recovered page publications.
Both exports use the same projection. Linked localization participates only in
languages present on both sides. Missing primary catalogs fail closed; deleted
IDs stay in the sidecar, but are never inserted into current page datasets.
"""
from __future__ import annotations
from scripts.webui.localization import HOTFIX_TABLE, localize

import hashlib
import json
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.common import normalize_posix, read_json
from scripts.source_paths import ExportLayout, ExportLayoutError
from scripts.webui.story.story_keys import canonical_cutscene_key
from scripts.game_data.unity_store import UnityStoreError, open_store_if_present
from scripts.webui.game_tables import is_activity_table
from scripts.webui.updates.details import source_changes
from scripts.webui.updates.gameplay_items import item_source_records
from scripts.webui.updates.gameplay_sources import PRIMARY_TABLES, entity_source_records
from scripts.webui.updates.catalog_sources import activity_source_records
from scripts.webui.decoded_payloads import pool_renumbering_only
from scripts.webui.updates.asset_content import unity_location_stripped_digest
from scripts.webui.updates.scanner import (
    TEXT_DIFF_MAX_BYTES, TEXT_KIND_PLAIN, TEXT_KIND_BINARY, TEXT_KIND_DECODED_PARTIAL,
    TEXT_KIND_DECODED_WHOLE, build_text_diff, textual_form,
)


GAMEPLAY_TABLES = PRIMARY_TABLES


def _story_text_key(key: str) -> str:
    if key.startswith("black_"):
        match = re.fullmatch(r"(black_.+_\d+(?:d\d+)?)_\d+", key)
    else:
        match = re.fullmatch(r"(cutscene_.+)_\d+(?:d\d+)?(?:_[fm])?", key)
    return match.group(1) if match else ""


def _story_dialog_key(key: str) -> str:
    match = re.fullmatch(r"dlg_(.+)_(\d+)_(\d+)", key)
    if match:
        return f"dlg_{match.group(1)}_{int(match.group(2))}"
    return f"misc_{re.sub(r'_\d+(_\d+)?$', '', key)}"


STORY_TABLES = {
    "DialogTextTable": _story_dialog_key,
    "TextTable": _story_text_key,
    "SNSDialogTable": lambda key: key,
    "RadioTable": lambda key: key,
    "RemoteCommonTable": lambda key: key,
    "EnvTalkTable": lambda key: f"env_{key}",
    "RichContentTable": lambda key: f"nar_{key}",
    "WikiEntryDataTable": lambda key: key,
}


def _read_object(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"expected an object: {path}")
    return payload


def _values(value: Any):
    if isinstance(value, dict):
        for item in value.values():
            yield from _values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _values(item)
    else:
        yield value


def _localized(row: Any, localization: dict[str, dict[str, Any]]) -> dict[str, Any]:
    # Only the text handles stored in this record participate, not entire
    # translation tables (which would mark unrelated entries modified).
    def text_handles(item):
        if isinstance(item, dict):
            # I18nText is an id/text wrapper. Numeric stats and coordinates
            # must never resolve to a translation by accidental equality.
            if "id" in item and set(item) <= {"id", "text"}:
                yield str(item["id"])
            for child in item.values():
                yield from text_handles(child)
        elif isinstance(item, list):
            for child in item:
                yield from text_handles(child)
    handles = set(text_handles(row))
    return {language: {key: table[key] for key in sorted(handles & table.keys())}
            for language, table in localization.items()}


def _add(records, key, source, row, localization):
    if key:
        records.setdefault(key, {})[source] = {"record": row, "text": _localized(row, localization)}


def _story(layout, tables, localization, *, include_unity=False):
    records: dict[str, Any] = {}
    for name, key_for in STORY_TABLES.items():
        for key, row in tables.get(name, {}).items():
            _add(records, key_for(key), f"{name}/{key}", row, localization)
    # Options belong to their explicitly named dialog scene. No mission-wide
    # name or proximity join is used.
    for name, pattern in (
        ("DialogOptionTable", r"option_dlg_(.+)_(\d+(?:d\d+)?)_\d+_\d+"),
        ("DialogSummaryTable", r"summary_(.+)_(\d+(?:d\d+)?)_\d+"),
    ):
        for key, row in tables.get(name, {}).items():
            match = re.fullmatch(pattern, key)
            scene = ""
            if match:
                mission, scene_token = match.group(1), match.group(2)
                scene = (f"dlg_{mission}_{int(scene_token)}" if scene_token.isdigit()
                         else f"misc_dlg_{mission}_{scene_token}")
            if scene in records:
                _add(records, scene, f"{name}/{key}", row, localization)
    for key, sources in records.items():
        for source in list(sources):
            name, row_id = source.split("/", 1)
            if name == "SNSDialogTable":
                row = tables[name][row_id]
                chat = str(row.get("chatId") or "")
                if chat in tables.get("SNSChatTable", {}):
                    _add(records, key, f"SNSChatTable/{chat}", tables["SNSChatTable"][chat], localization)
                for content in (row.get('dialogContentData') or {}).values():
                    if not isinstance(content, dict):
                        continue
                    for option in content.get('dialogOptionIds') or []:
                        if isinstance(option, str) and option in tables.get("SNSDialogOptionTable", {}):
                            _add(records, key, f"SNSDialogOptionTable/{option}", tables["SNSDialogOptionTable"][option], localization)
    store = open_store_if_present(layout.root) if include_unity else None
    if store is not None:
        with store:
            for kind in ("MonoBehaviour", "PlayableDirector"):
                for row in store.rows(kind, "*cutscene_*.json"):
                    key = canonical_cutscene_key(row.object_name or "")
                    if key:
                        records.setdefault(key, {}).setdefault(f"{kind}/{row.object_name}", []).append(row.sha256)
        for sources in records.values():
            for value in sources.values():
                if isinstance(value, list):
                    value.sort()
    return records


def _pruned_previous_paths(previous_root: Path, current_root: Path, state_dir: Path | None) -> set[str]:
    """Authenticated unchanged paths pruned from ``previous_root`` against ``current_root``."""
    if state_dir is None or not state_dir.is_dir():
        return set()
    prev_norm = normalize_posix(str(previous_root.resolve())).lower()
    curr_norm = normalize_posix(str(current_root.resolve())).lower()
    pruned: set[str] = set()
    manifest = read_json(state_dir / "pruned-previous-export.json", default={})
    if (
        isinstance(manifest, dict)
        and normalize_posix(str(manifest.get("previousExportRoot") or "")).lower() == prev_norm
        and normalize_posix(str(manifest.get("currentExportRoot") or "")).lower() == curr_norm
    ):
        for rel in manifest.get("deletedPaths") or ():
            rel_s = normalize_posix(str(rel))
            if rel_s and not (previous_root / rel_s).is_file() and (current_root / rel_s).is_file():
                pruned.add(rel_s)
    baseline_cfg = read_json(state_dir / "previous-export-baseline" / "baseline.json", default={})
    baseline_db = state_dir / "previous-export-baseline" / "state.sqlite3"
    if (
        isinstance(baseline_cfg, dict)
        and normalize_posix(str(baseline_cfg.get("previousExportRoot") or "")).lower() == prev_norm
        and baseline_db.is_file()
    ):
        with sqlite3.connect(baseline_db) as conn:
            for (rel_path,) in conn.execute("SELECT path FROM files"):
                rel_s = normalize_posix(str(rel_path))
                if rel_s and not (previous_root / rel_s).is_file() and (current_root / rel_s).is_file():
                    pruned.add(rel_s)
    return pruned


def _gameplay(layout, tables, localization, *, file_families=(), pruned_from: Path | None = None, pruned_paths: set[str] = frozenset()):
    records: dict[str, Any] = {}
    file_hashes: dict[Path, str] = {}
    for record_key, sources in entity_source_records(tables).items():
        for source, row in sources.items():
            _add(records, record_key, source, row, localization)
        # Serialized files are owned only by literal paths in admitted rows.
        for value in list(_values(records.get(record_key, {}))):
            if isinstance(value, str) and value.startswith("Data/Json/"):
                if value.split("/")[2] not in file_families:
                    continue
                path = layout.game_file(value)
                rel = path.relative_to(layout.root).as_posix()
                disk_path = path if path.is_file() else (pruned_from / rel if pruned_from is not None and rel in pruned_paths else None)
                if disk_path is not None and disk_path.is_file():
                    if disk_path not in file_hashes:
                        file_hashes[disk_path] = hashlib.sha256(disk_path.read_bytes()).hexdigest()
                    records[record_key][rel] = file_hashes[disk_path]
    for key, sources in item_source_records(tables).items():
        for source, row in sources.items():
            _add(records, key, source, row, localization)
    return records


def _map(layout, tables, localization, *, families=(), pruned_from: Path | None = None, pruned_paths: set[str] = frozenset()):
    records: dict[str, Any] = {}
    basic_rel = "game/Json/GameplayConfig/LevelBasicInfoTable.json"
    basic_path = layout.root / basic_rel
    if not basic_path.is_file() and pruned_from is not None and basic_rel in pruned_paths:
        basic_path = pruned_from / basic_rel
    basic = _read_object(basic_path)
    reg_rel = "game/Json/GameplayConfig/WorldEntityRegistry.json"
    registry_path = layout.root / reg_rel
    if not registry_path.is_file() and pruned_from is not None and reg_rel in pruned_paths:
        registry_path = pruned_from / reg_rel
    if not registry_path.is_file():
        raise ValueError(f"missing Map world registry: {registry_path}")
    from scripts.webui.map.build_map_recovery_data import _registry_by_level

    if any(not isinstance(row, dict) or "idNum" not in row for row in basic.values()):
        raise ValueError(f"missing Map level idNum: {basic_path}")
    registry = _registry_by_level(_read_object(registry_path),
                                 {key: int(row["idNum"]) for key, row in basic.items()})
    pruned_by_family_key: dict[tuple[str, str], list[str]] = {}
    if pruned_from is not None and pruned_paths:
        for rel in pruned_paths:
            parts = rel.split("/")
            if len(parts) >= 4 and parts[:2] == ["game", "Json"]:
                fam = parts[2]
                lvl = parts[3][:-5] if len(parts) == 4 and parts[3].endswith(".json") else parts[3]
                pruned_by_family_key.setdefault((fam, lvl), []).append(rel)
    for key, row in basic.items():
        _add(records, key, f"LevelBasicInfoTable/{key}", row, localization)
        records[key]["WorldEntityRegistry"] = _registry_records(registry.get(key, {}))
        for family in families:
            folder = layout.json_dir / family / key
            paths = sorted(folder.rglob("*")) if folder.is_dir() else [folder.with_suffix(".json")]
            seen_rels: set[str] = set()
            for path in paths:
                if path.is_file():
                    rel = path.relative_to(layout.root).as_posix()
                    seen_rels.add(rel)
                    records[key][rel] = hashlib.sha256(path.read_bytes()).hexdigest()
            if pruned_from is not None:
                for rel in sorted(pruned_by_family_key.get((family, key), ())):
                    if rel not in seen_rels:
                        fallback = pruned_from / rel
                        if fallback.is_file():
                            records[key][rel] = hashlib.sha256(fallback.read_bytes()).hexdigest()
    return records


def _registry_records(bucket):
    """Entity identities, including script slots, survive insertions/reordering."""
    result = {}
    for family, rows in bucket.items():
        entities = {}
        for identity, info in rows:
            key = (json.dumps(identity, sort_keys=True, separators=(',', ':'))
                   if isinstance(identity, dict) else str(identity))
            entities.setdefault(key, []).append(info)
        result[family] = {key: sorted(values, key=lambda value: json.dumps(value, sort_keys=True))
                          for key, values in entities.items()}
    return result


def _ignore_pool_renumbering(old: dict[str, Any], new: dict[str, Any], roots: list[Path]) -> int:
    """Treat linked payloads that only renumber StringPool indices as unchanged.

    Records fingerprint serialized files by their bytes. A pool rebuild moves
    indices without changing any string a payload names, so such a file keeps
    its previous fingerprint and neither marks its record modified nor lists
    itself as a changed source. Returns how many files were treated so.
    """

    verdicts: dict[str, bool] = {}
    for key in old.keys() & new.keys():
        before, after = old[key], new[key]
        if not isinstance(before, dict) or not isinstance(after, dict):
            continue
        for source in before.keys() & after.keys():
            if (not source.startswith("game/") or before[source] == after[source]
                    or not isinstance(before[source], str) or not isinstance(after[source], str)):
                continue
            if source not in verdicts:
                try:
                    payloads = [(root / source).read_bytes() for root in roots]
                except OSError:
                    payloads = None
                verdicts[source] = payloads is not None and pool_renumbering_only(
                    source, *payloads, old_root=roots[0], new_root=roots[1])
            if verdicts[source]:
                after[source] = before[source]
    return sum(verdicts.values())


def _ignore_unity_location_only(old: dict[str, Any], new: dict[str, Any], roots: list[Path]) -> int:
    """Treat cutscene Unity objects that differ only in VFS chunk location as unchanged.

    ``$animestudio`` records physical VFS ``*sourceOriginalPath`` and
    ``*sourceOffset`` metadata alongside the object's serialized payload. A
    chunk repack changes the row's raw SHA256 without altering any Unity field,
    PPtr target identity, or ``rawDataSha256``.
    """

    verdicts: dict[str, bool] = {}
    stores: list[Any] | None = None
    try:
        for key in old.keys() & new.keys():
            before, after = old[key], new[key]
            if not isinstance(before, dict) or not isinstance(after, dict):
                continue
            for source in before.keys() & after.keys():
                if not source.startswith(("MonoBehaviour/", "PlayableDirector/")):
                    continue
                old_digests, new_digests = before[source], after[source]
                if (
                    old_digests == new_digests
                    or not isinstance(old_digests, list)
                    or not isinstance(new_digests, list)
                    or len(old_digests) != len(new_digests)
                ):
                    continue
                if source not in verdicts:
                    if stores is None:
                        stores = [open_store_if_present(root) for root in roots]
                    if stores[0] is None or stores[1] is None:
                        verdicts[source] = False
                    else:
                        kind, object_name = source.split("/", 1)
                        stripped_sides: list[list[str] | None] = []
                        for store in stores:
                            rows = [
                                row
                                for row in store.rows(kind, f"{object_name}*.json")
                                if row.object_name == object_name
                            ]
                            if len(rows) != len(old_digests):
                                stripped_sides.append(None)
                                break
                            side_digests: list[str] = []
                            for row in rows:
                                stripped = unity_location_stripped_digest(store.read_bytes(kind, row.name))
                                side_digests.append(stripped or row.sha256)
                            side_digests.sort()
                            stripped_sides.append(side_digests)
                        verdicts[source] = (
                            len(stripped_sides) == 2
                            and stripped_sides[0] is not None
                            and stripped_sides[0] == stripped_sides[1]
                        )
                if verdicts[source]:
                    after[source] = before[source]
    finally:
        if stores is not None:
            for store in stores:
                if store is not None:
                    store.close()
    return sum(verdicts.values())


def _file_comparison(source: str, status: str, roots: list[Path]) -> dict[str, Any]:
    """Use the feed's bounded maintained readers for a changed linked file."""
    result: dict[str, Any] = {"path": source, "status": status}
    texts = []
    kinds = []
    for side, root in zip(("old", "new"), roots):
        path = root / source
        if not path.is_file():
            texts.append("")
            continue
        size = path.stat().st_size
        result[f"{side}_size"] = size
        if size > TEXT_DIFF_MAX_BYTES:
            result["text_diff_note"] = "binary_too_large"
            texts.append(None)
            continue
        text, kind = textual_form(source, path.read_bytes(), export_root=root)
        texts.append(text)
        kinds.append(kind)
    if kinds:
        result["text_kind"] = (TEXT_KIND_BINARY if TEXT_KIND_BINARY in kinds else
                               TEXT_KIND_DECODED_PARTIAL if TEXT_KIND_DECODED_PARTIAL in kinds else kinds[-1])
    diff, truncated = build_text_diff(*texts, fromfile=f"a/{source}", tofile=f"b/{source}")
    if diff:
        result.update(text_diff=diff, text_diff_truncated=truncated)
    elif "text_diff_note" not in result:
        result["text_diff_note"] = ("decoded_identical" if any(kind in
            (TEXT_KIND_DECODED_PARTIAL, TEXT_KIND_DECODED_WHOLE) for kind in kinds) else "binary_no_reader")
    return result


def build_page_updates(previous_root: Path, current_root: Path, *,
                       pages: tuple[str, ...] | None = None,
                       scan_entries: list[dict[str, Any]] | None = None,
                       state_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Return independently available, uncapped page sidecars for two exports."""
    selected = set(pages) if pages is not None else {'story', 'gameplay', 'map', 'reference', 'activities'}
    if selected - {'story', 'gameplay', 'map', 'reference', 'activities'}:
        raise ValueError(f'unknown update page selection: {sorted(selected)}')
    result = {}
    layouts = [ExportLayout(previous_root), ExportLayout(current_root)]
    pruned_paths = _pruned_previous_paths(previous_root, current_root, state_dir)
    tables = []
    diagnostics = []
    for idx, layout in enumerate(layouts):
        loaded = {}
        try:
            layout.require()
            for path in sorted(layout.table_dir.glob("*.json")):
                loaded[path.stem] = _read_object(path)
            if idx == 0 and pruned_paths:
                for rel in sorted(p for p in pruned_paths if p.startswith("game/Table/") and p.endswith(".json")):
                    stem = Path(rel).stem
                    if stem not in loaded:
                        loaded[stem] = _read_object(current_root / rel)
        except (OSError, ValueError, ExportLayoutError) as exc:
            diagnostics.append(str(exc))
        tables.append(loaded)
    languages = sorted({name for name in tables[0] if name.startswith("I18nTextTable_")}
                       & {name for name in tables[1] if name.startswith("I18nTextTable_")})
    localization = [{name.removeprefix("I18nTextTable_"): localize(side[name], side.get(HOTFIX_TABLE[:-5], {}), name.removeprefix("I18nTextTable_"))
                     for name in languages} for side in tables]
    # Optional inputs must exist on both sides, just like localization. An
    # incomplete optional lane must not turn an entire family into additions.
    common_tables = tables[0].keys() & tables[1].keys()
    tables = [{name: side[name] for name in common_tables} for side in tables]
    include_unity = all(layout.unity_store_path.is_file() for layout in layouts)
    prev_json_families = {path.name for path in layouts[0].json_dir.iterdir() if path.is_dir()} if layouts[0].json_dir.is_dir() else set()
    if pruned_paths:
        prev_json_families.update(p.split("/")[2] for p in pruned_paths if p.startswith("game/Json/") and len(p.split("/")) >= 4)
    file_families = prev_json_families & (
        {path.name for path in layouts[1].json_dir.iterdir() if path.is_dir()} if layouts[1].json_dir.is_dir() else set()
    )
    map_families = [name for name in ("LevelConfig", "LevelData", "LevelScriptData", "MapConfig")
                    if name in file_families]
    # Reuse only the completed comparison from this same two-export scan.
    # Missing/capped entries keep the direct-reader fallback below.
    file_comparisons = {
        (row["path"], row["status"]): {"text_kind": row.get("text_kind", TEXT_KIND_PLAIN), **{key: row[key] for key in (
            "path", "status", "old_size", "new_size", "text_kind", "text_diff",
            "text_diff_truncated", "text_diff_note") if key in row}}
        for row in scan_entries or []
        if row.get("domain") in ("game", "text") and str(row.get("path", "")).startswith("game/")
        and (row.get("text_diff") or row.get("text_diff_note"))
        and row.get("text_diff_note") != "binary_too_large"
    }
    for page, projector, required in (
        ("story", lambda layout, rows, text: _story(layout, rows, text, include_unity=include_unity), ("DialogTextTable", "TextTable")),
        ("gameplay", lambda layout, rows, text: _gameplay(
            layout, rows, text, file_families=file_families,
            pruned_from=current_root if layout is layouts[0] else None,
            pruned_paths=pruned_paths if layout is layouts[0] else frozenset(),
        ), (*GAMEPLAY_TABLES.values(), "ItemTable")),
        ("map", lambda layout, rows, text: _map(
            layout, rows, text, families=map_families,
            pruned_from=current_root if layout is layouts[0] else None,
            pruned_paths=pruned_paths if layout is layouts[0] else frozenset(),
        ), ()),
    ):
        if page not in selected:
            continue
        payload = {"schemaVersion": 3, "generated": int(time.time()),
                   "source": "export_source_record_diff", "page": page,
                   "previousSourceRoot": str(previous_root), "sourceRoot": str(current_root),
                   "comparedLanguages": [name.removeprefix("I18nTextTable_") for name in languages],
                   "available": False, "entries": [],
                   "totals": {"added": 0, "modified": 0, "deleted": 0, "changed": 0}}
        result[page] = payload
        if page == "map":
            payload["comparedFamilies"] = map_families
            payload["skippedFamilies"] = [name for name in ("LevelConfig", "LevelData", "LevelScriptData", "MapConfig")
                                          if name not in map_families]
        if page == 'gameplay':
            payload['ownershipPolicy'] = 'explicit-gameplay-sources-v1'
        try:
            page_tables = tables
            if diagnostics:
                raise ValueError("; ".join(diagnostics))
            if required:
                present = [name for name in required if tables[0].get(name) and tables[1].get(name)]
                if (page == "gameplay" and not present) or (page != "gameplay" and len(present) != len(required)):
                    raise ValueError(f"missing or empty primary {page} tables")
                if page == "gameplay":
                    payload["comparedKinds"] = [kind for kind, name in GAMEPLAY_TABLES.items() if name in present]
                    payload["skippedKinds"] = [kind for kind, name in GAMEPLAY_TABLES.items() if name not in present]
                    page_tables = [{name: rows for name, rows in side.items()
                                    if name not in required or name in present} for side in tables]
            old, new = [projector(layout, side, text) for layout, side, text in zip(layouts, page_tables, localization)]
            if not old or not new:
                raise ValueError(f"empty {page} source catalog")
            payload["poolRenumberedOnlyFiles"] = _ignore_pool_renumbering(
                old, new, [previous_root, current_root])
            if page == "story" and include_unity:
                payload["unityLocationOnlySources"] = _ignore_unity_location_only(
                    old, new, [previous_root, current_root])
            for key in sorted(old.keys() | new.keys()):
                status = "added" if key not in old else "deleted" if key not in new else "modified"
                if status == "modified" and old[key] == new[key]:
                    continue
                changes = source_changes(old.get(key), new.get(key))
                for change in changes:
                    source = change["source"]
                    if source.startswith("game/") and ".." not in Path(source).parts:
                        cache_key = (source, change["status"])
                        if cache_key not in file_comparisons:
                            file_comparisons[cache_key] = _file_comparison(source, change["status"],
                                                                         [previous_root, current_root])
                        change["file"] = file_comparisons[cache_key]
                payload["entries"].append({"id": key, "status": status, "changes": changes})
                payload["totals"][status] += 1
            payload["totals"]["changed"] = len(payload["entries"])
            payload["available"] = True
        except (OSError, ValueError, sqlite3.Error, UnityStoreError) as exc:
            payload.update(skipReason="missing_or_invalid_source_catalog", diagnostics=[str(exc)])
    if not selected & {'reference', 'activities'}:
        return result
    # Text exposes every table row, including its raw representation. Reuse
    # the collected tables and localization rather than scanning them again.
    reference = {"schemaVersion": 2, "generated": int(time.time()), "page": "reference",
                 "source": "export_source_record_diff", "previousSourceRoot": str(previous_root),
                 "sourceRoot": str(current_root), "available": not diagnostics,
                 "comparedLanguages": [name.removeprefix("I18nTextTable_") for name in languages],
                 "entries": [], "totals": {"added": 0, "modified": 0, "deleted": 0, "changed": 0}}
    if diagnostics:
        reference.update(skipReason="missing_or_invalid_source_catalog", diagnostics=diagnostics)
    else:
        for table in sorted(common_tables):
            if 'reference' not in selected and not is_activity_table(table):
                continue
            # A language missing on either side is already excluded above.
            old, new = tables[0][table], tables[1][table]
            for key in sorted(old.keys() | new.keys()):
                source = f"{table}/{key}"
                before = {source: {"record": old[key], "text": _localized(old[key], localization[0])}} if key in old else None
                after = {source: {"record": new[key], "text": _localized(new[key], localization[1])}} if key in new else None
                if before == after:
                    continue
                status = "added" if key not in old else "deleted" if key not in new else "modified"
                reference["entries"].append({"id": source, "status": status, "changes": source_changes(before, after)})
                reference["totals"][status] += 1
        reference["totals"]["changed"] = len(reference["entries"])
    if 'reference' in selected:
        result["reference"] = reference
    # Preserve supporting-row comparisons, then aggregate the page's admitted
    # sources under each root activity. Common-catalog gates still apply.
    activity_entries = [entry for entry in reference["entries"]
                        if is_activity_table(entry["id"].split("/", 1)[0])]
    if not diagnostics and 'activities' in selected:
        snapshots = []
        for rows, text in zip(tables, localization):
            snapshot = {}
            for identity, sources in activity_source_records(rows).items():
                for source, row in sources.items():
                    _add(snapshot, identity, source, row, text)
            snapshots.append(snapshot)
        # Keep individual supporting-row identities for Text/deep links, and
        # replace each activity's root comparison with its bounded page sources.
        activity_entries = [entry for entry in activity_entries if not entry['id'].startswith('ActivityTable/')]
        for identity in sorted(snapshots[0].keys() | snapshots[1].keys()):
            before, after = (snapshot.get(identity) for snapshot in snapshots)
            if before == after:
                continue
            status = 'added' if before is None else 'deleted' if after is None else 'modified'
            activity_entries.append({'id': identity, 'status': status, 'changes': source_changes(before, after)})
        activity_entries.sort(key=lambda entry: entry['id'])
    counts = Counter(entry["status"] for entry in activity_entries)
    activities = {**reference, "schemaVersion": 3, "page": "activities", "entries": activity_entries,
                  "totals": {**{status: counts[status] for status in ("added", "modified", "deleted")},
                             "changed": len(activity_entries)}}
    if "diagnostics" in reference:
        activities["diagnostics"] = list(reference["diagnostics"])
    if 'activities' in selected:
        result["activities"] = activities
    return result
