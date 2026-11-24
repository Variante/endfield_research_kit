"""The native-input gate for Audio semantic recovery.

Audio's native rows (managed/custom-state/voice-trigger callsites, voice and
music routes, ModelView routes, runtime-system anchors) are reviewed by type
and method name in ``scripts/game_data/contracts/audio_native.json`` with no
build field, and ``native_callsite_rederivation`` re-proves each of them on
the selected build. This module only measures that selection:
:func:`validate_native_audio_evidence` takes the explicit GameAssembly and
metadata paths and records their digests, and every native row is published
only from the re-derivation an Audio operation runs on that measured pair.
No row is ever published from a previous build's addresses.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.common import check_installed_native_inputs, native_evidence_required


# Stable ids of the published native mappings; rows carry them, the contract
# names the routes they come from.
NATIVE_VOICE_TRIGGER_MAPPING_ID = (
    "gameassembly-2026-08-13-native-voice-response-trigger-callsites"
)
ANIMATION_VOICE_TRIGGER_MAPPING_ID = (
    "gameassembly-2026-08-13-animator-mono-trigger-voice"
)
MODEL_VIEW_STATE_AUDIO_MAPPING_ID = (
    "gameassembly-2026-08-20-model-view-state-normal-audio-event"
)
MODEL_VIEW_POSITIONED_AUDIO_MAPPING_ID = (
    "gameassembly-2026-08-20-model-view-positioned-audio-branches"
)


@dataclass(frozen=True)
class NativeAudioEvidence:
    """The measured native pair an Audio operation re-derives its rows on."""

    metadata_path: Path | None
    gameassembly_path: Path | None
    status: str
    metadata_sha256: str = ""
    gameassembly_sha256: str = ""
    reason: str = ""
    # ``False`` is retained for directly constructed synthetic contexts used
    # by unit tests.  Only validate_native_audio_evidence sets this after the
    # explicit GameAssembly + metadata gate has measured the supplied files.
    gate_verified: bool = False
    # Explicit lexical Audio operation only; never a saved or global proof.
    catalog_operation: Any = None

    @property
    def validated(self) -> bool:
        return self.status == "validated"

    def unavailable_contract(self, native_mapping_id: str) -> dict[str, Any]:
        """Return a diagnostic without publishing unproven native facts."""

        return {
            "nativeMappingId": native_mapping_id,
            "status": self.status,
            "reason": self.reason,
            "metadataSha256": self.metadata_sha256 or None,
            "gameAssemblySha256": self.gameassembly_sha256 or None,
        }


def validate_native_audio_evidence(
    metadata_path: Path | None,
    gameassembly_path: Path | None,
) -> NativeAudioEvidence:
    """Measure the explicitly selected native pair; no build is preferred.

    ``validated`` means both files exist and were hashed. It admits no row by
    itself: every native row is re-proved by name on this pair.
    """

    missing = [
        label
        for label, path in (
            ("global-metadata.dat", metadata_path),
            ("GameAssembly.dll", gameassembly_path),
        )
        if path is None or not path.is_file()
    ]
    if missing:
        result = NativeAudioEvidence(
            metadata_path,
            gameassembly_path,
            "missing",
            reason="missing native input(s): " + ", ".join(missing),
        )
        if native_evidence_required():
            raise RuntimeError(
                "Audio native evidence required but unavailable: " + result.reason
            )
        return result

    assert metadata_path is not None and gameassembly_path is not None
    measured = check_installed_native_inputs(
        gameassembly=gameassembly_path,
        metadata=metadata_path,
    )
    result = NativeAudioEvidence(
        measured.metadata,
        measured.gameassembly,
        measured.status,
        measured.metadata_sha256,
        measured.gameassembly_sha256,
        measured.detail,
        True,
    )
    if not result.validated and native_evidence_required():
        raise RuntimeError(
            "Audio native evidence required but not measured: "
            f"{result.status}: {result.reason}"
        )
    return result


__all__ = [
    "ANIMATION_VOICE_TRIGGER_MAPPING_ID",
    "MODEL_VIEW_POSITIONED_AUDIO_MAPPING_ID",
    "MODEL_VIEW_STATE_AUDIO_MAPPING_ID",
    "NATIVE_VOICE_TRIGGER_MAPPING_ID",
    "NativeAudioEvidence",
    "validate_native_audio_evidence",
]
