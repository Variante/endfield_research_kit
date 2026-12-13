"""Follow exact managed-reference template -> ability system -> skill links."""
from __future__ import annotations

from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

from scripts.game_data.extraction.animestudio_index_io import (
    is_effective_row, published_object_index_path,
)
from scripts.game_data.extraction.unity_overlay import effective_chunk_slot_keys
from scripts.game_data.monobehaviour import enemy_template
from scripts.game_data.unity_store import open_store_if_present
from scripts.source_paths import INSTALLED_LAYERS
from scripts.webui.audio.semantics import voice_playlists

CONFIG = "Beyond.Gameplay.TemplateDataConfig"
REF = re.compile(r"\$\.references\.RefIds\[\d+\]")
SKILL = re.compile(
    r"(?:allActiveSkillId|allNormalAttackId|allPassiveSkillId|normalAttackList|enabledBreakingNormalAttacks)"
    r"\[\d+\]|(?:normalSkillId|ultimateSkillId|dodgeSkillId|comboSkillId|plungingAttack(?:Start|End)Id)"
)
ROOTS = {"CharacterTemplateData", "AbilityEntityTemplateData"}


def _template(row, store=None):
    if (row.get("type") != "MonoBehaviour"
            or row.get("fieldsStatus") != "decoded" or row.get("decodeStatus") != "decoded"
            or (row.get("script") or {}).get("assembly") != "Gameplay.Beyond.dll"
            or (row.get("script") or {}).get("fullName") != CONFIG):
        return
    fields = {}
    for entry in row.get("fields") or ():
        if not isinstance(entry, list) or len(entry) < 3:
            return
        path, kind, value = entry[:3]
        if path in fields:
            return
        fields[path] = value
    if row.get("fieldsTruncated"):
        if fields.get("$.references.RefIds[0].type.class") != "EnemyTemplateData":
            return
        print(f"Voice template {row.get('name')}: truncated index, checking Unity references", file=sys.stderr)
        if store is None:
            return
        enemy_template.complete_references(row, fields, store)
    ids = {}
    for path, value in fields.items():
        if path.endswith(".rid") and REF.fullmatch(path[:-4]) and type(value) is int and value > 0:
            if value in ids:
                return
            ids[value] = path[:-4]

    def exact(prefix, namespace, name):
        return (fields.get(prefix + ".type.class") == name
                and fields.get(prefix + ".type.ns") == namespace
                and fields.get(prefix + ".type.asm") == "Gameplay.Beyond"
                and fields.get(prefix + ".data.layout") == namespace + "." + name
                and fields.get(prefix + ".data.$decoded") is True
                and fields.get(prefix + ".data.exactTypeTreeDecoded") is True
                and not fields.get(prefix + ".data.$inferred"))

    rid = fields.get("$.data.rid")
    root = ids.get(rid) if type(rid) is int else None
    if not root:
        return
    cls = fields.get(root + ".type.class")
    if cls == "EnemyTemplateData" and fields.get(root + ".data.$inferred") is True:
        if (fields.get(root + ".type.ns") != "Beyond.Gameplay"
                or fields.get(root + ".type.asm") != "Gameplay.Beyond"
                or fields.get("$.references.version") != 2
                or fields.get("$.references.count") != len(ids)):
            return
        owner, references = enemy_template.component_span(fields, root)
        if rid in references or not all(i in ids for i in references):
            return
    else:
        owner = fields.get(root + ".data.id")
        if (cls not in ROOTS or not exact(root, "Beyond.Gameplay", cls)
                or not isinstance(owner, str) or not owner):
            return
        component = re.compile(re.escape(root) + r"\.data\.componentList\[\d+\]\.rid")
        references = [value for path, value in fields.items()
                      if component.fullmatch(path) and type(value) is int and value in ids]
    systems = [ids[i] for i in references if fields.get(ids[i] + ".type.class") == "AbilitySystemData"]
    if len(systems) != 1 or not exact(systems[0], "Beyond.Gameplay.Core", "AbilitySystemData"):
        return
    bundle = systems[0] + ".data.skillDataBundle."
    skills = defaultdict(list)
    for path, value in fields.items():
        if (path.startswith(bundle) and isinstance(value, str) and value
                and SKILL.fullmatch(path[len(bundle):])):
            skills[value].append(path[len(bundle):])
    if skills:
        return owner, cls, dict(skills)


class TemplateIndex:
    """Keep each distinct template ID once. Withhold conflicting bundles."""

    def __init__(self, store=None):
        self.store = store
        self.rows = {}

    def add(self, row):
        if (row.get("script") or {}).get("fullName") != CONFIG:
            return
        try:
            result = _template(row, self.store)
        except (ValueError, TypeError, KeyError, OSError, struct.error) as exc:
            print(f"Voice template {row.get('name')} withheld: {exc}", file=sys.stderr)
            return
        if result:
            owner, cls, skills = result
            bundle = dict(type=cls, skills=skills)
            if self.rows.setdefault(owner, bundle) != bundle:
                self.rows[owner] = None

    def finish(self):
        return {key: row for key, row in sorted(self.rows.items()) if row is not None}


def collect(export_root: Path):
    """Focused refresh without an Event scan. Use both effective index layers."""
    slots = effective_chunk_slot_keys(export_root)
    index = TemplateIndex(open_store_if_present(export_root))
    for layer in INSTALLED_LAYERS:
        path = published_object_index_path(export_root, layer)
        summary = path.parent / "summary.json"
        original = summary.read_bytes()
        expected = json.loads(original)["outputs"]["objects"]
        before = path.stat()
        with path.open("rb") as source:
            if (before.st_size != expected["bytes"]
                    or hashlib.file_digest(source, "sha256").hexdigest() != expected["sha256"].lower()):
                raise ValueError(f"voice template index differs from published summary: {path}")
            source.seek(0)
            with gzip.GzipFile(fileobj=source) as stream:
                for line in stream:
                    if b"TemplateDataConfig" not in line or b"skillDataBundle." not in line:
                        continue
                    row = json.loads(line)
                    if row.get("recordType") == "object" and is_effective_row(row, slots):
                        index.add(row)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns, original) != (after.st_size, after.st_mtime_ns, summary.read_bytes()):
            raise ValueError(f"voice template index changed during scan: {path}")
    return index.finish()


def project(templates, skills, route):
    by_skill = defaultdict(list)
    for speaker, row in templates.items():
        if row["type"] == "EnemyTemplateData" and route.get("enemyLayout", {}).get("status") != "validated":
            continue
        ends = [skill for skill, fields in row["skills"].items() if "plungingAttackEndId" in fields]
        for skill, fields in row["skills"].items():
            if skill in skills:
                bundle = dict(speaker=speaker, type=row["type"], fields=fields)
                if "plungingAttackStartId" in fields and len(ends) == 1 and ends[0] != skill:
                    bundle["plungeEnd"] = ends[0]
                by_skill[skill].append(bundle)
    return dict(status="checked", bySkill=dict(by_skill), route=route)


def published_events(out, index):
    """Stream only published Event buckets with direct sound actions during focused refreshes."""
    if index.get("shards", {}).get("events") != "events.json":
        raise ValueError("Current Audio Event shards required for skill sounds")

    def events(path):
        payload = json.loads(path.read_bytes())
        if (payload.get("language") != index["language"] or payload.get("schemaVersion") != index["schemaVersion"]
                or not isinstance(payload.get("events"), list)):
            raise ValueError(f"Invalid Audio Event shard: {path}")
        return payload["events"]

    buckets = defaultdict(dict)
    for row in events(out / "events.json"):
        if row.get("triggerPlaySoundActionCount"):
            bucket = row["detailShard"]
            if not re.fullmatch(r"event_details/[0-9a-f]{2}\.json", bucket):
                raise ValueError("Unexpected Event bucket")
            buckets[bucket][row["id"]] = row["hash"]
    for bucket, wanted in sorted(buckets.items()):
        for row in events(out / bucket):
            if row["id"] in wanted:
                if row["hash"] != wanted.pop(row["id"]):
                    raise ValueError("Event identity changed in " + bucket)
                yield row
        if wanted:
            raise ValueError("Incomplete Event bucket: " + bucket)


def attach_sounds(evidence, skills, events, game, *, layout=None, installed=None):
    """Keep sound requests alongside the voice timeline without creating voice links."""
    wanted = set(skills)
    wanted.update(b["plungeEnd"] for rows in evidence["bySkill"].values() for b in rows if "plungeEnd" in b)
    digests, matches = {}, defaultdict(dict)
    targets = defaultdict(dict)
    for event in events:
        if not event.get("foundInWwise"):
            continue
        selected = False
        for context in event.get("contexts") or ():
            skill = context.get("configId")
            if (context.get("kind") != "skillPlaySoundAction" or context.get("confidence") != "direct"
                    or skill not in wanted or not re.fullmatch(r"[\w.-]+", skill)):
                continue
            for action in context.get("triggerPlaySoundActions") or ():
                if (action.get("configKind") != "SkillData" or action.get("configId") != skill
                        or action.get("sourcePath") != f"game/Json/SkillData/{skill}.json"
                        or action.get("eventIdentityStatus") != "selectedHircEventObject"
                        or action.get("eventLiteralStatus") != "asSerialized"
                        or (action.get("eventLiteral") or "").lower() != event["id"]
                        or type(action.get("isEnabled")) is not bool or not action.get("actionPath")):
                    continue
                if skill not in digests:
                    path = game / "Json" / "SkillData" / (skill + ".json")
                    digests[skill] = hashlib.sha256(path.read_bytes()).hexdigest()
                if action.get("sourceSha256") != digests[skill]:
                    raise ValueError(f"Skill sound source changed for {skill}. Refresh Audio semantics first.")
                row = {"event": event["id"], "enabled": action["isEnabled"]}
                if type(action.get("startFrame")) is int and type(action.get("endFrame")) is int:
                    row.update(start=action["startFrame"], end=action["endFrame"])
                key = action["actionPath"]
                selected = True
                if (re.fullmatch(r"\$\.actionGroupData\.timelineActions\[\d+\]\._sequenceActionData\.actionData\[\d+\]", key)
                        and action.get("enclosingActionTypes") == []
                        and action.get("onlyExecuteWhenSourceIsGuard") is False
                        and action.get("onlyExecuteWhenSourceIsMainChar") is False
                        and action.get("jumpToWhenPlayMs") == 0 and 0 <= row.get("start", -1) <= row.get("end", -1)
                        and type(action.get("stopOnEnd")) is bool
                        and type(action.get("stopFadeDurationMs")) is int and action["stopFadeDurationMs"] >= 0):
                    row["timeline"] = True
                    if action["stopOnEnd"]:
                        row["fadeMs"] = action["stopFadeDurationMs"]
                if matches[skill].setdefault(key, row) != row:
                    raise ValueError(f"Conflicting skill sounds for {skill} at {key}")
        if selected and layout is not None and installed is not None:
            target = voice_playlists.sound_target(event)
            if target:
                package, info = target
                if targets[package].setdefault(info["hash"], info) != info:
                    raise ValueError(f"Ambiguous skill Event {info['name']}")
    if targets:
        evidence["soundPrograms"] = voice_playlists.sound_programs(layout, installed, targets)
    evidence["sounds"] = {skill: sorted(rows.values(), key=lambda r: (r.get("start", -1), r["event"]))
                          for skill, rows in sorted(matches.items())}
