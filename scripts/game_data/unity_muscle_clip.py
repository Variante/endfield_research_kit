"""Sample the curve blocks of a serialized AnimationClip's ``m_MuscleClip``.

Clips that carry no ACL buffer (``m_AclCompressedBuffer`` empty, e.g. some
cutscene loops) keep their keys in Unity's three classic blocks under
``m_MuscleClip.m_Clip``. Their curves are numbered in one sequence:
streamed curves first, then dense, then constant, so curve ``i`` belongs to
the ``m_ClipBindingConstant`` binding that covers it (``curve_bindings``).

- ``m_StreamedClip.data`` is a u32 word stream of frames
  ``f32 time, u32 key count, key count x (i32 curve, f32 a, b, c, d)``. A key
  holds the cubic ``((a*x + b)*x + c)*x + d`` with ``x`` measured from its
  frame's time, valid until the next key of the same curve. The first frame
  sits at ``-FLT_MAX`` and the last at ``+inf``.
- ``m_DenseClip.m_SampleArray`` holds ``m_FrameCount`` rows of
  ``m_CurveCount`` floats from ``m_BeginTime`` at ``m_SampleRate``, linearly
  interpolated.
- ``m_ConstantClip.data`` holds one value per remaining curve.

What this proves: the per-curve values the serialized blocks encode at the
requested times, and which binding and component each curve drives. It does
not evaluate root motion (``m_DeltaPose``/``m_StartX``), loop blending or
mirroring, which ``m_MuscleClip`` settings apply at runtime.
"""

from __future__ import annotations

import bisect
import struct
from typing import Any, Iterable

TRANSFORM_WIDTH = {1: 3, 2: 4, 3: 3, 4: 3}  # position, quaternion, scale, euler


class MuscleClipError(ValueError):
    pass


def binding_width(binding: dict[str, Any]) -> int:
    """Number of curves one ``GenericBinding`` consumes."""
    if binding.get("typeID") in ("Transform", 4):
        return TRANSFORM_WIDTH.get(int(binding.get("attribute") or 0), 1)
    return 1


def curve_bindings(bindings: Iterable[dict[str, Any]]) -> list[tuple[int, int]]:
    """``(binding index, component)`` for every curve, in curve order."""
    out: list[tuple[int, int]] = []
    for index, binding in enumerate(bindings):
        out.extend((index, component) for component in range(binding_width(binding)))
    return out


def _words(data: list[int]) -> bytes:
    return struct.pack(f"<{len(data)}I", *(int(v) & 0xFFFFFFFF for v in data))


def streamed_keys(data: list[int], curve_count: int) -> list[tuple[list[float], list[tuple[float, float, float, float]]]]:
    """Per streamed curve: key times and their cubic coefficients ``(a, b, c, d)``."""
    raw = _words(data)
    keys: list[tuple[list[float], list[tuple[float, float, float, float]]]] = [([], []) for _ in range(curve_count)]
    pos = 0
    while pos < len(raw):
        if pos + 8 > len(raw):
            raise MuscleClipError(f"streamed clip frame header truncated at byte {pos}")
        time, count = struct.unpack_from("<fI", raw, pos)
        pos += 8
        if pos + count * 20 > len(raw):
            raise MuscleClipError(f"streamed clip frame at {time} declares {count} keys past the data end")
        for _ in range(count):
            curve, a, b, c, d = struct.unpack_from("<i4f", raw, pos)
            pos += 20
            if not 0 <= curve < curve_count:
                raise MuscleClipError(f"streamed key curve {curve} outside 0..{curve_count - 1}")
            keys[curve][0].append(time)
            keys[curve][1].append((a, b, c, d))
    return keys


def sample_curves(muscle_clip: dict[str, Any], times: list[float]) -> list[list[float]]:
    """Every curve's value at each of ``times`` (rows are times)."""
    clip = muscle_clip.get("m_Clip") or {}
    streamed = clip.get("m_StreamedClip") or {}
    dense = clip.get("m_DenseClip") or {}
    constant = [float(v) for v in (clip.get("m_ConstantClip") or {}).get("data") or []]
    streamed_count = int(streamed.get("curveCount") or 0)
    keys = streamed_keys(streamed.get("data") or [], streamed_count)
    for curve, (key_times, _) in enumerate(keys):
        if not key_times:
            raise MuscleClipError(f"streamed curve {curve} has no keys")
    dense_count = int(dense.get("m_CurveCount") or 0)
    dense_frames = int(dense.get("m_FrameCount") or 0) if dense_count else 0
    samples = [float(v) for v in dense.get("m_SampleArray") or []]
    if dense_count and len(samples) < dense_frames * dense_count:
        raise MuscleClipError(f"dense clip has {len(samples)} samples, expected {dense_frames} x {dense_count}")
    dense_rate = float(dense.get("m_SampleRate") or 0.0)
    dense_begin = float(dense.get("m_BeginTime") or 0.0)
    rows = []
    for time in times:
        row = []
        for key_times, coeffs in keys:
            k = max(0, bisect.bisect_right(key_times, time) - 1)
            a, b, c, d = coeffs[k]
            x = time - key_times[k] if key_times[k] > -1e30 else 0.0
            row.append(((a * x + b) * x + c) * x + d)
        if dense_count:
            f = min(max((time - dense_begin) * dense_rate, 0.0), dense_frames - 1)
            i = int(f)
            j = min(i + 1, dense_frames - 1)
            w = f - i
            row.extend(
                samples[i * dense_count + n] * (1.0 - w) + samples[j * dense_count + n] * w for n in range(dense_count)
            )
        row.extend(constant)
        rows.append(row)
    return rows
