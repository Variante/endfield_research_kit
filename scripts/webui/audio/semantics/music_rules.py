"""Recheck existing music paths before enriching only transition settings."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import io
import json
import re

from scripts.game_data import wwise_package as wp
from scripts.webui.audio.semantics import hirc_v150
from scripts.webui.audio.semantics.hirc_action_corpus import verified_packages


def _rules(previous, current, label):
    if len(previous) != len(current):
        raise ValueError(f"{label}: music node count changed, run a full HIRC refresh")
    for old, new in zip(previous, current):
        track = old.get("objectType") == 11
        field, extra = ("playlistItems", "timing") if track else ("transitionRules", "settings")
        if ({k: v for k, v in old.items() if k != field}
                != {k: v for k, v in new.items() if k != field}):
            raise ValueError(f"{label}: music node {old.get('objectId')} changed, run a full HIRC refresh")
        before, after = old.get(field, []), new.get(field, [])
        if len(before) != len(after):
            raise ValueError(f"{label}: {field} count changed at {old['objectId']}")
        for i, (a, b) in enumerate(zip(before, after)):
            if {k: v for k, v in a.items() if k != extra} != {k: v for k, v in b.items() if k != extra}:
                raise ValueError(f"{label}: {field} identities changed at {old['objectId']} row {i}")
            a[extra] = b[extra]


def enrich(layout, game, out, index, cli):
    """Stage changed Event shards in memory until all selected banks match."""
    targets = defaultdict(lambda: defaultdict(list))
    staged = {}
    def read(path):
        raw = path.read_bytes()
        doc = json.loads(raw)
        if (doc.get("language") != index["language"] or doc.get("schemaVersion") != index["schemaVersion"]
                or not isinstance(doc.get("events"), list)):
            raise ValueError(f"Invalid music Event publication: {path}")
        return doc, hashlib.sha256(raw).digest()

    if index["shards"].get("events") != "events.json":
        raise ValueError("Expected current Audio Event shards")
    summary = out / "events.json"
    catalog, digest = read(summary)
    buckets = defaultdict(dict)
    for e in catalog["events"]:
        if {"musicSwitchContainer", "musicRandomSequenceContainer"}.intersection(e.get("selectionContainerTypes") or ()):
            shard = e["detailShard"]
            if not re.fullmatch(r"event_details/[0-9a-f]{2}\.json", shard):
                raise ValueError("Unexpected Event shard name")
            buckets[shard][e["id"]] = e["hash"]
    del catalog
    for shard, wanted in buckets.items():
        path = out / shard
        doc, fingerprint = read(path)
        staged[path] = doc, fingerprint
        for event in doc["events"]:
            if event["id"] not in wanted:
                continue
            if wanted.pop(event["id"]) != event["hash"]:
                raise ValueError(f"Music Event mismatch in {path}")
            for row in event.get("evidence", []):
                if not row.get("musicNodeEvidence"):
                    continue
                prefix, layer, block, virtual = row["bank"].split("/", 3)
                if prefix != "vfs" or layer not in ("Persistent", "StreamingAssets") or row["bankVersion"] != 150:
                    raise ValueError(f"Expected v150 music bank at {row['bank']}")
                targets[layer, block, virtual][row["bankId"]].append((event, row))
        if wanted:
            raise ValueError(f"Missing music Event in {path}")
    seen = set()
    total = clips = 0
    for key, payload in verified_packages(layout, game, targets, layer_cli=cli):
        stream = io.BytesIO(payload)
        for entry in wp.read_header(stream, len(payload))["entries"]:
            if entry.sector != "banks" or entry.key not in targets[key]:
                continue
            if ((key, entry.key) in seen or
                    wp.read_bank_identity(stream, 0, len(payload), entry)["bankVersion"] != 150):
                raise ValueError(f"Ambiguous or unsupported music bank {key} / {entry.key}")
            seen.add((key, entry.key))
            raw = bytearray(wp.read_entry_bytes(stream, 0, len(payload), entry))
            wp.decrypt_vfs_bytes(raw, 0, len(raw), entry.key)
            objects = hirc_v150.parse_hirc_objects(raw)
            for event, evidence in targets[key][entry.key]:
                fresh = hirc_v150.traverse_hirc_event(event["hash"], objects, set(evidence["mediaIds"]))
                if fresh["actionIds"] != evidence["actionIds"]:
                    raise ValueError(f"Changed music actions at {event['id']}")
                _rules(evidence["musicNodeEvidence"], fresh["musicNodeEvidence"], event["id"])
                clips += sum(len(n["playlistItems"]) for n in fresh["musicNodeEvidence"] if n["objectType"] == 11)
                total += sum(len(n.get("transitionRules", [])) for n in fresh["musicNodeEvidence"])
    if not total or len(seen) != sum(map(len, targets.values())):
        raise ValueError("Missing music bank or empty transition scan")
    for path, expected in [(summary, digest), *((path, value[1]) for path, value in staged.items())]:
        if hashlib.sha256(path.read_bytes()).digest() != expected:
            raise ValueError(f"Audio publication changed: {path}")
    return {path: doc for path, (doc, _) in staged.items()}, {"banks": len(seen), "rules": total, "clips": clips}
