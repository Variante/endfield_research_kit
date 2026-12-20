"""Prefab and asset ownership for exported images, from serialized component references.

Table ownership (``table_asset_owners``) covers only the images a table names.
Activity backgrounds, achievement icons, AI-bark portraits and most other UI
art are reached instead from a prefab's ``UIImage``/``UIStateController``
fields, or from an environment or VFX asset's texture fields. This page
projection publishes those owners from
``scripts.game_data.bundle_image_references``, which states the evidence tiers
and what an owner does not prove.

Published sidecar ``webui/data/assets/prefab_owners.json``::

    {"schemaVersion": "prefabAssetOwners.v2", "evidence": ..., "counts": {...},
     "strings": ["<container path>", "<Script.field>", ...],
     "entries": {"<16-hex PathID>": {"owners": [[containerIndex, referenceIndex]],
                                       "ownerCount"?: n}}}

Container paths repeat across thousands of images, so both columns index
``strings``.

Only index images with a PathID no other indexed image shares are scanned, so
an external PPtr never picks one of two candidates. The MonoBehaviour scan
reads every exported component (minutes), so its result is cached under
``webui/data/_build/assets/`` keyed on the store file's size and mtime and on
the scanned PathID set; any change rebuilds it.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from scripts.common import WEBUI_BUILD_DIR
from scripts.game_data.bundle_image_references import owners_by_image, scan_image_references
from scripts.game_data.unity_store import UnityObjectStore, store_path

SCHEMA_VERSION = "prefabAssetOwners.v2"
CACHE_SCHEMA = "prefabImageReferences.v1"
MAX_OWNERS_PER_ASSET = 8
CACHE_PATH = WEBUI_BUILD_DIR / "assets" / "prefab_image_references.json"
_IMAGE_KINDS = ("Sprite", "Texture2D")


def _signed(hex_id: str) -> int:
    value = int(hex_id, 16)
    return value - (1 << 64) if value >= 1 << 63 else value


def _hex(path_id: int) -> str:
    return f"{path_id & ((1 << 64) - 1):016X}"


def indexed_images(entries) -> dict[int, str]:
    """Unique-PathID index images -> kind (``Sprite``/``Texture2D``)."""
    kinds: dict[int, str] = {}
    seen: Counter = Counter()
    for entry in entries:
        rel, pid = str(entry.get("r") or ""), entry.get("pid")
        if entry.get("k") != "image" or not pid:
            continue
        parts = rel.split("/")
        if len(parts) < 3 or parts[0] != "Unity" or parts[1] not in _IMAGE_KINDS:
            continue
        path_id = _signed(pid)
        seen[path_id] += 1
        kinds[path_id] = parts[1]
    return {path_id: kind for path_id, kind in kinds.items() if seen[path_id] == 1}


def sprite_sources(store: UnityObjectStore) -> dict[str, list[str]]:
    """Lower-case Sprite object name -> serialized files that hold one."""
    sources: dict[str, dict[str, None]] = defaultdict(dict)
    for row in store.iter_rows("Sprite"):
        if row.object_name and row.source_file:
            sources[row.object_name.lower()][row.source_file] = None
    return {name: list(files) for name, files in sources.items()}


def _cache_key(store_file: Path, images: dict[int, str]) -> dict:
    stat = store_file.stat()
    digest = hashlib.sha256(json.dumps(sorted(images.items())).encode()).hexdigest()
    return {"schema": CACHE_SCHEMA, "size": stat.st_size, "mtimeNs": stat.st_mtime_ns, "images": digest}


def image_owners(export_root: Path, images: dict[int, str], *, cache_path: Path = CACHE_PATH) -> dict[str, list[dict]]:
    """16-hex PathID -> owner rows, from the cache when its key still matches."""
    store_file = store_path(export_root)
    if not store_file.is_file() or not images:
        return {}
    key = _cache_key(store_file, images)
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if cached.get("key") == key:
            return cached["owners"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    with UnityObjectStore(store_file) as store:
        references = list(scan_image_references(store, images, sprite_sources(store)))
        found = owners_by_image(store, references)
    owners = {
        _hex(path_id): [{"container": c, "script": s, "field": f} for c, s, f in rows]
        for path_id, rows in sorted(found.items(), key=lambda item: _hex(item[0]))
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"key": key, "owners": owners}, separators=(",", ":")), encoding="utf-8")
    return owners


def build_prefab_asset_owner_payload(entries, export_root: Path, *, cache_path: Path = CACHE_PATH) -> dict:
    images = indexed_images(entries)
    owners = image_owners(export_root, images, cache_path=cache_path)
    strings: dict[str, int] = {}

    def index(value: str) -> int:
        return strings.setdefault(value, len(strings))

    published: dict[str, dict] = {}
    truncated = 0
    for pid, rows in owners.items():
        shown = rows[:MAX_OWNERS_PER_ASSET]
        entry: dict = {"owners": [
            [index(row["container"]), index(".".join(part for part in (row["script"], row["field"]) if part))]
            for row in shown
        ]}
        if len(rows) > MAX_OWNERS_PER_ASSET:
            entry["ownerCount"] = len(rows)
            truncated += 1
        published[pid] = entry
    return {
        "schemaVersion": SCHEMA_VERSION,
        "evidence": "serialized MonoBehaviour PPtr or UIImage imgRefPath, owned by its bundle container",
        "counts": {
            "scannedImages": len(images),
            "ownedImages": len(published),
            "truncatedImages": truncated,
        },
        "strings": list(strings),
        "entries": published,
    }


__all__ = [
    "MAX_OWNERS_PER_ASSET",
    "SCHEMA_VERSION",
    "build_prefab_asset_owner_payload",
    "image_owners",
    "indexed_images",
]
