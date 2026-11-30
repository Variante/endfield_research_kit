"""Current-build LevelScript union tags, looked up by type name.

Every LevelScript record is keyed by ``(union tag, serialized member count)``,
and a client update renumbers the tags: a tag is the type's rank among its
family's wrappers, so any inserted type shifts everything after it. Code that
names a pair as a literal therefore goes stale silently. Name the type
instead and resolve it here.

``contracts/levelscript_union_tags.json`` records, for every family in
``FAMILY_BASES`` (the LevelScript unions plus the ability, condition,
selector, function-area and spawner-action unions that renumber the same
way), every wrapper's tag (read from its native formatter switch by
``memorypack.union_dispatch``) and member count (from
``memorypack.wrapper_members``). It is regenerated, not reviewed row by row:
``--regenerate --write`` rewrites it for the installed build. When the
installed build differs, every lookup returns a unique placeholder that no
scanned record can equal, so consumers stay fail-closed rather than keyed to
another build's numbers.

A codec that reads a fixed field order names its layouts with the member
count it reads and keys its dispatch by ``routes``: a layout is admitted only
while the build validates and its current member count is the reviewed one.

Run as: python -m scripts.game_data.levelscript_union_tags --regenerate [--write]
"""
from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType
from functools import lru_cache
from pathlib import Path
from typing import Any

from scripts.common import (
    NATIVE_EVIDENCE_VALIDATED, check_installed_native_inputs, resolve_installed_native_inputs,
)
from scripts.game_data.contracts import CONTRACTS_DIR
from scripts.game_data.memorypack.operation_native_validation import _read_reader_input

SCHEMA = "endfield.levelscript-union-tags.v1"
DEFAULT_CONTRACT = CONTRACTS_DIR / "levelscript_union_tags.json"
_ACTIVE_TABLES = ContextVar("authenticated_levelscript_union_tables", default=None)
FAMILY_BASES = {
    "ActionBase": "Beyond_Gameplay_Actions_ActionBaseForMemoryPack",
    "PureGetter": "Beyond_Gameplay_Actions_PureGetterForMemoryPack",
    "ActionHeader": "Beyond_Gameplay_Actions_ActionHeaderForMemoryPack",
    # Not a LevelScript family, but BuffData and SkillData readers key their
    # ability actions the same way and go stale the same way.
    "AbilityActionData": "Beyond_Gameplay_Core_AbilityAction_AbilityActionDataForMemoryPack",
    "GameCondition": "Beyond_Gameplay_GameConditionForMemoryPack",
    "BaseComponentData": "Beyond_Gameplay_BaseComponentDataForMemoryPack",
    # The selector unions inside every TargetSettings (Buff/Skill finders,
    # validators and post-processors) renumber the same way.
    "SelectorFinder": "Beyond_Gameplay_Core_Selector_Finder_DataForMemoryPack",
    "SelectorValidator": "Beyond_Gameplay_Core_Selector_Validator_DataForMemoryPack",
    "SelectorPostProcessor": "Beyond_Gameplay_Core_Selector_PostProcessor_DataForMemoryPack",
    "LevelScriptModuleData": "Beyond_Gameplay_LevelScriptModuleDataForMemoryPack",
    # Conditions nested in LevelData function areas and interactive progress
    # locks, the function-area settings union, and SpawnerConfig wave actions.
    "ConditionRuntimeBase": "Beyond_Gameplay_ConditionRuntimeBaseForMemoryPack",
    "FunctionAreaSpecificData": "Beyond_Gameplay_LevelFunctionAreaData_FunctionAreaSpecificDataForMemoryPack",
    "SpawnerActionData": "Beyond_Gameplay_SpawnerActionDataForMemoryPack",
    "SpawnerPreprocessData": "Beyond_Gameplay_SpawnerPreprocess_DataForMemoryPack",
    # The two-member sub-action union inside NPC patrol points; its formatter
    # dispatches through a compare chain rather than a jump table.
    "PatrolSubActionData": "Beyond_Gameplay_Core_PatrolSubActionDataForMemoryPack",
}
_WRAPPER_PREFIXES = ("Beyond.MemoryPack.Beyond_Gameplay_Actions_", "Beyond.MemoryPack.Beyond_Gameplay_")
_WRAPPER_SUFFIX = "ForMemoryPack"


def short_name(wrapper_name: str) -> str:
    """``...Beyond_Gameplay_Actions_IfElseActionForMemoryPack`` -> ``IfElseAction``.

    Members declared directly in ``Beyond.Gameplay`` (``ActiveRopeAnim``) lose
    that shorter prefix instead; ``regenerate`` refuses if two types collide.
    """
    for prefix in _WRAPPER_PREFIXES:
        if wrapper_name.startswith(prefix):
            wrapper_name = wrapper_name[len(prefix):]
            break
    return wrapper_name.removesuffix(_WRAPPER_SUFFIX)


@lru_cache(maxsize=2)
def _tables(raw: bytes):
    contract=json.loads(raw.decode('utf-8-sig'))
    if contract.get('schema')!=SCHEMA:raise ValueError(f"schema={contract.get('schema')}")
    families=contract.get('families') or {}
    return contract,{family:{r['name']:(r['tag'],r['memberCount']) for r in rows} for family,rows in families.items()}, {family:{r['name']:r.get('wrapperName','') for r in rows} for family,rows in families.items()}


@contextmanager
def authenticated_tables(*, gameassembly: Path, metadata: Path,
                         contract_path: Path = DEFAULT_CONTRACT):
    """Reuse tag tables only between fresh declaration and binary bookends.

    Map control-path traversal asks for the same names on every edge. The
    scope admits exactly one selected native pair, hashes both actual files
    at entry and exit, and rejects changed declarations or root selection.
    Lookups outside this scope retain their original per-call gates.
    """
    declaration = Path(contract_path).resolve()
    arguments = (Path(gameassembly), Path(metadata))
    selected = tuple(path.resolve() for path in arguments)
    raw = declaration.read_bytes()
    contract, families, wrappers = _tables.__wrapped__(raw)
    pins = contract.get("nativeInputs") or {}
    expected = tuple(str(pins.get(name) or "").lower()
                     for name in ("gameAssemblySha256", "metadataSha256"))
    if any(len(pin) != 64 or any(c not in "0123456789abcdef" for c in pin)
           for pin in expected):
        raise ValueError("union-tags.scope: complete native hashes required")
    configured = tuple(Path(path).resolve() for path in resolve_installed_native_inputs())
    allow_default = configured == selected

    def confirm():
        if (Path(contract_path).resolve() != declaration
                or declaration.read_bytes() != raw):
            raise ValueError("union-tags.scope: declaration drift")
        if tuple(path.resolve() for path in arguments) != selected:
            raise ValueError("union-tags.scope: selected native path drift")
        for path, pin in zip(selected, expected):
            # Do not borrow the stat-based file hash cache for either bookend.
            with path.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != pin:
                raise ValueError(f"union-tags.scope: native content differs: {path.name}")
        if allow_default and tuple(Path(path).resolve() for path in
                                   resolve_installed_native_inputs()) != configured:
            raise ValueError("union-tags.scope: configured native selection drift")

    confirm()
    tables = MappingProxyType({family: MappingProxyType(rows)
                               for family, rows in families.items()})
    wrapper_tables = MappingProxyType({family: MappingProxyType(rows)
                                       for family, rows in wrappers.items()})
    token = _ACTIVE_TABLES.set((declaration, selected, allow_default, tables, wrapper_tables))
    try:
        yield
    finally:
        _ACTIVE_TABLES.reset(token)
        confirm()


def _load(contract_path: Path = DEFAULT_CONTRACT, *, gameassembly=None, metadata=None) -> tuple[dict[str, dict[str, tuple[int, int]]], dict[str, Any]]:
    if (gameassembly is None) != (metadata is None):
        return {}, {"status": "validation_failed", "detail": "both-selected-paths-required"}
    scope = _ACTIVE_TABLES.get()
    if scope is not None and Path(contract_path) == scope[0]:
        implicit = gameassembly is None and metadata is None
        explicit = (not implicit and
                    (Path(gameassembly), Path(metadata)) == scope[1])
        if explicit or (implicit and scope[2]):
            return scope[3], {"status": NATIVE_EVIDENCE_VALIDATED, "detail": ""}
    try:
        contract,families,_ = _tables(_read_reader_input(contract_path))
    except (OSError, UnicodeError, ValueError) as error:
        return {}, {"status": "validation_failed", "detail": str(error)[:400]}
    inputs = contract.get("nativeInputs") or {}
    selected = {} if gameassembly is None else dict(gameassembly=gameassembly, metadata=metadata)
    native = check_installed_native_inputs(
        str(inputs.get("gameAssemblySha256") or ""), str(inputs.get("metadataSha256") or ""), **selected)
    if native.status != NATIVE_EVIDENCE_VALIDATED:
        return {}, {"status": native.status, "detail": native.detail}
    return families, {"status": NATIVE_EVIDENCE_VALIDATED, "detail": ""}


def union_tags_audit() -> dict[str, Any]:
    return dict(_load()[1])


def type_name_for_tag(family: str, tag: int) -> str | None:
    """Return the authenticated current union's managed short-name token.

    This is diagnostic identity, not codec admission or a field-count claim.
    Missing/mismatched inputs and ambiguous tags name nothing.
    """
    families, audit = _load()
    if audit.get("status") != NATIVE_EVIDENCE_VALIDATED:
        return None
    names = [name for name, pair in families.get(family, {}).items() if pair[0] == tag]
    return names[0] if len(names) == 1 else None


@lru_cache(maxsize=2)
def _native_input_declarations(raw: bytes):
    inputs = json.loads(raw.decode("utf-8-sig")).get("nativeInputs") or {}
    return tuple((key, str(inputs.get(key) or "").upper()) for key in ("gameAssemblySha256", "metadataSha256"))


def contract_native_inputs(contract_path: Path = DEFAULT_CONTRACT) -> dict[str, str]:
    """The build the tag contract was regenerated against, uppercase."""
    try:
        return dict(_native_input_declarations(_read_reader_input(contract_path)))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {"gameAssemblySha256": "", "metadataSha256": ""}


def pair(family: str, name: str, *, gameassembly=None, metadata=None) -> tuple[Any, ...]:
    """The current ``(tag, member count)`` of one named type.

    An unknown name or an unvalidated build yields a placeholder tuple that is
    unique per name and can never equal a scanned integer pair, so a dict keyed
    by these stays collision-free and simply never matches.
    """
    selected = {} if gameassembly is None and metadata is None else dict(gameassembly=gameassembly, metadata=metadata)
    found = _load(**selected)[0].get(family, {}).get(name)
    return found if found is not None else ("unavailable", family, name)


def routes(family: str, reviewed: dict[str, int]) -> dict[tuple[int, int], str]:
    """Current ``(tag, member count)`` of each reviewed layout, mapped to its name.

    ``reviewed`` pairs a type name with the member count its codec reads. A
    name is left out when the build is not validated, the name is unknown, or
    its current member count differs, so a reader keyed by the result fails
    closed instead of reading a stale field order.
    """
    families, audit = _load()
    if audit.get("status") != NATIVE_EVIDENCE_VALIDATED:
        return {}
    selected = families.get(family, {})
    found: dict[tuple[int, int], str] = {}
    for name, member_count in reviewed.items():
        current = selected.get(name)
        if current is not None and isinstance(current[0], int) and current[1] == member_count:
            found[current] = name
    return found


def plain_route(family: str, name: str, member_count: int) -> tuple[int, int] | None:
    """The current ``(tag, member count)`` of one reviewed layout, one-byte tags only.

    For readers that match a compact ``tag, member count`` header byte for
    byte. ``None`` when ``routes`` would leave the name out or the tag needs
    MemoryPack's wide ``FA`` form, which such a reader does not parse.
    """
    return next((key for key in routes(family, {name: member_count}) if key[0] < 0xFA), None)


def unavailable_note() -> str:
    """``""`` while the contract validates the selected build, else why not.

    Readers append it to an unsupported-tag diagnostic so build drift is not
    mistaken for a new record layout.
    """
    audit = _load()[1]
    if audit["status"] == NATIVE_EVIDENCE_VALIDATED:
        return ""
    return f" (union tags {audit['status']}: {str(audit.get('detail') or '')[:200]})"


def action(name: str) -> tuple[Any, ...]:
    return pair("ActionBase", name)


def getter(name: str) -> tuple[Any, ...]:
    return pair("PureGetter", name)


def header(name: str) -> tuple[Any, ...]:
    return pair("ActionHeader", name)


def combined_code(family: str, name: str) -> tuple[Any, ...]:
    """The compact parser's combined ``(tag | members << 8, 0)`` form of a type."""
    found = pair(family, name)
    if isinstance(found[0], int):
        return (found[0] | (found[1] << 8), 0)
    return found


def header_code(name: str) -> tuple[Any, ...]:
    return combined_code("ActionHeader", name)


def action_code(name: str) -> tuple[Any, ...]:
    return combined_code("ActionBase", name)


def name_of(family: str, key: tuple[Any, ...]) -> str:
    """The type a current ``(tag, member count)`` names in one family, or ``""``."""
    for name, value in _load()[0].get(family, {}).items():
        if value == tuple(key):
            return name
    return ""


_TAG_INDEX: list[Any] = [None, {}]


def tag_name(family: str, tag: int) -> str:
    """The type one current tag of a family names, or ``""``.

    For readers that dispatch on the tag they just read: compare the result
    with reviewed type names. ``""`` when the build is not validated or the
    tag is outside the family. The index is rebuilt whenever the loaded
    contract changes.
    """
    loaded = _load()
    if _TAG_INDEX[0] is not loaded[0]:
        _TAG_INDEX[:] = [loaded[0], {
            family_name: {value[0]: name for name, value in rows.items()}
            for family_name, rows in loaded[0].items()
        }]
    return _TAG_INDEX[1].get(family, {}).get(tag, "")


def wrapper_name(family: str, name: str) -> str:
    """The generated wrapper type behind one named union member, or ``""``."""
    return _wrappers().get(family, {}).get(name, "")


def _wrappers() -> dict[str, dict[str, str]]:
    scope = _ACTIVE_TABLES.get()
    if scope is not None and Path(DEFAULT_CONTRACT) == scope[0] and scope[2]:
        return scope[4]
    families,audit=_load()
    if audit["status"] != NATIVE_EVIDENCE_VALIDATED:
        return {}
    _,selected,wrappers=_tables(_read_reader_input(DEFAULT_CONTRACT))
    return wrappers if selected is families else {}


def names(family: str) -> dict[tuple[int, int], str]:
    """Every current pair of one family, mapped to its type name."""
    return {value: name for name, value in _load()[0].get(family, {}).items()}


def formatter_name_table(family: str = "ActionBase") -> tuple[dict[int, str], dict[str, Any]]:
    """Every current tag of one family mapped to its type name, plus a source audit.

    The audit keeps the shape the Story and Mission Pipeline consumers read:
    ``status``, ``sourceFile``, ``sourceSha256`` (the contract's current bytes,
    recorded as provenance), ``nativeMappingId`` and ``validationFailures``.
    """
    import hashlib

    from scripts.common import repo_path

    audit_state = union_tags_audit()
    raw = DEFAULT_CONTRACT.read_bytes() if DEFAULT_CONTRACT.is_file() else b""
    table = {value[0]: name for value, name in names(family).items()}
    validated = audit_state["status"] == NATIVE_EVIDENCE_VALIDATED and bool(table)
    return (table if validated else {}), {
        "schema": "endfield.levelscript-union-name-table.v1",
        "status": NATIVE_EVIDENCE_VALIDATED if validated else "validation_failed",
        "sourceFile": repo_path(DEFAULT_CONTRACT),
        "sourceSha256": hashlib.sha256(raw).hexdigest().upper(),
        "nativeMappingId": f"levelscript-union-tags-{family.lower()}",
        "summary": {"recoveredTags": len(table) if validated else 0},
        "validationFailures": [] if validated else [
            {"validator": "levelscriptUnionTags", "gate": "installed_native_inputs",
             "expected": NATIVE_EVIDENCE_VALIDATED, "actual": audit_state}],
        "usesOcrOrManualOrder": False,
    }


def regenerate() -> dict[str, Any]:
    from scripts.game_data.il2cpp.native_image import NativeImage
    from scripts.game_data.memorypack.union_dispatch import read_union_switch
    from scripts.game_data.memorypack.wrapper_members import derive_from_image

    native = check_installed_native_inputs()
    if native.status != NATIVE_EVIDENCE_VALIDATED:
        raise SystemExit(f"installed native inputs: {native.status}: {native.detail}")
    image = NativeImage(native.gameassembly, native.metadata, label="levelscriptUnionTags")
    wrappers = derive_from_image(image)
    by_name = {wrapper.name: wrapper for wrapper in wrappers.values()}
    families, switches = {}, {}
    for family, base in FAMILY_BASES.items():
        switch = read_union_switch(image, base, wrappers=wrappers)
        switches[family] = {key: switch[key] for key in ("base", "dispatcherVa", "tableVa", "entryCount")}
        families[family] = [
            {"name": short_name(entry["wrapperName"]), "wrapperName": entry["wrapperName"], "tag": entry["tag"],
             "memberCount": len(by_name[entry["wrapperName"]].members),
             "wrappedType": by_name[entry["wrapperName"]].wrapped_type}
            for entry in switch["entries"]
        ]
        seen = [row["name"] for row in families[family]]
        if len(seen) != len(set(seen)):
            raise SystemExit(f"{family}: short names are not unique")
    return {
        "schema": SCHEMA,
        "evidenceBoundary": {
            "exact": ("tags from each family's native formatter switch (jump table, or compare chain "
                      "where tableVa is null); member counts from generated wrapper setters"),
            "unresolved": "what any record does; this is identity only",
        },
        "nativeInputs": {"gameAssemblySha256": native.gameassembly_sha256.upper(),
                         "metadataSha256": native.metadata_sha256.upper()},
        "switches": switches,
        "families": families,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--regenerate", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    args = parser.parse_args(argv)
    if not args.regenerate:
        print(json.dumps(union_tags_audit(), indent=1))
        return 0 if union_tags_audit()["status"] == NATIVE_EVIDENCE_VALIDATED else 1
    contract = regenerate()
    encoded = (json.dumps(contract, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    print(json.dumps({family: len(rows) for family, rows in contract["families"].items()}))
    if args.write:
        args.contract.write_bytes(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
