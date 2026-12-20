"""Which exported HGRP shaders draw colour into the forward view.

A Material's ``m_Shader`` PathID names an exported shader file
``<Unity>/Shader/<name>_p<PATHID>.shader`` (the PathID is the unsigned 64-bit
hex of the signed id). Those files keep each pass's fixed-function header:
``Name``, ``Tags { "LIGHTMODE" = ... }``, ``Blend`` and ``ColorMask``.
Several retail effect shaders never write colour into the camera target,
so a viewer that draws every mesh with a colour shader shows them as solid
or textured cards that the game never displays:

* ``depth``: every pass is the literal ``Blend Zero One, Zero One`` (the
  target is left unchanged), as in ``HGRP/Effect/VFXTransparentDepthOnly``.
  Property-bound blends are exported with indexed render-target blocks
  (``Blend 0 ...``), so the unindexed literal is a fixed state, not an
  unresolved property;
* ``distortion``: every pass has LightMode ``Distortion`` (VFXRefract,
  VFXRadialBlur, VFXWaterRefract, ...). They write the screen-space
  refraction buffer that a later pass uses to offset the scene;
* ``decal``: every pass has LightMode ``VFXDecal`` or ``ForwardDecal`` from a
  projector shader. The mesh is a projection volume tested against scene
  depth, not a visible surface;
* ``volume``: every pass voxelizes local fog (``VolumerticFogVoxelization``);
* ``dither``: a ``DepthOnly`` pass plus colour passes that all test
  ``ZTest Equal`` with ``ZWrite Off`` (``VFXDitherAlpha``,
  ``VFXDitherAlphaNoLighting``, ``VFXWaterDitherAlpha``). Their DepthOnly
  fragment discards against screen-space interleaved-gradient noise, so the
  colour pass only shades the surviving pixels: an opaque, dithered surface.
  Unlike the other roles this one does draw colour.

Evidence tier: ``direct`` for the pass headers. The roles are interpretations
of HGRP LightMode names and fixed blend states. Shaders with any other
LightMode (ForwardOnly, GBuffer, SRPDefaultUnlit, ...) or with
property-driven blends return ``None``: they may draw colour.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_PASS_DEPTH = "Blend Zero One, Zero One"
_DISTORTION_MODES = frozenset({"distortion"})
# HGRP/WaterDecal passes write the water system's decal buffers (consumed by
# the water surface shader), never the scene colour, so they share the role.
_DECAL_MODES = frozenset({"vfxdecal", "forwarddecal", "waterdecal", "waterdecaldisplacement",
                          "waterdecaldeferred"})
_VOLUME_MODES = frozenset({"volumerticfogvoxelization"})
_LIGHTMODE = re.compile(r'"LIGHTMODE" = "([^"]+)"')


def shader_path_id_hex(path_id: int) -> str:
    """The exported file suffix for a (signed) Unity PathID."""
    return format(int(path_id) & 0xFFFFFFFFFFFFFFFF, "016X")


def read_shader_passes(path: Path) -> list[dict]:
    """Pass headers in file order: ``{"name", "lightMode", "states": [...]}``.

    A pass starts at a one-space ``Pass {`` line; its header lines are indented
    by two spaces. Program bodies are indented further and are skipped.
    """
    passes: list[dict] = []
    current: dict | None = None
    with open(path, "rb") as handle:
        for raw in handle:
            if not raw.startswith(b" ") or raw.startswith(b"   "):
                continue
            line = raw.decode("utf-8", "replace").rstrip()
            if line == " Pass {":
                current = {"name": "", "lightMode": "", "states": [], "ztest": ""}
                passes.append(current)
            elif current is None:
                continue
            elif line.startswith('  Name "'):
                current["name"] = line[len('  Name "'):-1]
            elif line.startswith("  Tags {"):
                match = _LIGHTMODE.search(line)
                if match:
                    current["lightMode"] = match.group(1)
            elif line.startswith(("  Blend", "  ColorMask")):
                current["states"].append(line.strip())
            elif line.startswith("  ZTest "):
                current["ztest"] = line.strip()[len("ZTest "):]
    return passes


def shader_colour_role(passes: list[dict]) -> str | None:
    """``depth``/``distortion``/``decal``/``volume`` when no pass draws colour,
    ``dither`` for a depth-prepass dithered surface, else None."""
    if not passes:
        return None
    modes = {str(item.get("lightMode") or "").lower() for item in passes}
    if modes <= _DISTORTION_MODES:
        return "distortion"
    if modes <= _DECAL_MODES:
        return "decal"
    if modes <= _VOLUME_MODES:
        return "volume"
    if all(item.get("states") == [_PASS_DEPTH] for item in passes):
        return "depth"
    colour = [item for item in passes if str(item.get("lightMode") or "").lower() != "depthonly"]
    if colour and len(colour) < len(passes) and all(item.get("ztest") == "Equal" for item in colour):
        return "dither"
    return None


class ShaderRoles:
    """Shader PathID -> colour role for one exported ``Shader`` folder."""

    def __init__(self, shader_dir: Path):
        self.files: dict[str, Path] = {}
        if shader_dir.is_dir():
            for path in shader_dir.glob("*_p*.shader"):
                suffix = path.stem.rsplit("_p", 1)[-1].upper()
                if len(suffix) == 16:
                    self.files[suffix] = path

    @lru_cache(maxsize=None)
    def role(self, path_id_hex: str) -> str | None:
        path = self.files.get(path_id_hex.upper())
        return shader_colour_role(read_shader_passes(path)) if path else None

    @staticmethod
    def _material_shader_id(material_payload: dict) -> str | None:
        shader = material_payload.get("m_Shader") or {}
        path_id = shader.get("m_PathID") if isinstance(shader, dict) else None
        if not isinstance(path_id, int) or not path_id:
            return None
        return shader_path_id_hex(path_id)

    def material_role(self, material_payload: dict) -> str | None:
        path_id = self._material_shader_id(material_payload)
        return self.role(path_id) if path_id else None

    def material_shader(self, material_payload: dict) -> str | None:
        """Exported shader file name without its ``_p<PathID>`` suffix
        (e.g. ``HGRP_Erosion``) for the material's exact ``m_Shader`` link."""
        path_id = self._material_shader_id(material_payload)
        path = self.files.get(path_id.upper()) if path_id else None
        return path.stem.rsplit("_p", 1)[0] if path else None
