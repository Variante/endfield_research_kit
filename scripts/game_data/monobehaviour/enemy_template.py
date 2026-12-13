"""Bound the inherited EnemyTemplateData fields preserved by AnimeStudio.

The inferred export calls the first string modelKey and the whole middle
block attributesDataRawWords. Keep the structural read separate from the
selected-image check of the names and types of those fields.
"""
from __future__ import annotations

import json
import math
import struct

from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext


def _string_size(value):
    if not isinstance(value, str) or not value.isascii() or "\0" in value:
        raise ValueError("invalid aligned enemy template string")
    return 4 + ((len(value) + 3) & ~3)


def component_span(fields, root):
    """Return first string and ordered component RIDs, or fail on any open span."""
    prefix = root + ".data."
    def get(key):
        return fields[prefix + key]

    if (get("$inferred") is not True or get("$decoded") is not True
            or get("layout") != "Beyond.Gameplay.EnemyTemplateData"
            or get("offset") != fields[root + ".dataOffset"]
            or get("length") != fields[root + ".dataLength"]):
        raise ValueError("enemy template header")
    first = get("modelKey")
    size = (_string_size(first) + _string_size(get("postModelKey")) + 12
            + _string_size(get("animConfigPath")))
    if (not first or type(get("dontBlockCharge")) is not bool
            or any(type(get(key)) is not int for key in ("rank.value", "subRank.value", "length"))
            or get("length") <= size or (get("length") - size) % 4):
        raise ValueError("enemy template suffix")
    count = (get("length") - size) // 4
    words = "attributesDataRawWords["
    if sum(k.startswith(prefix + words) for k in fields) != count * 2:
        raise ValueError("enemy template word count")
    raw = bytearray()
    for i in range(count):
        key = f"{words}{i}]"
        value = get(key + ".value")
        if (type(value) is not int or not -(1 << 31) <= value < 1 << 31
                or get(key + ".hex") != f"0x{value & 0xffffffff:08x}"):
            raise ValueError("enemy template word representation")
        raw.extend(struct.pack("<i", value))
    # BaseTemplateData.name, factionIndex, then the EntityTemplateData array.
    length, = struct.unpack_from("<i", raw)
    if length < 0 or any(raw[4 + length:4 + ((length + 3) & ~3)]):
        raise ValueError("enemy template name")
    raw[4:4 + length].decode("utf-8")
    offset = 4 + ((length + 3) & ~3)
    _, tags = struct.unpack_from("<ii", raw, offset)
    if tags < 0:
        raise ValueError("negative bornTag count")
    offset += 8 + 4 * tags
    delay, perform, die, fade, duration, n = struct.unpack_from("<ffIIfi", raw, offset)
    offset += 24
    if (die > 1 or fade > 1 or not all(map(math.isfinite, (delay, perform, duration)))
            or n <= 0 or offset + 8 * n != len(raw)):
        raise ValueError("enemy component list does not close at modelKey")
    ids = struct.unpack_from(f"<{n}q", raw, offset)
    if min(ids) <= 0 or len(set(ids)) != n:
        raise ValueError("invalid enemy component references")
    return first, ids


def complete_references(row, fields, store):
    """Restore only reference identities and skill bundles cut by the index cap."""
    obj, name = row["object"], row["name"]
    filename = f"{name}_p{obj['pathId'] & 0xffffffffffffffff:016X}.json"
    doc = json.loads(store.read_verified_bytes("MonoBehaviour", filename))
    h, refs = doc["$animestudio"], doc["references"]
    if (h["pathId"] != obj["pathId"] or h["sourceFile"] != obj["serializedFile"]
            or h["sourceOffset"] != obj["sourceOffset"] or h["byteSize"] != row["byteSize"]
            or not h["sourceOriginalPath"].replace("\\", "/").endswith("/" + obj["source"])
            or h["name"] != name or doc["m_Name"] != name or doc["data"]["rid"] != fields["$.data.rid"]
            or refs["version"] != 2 or refs["count"] != fields["$.references.count"]
            or len(refs["RefIds"]) != refs["count"]):
        raise ValueError("enemy template document identity")

    def put(key, value):
        if fields.setdefault(key, value) != value:
            raise ValueError("enemy template reference differs from index")

    for i, ref in enumerate(refs["RefIds"]):
        base = f"$.references.RefIds[{i}]"
        for key in ("rid", "dataOffset", "dataLength"):
            put(base + "." + key, ref[key])
        for key in ("class", "ns", "asm"):
            put(base + ".type." + key, ref["type"][key])
        if ref["type"]["class"] != "AbilitySystemData":
            continue
        data = ref["data"]
        if data.get("$inferred") or data.get("exactTypeTreeDecoded") is not True:
            raise ValueError("enemy ability system is not exact")
        for key in ("$decoded", "layout", "exactTypeTreeDecoded"):
            put(base + ".data." + key, data[key])
        for key, value in data["skillDataBundle"].items():
            path = base + ".data.skillDataBundle." + key
            if isinstance(value, str):
                put(path, value)
            elif isinstance(value, list):
                for j, item in enumerate(value):
                    if isinstance(item, str):
                        put(f"{path}[{j}]", item)


def validate_layout(index):
    """Check inherited public field order on the caller's selected native image."""
    ctx = NativeReferenceContext(index.image, index=index)
    game = "Beyond.Gameplay."
    core = game + "Core."
    base, entity = game + "BaseTemplateData", game + "EntityTemplateData"
    expected = [
        (game + "GameDataWithId", "object", [("id", "string")]),
        (base, game + "GameDataWithId", [("name", "string"), ("factionIndex", core + "FactionIndex")]),
        (entity, base, [
            ("bornTag", core + "GameplayTag[]"), ("delayToRecycleTime", "float"),
            ("delayRecyclePerformTime", "float"), ("sendDieEvent", "bool"),
            ("enableBornFadeIn", "bool"), ("fadeInTime", "float"),
            ("componentList", game + "BaseComponentData[]")]),
        (game + "EnemyTemplateData", entity, [
            ("modelKey", "string"), ("rank", game + "EnemyRank"), ("subRank", game + "EnemySubRank"),
            ("dontBlockCharge", "bool"), ("animConfigPath", "string"), ("attributesData", game + "AttributesData")]),
        (game + "AttributesData", "object", []),
        (core + "GameplayTag", "System.ValueType", [("tagId", "int")]),
    ]
    md = index.metadata
    for name, parent, fields in expected:
        actual = [(md.string(f.name_index), ctx.type_name(f.type_index))
                  for f in md.fields_for(index.types[name]) if ctx.field_attributes(f.type_index) == 6]
        if ctx.parent(name) != parent or actual != fields:
            raise ValueError("enemy template field order changed: " + name)
    if ctx.parent(core + "AbilitySystemData") != game + "BaseComponentData":
        raise ValueError("enemy ability system base")
    return {"status": "validated", "layout": "inheritedComponentList"}
