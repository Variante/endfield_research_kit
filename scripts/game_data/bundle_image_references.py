"""Exported images that MonoBehaviours reference, with the bundle asset that holds each reference.

Sprites and textures that no table names are still reached from prefabs and
ScriptableObject assets: a UI ``Image`` component's ``m_Sprite``, a state
controller's sprite set, an environment volume's cloud texture. Those
references are serialized PPtrs inside exported MonoBehaviour documents, so the
owner is read, not inferred:

* **reference** -- every ``{m_FileID, m_PathID}`` PPtr anywhere in a
  MonoBehaviour document whose PathID is an exported image's PathID. A
  ``m_FileID`` 0 PPtr is in the component's own serialized file. An external
  PPtr names its file only through the serialized file's externals list,
  which the exporter does not write, so it is matched by PathID and only when
  exactly one exported image carries that PathID (the caller passes unique
  PathIDs only). Sprite PathIDs are unique across the exported corpus.
* **path reference** -- Hypergryph's ``UIImage`` can name its sprite by asset
  path instead (``imgUsePathReference`` 1, ``imgRefPath``). The path resolves
  through the ``m_Container`` of the bundle that ships it: the container key
  equals the lower-cased path and its ``asset`` PPtr is the object. Only
  ``m_FileID`` 0 container assets in that bundle are accepted; when the
  container lists the sprite and its texture under the same path the Sprite
  is kept, because the field is sprite-typed.
* **owner** -- the asset the component belongs to, from the ``AssetBundle``
  object in the component's serialized file: its single container entry, or
  else every container whose preload window (``preloadIndex``,
  ``preloadSize`` into ``m_PreloadTable``) lists the component as an
  ``m_FileID`` 0 entry. A component no container claims gets no owner.

Evidence tier: ``direct`` for an own-file PPtr, the path reference and the
container membership; ``direct`` on the unique-PathID condition for an
external PPtr. An owner says the serialized asset references the image. It
does not say that the reference is shown at runtime: a state controller's
alternate sprite, an inactive GameObject or a Lua override can keep it
hidden.

Inputs are the export's ``Unity.sqlite`` (MonoBehaviour, AssetBundle,
MonoScript rows). A missing store yields nothing.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterable, Iterator, Mapping

from scripts.game_data.unity_store import UnityObjectStore

MONOBEHAVIOUR_TYPE = "MonoBehaviour"
BUNDLE_TYPE = "AssetBundle"
SCRIPT_TYPE = "MonoScript"
SPRITE_KIND = "Sprite"

_PATH_ID = re.compile(rb'"m_PathID":\s*(-?\d+)')
_IMG_REF_PATH = re.compile(rb'"imgRefPath":\s*"([^"]+)"')


@dataclass(frozen=True)
class ImageReference:
    """One component field that references one exported image."""

    image_path_id: int
    component_cab: str
    component_path_id: int
    script_path_id: int | None
    field: str
    via: str  # "pptr" or "path"


@dataclass(frozen=True)
class BundleContainer:
    path: str
    asset_file_id: int
    asset_path_id: int
    members: frozenset[int]  # m_FileID 0 PathIDs in its preload window, plus its own asset


def bundle_containers(document: Mapping) -> list[BundleContainer]:
    """``m_Container`` entries of one AssetBundle document."""
    preload = document.get("m_PreloadTable") or []
    out: list[BundleContainer] = []
    for item in document.get("m_Container") or []:
        path = item.get("Key", item.get("first"))
        value = item.get("Value", item.get("second")) or {}
        asset = value.get("asset") or {}
        if not isinstance(path, str):
            continue
        start, size = int(value.get("preloadIndex") or 0), int(value.get("preloadSize") or 0)
        members = {int(p.get("m_PathID") or 0) for p in preload[start:start + size] if p.get("m_FileID") == 0}
        file_id, path_id = int(asset.get("m_FileID") or 0), int(asset.get("m_PathID") or 0)
        if file_id == 0 and path_id:
            members.add(path_id)
        out.append(BundleContainer(path, file_id, path_id, frozenset(members)))
    return out


def container_owners(containers: list[BundleContainer], component_path_id: int) -> list[str]:
    """Container paths that own a component of the bundle's own file."""
    if len(containers) == 1:
        return [containers[0].path]
    return [c.path for c in containers if component_path_id in c.members]


def _pptr_fields(node, key: str, wanted: Mapping[int, str], out: list[tuple[str, int]]) -> None:
    if isinstance(node, dict):
        if "m_PathID" in node and "m_FileID" in node:
            path_id = node.get("m_PathID")
            if path_id in wanted:
                out.append((key, path_id))
            return
        for name, value in node.items():
            if name != "$animestudio":
                _pptr_fields(value, name, wanted, out)
    elif isinstance(node, list):
        for value in node:
            _pptr_fields(value, key, wanted, out)


class BundleIndex:
    """AssetBundle containers per serialized file, read on demand."""

    def __init__(self, store: UnityObjectStore) -> None:
        self.store = store
        self._cache: dict[str, list[BundleContainer]] = {}

    def containers(self, cab: str) -> list[BundleContainer]:
        found = self._cache.get(cab)
        if found is None:
            found = []
            for row in self.store.iter_rows_by_source_file(cab, BUNDLE_TYPE):
                document = self.store.read_json(BUNDLE_TYPE, row.name, None)
                if isinstance(document, dict):
                    found.extend(bundle_containers(document))
            self._cache[cab] = found
        return found


def scan_image_references(
    store: UnityObjectStore,
    images: Mapping[int, str],
    image_sources: Mapping[str, Iterable[str]] | None = None,
) -> Iterator[ImageReference]:
    """Every MonoBehaviour field that references an image in ``images``.

    ``images`` maps a unique exported-image PathID to its kind (``Sprite``,
    ``Texture2D``). ``image_sources`` maps a lower-case file name stem to the
    serialized files that hold images with that stem; it is what lets an
    ``imgRefPath`` reach the bundle whose container names the path.
    """
    bundles = BundleIndex(store)
    sources = image_sources or {}
    for row, data in store.iter_documents(MONOBEHAVIOUR_TYPE):
        hits = [int(m) for m in _PATH_ID.findall(data) if int(m) in images]
        ref_path = _IMG_REF_PATH.search(data)
        if not hits and not ref_path:
            continue
        document = json.loads(data)
        if row.path_id is None or not row.source_file:
            continue
        fields: list[tuple[str, int]] = []
        if hits:
            _pptr_fields(document, "", images, fields)
        for field, path_id in dict.fromkeys(fields):
            yield ImageReference(path_id, row.source_file, row.path_id, row.script_path_id, field, "pptr")
        path = document.get("imgRefPath") if document.get("imgUsePathReference") == 1 else None
        if isinstance(path, str) and path:
            for path_id in resolve_asset_path(bundles, sources, images, path):
                yield ImageReference(path_id, row.source_file, row.path_id, row.script_path_id, "imgRefPath", "path")


def resolve_asset_path(
    bundles: BundleIndex, sources: Mapping[str, Iterable[str]], images: Mapping[int, str], path: str,
) -> list[int]:
    """Exported images a bundle container lists under ``path``; Sprites win over their textures."""
    key = path.lower()
    found: list[int] = []
    for cab in sources.get(PurePosixPath(key).stem, ()):
        for container in bundles.containers(cab):
            if container.path.lower() == key and container.asset_file_id == 0 and container.asset_path_id in images:
                found.append(container.asset_path_id)
    found = list(dict.fromkeys(found))
    sprites = [path_id for path_id in found if images[path_id] == SPRITE_KIND]
    return sprites or found


def owners_by_image(store: UnityObjectStore, references: Iterable[ImageReference]) -> dict[int, dict[tuple[str, str, str], None]]:
    """Image PathID -> ordered ``(owner container, script name, field)`` keys."""
    bundles = BundleIndex(store)
    scripts = {row.path_id: (row.object_name or row.stem.rsplit("_p", 1)[0]) for row in store.iter_rows(SCRIPT_TYPE)}
    owners: dict[int, dict[tuple[str, str, str], None]] = defaultdict(dict)
    for ref in references:
        script = scripts.get(ref.script_path_id, "") if ref.script_path_id is not None else ""
        for owner in container_owners(bundles.containers(ref.component_cab), ref.component_path_id):
            owners[ref.image_path_id][(owner, script, ref.field)] = None
    return owners
