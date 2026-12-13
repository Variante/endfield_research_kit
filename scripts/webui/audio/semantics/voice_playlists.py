"""Join v150 voice and skill sound playlists to their exact bank and decoded media."""
from __future__ import annotations

from collections import defaultdict
import io
from pathlib import Path

from scripts.game_data import wwise_package as wp
from scripts.webui.audio.semantics import hirc_v150 as h
from scripts.webui.audio.semantics.hirc_action_corpus import verified_packages
from scripts.webui.audio.semantics.identifiers import fnv1_32


def _playlist(bank, event):
    objects = h.parse_hirc_objects(bank)
    if objects.get(event, {}).get('type') != 4:
        return
    ids = h.hirc_event_action_ids(objects[event]['data'])
    if len(ids) != 1 or objects.get(ids[0], {}).get('type') != 3:
        return
    action = objects[ids[0]]['data']
    if h.hirc_action_type(action) != 0x0403:
        return
    oid = h.hirc_action_target_id(action)
    if objects.get(oid, {}).get('type') != 5:
        return
    group = _group(objects, oid, ids[0])
    if group and len(group['media']) >= 2:
        return group


def _group(objects, oid, action_id):
    data = objects[oid]['data']
    children = h.hirc_reciprocal_child_list(oid, 5, data, objects)
    if not children:
        return
    kids, offset = children
    policy = h.hirc_v150_random_sequence_properties(data, offset, kids, bank_version=150)
    if policy['selectorParserStatus'] != 'typedExactV150PlaylistWeights':
        return
    if policy['playlistMembershipStatus'] != 'playlistCoversOwnedChildren':
        return
    media, weights = [], []
    for row in policy['playlistItems']:
        child = objects[row['childId']]
        if child['type'] != 2:
            return
        source = h.hirc_v150_sound_source(child['data'])
        if not source or source['sourceKind'] != 'codecMedia' or source['parentId'] != oid:
            return
        media.append(source['sourceId'])
        weights.append(row['weight'])
    if len(set(media)) != len(media) or not media:
        return
    return dict(container=oid, actionId=action_id, children=policy["playlistChildOrder"],
                globalScope=policy["globalScope"], continuous=policy["continuous"],
                resetOnPlay=policy["resetPlaylistAtEachPlay"], weightFlag=policy["weightFlagRaw"],
                media=media, weights=weights, mode=policy['modeLabel'],
                randomMode=policy['randomModeLabel'], flags=policy['flags'],
                avoid=policy['avoidRepeatCount'], loops=policy['loopCount'],
                transition=policy['transitionMode'])



def _switch(objects, oid):
    data = objects[oid]["data"]
    children = h.hirc_reciprocal_child_list(oid, 6, data, objects)
    if not children:
        return
    nodes, offset = children
    branch = h.hirc_v150_switch_mapping(data, offset, len(nodes), bank_version=150)
    if (branch.get("parserStatus") != "typedExactV150FlatPackages" or branch["continuousValidation"]
            or branch["unmappedChildIds"] or branch["mappedChildIdsOutsideChildren"]
            or branch["associationChildIdsOutsideChildren"]):
        return
    values = []
    for package in branch["packages"]:
        ids = package["childIds"]
        if len(ids) != len(set(ids)):
            return
        values.append(dict(value=package["valueId"], children=ids))
    if len({v["value"] for v in values}) != len(values):
        return
    # These labels are a conditional hash comparison. No group identity or
    # current value follows from a match.
    names = {fnv1_32(word): word for word in ("local", "remote")}
    if {v["value"] for v in values} == names.keys():
        for v in values:
            v["hashMatch"] = names[v["value"]]
    return nodes, dict(node=oid, group=branch["groupId"], kind=branch["groupType"],
                       default=branch["defaultValueId"], values=values)


def _program(raw, target):
    """Replay plain Play paths through switches, curve-free layers and terminal selectors."""
    objects = h.parse_hirc_objects(raw)
    event = target["hash"]
    if objects.get(event, {}).get("type") != 4:
        return
    actions = h.hirc_event_action_ids(objects[event]["data"])
    if not actions or actions != target["actions"]:
        return
    groups, media, switches = [], [], {}
    # All descent follows reciprocal ownership and must end at a path
    # already observed by the Event traversal in this same bank.
    prefixes = {tuple(path[:i]) for paths in target["paths"].values()
                for path in paths for i in range(1, len(path) + 1)}

    def visit(aid, oid, via):
        if oid in via or (aid, *via, oid) not in prefixes:
            return False
        obj = objects.get(oid, {})
        kind = obj.get("type")
        if kind == 6:
            parsed = _switch(objects, oid)
            if not parsed:
                return False
            nodes, switch = parsed
            switches[oid] = switch
        elif kind == 9:
            children = h.hirc_reciprocal_child_list(oid, 9, obj["data"], objects)
            if not children:
                return False
            nodes, offset = children
            tail = h.hirc_v150_layer_tail(obj["data"], offset + 4 + len(nodes) * 4, nodes, bank_version=150)
            if tail.get("layerAssignmentStatus") != "zeroLayerAssignments" or tail["continuousValidation"]:
                return False
        elif kind in (2, 5):
            prefix = [aid, *via]
            if kind == 5:
                group = _group(objects, oid, aid)
                if not group:
                    return False
                prefix.append(oid)
            else:
                source = h.hirc_v150_sound_source(obj["data"])
                if not source or source["sourceKind"] != "codecMedia" or via and source["parentId"] != via[-1]:
                    return False
                group = dict(actionId=aid, mode="sound", children=[oid], media=[source["sourceId"]])
            for mid, child in zip(group["media"], group["children"], strict=True):
                if [*prefix, child] not in target["paths"].get(mid, ()):
                    return False
                media.append(mid)
            groups.append(dict(group, via=via))
            return True
        else:
            return False
        return bool(nodes) and all(visit(aid, child, [*via, oid]) for child in nodes)

    for aid in actions:
        if objects.get(aid, {}).get("type") != 3:
            return
        action = objects[aid]["data"]
        if h.hirc_action_type(action) != 0x0403:
            return
        props = h.hirc_v150_playback_action(action, 150)
        if (props.get("actionParserStatus") != "typedExactV150" or props["targetIsBus"]
                or props["properties"] or props["rangedModifiers"]):
            return
        if not visit(aid, h.hirc_action_target_id(action), []):
            return
    if not groups or set(media) != set(target["files"]):
        return
    return dict(bank=target["bank"], bankId=event, groups=groups, switches=list(switches.values()),
                files=[target["files"][mid] for mid in dict.fromkeys(media)])


def _output_paths(row):
    """Only use globally resolved parent chains from this bank's traversal."""
    summary = row.get("postProcessSummary") or {}
    categories = defaultdict(set)
    for key in ("outputBuses", "inheritedOutputBuses"):
        for bus in summary.get(key, []):
            exact = bus.get("busPathResolutionStatus") == "exactGlobalBusParentPath"
            categories[bus["busId"]].add(bus.get("busPathCategory") if exact else None)
    return categories


def _output_route(categories, evidence):
    buses = set()
    for source in evidence:
        ids = source.get("effectiveOutputBusIds")
        if not ids:
            return {}
        buses.update(ids)
    kinds = {kind for bus in buses for kind in categories.get(bus, {None})}
    if len(kinds) != 1 or None in kinds:
        return {}
    return dict(output=kinds.pop(), outputBuses=sorted(buses))


def sound_target(event):
    """Bind each published candidate to an exact bank, media ID and typed path."""
    evidence = event.get("evidence") or []
    if len(evidence) != 1 or not event.get("media"):
        return
    row = evidence[0]
    bank = str(row.get("bank") or "").split("/", 3)
    if (len(bank) != 4 or bank[0] != "vfs" or bank[1] not in ("StreamingAssets", "Persistent")
            or row.get("bankVersion") != 150 or row.get("bankId") != event.get("hash")
            or row.get("traversalStatus") != "complete" or not row.get("actionIds")
            or set(row.get("selectionContainerTypes") or ()) - {"randomSequenceContainer", "switchContainer"}):
        return
    categories = _output_paths(row)
    files, paths = {}, {}
    for m in event["media"]:
        mid = m.get("mediaId")
        if (type(mid) is not int or mid in files or m.get("audioCategory") != "sfx"
                or m.get("storageRoot") != "shared" or m.get("rel") != f"wwise/sfx/{mid}.flac"
                or not m.get("src") or not m.get("contentSha256")):
            return
        files[mid] = {k: m[k] for k in ("mediaId", "src", "duration", "contentSha256") if k in m}
        sources = [b for b in m.get("wwiseMediaEvidence", [])
                   if b.get("bank") == row["bank"] and b.get("bankId") == row["bankId"]]
        files[mid].update(_output_route(categories, sources))
        paths[mid] = [p for b in sources for p in b.get("selectionNodePaths", [])]
    return tuple(bank[1:]), dict(hash=event["hash"], bank=row["bank"], name=event["id"],
                                 actions=row["actionIds"], files=files, paths=paths)


def sound_programs(layout, game, targets):
    result = {}
    if not targets:
        return result
    for key, payload in verified_packages(layout, game, targets):
        for bank_id, raw in _banks(payload, targets[key]):
            target = targets[key][bank_id]
            program = _program(raw, target)
            if program:
                result[target["name"]] = program
    return result


def _banks(payload, selected):
    stream = io.BytesIO(payload)
    seen = set()
    for entry in wp.read_header(stream, len(payload))["entries"]:
        if entry.sector != "banks" or entry.key not in selected:
            continue
        if entry.key in seen:
            raise ValueError(f"ambiguous bank {entry.key}")
        seen.add(entry.key)
        if wp.read_bank_identity(stream, 0, len(payload), entry)["bankVersion"] != 150:
            continue
        raw = bytearray(wp.read_entry_bytes(stream, 0, len(payload), entry))
        wp.decrypt_vfs_bytes(raw, 0, len(raw), entry.key)
        yield entry.key, raw


def _bank_targets(aliases):
    targets = defaultdict(dict)
    for vid, event in aliases.items():
        evidence = event.get("evidence") or []
        if len(evidence) != 1:
            continue
        row = evidence[0]
        bank = str(row.get("bank") or "").split("/", 3)
        if (len(bank) != 4 or bank[0] != "vfs" or row.get("bankVersion") != 150
                or row.get("bankId") != (vid & 0xffffffff) or row.get("traversalStatus") != "complete"):
            continue
        media = [m.get("mediaId") for m in event.get("media", []) if m.get("src")]
        if len(media) < 2 or not all(type(i) is int for i in media) or len(set(media)) != len(media):
            continue
        targets[bank[2], bank[3]][row["bankId"]] = (vid, set(media))
    return targets


def voice_playlists(layout, game, aliases):
    targets = _bank_targets(aliases)
    result = {}
    seen = set()
    if not targets:
        return {"status": "unavailable"}
    try:
        for key, payload in verified_packages(layout, game, targets):
            for bank_id, raw in _banks(payload, targets[key]):
                vid, media = targets[key][bank_id]
                if vid in seen:
                    raise ValueError(f"ambiguous voice bank {key} for {vid}")
                seen.add(vid)
                policy = _playlist(raw, bank_id)
                if policy and set(policy["media"]) == media:
                    result[str(vid)] = dict(policy, bankId=bank_id, package="/".join(key))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"status": "unavailable", "reason": str(exc)[:200]}
    return {"status": "checked", "byVoice": result}
