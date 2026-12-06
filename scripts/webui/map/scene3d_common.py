"""Shared stdlib-only primitives for Map 3D builders (`scene3d`, `prop3d`, `npc3d`).

Centralizes color-space conversion, Unity PathID formatting, UI text cleanup,
and lightweight OBJ metadata scanning so individual builders do not duplicate
identical low-level helpers.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any


def pid_hex(value: int) -> str:
    """Format a signed or unsigned 64-bit Unity PathID as 16 uppercase hex digits."""
    return f"{int(value) & ((1 << 64) - 1):016X}"


def srgb_to_linear(value: float) -> float:
    """Unity `Mathf.GammaToLinearSpace` (IEC 61966-2-1 below 1.0, 2.2 power for HDR > 1.0)."""
    x = max(0.0, float(value))
    if x <= 0.04045:
        return x / 12.92
    return ((x + 0.055) / 1.055) ** 2.4 if x < 1.0 else x ** 2.2


def clean_text(val: Any) -> str:
    """Strip Unity rich-text tags and `{#...}` tokens, collapsing whitespace."""
    if not val:
        return ""
    s = re.sub(r"<[^>]+>", "", str(val))
    s = re.sub(r"\{#[^}]*\}", "", s)
    return re.sub(r"\s+", " ", s).strip()


def count_obj_submeshes(path: Path) -> int:
    """Count non-empty `g` face groups in an exported OBJ file (minimum 1)."""
    if not path.is_file():
        return 1
    group_has_faces: list[bool] = []
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("g "):
                    group_has_faces.append(False)
                elif line.startswith("f ") and group_has_faces:
                    group_has_faces[-1] = True
    except OSError:
        return 1
    return max(1, sum(1 for h in group_has_faces if h))


def count_obj_vertices(path: Path) -> int:
    """Count `v ` vertex lines in an exported OBJ file."""
    if not path.is_file():
        return 0
    cnt = 0
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("v "):
                    cnt += 1
    except OSError:
        return 0
    return cnt
