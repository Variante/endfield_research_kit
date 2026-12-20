"""On-demand AnimationClip decoding for the Assets model viewer.

Endfield clips keep their transform keys only in the ACL buffer
(``m_AclCompressedBuffer.TransformBufferData``); the store's ``.anim`` YAML
rows carry bindings and settings with empty curve lists. Decoding every clip
ahead of time would publish hundreds of megabytes, so ``serve.py`` decodes
one clip when the viewer asks for it:

1. ``ClipIndex`` maps each AnimationClip PathID to its AssetMap row (source
   ``.chk`` and offset) in a SQLite index under ``webui/data/_build/assets/``,
   rebuilt when either installed layer's AssetMap changes. ``Persistent`` rows
   override ``StreamingAssets`` rows with the same PathID.
2. ``decode_clip`` exports that one clip as AnimeStudio JSON, samples the ACL
   buffer with ``tools/endfield_acl_sampler`` and returns a compact binary.

Track ``i`` of the ACL buffer belongs to the ``i``-th Transform binding of
one attribute (``_acl_source_track_order``); a binding's ``path`` is the
CRC32 of the ``/``-joined Transform names below the Animator root, which the
viewer matches against the model's node paths. Values stay in Unity's
left-handed space; the viewer applies the same reflection the FBX export
uses. Channels whose value never changes are sent once as constants.

What this proves: the clip's decoded transform samples, bound to path CRCs.
It does not prove which controller state plays the clip on which model, and
humanoid (muscle) or float curves are not applied. Decoding needs the
installed game, the AnimeStudio CLI and the ACL sampler; without them the
endpoint reports why and the viewer shows the static pose.
"""

from __future__ import annotations

import base64
import json
import mmap
import sqlite3
import struct
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from scripts.game_data.cabmap import ROOT_MAPS, parse_cabmap, resolve_external_cab
from scripts.game_data.unity_prefab_acl import _acl_source_track_order, _find_acl_sampler
from scripts.repo_paths import REPO_ROOT
from scripts.source_paths import ExportLayout, configured_animestudio_cli
from scripts.webui.assets.humanoid_retarget import HUMANOID_FLOAT_COUNT, HumanRig, humanoid_float_frames

INDEX_SCHEMA = "endfield.assets-animation-clip-index.v2"
CACHE_SCHEMA = "endfield.assets-animation-clip.v3"
AVATAR_SCHEMA = "endfield.assets-animation-avatar.v1"
BUILD_DIR = REPO_ROOT / "webui/data/_build/assets"
_MAPS = (
    ("StreamingAssets", "endfield_streamingassets_assets.json"),
    ("Persistent", "endfield_persistent_assets.json"),
)
_INDEXED_TYPES = {"AnimationClip": "clips", "Animator": "animators"}
_LOCK = threading.Lock()


class AnimationClipError(Exception):
    """A clip cannot be decoded; the message says why."""


def _map_files(layout: ExportLayout) -> list[tuple[str, Path]]:
    files = []
    for layer, name in _MAPS:
        path = layout.asset_map_dir(layer) / name
        if path.is_file():
            files.append((layer, path))
    return files


def _fingerprint(files: list[tuple[str, Path]]) -> str:
    parts = []
    for layer, path in files:
        stat = path.stat()
        parts.append(f"{layer}:{stat.st_size}:{stat.st_mtime_ns}")
    return "|".join([INDEX_SCHEMA, *parts])


def _scan_map(path: Path, type_name: str):
    needle = f'"Type": "{type_name}"'.encode("utf-8")
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        pos = 0
        while True:
            idx = raw.find(needle, pos)
            if idx < 0:
                return
            pos = idx + len(needle)
            lo = raw.rfind(b"{", max(0, idx - 4096), idx)
            hi = raw.find(b"}", idx, idx + 4096)
            if lo < 0 or hi < 0:
                continue
            try:
                row = json.loads(raw[lo:hi + 1])
            except ValueError:
                continue
            if row.get("Type") == type_name:
                yield row


class ClipIndex:
    """PathID -> AssetMap row for every installed AnimationClip and Animator."""

    def __init__(self, layout: ExportLayout | None = None, path: Path | None = None) -> None:
        self.layout = layout or ExportLayout.configured()
        self.path = path or BUILD_DIR / "animation_clip_index.sqlite"

    def _connect(self) -> sqlite3.Connection:
        files = _map_files(self.layout)
        if not files:
            raise AnimationClipError("no AssetMap found under the export's meta/<layer>/asset_map")
        fingerprint = _fingerprint(files)
        with _LOCK:
            if self.path.is_file():
                con = sqlite3.connect(self.path, check_same_thread=False)
                try:
                    row = con.execute("select value from meta where key='fingerprint'").fetchone()
                except sqlite3.DatabaseError:
                    row = None
                if row and row[0] == fingerprint:
                    return con
                con.close()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.unlink(missing_ok=True)
            con = sqlite3.connect(tmp)
            con.execute("create table meta(key text primary key, value text)")
            for type_name, table in _INDEXED_TYPES.items():
                con.execute(
                    f"create table {table}(path_id integer primary key, name text, container text,"
                    " source text, offset integer, layer text)"
                )
                for layer, path in files:
                    con.executemany(
                        f"insert or replace into {table} values(?,?,?,?,?,?)",
                        (
                            (int(row["PathID"]), str(row.get("Name") or ""), str(row.get("Container") or ""),
                             str(row.get("Source") or ""), int(row.get("Offset") or 0), layer)
                            for row in _scan_map(path, type_name)
                        ),
                    )
            con.execute("create index clips_name on clips(name collate nocase)")
            con.execute("insert into meta values('fingerprint', ?)", (fingerprint,))
            con.commit()
            con.close()
            tmp.replace(self.path)
            return sqlite3.connect(self.path, check_same_thread=False)

    def lookup(self, path_id: int, table: str = "clips") -> dict[str, Any] | None:
        if table not in _INDEXED_TYPES.values():
            raise ValueError(table)
        con = self._connect()
        try:
            row = con.execute(
                f"select path_id, name, container, source, offset, layer from {table} where path_id=?", (path_id,)
            ).fetchone()
        finally:
            con.close()
        if row is None:
            return None
        return dict(zip(("pathId", "name", "container", "source", "offset", "layer"), row))

    def search(self, query: str, limit: int = 200) -> list[dict[str, Any]]:
        terms = [term for term in query.lower().split() if term]
        con = self._connect()
        try:
            sql = "select path_id, name, container from clips"
            if terms:
                sql += " where " + " and ".join("lower(name) like ?" for _ in terms)
            sql += " order by name collate nocase limit ?"
            rows = con.execute(sql, [f"%{term}%" for term in terms] + [int(limit)]).fetchall()
        finally:
            con.close()
        return [
            {"pathId": _path_id_hex(path_id), "name": name, "container": container}
            for path_id, name, container in rows
        ]


def _path_id_hex(path_id: int) -> str:
    return f"{path_id & 0xFFFFFFFFFFFFFFFF:016X}"


def parse_path_id(text: str) -> int:
    """Accept the 16-hex store suffix (``p`` optional) or a signed decimal PathID."""
    text = text.strip()
    if text[:1] in "pP" and len(text) == 17:
        text = text[1:]
    if len(text) == 16 and all(c in "0123456789abcdefABCDEF" for c in text):
        value = int(text, 16)
        return value - (1 << 64) if value >= 1 << 63 else value
    return int(text)


def _channels(frames: list[dict[str, Any]], track: int, key: str, width: int) -> list[list[float]]:
    out = []
    for frame in frames:
        value = frame["tracks"][track].get(key)
        out.append([float(v) for v in value] if value else [0.0] * width)
    return out


def encode_clip(
    meta: dict[str, Any], order: list[int], decoded: dict[str, Any], masks: dict[int, int] | None = None,
) -> bytes:
    """Pack sampled tracks as ``u32 header length + JSON header + float32 frames``.

    Each header track lists ``path`` (CRC32), ``mask`` (the channels the clip
    binds: 1 position, 2 rotation, 4 scale) and, per channel ``r``/``t``/``s``,
    either ``const`` values or the ``at`` float offset inside one frame of the
    animated block (``stride`` floats per frame).
    """
    frames = decoded["frames"]
    stride = 0
    tracks = []
    animated: list[tuple[int, str, int]] = []
    for index, path_crc in enumerate(order):
        entry: dict[str, Any] = {"path": path_crc, "mask": (masks or {}).get(path_crc, 7)}
        for key, name, width in (("r", "rotation", 4), ("t", "translation", 3), ("s", "scale", 3)):
            values = _channels(frames, index, name, width)
            first = values[0]
            if all(max(abs(a - b) for a, b in zip(v, first)) <= 1e-6 for v in values):
                entry[key] = {"const": first}
            else:
                entry[key] = {"at": stride}
                animated.append((index, name, width))
                stride += width
        tracks.append(entry)
    header = {
        "schema": CACHE_SCHEMA,
        **meta,
        "sampleRate": decoded.get("sample_rate"),
        "duration": decoded.get("duration"),
        "frames": len(frames),
        "hashOk": bool(decoded.get("hash_ok")),
        "stride": stride,
        "tracks": tracks,
    }
    body = bytearray()
    for frame in frames:
        values: list[float] = []
        for index, name, width in animated:
            value = frame["tracks"][index].get(name)
            values.extend(float(v) for v in value) if value else values.extend([0.0] * width)
        body += struct.pack(f"<{len(values)}f", *values)
    head = json.dumps(header, separators=(",", ":")).encode("utf-8")
    head += b" " * (-(len(head) + 4) % 4)
    return struct.pack("<I", len(head)) + head + bytes(body)


def _export_object(source: Path, offset: int, type_name: str, path_id: int, work: Path) -> dict[str, Any]:
    """Export one serialized object as AnimeStudio JSON from its bundle block."""
    cli = configured_animestudio_cli()
    if not Path(cli).is_file():
        raise AnimationClipError(f"AnimeStudio CLI not built: {cli}")
    if not source.is_file():
        raise AnimationClipError(f"installed source {source} is missing")
    tag = f"{type_name}_{_path_id_hex(path_id)}"
    filt = work / f"{tag}.filter.json"
    filt.write_text(json.dumps([{"Source": str(source), "Offset": offset}]), encoding="utf-8")
    out = work / tag
    result = subprocess.run(
        [str(cli), str(source), str(out), "--game", "ArknightsEndfield", "--silent",
         "--types", type_name, "--filter_data", str(filt),
         "--group_assets", "ByType", "--export_type", "JSON"],
        capture_output=True, text=True, timeout=600,
    )
    folder = out / type_name
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            doc = json.loads(path.read_bytes())
        except ValueError:
            continue
        if int((doc.get("$animestudio") or {}).get("pathId") or 0) == path_id:
            return doc
    raise AnimationClipError(f"AnimeStudio exported no {type_name} {_path_id_hex(path_id)} (exit {result.returncode})")


_CAB_MAPS: dict[str, tuple[str, dict[str, Any]]] = {}


def _cab_entry(layout: ExportLayout, root: str, cab: str):
    """``(installed path, offset, dependencies)`` of a CAB, preferring the referrer's root."""
    roots = [root] + [name for name in ROOT_MAPS if name != root]
    for name in roots:
        if name not in _CAB_MAPS:
            path = layout.cab_map_dir / ROOT_MAPS[name]
            if not path.is_file():
                continue
            base, entries = parse_cabmap(path.read_bytes())
            _CAB_MAPS[name] = (base, {entry.cab.lower(): entry for entry in entries})
        base, entries = _CAB_MAPS[name]
        entry = entries.get(cab.lower())
        if entry is not None:
            return Path(base) / entry.path, entry.offset, entry.dependencies
    return None


def load_avatar(model_path_id: int, *, index: ClipIndex | None = None, cache_dir: Path | None = None) -> dict[str, Any] | None:
    """The Avatar JSON bound by an Animator's ``m_Avatar``, or ``None`` when it has none.

    The Avatar normally sits in another CAB; the Animator's ``m_FileID`` indexes
    its CAB's ordered dependency list (`scripts.game_data.cabmap`).
    """
    index = index or ClipIndex()
    cache_dir = cache_dir or BUILD_DIR / "animation_avatars"
    row = index.lookup(model_path_id, table="animators")
    if row is None:
        raise AnimationClipError(f"Animator {_path_id_hex(model_path_id)} is not in the AssetMaps")
    cache = cache_dir / f"{_path_id_hex(model_path_id)}.json"
    if cache.is_file():
        cached = json.loads(cache.read_bytes())
        if cached.get("schema") == AVATAR_SCHEMA and cached.get("offset") == row["offset"]:
            return cached.get("avatar")
    with tempfile.TemporaryDirectory(prefix="assets_avatar_") as tmp:
        work = Path(tmp)
        animator = _export_object(Path(row["source"]), row["offset"], "Animator", model_path_id, work)
        ref = animator.get("m_Avatar") or {}
        avatar_id = int(ref.get("m_PathID") or 0)
        avatar = None
        if avatar_id:
            layout = index.layout
            source_cab = str((animator.get("$animestudio") or {}).get("sourceFile") or "")
            own = _cab_entry(layout, row["layer"], source_cab)
            if own is None:
                raise AnimationClipError(f"CAB {source_cab} is not in the CABMaps")
            file_id = int(ref.get("m_FileID") or 0)
            target_cab = source_cab if file_id == 0 else resolve_external_cab(own[2], file_id)
            target = _cab_entry(layout, row["layer"], target_cab or "") if target_cab else None
            if target is None:
                raise AnimationClipError(f"Avatar CAB for m_FileID {file_id} of {source_cab} is not resolved")
            avatar = _export_object(target[0], target[1], "Avatar", avatar_id, work)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"schema": AVATAR_SCHEMA, "offset": row["offset"], "avatar": avatar}), encoding="utf-8")
    return avatar


def _sample(sampler: Path, data: str, work: Path, name: str) -> dict[str, Any]:
    acl = work / f"{name}.acl"
    acl.write_bytes(base64.b64decode(data))
    out = work / f"{name}.json"
    sampled = subprocess.run([str(sampler), str(acl), str(out)], capture_output=True, text=True, timeout=600)
    if sampled.returncode != 0 or not out.is_file():
        raise AnimationClipError(f"ACL sampler failed: {sampled.stderr.strip()[:300]}")
    decoded = json.loads(out.read_bytes())
    if not decoded.get("ok") or not decoded.get("frames"):
        raise AnimationClipError("ACL sampler returned no frames")
    return decoded


def _humanoid_tracks(doc: dict[str, Any], avatar: dict[str, Any], sampler: Path, work: Path, times: list[float]):
    """Human bone tracks ``(path crc, mask, per-frame (t, q))`` sampled at ``times``."""
    acl = doc.get("m_AclCompressedBuffer") or {}
    data = acl.get("FloatBufferData")
    bindings = (doc.get("m_ClipBindingConstant") or {}).get("genericBindings") or []
    if not data or not humanoid_float_frames(bindings, int(acl.get("FloatCurveCount") or 0)):
        return []
    rig = HumanRig(avatar)
    floats = _sample(sampler, data, work, "humanoid")
    frames = floats["frames"]
    rate = float(floats.get("sample_rate") or 0) or 30.0
    posed = []
    for time in times:
        frame = frames[min(len(frames) - 1, max(0, round(time * rate)))]
        values = [float(track.get("value") or 0.0) for track in frame["tracks"][:HUMANOID_FLOAT_COUNT]]
        posed.append(rig.pose_frame(values))
    tracks = []
    for node, path_crc in enumerate(rig.paths):
        if node == 0:
            continue
        mask = 3 if node == rig.hips else 2
        tracks.append((path_crc, mask, [frame[node] for frame in posed]))
    return tracks


def decode_clip(
    path_id: int, *, model: int | None = None, index: ClipIndex | None = None, cache_dir: Path | None = None,
) -> bytes:
    """Decode one clip; with ``model`` (an Animator PathID) humanoid muscles drive its Avatar."""
    index = index or ClipIndex()
    cache_dir = cache_dir or BUILD_DIR / "animation_cache"
    row = index.lookup(path_id)
    if row is None:
        raise AnimationClipError(f"AnimationClip {_path_id_hex(path_id)} is not in the AssetMaps")
    source = Path(row["source"])
    avatar = load_avatar(model, index=index) if model is not None else None
    avatar_name = str((avatar or {}).get("m_Name") or "")
    avatar_id = int(((avatar or {}).get("$animestudio") or {}).get("pathId") or 0)
    suffix = f"_{_path_id_hex(avatar_id)}" if avatar_id else ""
    cache = cache_dir / f"{_path_id_hex(path_id)}{suffix}.bin"
    if cache.is_file():
        data = cache.read_bytes()
        if len(data) > 4:
            (size,) = struct.unpack_from("<I", data)
            try:
                head = json.loads(data[4:4 + size])
            except ValueError:
                head = {}
            if head.get("schema") == CACHE_SCHEMA and head.get("offset") == row["offset"] and head.get("source") == source.name:
                return data
    sampler = _find_acl_sampler()
    if sampler is None:
        raise AnimationClipError("ACL sampler not built (tools/endfield_acl_sampler/build.bat)")
    with tempfile.TemporaryDirectory(prefix="assets_anim_") as tmp:
        work = Path(tmp)
        doc = _export_object(source, row["offset"], "AnimationClip", path_id, work)
        buffer = str((doc.get("m_AclCompressedBuffer") or {}).get("TransformBufferData") or "")
        if not buffer:
            raise AnimationClipError("clip has no ACL transform buffer (curve-only clips are not decoded yet)")
        decoded = _sample(sampler, buffer, work, "transform")
        tracks = int(decoded.get("num_tracks") or 0)
        order = _acl_source_track_order(doc, tracks)
        if len(order) != tracks:
            raise AnimationClipError(f"{tracks} ACL tracks do not match the clip's Transform bindings")
        masks: dict[int, int] = {}
        bit = {1: 1, 2: 2, 3: 4}
        for binding in (doc.get("m_ClipBindingConstant") or {}).get("genericBindings") or []:
            if binding.get("typeID") in ("Transform", 4) and int(binding.get("attribute") or 0) in bit:
                crc = int(binding["path"]) & 0xFFFFFFFF
                masks[crc] = masks.get(crc, 0) | bit[int(binding["attribute"])]
        humanoid = []
        if avatar:
            times = [float(frame.get("time") or 0.0) for frame in decoded["frames"]]
            humanoid = _humanoid_tracks(doc, avatar, sampler, work, times)
        if humanoid:
            owned = {path for path, _, _ in humanoid}
            keep = [i for i, path in enumerate(order) if path not in owned]
            frames = decoded["frames"]
            for i, frame in enumerate(frames):
                kept = [frame["tracks"][k] for k in keep]
                for _, _, poses in humanoid:
                    t, q = poses[i]
                    kept.append({"rotation": q, "translation": t, "scale": [1.0, 1.0, 1.0]})
                frame["tracks"] = kept
            order = [order[k] for k in keep] + [path for path, _, _ in humanoid]
            for path, mask, _ in humanoid:
                masks[path] = mask
        settings = (doc.get("m_MuscleClip") or {})
        meta = {
            "name": row["name"],
            "pathId": _path_id_hex(path_id),
            "source": source.name,
            "offset": row["offset"],
            "loop": bool(settings.get("m_LoopTime")),
            "avatar": avatar_name or None,
            "humanoidTracks": len(humanoid),
        }
        data = encode_clip(meta, order, decoded, masks)
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp_cache = cache.with_suffix(".tmp")
    tmp_cache.write_bytes(data)
    tmp_cache.replace(cache)
    return data
