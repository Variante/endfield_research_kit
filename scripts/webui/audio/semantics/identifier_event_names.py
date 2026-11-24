"""Wwise Event names recovered from authored identifiers outside the audio grammar.

Three shipped identifier families spell Events without carrying an audio
member, so the table and payload collectors never offered them:

* ``Json/NPC/MontageJson/hashMapPath.Json`` maps NPC animation hashes to
  ``<fbx path>##<clip name>``.  Animation-event sound hooks post an Event named
  exactly after the clip (``A_npc_animal_machinespirit_a_attack_01``), so every
  clip name is offered to the HIRC pass (``collect_montage_clip_event_names``).
* ``EnvTalkTable`` keys are ambient-talk ids.  A row whose ``audio`` member is
  empty can still have an Event spelled after the id
  (``envTalk_map01_lv005_24``), so every id is offered
  (``collect_env_talk_id_event_names``).
* The JsonData ``StringPool`` holds whole decoded strings.  The grammar-gated
  pool collector in ``authored_payload_event_names`` deliberately refuses
  entries outside ``au_``/``bark_``/``radio_``/``vo_`` because an unprefixed
  sweep of ~2.8e5 entries expects about one coincidental Event-id preimage.
  ``collect_string_pool_sibling_wwise_event_aliases`` promotes such an entry
  only with a second, structural witness: another pool entry of the same stem
  (``play_X``/``stop_X``, or the same name minus its last ``_`` token) must
  also hash to a current Event, and the two Events' root actions must act on
  the same object id (play/stop target) or the same State/Switch group.  A
  chance preimage would need a second independent 32-bit coincidence on a
  sibling spelling plus a shared HIRC target, so the pair is the proof; a
  single unpaired entry (``Stop``, ``lt:p:...`` markers) stays unpromoted.

Promotion is always an exact ``AudioHashGenerator`` value equal to a current
HIRC Event object id.  Tier: the spelling is ``exact``; the montage and
EnvTalk identifiers are identifier maps, not audio consumers, and the pool
member holding the index is not read, so caller, trigger, posting, execution
and audibility stay unresolved (``identityOnlyNoAudioConsumer``).
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from scripts.game_data.string_pool import StringPoolDecodeError, export_string_pool
from scripts.source_paths import ExportLayout
from scripts.webui.audio.semantics.context_utils import display_path, load_json_strict
from scripts.webui.audio.semantics.identifiers import (
    MANAGED_AUDIO_LITERAL_RE,
    audio_hash_generator_compute,
)

MONTAGE_HASH_MAP_RELATIVE = Path("Json") / "NPC" / "MontageJson" / "hashMapPath.Json"
ENV_TALK_TABLE_RELATIVE = Path("Table") / "EnvTalkTable.json"
UNNAMED_EVENT_STATUS = "wwiseObjectWithoutRecoveredTriggerName"
SIBLING_NAME_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)+$")
STATE_OPERATIONS = frozenset({"setState", "setSwitch"})

IDENTIFIER_EVIDENCE_BOUNDARY = (
    "An authored identifier is an Event-name candidate only; it names an Event "
    "exactly when its hash equals a current HIRC Event object id. The source is "
    "an identifier map, not an audio consumer, so no caller, trigger, posting, "
    "execution or audibility follows."
)


def _audit(source: str, path: Path, status: str, candidates: set[str], **extra: Any) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "source": source,
        "path": display_path(path),
        "status": status,
        "candidateCount": len(candidates),
        "evidenceBoundary": IDENTIFIER_EVIDENCE_BOUNDARY,
        **extra,
    }


def collect_montage_clip_event_names(export_root: Path) -> tuple[set[str], dict[str, Any]]:
    """Return every NPC montage clip name (the text after ``##``), lowercased."""

    path = ExportLayout(export_root).game / MONTAGE_HASH_MAP_RELATIVE
    payload = load_json_strict(path, None) if path.is_file() else None
    rows = payload.get("array") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return set(), _audit("npcMontageClipName", path, "absent" if payload is None else "unexpectedShape", set())
    names: set[str] = set()
    for row in rows:
        value = row.get("path") if isinstance(row, dict) else None
        if isinstance(value, str) and "##" in value:
            clip = value.split("##", 1)[1].strip()
            if clip:
                names.add(clip.lower())
    return names, _audit("npcMontageClipName", path, "read", names, rows=len(rows))


def collect_env_talk_id_event_names(export_root: Path) -> tuple[set[str], dict[str, Any]]:
    """Return every EnvTalk id (table key and ``envTalkId`` members), lowercased."""

    path = ExportLayout(export_root).game / ENV_TALK_TABLE_RELATIVE
    payload = load_json_strict(path, None) if path.is_file() else None
    if not isinstance(payload, dict):
        return set(), _audit("envTalkIdentifier", path, "absent" if payload is None else "unexpectedShape", set())
    names: set[str] = set()
    for key, row in payload.items():
        values = [key]
        if isinstance(row, dict):
            values.append(row.get("envTalkId"))
            for item in row.get("envTalkDataList") or ():
                if isinstance(item, dict):
                    values.append(item.get("envTalkId"))
        names.update(value.strip().lower() for value in values if isinstance(value, str) and value.strip())
    return names, _audit("envTalkIdentifier", path, "read", names, rows=len(payload))


def sibling_stem(name: str) -> str | None:
    """Return the pairing stem: ``X`` for ``play_X``/``stop_X``, else the name minus its last token."""

    for prefix in ("play_", "stop_"):
        if name.startswith(prefix) and len(name) > len(prefix):
            return "pair:" + name[len(prefix):]
    stem = name.rsplit("_", 1)[0]
    return "stem:" + stem if stem and stem != name else None


def root_action_keys(row: dict[str, Any]) -> set[tuple[str, int]]:
    """Object ids a root Event action acts on: the State/Switch group, else the target."""

    keys: set[tuple[str, int]] = set()
    for action in row.get("actionEvidence") or ():
        if not isinstance(action, dict) or not action.get("isRootEventAction"):
            continue
        if action.get("operation") in STATE_OPERATIONS:
            value, kind = action.get("groupId"), "group"
        else:
            value, kind = action.get("targetId"), "target"
        if isinstance(value, int) and value:
            keys.add((kind, value & 0xFFFFFFFF))
    return keys


def string_pool_sibling_aliases(
    entries: Iterable[str],
    wwise_event_inventory: list[dict[str, Any]],
    *,
    pool_path: str,
) -> list[dict[str, Any]]:
    """Promote out-of-grammar pool entries proven by a sibling Event pair."""

    events: dict[int, dict[str, Any]] = {}
    for row in wwise_event_inventory:
        if isinstance(row, dict) and isinstance(row.get("eventHash"), int):
            events.setdefault(int(row["eventHash"]) & 0xFFFFFFFF, row)
    hits: dict[str, int] = {}
    for value in entries:
        if not isinstance(value, str):
            continue
        name = value.strip().lower()
        if not SIBLING_NAME_RE.fullmatch(name) or MANAGED_AUDIO_LITERAL_RE.fullmatch(name):
            continue
        event_hash = audio_hash_generator_compute(name)
        if event_hash in events:
            hits[name] = event_hash
    by_stem: dict[str, list[str]] = defaultdict(list)
    for name in hits:
        stem = sibling_stem(name)
        if stem:
            by_stem[stem].append(name)
    rows: list[dict[str, Any]] = []
    for name, event_hash in hits.items():
        if events[event_hash].get("eventIdentityStatus") != UNNAMED_EVENT_STATUS:
            continue
        keys = root_action_keys(events[event_hash])
        proofs = []
        for sibling in sorted(by_stem.get(sibling_stem(name) or "", ())):
            sibling_hash = hits[sibling]
            if sibling == name or sibling_hash == event_hash:
                continue
            shared = keys & root_action_keys(events[sibling_hash])
            if shared:
                proofs.append({
                    "siblingName": sibling,
                    "siblingEventHash": sibling_hash,
                    "sharedRootActionObjects": [
                        {"kind": kind, "id": value} for kind, value in sorted(shared)
                    ],
                })
        if not proofs:
            continue
        rows.append({
            "eventHash": event_hash,
            "eventHashHex": f"0x{event_hash:08x}",
            "name": name,
            "evidence": "stringPoolEntryHashEqualsCurrentWwiseEventIdWithSiblingEventSharingRootActionObject",
            "siblingProofs": proofs,
            "stringPool": pool_path,
            "playbackPlacementStatus": "identityOnlyNoAudioConsumer",
        })
    rows.sort(key=lambda row: (row["name"], row["eventHash"]))
    return rows


def collect_string_pool_sibling_wwise_event_aliases(
    export_root: Path,
    wwise_event_inventory: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Read the exact StringPool and return sibling-proven Event aliases.

    An absent pool or a pool that fails exact framing contributes nothing.
    """

    json_dir = ExportLayout(export_root).game / "Json"
    try:
        pool = export_string_pool(json_dir)
    except StringPoolDecodeError:
        return []
    if pool is None:
        return []
    entries = (pool.resolve(index) for index in range(len(pool)))
    return string_pool_sibling_aliases(
        entries, wwise_event_inventory, pool_path=display_path(json_dir / "StringPool")
    )
