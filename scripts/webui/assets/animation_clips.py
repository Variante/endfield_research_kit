"""On-demand AnimationClip decoding for the Assets model viewer.

Most Endfield clips keep their transform keys in the ACL buffer
(``m_AclCompressedBuffer.TransformBufferData``); the rest (e.g. some cutscene
loops) keep classic streamed/dense/constant curves in ``m_MuscleClip``, read
by ``scripts.game_data.unity_muscle_clip``. The store's ``.anim`` YAML rows
carry bindings and settings with empty curve lists. Decoding every clip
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
``load_controller`` lists the clips of the controller the Animator
serializes (state names by CRC32 against ``m_TOSData``); it does not
evaluate parameters or transitions, so it does not prove which state plays
at runtime, and models whose controller is assigned at runtime (Timeline,
script) list none. Float curves are not applied. Decoding needs the
installed game, the AnimeStudio CLI and the ACL sampler; without them the
endpoint reports why and the viewer shows the static pose.
"""

from __future__ import annotations

import base64
import json
import math
import mmap
import sqlite3
import struct
import subprocess
import tempfile
import threading
import zlib
from pathlib import Path
from typing import Any

from scripts.game_data import hg_corrective_bone
from scripts.game_data.cabmap import ROOT_MAPS, parse_cabmap, resolve_external_cab
from scripts.game_data.unity_muscle_clip import MuscleClipError, curve_bindings, sample_curves
from scripts.game_data.unity_prefab_acl import _acl_source_track_order, _find_acl_sampler
from scripts.repo_paths import REPO_ROOT
from scripts.source_paths import ExportLayout, configured_animestudio_cli
from scripts.webui.assets import corrective_bones, runtime_controllers
from scripts.webui.assets.humanoid_retarget import HUMANOID_FLOAT_COUNT, HumanRig, humanoid_float_frames

INDEX_SCHEMA = "endfield.assets-animation-clip-index.v2"
CACHE_SCHEMA = "endfield.assets-animation-clip.v7"
CORRECTIVE_SCHEMA = "endfield.assets-animation-corrective.v1"
AVATAR_SCHEMA = "endfield.assets-animation-avatar.v1"
CONTROLLER_SCHEMA = "endfield.assets-animation-controller.v2"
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

    def count_container(self, container: str) -> int:
        """Number of Animators whose AssetMap container is ``container`` (case-insensitive)."""
        con = self._connect()
        try:
            return int(con.execute("select count(*) from animators where lower(container)=?", (container.lower(),)).fetchone()[0])
        finally:
            con.close()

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
        "hashOk": decoded.get("hash_ok"),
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


def _follow_pptr(layout: ExportLayout, layer: str, doc: dict[str, Any], ref: dict[str, Any]):
    """``(installed path, offset, cab)`` of the CAB a PPtr in ``doc`` points into.

    ``m_FileID`` 0 is the referrer's own CAB; otherwise it indexes that CAB's
    ordered dependency list (`scripts.game_data.cabmap`).
    """
    source_cab = str((doc.get("$animestudio") or {}).get("sourceFile") or "")
    own = _cab_entry(layout, layer, source_cab)
    if own is None:
        raise AnimationClipError(f"CAB {source_cab} is not in the CABMaps")
    file_id = int(ref.get("m_FileID") or 0)
    target_cab = source_cab if file_id == 0 else resolve_external_cab(own[2], file_id)
    target = _cab_entry(layout, layer, target_cab or "") if target_cab else None
    if target is None:
        raise AnimationClipError(f"CAB for m_FileID {file_id} of {source_cab} is not resolved")
    return target[0], target[1], target_cab


def _export_animator(index: ClipIndex, model_path_id: int, work: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    row = index.lookup(model_path_id, table="animators")
    if row is None:
        raise AnimationClipError(f"Animator {_path_id_hex(model_path_id)} is not in the AssetMaps")
    return row, _export_object(Path(row["source"]), row["offset"], "Animator", model_path_id, work)


def _cached(cache: Path, schema: str, offset: int):
    if cache.is_file():
        cached = json.loads(cache.read_bytes())
        if cached.get("schema") == schema and cached.get("offset") == offset:
            return cached
    return None


def _write_cache(cache: Path, payload: dict[str, Any]) -> None:
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload), encoding="utf-8")


def load_avatar(model_path_id: int, *, index: ClipIndex | None = None, cache_dir: Path | None = None) -> dict[str, Any] | None:
    """The Avatar JSON bound by an Animator's ``m_Avatar``, or ``None`` when it has none."""
    index = index or ClipIndex()
    cache_dir = cache_dir or BUILD_DIR / "animation_avatars"
    row = index.lookup(model_path_id, table="animators")
    if row is None:
        raise AnimationClipError(f"Animator {_path_id_hex(model_path_id)} is not in the AssetMaps")
    cache = cache_dir / f"{_path_id_hex(model_path_id)}.json"
    cached = _cached(cache, AVATAR_SCHEMA, row["offset"])
    if cached is not None:
        return cached.get("avatar")
    with tempfile.TemporaryDirectory(prefix="assets_avatar_") as tmp:
        work = Path(tmp)
        row, animator = _export_animator(index, model_path_id, work)
        ref = animator.get("m_Avatar") or {}
        avatar_id = int(ref.get("m_PathID") or 0)
        avatar = None
        if avatar_id:
            path, offset, _ = _follow_pptr(index.layout, row["layer"], animator, ref)
            avatar = _export_object(path, offset, "Avatar", avatar_id, work)
    _write_cache(cache, {"schema": AVATAR_SCHEMA, "offset": row["offset"], "avatar": avatar})
    return avatar


def _export_type_from_cabs(cabs: list[tuple[Path, int]], type_name: str, work: Path) -> list[dict[str, Any]]:
    """Every ``type_name`` object AnimeStudio decodes from the given CAB blocks."""
    cli = configured_animestudio_cli()
    if not Path(cli).is_file():
        raise AnimationClipError(f"AnimeStudio CLI not built: {cli}")
    filt = work / f"{type_name}.filter.json"
    filt.write_text(json.dumps([{"Source": str(path), "Offset": offset} for path, offset in cabs]), encoding="utf-8")
    out = work / f"{type_name}_deps"
    for source in sorted({path for path, _ in cabs}):
        subprocess.run(
            [str(cli), str(source), str(out), "--game", "ArknightsEndfield", "--silent",
             "--types", type_name, "--filter_data", str(filt),
             "--group_assets", "ByType", "--export_type", "JSON"],
            capture_output=True, text=True, timeout=600,
        )
    docs = []
    for path in sorted((out / type_name).glob("*.json")) if (out / type_name).is_dir() else []:
        try:
            docs.append(json.loads(path.read_bytes()))
        except ValueError:
            continue
    return docs


def load_corrective(model_path_id: int, avatar: dict[str, Any] | None, *, index: ClipIndex | None = None,
                    cache_dir: Path | None = None) -> dict[str, Any] | None:
    """The ``HGCorrectiveBoneData`` the model's prefab bundle loads with it, or ``None``.

    The serialized Animator has no field for it (the runtime attaches it), so
    the candidates are the corrective assets in the Animator's own CAB and its
    dependency CABs, i.e. what the prefab bundle preloads. One candidate whose
    every bone resolves uniquely in the Avatar's ``m_TOS`` is kept; zero or
    several leave the model without the corrective pass.
    """
    if not avatar or not isinstance(avatar.get("m_TOS"), dict):
        return None
    index = index or ClipIndex()
    cache_dir = cache_dir or BUILD_DIR / "animation_corrective"
    row = index.lookup(model_path_id, table="animators")
    if row is None:
        raise AnimationClipError(f"Animator {_path_id_hex(model_path_id)} is not in the AssetMaps")
    cache = cache_dir / f"{_path_id_hex(model_path_id)}.json"
    cached = _cached(cache, CORRECTIVE_SCHEMA, row["offset"])
    if cached is not None:
        return cached.get("corrective")
    with tempfile.TemporaryDirectory(prefix="assets_corrective_") as tmp:
        work = Path(tmp)
        row, animator = _export_animator(index, model_path_id, work)
        cab = str((animator.get("$animestudio") or {}).get("sourceFile") or "")
        own = _cab_entry(index.layout, row["layer"], cab)
        cabs = []
        if own is not None:
            cabs.append((own[0], own[1]))
            for file_id in range(1, len(own[2]) + 1):
                target = resolve_external_cab(own[2], file_id)
                entry = _cab_entry(index.layout, row["layer"], target) if target else None
                if entry is not None:
                    cabs.append((entry[0], entry[1]))
        docs = _export_type_from_cabs(cabs, hg_corrective_bone.TYPE_NAME, work) if cabs else []
    paths = list(avatar["m_TOS"].values())
    matches = []
    for doc in docs:
        try:
            data = hg_corrective_bone.parse(doc)
        except hg_corrective_bone.CorrectiveBoneDataError:
            continue
        if corrective_bones.resolve_paths(data, paths) is not None:
            matches.append(doc)
    corrective = matches[0] if len(matches) == 1 else None
    _write_cache(cache, {"schema": CORRECTIVE_SCHEMA, "offset": row["offset"], "corrective": corrective,
                         "candidates": len(docs), "matches": len(matches)})
    return corrective


def _corrective_tracks(doc: dict[str, Any], avatar: dict[str, Any], order: list[int], frames: list[dict[str, Any]],
                       rest: dict[int, list[float]]):
    """Driven bone tracks ``(path crc, mask, per-frame (t, q))`` from the posed drivers."""
    data = hg_corrective_bone.parse(doc)
    paths = corrective_bones.resolve_paths(data, avatar["m_TOS"].values())
    if not paths:
        return []
    crc = {name: zlib.crc32(path.encode("utf-8")) & 0xFFFFFFFF for name, path in paths.items()}
    slot = {path: k for k, path in enumerate(order)}
    per_frame = []
    for frame in frames:
        def local_rotation(name: str, frame=frame):
            k = slot.get(crc[name])
            if k is None:
                return rest.get(crc[name])
            return frame["tracks"][k].get("rotation") or rest.get(crc[name])
        per_frame.append(corrective_bones.solve(data, local_rotation))
    names = sorted(per_frame[0]) if per_frame else []
    tracks = []
    for name in names:
        poses = [pose[name] for pose in per_frame]
        tracks.append((crc[name], 3, poses))
    return tracks


def _avatar_rest_rotations(avatar: dict[str, Any]) -> dict[int, list[float]]:
    """Path crc -> the Avatar's default local rotation (``m_DefaultPose``)."""
    body = avatar.get("m_Avatar") or {}
    ids = (body.get("m_AvatarSkeleton") or {}).get("m_ID") or []
    pose = ((body.get("m_DefaultPose") or {}).get("m_X")) or []
    out = {}
    for crc, x in zip(ids, pose):
        q = x.get("q") or {}
        out[int(crc) & 0xFFFFFFFF] = [float(q.get(k) or 0.0) for k in ("X", "Y", "Z", "W")]
    return out


_NO_CLIP = 0xFFFFFFFF


def controller_states(controller: dict[str, Any], clip_ids: list[int]) -> list[dict[str, Any]]:
    """Every state of an AnimatorController with the clip PathIDs its motion plays.

    State and layer names are the ``m_TOSData`` strings whose CRC32 (Unity's
    ``Animator.StringToHash``) equals the stored hash; a hash without a match
    stays as hex. ``clip_ids[i]`` is the PathID of ``m_AnimationClips[i]``,
    already substituted for an override controller. A blend tree lists every
    leaf clip in node order.
    """
    names = {zlib.crc32(text.encode("utf-8")): text for text in controller.get("m_TOSData") or [] if isinstance(text, str)}

    def name(value: int) -> str:
        return names.get(int(value) & 0xFFFFFFFF) or f"0x{int(value) & 0xFFFFFFFF:08X}"

    constant = controller.get("m_Controller") or {}
    machines = [item.get("data") or item for item in constant.get("m_StateMachineArray") or []]
    states = []
    for layer_index, item in enumerate(constant.get("m_LayerArray") or []):
        layer = item.get("data") or item
        machine_index = int(layer.get("m_StateMachineIndex") or 0)
        if machine_index >= len(machines):
            continue
        machine = machines[machine_index]
        default = int(machine.get("m_DefaultState") or 0)
        for state_index, entry in enumerate(machine.get("m_StateConstantArray") or []):
            state = entry.get("data") or entry
            clips: list[int] = []
            for tree in state.get("m_BlendTreeConstantArray") or []:
                for node in (tree.get("data") or tree).get("m_NodeArray") or []:
                    clip = int((node.get("data") or node).get("m_ClipID", _NO_CLIP))
                    if clip != _NO_CLIP and clip < len(clip_ids) and clip_ids[clip] and clip_ids[clip] not in clips:
                        clips.append(clip_ids[clip])
            states.append({
                "layer": name(layer.get("m_Binding") or 0),
                "layerIndex": layer_index,
                "state": name(state.get("m_FullPathID") or 0),
                "default": state_index == default,
                "loop": bool(state.get("m_Loop")),
                "speed": float(state.get("m_Speed") or 0.0),
                "clips": clips,
            })
    return states


def load_controller(model_path_id: int, *, index: ClipIndex | None = None, cache_dir: Path | None = None) -> dict[str, Any]:
    """The controller an Animator's ``m_Controller`` binds and its states' clips.

    Follows an AnimatorOverrideController to its base controller and swaps
    each ``m_OriginalClip`` for its ``m_OverrideClip``. A null controller
    (Timeline- or script-driven models) takes the controller its entity
    template assigns at spawn (`scripts.webui.assets.runtime_controllers`,
    ``binding: "template"``) when that join is unique and current, else
    returns ``controller: None`` with ``runtimeReason`` when a template names
    the prefab. Parameters, transitions and later ``RuntimeAnimatorController``
    swaps are not evaluated.
    """
    index = index or ClipIndex()
    cache_dir = cache_dir or BUILD_DIR / "animation_controllers"
    row = index.lookup(model_path_id, table="animators")
    if row is None:
        raise AnimationClipError(f"Animator {_path_id_hex(model_path_id)} is not in the AssetMaps")
    cache = cache_dir / f"{_path_id_hex(model_path_id)}.json"
    cache_key = f"{row['offset']}:{_runtime_key(index)}"
    cached = _cached(cache, CONTROLLER_SCHEMA, cache_key)
    if cached is not None:
        return cached["result"]
    result: dict[str, Any] = {"controller": None, "override": None, "states": [], "clips": {}}
    with tempfile.TemporaryDirectory(prefix="assets_controller_") as tmp:
        work = Path(tmp)
        row, animator = _export_animator(index, model_path_id, work)
        ref = animator.get("m_Controller") or {}
        controller_id = int(ref.get("m_PathID") or 0)
        located = None
        if controller_id:
            path, offset, _ = _follow_pptr(index.layout, row["layer"], animator, ref)
            located = path, offset
            result["binding"] = "serialized"
        else:
            located = _runtime_controller(index, row, result)
            if located is not None:
                path, offset, controller_id = located
        if located is not None:
            overrides: dict[int, int] = {}
            try:
                controller = _export_object(path, offset, "AnimatorController", controller_id, work)
            except AnimationClipError:
                override = _export_object(path, offset, "AnimatorOverrideController", controller_id, work)
                result["override"] = override.get("m_Name")
                for pair in override.get("m_Clips") or []:
                    original = int((pair.get("m_OriginalClip") or {}).get("m_PathID") or 0)
                    replaced = int((pair.get("m_OverrideClip") or {}).get("m_PathID") or 0)
                    if original and replaced:
                        overrides[original] = replaced
                base_ref = override.get("m_Controller") or {}
                if not int(base_ref.get("m_PathID") or 0):
                    raise AnimationClipError(f"override controller {result['override']} has no base controller")
                base_path, base_offset, _ = _follow_pptr(index.layout, row["layer"], override, base_ref)
                controller = _export_object(base_path, base_offset, "AnimatorController", int(base_ref["m_PathID"]), work)
            result["controller"] = controller.get("m_Name")
            clip_ids = []
            for clip in controller.get("m_AnimationClips") or []:
                clip_id = int(clip.get("m_PathID") or 0)
                clip_ids.append(overrides.get(clip_id, clip_id))
            states = controller_states(controller, clip_ids)
            for state in states:
                for clip_id in state["clips"]:
                    key = _path_id_hex(clip_id)
                    if key not in result["clips"]:
                        found = index.lookup(clip_id)
                        result["clips"][key] = found["name"] if found else None
                state["clips"] = [_path_id_hex(clip_id) for clip_id in state["clips"]]
            result["states"] = states
    _write_cache(cache, {"schema": CONTROLLER_SCHEMA, "offset": cache_key, "result": result})
    return result


def _runtime_key(index: ClipIndex) -> str:
    key = runtime_controllers.input_key(index.layout)
    return key["inputs"] if key else "missing"


def _runtime_controller(index: ClipIndex, row: dict[str, Any], result: dict[str, Any]):
    """``(installed path, offset, PathID)`` of the controller the entity template assigns, else ``None``.

    Only an Animator that is the single Animator of its prefab container takes
    the template's controller; a missing, stale or ambiguous join leaves it
    unbound and records why in ``result["runtimeReason"]``.
    """
    container = str(row.get("container") or "").lower()
    entry = runtime_controllers.load_runtime_controllers(index.layout).get(container)
    if entry is None:
        return None
    result["templates"] = entry.get("templates") or []
    if entry.get("reason"):
        result["runtimeReason"] = entry["reason"]
        return None
    if index.count_container(container) != 1:
        result["runtimeReason"] = "the prefab holds more than one Animator"
        return None
    found = _cab_entry(index.layout, row["layer"], entry["cab"])
    if found is None:
        result["runtimeReason"] = f"{entry['cab']} is not in the CAB maps"
        return None
    result["binding"] = "template"
    result["controllerPath"] = entry["controller"]
    return found[0], found[1], int(entry["pathId"])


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


def _acl_muscle_values(doc: dict[str, Any], sampler: Path, work: Path, times: list[float]) -> list[list[float]] | None:
    """The 143 humanoid values per time from the ACL float buffer, or ``None``."""
    acl = doc.get("m_AclCompressedBuffer") or {}
    data = acl.get("FloatBufferData")
    bindings = (doc.get("m_ClipBindingConstant") or {}).get("genericBindings") or []
    if not data or not humanoid_float_frames(bindings, int(acl.get("FloatCurveCount") or 0)):
        return None
    floats = _sample(sampler, data, work, "humanoid")
    frames = floats["frames"]
    rate = float(floats.get("sample_rate") or 0) or 30.0
    values = []
    for time in times:
        frame = frames[min(len(frames) - 1, max(0, round(time * rate)))]
        values.append([float(track.get("value") or 0.0) for track in frame["tracks"][:HUMANOID_FLOAT_COUNT]])
    return values


def _humanoid_tracks(avatar: dict[str, Any], muscle_values: list[list[float]]):
    """Human bone tracks ``(path crc, mask, per-frame (t, q))`` posed from muscle values."""
    rig = HumanRig(avatar)
    posed = [rig.pose_frame(values) for values in muscle_values]
    tracks = []
    for node, path_crc in enumerate(rig.paths):
        if node == 0:
            continue
        mask = 3 if node == rig.hips else 2
        tracks.append((path_crc, mask, [frame[node] for frame in posed]))
    return tracks


def _euler_quaternion(degrees: list[float]) -> list[float]:
    """Unity ``Quaternion.Euler``: Z, then X, then Y (``qy * qx * qz``)."""
    hx, hy, hz = (math.radians(v) * 0.5 for v in degrees)
    cx, sx, cy, sy, cz, sz = math.cos(hx), math.sin(hx), math.cos(hy), math.sin(hy), math.cos(hz), math.sin(hz)
    return [
        cy * sx * cz + sy * cx * sz,
        sy * cx * cz - cy * sx * sz,
        cy * cx * sz - sy * sx * cz,
        cy * cx * cz + sy * sx * sz,
    ]


def _curve_clip(doc: dict[str, Any]):
    """Sample a clip without an ACL buffer from its ``m_MuscleClip`` curve blocks.

    Returns the ACL-shaped ``decoded`` dict, the Transform path order, the
    channel masks and the humanoid muscle values (``None`` for generic clips).
    """
    muscle = doc.get("m_MuscleClip") or {}
    bindings = (doc.get("m_ClipBindingConstant") or {}).get("genericBindings") or []
    rate = float(doc.get("m_SampleRate") or 0.0) or 30.0
    start = float(muscle.get("m_StartTime") or 0.0)
    stop = max(start, float(muscle.get("m_StopTime") or 0.0))
    count = max(1, round((stop - start) * rate) + 1)
    times = [min(start + i / rate, stop) for i in range(count)]
    curves = curve_bindings(bindings)
    rows = sample_curves(muscle, times)
    if rows and len(rows[0]) != len(curves):
        raise AnimationClipError(f"{len(rows[0])} clip curves do not match {len(curves)} binding curves")
    order: list[int] = []
    slots: dict[int, int] = {}
    masks: dict[int, int] = {}
    channel = {1: "translation", 2: "rotation", 3: "scale", 4: "euler"}
    bit = {1: 1, 2: 2, 3: 4, 4: 2}
    transform: list[tuple[int, int, str]] = []  # (slot, first curve, channel)
    muscle_curves: dict[int, int] = {}
    for curve, (binding_index, component) in enumerate(curves):
        if component:
            continue
        binding = bindings[binding_index]
        attribute = int(binding.get("attribute") or 0)
        if binding.get("typeID") in ("Transform", 4) and attribute in channel:
            crc = int(binding["path"]) & 0xFFFFFFFF
            if crc not in slots:
                slots[crc] = len(order)
                order.append(crc)
            masks[crc] = masks.get(crc, 0) | bit[attribute]
            transform.append((slots[crc], curve, channel[attribute]))
        elif binding.get("typeID") in ("Animator", 95) and not int(binding.get("path") or 0) and attribute < HUMANOID_FLOAT_COUNT:
            muscle_curves[attribute] = curve
    frames = []
    for index, row in enumerate(rows):
        tracks = [{"rotation": [0.0, 0.0, 0.0, 1.0], "translation": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]} for _ in order]
        for slot, first, name in transform:
            if name == "rotation":
                q = row[first:first + 4]
                norm = math.sqrt(sum(v * v for v in q)) or 1.0
                tracks[slot]["rotation"] = [v / norm for v in q]
            elif name == "euler":
                tracks[slot]["rotation"] = _euler_quaternion(row[first:first + 3])
            else:
                tracks[slot][name] = row[first:first + 3]
        frames.append({"index": index, "time": times[index] - start, "tracks": tracks})
    decoded = {"num_tracks": len(order), "sample_rate": rate, "duration": stop - start, "frames": frames}
    muscle_values = None
    if len(muscle_curves) == HUMANOID_FLOAT_COUNT:
        muscle_values = [[row[muscle_curves[i]] for i in range(HUMANOID_FLOAT_COUNT)] for row in rows]
    return decoded, order, masks, muscle_values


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
    with tempfile.TemporaryDirectory(prefix="assets_anim_") as tmp:
        work = Path(tmp)
        doc = _export_object(source, row["offset"], "AnimationClip", path_id, work)
        buffer = str((doc.get("m_AclCompressedBuffer") or {}).get("TransformBufferData") or "")
        if buffer:
            sampler = _find_acl_sampler()
            if sampler is None:
                raise AnimationClipError("ACL sampler not built (tools/endfield_acl_sampler/build.bat)")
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
            times = [float(frame.get("time") or 0.0) for frame in decoded["frames"]]
            muscle_values = _acl_muscle_values(doc, sampler, work, times) if avatar else None
        else:
            try:
                decoded, order, masks, muscle_values = _curve_clip(doc)
            except MuscleClipError as exc:
                raise AnimationClipError(f"clip curves: {exc}") from exc
            if not order and not muscle_values:
                raise AnimationClipError("clip has neither an ACL buffer nor Transform/humanoid curves")
        humanoid = _humanoid_tracks(avatar, muscle_values) if avatar and muscle_values else []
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
        corrective = load_corrective(model, avatar, index=index) if avatar and model is not None else None
        driven = _corrective_tracks(corrective, avatar, order, decoded["frames"], _avatar_rest_rotations(avatar)) if corrective else []
        if driven:
            owned = {path for path, _, _ in driven}
            keep = [i for i, path in enumerate(order) if path not in owned]
            for i, frame in enumerate(decoded["frames"]):
                kept = [frame["tracks"][k] for k in keep]
                for _, _, poses in driven:
                    t, q = poses[i]
                    kept.append({"rotation": q, "translation": t, "scale": [1.0, 1.0, 1.0]})
                frame["tracks"] = kept
            order = [order[k] for k in keep] + [path for path, _, _ in driven]
            for path, mask, _ in driven:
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
            "correctiveTracks": len(driven),
        }
        data = encode_clip(meta, order, decoded, masks)
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp_cache = cache.with_suffix(".tmp")
    tmp_cache.write_bytes(data)
    tmp_cache.replace(cache)
    return data
