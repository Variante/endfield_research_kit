"""Strict decoder for the JsonData ``SkeletalMorph`` MemoryPack family.

``Data/Json/SkeletalMorph/`` carries four MemoryPack root schemas dispatched by
``SkeletalMorphJsonAssetLoader.GetJsonAssetType`` and ``LoadLipSync``:
``SkeletalMorphAnimJsonData`` (15 members), ``SkeletalMorphEmotionJsonData``
(12 members), ``SkeletalMorphPoseJsonData`` (9 members), and
``SkeletalMorphLipSyncJsonData`` (2 members). ``skeletal_morph_native``
separately authenticates all seven active MemoryPack wrappers, formatters,
pooled string reads, ``AnimationCurve`` / ``Keyframe`` layouts, enum domains,
and loader path/schema gates.
"""
from __future__ import annotations

import math
import struct
from collections import Counter
from typing import Any

from scripts.game_data.memorypack.core import MEMORYPACK_NULL_COUNT
from scripts.game_data.skeletal_morph_native import (
    CURRENT_SCHEMA_VERSION,
    EMOTION_PREFIX,
    LIP_SYNC_PATH,
    MORPH_ANIM_SO_SEGMENT,
    MORPH_ANIMATION_PREFIX,
    PHONEME_POSE_LIPS_TYPES,
    POSE_PREFIX,
)
from scripts.game_data.string_pool import StringPool

ANIM_CURVE_FIELDS = (
    "browCurveL",
    "browCurveR",
    "eyeCurveL",
    "eyeCurveR",
    "lEarCurve",
    "mouthCurve",
    "otherCurve",
    "rEarCurve",
)
POSE_VALUE_FIELDS = (
    "browValueL",
    "browValueR",
    "eyeValueL",
    "eyeValueR",
    "mouthValue",
    "otherValue",
)


class SkeletalMorphDecodeError(ValueError):
    """Raised when a SkeletalMorph payload violates the authenticated wire schema."""


def route_skeletal_morph_path(virtual_or_rel_path: str) -> str:
    """Route a logical path to its exact root schema kind using GetJsonAssetType rules."""
    norm = str(virtual_or_rel_path).replace("\\", "/").lstrip("/")
    if norm.startswith("Json/"):
        norm = "Data/" + norm
    if not norm.startswith("Data/Json/SkeletalMorph/") or not norm.endswith(".json"):
        raise SkeletalMorphDecodeError(f"skeletal-morph:outside-namespace:{virtual_or_rel_path}")
    if norm == LIP_SYNC_PATH:
        return "lip_sync"
    if norm.startswith(POSE_PREFIX):
        return "pose"
    if norm.startswith(EMOTION_PREFIX):
        return "emotion"
    if norm.startswith(MORPH_ANIMATION_PREFIX):
        return "animation"
    if MORPH_ANIM_SO_SEGMENT in norm:
        return "animation"
    raise SkeletalMorphDecodeError(f"skeletal-morph:unproved-asset-path:{norm}")


class _Cursor:
    __slots__ = ("data", "pos", "limit", "strings", "stats")

    def __init__(
        self,
        data: bytes | bytearray | memoryview,
        strings: StringPool,
        stats: Counter | None = None,
    ) -> None:
        self.data = memoryview(data)
        self.pos = 0
        self.limit = len(self.data)
        self.strings = strings
        self.stats = stats

    def u8(self, label: str) -> int:
        if self.pos + 1 > self.limit:
            raise SkeletalMorphDecodeError(f"{label}:truncated-u8@{self.pos}")
        v = self.data[self.pos]
        self.pos += 1
        return v

    def bool(self, label: str) -> bool:
        b = self.u8(label)
        if b not in (0, 1):
            raise SkeletalMorphDecodeError(f"{label}:invalid-bool={b}@{self.pos - 1}")
        return bool(b)

    def i32(self, label: str) -> int:
        if self.pos + 4 > self.limit:
            raise SkeletalMorphDecodeError(f"{label}:truncated-i32@{self.pos}")
        v = struct.unpack_from("<i", self.data, self.pos)[0]
        self.pos += 4
        return v

    def u32(self, label: str) -> int:
        if self.pos + 4 > self.limit:
            raise SkeletalMorphDecodeError(f"{label}:truncated-u32@{self.pos}")
        v = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return v

    def f32_finite(self, label: str) -> float:
        if self.pos + 4 > self.limit:
            raise SkeletalMorphDecodeError(f"{label}:truncated-f32@{self.pos}")
        v = struct.unpack_from("<f", self.data, self.pos)[0]
        self.pos += 4
        if not math.isfinite(v):
            raise SkeletalMorphDecodeError(f"{label}:nonfinite-float={v!r}@{self.pos - 4}")
        return v

    def pool_str(self, label: str) -> str | None:
        idx = self.i32(label)
        try:
            return self.strings.resolve(idx)
        except ValueError as exc:
            raise SkeletalMorphDecodeError(f"{label}:bad-pool-index={idx}:{exc}") from exc

    def str_array(self, label: str, max_items: int = 100_000) -> tuple[str | None, ...] | None:
        cnt = self.u32(label + ".count")
        if cnt == MEMORYPACK_NULL_COUNT:
            return None
        if cnt > max_items or cnt * 4 > self.limit - self.pos:
            raise SkeletalMorphDecodeError(f"{label}:bad-array-count={cnt}@{self.pos - 4}")
        return tuple(self.pool_str(f"{label}[{i}]") for i in range(cnt))


def _read_animation_curve(cur: _Cursor, label: str) -> dict[str, Any] | None:
    hdr = cur.u8(label + ".header")
    if hdr == 0xFF:
        if cur.stats is not None:
            cur.stats["null_unity_curve"] += 1
        return None
    if hdr != 3:
        raise SkeletalMorphDecodeError(f"{label}:curve-member-count={hdr};expected=3")
    pre_wrap = cur.i32(label + ".preWrapMode")
    post_wrap = cur.i32(label + ".postWrapMode")
    key_count = cur.i32(label + ".keyCount")
    if key_count == -1:
        return {"preWrapMode": pre_wrap, "postWrapMode": post_wrap, "keys": None}
    if key_count < 0 or key_count > 1_000_000 or key_count * 28 > cur.limit - cur.pos:
        raise SkeletalMorphDecodeError(f"{label}:bad-key-count={key_count}")
    keys: list[tuple[Any, ...]] = []
    for i in range(key_count):
        t, val, in_tan, out_tan, w_mode, in_w, out_w = struct.unpack_from("<4fi2f", cur.data, cur.pos)
        cur.pos += 28
        if not (math.isfinite(t) and math.isfinite(val) and math.isfinite(in_w) and math.isfinite(out_w)):
            raise SkeletalMorphDecodeError(f"{label}.keys[{i}]:nonfinite-scalar={(t, val, in_w, out_w)!r}")
        if math.isnan(in_tan) or math.isnan(out_tan):
            raise SkeletalMorphDecodeError(f"{label}.keys[{i}]:nan-tangent={(in_tan, out_tan)!r}")
        keys.append((t, val, in_tan, out_tan, w_mode, in_w, out_w))
    return {"preWrapMode": pre_wrap, "postWrapMode": post_wrap, "keys": tuple(keys)}


def _read_curve_list(cur: _Cursor, label: str) -> tuple[dict[str, Any] | None, ...] | None:
    cnt = cur.u32(label + ".count")
    if cnt == MEMORYPACK_NULL_COUNT:
        return None
    if cnt > 100_000 or cnt > cur.limit - cur.pos:
        raise SkeletalMorphDecodeError(f"{label}:bad-list-count={cnt}")
    out: list[dict[str, Any] | None] = []
    for i in range(cnt):
        item_label = f"{label}[{i}]"
        hdr = cur.u8(item_label + ".header")
        if hdr == 0xFF:
            out.append(None)
            continue
        if hdr != 2:
            raise SkeletalMorphDecodeError(f"{item_label}:member-count={hdr};expected=2")
        ctrl_name = cur.pool_str(item_label + ".ctrlName")
        if ctrl_name is None:
            raise SkeletalMorphDecodeError(f"{item_label}.ctrlName:unexpected-null")
        curve = _read_animation_curve(cur, item_label + ".curve")
        out.append({"ctrlName": ctrl_name, "curve": curve})
    return tuple(out)


def _read_ctrl_value_list(cur: _Cursor, label: str) -> tuple[tuple[str | None, float], ...] | None:
    cnt = cur.u32(label + ".count")
    if cnt == MEMORYPACK_NULL_COUNT:
        return None
    if cnt > 100_000 or cnt > cur.limit - cur.pos:
        raise SkeletalMorphDecodeError(f"{label}:bad-list-count={cnt}")
    out: list[tuple[str | None, float]] = []
    for i in range(cnt):
        item_label = f"{label}[{i}]"
        hdr = cur.u8(item_label + ".header")
        if hdr == 0xFF:
            out.append((None, 0.0))
            continue
        if hdr != 2:
            raise SkeletalMorphDecodeError(f"{item_label}:member-count={hdr};expected=2")
        ctrl_name = cur.pool_str(item_label + "._ctrlName")
        if ctrl_name is None:
            raise SkeletalMorphDecodeError(f"{item_label}._ctrlName:unexpected-null")
        val = cur.f32_finite(item_label + "._value")
        out.append((ctrl_name, val))
    return tuple(out)


def _read_pose_object(cur: _Cursor, label: str, *, allow_null: bool) -> dict[str, Any] | None:
    hdr = cur.u8(label + ".header")
    if hdr == 0xFF:
        if not allow_null:
            raise SkeletalMorphDecodeError(f"{label}:unexpected-null-root")
        return None
    if hdr != 9:
        raise SkeletalMorphDecodeError(f"{label}:member-count={hdr};expected=9")
    brow_l = _read_ctrl_value_list(cur, label + ".browValueL")
    brow_r = _read_ctrl_value_list(cur, label + ".browValueR")
    eye_l = _read_ctrl_value_list(cur, label + ".eyeValueL")
    eye_r = _read_ctrl_value_list(cur, label + ".eyeValueR")
    is_additive = cur.bool(label + ".isAdditivePose")
    mouth = _read_ctrl_value_list(cur, label + ".mouthValue")
    name = cur.pool_str(label + ".name")
    other = _read_ctrl_value_list(cur, label + ".otherValue")
    schema_version = cur.i32(label + ".schemaVersion")
    if schema_version != CURRENT_SCHEMA_VERSION:
        raise SkeletalMorphDecodeError(f"{label}:schemaVersion={schema_version};expected={CURRENT_SCHEMA_VERSION}")
    return {
        "kind": "pose",
        "schemaVersion": schema_version,
        "name": name,
        "isAdditivePose": is_additive,
        "browValueL": brow_l,
        "browValueR": brow_r,
        "eyeValueL": eye_l,
        "eyeValueR": eye_r,
        "mouthValue": mouth,
        "otherValue": other,
    }


def _read_anim_object(cur: _Cursor, label: str) -> dict[str, Any]:
    hdr = cur.u8(label + ".header")
    if hdr != 15:
        raise SkeletalMorphDecodeError(f"{label}:member-count={hdr};expected=15")
    brow_l = _read_curve_list(cur, label + ".browCurveL")
    brow_r = _read_curve_list(cur, label + ".browCurveR")
    duration = cur.f32_finite(label + ".duration")
    eye_l = _read_curve_list(cur, label + ".eyeCurveL")
    eye_r = _read_curve_list(cur, label + ".eyeCurveR")
    is_additive = cur.bool(label + ".isAdditiveClip")
    is_override = cur.bool(label + ".isOverride")
    is_pause_blink = cur.bool(label + ".isPauseAutoBlink")
    l_ear = _read_curve_list(cur, label + ".lEarCurve")
    mouth = _read_curve_list(cur, label + ".mouthCurve")
    name = cur.pool_str(label + ".name")
    other = _read_curve_list(cur, label + ".otherCurve")
    r_ear = _read_curve_list(cur, label + ".rEarCurve")
    schema_version = cur.i32(label + ".schemaVersion")
    if schema_version != CURRENT_SCHEMA_VERSION:
        raise SkeletalMorphDecodeError(f"{label}:schemaVersion={schema_version};expected={CURRENT_SCHEMA_VERSION}")
    tag_id = cur.i32(label + ".tagId")
    return {
        "kind": "animation",
        "schemaVersion": schema_version,
        "name": name,
        "tagId": tag_id,
        "duration": duration,
        "isAdditiveClip": is_additive,
        "isOverride": is_override,
        "isPauseAutoBlink": is_pause_blink,
        "browCurveL": brow_l,
        "browCurveR": brow_r,
        "eyeCurveL": eye_l,
        "eyeCurveR": eye_r,
        "lEarCurve": l_ear,
        "mouthCurve": mouth,
        "otherCurve": other,
        "rEarCurve": r_ear,
    }


def _read_emotion_object(cur: _Cursor, label: str) -> dict[str, Any]:
    hdr = cur.u8(label + ".header")
    if hdr != 12:
        raise SkeletalMorphDecodeError(f"{label}:member-count={hdr};expected=12")
    blink_anim_path = cur.pool_str(label + ".blinkAnimationJsonPath")
    blink_interval = cur.f32_finite(label + ".blinkInterval")
    blink_rand = cur.f32_finite(label + ".blinkIntervalRandomRange")
    blink_speed = cur.f32_finite(label + ".blinkSpeed")
    remained_deg = cur.f32_finite(label + ".emotionRemainedDegree")
    micro_paths = cur.str_array(label + ".microExpressionPoseJsonPaths")
    name = cur.pool_str(label + ".name")
    lips_type = cur.i32(label + ".phonemePoseLipsType")
    if lips_type not in PHONEME_POSE_LIPS_TYPES:
        raise SkeletalMorphDecodeError(f"{label}:unknown-PhonemePoseLipsType={lips_type}")
    pose = _read_pose_object(cur, label + ".pose", allow_null=True)
    schema_version = cur.i32(label + ".schemaVersion")
    if schema_version != CURRENT_SCHEMA_VERSION:
        raise SkeletalMorphDecodeError(f"{label}:schemaVersion={schema_version};expected={CURRENT_SCHEMA_VERSION}")
    speye_path = cur.pool_str(label + ".speyeAnimationJsonPath")
    speye_speed = cur.f32_finite(label + ".speyeAnimationSpeed")
    return {
        "kind": "emotion",
        "schemaVersion": schema_version,
        "name": name,
        "blinkAnimationJsonPath": blink_anim_path,
        "blinkInterval": blink_interval,
        "blinkIntervalRandomRange": blink_rand,
        "blinkSpeed": blink_speed,
        "emotionRemainedDegree": remained_deg,
        "microExpressionPoseJsonPaths": micro_paths,
        "phonemePoseLipsType": lips_type,
        "pose": pose,
        "speyeAnimationJsonPath": speye_path,
        "speyeAnimationSpeed": speye_speed,
    }


def _read_lipsync_object(cur: _Cursor, label: str) -> dict[str, Any]:
    hdr = cur.u8(label + ".header")
    if hdr != 2:
        raise SkeletalMorphDecodeError(f"{label}:member-count={hdr};expected=2")
    cnt = cur.u32(label + ".entries.count")
    entries: tuple[dict[str, Any] | None, ...] | None
    if cnt == MEMORYPACK_NULL_COUNT:
        entries = None
    else:
        if cnt > 10_000 or cnt > cur.limit - cur.pos:
            raise SkeletalMorphDecodeError(f"{label}.entries:bad-count={cnt}")
        items: list[dict[str, Any] | None] = []
        for i in range(cnt):
            el = f"{label}.entries[{i}]"
            ehdr = cur.u8(el + ".header")
            if ehdr == 0xFF:
                items.append(None)
                continue
            if ehdr != 2:
                raise SkeletalMorphDecodeError(f"{el}:member-count={ehdr};expected=2")
            lips_type = cur.i32(el + ".lipsType")
            if lips_type not in PHONEME_POSE_LIPS_TYPES:
                raise SkeletalMorphDecodeError(f"{el}:unknown-PhonemePoseLipsType={lips_type}")
            pose_paths = cur.str_array(el + ".poseJsonPaths")
            items.append({"lipsType": lips_type, "poseJsonPaths": pose_paths})
        entries = tuple(items)
    schema_version = cur.i32(label + ".schemaVersion")
    if schema_version != CURRENT_SCHEMA_VERSION:
        raise SkeletalMorphDecodeError(f"{label}:schemaVersion={schema_version};expected={CURRENT_SCHEMA_VERSION}")
    return {"kind": "lip_sync", "schemaVersion": schema_version, "entries": entries}


def decode_skeletal_morph_bytes(
    data: bytes,
    virtual_or_rel_path: str,
    *,
    strings: StringPool | None,
    stats: Counter | None = None,
) -> dict[str, Any]:
    """Strictly decode one SkeletalMorph payload by its authenticated path kind."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("skeletal-morph:data-must-be-bytes")
    if not data:
        raise SkeletalMorphDecodeError("skeletal-morph:empty-payload")
    if strings is None:
        raise SkeletalMorphDecodeError("skeletal-morph:string-pool-required")
    kind = route_skeletal_morph_path(virtual_or_rel_path)
    cur = _Cursor(data, strings, stats)
    if kind == "animation":
        decoded = _read_anim_object(cur, "SkeletalMorphAnimJsonData")
    elif kind == "pose":
        decoded = _read_pose_object(cur, "SkeletalMorphPoseJsonData", allow_null=False)
        assert decoded is not None
    elif kind == "emotion":
        decoded = _read_emotion_object(cur, "SkeletalMorphEmotionJsonData")
    else:
        decoded = _read_lipsync_object(cur, "SkeletalMorphLipSyncJsonData")
    if cur.pos != cur.limit:
        raise SkeletalMorphDecodeError(f"skeletal-morph:{kind}:trailing-bytes={cur.limit - cur.pos}")
    return decoded


def frame_skeletal_morph(
    data: bytes,
    virtual_or_rel_path: str,
    *,
    strings: StringPool | None,
    stats: Counter | None = None,
) -> dict[str, Any]:
    """Return a compact JSON-safe framing summary for corpus and schema coverage."""
    decoded = decode_skeletal_morph_bytes(data, virtual_or_rel_path, strings=strings, stats=stats)
    kind = decoded["kind"]
    member_count = {"animation": 15, "pose": 9, "emotion": 12, "lip_sync": 2}[kind]
    summary: dict[str, Any] = {
        "status": "exact_current_schema",
        "schemaStatus": "named_exact",
        "wholeSchemaExact": True,
        "physicalEOF": True,
        "rootKind": kind,
        "serializedMemberCount": member_count,
        "schemaVersion": decoded["schemaVersion"],
        "bytesConsumed": len(data),
    }
    if kind == "animation":
        curve_counts: dict[str, int | None] = {}
        key_total = 0
        for fname in ANIM_CURVE_FIELDS:
            lst = decoded[fname]
            if lst is None:
                curve_counts[fname] = None
            else:
                curve_counts[fname] = len(lst)
                for item in lst:
                    if item is not None and item["curve"] is not None and item["curve"]["keys"] is not None:
                        key_total += len(item["curve"]["keys"])
        summary["curveCounts"] = curve_counts
        summary["keyframeCount"] = key_total
    elif kind == "pose":
        summary["valueCounts"] = {
            fname: (None if decoded[fname] is None else len(decoded[fname]))
            for fname in POSE_VALUE_FIELDS
        }
    elif kind == "emotion":
        pose = decoded["pose"]
        summary["phonemePoseLipsType"] = PHONEME_POSE_LIPS_TYPES[decoded["phonemePoseLipsType"]]
        summary["microExpressionCount"] = (
            None if decoded["microExpressionPoseJsonPaths"] is None else len(decoded["microExpressionPoseJsonPaths"])
        )
        summary["hasPose"] = pose is not None
    else:
        entries = decoded["entries"]
        summary["entryCount"] = None if entries is None else len(entries)
    return summary


__all__ = [
    "ANIM_CURVE_FIELDS",
    "POSE_VALUE_FIELDS",
    "SkeletalMorphDecodeError",
    "decode_skeletal_morph_bytes",
    "frame_skeletal_morph",
    "route_skeletal_morph_path",
]
