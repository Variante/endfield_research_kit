"""Authenticate the MultiTriggerData MemoryPack wrappers and trigger shape enum."""
from __future__ import annotations

if __name__ == "__main__" and not __package__:
    raise SystemExit("Run python -m scripts.game_data.multi_trigger_native")

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from scripts.common import NATIVE_EVIDENCE_VALIDATED, check_installed_native_inputs
from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.il2cpp.native_image import native_validation_failure, open_native_image
from scripts.game_data.il2cpp.rgctx_symbols import validate_claims
from scripts.game_data.levelscript_family_regenerate import Build, open_selected_build
from scripts.game_data.levelscript_reader_inputs import (
    reader_input_changes,
    snapshot_complete_reader_inputs,
)
from scripts.game_data.memorypack import generated_reader_sources, pooled_source_helper

SCHEMA = "endfield.multi-trigger-native.v1"
LABEL = "multiTriggerNative"
DEFAULT_CONTRACT = CONTRACTS_DIR / "multi_trigger_native.json"

WRAPPERS = (
    "Beyond.MemoryPack.Beyond_Gameplay_MultiTriggerDataForMemoryPack",
    "Beyond.MemoryPack.Beyond_Gameplay_SingleMultiTriggerDataForMemoryPack",
    "Beyond.MemoryPack.Beyond_Gameplay_SingleTriggerDataForMemoryPack",
)
TRIGGER_SHAPES = {
    0: "None",
    1: "Box",
    2: "Sphere",
    3: "PolyLine",
    4: "Infinite",
}
TRIGGER_SHAPE_ENUM_MEMBERS = [{"id": k, "name": v} for k, v in sorted(TRIGGER_SHAPES.items())]

BOUNDARY = {
    "exact": (
        "Complete generated concrete reader programs, code windows, ordered member reads, "
        "and setter field offsets for MultiTriggerData, SingleMultiTriggerData, and "
        "SingleTriggerData, plus the EInteractiveTriggerShape enum domain."
    ),
    "direct": (
        "Dictionary<ulong, List<SingleMultiTriggerData>> and List<SingleTriggerData> / "
        "List<Vector3> ReadPackable contexts and unmanaged Vector3 / scalar reads."
    ),
    "conditional": (
        "Initialized formatter provider registrations and contiguous buffered payloads "
        "closing at physical EOF."
    ),
    "unresolved": (
        "Runtime PostProcess serverId indexing, trigger volume intersection evaluation, "
        "and interactive direction checks."
    ),
}


def derive(image: Any, pins: dict[str, str]) -> dict[str, Any]:
    build = Build(image, pins)
    derived = generated_reader_sources.derive_many(image, pins, WRAPPERS)
    owners = derived.get("owners", [])
    if len(owners) != len(WRAPPERS) or any(o.get("status") != "complete-reader-source-proved" for o in owners):
        raise ValueError(f"{LABEL}.unproved-owners:{[o.get('status') for o in owners]}")
    enum_proof = build.derive_enum(
        {
            "typeName": "Beyond.Gameplay.EInteractiveTriggerShape",
            "typeDefinition": 0,
            "backingType": "int",
            "width": 4,
            "members": TRIGGER_SHAPE_ENUM_MEMBERS,
        }
    )
    return json.loads(
        json.dumps(
            {
                "triggerShapeEnum": enum_proof,
                "owners": [o["proof"] for o in owners],
            }
        )
    )


def validate_multi_trigger_native_contract(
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
        if path.read_bytes() != raw:
            raise ValueError(f"{LABEL}.declaration-drift")
        sources_after = snapshot_complete_reader_inputs()
        if sources_before != sources_after:
            raise ValueError(f"{LABEL}.reader-sources-changed:{reader_input_changes(sources_before, sources_after)}")
        return {"status": "validated", "nativeInputs": pins, "evidenceBoundary": BOUNDARY}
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
            result = validate_multi_trigger_native_contract(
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
        result = validate_multi_trigger_native_contract(
            contract_path=args.contract,
            game_root=args.game_root,
            gameassembly=args.gameassembly,
            metadata=args.metadata,
        )
    print(json.dumps(result, indent=2))
    raise SystemExit(result["status"] != "validated")
