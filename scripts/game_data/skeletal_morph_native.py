"""Authenticate the SkeletalMorph MemoryPack wrappers, nested formatters and loader gates.

Evidence and admission boundary:

Exact stored admission independently authenticates all seven active
``Beyond.Gameplay.View.SkeletalMorph.*ForMemoryPack`` wrappers and formatters,
member counts and alphabetical member orders, direct field stores on
``SkeletalMorphCurveJsonData`` and value-type ``MorphCtrlValue``, pooled string
``int32`` indices, ``AnimationCurve`` 3-member header plus 28-byte ``Keyframe``
words, ``PhonemePoseLipsType`` and ``ESkeletalMorphJsonAssetType`` enum domains,
and ``SkeletalMorphJsonAssetLoader`` path routing and ``schemaVersion == 1``
gates. Live runtime morph blending, Burst job evaluation, and timeline weight
overrides remain unresolved.
"""
from __future__ import annotations

if __name__ == "__main__" and not __package__:
    raise SystemExit("Run python -m scripts.game_data.skeletal_morph_native")

import argparse
import json
import struct
import tempfile
from pathlib import Path
from typing import Any

from scripts.common import NATIVE_EVIDENCE_VALIDATED, check_installed_native_inputs
from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.il2cpp import protocol
from scripts.game_data.il2cpp.context import literal_record, unresolved_usage_index
from scripts.game_data.il2cpp.formatter_composition import derive_typed_usage_context
from scripts.game_data.il2cpp.native_image import native_validation_failure, open_native_image
from scripts.game_data.il2cpp.reference_layouts import NativeReferenceContext
from scripts.game_data.il2cpp.rgctx_symbols import validate_claims
from scripts.game_data.il2cpp.string_source_instructions import decode_string_source_instructions
from scripts.game_data.levelscript_family_regenerate import (
    Build,
    _method_row,
    _window,
    open_selected_build,
    select_calls,
)
from scripts.game_data.levelscript_reader_inputs import (
    reader_input_changes,
    snapshot_complete_reader_inputs,
)
from scripts.game_data.memorypack import (
    animation_curve_source,
    pooled_source_helper,
    primitive_param,
    record_sources,
    scalar_param_native as scalar,
)

SCHEMA = "endfield.skeletal-morph-native.v1"
LABEL = "skeletalMorphNative"
DEFAULT_CONTRACT = CONTRACTS_DIR / "skeletal_morph_native.json"
CLONES_CONTRACT = CONTRACTS_DIR / "memorypack_reader_clones_native.json"
POOLED_STRING_CONTRACT = CONTRACTS_DIR / "memorypack_pooled_string_reader_native.json"
ANIMATION_CURVE_CONTRACT = CONTRACTS_DIR / "memorypack_animation_curve_native.json"

POSE_PREFIX = "Data/Json/SkeletalMorph/SkeletalMorphAnim/Pose/"
EMOTION_PREFIX = "Data/Json/SkeletalMorph/SkeletalMorphAnim/Emotion/"
MORPH_ANIMATION_PREFIX = "Data/Json/SkeletalMorph/SkeletalMorphAnim/MorphAnimation/"
LIP_SYNC_PATH = "Data/Json/SkeletalMorph/SkeletalMorphAnim/lip_sync.json"
MORPH_ANIM_SO_SEGMENT = "/MorphAnimSO/"
CURRENT_SCHEMA_VERSION = 1

PHONEME_POSE_LIPS_TYPES = {
    0: "None",
    1: "Normal",
    2: "Happy",
    3: "Sad",
    4: "Surprised",
    5: "Angry",
}
ASSET_TYPE_ENUM_MEMBERS = [
    {"id": 0, "name": "Invalid"},
    {"id": 1, "name": "Pose"},
    {"id": 2, "name": "Emotion"},
    {"id": 3, "name": "Animation"},
    {"id": 4, "name": "LipSync"},
]
PHONEME_LIPS_ENUM_MEMBERS = [
    {"id": k, "name": v} for k, v in sorted(PHONEME_POSE_LIPS_TYPES.items())
]

SETTER_WRAPPERS: tuple[tuple[str, str, tuple[tuple[str, str, str], ...], tuple[str, ...]], ...] = (
    (
        "Beyond.MemoryPack.Beyond_Gameplay_View_SkeletalMorph_SkeletalMorphAnimJsonDataForMemoryPack",
        "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphAnimJsonData",
        (
            ("browCurveL", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("browCurveR", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("duration", "float", "float32"),
            ("eyeCurveL", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("eyeCurveR", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("isAdditiveClip", "bool", "bool"),
            ("isOverride", "bool", "bool"),
            ("isPauseAutoBlink", "bool", "bool"),
            ("lEarCurve", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("mouthCurve", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("name", "string", "string"),
            ("otherCurve", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("rEarCurve", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData>", "list"),
            ("schemaVersion", "int", "scalar32"),
            ("tagId", "int", "scalar32"),
        ),
        (),
    ),
    (
        "Beyond.MemoryPack.Beyond_Gameplay_View_SkeletalMorph_SkeletalMorphPoseJsonDataForMemoryPack",
        "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphPoseJsonData",
        (
            ("browValueL", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.MorphCtrlValue>", "list"),
            ("browValueR", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.MorphCtrlValue>", "list"),
            ("eyeValueL", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.MorphCtrlValue>", "list"),
            ("eyeValueR", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.MorphCtrlValue>", "list"),
            ("isAdditivePose", "bool", "bool"),
            ("mouthValue", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.MorphCtrlValue>", "list"),
            ("name", "string", "string"),
            ("otherValue", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.MorphCtrlValue>", "list"),
            ("schemaVersion", "int", "scalar32"),
        ),
        (),
    ),
    (
        "Beyond.MemoryPack.Beyond_Gameplay_View_SkeletalMorph_SkeletalMorphEmotionJsonDataForMemoryPack",
        "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphEmotionJsonData",
        (
            ("blinkAnimationJsonPath", "string", "string"),
            ("blinkInterval", "float", "float32"),
            ("blinkIntervalRandomRange", "float", "float32"),
            ("blinkSpeed", "float", "float32"),
            ("emotionRemainedDegree", "float", "float32"),
            ("microExpressionPoseJsonPaths", "string[]", "array"),
            ("name", "string", "string"),
            ("phonemePoseLipsType", "Beyond.Gameplay.Core.PhonemePoseLipsType", "enum"),
            ("pose", "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphPoseJsonData", "object"),
            ("schemaVersion", "int", "scalar32"),
            ("speyeAnimationJsonPath", "string", "string"),
            ("speyeAnimationSpeed", "float", "float32"),
        ),
        ("blinkAnimation", "speyeAnimation", "microExpressionPoses"),
    ),
    (
        "Beyond.MemoryPack.Beyond_Gameplay_View_SkeletalMorph_SkeletalMorphLipSyncJsonDataForMemoryPack",
        "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphLipSyncJsonData",
        (
            ("entries", "System.Collections.Generic.List`1<Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphLipSyncJsonEntry>", "list"),
            ("schemaVersion", "int", "scalar32"),
        ),
        (),
    ),
    (
        "Beyond.MemoryPack.Beyond_Gameplay_View_SkeletalMorph_SkeletalMorphLipSyncJsonEntryForMemoryPack",
        "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphLipSyncJsonEntry",
        (
            ("lipsType", "Beyond.Gameplay.Core.PhonemePoseLipsType", "enum"),
            ("poseJsonPaths", "string[]", "array"),
        ),
        ("poses",),
    ),
)

CURVE_WRAPPER = "Beyond.MemoryPack.Beyond_Gameplay_View_SkeletalMorph_SkeletalMorphCurveJsonDataForMemoryPack"
CURVE_TYPE = "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphCurveJsonData"
CTRL_VALUE_WRAPPER = "Beyond.MemoryPack.Beyond_Gameplay_View_SkeletalMorph_MorphCtrlValueForMemoryPack"
CTRL_VALUE_TYPE = "Beyond.Gameplay.View.SkeletalMorph.MorphCtrlValue"

BOUNDARY = {
    "exact": (
        "Complete pdata bodies and chained fragments of all seven SkeletalMorph MemoryPack "
        "wrappers and formatters, member counts and alphabetical member orders, direct field "
        "stores on SkeletalMorphCurveJsonData and value-type MorphCtrlValue, pooled string "
        "int32 indices, AnimationCurve 3-member header plus 28-byte Keyframe words, "
        "PhonemePoseLipsType/ESkeletalMorphJsonAssetType enum domains, and loader path/schema constants."
    ),
    "direct": (
        "Ordered ReadPackable<List<T>>, ReadValue<T>, ReadArray<string>, ReadUnmanaged<PhonemePoseLipsType>, "
        "pooled-string and scalar reader calls reaching each wrapper setter or verified instance field offset, "
        "plus GetJsonAssetType path routing and _IsSchemaValid version==1 comparison."
    ),
    "conditional": (
        "Initialized formatter provider registrations, matching StringPool table for the selected export, "
        "and buffered contiguous payloads closing at physical EOF."
    ),
    "unresolved": (
        "Live runtime morph blending, bone/blendshape job evaluation, timeline track weight overrides, "
        "and hotfix delegate hooks."
    ),
}


def _need(check: str, condition: bool, detail: Any = None) -> None:
    if not condition:
        suffix = "" if detail is None else f":{str(detail)[:400]}"
        raise ValueError(f"{LABEL}.{check}{suffix}")


def _record_helper(image: Any, rva: int) -> dict[str, Any]:
    base = image.pe.image_base
    start = base + rva
    end = image.body_index.extents[start]
    raw = image.pe.bytes_at_va(start, end - start)
    rows = decode_string_source_instructions(image.mapper, raw, start)
    windows = [_window(image, start, end, "complete owned helper body")]
    for fstart, fsize in image.body_index.chained_fragments.get(start, ()):
        windows.append(_window(image, fstart, fstart + fsize, "complete owned helper fragment"))
    return {
        "entryRva": rva,
        "window": {k: v for k, v in windows[0].items() if k != "boundary"},
        "codeWindows": windows,
        "instructions": [[int(r["va"], 16) - base, bytes.fromhex(r["bytes"]).hex().upper()] for r in rows],
    }


def _prove_object_header_helper(image: Any, target_va: int, offsets: dict[str, int]) -> dict[str, Any]:
    base = image.pe.image_base
    rva = target_va - base
    rec = _record_helper(image, rva)
    start = base + rva
    end = image.body_index.extents[start]
    rows = image.mapper.decode_x64_subset(image.pe.bytes_at_va(start, end - start), start, stop_offset=end - start)
    texts = [r["text"] for r in rows]
    rem = offsets["bufferLength"]
    cur = offsets["currentPtr"]
    adv = offsets["advancedCount"]
    used = offsets["consumed"]
    required = [
        f"cmp [rcx+{rem:#x}], 0x1",
        f"mov rax, [rbx+{cur:#x}]",
        "movzx ecx, [rax]",
        "mov [rdi], cl",
        f"mov esi, [rbx+{rem:#x}]",
        "sub esi, 0x1",
        f"inc [rbx+{cur:#x}]",
        f"inc [rbx+{adv:#x}]",
        f"inc [rbx+{used:#x}]",
        f"mov [rbx+{rem:#x}], esi",
        "cmp [rdi], -0x1",
        "setne al",
        "ret",
    ]
    pos = 0
    for req in required:
        while pos < len(texts) and texts[pos] != req:
            pos += 1
        _need("object-header-helper-instruction", pos < len(texts), (req, texts))
        pos += 1
    return {"targetRva": rva, "codeWindows": rec["codeWindows"]}


def _wrapper_windows(image: Any, build: Build, wrapper_name: str) -> tuple[list[Any], list[dict[str, Any]]]:
    base = image.pe.image_base
    formatter_name = wrapper_name + "+" + wrapper_name.rsplit(".", 1)[-1] + "Formatter"
    methods = [_method_row(image, [0, name, "Deserialize", 0]) for name in (wrapper_name, formatter_name)]
    windows: list[dict[str, Any]] = []
    for method in methods:
        pointer = base + method[3]
        windows.append(_window(image, pointer, build.body.extents[pointer], "complete owned reader or formatter body"))
        windows.extend(
            _window(image, at, at + size, "complete owned fragment")
            for at, size in build.body.chained_fragments.get(pointer, ())
        )
    return methods, windows


def _check_ignored_fields(image: Any, type_name: str, expected_serialized: list[str], expected_ignored: tuple[str, ...]) -> None:
    td = image.named_types[type_name]
    reg_types = int(image.registration["types"], 16)
    serialized: list[str] = []
    ignored: list[str] = []
    for f in image.metadata.fields_for(td):
        fname = image.metadata.string(f.name_index)
        ptr = image.pe.u64_at_va(reg_types + f.type_index * 8)
        attrs = image.pe.u32_at_va(ptr + 8) & 0xFFFF
        if attrs & 0x10:
            continue
        if attrs & 0x80:
            ignored.append(fname)
        else:
            serialized.append(fname)
    _need("serialized-instance-fields", sorted(serialized) == sorted(expected_serialized), (type_name, serialized, expected_serialized))
    _need("ignored-instance-fields", tuple(ignored) == expected_ignored, (type_name, ignored, expected_ignored))


def _normal_deserialize_rows(rows: list[dict[str, Any]], base: int) -> list[dict[str, Any]]:
    """Elide only JNE-bypassed one-time type-init blocks and JNE-bypassed NRE+INT3 traps."""
    by_va = {int(r["va"], 16): idx for idx, r in enumerate(rows)}
    omitted: set[int] = set()
    i = 0
    while i < len(rows):
        text = rows[i]["text"]
        if text.startswith("jne 0x"):
            target_va = int(text.split()[1], 16)
            target_idx = by_va.get(target_va)
            if target_idx is not None and target_idx > i + 1:
                block = rows[i + 1 : target_idx]
                if (
                    i >= 1
                    and rows[i - 1]["text"] in ("test rsi, rsi", "test rbx, rbx")
                    and len(block) == 2
                    and block[0]["text"].startswith("call 0x")
                    and block[1]["text"] == "int3"
                ):
                    omitted.update(range(i + 1, target_idx))
                    i = target_idx
                    continue
                if (
                    all(
                        r["text"].startswith("lea rcx, [rip+")
                        or r["text"] == f"call {base + 0x43D70:#x}"
                        or (r["text"].startswith("mov [rip+") and r["text"].endswith(", 0x1"))
                        for r in block
                    )
                    and block[-1]["text"].endswith(", 0x1")
                ):
                    omitted.update(range(i + 1, target_idx))
                    i = target_idx
                    continue
        i += 1
    return [r for idx, r in enumerate(rows) if idx not in omitted]


def _derive_setter_wrapper(
    image: Any,
    build: Build,
    offsets: dict[str, int],
    primitive_cache: dict[tuple[str, int], dict[str, Any]],
    wrapper_name: str,
    wrapped_type: str,
    expected_members: tuple[tuple[str, str, str], ...],
    expected_ignored: tuple[str, ...],
) -> dict[str, Any]:
    base = image.pe.image_base
    wrapper = build.wrappers[wrapper_name]
    _need("wrapped-type", wrapper.wrapped_type == wrapped_type and not wrapper.inherited_members, wrapper_name)
    actual_members = tuple((m.name, m.declared_type, m.kind) for m in wrapper.members)
    _need("member-declarations", actual_members == expected_members, (wrapper_name, actual_members))
    _check_ignored_fields(image, wrapped_type, [m[0] for m in expected_members], expected_ignored)
    wrapped_td = image.named_types[wrapped_type]
    wrapped_field_offsets = protocol.runtime_type_field_offsets(
        image.metadata, image.pe, image.registration, wrapped_td.index
    )

    body = build.body.body(wrapper_name, "Deserialize")
    norm_rows = _normal_deserialize_rows(body.rows, base)
    setter_vas = [image.method_pointer_va(image.metadata.methods[m.method_index]) for m in wrapper.members]
    header, reads, setters, setups = select_calls(norm_rows, len(wrapper.members), setter_vas)

    header_idx = norm_rows.index(header)
    prologue_calls = [r for r in norm_rows[:header_idx] if r["text"].startswith("call ")]
    _need("prologue-header-call-count", len(prologue_calls) == 1, (wrapper_name, [r["text"] for r in prologue_calls]))
    header_target_va = int(prologue_calls[0]["text"].split()[1], 16)
    if ("header", header_target_va) not in primitive_cache:
        primitive_cache[("header", header_target_va)] = _prove_object_header_helper(image, header_target_va, offsets)

    field_rows: list[dict[str, Any]] = []
    for member, read, setter, setup in zip(wrapper.members, reads, setters, setups, strict=True):
        target = int(read["text"].split()[1], 16)
        target_rva = target - base
        context = None
        if member.kind == "string":
            build.prove_pooled_string_target(target)
        elif member.kind == "bool":
            if ("bool", target) not in primitive_cache:
                rec = _record_helper(image, target_rva)
                scalar.boolean_source(image, rec, offsets, LABEL + ".bool")
                primitive_cache[("bool", target)] = {"targetRva": target_rva, "codeWindows": rec["codeWindows"]}
        elif member.kind == "scalar32":
            if ("int32", target) not in primitive_cache:
                rec = _record_helper(image, target_rva)
                scalar.integer_source(image, rec, offsets, LABEL + ".int32")
                primitive_cache[("int32", target)] = {"targetRva": target_rva, "codeWindows": rec["codeWindows"]}
        elif member.kind == "float32":
            if ("float32", target) not in primitive_cache:
                rec = _record_helper(image, target_rva)
                primitive_param.single_source(image, rec, offsets)
                primitive_cache[("float32", target)] = {"targetRva": target_rva, "codeWindows": rec["codeWindows"]}
        elif member.kind == "enum":
            loads = [r for r in setup if bytes.fromhex(r["bytes"])[:3] == b"\x48\x8b\x15"]
            _need("enum-context-load", len(loads) == 1, (wrapper_name, member.name))
            context = derive_typed_usage_context(image, int(loads[0]["va"], 16) - base, label=LABEL)
            _need(
                "enum-read-context",
                (context["typeName"], context["methodName"], context["classArguments"], context["methodArguments"])
                == ("MemoryPack.MemoryPackReader", "ReadUnmanaged", [], [member.declared_type]),
                context,
            )
            if ("int32", target) not in primitive_cache:
                rec = _record_helper(image, target_rva)
                scalar.integer_source(image, rec, offsets, LABEL + ".enumInt32")
                primitive_cache[("int32", target)] = {"targetRva": target_rva, "codeWindows": rec["codeWindows"]}
        elif member.kind == "list":
            loads = [r for r in setup if bytes.fromhex(r["bytes"])[:3] == b"\x48\x8b\x15"]
            _need("list-context-load", len(loads) == 1, (wrapper_name, member.name))
            context = derive_typed_usage_context(image, int(loads[0]["va"], 16) - base, label=LABEL)
            _need(
                "list-read-context",
                (context["typeName"], context["methodName"], context["classArguments"], context["methodArguments"])
                == ("MemoryPack.MemoryPackReader", "ReadPackable", [], [member.declared_type]),
                context,
            )
            build.prove_named_target(target, "MemoryPack.MemoryPackReader", "ReadPackable")
        elif member.kind == "array":
            loads = [r for r in setup if bytes.fromhex(r["bytes"])[:3] == b"\x48\x8b\x15"]
            _need("array-context-load", len(loads) == 1, (wrapper_name, member.name))
            context = derive_typed_usage_context(image, int(loads[0]["va"], 16) - base, label=LABEL)
            elem_type = member.declared_type[:-2]
            _need(
                "array-read-context",
                (context["typeName"], context["methodName"], context["classArguments"], context["methodArguments"])
                == ("MemoryPack.MemoryPackReader", "ReadArray", [], [elem_type]),
                context,
            )
            build.prove_named_target(target, "MemoryPack.MemoryPackReader", "ReadArray")
        elif member.kind == "object":
            loads = [r for r in setup if bytes.fromhex(r["bytes"])[:3] == b"\x48\x8b\x15"]
            _need("object-context-load", len(loads) == 1, (wrapper_name, member.name))
            context = derive_typed_usage_context(image, int(loads[0]["va"], 16) - base, label=LABEL)
            _need(
                "object-read-context",
                (context["typeName"], context["methodName"], context["classArguments"], context["methodArguments"])
                == ("MemoryPack.MemoryPackReader", "ReadValue", [], [member.declared_type]),
                context,
            )
            build.prove_named_target(target, "MemoryPack.MemoryPackReader", "ReadValue")
        else:
            raise ValueError(f"{LABEL}.unsupported-member-kind:{member.kind}")

        setter_method = _method_row(
            image,
            [
                0,
                member.declaring_wrapper,
                image.metadata.string(image.metadata.methods[member.method_index].name_index),
                0,
            ],
        )
        setter_kind = {
            "bool": "bool",
            "scalar32": "int32",
            "enum": "enum32",
            "float32": "float",
            "string": "reference",
            "list": "reference",
            "array": "reference",
            "object": "reference",
        }[member.kind]
        store_proof = record_sources.setter_store(image, setter_method, setter_kind)
        _need(
            "setter-target-field-offset",
            store_proof["fieldOffset"] == wrapped_field_offsets[member.name],
            (wrapper_name, member.name, store_proof, wrapped_field_offsets[member.name]),
        )
        row: dict[str, Any] = {
            "name": member.name,
            "declaredType": member.declared_type,
            "kind": member.kind,
            "instanceFieldOffset": store_proof["fieldOffset"],
            "readCallRva": int(read["va"], 16) - base,
            "readTargetRva": target_rva,
            "setterCallRva": int(setter["va"], 16) - base,
            "setterMethod": setter_method,
        }
        if context is not None:
            row["context"] = context
        field_rows.append(row)

    methods, windows = _wrapper_windows(image, build, wrapper_name)
    return {
        "wrapperName": wrapper_name,
        "wrappedType": wrapped_type,
        "typeDefinition": wrapper.type_definition,
        "serializedMemberCount": len(wrapper.members),
        "ignoredFields": list(expected_ignored),
        "headerCallRva": int(prologue_calls[0]["va"], 16) - base,
        "headerTargetRva": header_target_va - base,
        "memberCountInstruction": {
            "rva": int(header["va"], 16) - base,
            "hex": bytes.fromhex(header["bytes"]).hex().upper(),
        },
        "methods": methods,
        "codeWindows": windows,
        "fields": field_rows,
    }


def _derive_curve_wrapper(image: Any, build: Build, offsets: dict[str, int]) -> dict[str, Any]:
    base = image.pe.image_base
    td = image.named_types[CURVE_TYPE]
    field_offsets = protocol.runtime_type_field_offsets(image.metadata, image.pe, image.registration, td.index)
    _need("curve-field-offsets", field_offsets == {"ctrlName": 16, "curve": 24}, field_offsets)
    w_td = image.named_types[CURVE_WRAPPER]
    w_offsets = protocol.runtime_type_field_offsets(image.metadata, image.pe, image.registration, w_td.index)
    _need("curve-wrapper-instance-offset", w_offsets == {"__instance": 16}, w_offsets)

    body = build.body.body(CURVE_WRAPPER, "Deserialize")
    rows = body.rows
    texts = [r["text"] for r in rows]
    rem, cur, adv, used = (offsets[k] for k in ("bufferLength", "currentPtr", "advancedCount", "consumed"))
    required_inline = [
        f"cmp [rbx+{rem:#x}], 0x1",
        f"mov rax, [rbx+{cur:#x}]",
        "movzx esi, [rax]",
        f"inc [rbx+{cur:#x}]",
        f"inc [rbx+{adv:#x}]",
        f"inc [rbx+{used:#x}]",
        "cmp sil, -0x1",
        "cmp sil, 0x2",
    ]
    pos = 0
    for req in required_inline:
        while pos < len(texts) and texts[pos] != req:
            pos += 1
        _need("curve-inline-header", pos < len(texts), (req, texts))
        pos += 1

    header_row = next(r for r in rows if r["text"] == "cmp sil, 0x2")
    after = rows[rows.index(header_row) + 1 :]
    calls = [r for r in after if r["text"].startswith("call ") and int(r["text"].split()[1], 16) - base not in (0x14790, 0xB95CD4, 0x43D70)]
    _need("curve-read-calls", len(calls) == 2, [r["text"] for r in calls])

    str_call, curve_call = calls
    str_target = int(str_call["text"].split()[1], 16)
    build.prove_pooled_string_target(str_target)
    curve_target = int(curve_call["text"].split()[1], 16)
    build.prove_named_target(curve_target, "MemoryPack.MemoryPackReader", "ReadValue")

    between = after[after.index(str_call) + 1 : after.index(curve_call)]
    _need(
        "curve-ctrlName-direct-store",
        any(r["text"] == "mov rcx, [rsi+0x10]" for r in between)
        and any(r["text"] == "mov [rcx+0x10], rax" for r in between),
        [r["text"] for r in between],
    )
    loads = [r for r in between if bytes.fromhex(r["bytes"])[:3] == b"\x48\x8b\x15"]
    _need("curve-context-load", len(loads) == 1)
    curve_ctx = derive_typed_usage_context(image, int(loads[0]["va"], 16) - base, label=LABEL)
    _need(
        "curve-read-context",
        (curve_ctx["typeName"], curve_ctx["methodName"], curve_ctx["classArguments"], curve_ctx["methodArguments"])
        == ("MemoryPack.MemoryPackReader", "ReadValue", [], ["UnityEngine.AnimationCurve"]),
        curve_ctx,
    )
    tail = after[after.index(curve_call) + 1 :]
    _need(
        "curve-value-direct-store",
        any(r["text"] == "mov rcx, [rdi+0x10]" for r in tail)
        and any(r["text"] == "mov [rcx+0x18], rax" for r in tail),
        [r["text"][:40] for r in tail[:12]],
    )
    methods, windows = _wrapper_windows(image, build, CURVE_WRAPPER)
    return {
        "wrapperName": CURVE_WRAPPER,
        "wrappedType": CURVE_TYPE,
        "typeDefinition": w_td.index,
        "serializedMemberCount": 2,
        "headerMode": "inline-byte-ff-or-2",
        "memberCountInstruction": {
            "rva": int(header_row["va"], 16) - base,
            "hex": bytes.fromhex(header_row["bytes"]).hex().upper(),
        },
        "methods": methods,
        "codeWindows": windows,
        "fields": [
            {
                "name": "ctrlName",
                "declaredType": "string",
                "kind": "string",
                "readCallRva": int(str_call["va"], 16) - base,
                "readTargetRva": str_target - base,
                "directInstanceFieldOffset": 16,
            },
            {
                "name": "curve",
                "declaredType": "UnityEngine.AnimationCurve",
                "kind": "object",
                "context": curve_ctx,
                "readCallRva": int(curve_call["va"], 16) - base,
                "readTargetRva": curve_target - base,
                "directInstanceFieldOffset": 24,
            },
        ],
    }


def _derive_ctrl_value_wrapper(
    image: Any,
    build: Build,
    offsets: dict[str, int],
    primitive_cache: dict[tuple[str, int], dict[str, Any]],
) -> dict[str, Any]:
    base = image.pe.image_base
    td = image.named_types[CTRL_VALUE_TYPE]
    ctx = NativeReferenceContext(image)
    _need(
        "ctrl-value-is-struct",
        ctx.is_value_type(CTRL_VALUE_TYPE) and ctx.parent(CTRL_VALUE_TYPE) == "System.ValueType",
    )
    field_offsets = protocol.runtime_type_field_offsets(image.metadata, image.pe, image.registration, td.index)
    _need("ctrl-value-boxed-offsets", field_offsets == {"_ctrlName": 16, "_value": 24}, field_offsets)
    w_td = image.named_types[CTRL_VALUE_WRAPPER]
    w_offsets = protocol.runtime_type_field_offsets(image.metadata, image.pe, image.registration, w_td.index)
    _need("ctrl-value-wrapper-instance-offset", w_offsets == {"__instance": 16}, w_offsets)

    body = build.body.body(CTRL_VALUE_WRAPPER, "Deserialize")
    rows = body.rows
    header_row = next(r for r in rows if r["text"] == "cmp sil, 0x2")
    header_idx = rows.index(header_row)
    prologue_calls = [r for r in rows[:header_idx] if r["text"].startswith("call ")]
    _need("ctrl-value-prologue-header-call", len(prologue_calls) == 1)
    header_target = int(prologue_calls[0]["text"].split()[1], 16)
    if ("header", header_target) not in primitive_cache:
        primitive_cache[("header", header_target)] = _prove_object_header_helper(image, header_target, offsets)

    after = rows[header_idx + 1 :]
    calls = [r for r in after if r["text"].startswith("call ") and int(r["text"].split()[1], 16) - base not in (0x14790, 0xB95CD4, 0x43D70)]
    _need("ctrl-value-read-calls", len(calls) == 2, [r["text"] for r in calls])
    str_call, float_call = calls
    str_target = int(str_call["text"].split()[1], 16)
    build.prove_pooled_string_target(str_target)
    float_target = int(float_call["text"].split()[1], 16)
    if ("float32", float_target) not in primitive_cache:
        rec = _record_helper(image, float_target - base)
        primitive_param.single_source(image, rec, offsets)
        primitive_cache[("float32", float_target)] = {"targetRva": float_target - base, "codeWindows": rec["codeWindows"]}

    between = after[after.index(str_call) + 1 : after.index(float_call)]
    _need(
        "ctrl-value-name-store",
        any(r["text"] == "lea rcx, [rsi+0x10]" for r in between)
        and any(r["text"] == "mov [rcx], rax" for r in between),
        [r["text"] for r in between],
    )
    tail = after[after.index(float_call) + 1 :]
    _need(
        "ctrl-value-float-store",
        any(r["text"] == "movss [rbx+0x18], xmm0" for r in tail),
        [r["text"] for r in tail[:8]],
    )
    methods, windows = _wrapper_windows(image, build, CTRL_VALUE_WRAPPER)
    return {
        "wrapperName": CTRL_VALUE_WRAPPER,
        "wrappedType": CTRL_VALUE_TYPE,
        "isValueType": True,
        "typeDefinition": w_td.index,
        "serializedMemberCount": 2,
        "headerCallRva": int(prologue_calls[0]["va"], 16) - base,
        "headerTargetRva": header_target - base,
        "memberCountInstruction": {
            "rva": int(header_row["va"], 16) - base,
            "hex": bytes.fromhex(header_row["bytes"]).hex().upper(),
        },
        "methods": methods,
        "codeWindows": windows,
        "fields": [
            {
                "name": "_ctrlName",
                "declaredType": "string",
                "kind": "string",
                "readCallRva": int(str_call["va"], 16) - base,
                "readTargetRva": str_target - base,
                "directWrapperFieldOffset": 16,
            },
            {
                "name": "_value",
                "declaredType": "float",
                "kind": "float32",
                "readCallRva": int(float_call["va"], 16) - base,
                "readTargetRva": float_target - base,
                "directWrapperFieldOffset": 24,
            },
        ],
    }


def _read_metadata_const_string(metadata: Any, defaults: dict[int, tuple[int, int]], field_index: int) -> str:
    _, data_index = defaults[field_index]
    sec = metadata.sections["fieldAndParameterDefaultValueData"]
    length, size = protocol.read_compressed_int32(metadata.buf, sec.offset + data_index)
    _need("const-string-length", length >= 0, length)
    start = sec.offset + data_index + size
    return metadata.buf[start : start + length].decode("utf-8")


def _resolve_literal_cell(image: Any, cell_va: int) -> str:
    sec = image.metadata.sections["stringLiteral"]
    data = image.metadata.sections["stringLiteralData"]
    raw = image.pe.bytes_at_va(cell_va, 8)
    idx = unresolved_usage_index(raw, sec.size // 8, tag=5, source=LABEL, offset=cell_va - image.pe.image_base)
    at = sec.offset + idx * 8
    off, size = literal_record(image.metadata.buf[at : at + 8], data.size, source=LABEL, offset=at)
    return image.metadata.buf[data.offset + off : data.offset + off + size].decode("utf-8")


def _derive_loader_routing(image: Any, build: Build) -> dict[str, Any]:
    base = image.pe.image_base
    defaults = build.body.enum_defaults

    schema_td = image.named_types["Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphJsonSchema"]
    ver_field, = list(image.metadata.fields_for(schema_td))
    _need("schema-const-name", image.metadata.string(ver_field.name_index) == "CURRENT_VERSION")
    ver_val = protocol.constant_value(image.metadata, defaults, ver_field)
    _need("schema-const-value", ver_val == CURRENT_SCHEMA_VERSION, ver_val)

    define_td = image.named_types["Beyond.Gameplay.Core.SkeletalMorphDefine"]
    define_fields = {image.metadata.string(f.name_index): f for f in image.metadata.fields_for(define_td)}
    root_json = _read_metadata_const_string(image.metadata, defaults, define_fields["SKELETAL_ANIMATION_JSON_DATA_ROOT_PATH"].index)
    lip_sync_json = _read_metadata_const_string(image.metadata, defaults, define_fields["SKELETAL_MORPH_LIP_SYNC_JSON_PATH"].index)
    _need("define-root-json-path", root_json == "Data/Json/SkeletalMorph/SkeletalMorphAnim/", root_json)
    _need("define-lipsync-json-path", lip_sync_json == LIP_SYNC_PATH, lip_sync_json)

    get_type_method = _method_row(image, [0, "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphJsonAssetLoader", "GetJsonAssetType", 1])
    is_valid_method = _method_row(image, [0, "Beyond.Gameplay.View.SkeletalMorph.SkeletalMorphJsonAssetLoader", "_IsSchemaValid", 3])

    gt_va = base + get_type_method[3]
    gt_end = build.body.extents[gt_va]
    gt_rows = image.mapper.decode_x64_subset(image.pe.bytes_at_va(gt_va, gt_end - gt_va), gt_va, stop_offset=gt_end - gt_va)
    rdx_loads = [
        _resolve_literal_cell(image, int(r["va"], 16) + 7 + struct.unpack_from("<i", bytes.fromhex(r["bytes"]), 3)[0])
        for r in gt_rows
        if bytes.fromhex(r["bytes"])[:3] == b"\x48\x8b\x15"
    ]
    _need(
        "get-json-asset-type-literals",
        rdx_loads == [POSE_PREFIX, EMOTION_PREFIX, MORPH_ANIMATION_PREFIX, MORPH_ANIM_SO_SEGMENT],
        rdx_loads,
    )

    iv_va = base + is_valid_method[3]
    iv_end = build.body.extents[iv_va]
    iv_rows = image.mapper.decode_x64_subset(image.pe.bytes_at_va(iv_va, iv_end - iv_va), iv_va, stop_offset=iv_end - iv_va)
    iv_texts = [r["text"] for r in iv_rows]
    _need(
        "is-schema-valid-version-1",
        "mov edi, 0x1" in iv_texts and "shr rcx, 0x20" in iv_texts and "cmp ecx, edi" in iv_texts,
        iv_texts,
    )

    windows = [
        _window(image, gt_va, gt_end, "complete GetJsonAssetType body"),
        _window(image, iv_va, iv_end, "complete _IsSchemaValid body"),
    ]
    for at, size in build.body.chained_fragments.get(iv_va, ()):
        windows.append(_window(image, at, at + size, "complete _IsSchemaValid fragment"))

    return {
        "schemaVersion": ver_val,
        "animationJsonDataRootPath": root_json,
        "lipSyncJsonPath": lip_sync_json,
        "getJsonAssetTypeLiterals": rdx_loads,
        "methods": [get_type_method, is_valid_method],
        "codeWindows": windows,
    }


def derive(image: Any, pins: dict[str, str]) -> dict[str, Any]:
    build = Build(image, pins)
    offsets = scalar.reader_offsets(image, LABEL)
    primitive_cache: dict[tuple[str, int], dict[str, Any]] = {}

    wrappers: dict[str, Any] = {}
    for wname, wtype, members, ignored in SETTER_WRAPPERS:
        wrappers[wtype.rsplit(".", 1)[-1]] = _derive_setter_wrapper(
            image, build, offsets, primitive_cache, wname, wtype, members, ignored
        )
    wrappers["SkeletalMorphCurveJsonData"] = _derive_curve_wrapper(image, build, offsets)
    wrappers["MorphCtrlValue"] = _derive_ctrl_value_wrapper(image, build, offsets, primitive_cache)

    curve_check = animation_curve_source.validate_on_image(image, pins)
    _need("animation-curve-formatter", curve_check.get("status") == "validated", curve_check)

    enums = {
        "PhonemePoseLipsType": build.derive_enum(
            {
                "typeName": "Beyond.Gameplay.Core.PhonemePoseLipsType",
                "typeDefinition": 0,
                "backingType": "int",
                "width": 4,
                "members": PHONEME_LIPS_ENUM_MEMBERS,
            }
        ),
        "ESkeletalMorphJsonAssetType": build.derive_enum(
            {
                "typeName": "Beyond.Gameplay.View.SkeletalMorph.ESkeletalMorphJsonAssetType",
                "typeDefinition": 0,
                "backingType": "int",
                "width": 4,
                "members": ASSET_TYPE_ENUM_MEMBERS,
            }
        ),
    }
    loader = _derive_loader_routing(image, build)
    helpers = {
        f"{kind}:{target - image.pe.image_base}": info
        for (kind, target), info in sorted(primitive_cache.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    }
    return json.loads(
        json.dumps(
            {
                "readerOffsets": offsets,
                "primitiveHelpers": helpers,
                "animationCurve": {
                    "storedMemberCount": curve_check["storedMemberCount"],
                    "keyframeBytes": curve_check["keyframeBytes"],
                    "keyframeFields": [
                        {"fieldName": f["fieldName"], "declaredType": f["declaredType"], "wireOffset": f["wireOffset"]}
                        for f in curve_check["keyframeFields"]
                    ],
                },
                "enums": enums,
                "loader": loader,
                "wrappers": wrappers,
            }
        )
    )


def validate_skeletal_morph_native_contract(
    *,
    contract_path: Path = DEFAULT_CONTRACT,
    game_root: Path | None = None,
    gameassembly: Path | None = None,
    metadata: Path | None = None,
) -> dict[str, Any]:
    try:
        sources_before = snapshot_complete_reader_inputs()
        path = Path(contract_path)
        raw = path.read_bytes()
        fact = json.loads(raw)
        pins = fact["nativeInputs"]
        if (
            set(fact) != {"schema", "status", "nativeInputs", "proof", "evidenceBoundary"}
            or (fact["schema"], fact["status"], fact["evidenceBoundary"]) != (SCHEMA, "exact-current-build", BOUNDARY)
            or set(pins) != {"GameAssembly.dll", "global-metadata.dat", "UnityPlayer.dll"}
        ):
            raise ValueError(f"{LABEL}.contract-identity")
        if (gameassembly is None) != (metadata is None):
            raise ValueError(f"{LABEL}.both-native-paths-required")
        root = Path(game_root) if game_root is not None else None
        gate = check_installed_native_inputs(
            pins["GameAssembly.dll"],
            pins["global-metadata.dat"],
            gameassembly=gameassembly if gameassembly is not None else root.parent / "GameAssembly.dll" if root else None,
            metadata=metadata if metadata is not None else root / "il2cpp_data/Metadata/global-metadata.dat" if root else None,
        )
        if gate.status != NATIVE_EVIDENCE_VALIDATED:
            return {"status": gate.status, "detail": gate.detail}
        failed = pooled_source_helper.check_unity_input(gate.gameassembly, pins)
        if failed:
            return failed

        aux_before = {
            p.name: p.read_bytes()
            for p in (CLONES_CONTRACT, POOLED_STRING_CONTRACT, ANIMATION_CURVE_CONTRACT)
        }
        actual = derive(open_native_image(gate.gameassembly, gate.metadata), pins)
        validate_claims(fact["proof"], actual, label=f"{LABEL}.proof")
        validate_claims(actual, fact["proof"], label=f"{LABEL}.declaration")

        after = check_installed_native_inputs(
            pins["GameAssembly.dll"],
            pins["global-metadata.dat"],
            gameassembly=gate.gameassembly,
            metadata=gate.metadata,
        )
        if after.status != NATIVE_EVIDENCE_VALIDATED:
            return {"status": after.status, "detail": "selected inputs changed during validation: " + after.detail}
        failed = pooled_source_helper.check_unity_input(gate.gameassembly, pins)
        if failed:
            return failed
        if path.read_bytes() != raw or any(
            p.read_bytes() != aux_before[p.name]
            for p in (CLONES_CONTRACT, POOLED_STRING_CONTRACT, ANIMATION_CURVE_CONTRACT)
        ):
            raise ValueError(f"{LABEL}.declaration-drift")
        sources_after = snapshot_complete_reader_inputs()
        if sources_before != sources_after:
            raise ValueError(f"{LABEL}.reader-sources-changed:{reader_input_changes(sources_before, sources_after)}")
        return {
            "status": "validated",
            "schemaVersion": CURRENT_SCHEMA_VERSION,
            "nativeInputs": pins,
            "nativeSources": {
                "GameAssembly.dll": str(Path(gate.gameassembly).resolve()),
                "global-metadata.dat": str(Path(gate.metadata).resolve()),
            },
            "evidenceBoundary": BOUNDARY,
        }
    except (OSError, ValueError, KeyError, TypeError, IndexError, RuntimeError) as error:
        return native_validation_failure(error, label=LABEL, source_path=contract_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regenerate", action="store_true")
    parser.add_argument("--write", action="store_true")
    for name in ("contract", "game-root", "gameassembly", "metadata"):
        parser.add_argument("--" + name, type=Path, default=DEFAULT_CONTRACT if name == "contract" else None)
    args = parser.parse_args()
    if args.regenerate:
        if any((args.game_root, args.gameassembly, args.metadata)):
            parser.error("regeneration uses the selected installed build")
        image, pins = open_selected_build()
        fact = dict(
            schema=SCHEMA,
            status="exact-current-build",
            nativeInputs=pins,
            proof=derive(image, pins),
            evidenceBoundary=BOUNDARY,
        )
        with tempfile.TemporaryDirectory() as temporary:
            draft = Path(temporary) / args.contract.name
            draft.write_bytes((json.dumps(fact, indent=2).replace("\n", "\r\n") + "\r\n").encode("utf8"))
            result = validate_skeletal_morph_native_contract(
                contract_path=draft,
                gameassembly=image.gameassembly,
                metadata=image.metadata_path,
            )
        if args.write and result["status"] == "validated":
            args.contract.write_bytes((json.dumps(fact, indent=2).replace("\n", "\r\n") + "\r\n").encode("utf8"))
        result["written"] = args.write and result["status"] == "validated"
    else:
        if args.write:
            parser.error("--write requires --regenerate")
        result = validate_skeletal_morph_native_contract(
            contract_path=args.contract,
            game_root=args.game_root,
            gameassembly=args.gameassembly,
            metadata=args.metadata,
        )
    print(json.dumps(result, indent=2))
    raise SystemExit(result["status"] != "validated")
