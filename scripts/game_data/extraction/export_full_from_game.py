"""Extract one ``scope.ExtractionScope`` from the installed client into an export root.

This is the installed-game orchestrator for export layout v4. AnimeStudio
(``tools/AnimeStudio``) owns the VFS catalogue, the overlay, block reads,
Unity object decoding and conversion; this module owns scope, scheduling,
worker isolation, staging, publication and provenance. Page semantics stay in
the page builders, and a misdecoded source byte is fixed in AnimeStudio, not
here.

``export.bat`` always passes ``--structured BLOCK...`` plus
``--unity-json``/``--unity-convert CLASS...``; direct use may take the presets
``--structured-dump-mode focused|default|full`` and
``--animestudio-scope story|assets|all`` with
``--asset-mode focused|default|debug``.

Scope and provenance
    One run exports one ``ExtractionScope`` (``scope.py``) and publishes only
    that scope. Each published structured block, Unity class and the asset maps
    is stamped with the installed-layer fingerprints it came from
    (``meta/extraction/provenance.json``); ``verify_export_freshness`` checks a
    build's declared inputs against those stamps, not one export-wide
    fingerprint. A height-only Terrain dump drops a whole-Terrain stamp, a
    name-filtered class is stamped ``partial``, and outputs older than the
    provenance file share its ``default`` stamp (the previous summary's
    fingerprint). MonoBehaviour and PlayableDirector are always selected
    together, because the object index is merged from one run's JSON jobs. Lua
    is written as ``game/Lua/<name>.lua`` after the exporter removes the
    base64+XXTEA wrapper.

Staging and publication
    Staging, filters and index parts live in the root's work dir
    (``tmp/game_data/export/<root>-<hash>/``). JSON and Convert calls pass
    AnimeStudio ``--document_store``, which writes ``.json`` and ``.anim``
    documents straight into SQLite stores (exact bytes, SHA256 and the
    ``describe_document`` header columns). Successful Convert shard stores
    merge into persistent per-layer, per-type staging stores, which the asset
    cache checks by row size and timestamp; JSON call stores are disposable.
    Publishing merges the layers' staged stores into ``game/Unity.sqlite`` by
    SQL: the later layer wins and only rows whose SHA256 changed are written.
    The JsonData dump passes ``--packed-game-store``, so ``Json/LipSync`` rows
    go into a staged ``GameFiles.sqlite`` merged during structured publish,
    never as loose files. Converted media stays loose (mirrored as hardlinks),
    except Sprite, which is a crop-document row over its Texture2D
    (``sprite_crops.py``): selecting Sprite selects Texture2D whole, and every
    Sprite publish checks that each crop names a published texture of its
    recorded size. ``--sprite-images`` also keeps AnimeStudio's own Sprite
    images in ``game/Sprite.sqlite`` and fails the Sprite item unless each crop
    reproduces its image; any other Sprite publish removes that file.

    A Unity type publishes only when every installed layer finished that type's
    item in this run, never after a failed command or stage item. The
    structured tree publishes only from a run that dumped the effective layer.
    Catalogues, skip lists and the dump layer always follow the installed
    layers, not the layers a run selected; each layer's Unity run gets
    ``--skip_sources_file`` with its superseded bundle slots
    (``unity_overlay.py``), so staging holds live objects only. Raw containers
    (bundles, PCKs, streaming chunks) are never dumped.
    A failed required VFS index records a failure summary and stops before
    overlay selection or workers; older on-disk indexes are not current results.

Exact-only output
    AnimeStudio writes a non-exact sub-tree as a ``{"$undecoded": ...}``
    location stub and does not write partial, metadata-only or TypeTree-less
    objects; the per-layer export manifest records every written path (CAB,
    chunk, offset) and every exclusion with its reason. Unnamed objects are
    named by script class. A ``SerializeReference`` payload the hand-written
    decoders only partly recover is re-decoded from the file's own
    ``m_RefTypes`` TypeTree: additively (an exact decoder result is never
    replaced, so consumers keep their keys) and only on a unique RefTypes match
    plus exact payload consumption; otherwise the node records
    ``exactTypeTreeUpgradeFailure``. The upgrade triggers on ``ExactOnlyGate``'s
    own marker set, because a separate list that omits ``$inferred`` lets the
    gate delete marked content un-upgraded; the remaining zero-length stubs are
    Unity's ``rid: -2`` null sentinel, which is not a gap. The upgrade keeps
    whole gameplay families: the ``EffectActionCfg`` reader marks every entry
    ``$partial`` (unnamed enum semantics over a TypeTree-exact layout), and a
    nested ``$partial`` excludes the object, so without it every
    ``data_projectile_*`` object and each AbilityEntity or character template
    with a populated ``deadEffect`` is excluded (the manifest's ``partial:``
    exclusions are the audit). A JSON export from an older CLI therefore has no
    projectile objects; re-run the MonoBehaviour ``json_by_type`` stage with a
    rebuilt CLI rather than adapting a consumer.

Managed-reference diagnostics
    Managed-reference schema work can opt into a fail-closed JSONL sidecar with
    ``--animestudio-managed-reference-diagnostics`` without changing normal JSON
    or object-index output. Each MonoBehaviour worker writes a unique atomic
    part under ``<export root>/meta/<Layer>/managed_reference_diagnostics/``.
    Only partial managed references are included by default; repeat
    ``--animestudio-managed-reference-diagnostic-type`` to constrain capture by
    ``assembly::namespace.class`` regex, and
    ``--animestudio-managed-reference-diagnostics-include-exact-matches``, which
    requires at least one type filter, adds exact matches for those identities.
    The options are rejected outside Story/all MonoBehaviour JSON scope. Rows
    carry exact object/RID/type identity, payload offset/length, SHA-256,
    bounded full base64 payload, focused-decoder failure cursors, and the
    serialized file's matching script/type hashes plus its bounded full
    TypeTree node list when it has one, tying field order to the asset's
    serialized schema rather than runtime metadata alone. Payloads up to the
    1 MiB per-record cap carry base64 bytes; larger rows keep their exact range
    and hash with ``truncated=true``. A final file is published only after a
    successful worker and ends with a complete terminal summary; absent,
    temporary, truncated, errored or incomplete parts are not evidence.

Scheduling (each default was measured; re-measure before changing one)
    ``--animestudio-type-job-mode auto`` merges map-filtered JSON types, runs
    broad Story JSON types sequentially in isolated processes, and keeps
    map-filtered Convert types on the pooled sharded path; MonoBehaviour and
    PlayableDirector stay broad. Map filtering is sound only for the types in
    ``ANIMESTUDIO_JSON_MAP_FILTER_TYPES`` (the comment there records the
    byte-for-byte comparison; TextAsset went from 508 s to 27 s in a full run).
    Sharding was measured on identical object sets: Convert Texture2D scales
    4.03x across 8 shards while JSON Material runs at 0.92-0.95x, because
    Convert is CPU-bound decode (about 37 ms per object) and JSON export (about
    3.55 ms per object) is bound on single-disk small-file creation. So Convert
    shards, JSON does not, and ``--animestudio-broad-json-jobs`` stays at 1;
    no measurement supports a higher value. Lower ``--asset-jobs`` before
    changing shard counts or architecture when memory is constrained.
"""

from __future__ import annotations
from scripts.source_paths import configured_animestudio_cli

from scripts.game_data.extraction.animestudio_stage_ledger import StageLedger
from scripts.game_data.extraction.unity_dependencies import builtin_inputs, files_for_source, MODEL_TYPES

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import inspect
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    raise SystemExit(
        "Run this maintained entry point as: "
        "python -m scripts.game_data.extraction.export_full_from_game"
    )

from scripts.game_data.media_resolver import (
    ENV_EMOJI_FALLBACK_LAYER_STEMS,
    ENV_EMOJI_PREFAB_LAYER_STEMS,
    collect_inline_image_ids,
    collect_story_reward_icon_ids,
    collect_wiki_media_image_ids,
    inline_image_number_key,
    normalize_inline_image_id,
    resolve_env_emoji_prefab_key,
)
from scripts.common import resolve_installed_game_data_root
from scripts.game_data.extraction.animestudio.generate_dummydll import current_output_status as dummy_dll_status
from scripts.game_data.extraction.animestudio_object_index import (
    MERGE_CONTRACT as ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT,
    PART_SCHEMA_VERSION as ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION,
    MergeError as AnimeStudioObjectIndexMergeError,
    merge_parts as merge_animestudio_object_index_parts,
    sha256_file as sha256_animestudio_object_index_file,
)


from scripts.repo_paths import REPO_ROOT
from scripts.source_paths import INSTALLED_LAYERS, PACKED_GAME_DIRS, ExportLayout, ExportLayoutError, configured_export_root
from scripts.game_data.extraction.scope import (
    OBJECT_INDEX_JSON_TYPES as ANIMESTUDIO_OBJECT_INDEX_TYPES,
    STRUCTURED_BLOCKS,
    STRUCTURED_LEVELS,
    UNITY_CONVERT_TYPES,
    UNITY_JSON_TYPES,
    UNITY_LEVELS,
    ExtractionScope,
    structured_dump_steps,
)
from scripts.game_data.extraction.unity_overlay import (
    chunk_slot_key,
    effective_chunk_slot_keys,
    iter_asset_map_rows,
    load_overlay_catalog,
    normalize_chunk_path,
)
from scripts.game_data.unity_store import UnityObjectStore, UnityObjectStoreWriter, UnityStoreError, is_store_file
from scripts.game_data.game_file_store import GameFileStoreWriter
from scripts.game_data.sprite_crops import (
    IMAGE_CHECK_META_KEY as SPRITE_IMAGE_CHECK_META_KEY,
    IMAGE_STORE_FILE as SPRITE_IMAGE_STORE_FILE,
    IMAGE_STORE_SCHEMA as SPRITE_IMAGE_STORE_SCHEMA,
    SPRITE_TYPE,
    check_sprite_textures,
)

ROOT = REPO_ROOT
DEFAULT_GAME_ROOT = resolve_installed_game_data_root()
DEFAULT_OUTPUT = configured_export_root()
DEFAULT_REPORTS = ROOT / "reports" / "export"
DEFAULT_REPORT_RUNS_TO_KEEP = 5
DEFAULT_ANIMESTUDIO = configured_animestudio_cli()
DEFAULT_STRUCTURED_DUMPER = DEFAULT_ANIMESTUDIO
SOURCES = ("StreamingAssets", "Persistent")
SOURCE_FINGERPRINT_EXCLUDED_TOP_LEVEL = {
    "Persistent": frozenset({"HGDownload", "Logs", "Temp"}),
}
ANIMESTUDIO_STAGES = ("maps", "convert_by_type", "json_by_type")
#: Presets for direct use. `--animestudio-scope` picks the Story carriers, an
#: asset level, or both; `--asset-mode` picks the asset level. The explicit
#: `--unity-json`/`--unity-convert` selection replaces both.
ANIMESTUDIO_SCOPES = ("story", "assets", "all")
ANIMESTUDIO_ASSET_MODES = ("focused", "default", "debug")
STRUCTURED_DUMP_MODES = tuple(STRUCTURED_LEVELS)
ANIMESTUDIO_STAGE_MERGE_MODES = ("auto", "never", "aggressive")
ANIMESTUDIO_STAGE_MERGE_PRIMARY_STAGE = "convert_by_type"
ANIMESTUDIO_STAGE_MERGE_SECONDARY_STAGE = "json_by_type"
ANIMESTUDIO_STAGE_MERGE_FLAG_ENV_PREFIX = "ANIMESTUDIO_STAGE_MERGE"
ANIMESTUDIO_SECONDARY_EXPORT_FLAGS = {
    "output": os.environ.get(
        f"{ANIMESTUDIO_STAGE_MERGE_FLAG_ENV_PREFIX}_OUTPUT_FLAG",
        "--secondary_export_path",
    ),
    "export_type": os.environ.get(
        f"{ANIMESTUDIO_STAGE_MERGE_FLAG_ENV_PREFIX}_EXPORT_TYPE_FLAG",
        "--secondary_export_type",
    ),
    "types": os.environ.get(
        f"{ANIMESTUDIO_STAGE_MERGE_FLAG_ENV_PREFIX}_TYPES_FLAG",
        "--secondary_types",
    ),
}
ANIMESTUDIO_STAGE_MERGE_SHARED_OPTION_KEYS = (
    "map_op",
    "map_type",
    "map_name",
    "names",
    "containers",
    "filter_data",
)
ANIMESTUDIO_GAME = "ArknightsEndfield"
ANIMESTUDIO_LOGGER_FLAGS = ("Warning", "Error")
ANIMESTUDIO_DEFAULT_JOBS = 8
ANIMESTUDIO_DEFAULT_SHARDS = 16
ANIMESTUDIO_DUMMY_DLL_ENV = "ANIMESTUDIO_DUMMY_DLLS"
ANIMESTUDIO_OBJECT_INDEX_IDENTITY = "serialized-file-source-offset-pathid-v1"
ANIMESTUDIO_OBJECT_INDEX_EXTERNAL_RESOLUTION = "unique-expected-cab-pathid-v1"
ANIMESTUDIO_OBJECT_INDEX_SCALAR_POLICY = "identifier-and-state-v1"
ANIMESTUDIO_OBJECT_INDEX_REQUIRED_IMPLEMENTATION_ASSEMBLIES = frozenset(
    {"AnimeStudio.CLI.dll", "AnimeStudio.dll", "AnimeStudio.Utility.dll"}
)
ANIMESTUDIO_ASSET_CACHE_SCHEMA_VERSION = 1
ANIMESTUDIO_MANIFEST_MAP_LABEL = "maps"
ANIMESTUDIO_TEXTURE_EXTENSION = ".png"
ANIMESTUDIO_CONVERT_OUTPUT_EXTENSIONS = {
    "Texture2D": ANIMESTUDIO_TEXTURE_EXTENSION,
    # A Sprite is a crop of an exported Texture2D: AnimeStudio writes its crop
    # document (scripts/game_data/sprite_crops.py) into the store, not a PNG.
    "Sprite": ".json",
    "Mesh": ".obj",
    "Shader": ".shader",
    "AnimationClip": ".anim",
    "Animator": ".fbx",
    # A hierarchy-root GameObject without an Animator (foliage, static props,
    # postmodels, effect prefabs): the same FBX model export, rooted there.
    "GameObject": ".fbx",
}
ANIMESTUDIO_CONVERT_OUTPUT_MARKER_SUFFIXES = {
    "Texture2D": (f"{ANIMESTUDIO_TEXTURE_EXTENSION}.empty.json",),
    "Animator": (".fbx.empty.json",),
    "GameObject": (".fbx.empty.json",),
}
ANIMESTUDIO_OUTPUT_BASE_RE = re.compile(r"^(?P<base>.+)_p[0-9A-Fa-f]{16}(?: \(\d+\))?(?:\..*)?$")
ANIMESTUDIO_HEX_HASH_NAME_RE = re.compile(r"^[0-9a-fA-F]{8,}$")
ANIMESTUDIO_CONVERT_PARSE_DEPENDENCIES = {
    # Animator FBX export starts from the linked GameObject hierarchy and only
    # emits geometry when Transform, renderer, Mesh, Material/Texture, Avatar,
    # controller, and clip dependencies are parsed alongside the Animator.
    "Animator": (
        "GameObject:Parse",
        "Transform:Parse",
        "RectTransform:Parse",
        "MeshFilter:Parse",
        "MeshRenderer:Parse",
        "SkinnedMeshRenderer:Parse",
        "Mesh:Parse",
        "Texture2D:Parse",
        "Material:Parse",
        "Avatar:Parse",
        "AnimatorController:Parse",
        "AnimatorOverrideController:Parse",
        "AnimationClip:Parse",
    ),
    # GameObject FBX export walks the same hierarchy from a root GameObject;
    # Animator is parsed so a root carrying one is left to the Animator export.
    "GameObject": (
        "Animator:Parse",
        "Transform:Parse",
        "RectTransform:Parse",
        "MeshFilter:Parse",
        "MeshRenderer:Parse",
        "SkinnedMeshRenderer:Parse",
        "Mesh:Parse",
        "Texture2D:Parse",
        "Material:Parse",
        "Avatar:Parse",
        "AnimatorController:Parse",
        "AnimatorOverrideController:Parse",
        "AnimationClip:Parse",
    ),
    # Sprite.GetImage resolves a backing texture directly or through a SpriteAtlas.
    # Parse these dependencies while keeping Sprite as the only export target.
    "Sprite": ("Texture2D:Parse", "SpriteAtlas:Parse"),
}
# Missing convert outputs must be explained by structured exporter warnings.
ANIMESTUDIO_ALLOW_MISSING_CONVERT_OUTPUT_TYPES = frozenset()
ANIMESTUDIO_MAX_SAFE_FILE_NAME_LENGTH = 120
ANIMESTUDIO_RESERVED_FILE_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM2",
        "COM3",
        "COM4",
        "COM5",
        "COM6",
        "COM7",
        "COM8",
        "COM9",
        "LPT1",
        "LPT2",
        "LPT3",
        "LPT4",
        "LPT5",
        "LPT6",
        "LPT7",
        "LPT8",
        "LPT9",
    }
)
WINDOWS_INVALID_FILE_NAME_CHARS = frozenset('<>:"/\\|?*')
# The exported Unity classes and their named levels live in `scope.py`. Every
# class is exported from both the asset map and the loaded bundles (`:Both`).
# The default level converts AnimationClip because Audio semantics consumes its
# serialized callbacks, and exports AnimatorController/AnimatorOverrideController
# JSON for the clip reachability and override substitutions of those callbacks.
ANIMESTUDIO_TYPE_SPEC_SUFFIX = ":Both"
# json_by_type types that may load through the generated asset map.
#
# Two conditions must hold, and matching object counts alone are NOT enough:
#   1. the map enumerates every object of the type, and
#   2. the type resolves nothing outside its own bundle, because a map-filtered
#      load never opens the bundles the filter skipped.
#
# Verified 2026-08-11 by exporting each type both ways and comparing every
# emitted byte:
#   TextAsset   - identical (8140/8140 StreamingAssets, 172/172 Persistent),
#                 9.9x-18.8x faster. Self-contained payloads, no PPtr blocks.
#   MonoBehaviour - REJECTED. Counts matched (1205964 and 174133) but content
#                 did not: 128,181 of 174,133 Persistent files came out named
#                 `MonoBehaviour#100001_p...` instead of `CanvasScaler_p...`
#                 because the MonoScript defining the class lives in a skipped
#                 bundle, and 2,709 more lost external PPtr targets, each
#                 turning `"resolutionStatus": "resolved"` plus its target
#                 identity into `"resolutionStatus": "external_target_unavailable"`.
#   Material    - not enabled. Identical on Persistent (1613/1613) and its
#                 sampled payloads carry no resolution blocks, but that was not
#                 confirmed on StreamingAssets, where shader/texture references
#                 span bundles.
#
# Before adding a type here, export it both ways and diff the bytes. Equal
# object counts proved nothing for MonoBehaviour.
ANIMESTUDIO_JSON_MAP_FILTER_TYPES = frozenset({
    "TextAsset",
})

# Broad json_by_type loads that `grouped` type-job mode keeps in their own
# AnimeStudio call: a MonoBehaviour load retains hundreds of thousands of
# objects, and PlayableDirector adds the GameObject/Transform object-index
# dependencies. Every other broad JSON type shares one call.
ANIMESTUDIO_ISOLATED_JSON_TYPES = frozenset({
    "MonoBehaviour",
    "PlayableDirector",
})

# Story consumers discover MonoBehaviour JSON through the Timeline carrier
# names, authored dialog/cutscene prefixes, FMV definitions, and a small set of
# exact generic parent names. Keep this vocabulary aligned with the globs in
# story_builder/anime_assets.py, timeline_action_evidence.py, and
# video_bindings.py. The load remains broad, so MonoScript names and PPtr
# targets still resolve; only the files written to json_by_type shrink.
ANIMESTUDIO_STORY_MONOBEHAVIOUR_NAME_FILTER = (
    "Track|Trunk|(?:LeftSubtitle|DialogCenterText|BeyondFMV|AudioMusic|"
    "AudioEvent)Playable(?:Asset)?|^(?:dlg_|env_|misc_|sns_|black_|radio_|"
    "remotecomm_|dlgtl_|f_dlgtl_|m_dlgtl_|cs_|f_cs_|m_cs_|cutscene_|"
    "f_cutscene_|m_cutscene_|fmv_|fm_cutscene_)|^(?:Common|BGM|VO|FMV|"
    "Misc|Subtitle|SFX|Music|Voice)$"
)

ANIMESTUDIO_ASSET_MAP_FILTER_UNSAFE_TYPES = frozenset({
    # Animator FBX export can need related GameObject, Mesh, Material, and
    # Texture2D objects that a strict Animator-only map slice would not load.
    "Animator",
    "GameObject",
    # Audio ownership needs resolved cross-bundle clip/controller PPtrs.  A
    # type-only AssetMap load can emit the object while withholding its target.
    "AnimatorController",
    "AnimatorOverrideController",
    # HG particle emitters, materials and variant collections point at
    # HGMaterial/HGShader/Mesh objects in other bundles; a map slice leaves
    # those PPtrs as external_target_unavailable.
    "HGGPUParticleSystem",
    "HGMaterial",
    "HGShaderVariantCollection",
})

FAILED_EXTRACT_RE = re.compile(r"Failed to extract (?P<file>.+?): (?P<reason>.+)")
WARNING_FAIL_RE = re.compile(r"Warning:\s+(?P<count>\d+)\s+files failed")
ANIMESTUDIO_LOG_LINE_RE = re.compile(r"^\[(?P<level>Error|Warning)\]\s*(?P<message>.*)$")
ANIMESTUDIO_EXPORT_ERROR_RE = re.compile(r"^\[Error\]\s+Export\s+(?P<asset>.+?)\s+error(?:\s+.*)?$")
ANIMESTUDIO_METADATA_ONLY_JSON_RE = re.compile(
    r"^\[Warning\]\s+Exporting MonoBehaviour (?P<asset>.+?) as metadata-only JSON after (?P<exception>[^:]+): (?P<reason>.+)$"
)
ANIMESTUDIO_PARTIAL_MONO_BEHAVIOUR_RE = re.compile(
    r"^\[Warning\]\s+Partially decoded MonoBehaviour (?P<asset>.+?) with (?P<decoder>.+?) after (?P<exception>[^:]+): (?P<reason>.+)$"
)
ANIMESTUDIO_PARTIAL_MONO_REASON_OFFSET_RE = re.compile(r"\s+at position 0x[0-9A-Fa-f]+\.?$")
ANIMESTUDIO_TEXTURE2D_NO_OUTPUT_RE = re.compile(r"^\[Warning\]\s+Texture2D no output (?P<fields>.*)$")
ANIMESTUDIO_MESH_NO_OUTPUT_RE = re.compile(r"^\[Warning\]\s+Mesh no output (?P<fields>.*)$")
ANIMESTUDIO_ANIMATOR_NO_OUTPUT_RE = re.compile(r"^\[Warning\]\s+Animator no output (?P<fields>.*)$")
ANIMESTUDIO_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
ANIMESTUDIO_LOG_KEY_VALUE_RE = re.compile(
    r'(?P<key>[A-Za-z][A-Za-z0-9_]*)=(?:"(?P<quoted>(?:\\.|[^"\\])*)"|(?P<bare>\S*))'
)
ANIMESTUDIO_TEXTURE2D_NO_PAYLOAD_REASONS = frozenset({"font_placeholder_zero_size_texture"})
ANIMESTUDIO_MESH_EXPECTED_NO_OUTPUT_REASONS = frozenset({"zero_vertex_count"})
ANIMESTUDIO_ANIMATOR_EXPECTED_NO_OUTPUT_REASONS = frozenset({"no_mesh"})
ANIMESTUDIO_STORY_HINT_RE = re.compile(
    r"(dlg|dlgtl|dialog|timeline|cutscene|option|trunk|playable)",
    re.IGNORECASE,
)
ANIMESTUDIO_LOG_SAMPLE_LIMIT = 20


@dataclass
class CommandResult:
    name: str
    argv: list[str]
    cwd: str
    returncode: int
    duration_seconds: float
    stdout_log: str
    stderr_log: str
    object_index_jsonl: str | None = None
    managed_reference_diagnostics_jsonl: str | None = None


@dataclass(frozen=True)
class AnimeStudioSecondaryExport:
    stage: str
    output_path: Path
    export_type: str
    types: tuple[str, ...]


class AnimeStudioCallPool:
    def __init__(self, max_workers: int):
        self.max_workers = max(1, max_workers)
        self._executor: ThreadPoolExecutor | None = None

    def __enter__(self) -> "AnimeStudioCallPool":
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers)
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None

    def submit_stage(self, **kwargs: Any):
        if self._executor is None:
            raise RuntimeError("AnimeStudioCallPool must be used as a context manager")
        return self._executor.submit(run_animestudio_stage, **kwargs)


def ordered_unique(values: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def stable_hash(data: Any) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def build_content_signature(path: Path, *, name: str | None = None) -> dict[str, Any]:
    stat = path.stat()
    return {
        "name": name or path.name,
        "bytes": stat.st_size,
        "sha256": sha256_animestudio_object_index_file(path),
    }


def build_animestudio_object_index_cli_provenance(
    animestudio: Path,
) -> dict[str, Any]:
    entrypoint = build_content_signature(animestudio)
    assembly_paths = {
        path.name: path
        for path in animestudio.parent.glob("AnimeStudio*.dll")
        if path.is_file()
    }
    missing = sorted(
        ANIMESTUDIO_OBJECT_INDEX_REQUIRED_IMPLEMENTATION_ASSEMBLIES
        - set(assembly_paths)
    )
    if missing:
        raise FileNotFoundError(
            "AnimeStudio object-index provenance is missing required implementation "
            "assemblies: " + ", ".join(missing)
        )
    implementation_assemblies = [
        build_content_signature(assembly_paths[name])
        for name in sorted(assembly_paths, key=str.casefold)
    ]
    provenance = {
        "entrypoint": entrypoint,
        "implementationAssemblies": implementation_assemblies,
    }
    provenance["fingerprint"] = stable_hash(provenance)
    return provenance


def load_accepted_animestudio_cli_signature(path: Path) -> dict[str, Any]:
    """The CLI provenance in ``path``: an extraction summary or the provenance itself."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload.get("animestudio"), dict):
        payload = payload["animestudio"].get("exe_signature")
    if not isinstance(payload, dict) or not {"entrypoint", "implementationAssemblies", "fingerprint"} <= set(payload):
        raise ValueError(f"{path} holds no AnimeStudio CLI provenance")
    return payload


def regex_exact(value: str) -> str:
    return f"^{re.escape(value)}$"


def regex_prefix(value: str) -> str:
    return f"^{re.escape(value)}_.+"


def collect_webui_texture_name_patterns() -> list[str]:
    webui_root = ROOT / "webui"
    image_ids = (
        collect_inline_image_ids(webui_root)
        | collect_wiki_media_image_ids(webui_root)
        | collect_story_reward_icon_ids(webui_root)
    )
    patterns: set[str] = set()

    def add_stem(value: str, *, include_layers: bool = False) -> None:
        stem = normalize_inline_image_id(value)
        if not stem:
            return
        patterns.add(regex_exact(stem))
        patterns.add(regex_exact(f"{stem}_m"))
        patterns.add(regex_exact(f"{stem}_f"))
        if include_layers and not stem.isdigit():
            patterns.add(regex_prefix(stem))

    for image_id in sorted(image_ids):
        normalized = normalize_inline_image_id(image_id)
        if not normalized:
            continue
        add_stem(normalized, include_layers=True)

        prefab_key = resolve_env_emoji_prefab_key(normalized)
        if prefab_key:
            for stem in ENV_EMOJI_PREFAB_LAYER_STEMS.get(prefab_key, ()):
                add_stem(stem)
        for stem in ENV_EMOJI_FALLBACK_LAYER_STEMS.get(normalized, ()):
            add_stem(stem)

        if normalized.startswith("sns_image_"):
            add_stem(f"cg_image_{normalized[len('sns_image_'):]}", include_layers=True)

        number_key = inline_image_number_key(normalized)
        if number_key:
            padded2 = number_key.zfill(2)
            for stem in (
                f"deco_sns_tweet_decorate_{padded2}",
                f"bg_sns_tweet_decorate_{padded2}",
                f"sns_sticker_{padded2}",
                f"emoji_02_{number_key.zfill(3)}",
                f"emoji_01_{number_key.zfill(3)}",
            ):
                add_stem(stem)

    return sorted(patterns)


def write_webui_texture_name_filter(output_root: Path) -> tuple[Path, dict[str, Any]]:
    filter_dir = ensure_dir(animestudio_work_dir(output_root) / "filters")
    filter_path = filter_dir / "webui_texture2d_names.txt"
    patterns = collect_webui_texture_name_patterns()
    if not patterns:
        raise SystemExit(
            "Focused asset mode produced no Texture2D name patterns; refusing to run a broad Texture2D export. "
            "Use --asset-mode default/debug or fix the WebUI media references."
        )
    content = "\n".join(patterns) + "\n"
    if not filter_path.exists() or filter_path.read_text(encoding="utf-8-sig") != content:
        filter_path.write_text(content, encoding="utf-8")
    signature = {
        "path": str(filter_path.resolve()),
        "pattern_count": len(patterns),
        "patterns_fingerprint": stable_hash(patterns),
    }
    return filter_path, signature


def build_dummy_dll_signature(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None

    resolved = path.resolve()
    entries: list[dict[str, Any]] = []
    total_bytes = 0
    for dll_path in sorted((item for item in resolved.rglob("*.dll") if item.is_file()), key=lambda p: str(p).lower()):
        stat = dll_path.stat()
        rel = dll_path.relative_to(resolved).as_posix()
        total_bytes += stat.st_size
        entries.append(
            {
                "path": rel,
                "bytes": stat.st_size,
                "sha256": sha256_animestudio_object_index_file(dll_path),
            }
        )

    payload = {
        "path": str(resolved),
        "dll_count": len(entries),
        "bytes": total_bytes,
        "fingerprint": stable_hash(entries),
        "dlls": entries,
    }
    return payload


def compact_dummy_dll_signature(signature: dict[str, Any] | None) -> dict[str, Any] | None:
    """The per-DLL list is provenance detail; identity is the fingerprint."""
    if signature is None:
        return None
    return {key: signature.get(key) for key in ("dll_count", "bytes", "fingerprint")}


def compact_source_fingerprint(fingerprint: dict[str, Any] | None) -> dict[str, Any] | None:
    if fingerprint is None:
        return None
    return {key: fingerprint.get(key) for key in ("files", "bytes", "fingerprint")}


def animestudio_cache_source_fingerprint(
    source: str, sources: dict[str, Any], overlay_skip_sha256: str | None,
) -> dict[str, Any]:
    """Bind cached exports to both the primary layer and parsed dependencies."""
    return {
        **compact_source_fingerprint(sources[source]),
        "overlay_skip_sha256": overlay_skip_sha256,
        "fallback_sources": {name: compact_source_fingerprint(sources[name])
                             for name in sorted(sources) if name != source},
    }


def animestudio_asset_cache_path(output_root: Path) -> Path:
    return animestudio_work_dir(output_root) / "animestudio_asset_cache.json"


def animestudio_asset_status_path(output_root: Path, source: str, stage: str, type_name: str) -> Path:
    return ExportLayout(output_root).asset_status_dir(source) / f"{stage}_{type_name}.json"


def default_animestudio_asset_cache() -> dict[str, Any]:
    return {
        "schema_version": ANIMESTUDIO_ASSET_CACHE_SCHEMA_VERSION,
        "entries": {},
    }


def load_animestudio_asset_cache(path: Path) -> dict[str, Any]:
    if not path.exists():
        return default_animestudio_asset_cache()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        log(f"unable to parse AnimeStudio asset cache at {path}; starting with an empty cache")
        return default_animestudio_asset_cache()
    if not isinstance(data, dict):
        return default_animestudio_asset_cache()
    if data.get("schema_version") != ANIMESTUDIO_ASSET_CACHE_SCHEMA_VERSION:
        # Entries written under a different schema describe their keys with
        # different rules; reusing them would decide reuse on stale evidence.
        log(
            f"AnimeStudio asset cache at {path} was written for schema "
            f"{data.get('schema_version')!r}; starting with an empty cache"
        )
        return default_animestudio_asset_cache()
    payload = dict(data)
    if not isinstance(payload.get("entries"), dict):
        payload["entries"] = {}
    return payload


def save_animestudio_asset_cache(path: Path, cache: dict[str, Any]) -> None:
    payload = dict(cache)
    payload["schema_version"] = ANIMESTUDIO_ASSET_CACHE_SCHEMA_VERSION
    payload["last_updated_epoch"] = int(time.time())
    ensure_dir(path.parent)
    write_json(path, payload, compact=True)


def regex_literal_body(pattern: str, suffix: str) -> str | None:
    if not pattern.startswith("^") or not pattern.endswith(suffix):
        return None
    body = pattern[1 : len(pattern) - len(suffix)]
    result: list[str] = []
    i = 0
    meta_chars = set(".^$*+?{}[]\\|()")
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            if i + 1 >= len(body):
                return None
            result.append(body[i + 1])
            i += 2
            continue
        if ch in meta_chars:
            return None
        result.append(ch)
        i += 1
    return "".join(result)


class RegexListMatcher:
    def __init__(self, exacts: set[str], prefixes: set[str], regexes: list[re.Pattern[str]]) -> None:
        self.exacts = exacts
        self.prefixes = prefixes
        self.regexes = regexes

    @classmethod
    def from_path(cls, path: str | Path | None) -> "RegexListMatcher":
        if path is None:
            return cls(set(), set(), [])

        exacts: set[str] = set()
        prefixes: set[str] = set()
        regexes: list[re.Pattern[str]] = []
        for raw_line in Path(path).read_text(encoding="utf-8-sig").splitlines():
            pattern = raw_line.strip()
            if not pattern or pattern.startswith("#"):
                continue
            exact = regex_literal_body(pattern, "$")
            if exact is not None:
                exacts.add(exact.casefold())
                continue
            prefix = regex_literal_body(pattern, "_.+")
            if prefix is not None:
                prefixes.add(f"{prefix}_".casefold())
                continue
            regexes.append(re.compile(pattern, re.IGNORECASE))
        return cls(exacts, prefixes, regexes)

    def is_empty(self) -> bool:
        return not self.exacts and not self.prefixes and not self.regexes

    def matches(self, value: str) -> bool:
        if self.is_empty():
            return True
        folded = value.casefold()
        if folded in self.exacts:
            return True
        for idx, ch in enumerate(folded):
            if ch == "_" and folded[: idx + 1] in self.prefixes and idx + 1 < len(folded):
                return True
        return any(regex.search(value) for regex in self.regexes)


def normalize_asset_map_path(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.suffix.lower() == ".map":
        return candidate.with_suffix(".json")
    if candidate.suffix:
        return candidate
    return candidate.with_suffix(".json")


def load_animestudio_asset_map_entries(map_path: Path) -> list[dict[str, Any]]:
    data = json.loads(map_path.read_text(encoding="utf-8-sig"))
    stream_hashed = False
    if isinstance(data, dict):
        entries = data.get("AssetEntries") or []
        stream_hashed = data.get("StreamHashSchema") == ASSET_MAP_STREAM_HASH_SCHEMA
    else:
        entries = data
    if not isinstance(entries, list):
        return []
    result = [entry for entry in entries if isinstance(entry, dict)]
    if stream_hashed:
        # The map omits StreamHash for an object that streams nothing; make
        # that explicit so a content key can tell it from a map without it.
        for entry in result:
            entry.setdefault("StreamHash", "")
    return result


def filter_animestudio_asset_map_entries(
    map_path: Path,
    type_name: str,
    names: str | Path | None,
    containers: str | Path | None,
    entries: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    name_matcher = RegexListMatcher.from_path(names)
    container_matcher = RegexListMatcher.from_path(containers)
    result: list[dict[str, Any]] = []
    source_entries = entries if entries is not None else load_animestudio_asset_map_entries(map_path)
    for entry in source_entries:
        if str(entry.get("Type") or "") != type_name:
            continue
        if not name_matcher.matches(str(entry.get("Name") or "")):
            continue
        if not container_matcher.matches(str(entry.get("Container") or "")):
            continue
        result.append(entry)
    return result


def fix_animestudio_file_name(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        text = "unnamed"
    sanitized = "".join(
        "_" if ch in WINDOWS_INVALID_FILE_NAME_CHARS or ord(ch) < 32 else ch
        for ch in text
    ).strip().rstrip(". ")
    if not sanitized:
        sanitized = "unnamed"
    if sanitized.upper() in ANIMESTUDIO_RESERVED_FILE_NAMES:
        sanitized = f"_{sanitized}"
    if len(sanitized) > ANIMESTUDIO_MAX_SAFE_FILE_NAME_LENGTH:
        digest = hashlib.sha1(sanitized.encode("utf-8")).hexdigest()[:10]
        prefix_length = max(16, ANIMESTUDIO_MAX_SAFE_FILE_NAME_LENGTH - len(digest) - 1)
        sanitized = f"{sanitized[:prefix_length].rstrip('. ')}_{digest}"
    return sanitized


def normalized_container_leaf_stem(value: Any) -> str:
    text = str(value or "").replace("\\", "/").rstrip("/")
    if not text:
        return ""
    leaf = text.rsplit("/", 1)[-1]
    return leaf.rsplit(".", 1)[0] if "." in leaf else leaf


def animestudio_output_base_name(path: Any) -> str:
    if path is None:
        return ""
    name = Path(str(path)).name
    match = ANIMESTUDIO_OUTPUT_BASE_RE.match(name)
    if match:
        return match.group("base")
    return Path(name).stem


def animestudio_map_name_source_hint(value: Any) -> str:
    name = str(value or "").strip()
    if not name:
        return "map_name_empty"
    normalized = name.replace("\\", "/")
    if "/" in normalized or normalized.casefold().endswith(".ab"):
        return "map_name_bundle_path"
    if ANIMESTUDIO_HEX_HASH_NAME_RE.fullmatch(name):
        return "map_name_hex_hash"
    return "map_name_other"


def asset_output_name_mismatch_details(record: dict[str, Any]) -> dict[str, Any]:
    entry = record["entry"]
    actual_base = animestudio_output_base_name(record.get("output_path"))
    predicted_base = animestudio_output_base_name(record.get("predicted_output_path"))
    map_name = str(entry.get("Name") or "")
    container_leaf = normalized_container_leaf_stem(entry.get("Container"))
    fixed_container_leaf = fix_animestudio_file_name(container_leaf)
    map_case_normalized = bool(
        map_name
        and actual_base
        and actual_base.casefold() == map_name.casefold()
        and actual_base != map_name
    )
    container_leaf_case_normalized = bool(
        fixed_container_leaf
        and actual_base
        and actual_base.casefold() == fixed_container_leaf.casefold()
        and actual_base != fixed_container_leaf
    )
    case_normalized = map_case_normalized or container_leaf_case_normalized
    if record.get("output_is_marker"):
        reason = "marker_suffix"
    elif not map_name.strip():
        reason = "empty_map_name"
    elif map_case_normalized:
        reason = "case_normalization"
    elif actual_base and fixed_container_leaf and actual_base.casefold() == fixed_container_leaf.casefold():
        reason = "container_leaf"
    else:
        reason = "runtime_asset_name"
    return {
        "actual_output_base": actual_base,
        "predicted_output_base": predicted_base,
        "map_name": map_name,
        "container_leaf_stem": container_leaf,
        "name_mismatch_reason": reason,
        "name_source_hint": animestudio_map_name_source_hint(map_name),
        "case_normalized": case_normalized,
        "map_case_normalized": map_case_normalized,
        "container_leaf_case_normalized": container_leaf_case_normalized,
        "resolved_by_path_id": True,
    }


def format_animestudio_path_id(value: Any) -> str:
    return f"{int(value) & ((1 << 64) - 1):016X}"


def animestudio_convert_output_extension(type_name: str) -> str | None:
    return ANIMESTUDIO_CONVERT_OUTPUT_EXTENSIONS.get(type_name)


def animestudio_convert_output_suffixes(type_name: str) -> tuple[str, ...]:
    extension = animestudio_convert_output_extension(type_name)
    if extension is None:
        return ()
    return (extension, *ANIMESTUDIO_CONVERT_OUTPUT_MARKER_SUFFIXES.get(type_name, ()))


def animestudio_convert_output_marker_suffixes(type_name: str) -> tuple[str, ...]:
    return ANIMESTUDIO_CONVERT_OUTPUT_MARKER_SUFFIXES.get(type_name, ())


def animestudio_path_has_output_suffix(path: Path, type_name: str) -> bool:
    name = path.name.casefold()
    return any(name.endswith(suffix.casefold()) for suffix in animestudio_convert_output_suffixes(type_name))


def animestudio_marker_output_path(primary_path: Path, marker_suffix: str) -> Path:
    primary_suffix = "".join(primary_path.suffixes[-1:])
    if primary_suffix and marker_suffix.casefold().startswith(primary_suffix.casefold()):
        return primary_path.with_name(primary_path.name[: -len(primary_suffix)] + marker_suffix)
    return primary_path.with_name(primary_path.name + marker_suffix)


def animestudio_candidate_convert_output_paths(
    output_root: Path,
    source: str,
    stage: str,
    entry: dict[str, Any],
) -> tuple[Path, ...]:
    primary_path = predict_animestudio_convert_output_path(output_root, source, stage, entry)
    if primary_path is None:
        return ()
    type_name = str(entry.get("Type") or "")
    markers = tuple(
        animestudio_marker_output_path(primary_path, marker_suffix)
        for marker_suffix in animestudio_convert_output_marker_suffixes(type_name)
    )
    return (primary_path, *markers)


def animestudio_is_marker_output_path(path: Path, type_name: str) -> bool:
    name = path.name.casefold()
    return any(name.endswith(suffix.casefold()) for suffix in animestudio_convert_output_marker_suffixes(type_name))


def animestudio_convert_parse_dependencies(stage: str, export_type: str | None, type_spec: str | None) -> tuple[str, ...]:
    if stage != "convert_by_type" or export_type != "Convert" or type_spec is None:
        return ()
    return ANIMESTUDIO_CONVERT_PARSE_DEPENDENCIES.get(animestudio_type_name(type_spec), ())


def animestudio_type_specs_for_export(
    stage: str,
    export_type: str | None,
    type_specs: tuple[str, ...],
) -> tuple[str, ...]:
    # The CLI keeps the last flag it reads for a class, so a parse-only
    # dependency must never follow the same class as an export type of the
    # call: `Mesh:Both` then `Mesh:Parse` would stop exporting Mesh.
    exported = {animestudio_type_name(type_spec) for type_spec in type_specs}
    expanded: list[str] = []
    for type_spec in type_specs:
        expanded.append(type_spec)
        expanded.extend(
            dependency
            for dependency in animestudio_convert_parse_dependencies(stage, export_type, type_spec)
            if animestudio_type_name(dependency) not in exported
        )
    return ordered_unique(tuple(expanded))


def animestudio_asset_cache_supported(stage: str, options: dict[str, Any], type_name: str) -> bool:
    return (
        stage == "convert_by_type"
        and options.get("export_type") == "Convert"
        and animestudio_convert_output_extension(type_name) is not None
    )


def predict_animestudio_convert_output_path(
    output_root: Path,
    source: str,
    stage: str,
    entry: dict[str, Any],
) -> Path | None:
    type_name = str(entry.get("Type") or "")
    if stage != "convert_by_type":
        return None
    extension = animestudio_convert_output_extension(type_name)
    if extension is None:
        return None
    file_name = fix_animestudio_file_name(entry.get("Name"))
    path_id = format_animestudio_path_id(entry.get("PathID") or 0)
    return animestudio_stage_dir(output_root, source, stage) / type_name / f"{file_name}_p{path_id}{extension}"


def animestudio_output_path_id_suffix(path: Path, type_name: str) -> str | None:
    stem = path.name
    for output_suffix in sorted(animestudio_convert_output_suffixes(type_name), key=len, reverse=True):
        if stem.casefold().endswith(output_suffix.casefold()):
            stem = stem[: -len(output_suffix)]
            break
    else:
        return None
    try:
        suffix = stem.rsplit("_p", 1)[1]
    except IndexError:
        return None
    if len(suffix) != 16:
        return None
    try:
        int(suffix, 16)
    except ValueError:
        return None
    return suffix.upper()


def build_animestudio_output_path_id_index(
    output_root: Path,
    source: str,
    stage: str,
    type_name: str,
    store_names: set[str] | None = None,
) -> dict[str, list[Path]]:
    type_dir = animestudio_stage_dir(output_root, source, stage) / type_name
    if not animestudio_convert_output_suffixes(type_name):
        return {}
    index: dict[str, list[Path]] = {}
    for path in type_dir.iterdir() if type_dir.is_dir() else ():
        if not path.is_file() or not animestudio_path_has_output_suffix(path, type_name):
            continue
        path_id_suffix = animestudio_output_path_id_suffix(path, type_name)
        if path_id_suffix is not None:
            index.setdefault(path_id_suffix, []).append(path)
    for name in store_names or ():
        path = type_dir / name
        if animestudio_path_has_output_suffix(path, type_name):
            path_id_suffix = animestudio_output_path_id_suffix(path, type_name)
            if path_id_suffix is not None:
                index.setdefault(path_id_suffix, []).append(path)
    return index


def resolve_animestudio_convert_output_path(
    output_root: Path,
    source: str,
    stage: str,
    entry: dict[str, Any],
    output_path_id_index: dict[str, list[Path]],
    store_names: set[str] | None = None,
) -> dict[str, Any]:
    predicted_path = predict_animestudio_convert_output_path(output_root, source, stage, entry)
    if predicted_path is None:
        return {
            "output_path": None,
            "predicted_output_path": None,
            "output_exists": False,
            "output_name_mismatch": False,
            "path_id_output_candidate_count": 0,
            "output_is_marker": False,
        }
    if predicted_path.is_file() or (store_names is not None and predicted_path.name.casefold() in store_names):
        return {
            "output_path": predicted_path,
            "predicted_output_path": predicted_path,
            "output_exists": True,
            "output_name_mismatch": False,
            "path_id_output_candidate_count": 1,
            "output_is_marker": False,
        }
    path_id = format_animestudio_path_id(entry.get("PathID") or 0)
    candidates = sorted(output_path_id_index.get(path_id, []))
    if len(candidates) == 1:
        output_is_marker = animestudio_is_marker_output_path(candidates[0], str(entry.get("Type") or ""))
        return {
            "output_path": candidates[0],
            "predicted_output_path": predicted_path,
            "output_exists": True,
            "output_name_mismatch": candidates[0] != predicted_path,
            "path_id_output_candidate_count": 1,
            "output_is_marker": output_is_marker,
        }
    return {
        "output_path": predicted_path,
        "predicted_output_path": predicted_path,
        "output_exists": False,
        "output_name_mismatch": False,
        "path_id_output_candidate_count": len(candidates),
        "output_is_marker": False,
    }


# AssetMap header value naming a map whose rows carry StreamHash.
ASSET_MAP_STREAM_HASH_SCHEMA = 1
# Convert types whose output is a function of the object's own serialized
# bytes and its streamed resource slices only: no other object is parsed for
# them (no parse dependencies), and AnimationClip's TOS lookup finds no Avatar
# or Animator because a clip shard parses neither. For these the cache key is
# the object's content (Hash + StreamHash), not the whole installed layer, so a
# client update reuses every object whose content did not change.
# Sprite (backing texture/atlas) and Animator (hierarchy) read other objects
# and keep the layer-bound key.
ASSET_CACHE_CONTENT_KEY_TYPES = frozenset(
    {"AnimationClip", "Font", "Mesh", "Shader", "TextAsset", "Texture2D"}
)


def asset_entry_content_keyed(entry: dict[str, Any], item: dict[str, Any]) -> bool:
    return (
        "StreamHash" in entry
        and str(entry.get("StreamHash")) != "unreadable"
        and str(entry.get("Type") or "") in ASSET_CACHE_CONTENT_KEY_TYPES
        and not (item.get("stage_signature") or {}).get("parse_dependencies")
    )


def asset_entry_content_identity(entry: dict[str, Any]) -> dict[str, Any]:
    """An object by what it is, not where the current client stores it."""
    return {
        "name": entry.get("Name"),
        "container": entry.get("Container"),
        "path_id": entry.get("PathID"),
        "type": entry.get("Type"),
        "hash": entry.get("Hash"),
        "stream_hash": entry.get("StreamHash"),
    }


def asset_entry_identity(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": entry.get("Name"),
        "container": entry.get("Container"),
        "source": entry.get("Source"),
        "path_id": entry.get("PathID"),
        "type": entry.get("Type"),
        "hash": entry.get("Hash"),
        "offset": entry.get("Offset"),
    }


def stable_asset_export_signature(item: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    stage_signature = item.get("stage_signature") or {}
    result = {
        "stage": plan.get("stage"),
        "type_spec": item.get("type_spec"),
        "export_type": stage_signature.get("export_type"),
        "group_assets": stage_signature.get("group_assets"),
        "game": stage_signature.get("game"),
        "file_naming": stage_signature.get("file_naming"),
        "logger_flags": stage_signature.get("logger_flags"),
        "output_extension": animestudio_convert_output_extension(animestudio_type_name(item.get("type_spec"))),
        "parse_dependencies": stage_signature.get("parse_dependencies"),
    }
    if "external_dependencies" in stage_signature:
        result["external_dependencies"] = stage_signature["external_dependencies"]
    return result


ASSET_CACHE_REQUIRED_PLAN_SIGNATURES = (
    "cli_signature",
    "dummy_dll_signature",
    "source_fingerprint",
)


def asset_cache_plan_evidence_gap(plan: dict[str, Any]) -> str | None:
    """Name the first cache-key input the plan cannot prove, if any.

    `asset_entry_cache_key` hashes these three alongside the per-object Hash.
    If one is absent the key stops distinguishing a rebuilt AnimeStudio CLI, a
    different dummy-DLL set, or a changed source VFS, and a hit would no longer
    be evidence that the output is current.
    """
    for name in ASSET_CACHE_REQUIRED_PLAN_SIGNATURES:
        if not plan.get(name):
            return name
    return None


def asset_entry_cache_key(entry: dict[str, Any], item: dict[str, Any], plan: dict[str, Any]) -> str:
    gap = asset_cache_plan_evidence_gap(plan)
    if gap is not None:
        raise ValueError(
            f"AnimeStudio asset cache key is missing its {gap}; refusing to "
            "decide reuse without it"
        )
    if asset_entry_content_keyed(entry, item):
        return stable_hash(
            {
                "content_asset": asset_entry_content_identity(entry),
                # The VFS layer, not the chunk: an object present in both
                # layers keeps one record per layer's output.
                "layer": plan.get("source"),
                "export_signature": stable_asset_export_signature(item, plan),
                "cli_signature": plan.get("cli_signature"),
                "dummy_dll_signature": plan.get("dummy_dll_signature"),
            }
        )
    return stable_hash(
        {
            "asset": asset_entry_identity(entry),
            "export_signature": stable_asset_export_signature(item, plan),
            "cli_signature": plan.get("cli_signature"),
            "dummy_dll_signature": plan.get("dummy_dll_signature"),
            "source_fingerprint": plan.get("source_fingerprint"),
        }
    )


def asset_entry_manifest_key(entry: dict[str, Any], item: dict[str, Any], plan: dict[str, Any]) -> str:
    if asset_entry_content_keyed(entry, item):
        # The slot follows the output file (name + path id), so an object a
        # client update moved to another chunk finds its earlier record.
        return stable_hash(
            {
                "content_slot": {
                    key: value for key, value in asset_entry_content_identity(entry).items()
                    if key not in ("hash", "stream_hash")
                },
                "layer": plan.get("source"),
                "stage": plan.get("stage"),
                "type_spec": item.get("type_spec"),
                "file_naming": "path_id_suffix_v2_script_class",
            }
        )
    return stable_hash(
        {
            "asset": asset_entry_identity(entry),
            "stage": plan.get("stage"),
            "type_spec": item.get("type_spec"),
            "file_naming": "path_id_suffix_v2_script_class",
        }
    )


def asset_cache_entry_is_valid(
    cache: dict[str, Any],
    manifest_key: str,
    cache_key: str,
    output_path: Path,
    *,
    store_stamp: tuple[str, int, int] | None = None,
    store_backed: bool = False,
) -> bool:
    entry = (cache.get("entries") or {}).get(manifest_key)
    if not isinstance(entry, dict) or entry.get("cache_key") != cache_key:
        return False
    if store_backed:
        if store_stamp is None or entry.get("missing_output"):
            return False
        return (entry.get("output_size") == store_stamp[1]
                and entry.get("output_mtime_ns") == store_stamp[2])
    if not output_path.exists():
        return bool(entry.get("missing_output"))
    if entry.get("missing_output"):
        return False
    try:
        stat = output_path.stat()
    except OSError:
        return False
    cached_size = entry.get("output_size")
    if cached_size is not None and int(cached_size) != stat.st_size:
        return False
    cached_mtime_ns = entry.get("output_mtime_ns")
    return cached_mtime_ns is None or int(cached_mtime_ns) == stat.st_mtime_ns


def update_asset_cache_entries(
    cache: dict[str, Any],
    entries: list[dict[str, Any]],
    item: dict[str, Any],
    plan: dict[str, Any],
    output_root: Path,
    source: str,
    stage: str,
    store_stamps: dict[str, tuple[str, int, int]] | None = None,
) -> int:
    cache_entries = cache.setdefault("entries", {})
    updated = 0
    completed_at_epoch = int(time.time())
    type_name = animestudio_type_name(item.get("type_spec"))
    if store_stamps is None:
        store_stamps = (
            animestudio_convert_store_stamps(output_root, source, type_name)
            if stage == "convert_by_type" else {}
        )
    allow_missing_output = type_name in ANIMESTUDIO_ALLOW_MISSING_CONVERT_OUTPUT_TYPES
    for entry in entries:
        output_path = predict_animestudio_convert_output_path(output_root, source, stage, entry)
        if output_path is None:
            continue
        manifest_key = asset_entry_manifest_key(entry, item, plan)
        if stage == "convert_by_type" and is_store_file(output_path.name):
            stamp = store_stamps.get(output_path.name.casefold())
            if stamp is None:
                continue
            cache_entries[manifest_key] = {
                "cache_key": asset_entry_cache_key(entry, item, plan),
                "output_path": str(output_path),
                "missing_output": False,
                "output_size": stamp[1],
                "output_mtime_ns": stamp[2],
                "completed_at_epoch": completed_at_epoch,
                "asset": asset_entry_identity(entry),
            }
            updated += 1
            continue
        if not output_path.exists():
            if not allow_missing_output:
                continue
            cache_entries[manifest_key] = {
                "cache_key": asset_entry_cache_key(entry, item, plan),
                "output_path": str(output_path),
                "missing_output": True,
                "completed_at_epoch": completed_at_epoch,
                "asset": asset_entry_identity(entry),
            }
            updated += 1
            continue
        stat = output_path.stat()
        cache_entries[manifest_key] = {
            "cache_key": asset_entry_cache_key(entry, item, plan),
            "output_path": str(output_path),
            "missing_output": False,
            "output_size": stat.st_size,
            "output_mtime_ns": stat.st_mtime_ns,
            "completed_at_epoch": completed_at_epoch,
            "asset": asset_entry_identity(entry),
        }
        updated += 1
    return updated


def dedupe_asset_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for entry in entries:
        key = stable_hash(asset_entry_identity(entry))
        result.setdefault(key, entry)
    return list(result.values())


def normalized_asset_offset(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def asset_entry_source_key(entry: dict[str, Any]) -> str:
    source = str(entry.get("Source") or "").strip()
    if source:
        return source
    return f"<missing-source>:{entry.get('Offset')}:{entry.get('PathID')}:{entry.get('Name')}"


def asset_source_size(source: str, cache: dict[str, int]) -> int:
    if not source or source.startswith("<missing-source>:"):
        return 0
    if source in cache:
        return cache[source]
    try:
        size = Path(source).stat().st_size
    except OSError:
        size = 0
    cache[source] = size
    return size


def asset_entry_source_stats(entries: list[dict[str, Any]]) -> tuple[int, int]:
    size_cache: dict[str, int] = {}
    sources = sorted({asset_entry_source_key(entry) for entry in entries})
    total_bytes = sum(asset_source_size(source, size_cache) for source in sources)
    return len(sources), total_bytes


def write_asset_shard_files(
    output_root: Path,
    source: str,
    stage: str,
    item_name: str,
    shard_index: int,
    shard_count: int,
    entries: list[dict[str, Any]],
) -> dict[str, Any]:
    shard_dir = ensure_dir(animestudio_work_dir(output_root) / "filters" / "asset_shards" / source / stage / item_name)
    stem = f"shard_{shard_index + 1:02d}_of_{shard_count:02d}"
    filter_data_path = shard_dir / f"{stem}_filter_data.json"
    names_path = shard_dir / f"{stem}_names.txt"
    filter_items = [
        {
            "Source": entry.get("Source"),
            "Offset": normalized_asset_offset(entry.get("Offset")),
            "Name": entry.get("Name"),
            "PathID": entry.get("PathID"),
            "Type": entry.get("Type"),
        }
        for entry in entries
    ]
    write_json(filter_data_path, filter_items, compact=True)
    names = sorted({str(entry.get("Name") or "") for entry in entries if str(entry.get("Name") or "")})
    names_path.write_text("\n".join(regex_exact(name) for name in names) + ("\n" if names else ""), encoding="utf-8")
    source_file_count, source_byte_count = asset_entry_source_stats(entries)
    return {
        "index": shard_index + 1,
        "count": shard_count,
        "filter_data": str(filter_data_path),
        "names": str(names_path),
        "entry_count": len(entries),
        "source_file_count": source_file_count,
        "source_byte_count": source_byte_count,
        "source_offset_group_count": len({(entry.get("Source"), entry.get("Offset")) for entry in entries}),
        "entries": entries,
    }


def split_asset_entries_into_shards(entries: list[dict[str, Any]], shard_count: int) -> list[list[dict[str, Any]]]:
    if not entries:
        return []
    if shard_count <= 1 or len(entries) <= 1:
        return [entries]
    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        groups.setdefault(asset_entry_source_key(entry), []).append(entry)
    actual_shard_count = min(shard_count, len(groups))
    size_cache: dict[str, int] = {}
    group_records = [
        {
            "source_key": source_key,
            "entries": group,
            "entry_count": len(group),
            "source_size": asset_source_size(source_key, size_cache),
        }
        for source_key, group in groups.items()
    ]

    total_source_bytes = sum(asset_source_size(source, size_cache) for source in groups)
    target_source_bytes = max(1.0, total_source_bytes / actual_shard_count)
    target_source_files = max(1.0, len(groups) / actual_shard_count)
    target_entries = max(1.0, len(entries) / actual_shard_count)
    shards: list[dict[str, Any]] = [
        {
            "entries": [],
            "source_count": 0,
            "source_bytes": 0,
            "entry_count": 0,
        }
        for _ in range(actual_shard_count)
    ]

    def candidate_score(shard: dict[str, Any], group: dict[str, Any]) -> tuple[float, float, float, float]:
        source_bytes = shard["source_bytes"] + group["source_size"]
        source_files = shard["source_count"] + 1
        entry_count = shard["entry_count"] + group["entry_count"]
        byte_ratio = source_bytes / target_source_bytes
        file_ratio = source_files / target_source_files
        entry_ratio = entry_count / target_entries
        return (max(byte_ratio, file_ratio, entry_ratio), byte_ratio, file_ratio, entry_ratio)

    for group in sorted(
        group_records,
        key=lambda item: (-item["source_size"], -item["entry_count"], str(item["source_key"]).casefold()),
    ):
        shard = min(shards, key=lambda candidate: candidate_score(candidate, group))
        shard["entries"].extend(group["entries"])
        shard["source_count"] += 1
        shard["source_bytes"] += group["source_size"]
        shard["entry_count"] += group["entry_count"]

    return [shard["entries"] for shard in shards if shard["entries"]]


def prune_unmatched_animestudio_asset_outputs(
    output_root: Path,
    source: str,
    stage: str,
    entries: list[dict[str, Any]],
    type_name: str,
) -> int:
    type_dir = animestudio_stage_dir(output_root, source, stage) / type_name
    # Predicted outputs and dir entries are all under the resolved output_root, so
    # normcase(abspath) normalizes for comparison without a filesystem-touching
    # resolve() per path (matters for large Texture2D sets pruned every export).
    expected = {
        os.path.normcase(os.path.abspath(path))
        for entry in entries
        for path in animestudio_candidate_convert_output_paths(output_root, source, stage, entry)
    }
    removed = 0
    for path in type_dir.iterdir() if type_dir.is_dir() else ():
        if not path.is_file():
            continue
        if os.path.normcase(os.path.abspath(path)) in expected:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError as exc:
            log(f"  warning: unable to prune stale AnimeStudio output {path}: {exc}")
    if stage == "convert_by_type":
        store_path = animestudio_convert_store_path(output_root, source, type_name)
        if store_path.is_file():
            expected_names = {Path(path).name.casefold() for path in expected if is_store_file(Path(path).name)}
            with UnityObjectStoreWriter(store_path) as writer:
                stale = [name for name in writer.stamps(type_name) if name.casefold() not in expected_names]
                removed += writer.delete(type_name, stale)
    return removed


def remove_animestudio_asset_outputs(
    output_root: Path,
    source: str,
    stage: str,
    entries: list[dict[str, Any]],
) -> int:
    removed = 0
    seen: set[str] = set()
    store_names: dict[str, set[str]] = {}
    for entry in entries:
        for path in animestudio_candidate_convert_output_paths(output_root, source, stage, entry):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            seen.add(key)
            if stage == "convert_by_type" and is_store_file(path.name):
                store_names.setdefault(str(entry.get("Type") or ""), set()).add(path.name)
            if not path.is_file():
                continue
            try:
                path.unlink()
                removed += 1
            except OSError as exc:
                log(f"  warning: unable to remove stale AnimeStudio output {path}: {exc}")
    for type_name, names in store_names.items():
        store_path = animestudio_convert_store_path(output_root, source, type_name)
        if store_path.is_file():
            with UnityObjectStoreWriter(store_path) as writer:
                existing = {name.casefold(): name for name in writer.stamps(type_name)}
                removed += writer.delete(
                    type_name, [existing[name.casefold()] for name in names if name.casefold() in existing]
                )
    return removed


def asset_entry_ab_identity(entry: dict[str, Any]) -> dict[str, Any]:
    source_path = str(entry.get("Source") or "")
    source_file = Path(source_path) if source_path else None
    return {
        "source_path": source_path,
        "source_name": source_file.name if source_file is not None else "",
        "source_block": source_file.parent.name if source_file is not None else "",
        "offset": normalized_asset_offset(entry.get("Offset")),
    }


def asset_entry_ab_key(entry: dict[str, Any]) -> str:
    return stable_hash(asset_entry_ab_identity(entry))


def parse_log_int(value: Any) -> int | None:
    try:
        return int(str(value), 0)
    except (TypeError, ValueError):
        return None


def normalized_source_leaf(value: Any) -> str:
    source = str(value or "").replace("\\", "/").strip()
    return source.rsplit("/", 1)[-1].casefold() if source else ""


def expected_missing_output_log_indexes(
    log_issues: dict[str, Any] | None,
    *,
    record_key: str,
    sample_key: str,
    allowed_reasons: set[str] | frozenset[str],
) -> tuple[set[tuple[int, int, str]], set[tuple[int, int]]]:
    exact_keys: set[tuple[int, int, str]] = set()
    fallback_keys: set[tuple[int, int]] = set()
    for sample in (log_issues or {}).get(record_key) or (log_issues or {}).get(sample_key) or []:
        if sample.get("reason") not in allowed_reasons:
            continue
        path_id = parse_log_int(sample.get("PathID"))
        source_offset = parse_log_int(sample.get("SourceOffset"))
        if path_id is None or source_offset is None or source_offset < 0:
            continue
        source_names = {
            normalized_source_leaf(sample.get("SourceOriginalPath")),
            normalized_source_leaf(sample.get("SourceFile")),
        }
        source_names.discard("")
        if source_names:
            for source_name in source_names:
                exact_keys.add((path_id, source_offset, source_name))
        else:
            fallback_keys.add((path_id, source_offset))
    return exact_keys, fallback_keys


def record_matches_expected_missing_output_log(
    record: dict[str, Any],
    exact_keys: set[tuple[int, int, str]],
    fallback_keys: set[tuple[int, int]],
) -> bool:
    entry = record["entry"]
    path_id = parse_log_int(entry.get("PathID"))
    source_offset = normalized_asset_offset(entry.get("Offset"))
    if path_id is None or source_offset < 0:
        return False
    source_leaf = normalized_source_leaf(entry.get("Source"))
    if source_leaf and (path_id, source_offset, source_leaf) in exact_keys:
        return True
    return (path_id, source_offset) in fallback_keys


def asset_output_record_sample(record: dict[str, Any]) -> dict[str, Any]:
    entry = record["entry"]
    sample = {
        "name": entry.get("Name"),
        "path_id": entry.get("PathID"),
        "type": entry.get("Type"),
        "container": entry.get("Container"),
        "hash": entry.get("Hash"),
        "output_path": str(record["output_path"]) if record.get("output_path") is not None else None,
        "output_exists": bool(record.get("output_exists")),
    }
    predicted_output_path = record.get("predicted_output_path")
    if record.get("output_name_mismatch") and predicted_output_path is not None:
        sample["predicted_output_path"] = str(predicted_output_path)
        sample["output_name_mismatch"] = True
        sample.update(asset_output_name_mismatch_details(record))
    if record.get("output_is_marker"):
        sample["output_marker"] = True
    candidate_count = int(record.get("path_id_output_candidate_count") or 0)
    if candidate_count > 1:
        sample["path_id_output_candidate_count"] = candidate_count
    return sample


def asset_output_collision_identity(record: dict[str, Any], *, include_hash: bool) -> tuple[str, Any, str, str]:
    entry = record["entry"]
    parsed_path_id = parse_log_int(entry.get("PathID"))
    path_id: Any = parsed_path_id if parsed_path_id is not None else str(entry.get("PathID") or "")
    digest = str(entry.get("Hash") or "").casefold() if include_hash else ""
    return (
        str(entry.get("Type") or ""),
        path_id,
        str(entry.get("Name") or ""),
        digest,
    )


def classify_output_path_collision(records: list[dict[str, Any]]) -> str:
    source_group_count = len({record["ab_key"] for record in records})
    if source_group_count <= 1:
        return "duplicate_output_path"
    identities = {asset_output_collision_identity(record, include_hash=True) for record in records}
    if len(identities) == 1:
        return "shared_output_reference"
    identities_without_hash = {
        asset_output_collision_identity(record, include_hash=False)
        for record in records
    }
    if len(identities_without_hash) == 1:
        if {str(record["entry"].get("Type") or "") for record in records} == {"Texture2D"}:
            return "same_asset_id_output_reference"
        return "raw_hash_output_collision"
    return "identity_output_collision"


def build_animestudio_asset_output_status(
    output_root: Path,
    source: str,
    stage: str,
    type_name: str,
    entries: list[dict[str, Any]],
    *,
    missing_outputs_allowed: bool,
    log_issues: dict[str, Any] | None = None,
) -> dict[str, Any]:
    output_records: list[dict[str, Any]] = []
    records_by_output_path: dict[str, list[dict[str, Any]]] = {}
    records_by_ab: dict[str, list[dict[str, Any]]] = {}
    ab_identities: dict[str, dict[str, Any]] = {}
    store_stamps = (
        animestudio_convert_store_stamps(output_root, source, type_name)
        if stage == "convert_by_type" else {}
    )
    store_names = {stamp[0] for stamp in store_stamps.values()}
    store_name_keys = set(store_stamps)
    output_path_id_index = build_animestudio_output_path_id_index(
        output_root, source, stage, type_name, store_names
    )
    # Objects in bundles the effective manifest replaced were skipped on
    # purpose (--skip_sources_file); they are not missing outputs.
    entries, overlay_skipped_entry_count = without_overlay_skipped_entries(source, entries)
    entries, unreferenced_entry_count = effective_asset_entries(output_root, entries)

    for entry in entries:
        resolved_output = resolve_animestudio_convert_output_path(
            output_root,
            source,
            stage,
            entry,
            output_path_id_index,
            store_name_keys,
        )
        output_path = resolved_output["output_path"]
        output_key = os.path.normcase(os.path.abspath(output_path)) if output_path is not None else ""
        output_exists = bool(resolved_output["output_exists"])
        ab_key = asset_entry_ab_key(entry)
        record = {
            "entry": entry,
            "ab_key": ab_key,
            "output_path": output_path,
            "output_key": output_key,
            "output_exists": output_exists,
            "predicted_output_path": resolved_output.get("predicted_output_path"),
            "output_name_mismatch": bool(resolved_output.get("output_name_mismatch")),
            "output_is_marker": bool(resolved_output.get("output_is_marker")),
            "path_id_output_candidate_count": int(resolved_output.get("path_id_output_candidate_count") or 0),
        }
        output_records.append(record)
        records_by_ab.setdefault(ab_key, []).append(record)
        ab_identities.setdefault(ab_key, asset_entry_ab_identity(entry))
        if output_key:
            records_by_output_path.setdefault(output_key, []).append(record)

    duplicate_output_keys = {
        output_key for output_key, records in records_by_output_path.items() if len(records) > 1
    }
    cross_ab_output_keys = {
        output_key
        for output_key, records in records_by_output_path.items()
        if len({record["ab_key"] for record in records}) > 1
    }
    output_collision_kind_by_key = {
        output_key: classify_output_path_collision(records)
        for output_key, records in records_by_output_path.items()
        if len(records) > 1
    }
    shared_output_reference_keys = {
        output_key
        for output_key, kind in output_collision_kind_by_key.items()
        if kind == "shared_output_reference"
    }
    same_asset_id_output_reference_keys = {
        output_key
        for output_key, kind in output_collision_kind_by_key.items()
        if kind == "same_asset_id_output_reference"
    }
    raw_hash_output_collision_keys = {
        output_key
        for output_key, kind in output_collision_kind_by_key.items()
        if kind == "raw_hash_output_collision"
    }
    identity_output_collision_keys = {
        output_key
        for output_key, kind in output_collision_kind_by_key.items()
        if kind == "identity_output_collision"
    }
    uncertain_output_collision_keys = raw_hash_output_collision_keys | identity_output_collision_keys
    uncertain_duplicate_output_keys = {
        output_key
        for output_key, kind in output_collision_kind_by_key.items()
        if kind == "duplicate_output_path"
    }
    missing_records = [record for record in output_records if not record["output_exists"]]
    missing_output_keys = {record["output_key"] for record in missing_records if record["output_key"]}
    marker_output_records = [record for record in output_records if record.get("output_is_marker")]
    name_mismatch_records = [record for record in output_records if record.get("output_name_mismatch")]
    alternate_name_records = [
        record for record in name_mismatch_records
        if not record.get("output_is_marker")
    ]
    alternate_name_reason_counts: dict[str, int] = {}
    alternate_name_source_hint_counts: dict[str, int] = {}
    alternate_name_case_normalized_count = 0
    for record in alternate_name_records:
        details = asset_output_name_mismatch_details(record)
        reason = str(details.get("name_mismatch_reason") or "unknown")
        source_hint = str(details.get("name_source_hint") or "unknown")
        alternate_name_reason_counts[reason] = alternate_name_reason_counts.get(reason, 0) + 1
        alternate_name_source_hint_counts[source_hint] = alternate_name_source_hint_counts.get(source_hint, 0) + 1
        if details.get("case_normalized"):
            alternate_name_case_normalized_count += 1
    texture2d_no_output_count = int((log_issues or {}).get("texture2d_no_output_count") or 0)
    texture2d_no_payload_count = int((log_issues or {}).get("texture2d_no_payload_count") or 0)
    texture2d_decode_failed_count = int((log_issues or {}).get("texture2d_decode_failed_count") or 0)
    texture2d_no_output_samples = list((log_issues or {}).get("texture2d_no_output_samples") or [])[:ANIMESTUDIO_LOG_SAMPLE_LIMIT]
    mesh_no_output_count = int((log_issues or {}).get("mesh_no_output_count") or 0)
    mesh_expected_no_output_count = int((log_issues or {}).get("mesh_expected_no_output_count") or 0)
    mesh_suspicious_no_output_count = int((log_issues or {}).get("mesh_suspicious_no_output_count") or 0)
    mesh_no_output_samples = list((log_issues or {}).get("mesh_no_output_samples") or [])[:ANIMESTUDIO_LOG_SAMPLE_LIMIT]
    animator_no_output_count = int((log_issues or {}).get("animator_no_output_count") or 0)
    animator_no_mesh_count = int((log_issues or {}).get("animator_no_mesh_count") or 0)
    animator_suspicious_no_output_count = int((log_issues or {}).get("animator_suspicious_no_output_count") or 0)
    animator_no_output_samples = list((log_issues or {}).get("animator_no_output_samples") or [])[:ANIMESTUDIO_LOG_SAMPLE_LIMIT]
    texture2d_no_payload_record_ids: set[int] = set()
    if type_name == "Texture2D" and missing_records and texture2d_no_payload_count:
        exact_log_keys, fallback_log_keys = expected_missing_output_log_indexes(
            log_issues,
            record_key="texture2d_no_output_records",
            sample_key="texture2d_no_output_samples",
            allowed_reasons=ANIMESTUDIO_TEXTURE2D_NO_PAYLOAD_REASONS,
        )
        texture2d_no_payload_record_ids = {
            id(record)
            for record in missing_records
            if record_matches_expected_missing_output_log(record, exact_log_keys, fallback_log_keys)
        }
    mesh_expected_no_output_record_ids: set[int] = set()
    if type_name == "Mesh" and missing_records and mesh_expected_no_output_count:
        exact_log_keys, fallback_log_keys = expected_missing_output_log_indexes(
            log_issues,
            record_key="mesh_no_output_records",
            sample_key="mesh_no_output_samples",
            allowed_reasons=ANIMESTUDIO_MESH_EXPECTED_NO_OUTPUT_REASONS,
        )
        mesh_expected_no_output_record_ids = {
            id(record)
            for record in missing_records
            if record_matches_expected_missing_output_log(record, exact_log_keys, fallback_log_keys)
        }
    classified_no_payload_missing_output_count = 0
    if type_name == "Texture2D":
        classified_no_payload_missing_output_count = len(texture2d_no_payload_record_ids)
    classified_mesh_expected_missing_output_count = 0
    if type_name == "Mesh":
        classified_mesh_expected_missing_output_count = len(mesh_expected_no_output_record_ids)
    allowed_missing_output_count = (
        len(missing_records)
        if missing_outputs_allowed
        else classified_no_payload_missing_output_count + classified_mesh_expected_missing_output_count
    )
    suspicious_missing_output_count = max(0, len(missing_records) - allowed_missing_output_count)
    if type_name == "Texture2D" and texture2d_decode_failed_count:
        suspicious_missing_output_count = max(suspicious_missing_output_count, texture2d_decode_failed_count)
    if type_name == "Mesh" and mesh_suspicious_no_output_count:
        suspicious_missing_output_count = max(suspicious_missing_output_count, mesh_suspicious_no_output_count)
    output_path_collision_samples: list[dict[str, Any]] = []
    for output_key in sorted(cross_ab_output_keys)[:20]:
        records = records_by_output_path[output_key]
        output_path = records[0].get("output_path")
        output_path_collision_samples.append(
            {
                "output_path": str(output_path) if output_path is not None else None,
                "collision_kind": output_collision_kind_by_key.get(output_key),
                "entry_count": len(records),
                "source_group_count": len({record["ab_key"] for record in records}),
                "samples": [asset_output_record_sample(record) for record in records[:5]],
            }
        )

    status_counts: dict[str, int] = {}
    groups: list[dict[str, Any]] = []
    for ab_key, records in sorted(
        records_by_ab.items(),
        key=lambda item: (
            str(ab_identities[item[0]].get("source_path") or "").casefold(),
            int(ab_identities[item[0]].get("offset") or -1),
        ),
    ):
        entry_count = len(records)
        output_entry_count = sum(1 for record in records if record["output_exists"])
        missing_entry_count = entry_count - output_entry_count
        duplicate_entry_count = sum(1 for record in records if record["output_key"] in duplicate_output_keys)
        uncertain_duplicate_entry_count = sum(
            1 for record in records if record["output_key"] in uncertain_duplicate_output_keys
        )
        cross_ab_collision_entry_count = sum(1 for record in records if record["output_key"] in cross_ab_output_keys)
        shared_reference_entry_count = sum(
            1 for record in records if record["output_key"] in shared_output_reference_keys
        )
        same_asset_id_reference_entry_count = sum(
            1 for record in records if record["output_key"] in same_asset_id_output_reference_keys
        )
        raw_hash_collision_entry_count = sum(
            1 for record in records if record["output_key"] in raw_hash_output_collision_keys
        )
        identity_collision_entry_count = sum(
            1 for record in records if record["output_key"] in identity_output_collision_keys
        )
        uncertain_collision_entry_count = sum(
            1 for record in records if record["output_key"] in uncertain_output_collision_keys
        )
        allowed_missing_entry_count = 0
        if missing_outputs_allowed:
            allowed_missing_entry_count = missing_entry_count
        elif type_name == "Texture2D":
            allowed_missing_entry_count = sum(
                1
                for record in records
                if not record["output_exists"] and id(record) in texture2d_no_payload_record_ids
            )
        elif type_name == "Mesh":
            allowed_missing_entry_count = sum(
                1
                for record in records
                if not record["output_exists"] and id(record) in mesh_expected_no_output_record_ids
            )
        suspicious_missing_entry_count = missing_entry_count - allowed_missing_entry_count
        if suspicious_missing_entry_count:
            status = "dirty_missing_output"
        elif missing_entry_count:
            status = "allowed_missing_output"
        elif uncertain_collision_entry_count:
            status = "uncertain_output_collision"
        elif uncertain_duplicate_entry_count:
            status = "uncertain_duplicate_output_path"
        else:
            status = "clean_outputs"
        status_counts[status] = status_counts.get(status, 0) + 1
        groups.append(
            {
                "status": status,
                **ab_identities[ab_key],
                "entry_count": entry_count,
                "unique_output_path_count": len({record["output_key"] for record in records if record["output_key"]}),
                "output_entry_count": output_entry_count,
                "missing_entry_count": missing_entry_count,
                "allowed_missing_entry_count": allowed_missing_entry_count,
                "suspicious_missing_entry_count": suspicious_missing_entry_count,
                "duplicate_output_entry_count": duplicate_entry_count,
                "uncertain_duplicate_output_entry_count": uncertain_duplicate_entry_count,
                "cross_ab_output_collision_entry_count": cross_ab_collision_entry_count,
                "shared_output_reference_entry_count": shared_reference_entry_count,
                "same_asset_id_output_reference_entry_count": same_asset_id_reference_entry_count,
                "raw_hash_output_collision_entry_count": raw_hash_collision_entry_count,
                "identity_output_collision_entry_count": identity_collision_entry_count,
                "uncertain_output_collision_entry_count": uncertain_collision_entry_count,
                "missing_output_samples": [asset_output_record_sample(record) for record in records if not record["output_exists"]][:5],
                "output_collision_samples": [
                    asset_output_record_sample(record)
                    for record in records
                    if record["output_key"] in uncertain_output_collision_keys
                ][:5],
                "shared_output_reference_samples": [
                    asset_output_record_sample(record)
                    for record in records
                    if record["output_key"] in shared_output_reference_keys
                ][:5],
                "same_asset_id_output_reference_samples": [
                    asset_output_record_sample(record)
                    for record in records
                    if record["output_key"] in same_asset_id_output_reference_keys
                ][:5],
            }
        )

    type_dir = animestudio_stage_dir(output_root, source, stage) / type_name
    actual_output_file_count = (
        (sum(1 for path in type_dir.iterdir() if path.is_file()) if type_dir.is_dir() else 0)
        + len(store_names)
    )
    export_error_count = int((log_issues or {}).get("export_error_count") or 0)
    summary = {
        "source": source,
        "stage": stage,
        "type": type_name,
        "matched_entry_count": len(entries),
        "overlay_skipped_entry_count": overlay_skipped_entry_count,
        "unreferenced_asset_map_entry_count": unreferenced_entry_count,
        "source_group_count": len(groups),
        "status_counts": status_counts,
        "clean_source_group_count": status_counts.get("clean_outputs", 0),
        "dirty_source_group_count": len(groups) - status_counts.get("clean_outputs", 0),
        "output_entry_count": sum(1 for record in output_records if record["output_exists"]),
        "unique_output_path_count": len(records_by_output_path),
        "output_unique_path_count": sum(
            1 for records in records_by_output_path.values() if any(record["output_exists"] for record in records)
        ),
        "actual_output_file_count": actual_output_file_count,
        "marker_output_count": len(marker_output_records),
        "marker_output_samples": [asset_output_record_sample(record) for record in marker_output_records[:20]],
        "name_mismatch_output_count": len(name_mismatch_records),
        "name_mismatch_output_samples": [asset_output_record_sample(record) for record in name_mismatch_records[:20]],
        "alternate_name_output_count": len(alternate_name_records),
        "alternate_name_reason_counts": dict(sorted(alternate_name_reason_counts.items())),
        "alternate_name_source_hint_counts": dict(sorted(alternate_name_source_hint_counts.items())),
        "alternate_name_case_normalized_count": alternate_name_case_normalized_count,
        "alternate_name_output_samples": [asset_output_record_sample(record) for record in alternate_name_records[:20]],
        "missing_output_count": len(missing_records),
        "missing_unique_output_count": len(missing_output_keys),
        "allowed_missing_output_count": allowed_missing_output_count,
        "suspicious_missing_output_count": suspicious_missing_output_count,
        "classified_no_payload_missing_output_count": classified_no_payload_missing_output_count,
        "classified_mesh_expected_missing_output_count": classified_mesh_expected_missing_output_count,
        "texture2d_no_output_count": texture2d_no_output_count,
        "texture2d_no_payload_count": texture2d_no_payload_count,
        "texture2d_decode_failed_count": texture2d_decode_failed_count,
        "texture2d_no_output_samples": texture2d_no_output_samples,
        "mesh_no_output_count": mesh_no_output_count,
        "mesh_expected_no_output_count": mesh_expected_no_output_count,
        "mesh_suspicious_no_output_count": mesh_suspicious_no_output_count,
        "mesh_no_output_samples": mesh_no_output_samples,
        "animator_no_output_count": animator_no_output_count,
        "animator_no_mesh_count": animator_no_mesh_count,
        "animator_suspicious_no_output_count": animator_suspicious_no_output_count,
        "animator_no_output_samples": animator_no_output_samples,
        "duplicate_output_path_group_count": len(duplicate_output_keys),
        "duplicate_output_entry_count": sum(len(records_by_output_path[key]) - 1 for key in duplicate_output_keys),
        "uncertain_duplicate_output_path_group_count": len(uncertain_duplicate_output_keys),
        "uncertain_duplicate_output_entry_count": sum(
            len(records_by_output_path[key])
            for key in uncertain_duplicate_output_keys
        ),
        "cross_ab_output_collision_group_count": len(cross_ab_output_keys),
        "cross_ab_output_collision_entry_count": sum(len(records_by_output_path[key]) for key in cross_ab_output_keys),
        "shared_output_reference_group_count": len(shared_output_reference_keys),
        "shared_output_reference_entry_count": sum(
            len(records_by_output_path[key])
            for key in shared_output_reference_keys
        ),
        "same_asset_id_output_reference_group_count": len(same_asset_id_output_reference_keys),
        "same_asset_id_output_reference_entry_count": sum(
            len(records_by_output_path[key])
            for key in same_asset_id_output_reference_keys
        ),
        "raw_hash_output_collision_group_count": len(raw_hash_output_collision_keys),
        "raw_hash_output_collision_entry_count": sum(
            len(records_by_output_path[key])
            for key in raw_hash_output_collision_keys
        ),
        "identity_output_collision_group_count": len(identity_output_collision_keys),
        "identity_output_collision_entry_count": sum(
            len(records_by_output_path[key])
            for key in identity_output_collision_keys
        ),
        "uncertain_output_collision_group_count": len(uncertain_output_collision_keys),
        "uncertain_output_collision_entry_count": sum(
            len(records_by_output_path[key])
            for key in uncertain_output_collision_keys
        ),
        "unmapped_export_error_count": export_error_count,
    }
    return {
        "schema_version": 1,
        "generated_at_epoch": int(time.time()),
        "summary": summary,
        "output_path_collision_samples": output_path_collision_samples,
        "source_groups": groups,
    }


def write_animestudio_asset_status_manifest(
    output_root: Path,
    source: str,
    stage: str,
    type_name: str,
    entries: list[dict[str, Any]],
    *,
    missing_outputs_allowed: bool,
    log_issues: dict[str, Any] | None = None,
) -> dict[str, Any]:
    path = animestudio_asset_status_path(output_root, source, stage, type_name)
    status = build_animestudio_asset_output_status(
        output_root=output_root,
        source=source,
        stage=stage,
        type_name=type_name,
        entries=entries,
        missing_outputs_allowed=missing_outputs_allowed,
        log_issues=log_issues,
    )
    status["summary"]["manifest_path"] = str(path)
    ensure_dir(path.parent)
    write_json(path, status, compact=True)
    return status["summary"]


def write_animestudio_report_only_asset_statuses(
    output_root: Path,
    source: str,
    stage: str,
    plan: dict[str, Any],
    *,
    item_names: set[str] | None = None,
    skip_existing_types: bool = False,
) -> list[dict[str, Any]]:
    options = plan.get("options") or {}
    if stage != "convert_by_type" or options.get("export_type") != "Convert":
        return []
    if not options.get("asset_map_filter"):
        return []
    map_name = options.get("map_name")
    if not map_name:
        return []
    map_json = normalize_asset_map_path(map_name)
    if not map_json.exists():
        log(f"  animestudio report-only status {stage} for {source}: missing JSON map {map_json}")
        return []

    started = time.time()
    map_entries_cache = plan.setdefault("_asset_map_entries_cache", {})
    map_entries_key = str(map_json)
    map_entries = map_entries_cache.get(map_entries_key)
    if map_entries is None:
        map_entries = load_animestudio_asset_map_entries(map_json)
        map_entries_cache[map_entries_key] = map_entries

    written: list[dict[str, Any]] = []
    existing_types = {
        str(asset_info.get("type") or "")
        for asset_info in plan.get("asset_caches", [])
        if isinstance(asset_info, dict)
    }
    for item in plan.get("items", []):
        item_name = str(item.get("item_name") or "")
        if item_names is not None and item_name not in item_names:
            continue
        type_spec = item.get("type_spec")
        if type_spec is None:
            continue
        type_name = animestudio_type_name(type_spec)
        if skip_existing_types and type_name in existing_types:
            continue
        if not animestudio_asset_cache_supported(stage, options, type_name):
            continue
        matched_entries = dedupe_asset_entries(
            filter_animestudio_asset_map_entries(
                map_path=map_json,
                type_name=type_name,
                names=options.get("names"),
                containers=options.get("containers"),
                entries=map_entries,
            )
        )
        missing_outputs_allowed = type_name in ANIMESTUDIO_ALLOW_MISSING_CONVERT_OUTPUT_TYPES
        status_summary = write_animestudio_asset_status_manifest(
            output_root=output_root,
            source=source,
            stage=stage,
            type_name=type_name,
            entries=matched_entries,
            missing_outputs_allowed=missing_outputs_allowed,
        )
        asset_info = {
            "enabled": False,
            "report_only": True,
            "cache_path": None,
            "map_json": str(map_json),
            "type": type_name,
            "output_extension": animestudio_convert_output_extension(type_name),
            "matched_entry_count": len(matched_entries),
            "cached_entry_count": 0,
            "pending_entry_count": 0,
            "shard_count": 0,
            "prepare_seconds": round(time.time() - started, 3),
            "export_error_count": 0,
        }
        for key in (
            "manifest_path",
            "output_entry_count",
            "unique_output_path_count",
            "output_unique_path_count",
            "actual_output_file_count",
            "marker_output_count",
            "name_mismatch_output_count",
            "alternate_name_output_count",
            "alternate_name_reason_counts",
            "alternate_name_source_hint_counts",
            "alternate_name_case_normalized_count",
            "missing_output_count",
            "missing_unique_output_count",
            "allowed_missing_output_count",
            "duplicate_output_path_group_count",
            "duplicate_output_entry_count",
            "uncertain_duplicate_output_path_group_count",
            "uncertain_duplicate_output_entry_count",
            "cross_ab_output_collision_group_count",
            "cross_ab_output_collision_entry_count",
            "shared_output_reference_group_count",
            "shared_output_reference_entry_count",
            "same_asset_id_output_reference_group_count",
            "same_asset_id_output_reference_entry_count",
            "raw_hash_output_collision_group_count",
            "raw_hash_output_collision_entry_count",
            "identity_output_collision_group_count",
            "identity_output_collision_entry_count",
            "uncertain_output_collision_group_count",
            "uncertain_output_collision_entry_count",
            "source_group_count",
            "clean_source_group_count",
            "dirty_source_group_count",
            "unmapped_export_error_count",
        ):
            asset_info[key] = status_summary.get(key)
        plan.setdefault("asset_caches", []).append(asset_info)
        existing_types.add(type_name)
        plan.setdefault("item_file_counts", {})[type_name] = int(status_summary.get("actual_output_file_count") or 0)
        written.append(asset_info)
        log(
            f"  animestudio report-only status {stage}:{type_name} for {source}: "
            f"matched={asset_info['matched_entry_count']} "
            f"outputs={asset_info['output_entry_count']} "
            f"missing={asset_info['missing_output_count']} "
            f"manifest={asset_info['manifest_path']}"
        )

    if written:
        plan["asset_cache"] = written[-1]
    return written


def animestudio_type_name(type_spec: str | None) -> str:
    if not type_spec:
        return ANIMESTUDIO_MANIFEST_MAP_LABEL
    return str(type_spec).split(":", 1)[0]


def animestudio_log_suffix(item_name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", item_name).strip("._") or "item"


def animestudio_stage_items(stage: str, types: tuple[str, ...]) -> list[tuple[str | None, str]]:
    if stage == "maps":
        return [(None, ANIMESTUDIO_MANIFEST_MAP_LABEL)]
    return [(type_spec, animestudio_type_name(type_spec)) for type_spec in types]


def animestudio_type_specs(type_names: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(f"{name}{ANIMESTUDIO_TYPE_SPEC_SUFFIX}" for name in type_names)


def preset_unity_scope(scope: str, asset_mode: str) -> ExtractionScope:
    """The Unity selection an `--animestudio-scope`/`--asset-mode` preset names."""
    if scope == "story":
        return UNITY_LEVELS["story"]
    assets = UNITY_LEVELS[asset_mode]
    return UNITY_LEVELS["story"] | assets if scope == "all" else assets


def animestudio_stage_options(extraction: ExtractionScope) -> dict[str, dict[str, Any]]:
    """Per-stage AnimeStudio options for one Unity selection.

    Convert always loads through the asset map. JSON loads through it only when
    no Story carrier is selected: Story TextAssets include DialogTree sources
    the generated map does not list, and a map-filtered MonoBehaviour load loses
    script names and cross-bundle PPtr targets, so any carrier keeps the whole
    JSON stage on the broad load (the per-type TextAsset map filter still
    applies there). Classes that must resolve across bundles
    (`ANIMESTUDIO_ASSET_MAP_FILTER_UNSAFE_TYPES`) fall back to a broad load per
    call either way.
    """
    convert_types = animestudio_type_specs(extraction.convert_classes)
    json_types = animestudio_type_specs(extraction.json_classes)
    return {
        "maps": {"map_op": "Both", "map_type": "JSON,MessagePack"},
        "convert_by_type": {
            "export_type": "Convert",
            "types": convert_types,
            "asset_map_filter": bool(convert_types),
            "webui_asset_filter": extraction.webui_textures_only,
        },
        "json_by_type": {
            "export_type": "JSON",
            "types": json_types,
            "asset_map_filter": bool(json_types) and not extraction.exports_story_carriers,
        },
    }


def animestudio_cli_type_tree_priority(value: str) -> str:
    return {
        "serialized-first": "SerializedFirst",
        "script-first": "ScriptFirst",
    }[value]


def animestudio_json_map_filter_applies(
    stage: str,
    options: dict[str, Any],
    type_specs: tuple[str, ...],
) -> bool:
    """Whether this json_by_type job may load through the asset map.

    Every type in the job must be one the map fully covers; a merged job that
    mixes a covered type with an uncovered one stays broad so the uncovered
    type still sees every bundle.
    """
    if stage != "json_by_type" or not options.get("json_map_filter_map"):
        return False
    if options.get("asset_map_filter"):
        return False  # already map-filtered stage-wide
    if not type_specs:
        return False
    names = tuple(animestudio_type_name(spec) for spec in type_specs)
    if not all(name in ANIMESTUDIO_JSON_MAP_FILTER_TYPES for name in names):
        return False
    return animestudio_map_filter_is_safe(type_specs)


def animestudio_story_name_filter_applies(
    stage: str,
    options: dict[str, Any],
    type_specs: tuple[str, ...],
) -> bool:
    """Whether this job may export only the story-globbed MonoBehaviour names.

    ``--names`` applies to the whole CLI call, so the job must be
    MonoBehaviour-only: a merged job would silently filter its other types too.
    """
    if stage != "json_by_type" or not options.get("story_monobehaviour_names"):
        return False
    if not type_specs:
        return False
    names = tuple(animestudio_type_name(spec) for spec in type_specs)
    return all(name == "MonoBehaviour" for name in names)


def animestudio_effective_names(
    stage: str,
    options: dict[str, Any],
    type_specs: tuple[str, ...],
) -> str | Path | None:
    """Resolve the CLI ``--names`` value for one isolated stage job."""
    if animestudio_story_name_filter_applies(stage, options, type_specs):
        return str(options["story_monobehaviour_names"])
    return options.get("names")


def animestudio_map_filter_is_safe(types: tuple[str, ...]) -> bool:
    return all(animestudio_type_name(type_spec) not in ANIMESTUDIO_ASSET_MAP_FILTER_UNSAFE_TYPES for type_spec in types)


def build_animestudio_stage_signature(stage: str, options: dict[str, Any], type_spec: str | None) -> dict[str, Any]:
    signature = {
        "stage": stage,
        "type_spec": type_spec,
        "export_type": options.get("export_type"),
        "map_op": options.get("map_op"),
        "map_type": options.get("map_type"),
        "map_name": options.get("map_name"),
        "names": animestudio_effective_names(
            stage,
            options,
            (type_spec,) if type_spec is not None else (),
        ),
        "containers": options.get("containers"),
        "filter_data": options.get("filter_data"),
        "asset_map_filter": bool(options.get("asset_map_filter")),
        "json_map_filter": animestudio_json_map_filter_applies(
            stage,
            options,
            (type_spec,) if type_spec is not None else (),
        ),
        "webui_asset_filter": bool(options.get("webui_asset_filter")),
        "webui_asset_filter_signature": options.get("webui_asset_filter_signature"),
        "group_assets": "ByType",
        "game": ANIMESTUDIO_GAME,
        # v2: unnamed objects are named by script class, not a per-run counter.
        "file_naming": "path_id_suffix_v2_script_class",
        "exact_only": True,
        "overlay_skip_sha256": options.get("overlay_skip_sha256"),
        "logger_flags": list(ANIMESTUDIO_LOGGER_FLAGS),
    }
    dependencies = animestudio_convert_parse_dependencies(stage, options.get("export_type"), type_spec)
    if type_spec is not None and animestudio_type_name(type_spec) in MODEL_TYPES and options.get("export_type") == "Convert":
        signature["external_dependencies"] = [dict(row) for row in options.get("unity_dependencies", [])]
    if dependencies:
        signature["parse_dependencies"] = list(dependencies)
    if type_spec is not None and animestudio_type_name(type_spec) == "MonoBehaviour":
        signature["mono_behaviour_type_tree_priority"] = options.get("mono_behaviour_type_tree_priority")
    if (
        options.get("object_index_enabled")
        and stage == "json_by_type"
        and type_spec is not None
        and animestudio_type_name(type_spec) in ANIMESTUDIO_OBJECT_INDEX_TYPES
    ):
        signature["object_index"] = {
            "enabled": True,
            "part_schema_version": ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION,
            "merge_contract": ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT,
            "identity": ANIMESTUDIO_OBJECT_INDEX_IDENTITY,
            "external_resolution": ANIMESTUDIO_OBJECT_INDEX_EXTERNAL_RESOLUTION,
            "scalar_policy": ANIMESTUDIO_OBJECT_INDEX_SCALAR_POLICY,
        }
    if (
        options.get("managed_reference_diagnostics_enabled")
        and stage == "json_by_type"
        and type_spec is not None
        and animestudio_type_name(type_spec) == "MonoBehaviour"
    ):
        signature["managed_reference_diagnostics"] = {
            "enabled": True,
            "type_regex": list(options.get("managed_reference_diagnostic_types") or ()),
            "include_exact_matches": bool(
                options.get("managed_reference_diagnostics_include_exact_matches")
            ),
            "sidecar_schema": "endfield-animestudio-managed-reference-diagnostics-v1",
        }
    return signature


def clear_animestudio_stage_outputs(
    output_root: Path,
    source: str,
    stage: str,
    items: list[dict[str, Any]],
) -> None:
    if stage == "maps":
        return
    stage_root = animestudio_stage_dir(output_root, source, stage)
    for item in items:
        type_spec = item.get("type_spec")
        if type_spec is None:
            continue
        target = stage_root / animestudio_type_name(type_spec)
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        remove_staged_document_stores(stage_root, animestudio_type_name(type_spec))


def plan_animestudio_stage(
    source: str,
    output_root: Path,
    stage: str,
    options: dict[str, Any],
    cli_signature: dict[str, Any] | None = None,
    dummy_dll_signature: dict[str, Any] | None = None,
    source_fingerprint: dict[str, Any] | None = None,
    accepted_cli_signatures: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    # Item-level planning is a plain enumeration: every selected item is queued
    # and no planning-time count_files walk happens (output counts are gathered
    # once at summary time instead). Reuse is decided per asset, not per item,
    # by `prepare_animestudio_asset_shards`; the three signatures recorded here
    # are the non-asset half of `asset_entry_cache_key`.
    items: list[dict[str, Any]] = []
    selected_items: list[str] = []
    run_items: list[str] = []
    type_specs_to_run: list[str] = []

    for type_spec, item_name in animestudio_stage_items(stage, options.get("types", ())):
        selected_items.append(item_name)
        items.append(
            {
                "type_spec": type_spec,
                "item_name": item_name,
                "stage_signature": build_animestudio_stage_signature(stage, options, type_spec),
                "cache_valid": False,
                "refresh_forced": False,
            }
        )
        run_items.append(item_name)
        if type_spec is not None:
            type_specs_to_run.append(type_spec)

    return {
        "source": source,
        "stage": stage,
        "options": options,
        "items": items,
        "selected_items": selected_items,
        "cached_items": [],
        "run_items": run_items,
        "forced_refresh_items": [],
        "item_file_counts": {},
        "item_marker_file_counts": {},
        "type_specs_to_run": tuple(type_specs_to_run),
        "should_run": bool(run_items),
        "cache_state": (
            "per_asset" if options.get("asset_cache_enabled") else "no_cache"
        ),
        "cli_signature": cli_signature,
        "accepted_cli_signatures": [
            signature for signature in accepted_cli_signatures if signature != cli_signature
        ],
        "dummy_dll_signature": dummy_dll_signature,
        "source_fingerprint": source_fingerprint,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Export all currently reachable Endfield VFS content into export_full, "
            "including structured dumps, AnimeStudio recovery outputs, and failure reports."
        )
    )
    parser.add_argument(
        "--game-root",
        type=Path,
        default=DEFAULT_GAME_ROOT,
        help="Path to the game's Endfield_Data directory",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output root for the full export",
    )
    parser.add_argument(
        "--structured-dumper",
        dest="structured_dumper",
        type=Path,
        default=DEFAULT_STRUCTURED_DUMPER,
        help="Path to AnimeStudio CLI for VFS structured exports",
    )
    parser.add_argument(
        "--structured-dump-mode",
        choices=STRUCTURED_DUMP_MODES,
        default=None,
        help=(
            "Structured preset; each level contains the one below. `focused` (the default) dumps "
            "Table, JsonData, video and Lua. `default` adds the Terrain `_H` height grids map "
            "recovery reads. `full` takes Terrain whole and adds the undecoded blocks (Streaming, "
            "DynamicStreaming, IV, ExtendData, IFixPatch, the bundle manifest), published "
            "byte-for-byte under raw/. Bundles and audio packages are never dumped."
        ),
    )
    parser.add_argument(
        "--structured",
        nargs="+",
        choices=STRUCTURED_BLOCKS,
        metavar="BLOCK",
        default=None,
        help=(
            "Dump exactly these structured blocks instead of a --structured-dump-mode preset: "
            + ", ".join(STRUCTURED_BLOCKS)
            + ". `terrain-height` is Terrain limited to its `_H` height grids."
        ),
    )
    parser.add_argument(
        "--fluffy",
        dest="structured_dumper",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--animestudio",
        type=Path,
        default=DEFAULT_ANIMESTUDIO,
        help="Path to AnimeStudio CLI executable",
    )
    parser.add_argument(
        "--animestudio-dummy-dlls",
        type=Path,
        default=None,
        help=(
            "Optional DummyDll directory passed to AnimeStudio for MonoBehaviour schema recovery. "
            f"Overrides {ANIMESTUDIO_DUMMY_DLL_ENV}."
        ),
    )
    parser.add_argument(
        "--animestudio-mono-behaviour-type-tree-priority",
        choices=("serialized-first", "script-first"),
        default="serialized-first",
        help=(
            "MonoBehaviour TypeTree priority for AnimeStudio JSON export. "
            "`script-first` tries DummyDll script schemas when available and otherwise falls back."
        ),
    )
    parser.add_argument(
        "--animestudio-object-index",
        action="store_true",
        help=(
            "Build a deterministic original-data object/PPtr index for selected "
            "MonoBehaviour and PlayableDirector JSON jobs. This is opt-in because "
            "a broad Story export produces a large diagnostic index."
        ),
    )
    parser.add_argument(
        "--animestudio-managed-reference-diagnostics",
        action="store_true",
        help=(
            "Write opt-in atomic JSONL sidecars containing exact payload bytes and "
            "cursor evidence for partial MonoBehaviour managed references."
        ),
    )
    parser.add_argument(
        "--animestudio-managed-reference-diagnostic-type",
        action="append",
        default=[],
        metavar="REGEX",
        help=(
            "Limit managed-reference diagnostics to matching assembly::namespace.class "
            "identities. May be repeated; without it all partial managed references are selected."
        ),
    )
    parser.add_argument(
        "--animestudio-managed-reference-diagnostics-include-exact-matches",
        action="store_true",
        help=(
            "Include exact decoded references matching the explicit diagnostic type filters. "
            "This requires --animestudio-managed-reference-diagnostics and at least one type filter."
        ),
    )
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=SOURCES,
        default=SOURCES,
        help="Limit export work to one or more source roots (default: all)",
    )
    parser.add_argument(
        "--animestudio-stages",
        nargs="+",
        choices=ANIMESTUDIO_STAGES,
        default=ANIMESTUDIO_STAGES,
        help="Limit AnimeStudio export to one or more stages (default: all)",
    )
    parser.add_argument(
        "--animestudio-scope",
        choices=ANIMESTUDIO_SCOPES,
        default=None,
        help=(
            "Unity preset. `story` exports the Story carriers (TextAsset, MonoBehaviour and "
            "PlayableDirector JSON). `assets` exports the --asset-mode level. `all` (the default) "
            "combines both."
        ),
    )
    parser.add_argument(
        "--asset-mode",
        dest="animestudio_asset_mode",
        choices=ANIMESTUDIO_ASSET_MODES,
        default=None,
        help=(
            "Asset level of the Unity preset. `focused` (the default) converts only the Texture2D "
            "the generated WebUI references. `default` converts the image/model/animation media and "
            "exports Material and animator-controller JSON. `debug` exports every class."
        ),
    )
    parser.add_argument(
        "--unity-json",
        nargs="+",
        choices=UNITY_JSON_TYPES,
        metavar="CLASS",
        default=None,
        help="Export exactly these Unity classes as JSON instead of a Unity preset.",
    )
    parser.add_argument(
        "--unity-convert",
        nargs="+",
        choices=UNITY_CONVERT_TYPES,
        metavar="CLASS",
        default=None,
        help="Convert exactly these Unity classes instead of a Unity preset.",
    )
    parser.add_argument(
        "--webui-textures-only",
        action="store_true",
        help=(
            "With `--unity-convert Texture2D`, convert only the textures the generated WebUI "
            "references (the `focused` asset level)."
        ),
    )
    parser.add_argument(
        "--sprite-images",
        action="store_true",
        help=(
            "With Sprite in the Convert classes, also keep AnimeStudio's own image of every "
            "Sprite in game/Sprite.sqlite and fail the Sprite export unless each crop document "
            "reproduces it pixel for pixel. Every Sprite is re-exported. A Sprite export "
            "without it removes game/Sprite.sqlite."
        ),
    )
    parser.add_argument(
        "--asset-jobs",
        dest="animestudio_jobs",
        type=int,
        default=ANIMESTUDIO_DEFAULT_JOBS,
        help=(
            "Maximum parallel AnimeStudio CLI processes in the shared worker pool. "
            f"The default {ANIMESTUDIO_DEFAULT_JOBS} lets pooled shards/types share workers; "
            "lower it to limit peak memory."
        ),
    )
    parser.add_argument(
        "--animestudio-shards",
        type=int,
        default=ANIMESTUDIO_DEFAULT_SHARDS,
        help=(
            "Split each map-filtered deterministic asset type into this many filter_data shards. "
            f"The default {ANIMESTUDIO_DEFAULT_SHARDS} keeps per-process asset slices small; "
            f"the shared --asset-jobs pool consumes those shards. "
            "Use 0 to shard by --asset-jobs."
        ),
    )
    parser.add_argument(
        "--animestudio-accept-cli-signature",
        action="append",
        type=Path,
        default=[],
        metavar="JSON",
        help=(
            "Also accept stage-ledger records and asset-cache entries made by the "
            "AnimeStudio build in JSON (an extraction summary, whose "
            "animestudio.exe_signature is read, or that provenance object itself), "
            "re-keying each reused one to the current build. Only for a rebuild whose "
            "reviewed source change cannot alter the reused calls' outputs; every "
            "footprint, input and output check still applies. Repeatable."
        ),
    )
    parser.add_argument(
        "--animestudio-no-asset-cache",
        action="store_true",
        help=(
            "Re-convert every map-filtered asset even when the cross-run asset cache "
            "proves the output is current. The cache key binds each object's XXH64 "
            "content Hash from the asset map, the AnimeStudio CLI/dummy-DLL content "
            "signatures, the stage export options, and the source VFS fingerprint, so "
            "a hit means nothing that can change the output has changed. Use this to "
            "rebuild outputs that were edited or deleted outside the exporter."
        ),
    )
    parser.add_argument(
        "--animestudio-story-monobehaviour-names",
        nargs="?",
        const=ANIMESTUDIO_STORY_MONOBEHAVIOUR_NAME_FILTER,
        default=None,
        metavar="REGEX",
        help=(
            "Export only MonoBehaviour objects whose name matches REGEX "
            f"(default: {ANIMESTUDIO_STORY_MONOBEHAVIOUR_NAME_FILTER}). The "
            "load stays broad, so names and PPtr targets still resolve; only "
            "the written set shrinks -- about 6%% of objects for a story "
            "export. Story consumers glob these files by name, but "
            "parent-chain lookups resolve by PathID and are not covered, so "
            "verify a run reports no unresolved parents before relying on it."
        ),
    )
    parser.add_argument(
        "--no-animestudio-json-map-filter",
        action="store_true",
        help=(
            "Load every json_by_type type broadly instead of routing the "
            "map-complete ones ("
            + ", ".join(sorted(ANIMESTUDIO_JSON_MAP_FILTER_TYPES))
            + ") through the asset map. Filtering emits identical output far "
            "faster; use this only to compare against a broad load."
        ),
    )
    parser.add_argument(
        "--animestudio-broad-json-jobs",
        type=int,
        default=1,
        help=(
            "How many broad Story JSON type jobs `auto` mode may run at once. "
            "These are the unfiltered json_by_type loads, and each retains a full "
            "Endfield object graph, so this bounds peak memory directly. Leave it "
            "at 1 until concurrency is measured with the staged SQLite writer; "
            "earlier loose-file measurements do not establish a safe faster value."
        ),
    )
    parser.add_argument(
        "--animestudio-type-job-mode",
        choices=("auto", "parallel", "merged", "grouped"),
        default="grouped",
        help=(
            "How to run non-sharded AnimeStudio type jobs. `auto` merges map-filtered "
            "json_by_type jobs but runs broad Story JSON types sequentially in isolated "
            "processes; convert_by_type stays on the pooled sharded path. `parallel` "
            "preserves the old concurrent one-process-per-type behavior. "
            "`merged` combines every non-sharded type set. `grouped` keeps "
            + ", ".join(sorted(ANIMESTUDIO_ISOLATED_JSON_TYPES))
            + " and the map-filtered types in their own calls and merges the rest, "
            "run sequentially like `auto`."
        ),
    )
    parser.add_argument(
        "--animestudio-stage-merge-mode",
        choices=ANIMESTUDIO_STAGE_MERGE_MODES,
        default="auto",
        help=(
            "Controls guarded same-process merging across AnimeStudio stages. "
            "`auto` preserves the current split Convert/JSON stage behavior, `never` disables "
            "the merge path explicitly, and `aggressive` runs a Convert primary export with "
            "a JSON secondary export only when the CLI advertises the secondary-export flags."
        ),
    )
    parser.add_argument(
        "--skip-structured",
        action="store_true",
        help="Skip VFS structured exports",
    )
    parser.add_argument(
        "--structured-incremental-manifest",
        type=Path,
        help=(
            "Treat structured files as already refreshed by the local changed-only workflow. "
            "Requires a complete manifest matching the exact current inputs. Other structured "
            "blocks may be selected in the same run; their publication is stamped separately."
        ),
    )
    parser.add_argument(
        "--skip-vfs-index",
        action="store_true",
        help="Skip regenerating VFS metadata indexes; Unity overlay processing still requires existing valid indexes",
    )
    parser.add_argument(
        "--skip-animestudio",
        action="store_true",
        help="Skip broad AnimeStudio CLI export passes",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Do not rerun exports; regenerate summary files from existing logs and outputs",
    )
    parser.add_argument(
        "--report-runs-to-keep",
        type=int,
        default=DEFAULT_REPORT_RUNS_TO_KEEP,
        help=(
            "Number of timestamped export report runs to retain (default: "
            f"{DEFAULT_REPORT_RUNS_TO_KEEP}; 0 disables pruning)."
        ),
    )
    args = parser.parse_args()
    if args.report_runs_to_keep < 0:
        parser.error("--report-runs-to-keep must be 0 or greater")
    try:
        args.extraction = resolve_extraction_scope(args)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def resolve_extraction_scope(args: argparse.Namespace) -> ExtractionScope:
    """The one scope this run exports, from explicit selections or presets.

    An explicit selection replaces its preset rather than narrowing it, so the
    two spellings of one axis cannot be combined.
    """
    if args.structured is not None and args.structured_dump_mode is not None:
        raise ValueError("choose --structured or --structured-dump-mode, not both")
    explicit_unity = args.unity_json is not None or args.unity_convert is not None
    if explicit_unity and (args.animestudio_scope is not None or args.animestudio_asset_mode is not None):
        raise ValueError("choose --unity-json/--unity-convert or --animestudio-scope/--asset-mode, not both")
    if args.webui_textures_only and not explicit_unity:
        raise ValueError("--webui-textures-only needs --unity-convert Texture2D; the preset spelling is --asset-mode focused")
    if args.skip_structured:
        blocks: tuple[str, ...] = ()
    elif args.structured is not None:
        blocks = tuple(args.structured)
    else:
        blocks = STRUCTURED_LEVELS[args.structured_dump_mode or "focused"]
    if explicit_unity:
        unity = ExtractionScope.of(
            json_types=args.unity_json or (),
            convert_types=args.unity_convert or (),
            webui_textures_only=args.webui_textures_only,
        )
    else:
        unity = preset_unity_scope(args.animestudio_scope or "all", args.animestudio_asset_mode or "focused")
    if args.skip_animestudio:
        unity = ExtractionScope()
    return ExtractionScope(
        frozenset(blocks),
        unity.json_types,
        unity.convert_types,
        unity.webui_textures_only,
    )


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_json(path: Path, data: Any, *, compact: bool = False) -> None:
    # Human-facing reports keep indent=2; large machine-only caches/filters use
    # `compact` to cut serialized size, peak string memory, and bytes written.
    if compact:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(data, indent=2, ensure_ascii=False)
    path.write_text(text, encoding="utf-8")


def log(message: str) -> None:
    print(f"[export_full] {message}", flush=True)


def current_report_run_id() -> str:
    return time.strftime("%Y%m%d_%H%M%S", time.localtime())


def prune_export_report_runs(runs_root: Path, current_run: Path, runs_to_keep: int) -> None:
    # Report retention is housekeeping, never a prerequisite for publication.
    # An input-restricted build must not enumerate diagnostic directories.
    from scripts.build_inputs import INPUT_BOUNDARY_ENV, disposable_input
    if os.environ.get(INPUT_BOUNDARY_ENV) == "1" and disposable_input(runs_root):
        log("diagnostic report retention deferred outside the build input boundary")
        return
    if runs_to_keep < 1 or not runs_root.exists():
        return
    current_resolved = current_run.resolve()
    run_dirs = sorted(
        (
            path
            for path in runs_root.iterdir()
            if path.is_dir() and re.fullmatch(r"\d{8}_\d{6}", path.name)
        ),
        key=lambda path: path.name,
        reverse=True,
    )
    for path in run_dirs[runs_to_keep:]:
        if path.resolve() == current_resolved:
            continue
        shutil.rmtree(path)


def load_previous_summary(path: Path) -> dict[str, Any]:
    """Only the selected export owns its freshness/cache baseline."""
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8-sig"))
    return {}


def structured_freshness_source_sizes(
    *,
    skip_structured: bool,
    selected_sources: tuple[str, ...],
    current_source_sizes: dict[str, dict[str, Any]],
    previous_summary: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Return the source fingerprints that actually produced structured data.

    Asset-only exports intentionally leave structured Story/Table outputs
    untouched. Publishing current installed-game fingerprints as their
    freshness authority would make old structured data appear current after a
    client update, so a skipped structured stage preserves its previous
    per-source fingerprints and fails closed when none exist.
    """
    if not skip_structured:
        return current_source_sizes
    previous_sizes = previous_summary.get("source_sizes") or {}
    return {
        source: dict(previous_sizes.get(source) or {})
        for source in selected_sources
    }


def load_structured_incremental_manifest(
    path: Path,
    *,
    game_root: Path,
    output_root: Path,
    selected_sources: tuple[str, ...],
    current_source_sizes: dict[str, dict[str, Any]],
    structured_dump_mode: str | None = None,
) -> dict[str, Any]:
    """Validate the commit gate written by export_changed_game_data.prepare."""

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read incremental structured manifest {path}: {exc}") from exc
    if payload.get("schemaVersion") != 1 or payload.get("complete") is not True or payload.get("applied") is not True:
        raise ValueError(f"incremental structured manifest is not complete/applied: {path}")
    if payload.get("updatesIntegration") != "disabled":
        raise ValueError("incremental structured manifest must explicitly disable Updates integration")
    if payload.get("structuredDumpMode") not in {"focused", "default"}:
        raise ValueError(f"incremental structured manifest has an unsupported dump mode: {path}")
    if structured_dump_mode is not None and payload.get("structuredDumpMode") != structured_dump_mode:
        raise ValueError(
            "incremental structured manifest dump mode does not match this export: "
            f"expected={structured_dump_mode}, actual={payload.get('structuredDumpMode')}"
        )
    if os.path.normcase(str(Path(payload.get("gameRoot", "")).resolve())) != os.path.normcase(str(game_root)):
        raise ValueError("incremental structured manifest game root does not match this export")
    if os.path.normcase(str(Path(payload.get("outputRoot", "")).resolve())) != os.path.normcase(str(output_root)):
        raise ValueError("incremental structured manifest output root does not match this export")
    manifest_sizes = payload.get("sourceFingerprints") or {}
    fields = ("files", "bytes", "fingerprint", "latest_mtime_ns")
    for source in selected_sources:
        expected = current_source_sizes[source]
        actual = manifest_sizes.get(source) or {}
        drift = {
            field: {"expected": expected.get(field), "actual": actual.get(field)}
            for field in fields
            if expected.get(field) != actual.get(field)
        }
        if drift:
            raise ValueError(f"incremental structured manifest source drift for {source}: {drift}")
    return payload


def structured_dump_steps_for_source(steps: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    return [
        step
        for step in steps
        if not step.get("sources") or source in step["sources"]
    ]


def describe_structured_dump_steps(steps: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for step in steps:
        block_types = step.get("block_types") or ()
        file_regexes = step.get("file_regexes") or ()
        block_text = ",".join(str(item) for item in block_types) if block_types else "all"
        if file_regexes:
            regex_text = ",".join(str(item) for item in file_regexes)
            parts.append(f"{step['name']}[{block_text}; files={regex_text}]")
        else:
            parts.append(f"{step['name']}[{block_text}]")
    return "; ".join(parts)


def structured_dump_command_name(source: str, step: dict[str, Any], step_count: int) -> str:
    if step_count == 1:
        return f"{source}_structured_dump"
    return f"{source}_structured_dump_{step['name']}"


def structured_staging_root(output_root: Path) -> Path:
    # The structured dump lands here first and is published into game/ by
    # publish_structured_dump, which drops the VFS `Data/` prefix.
    return ExportLayout(output_root).work_dir / "structured"


def structured_output_dir(output_root: Path, source: str) -> Path:
    return structured_staging_root(output_root) / source


def reset_structured_output_dir(output_root: Path, source: str) -> Path:
    target = structured_output_dir(output_root, source)
    allowed_root = structured_staging_root(output_root).resolve()
    target_resolved = target.resolve()
    try:
        target_resolved.relative_to(allowed_root)
    except ValueError as exc:
        raise RuntimeError(f"refusing to clear structured output outside {allowed_root}: {target_resolved}") from exc
    if target_resolved == allowed_root:
        raise RuntimeError(f"refusing to clear structured root directly: {target_resolved}")

    if target.exists() or target.is_symlink():
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
    target.mkdir(parents=True, exist_ok=True)
    return target


def resolve_existing_structured_output_dir(output_root: Path, source: str) -> Path:
    return structured_output_dir(output_root, source)


def vfs_index_dir(output_root: Path, source: str) -> Path:
    return ExportLayout(output_root).vfs_index_dir(source)


VFS_INDEX_BLOCKS: tuple[tuple[str, str], ...] = (
    ("bundle", "bundle"),
    ("initial-bundle", "initial-bundle"),
)


def vfs_index_path(output_root: Path, source: str, block_name: str = "bundle") -> Path:
    return vfs_index_dir(output_root, source) / f"{block_name.lower()}_vfs_index.json"


def vfs_index_command_name(source: str, block_name: str) -> str:
    return f"{source}_vfs_index_{block_name.replace('-', '_')}"


def summarize_vfs_index(path: Path, result: CommandResult | None = None) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "index_path": str(path),
        "exists": path.exists(),
        "returncode": result.returncode if result is not None else None,
        "stdout_log": result.stdout_log if result is not None else None,
        "stderr_log": result.stderr_log if result is not None else None,
    }
    if result is not None and result.returncode != 0:
        summary["current"] = False
        summary["error"] = "index command failed; an existing index belongs to an earlier run"
        return summary
    if not path.exists():
        return summary

    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        summary["error"] = str(exc)
        return summary

    index_summary = data.get("summary") if isinstance(data, dict) else {}
    if isinstance(index_summary, dict):
        summary.update(
            {
                "block_count": index_summary.get("blockCount"),
                "missing_block_count": index_summary.get("missingBlockCount"),
                "chunk_count": index_summary.get("chunkCount"),
                "missing_chunk_count": index_summary.get("missingChunkCount"),
                "file_count": index_summary.get("fileCount"),
                "byte_count": index_summary.get("byteCount"),
            }
        )
    return summary


def report_vfs_index_failure(
    *, game_root: Path, output_root: Path, reports_root: Path, reports_dir: Path,
    run_id: str, sources: list[str], source_sizes: dict[str, Any],
    commands: list[CommandResult],
) -> int:
    """Record a required catalog failure before overlay selection or Unity work.

    Keep the export's writing marker and published provenance unchanged. The
    failure receipt never borrows counts from an older on-disk index.
    """
    failures = [asdict(item) for item in commands if item.returncode != 0]
    summary = {
        "game_root": str(game_root), "output_root": str(output_root),
        "reports_root": str(reports_root), "reports_run_root": str(reports_dir),
        "report_run_id": run_id, "sources_selected": sources,
        "current_source_sizes": source_sizes,
        "status": "failed", "failure_phase": "vfs_index",
        "commands": [asdict(item) for item in commands],
        "command_failure_count": len(failures), "command_failures": failures,
        "publication_skipped": True,
    }
    lines = ["# Full Export Summary", "", "Required VFS indexing failed; publication was skipped.",
             "Overlay selection, structured dumps and Unity workers were not started.", ""]
    for failure in failures:
        detail = (f"command failed: {failure['name']} returncode={failure['returncode']} "
                  f"stderr={failure['stderr_log']}")
        log(detail)
        lines.append(f"- {detail}")
    for directory in dict.fromkeys((reports_dir, reports_root)):
        ensure_dir(directory)
        write_json(directory / "export_full_summary.json", summary)
        (directory / "export_full_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"stopped after required VFS index failure; summary={reports_dir / 'export_full_summary.json'}")
    return 1


def summarize_vfs_indexes(
    output_root: Path,
    source: str,
    command_results_by_name: dict[str, CommandResult] | None = None,
) -> dict[str, Any]:
    block_summaries: dict[str, dict[str, Any]] = {}
    for block_name, _cli_block_name in VFS_INDEX_BLOCKS:
        result = None
        if command_results_by_name is not None:
            result = command_results_by_name.get(vfs_index_command_name(source, block_name))
        block_summaries[block_name] = summarize_vfs_index(vfs_index_path(output_root, source, block_name), result)

    existing_blocks = {
        block_name: info
        for block_name, info in block_summaries.items()
        if info.get("exists")
    }
    summary: dict[str, Any] = {
        "exists": bool(existing_blocks),
        "blocks": block_summaries,
        "block_names": list(block_summaries),
        "index_paths": [info.get("index_path") for info in existing_blocks.values()],
    }
    if "bundle" in block_summaries:
        summary["index_path"] = block_summaries["bundle"].get("index_path")

    for key in (
        "block_count",
        "missing_block_count",
        "chunk_count",
        "missing_chunk_count",
        "file_count",
        "byte_count",
    ):
        values = [
            info.get(key)
            for info in existing_blocks.values()
            if isinstance(info.get(key), int)
        ]
        summary[key] = sum(values) if values else None

    return summary


def animestudio_source_root(output_root: Path, source: str) -> Path:
    # Per-layer AnimeStudio staging. It doubles as the per-asset reuse cache;
    # publish_unity_outputs syncs its documents into game/Unity.sqlite and
    # mirrors its media into game/Unity as hardlinks.
    return animestudio_work_dir(output_root) / source


def animestudio_stage_dir(output_root: Path, source: str, stage: str) -> Path:
    if stage == "maps":
        return ExportLayout(output_root).asset_map_dir(source)
    return animestudio_source_root(output_root, source) / stage


#: Both JSON and Convert route .json/.anim documents to the same store format.
#: Convert retains per-type staged stores so its per-asset cache can query rows.
ANIMESTUDIO_DOCUMENT_STORE_STAGE = "json_by_type"
ANIMESTUDIO_DOCUMENT_STORE_SUFFIX = ".sqlite"


def animestudio_document_store_path(
    output_root: Path, source: str, type_specs: tuple[str, ...], *,
    stage: str = ANIMESTUDIO_DOCUMENT_STORE_STAGE, filter_data: Path | None = None,
) -> Path:
    """A call's store; sharded Convert calls land apart from the persistent type store."""
    names = ordered_unique(tuple(animestudio_type_name(spec) for spec in type_specs))
    if len(names) == 1:
        stem = names[0]
    else:
        stem = "merged_" + stable_hash(list(names))[:12]
    stage_dir = animestudio_stage_dir(output_root, source, stage)
    if stage == "convert_by_type" and filter_data is not None:
        return (
            animestudio_work_dir(output_root) / "convert_document_calls" / source
            / f"{stem}_{stable_hash(str(filter_data))[:12]}.sqlite"
        )
    return stage_dir / f"{stem}{ANIMESTUDIO_DOCUMENT_STORE_SUFFIX}"


def animestudio_convert_store_path(output_root: Path, source: str, type_name: str) -> Path:
    return animestudio_stage_dir(output_root, source, "convert_by_type") / f"{type_name}.sqlite"


def animestudio_convert_store_stamps(
    output_root: Path, source: str, type_name: str,
) -> dict[str, tuple[str, int, int]]:
    """Case-insensitive output names and (size, mtime) for cached Convert documents."""
    path = animestudio_convert_store_path(output_root, source, type_name)
    if not path.is_file():
        return {}
    with UnityObjectStore(path) as store:
        return {row.name.casefold(): (row.name, row.size, row.mtime_ns) for row in store.iter_rows(type_name)}


def animestudio_sprite_image_store_path(output_root: Path, source: str, filter_data: Path | None = None) -> Path:
    """A Sprite call's ``--sprite_images`` store, or with no ``filter_data`` the layer's merged one.

    They live outside the stage folders, which publication reads as staged
    document stores and type folders.
    """
    folder = animestudio_work_dir(output_root) / "sprite_images"
    if filter_data is None:
        return folder / f"{source}.sqlite"
    return folder / source / f"{Path(filter_data).stem}.sqlite"


def collect_sprite_image_checks(
    output_root: Path, source: str, shards: list[dict[str, Any]], results: dict[int, CommandResult],
) -> dict[str, Any]:
    """Merge completed Sprite calls' image stores into the layer's, with their checks summed.

    Each ``--sprite_images`` store carries AnimeStudio's check of every crop
    document against its own image (meta ``spriteCheck``). A completed call
    without a store, or any mismatch, makes ``ok`` false; the first mismatches
    are kept for the report.
    """
    merged = animestudio_sprite_image_store_path(output_root, source)
    check: dict[str, Any] = {"store": str(merged), "checked": 0, "matched": 0, "mismatched": 0, "missingStores": [], "mismatches": []}
    with UnityObjectStoreWriter(merged, schema=SPRITE_IMAGE_STORE_SCHEMA) as writer:
        for shard in shards:
            result = results.get(int(shard["index"]))
            if result is None or result.returncode != 0:
                continue
            call_store = animestudio_sprite_image_store_path(output_root, source, Path(shard["filter_data"]))
            if not call_store.is_file():
                check["missingStores"].append(str(call_store))
                continue
            with UnityObjectStore(call_store, schema=SPRITE_IMAGE_STORE_SCHEMA) as staged:
                report = json.loads(staged.meta(SPRITE_IMAGE_CHECK_META_KEY) or "{}")
            for key in ("checked", "matched", "mismatched"):
                check[key] += int(report.get(key) or 0)
            check["mismatches"].extend(list(report.get("mismatches") or [])[: max(0, 50 - len(check["mismatches"]))])
            writer.merge_staged(SPRITE_TYPE, [call_store], remove_missing=False)
            call_store.unlink()
    check["ok"] = not check["missingStores"] and check["mismatched"] == 0 and check["checked"] == check["matched"]
    return check


def publish_sprite_images(output_root: Path, required_layers: tuple[str, ...], published_types: set[str], requested: bool) -> dict[str, Any] | None:
    """Replace ``game/Sprite.sqlite`` after a Sprite publish: the checked images, or nothing.

    A run that published Sprite crops with ``--sprite-images`` publishes every
    layer's image store (later layer wins, as for the crops); any other Sprite
    publish removes the file, so an image never outlives the crop it was
    checked against.
    """
    if SPRITE_TYPE not in published_types:
        return None
    target = ExportLayout(output_root).game / SPRITE_IMAGE_STORE_FILE
    layer_stores = [animestudio_sprite_image_store_path(output_root, layer) for layer in required_layers]
    if target.exists():
        target.unlink()
    if not requested:
        return {"published": False}
    missing = [str(path) for path in layer_stores if not path.is_file()]
    if missing:
        raise UnityStoreError(f"--sprite-images: no checked Sprite image store for {missing}")
    with UnityObjectStoreWriter(target, schema=SPRITE_IMAGE_STORE_SCHEMA) as writer:
        synced = writer.merge_staged(SPRITE_TYPE, layer_stores)
    for path in layer_stores:
        path.unlink()
    log(f"  published game/{SPRITE_IMAGE_STORE_FILE}: {synced['written']} AnimeStudio Sprite image(s)")
    return {"published": True, **synced}


def staged_document_stores(stage_dir: Path) -> dict[Path, dict[str, int]]:
    """Every completed staged document store in a stage folder with its row count per type.

    AnimeStudio renames ``<store>.partial`` to the store only when the export
    finishes, so an interrupted call leaves nothing here. A store that is not
    of the object-store schema raises (UnityStoreError).
    """
    if not stage_dir.is_dir():
        return {}
    stores: dict[Path, dict[str, int]] = {}
    for path in sorted(stage_dir.glob(f"*{ANIMESTUDIO_DOCUMENT_STORE_SUFFIX}")):
        if not path.is_file():
            continue
        store = UnityObjectStore(path)
        try:
            stores[path] = store.counts()
        finally:
            store.close()
    return stores


def remove_staged_document_stores(stage_dir: Path, type_name: str) -> list[Path]:
    """Delete the staged stores that belong to ``type_name``: its own, and any merged store holding its rows."""
    removed: list[Path] = []
    if not stage_dir.is_dir():
        return removed
    for path in sorted(stage_dir.glob(f"*{ANIMESTUDIO_DOCUMENT_STORE_SUFFIX}*")):
        if not path.is_file():
            continue
        stem = path.name.split(ANIMESTUDIO_DOCUMENT_STORE_SUFFIX, 1)[0]
        owned = stem == type_name
        if not owned and path.name.endswith(ANIMESTUDIO_DOCUMENT_STORE_SUFFIX):
            try:
                store = UnityObjectStore(path)
                try:
                    owned = store.count(type_name) > 0
                finally:
                    store.close()
            except (UnityStoreError, sqlite3.Error):
                owned = True  # unreadable staging is stale by definition
        elif not owned:
            owned = True  # a leftover .partial of any call is stale before a rerun
        if owned:
            path.unlink()
            removed.append(path)
    return removed


def count_animestudio_stage_outputs(output_root: Path, source: str, stage: str) -> int:
    """Loose output files plus staged document rows of one stage."""
    stage_dir = animestudio_stage_dir(output_root, source, stage)
    if not stage_dir.exists():
        return 0
    loose = sum(
        1 for item in stage_dir.rglob("*")
        if item.is_file() and ANIMESTUDIO_DOCUMENT_STORE_SUFFIX not in item.name
    )
    rows = sum(sum(counts.values()) for counts in staged_document_stores(stage_dir).values())
    return loose + rows


def animestudio_object_index_dir(output_root: Path, source: str) -> Path:
    return ExportLayout(output_root).object_index_dir(source)


def animestudio_object_index_part_path(
    output_root: Path,
    source: str,
    command_name: str,
) -> Path:
    safe_name = animestudio_log_suffix(command_name)
    if safe_name != command_name:
        safe_name = f"{safe_name}_{stable_hash(command_name)[:12]}"
    return animestudio_work_dir(output_root) / "object_index_parts" / source / f"{safe_name}.jsonl"


def animestudio_managed_reference_diagnostics_dir(output_root: Path, source: str) -> Path:
    return ExportLayout(output_root).layer_meta(source) / "managed_reference_diagnostics"


def animestudio_managed_reference_diagnostics_part_path(
    output_root: Path,
    source: str,
    command_name: str,
) -> Path:
    safe_name = animestudio_log_suffix(command_name)
    if safe_name != command_name:
        safe_name = f"{safe_name}_{stable_hash(command_name)[:12]}"
    return animestudio_managed_reference_diagnostics_dir(output_root, source) / "parts" / f"{safe_name}.jsonl"


def animestudio_managed_reference_diagnostics_export_is_relevant(
    stage: str,
    export_type: str | None,
    type_specs: tuple[str, ...],
) -> bool:
    return (
        stage == "json_by_type"
        and str(export_type or "").lower() == "json"
        and any(animestudio_type_name(type_spec) == "MonoBehaviour" for type_spec in type_specs)
    )


def animestudio_object_index_export_is_relevant(
    stage: str,
    export_type: str | None,
    type_specs: tuple[str, ...],
) -> bool:
    return (
        stage == "json_by_type"
        and str(export_type or "").lower() == "json"
        and any(
            animestudio_type_name(type_spec) in ANIMESTUDIO_OBJECT_INDEX_TYPES
            for type_spec in type_specs
        )
    )


def animestudio_object_index_plan_is_relevant(
    stage_plans: dict[str, dict[str, Any]],
) -> bool:
    plan = stage_plans.get("json_by_type") or {}
    selected_items = set(plan.get("selected_items") or [])
    return any(
        item.get("item_name") in selected_items
        and item.get("type_spec") is not None
        and animestudio_type_name(item["type_spec"])
        in ANIMESTUDIO_OBJECT_INDEX_TYPES
        for item in plan.get("items") or []
        if isinstance(item, dict)
    )


def animestudio_object_index_is_enabled(
    requested: bool,
    extraction: ExtractionScope,
    skip_animestudio: bool,
) -> bool:
    return bool(requested and not skip_animestudio and extraction.exports_object_index_types)


def invalidate_animestudio_object_index_commit_marker(
    output_root: Path,
    source: str,
) -> None:
    output_dir = animestudio_object_index_dir(output_root, source)
    for stale_commit_marker in (
        output_dir / "summary.json",
        output_dir / "summary.json.tmp",
    ):
        if stale_commit_marker.exists():
            stale_commit_marker.unlink()


def animestudio_work_dir(output_root: Path) -> Path:
    return ExportLayout(output_root).work_dir / "animestudio"


LAYOUT_V1_FOLDERS: tuple[str, ...] = ("structured", "recovered", "unresolved")
UNITY_STAGING_STAGES: tuple[str, ...] = ("convert_by_type", "json_by_type")


def _replace_tree(source: Path, target: Path, graveyard: Path) -> None:
    """Move source to target, first moving any previous target into graveyard."""
    if target.exists():
        graveyard.mkdir(parents=True, exist_ok=True)
        os.replace(target, graveyard / f"{target.name}-{time.time_ns()}")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(source, target)
    except OSError:
        shutil.move(str(source), str(target))


def publish_structured_dump(output_root: Path, layer: str) -> dict[str, Any]:
    """Publish the effective structured dump, dropping the VFS `Data/` prefix.

    Decoded blocks go to game/; undecoded ones (Streaming, IV, ExtendData, ...)
    go byte-for-byte to raw/. A folder with a place in neither stops the publish.
    """
    layout = ExportLayout(output_root)
    staging = structured_output_dir(output_root, layer)
    staged_game_files = staging / "packed_game_files.sqlite"
    # Inside the export root: same volume as game/, so every move is a rename.
    graveyard = layout.root / ".publish-replaced"
    published: list[str] = []
    published_raw: list[str] = []
    for entry in sorted(staging.iterdir()) if staging.is_dir() else []:
        if entry == staged_game_files and entry.is_file():
            continue
        if entry.name == "Data" and entry.is_dir():
            for data_entry in sorted(entry.iterdir()):
                logical = f"Data/{data_entry.name}/x"
                try:
                    target = layout.game_file(logical).parent
                except ExportLayoutError:
                    try:
                        target = layout.raw_file(logical).parent
                    except ExportLayoutError:
                        raise SystemExit(
                            f"structured dump produced {data_entry}, which has no place in game/ or raw/"
                        ) from None
                    _replace_tree(data_entry, target, graveyard)
                    published_raw.append(target.name)
                    continue
                _replace_tree(data_entry, target, graveyard)
                published.append(target.name)
        elif entry.name in ("Table", "Lua") and entry.is_dir():
            _replace_tree(entry, layout.game / entry.name, graveyard)
            published.append(entry.name)
        else:
            raise SystemExit(f"structured dump produced {entry}, which has no place in game/")
    packed = pack_published_game_dirs(
        layout, published, skip={"Json/LipSync"} if staged_game_files.is_file() else set()
    )
    if staged_game_files.is_file():
        loose_lipsync = layout.game / "Json" / "LipSync"
        if loose_lipsync.exists():
            raise RuntimeError(f"direct LipSync store conflicts with loose output: {loose_lipsync}")
        with GameFileStoreWriter(layout.game_file_store_path) as writer:
            packed["Json/LipSync"] = writer.merge_staged("Json/LipSync", [staged_game_files])
        staged_game_files.unlink()
    if graveyard.exists():
        shutil.rmtree(graveyard)
    log(
        f"  published structured dump from {layer}: {', '.join(published) or 'nothing'}"
        + (f"; undecoded into raw/: {', '.join(published_raw)}" if published_raw else "")
    )
    return {"layer": layer, "folders": published, "rawFolders": published_raw, "packed": packed}


def pack_published_game_dirs(
    layout: ExportLayout, published: list[str], *, skip: set[str] | None = None
) -> dict[str, dict[str, int]]:
    """Move each PACKED_GAME_DIRS folder of a just-published game/ tree into GameFiles.sqlite.

    Publishing replaced the whole top-level folder, so a packed folder's rows
    are synced to exactly what this dump wrote (an absent folder empties its
    rows) and its loose files are then removed. An unreadable file fails the
    publish (strict sync) with the root still marked as being written.
    """
    counts: dict[str, dict[str, int]] = {}
    folders = [
        folder for folder in PACKED_GAME_DIRS
        if folder.split("/", 1)[0] in published and folder not in (skip or set())
    ]
    if not folders:
        return counts
    with GameFileStoreWriter(layout.game_file_store_path) as writer:
        for folder in folders:
            base = layout.game.joinpath(*folder.split("/"))
            files: dict[str, Path] = {}
            if base.is_dir():
                for dirpath, _dirnames, filenames in os.walk(base):
                    for filename in filenames:
                        path = Path(dirpath) / filename
                        files[path.relative_to(base).as_posix()] = path
            counts[folder] = writer.sync_folder(folder, files, remove_missing=True)
            if base.is_dir():
                shutil.rmtree(base)
            log(f"  packed game/{folder} into {layout.game_file_store_path.name}: {counts[folder]}")
    return counts


def _link_or_copy(source: Path, target: Path) -> None:
    # Staging files are immutable once written: AnimeStudio deletes and
    # recreates a file to change it, which gives it a new inode, and the size
    # plus mtime check below then relinks. Never rewrite a staging file in
    # place, or its published hardlink would change without a publish.
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def publish_unity_outputs(
    output_root: Path,
    required_layers: tuple[str, ...],
    *,
    completed_types: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Publish every layer's AnimeStudio staging: documents into the store, media as hardlinks.

    Staging already holds only effective objects (--skip_sources_file), so
    the publish is a plain union; on a same-name tie the later layer wins,
    which is the same asset from the newer bundle. JSON and Convert documents
    arrive as staged document stores (AnimeStudio ``--document_store``), which
    are merged into ``game/Unity.sqlite`` with SQL (``merge_staged``: only rows
    whose SHA256 changed are written). JSON call stores are removed after
    publication; Convert stores remain for cache reuse. Legacy loose object
    documents (``is_store_file``: .json, .anim, and Animator .fbx, which the
    Convert stage packs into its type store) are synced by (size, mtime);
    converted media is mirrored into
    ``game/Unity/<Type>`` as hardlinks. A type is synced only when every
    installed layer ran the stage that exports it (its staging stage folder
    exists; a layer may legitimately hold no objects of the type), so a lost
    or partial staging cache never deletes published data. With
    ``completed_types`` (the exporter passes it), every installed layer must
    also have finished that type's item in this run; a run that covered only
    some layers or types leaves the rest as published.
    """
    layout = ExportLayout(output_root)
    # Each type's staged sources in overlay order (layer, then stage): the
    # loose files of a type folder, or a staged document store.
    desired: dict[str, list[tuple[str, Any]]] = {}
    stage_of_type: dict[str, str] = {}
    staged_layers: dict[str, set[str]] = {}
    staged_store_types: dict[Path, set[str]] = {}
    for layer in INSTALLED_LAYERS:
        for stage in UNITY_STAGING_STAGES:
            stage_dir = animestudio_stage_dir(output_root, layer, stage)
            if not stage_dir.is_dir():
                continue
            staged_layers.setdefault(stage, set()).add(layer)
            for type_dir in os.scandir(stage_dir):
                if not type_dir.is_dir():
                    continue
                stage_of_type[type_dir.name] = stage
                files = {entry.name: entry for entry in os.scandir(type_dir.path) if entry.is_file()}
                desired.setdefault(type_dir.name, []).append(("files", files))
            for store_path, type_counts in staged_document_stores(stage_dir).items():
                staged_store_types[store_path] = set(type_counts)
                for type_name in type_counts:
                    stage_of_type[type_name] = stage
                    type_sources = desired.setdefault(type_name, [])
                    if any(kind == "store" and value.parent == stage_dir for kind, value in type_sources):
                        raise UnityStoreError(f"{type_name} is staged by more than one document store under {stage_dir}")
                    type_sources.append(("store", store_path))
    counts = {"linked": 0, "unchanged": 0, "removed": 0, "storeWritten": 0, "storeUnchanged": 0, "storeRemoved": 0}
    def missing_layers(type_name: str) -> list[str]:
        staged = staged_layers.get(stage_of_type[type_name], set())
        missing = set(required_layers) - staged
        if completed_types is not None:
            missing |= {layer for layer in required_layers if type_name not in completed_types.get(layer, set())}
        return sorted(missing)

    incomplete = sorted(type_name for type_name in stage_of_type if missing_layers(type_name))
    for type_name in incomplete:
        log(f"  game/Unity/{type_name} left as published: {stage_of_type[type_name]} not completed this run for {missing_layers(type_name)}")
        desired.pop(type_name, None)
    store_types: set[str] = set()
    if layout.unity_store_path.is_file():
        store = UnityObjectStore(layout.unity_store_path)
        try:
            store_types = set(store.types())
        finally:
            store.close()
    if completed_types is not None and required_layers:
        # A type every layer completed with no output has no staging folder;
        # sync it as empty so its previously published rows and media go too.
        everywhere = set.intersection(*(set(completed_types.get(layer, set())) for layer in required_layers))
        for type_name in sorted(everywhere - set(stage_of_type)):
            if layout.unity_type_dir(type_name).is_dir() or type_name in store_types:
                desired[type_name] = []
    loose_store_dir = animestudio_work_dir(output_root) / "publish_loose_documents"
    writer: UnityObjectStoreWriter | None = None
    try:
        for type_name, type_sources in sorted(desired.items()):
            documents: dict[str, Path] = {}
            media: dict[str, os.DirEntry] = {}
            for kind, value in type_sources:
                if kind != "files":
                    continue
                for name, entry in value.items():
                    if is_store_file(name):
                        documents[name] = Path(entry.path)
                    else:
                        media[name] = entry
            if any(kind == "store" for kind, _ in type_sources):
                # Merge in overlay order. A loose-document folder that shares
                # the type (a debug Convert TextAsset beside its JSON store)
                # is staged into a temporary store at its place in that order.
                ordered: list[Path] = []
                for index, (kind, value) in enumerate(type_sources):
                    if kind == "store":
                        ordered.append(value)
                        continue
                    loose = {name: Path(entry.path) for name, entry in value.items() if is_store_file(name)}
                    if not loose:
                        continue
                    temporary = ensure_dir(loose_store_dir) / f"{animestudio_log_suffix(type_name)}_{index}.sqlite"
                    if temporary.exists():
                        temporary.unlink()
                    with UnityObjectStoreWriter(temporary) as loose_writer:
                        loose_writer.sync_type(type_name, loose, remove_missing=False)
                    ordered.append(temporary)
                if writer is None:
                    writer = UnityObjectStoreWriter(layout.unity_store_path)
                started = time.time()
                synced = writer.merge_staged(type_name, ordered)
                log(
                    f"  merged {len(ordered)} staged store(s) into {layout.unity_store_path.name} for {type_name} "
                    f"in {time.time() - started:.1f}s: written={synced['written']} "
                    f"unchanged={synced['unchanged']} removed={synced['removed']}"
                )
                counts["storeWritten"] += synced["written"]
                counts["storeUnchanged"] += synced["unchanged"]
                counts["storeRemoved"] += synced["removed"]
            elif documents or type_name in store_types:
                if writer is None:
                    writer = UnityObjectStoreWriter(layout.unity_store_path)
                synced = writer.sync_type(type_name, documents, remove_missing=True)
                counts["storeWritten"] += synced["written"]
                counts["storeUnchanged"] += synced["unchanged"]
                counts["storeRemoved"] += synced["removed"]
            target_dir = layout.unity_type_dir(type_name)
            if not media and not target_dir.is_dir():
                continue
            ensure_dir(target_dir)
            # Every loose file here is media or stale: a store-suffix file is a
            # leftover layout-v2 document, which the store now owns.
            existing = {entry.name: entry for entry in os.scandir(target_dir) if entry.is_file()}
            for name, source_entry in media.items():
                current = existing.pop(name, None)
                if current is not None:
                    a, b = current.stat(), source_entry.stat()
                    if a.st_size == b.st_size and a.st_mtime_ns == b.st_mtime_ns:
                        counts["unchanged"] += 1
                        continue
                    os.unlink(current.path)
                _link_or_copy(Path(source_entry.path), target_dir / name)
                counts["linked"] += 1
            for stale in existing.values():
                os.unlink(stale.path)
                counts["removed"] += 1
            if not media and not any(os.scandir(target_dir)):
                os.rmdir(target_dir)
    finally:
        if writer is not None:
            writer.close()
        if loose_store_dir.exists():
            shutil.rmtree(loose_store_dir)
    # JSON call stores are disposable after publication. Convert type stores
    # remain as the per-asset reuse cache and are pruned/updated on later runs.
    published = set(desired)
    removed_stores = 0
    for store_path, type_names in staged_store_types.items():
        if store_path.parent.name == "convert_by_type":
            continue
        if type_names <= published:
            store_path.unlink()
            removed_stores += 1
    counts["stagedStoresRemoved"] = removed_stores
    log(
        f"  published game/Unity: {len(desired)} type(s), media linked={counts['linked']} "
        f"unchanged={counts['unchanged']} removed={counts['removed']}; "
        f"{layout.unity_store_path.name} written={counts['storeWritten']} "
        f"unchanged={counts['storeUnchanged']} removed={counts['storeRemoved']}; "
        f"staged stores removed={removed_stores}"
    )
    return {"types": sorted(desired), "skippedIncompleteTypes": incomplete, **counts}


EXTRACTION_PROVENANCE_SCHEMA = "endfield.export-provenance.v1"
#: The source-fingerprint fields that decide whether an output is current.
PROVENANCE_FINGERPRINT_FIELDS = ("files", "bytes", "latest_mtime_ns", "fingerprint")


def provenance_stamp(source_sizes: dict[str, Any], run_id: str | None) -> dict[str, Any]:
    return {
        "run": run_id,
        "sources": {
            source: {field: (info or {}).get(field) for field in PROVENANCE_FINGERPRINT_FIELDS}
            for source, info in sorted(source_sizes.items())
        },
    }


def record_extraction_provenance(
    output_root: Path,
    *,
    structured_blocks: tuple[str, ...],
    unity_types: tuple[str, ...],
    partial_unity_types: dict[str, str],
    asset_map_refreshed: bool,
    source_sizes: dict[str, Any],
    previous_summary: dict[str, Any],
    run_id: str,
    unity_auxiliary_inputs: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Record which installed build each output published by this run came from.

    A run exports only its scope and leaves every other output as published, so
    one whole-export fingerprint cannot say whether a given output is current.
    Each structured block, Unity class and the asset maps carry their own stamp.
    Outputs published before this file existed share the `default` stamp: the
    previous summary's structured fingerprint, which was their only authority.
    A class exported through a name filter is stamped `partial` with the reason,
    so a build that needs the whole class can refuse it.
    """
    path = ExportLayout(output_root).extraction_provenance_path
    try:
        provenance = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        provenance = {}
    if provenance.get("schema") != EXTRACTION_PROVENANCE_SCHEMA:
        previous_sizes = previous_summary.get("source_sizes") or {}
        provenance = {
            "schema": EXTRACTION_PROVENANCE_SCHEMA,
            "default": provenance_stamp(previous_sizes, previous_summary.get("report_run_id")) if previous_sizes else None,
            "structured": {},
            "unity": {},
            "meta": {},
        }
    stamp = provenance_stamp(source_sizes, run_id)
    structured = provenance.setdefault("structured", {})
    for block in structured_blocks:
        structured[block] = stamp
    # A block shares its game/ folder with the other spelling of itself: whole
    # Terrain includes the height grids, and a height-only dump replaces game/Terrain.
    if "terrain" in structured_blocks:
        structured["terrain-height"] = stamp
    elif "terrain-height" in structured_blocks:
        structured.pop("terrain", None)
    unity = provenance.setdefault("unity", {})
    for type_name in unity_types:
        unity[type_name] = (
            {**stamp, "partial": partial_unity_types[type_name]}
            if type_name in partial_unity_types else stamp
        )
        if unity_auxiliary_inputs is not None and type_name in unity_auxiliary_inputs:
            unity[type_name] = {**unity[type_name], "auxiliaryInputs": unity_auxiliary_inputs[type_name]}
    if asset_map_refreshed:
        provenance.setdefault("meta", {})["asset_map"] = stamp
    ensure_dir(path.parent)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return {
        "path": str(path),
        "structured": list(structured_blocks),
        "unity": list(unity_types),
        "partial": dict(partial_unity_types),
        "assetMap": asset_map_refreshed,
    }


def partial_unity_exports(args: argparse.Namespace, extraction: ExtractionScope) -> dict[str, str]:
    """The classes this run exported only in part, with the filter that narrowed them."""
    partial: dict[str, str] = {}
    if args.animestudio_story_monobehaviour_names and "MonoBehaviour" in extraction.json_types:
        partial["MonoBehaviour"] = "story MonoBehaviour name filter"
    if extraction.webui_textures_only:
        partial["Texture2D"] = "WebUI-referenced Texture2D names only"
    return partial


def effective_structured_layer(game_root: Path, sources: tuple[str, ...]) -> str:
    """The newest installed layer present: its dump, with fallback, is the effective view."""
    for layer in reversed(INSTALLED_LAYERS):
        if layer in sources and (game_root / layer / "VFS").is_dir():
            return layer
    raise SystemExit(f"no installed VFS layer under {game_root} among {list(sources)}")


def write_overlay_skip_lists(
    output_root: Path,
    sources: tuple[str, ...],
    signatures: dict[str, str],
) -> dict[str, Path]:
    """Write each layer's --skip_sources_file: its bundle slots the effective manifest dropped."""
    base, effective = INSTALLED_LAYERS[0], INSTALLED_LAYERS[-1]
    if base not in sources or effective not in sources:
        return {}
    layout = ExportLayout(output_root)
    catalog = load_overlay_catalog(layout.vfs_index_dir(base), layout.vfs_index_dir(effective))
    out: dict[str, Path] = {}
    for layer in (base, effective):
        slots = catalog.base if layer == base else catalog.effective
        skipped = sorted(slot for slot in slots if slot not in catalog.effective)
        rows = [{"Source": chunk, "Offset": offset} for chunk, offset in skipped]
        payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        identity = json.dumps(["effective-map-slots-v1", rows, sorted(catalog.effective)])
        signatures[layer] = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        path = ensure_dir(animestudio_work_dir(output_root) / "overlay") / f"skip_{layer}.json"
        path.write_text(payload, encoding="utf-8")
        out[layer] = path
        log(f"  overlay skip list {layer}: {len(rows)} superseded bundle slot(s) -> {path}")
    for block in catalog.block_evidence:
        log(
            f"  overlay {block['block']}: base v{block['baseVersion']} ({block['baseFileCount']} files) -> "
            f"effective v{block['effectiveVersion']} ({block['effectiveFileCount']} files)"
        )
    return out


def animestudio_export_manifest_path(output_root: Path, source: str, command_name: str) -> Path:
    safe_name = animestudio_log_suffix(command_name)
    if safe_name != command_name:
        safe_name = f"{safe_name}_{stable_hash(command_name)[:12]}"
    return ExportLayout(output_root).layer_meta(source) / "export_manifest" / f"{safe_name}.jsonl"


# Per-layer --skip_sources_file, set by main() once every layer's VFS catalogue
# is indexed. Maps stages never skip: the asset map describes the whole layer.
ANIMESTUDIO_SKIP_SOURCES_FILES: dict[str, Path] = {}


def asset_entry_slot(entry: dict[str, Any]) -> tuple[str, int]:
    source, offset = entry.get("Source"), entry.get("Offset")
    if not isinstance(source, str) or not source or type(offset) is not int or offset < 0:
        raise ValueError(
            "assetOverlay.source-identity: expected Source and nonnegative Offset; "
            f"actual={asset_entry_identity(entry)}"
        )
    return source, offset


def effective_asset_entries(
    output_root: Path, entries: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Physical map entries do not all belong to a selected logical VFS file."""
    slots = effective_chunk_slot_keys(output_root)
    if slots is None:
        return entries, 0
    selected = []
    for entry in entries:
        if chunk_slot_key(*asset_entry_slot(entry)) in slots:
            selected.append(entry)
    return selected, len(entries) - len(selected)


def complete_overlay_skip_list(output_root: Path, source: str) -> None:
    """Exclude physical map slots absent from both logical catalogues, too."""
    path = ANIMESTUDIO_SKIP_SOURCES_FILES.get(source)
    if path is None:
        return
    slots = effective_chunk_slot_keys(output_root)
    if slots is None:
        raise ValueError("assetOverlay: selected catalogue missing")
    map_path = animestudio_stage_dir(output_root, source, "maps") / f"endfield_{source.lower()}_assets.json"
    skipped = {(row["Source"], row["Offset"]) for row in json.loads(path.read_text(encoding="utf-8"))}
    for row in iter_asset_map_rows(map_path):
        slot = asset_entry_slot(row)
        if chunk_slot_key(*slot) not in slots:
            skipped.add(slot)
    path.write_text(json.dumps([dict(Source=chunk, Offset=offset) for chunk, offset in sorted(skipped)]), encoding="utf-8")
    _OVERLAY_SKIPPED_SLOTS.pop(path, None)
    log(f"  overlay export exclusions {source}: {len(skipped)} non-effective slot(s)")


def overlay_skipped_slots(source: str) -> frozenset[tuple[str, int]]:
    """This layer's skipped bundle slots (normalized chunk path, offset)."""
    path = ANIMESTUDIO_SKIP_SOURCES_FILES.get(source)
    if path is None or not path.is_file():
        return frozenset()
    cached = _OVERLAY_SKIPPED_SLOTS.get(path)
    if cached is None:
        rows = json.loads(path.read_text(encoding="utf-8"))
        cached = frozenset((normalize_chunk_path(row["Source"]), int(row["Offset"])) for row in rows)
        _OVERLAY_SKIPPED_SLOTS[path] = cached
    return cached


_OVERLAY_SKIPPED_SLOTS: dict[Path, frozenset[tuple[str, int]]] = {}


def without_overlay_skipped_entries(
    source: str, entries: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """Asset-map entries minus those in this layer's skipped bundle slots."""
    skipped = overlay_skipped_slots(source)
    if not skipped:
        return entries, 0
    kept = [
        entry for entry in entries
        if not (
            entry.get("Source") is not None
            and entry.get("Offset") is not None
            and (normalize_chunk_path(str(entry["Source"])), int(entry["Offset"])) in skipped
        )
    ]
    return kept, len(entries) - len(kept)


def count_files(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for item in path.rglob("*") if item.is_file())


def refresh_animestudio_plan_output_counts(
    output_root: Path,
    source: str,
    stage: str,
    plan: dict[str, Any],
) -> None:
    """Record every selected type's actual files after its stage has run.

    A stage can dispatch several type items in one merged process, and an
    asset-map/report-only path can populate one type's status before the other
    items are summarized.  Counting while each item is processed therefore
    loses siblings (the old ``item_file_counts`` map retained only whichever
    type happened to be written last).  The output directories are the final
    authority: enumerate each selected type once after all workers finish.

    Marker files are real emitted evidence, but they are kept separate so a
    marker-only directory is not mistaken for a successful decoded asset.
    """
    file_counts: dict[str, int] = {}
    marker_counts: dict[str, int] = {}
    stage_root = animestudio_stage_dir(output_root, source, stage)
    # JSON documents are rows of the staged document stores, not files.
    staged_stores = staged_document_stores(stage_root)
    for item in plan.get("items", []):
        type_spec = item.get("type_spec")
        if type_spec is None:
            continue
        type_name = animestudio_type_name(type_spec)
        if type_name in file_counts:
            continue
        type_dir = stage_root / type_name
        if not type_dir.is_dir():
            files: list[Path] = []
        else:
            # AnimeStudio writes one output file per type directory.  Use a
            # direct listing so unrelated nested diagnostic files cannot inflate
            # the emitted asset count.
            files = [path for path in type_dir.iterdir() if path.is_file()]
        files = [path for path in files if ANIMESTUDIO_DOCUMENT_STORE_SUFFIX not in path.name]
        stored = sum(counts.get(type_name, 0) for counts in staged_stores.values())
        file_counts[type_name] = len(files) + stored
        marker_counts[type_name] = sum(
            1 for path in files if animestudio_is_marker_output_path(path, type_name)
        )
        marker_suffixes = animestudio_convert_output_marker_suffixes(type_name)
        if stored and marker_suffixes:
            for store_path, counts in staged_stores.items():
                if not counts.get(type_name):
                    continue
                store = UnityObjectStore(store_path)
                try:
                    marker_counts[type_name] += sum(
                        1 for name in store.names(type_name) if name.lower().endswith(marker_suffixes)
                    )
                finally:
                    store.close()
    plan["item_file_counts"] = file_counts
    plan["item_marker_file_counts"] = marker_counts


def looks_like_dummy_dll_dir(path: Path) -> bool:
    return path.exists() and path.is_dir() and any(path.glob("*.dll"))


def normalize_dummy_dll_path(path: Path | str) -> Path:
    text = str(path).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1]
    return Path(text).expanduser()


def validate_dummy_dll_dir(
    path: Path | str, source: str, game_root: Path
) -> Path | None:
    candidate = normalize_dummy_dll_path(path)
    if not looks_like_dummy_dll_dir(candidate):
        log(
            "  warning: AnimeStudio DummyDll directory from "
            f"{source} was not found or contains no .dll files: {candidate}; "
            "continuing without that DummyDll path"
        )
        return None
    data_root = game_root.resolve()
    gameassembly = data_root.parent / "GameAssembly.dll"
    metadata = data_root / "il2cpp_data" / "Metadata" / "global-metadata.dat"
    if not gameassembly.is_file() or not metadata.is_file():
        log(
            f"  warning: cannot validate AnimeStudio DummyDll provenance from {source}; "
            "installed native inputs are missing; continuing without that DummyDll path"
        )
        return None
    status, detail = dummy_dll_status(candidate.resolve(), gameassembly, metadata)
    if status != "current":
        log(
            f"  warning: AnimeStudio DummyDll directory from {source} is {status} "
            f"({detail}); continuing without that DummyDll path"
        )
        return None
    return candidate.resolve()


def resolve_animestudio_dummy_dlls(explicit: Path | None, game_root: Path) -> tuple[Path | None, str | None]:
    if explicit is not None:
        resolved = validate_dummy_dll_dir(explicit, "--animestudio-dummy-dlls", game_root)
        return (resolved, "--animestudio-dummy-dlls") if resolved is not None else (None, None)

    env_value = os.environ.get(ANIMESTUDIO_DUMMY_DLL_ENV, "").strip()
    if env_value:
        resolved = validate_dummy_dll_dir(env_value, ANIMESTUDIO_DUMMY_DLL_ENV, game_root)
        if resolved is not None:
            return resolved, ANIMESTUDIO_DUMMY_DLL_ENV
    candidates = (
        (game_root / "DummyDll", "game root DummyDll"),
        (game_root.parent / "DummyDll", "game install DummyDll"),
        (ROOT / "tools" / "DummyDll", "tools/DummyDll"),
        (ROOT / "tools" / "dummy_dlls", "tools/dummy_dlls"),
    )

    seen: set[str] = set()
    for candidate, source in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if looks_like_dummy_dll_dir(candidate):
            resolved = validate_dummy_dll_dir(candidate, source, game_root)
            if resolved is not None:
                return resolved, source
    return None, None


def run_logged_command(
    name: str,
    argv: list[str],
    cwd: Path,
    reports_dir: Path,
    stream_output: bool = False,
) -> CommandResult:
    ensure_dir(reports_dir)
    stdout_log = reports_dir / f"{name}.stdout.log"
    stderr_log = reports_dir / f"{name}.stderr.log"
    log(f"starting {name}")
    log(f"  cwd: {cwd}")
    log(f"  stdout log: {stdout_log}")
    log(f"  stderr log: {stderr_log}")
    log(f"  command: {' '.join(argv)}")
    started = time.time()
    if stream_output:
        with stdout_log.open("w", encoding="utf-8", errors="replace") as stdout_handle, stderr_log.open(
            "w", encoding="utf-8", errors="replace"
        ) as stderr_handle:
            proc = subprocess.run(
                argv,
                cwd=str(cwd),
                stdout=stdout_handle,
                stderr=stderr_handle,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
    else:
        proc = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
        stdout_log.write_text(proc.stdout, encoding="utf-8")
        stderr_log.write_text(proc.stderr, encoding="utf-8")
    duration = time.time() - started
    log(
        f"finished {name} with returncode={proc.returncode} "
        f"in {duration:.3f}s"
    )
    return CommandResult(
        name=name,
        argv=argv,
        cwd=str(cwd),
        returncode=proc.returncode,
        duration_seconds=round(duration, 3),
        stdout_log=str(stdout_log),
        stderr_log=str(stderr_log),
    )


def animestudio_cli_usage_error(result: CommandResult) -> bool:
    try:
        stdout_text = Path(result.stdout_log).read_text(encoding="utf-8", errors="replace")
        stderr_text = Path(result.stderr_log).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return (
        "Invalid Regex." in stderr_text
        or "Required command was not provided." in stderr_text
        or (
            "Usage:" in stdout_text
            and "AnimeStudio.CLI <input_path> <output_path>" in stdout_text
            and "[UnityCN]" not in stdout_text
        )
    )


def mark_command_result_failed(result: CommandResult) -> CommandResult:
    return CommandResult(
        name=result.name,
        argv=result.argv,
        cwd=result.cwd,
        returncode=1,
        duration_seconds=result.duration_seconds,
        stdout_log=result.stdout_log,
        stderr_log=result.stderr_log,
        object_index_jsonl=result.object_index_jsonl,
    )


def normalize_animestudio_option_for_compare(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    return value


def detect_animestudio_stage_merge_feature(animestudio_exe: Path, mode: str) -> dict[str, Any]:
    flags = dict(ANIMESTUDIO_SECONDARY_EXPORT_FLAGS)
    feature: dict[str, Any] = {
        "contract": "secondary_export_v1",
        "requested_mode": mode,
        "effective_mode": "never",
        "primary_stage": ANIMESTUDIO_STAGE_MERGE_PRIMARY_STAGE,
        "secondary_stage": ANIMESTUDIO_STAGE_MERGE_SECONDARY_STAGE,
        "flags": flags,
        "supported": False,
        "probed": False,
        "probe_commands": [],
        "missing_flags": list(flags.values()),
        "reason": "stage merging is disabled",
    }
    if mode == "never":
        feature["reason"] = "stage merge mode is never"
        return feature
    if mode == "auto":
        feature["reason"] = "auto preserves split stages until the secondary-export CLI contract is enabled explicitly"
        return feature

    feature["probed"] = True
    help_text_parts: list[str] = []
    for probe_argv in ((str(animestudio_exe), "--help"), (str(animestudio_exe),)):
        started = time.time()
        probe_info: dict[str, Any] = {"argv": list(probe_argv)}
        try:
            proc = subprocess.run(
                list(probe_argv),
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
        except Exception as exc:  # pragma: no cover - defensive around local CLI launch failures
            probe_info["error"] = str(exc)
            probe_info["duration_seconds"] = round(time.time() - started, 3)
            feature["probe_commands"].append(probe_info)
            continue
        probe_info["returncode"] = proc.returncode
        probe_info["duration_seconds"] = round(time.time() - started, 3)
        feature["probe_commands"].append(probe_info)
        help_text_parts.extend([proc.stdout or "", proc.stderr or ""])
        combined = "\n".join(help_text_parts)
        if all(flag in combined for flag in flags.values()):
            break

    help_text = "\n".join(help_text_parts)
    missing_flags = [flag for flag in flags.values() if flag not in help_text]
    feature["missing_flags"] = missing_flags
    if missing_flags:
        feature["reason"] = "secondary-export CLI flags were not found in AnimeStudio help output"
        return feature
    feature["supported"] = True
    feature["effective_mode"] = "aggressive"
    feature["reason"] = "secondary-export CLI flags are available"
    return feature


def parse_structured_failures(stderr_text: str) -> list[dict[str, str]]:
    failures: list[dict[str, str]] = []
    for line in stderr_text.splitlines():
        match = FAILED_EXTRACT_RE.search(line)
        if not match:
            continue
        failures.append(
            {
                "file": match.group("file").strip(),
                "reason": match.group("reason").strip(),
            }
        )
    return failures


def parse_warning_failure_count(stdout_text: str) -> int:
    count = 0
    for line in stdout_text.splitlines():
        match = WARNING_FAIL_RE.search(line)
        if match:
            count += int(match.group("count"))
    return count


def read_animestudio_log_text(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if data.startswith((b"\xef\xbb\xbf",)):
        return data.decode("utf-8-sig", errors="replace")
    if b"\x00" in data[:128]:
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8", errors="replace")


def normalize_animestudio_log_line(line: str) -> str:
    return ANIMESTUDIO_ANSI_ESCAPE_RE.sub("", line).strip("\ufeff\x00")


def unescape_animestudio_log_value(value: str) -> str:
    result: list[str] = []
    escaped = False
    for char in value:
        if escaped:
            result.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        else:
            result.append(char)
    if escaped:
        result.append("\\")
    return "".join(result)


def parse_animestudio_log_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for match in ANIMESTUDIO_LOG_KEY_VALUE_RE.finditer(text):
        if match.group("quoted") is not None:
            value = unescape_animestudio_log_value(match.group("quoted"))
        else:
            value = match.group("bare") or ""
        fields[match.group("key")] = value
    return fields


def normalize_partial_mono_behaviour_reason(reason: str) -> str:
    return ANIMESTUDIO_PARTIAL_MONO_REASON_OFFSET_RE.sub(" at position <offset>.", reason.strip())


def increment_count(mapping: dict[str, int], key: str) -> None:
    mapping[key] = mapping.get(key, 0) + 1


def summarize_animestudio_log_issues(stdout_log: str | Path | None, stderr_log: str | Path | None) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "error_count": 0,
        "warning_count": 0,
        "exception_count": 0,
        "end_of_stream_count": 0,
        "export_error_count": 0,
        "story_like_export_error_count": 0,
        "metadata_only_json_count": 0,
        "partial_mono_behaviour_count": 0,
        "partial_mono_behaviour_by_decoder": {},
        "partial_mono_behaviour_by_exception": {},
        "partial_mono_behaviour_by_reason": {},
        "texture2d_no_output_count": 0,
        "texture2d_no_payload_count": 0,
        "texture2d_decode_failed_count": 0,
        "mesh_no_output_count": 0,
        "mesh_expected_no_output_count": 0,
        "mesh_suspicious_no_output_count": 0,
        "animator_no_output_count": 0,
        "animator_no_mesh_count": 0,
        "animator_suspicious_no_output_count": 0,
        "samples": [],
        "export_error_samples": [],
        "story_like_export_error_samples": [],
        "metadata_only_json_samples": [],
        "partial_mono_behaviour_samples": [],
        "texture2d_no_output_samples": [],
        "texture2d_no_output_records": [],
        "mesh_no_output_samples": [],
        "mesh_no_output_records": [],
        "animator_no_output_samples": [],
        "animator_no_output_records": [],
        "missing_logs": [],
    }

    def add_sample(key: str, item: dict[str, Any]) -> None:
        samples = summary.setdefault(key, [])
        if len(samples) < ANIMESTUDIO_LOG_SAMPLE_LIMIT:
            samples.append(item)

    for stream_name, raw_path in (("stdout", stdout_log), ("stderr", stderr_log)):
        if not raw_path:
            continue
        path = Path(raw_path)
        if not path.exists():
            summary["missing_logs"].append(str(path))
            continue

        pending_export_sample: dict[str, Any] | None = None
        try:
            for line_number, line in enumerate(read_animestudio_log_text(path).splitlines(), 1):
                text = normalize_animestudio_log_line(line)
                if pending_export_sample is not None and not pending_export_sample.get("reason"):
                    stripped = text.strip()
                    if stripped and not stripped.startswith("at "):
                        pending_export_sample["reason"] = stripped

                level_match = ANIMESTUDIO_LOG_LINE_RE.match(text)
                if level_match:
                    level = level_match.group("level").lower()
                    summary[f"{level}_count"] += 1
                    add_sample(
                        "samples",
                        {
                            "stream": stream_name,
                            "line": line_number,
                            "level": level,
                            "message": level_match.group("message").strip(),
                        },
                    )

                texture2d_no_output_match = ANIMESTUDIO_TEXTURE2D_NO_OUTPUT_RE.match(text)
                if texture2d_no_output_match:
                    fields = parse_animestudio_log_fields(texture2d_no_output_match.group("fields"))
                    reason = fields.get("reason", "")
                    summary["texture2d_no_output_count"] += 1
                    if reason in ANIMESTUDIO_TEXTURE2D_NO_PAYLOAD_REASONS:
                        summary["texture2d_no_payload_count"] += 1
                    elif reason == "decode_failed":
                        summary["texture2d_decode_failed_count"] += 1
                    sample = {
                        "stream": stream_name,
                        "line": line_number,
                        "reason": reason,
                    }
                    for field in (
                        "name",
                        "PathID",
                        "SourceFile",
                        "SourceOriginalPath",
                        "SourceOffset",
                        "Container",
                        "Width",
                        "Height",
                        "Format",
                        "ImageSize",
                        "StreamSize",
                        "StreamOffset",
                        "StreamPath",
                    ):
                        if field in fields:
                            sample[field] = fields[field]
                    summary["texture2d_no_output_records"].append(sample)
                    add_sample("texture2d_no_output_samples", sample)
                mesh_no_output_match = ANIMESTUDIO_MESH_NO_OUTPUT_RE.match(text)
                if mesh_no_output_match:
                    fields = parse_animestudio_log_fields(mesh_no_output_match.group("fields"))
                    reason = fields.get("reason", "")
                    summary["mesh_no_output_count"] += 1
                    if reason in ANIMESTUDIO_MESH_EXPECTED_NO_OUTPUT_REASONS:
                        summary["mesh_expected_no_output_count"] += 1
                    else:
                        summary["mesh_suspicious_no_output_count"] += 1
                    sample = {
                        "stream": stream_name,
                        "line": line_number,
                        "reason": reason,
                    }
                    for field in (
                        "name",
                        "PathID",
                        "SourceFile",
                        "SourceOriginalPath",
                        "SourceOffset",
                        "Container",
                        "VertexCount",
                        "VerticesLength",
                        "SubMeshCount",
                        "IndexCount",
                        "ByteSize",
                    ):
                        if field in fields:
                            sample[field] = fields[field]
                    summary["mesh_no_output_records"].append(sample)
                    add_sample("mesh_no_output_samples", sample)
                animator_no_output_match = ANIMESTUDIO_ANIMATOR_NO_OUTPUT_RE.match(text)
                if animator_no_output_match:
                    fields = parse_animestudio_log_fields(animator_no_output_match.group("fields"))
                    reason = fields.get("reason", "")
                    summary["animator_no_output_count"] += 1
                    if reason in ANIMESTUDIO_ANIMATOR_EXPECTED_NO_OUTPUT_REASONS:
                        summary["animator_no_mesh_count"] += 1
                    else:
                        summary["animator_suspicious_no_output_count"] += 1
                    sample = {
                        "stream": stream_name,
                        "line": line_number,
                        "reason": reason,
                    }
                    for field in (
                        "name",
                        "PathID",
                        "SourceFile",
                        "SourceOriginalPath",
                        "SourceOffset",
                        "Container",
                        "GameObjectName",
                        "GameObjectPathID",
                        "GameObjectPointerPathID",
                        "AvatarPathID",
                        "ControllerPathID",
                        "HasTransformHierarchy",
                        "MeshCount",
                        "MaterialCount",
                        "TextureCount",
                        "AnimationCount",
                        "ExportPath",
                    ):
                        if field in fields:
                            sample[field] = fields[field]
                    summary["animator_no_output_records"].append(sample)
                    add_sample("animator_no_output_samples", sample)

                if "Exception" in text:
                    summary["exception_count"] += 1
                if "Unable to read beyond the end of the stream" in text:
                    summary["end_of_stream_count"] += 1

                metadata_only_match = ANIMESTUDIO_METADATA_ONLY_JSON_RE.match(text)
                if metadata_only_match:
                    asset = metadata_only_match.group("asset").strip()
                    summary["metadata_only_json_count"] += 1
                    add_sample(
                        "metadata_only_json_samples",
                        {
                            "stream": stream_name,
                            "line": line_number,
                            "asset": asset,
                            "exception": metadata_only_match.group("exception").strip(),
                            "reason": metadata_only_match.group("reason").strip(),
                        },
                    )

                partial_mono_match = ANIMESTUDIO_PARTIAL_MONO_BEHAVIOUR_RE.match(text)
                if partial_mono_match:
                    asset = partial_mono_match.group("asset").strip()
                    decoder = partial_mono_match.group("decoder").strip()
                    exception = partial_mono_match.group("exception").strip()
                    reason = normalize_partial_mono_behaviour_reason(partial_mono_match.group("reason"))
                    summary["partial_mono_behaviour_count"] += 1
                    increment_count(summary["partial_mono_behaviour_by_decoder"], decoder)
                    increment_count(summary["partial_mono_behaviour_by_exception"], exception)
                    increment_count(summary["partial_mono_behaviour_by_reason"], reason)
                    add_sample(
                        "partial_mono_behaviour_samples",
                        {
                            "stream": stream_name,
                            "line": line_number,
                            "asset": asset,
                            "decoder": decoder,
                            "exception": exception,
                            "reason": reason,
                        },
                    )

                export_match = ANIMESTUDIO_EXPORT_ERROR_RE.match(text)
                if not export_match:
                    continue
                asset = export_match.group("asset").strip()
                summary["export_error_count"] += 1
                export_sample = {
                    "stream": stream_name,
                    "line": line_number,
                    "asset": asset,
                    "reason": "",
                }
                add_sample("export_error_samples", export_sample)
                pending_export_sample = export_sample
                if ANIMESTUDIO_STORY_HINT_RE.search(asset):
                    summary["story_like_export_error_count"] += 1
                    add_sample("story_like_export_error_samples", export_sample)
        except OSError as exc:
            add_sample(
                "samples",
                {
                    "stream": stream_name,
                    "line": None,
                    "level": "error",
                    "message": f"unable to read log {path}: {exc}",
                },
            )

    if not summary["missing_logs"]:
        summary.pop("missing_logs", None)
    if not summary["samples"]:
        summary.pop("samples", None)
    if not summary["export_error_samples"]:
        summary.pop("export_error_samples", None)
    if not summary["story_like_export_error_samples"]:
        summary.pop("story_like_export_error_samples", None)
    if not summary["metadata_only_json_samples"]:
        summary.pop("metadata_only_json_samples", None)
    if not summary["partial_mono_behaviour_samples"]:
        summary.pop("partial_mono_behaviour_samples", None)
    for key in (
        "partial_mono_behaviour_by_decoder",
        "partial_mono_behaviour_by_exception",
        "partial_mono_behaviour_by_reason",
    ):
        if not summary[key]:
            summary.pop(key, None)
    if not summary["texture2d_no_output_samples"]:
        summary.pop("texture2d_no_output_samples", None)
    if not summary["texture2d_no_output_records"]:
        summary.pop("texture2d_no_output_records", None)
    if not summary["mesh_no_output_samples"]:
        summary.pop("mesh_no_output_samples", None)
    if not summary["mesh_no_output_records"]:
        summary.pop("mesh_no_output_records", None)
    if not summary["animator_no_output_samples"]:
        summary.pop("animator_no_output_samples", None)
    if not summary["animator_no_output_records"]:
        summary.pop("animator_no_output_records", None)
    return summary


def merge_animestudio_log_issues(results: list[CommandResult]) -> dict[str, Any]:
    merged: dict[str, Any] = {
        "error_count": 0,
        "warning_count": 0,
        "exception_count": 0,
        "end_of_stream_count": 0,
        "export_error_count": 0,
        "story_like_export_error_count": 0,
        "metadata_only_json_count": 0,
        "partial_mono_behaviour_count": 0,
        "partial_mono_behaviour_by_decoder": {},
        "partial_mono_behaviour_by_exception": {},
        "partial_mono_behaviour_by_reason": {},
        "texture2d_no_output_count": 0,
        "texture2d_no_payload_count": 0,
        "texture2d_decode_failed_count": 0,
        "mesh_no_output_count": 0,
        "mesh_expected_no_output_count": 0,
        "mesh_suspicious_no_output_count": 0,
        "animator_no_output_count": 0,
        "animator_no_mesh_count": 0,
        "animator_suspicious_no_output_count": 0,
        "samples": [],
        "export_error_samples": [],
        "story_like_export_error_samples": [],
        "metadata_only_json_samples": [],
        "partial_mono_behaviour_samples": [],
        "texture2d_no_output_samples": [],
        "texture2d_no_output_records": [],
        "mesh_no_output_samples": [],
        "mesh_no_output_records": [],
        "animator_no_output_samples": [],
        "animator_no_output_records": [],
        "missing_logs": [],
    }
    sample_keys = (
        "samples",
        "export_error_samples",
        "story_like_export_error_samples",
        "metadata_only_json_samples",
        "partial_mono_behaviour_samples",
        "texture2d_no_output_samples",
        "mesh_no_output_samples",
        "animator_no_output_samples",
    )
    count_keys = (
        "error_count",
        "warning_count",
        "exception_count",
        "end_of_stream_count",
        "export_error_count",
        "story_like_export_error_count",
        "metadata_only_json_count",
        "partial_mono_behaviour_count",
        "texture2d_no_output_count",
        "texture2d_no_payload_count",
        "texture2d_decode_failed_count",
        "mesh_no_output_count",
        "mesh_expected_no_output_count",
        "mesh_suspicious_no_output_count",
        "animator_no_output_count",
        "animator_no_mesh_count",
        "animator_suspicious_no_output_count",
    )
    for result in results:
        issues = summarize_animestudio_log_issues(result.stdout_log, result.stderr_log)
        for key in count_keys:
            merged[key] += int(issues.get(key) or 0)
        for key in sample_keys:
            target = merged.setdefault(key, [])
            for sample in issues.get(key) or []:
                if len(target) >= ANIMESTUDIO_LOG_SAMPLE_LIMIT:
                    break
                enriched = dict(sample)
                enriched.setdefault("command", result.name)
                target.append(enriched)
        for key in (
            "partial_mono_behaviour_by_decoder",
            "partial_mono_behaviour_by_exception",
            "partial_mono_behaviour_by_reason",
        ):
            target = merged.setdefault(key, {})
            for item_key, count in (issues.get(key) or {}).items():
                target[item_key] = int(target.get(item_key) or 0) + int(count or 0)
        for key in ("texture2d_no_output_records", "mesh_no_output_records", "animator_no_output_records"):
            target = merged.setdefault(key, [])
            for sample in issues.get(key) or []:
                enriched = dict(sample)
                enriched.setdefault("command", result.name)
                target.append(enriched)
        merged["missing_logs"].extend(issues.get("missing_logs") or [])

    for key in sample_keys + (
        "texture2d_no_output_records",
        "mesh_no_output_records",
        "animator_no_output_records",
        "partial_mono_behaviour_by_decoder",
        "partial_mono_behaviour_by_exception",
        "partial_mono_behaviour_by_reason",
        "missing_logs",
    ):
        if not merged.get(key):
            merged.pop(key, None)
    return merged


def is_manifest_reference_missing(source: str, reason: str) -> bool:
    if source != "Persistent":
        return False
    return (
        "chunk file not found:" in reason
        or reason == "chunk missing"
        or reason == "chk file missing on disk (listed in .blc but not present)"
    )


def split_structured_failures(
    source: str,
    failures: list[dict[str, str]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    actual: list[dict[str, str]] = []
    manifest_only: list[dict[str, str]] = []
    for item in failures:
        if is_manifest_reference_missing(source, item["reason"]):
            manifest_only.append(item)
        else:
            actual.append(item)
    return actual, manifest_only


def counts_toward_source_fingerprint(relative: Path) -> bool:
    """Whether one file under an asset root enters its source fingerprint.

    VFS chunk files (``VFS/<hash>/<md5>.chk``) are left out. A chunk is named
    by the MD5 of its contents and its ``.blc`` catalog lists the names it
    selects, so the catalogs, which stay in the fingerprint, already decide
    every byte an export reads: a patch that changes a selected chunk rewrites
    its catalog. Counting the chunk files themselves made a launcher deleting
    an unreferenced leftover chunk look like a game update. A selected chunk
    missing on disk is not hidden by this: extraction and the VFS audit fail on
    it.

    Top-level ``pref_*.json`` files are the client's encrypted player
    preferences. The game rewrites them whenever it runs, and no export reads
    them, so launching the game must not look like a client update.
    """
    parts = relative.parts
    if len(parts) == 1 and parts[0].lower().startswith("pref_") and parts[0].lower().endswith(".json"):
        return False
    return not (len(parts) >= 2 and parts[0].lower() == "vfs" and parts[-1].lower().endswith(".chk"))


def collect_source_sizes(game_root: Path, sources: tuple[str, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for source in sources:
        base = game_root / source
        excluded_top_level = SOURCE_FINGERPRINT_EXCLUDED_TOP_LEVEL.get(
            source,
            frozenset(),
        )
        total = 0
        files = 0
        latest_mtime_ns = 0
        for path in base.rglob("*"):
            if path.is_file():
                try:
                    relative = path.relative_to(base)
                except ValueError:
                    continue
                if relative.parts and relative.parts[0] in excluded_top_level:
                    continue
                if not counts_toward_source_fingerprint(relative):
                    continue
                files += 1
                stat = path.stat()
                total += stat.st_size
                latest_mtime_ns = max(latest_mtime_ns, stat.st_mtime_ns)
        fingerprint_payload = {
            "root": str(base),
            "files": files,
            "bytes": total,
            "latest_mtime_ns": latest_mtime_ns,
        }
        result[source] = {
            "root": str(base),
            "files": files,
            "bytes": total,
            "gigabytes": round(total / (1024 ** 3), 3),
            "latest_mtime_ns": latest_mtime_ns,
            "fingerprint": stable_hash(fingerprint_payload),
        }
    return result


@dataclass
class AnimeStudioStageCommand:
    name: str
    cmd: list[str]
    work_dir: Path
    stale_paths: tuple[Path, ...]
    footprint: tuple[Path, ...]
    object_index_jsonl: Path | None
    managed_reference_diagnostics_jsonl: Path | None
    # A multi-type call writes its manifest here and the run splits it into
    # one canonical per-type manifest per (type name, path) pair.
    export_manifest_part: Path | None = None
    export_manifest_split: tuple[tuple[str, Path], ...] = ()


def animestudio_type_export_manifest_path(output_root: Path, source: str, stage: str, type_name: str) -> Path:
    """The one manifest that lists a type's outputs, whichever call exported it."""
    return animestudio_export_manifest_path(
        output_root, source, f"{source}_animestudio_{stage}_{animestudio_log_suffix(type_name)}"
    )


def stale_animestudio_type_export_manifests(
    output_root: Path, source: str, stage: str, type_name: str, keep: Path
) -> list[Path]:
    """Manifests an earlier call left for this type under another name.

    A type's manifest is the unsharded per-type file or one shard set; a
    different shard count or a former merged/unsharded name stays behind
    otherwise and reads as current.
    """
    canonical = animestudio_type_export_manifest_path(output_root, source, stage, type_name)
    shard = re.fullmatch(r"(?P<stem>.+)_shard\d{2}_of_(?P<count>\d{2})", keep.stem)
    stale = []
    if canonical.parent.is_dir():
        pattern = re.compile(re.escape(canonical.stem) + r"_shard\d{2}_of_(\d{2})")
        for path in canonical.parent.glob(f"{canonical.stem}_shard*_of_*.jsonl"):
            match = pattern.fullmatch(path.stem)
            if match and (shard is None or match.group(1) != shard.group("count")):
                stale.append(path)
        if shard is not None and canonical.is_file():
            stale.append(canonical)
    return stale


def split_animestudio_export_manifest(part: Path, split: tuple[tuple[str, Path], ...], command_name: str) -> None:
    """Write each type's rows of a multi-type call's manifest to its own file.

    Each per-type file ends with a summary row restating the call's summary
    with that type's output and excluded counts, so a reader never sees
    another type's rows or a count that is not its own.
    """
    rows: dict[str, list[str]] = {type_name: [] for type_name, _ in split}
    summary: dict[str, Any] | None = None
    with part.open("r", encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("kind") == "summary":
                summary = row
                continue
            type_name = row.get("type")
            if type_name not in rows:
                raise RuntimeError(
                    f"{command_name}: export manifest row of type {type_name!r} is not one of "
                    f"the call's types ({', '.join(rows)})"
                )
            rows[type_name].append(line.rstrip("\r\n") + "\n")
    if summary is None:
        raise RuntimeError(f"{command_name}: export manifest {part} has no summary row")
    for type_name, path in split:
        ensure_dir(path.parent)
        kinds = [json.loads(line).get("kind") for line in rows[type_name]]
        type_summary = {
            **summary,
            "outputCount": kinds.count("output"),
            "excludedCount": kinds.count("excluded"),
            "splitFromCall": command_name,
        }
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as stream:
            stream.writelines(rows[type_name])
            stream.write(json.dumps(type_summary, ensure_ascii=False, separators=(",", ":")) + "\n")
        tmp.replace(path)
    part.unlink()


def build_animestudio_stage_command(
    source: str,
    input_root: Path,
    output_root: Path,
    reports_dir: Path,
    animestudio_exe: Path,
    animestudio_dummy_dlls: Path | None,
    mono_behaviour_type_tree_priority: str | None,
    stage: str,
    export_type: str | None = None,
    map_op: str | None = None,
    map_type: str | None = None,
    map_name: str | None = None,
    names: str | Path | None = None,
    containers: str | Path | None = None,
    filter_data: str | Path | None = None,
    document_store_shard: bool = False,
    types: tuple[str, ...] = (),
    command_name: str | None = None,
    secondary_export: AnimeStudioSecondaryExport | None = None,
    object_index_enabled: bool = False,
    managed_reference_diagnostics_enabled: bool = False,
    managed_reference_diagnostic_types: tuple[str, ...] = (),
    managed_reference_diagnostics_include_exact_matches: bool = False,
    sprite_images: Path | None = None,
) -> AnimeStudioStageCommand:
    """The argv of one AnimeStudio call plus what it deletes before running and what it leaves."""
    work_dir = ensure_dir(animestudio_work_dir(output_root))
    stage_out = ensure_dir(animestudio_stage_dir(output_root, source, stage))
    name = command_name or f"{source}_animestudio_{stage}"
    stale_paths: list[Path] = []
    is_asset_map_load = map_op is not None and "AssetMap" in str(map_op) and "Load" in str(map_op)
    use_map_op = map_op is not None and (not is_asset_map_load or animestudio_map_filter_is_safe(types))
    use_map_filter = use_map_op and is_asset_map_load
    if map_op is not None and is_asset_map_load and not use_map_op:
        # Classes that must resolve across bundles load each selected bundle
        # with its CAB dependencies instead, so e.g. an Animator FBX gets the
        # skinned meshes stored in other bundles.
        cab_map_stem = f"endfield_{source.lower()}_assets"
        if (ExportLayout(output_root).cab_map_dir / f"{cab_map_stem}.bin").is_file():
            map_op, map_type, map_name = "CABMap,Load", None, cab_map_stem
            use_map_op = True
    cmd = [
        str(animestudio_exe),
        str(input_root),
        str(stage_out),
        "--game",
        ANIMESTUDIO_GAME,
        "--logger_flags",
        *ANIMESTUDIO_LOGGER_FLAGS,
        "--group_assets",
        "ByType",
    ]
    if export_type is not None:
        cmd.extend(["--export_type", export_type])
    cmd.extend(["--cab_map_dir", str(ensure_dir(ExportLayout(output_root).cab_map_dir))])
    if use_map_op and "CABMap" in str(map_op) and "Load" in str(map_op):
        # Persistent prefabs can retain meshes in StreamingAssets. The primary
        # layer owns duplicate CABs; the other layer supplies absent references.
        fallback_source = "StreamingAssets" if source == "Persistent" else "Persistent"
        fallback_map = ExportLayout(output_root).cab_map_dir / f"endfield_{fallback_source.lower()}_assets.bin"
        if fallback_map.is_file():
            cmd.extend(["--fallback_cab_map", str(fallback_map)])
    export_manifest: Path | None = None
    export_manifest_part: Path | None = None
    export_manifest_split: tuple[tuple[str, Path], ...] = ()
    if stage != "maps":
        type_names = ordered_unique(tuple(animestudio_type_name(spec) for spec in types))
        if document_store_shard or not type_names:
            export_manifest = animestudio_export_manifest_path(output_root, source, name)
        elif len(type_names) == 1:
            export_manifest = animestudio_type_export_manifest_path(output_root, source, stage, type_names[0])
        else:
            export_manifest_split = tuple(
                (type_name, animestudio_type_export_manifest_path(output_root, source, stage, type_name))
                for type_name in type_names
            )
            export_manifest_part = (
                animestudio_work_dir(output_root) / "export_manifest_parts" / source
                / animestudio_export_manifest_path(output_root, source, name).name
            )
            ensure_dir(export_manifest_part.parent)
        published_manifests = [export_manifest] if export_manifest is not None else [
            path for _, path in export_manifest_split
        ]
        stale_paths.extend(published_manifests)
        if export_manifest_part is not None:
            stale_paths.append(export_manifest_part)
        for type_name in type_names:
            for path in published_manifests:
                stale_paths.extend(
                    stale_animestudio_type_export_manifests(output_root, source, stage, type_name, path)
                )
        cmd.extend(["--export_manifest_jsonl", str(export_manifest_part or export_manifest)])
        skip_sources_file = ANIMESTUDIO_SKIP_SOURCES_FILES.get(source)
        if skip_sources_file is not None:
            cmd.extend(["--skip_sources_file", str(skip_sources_file)])
    if animestudio_dummy_dlls is not None:
        cmd.extend(["--dummy_dlls", str(animestudio_dummy_dlls)])
    expanded_types = animestudio_type_specs_for_export(stage, export_type, tuple(types))
    expanded_secondary_types: tuple[str, ...] = ()
    if secondary_export is not None:
        expanded_secondary_types = animestudio_type_specs_for_export(
            secondary_export.stage,
            secondary_export.export_type,
            tuple(secondary_export.types),
        )
    combined_type_specs = expanded_types + expanded_secondary_types
    object_index_jsonl: Path | None = None
    object_index_relevant = animestudio_object_index_export_is_relevant(
        stage,
        export_type,
        expanded_types,
    ) or (
        secondary_export is not None
        and animestudio_object_index_export_is_relevant(
            secondary_export.stage,
            secondary_export.export_type,
            expanded_secondary_types,
        )
    )
    if object_index_enabled and object_index_relevant:
        object_index_jsonl = animestudio_object_index_part_path(output_root, source, name)
        ensure_dir(object_index_jsonl.parent)
        stale_paths.extend((object_index_jsonl, object_index_jsonl.with_name(object_index_jsonl.name + ".tmp")))
        cmd.extend(["--object_index_jsonl", str(object_index_jsonl)])
    managed_reference_diagnostics_jsonl: Path | None = None
    managed_reference_diagnostics_relevant = animestudio_managed_reference_diagnostics_export_is_relevant(
        stage,
        export_type,
        expanded_types,
    ) or (
        secondary_export is not None
        and animestudio_managed_reference_diagnostics_export_is_relevant(
            secondary_export.stage,
            secondary_export.export_type,
            expanded_secondary_types,
        )
    )
    if managed_reference_diagnostics_enabled and managed_reference_diagnostics_relevant:
        managed_reference_diagnostics_jsonl = animestudio_managed_reference_diagnostics_part_path(
            output_root,
            source,
            name,
        )
        ensure_dir(managed_reference_diagnostics_jsonl.parent)
        stale_paths.extend((
            managed_reference_diagnostics_jsonl,
            managed_reference_diagnostics_jsonl.with_name(managed_reference_diagnostics_jsonl.name + ".tmp"),
        ))
        cmd.extend(["--managed_reference_diagnostics_jsonl", str(managed_reference_diagnostics_jsonl)])
        if managed_reference_diagnostic_types:
            cmd.append("--managed_reference_diagnostic_types")
            cmd.extend(managed_reference_diagnostic_types)
        if managed_reference_diagnostics_include_exact_matches:
            cmd.append("--managed_reference_diagnostics_include_exact_matches")
    if mono_behaviour_type_tree_priority and any(
        animestudio_type_name(type_spec) == "MonoBehaviour" for type_spec in combined_type_specs
    ):
        cmd.extend(["--mono_behaviour_type_tree_priority", mono_behaviour_type_tree_priority])
    if use_map_op:
        cmd.extend(["--map_op", map_op])
    if use_map_op and map_type is not None:
        cmd.extend(["--map_type", map_type])
    if use_map_op and map_name is not None:
        cmd.extend(["--map_name", map_name])
    if names is not None:
        cmd.extend(["--names", str(names)])
    if containers is not None:
        cmd.extend(["--containers", str(containers)])
    if filter_data is not None:
        cmd.extend(["--filter_data", str(filter_data)])
    if expanded_types:
        cmd.append("--types")
        cmd.extend(expanded_types)
    # A model export decodes every material texture again for each Animator and
    # writes it beside the FBX under its bare name, where the next Animator
    # overwrites it; the Texture2D export already publishes those images.
    # Skipping them keeps the FBX geometry, skins and materials unchanged.
    exported_models = {
        spec.split(":", 1)[0] for spec in expanded_types or () if not spec.endswith(":Parse")
    }
    if export_type == "Convert" and {"Animator", "GameObject"} & exported_models:
        cmd.append("--no_model_textures")
        dependency_files = files_for_source(input_root, source)
        if dependency_files:
            cmd.extend(["--dependency_files", *(str(path) for path in dependency_files)])
    # Every document destined for Unity.sqlite goes into a staged store; media
    # remains loose so its file-based conversion cache and browser paths work.
    document_store: Path | None = None
    if stage in ("json_by_type", "convert_by_type") and export_type in ("JSON", "Convert"):
        document_store = animestudio_document_store_path(
            output_root, source, tuple(types), stage=stage,
            filter_data=Path(filter_data) if document_store_shard and filter_data is not None else None,
        )
    elif (
        secondary_export is not None
        and secondary_export.stage == ANIMESTUDIO_DOCUMENT_STORE_STAGE
        and secondary_export.export_type == "JSON"
    ):
        document_store = animestudio_document_store_path(output_root, source, tuple(secondary_export.types))
    if document_store is not None:
        ensure_dir(document_store.parent)
        stale_paths.extend((document_store, document_store.with_name(document_store.name + ".partial")))
        cmd.extend(["--document_store", str(document_store)])
    if sprite_images is not None:
        ensure_dir(sprite_images.parent)
        stale_paths.extend((sprite_images, sprite_images.with_name(sprite_images.name + ".partial")))
        cmd.extend(["--sprite_images", str(sprite_images)])
    if secondary_export is not None:
        ensure_dir(secondary_export.output_path)
        cmd.extend([ANIMESTUDIO_SECONDARY_EXPORT_FLAGS["output"], str(secondary_export.output_path)])
        cmd.extend([ANIMESTUDIO_SECONDARY_EXPORT_FLAGS["export_type"], secondary_export.export_type])
        if expanded_secondary_types:
            cmd.append(ANIMESTUDIO_SECONDARY_EXPORT_FLAGS["types"])
            cmd.extend(expanded_secondary_types)
    # What this call leaves behind: the ledger reuses a call only while all of
    # it is exactly as the call left it.
    footprint: list[Path] = []
    if stage == "maps":
        footprint.append(stage_out)
        footprint.extend(sorted(ExportLayout(output_root).cab_map_dir.glob(f"endfield_{source.lower()}_assets.*")))
    else:
        footprint.extend(stage_out / animestudio_type_name(spec) for spec in expanded_types)
        if export_manifest is not None:
            footprint.append(export_manifest)
        footprint.extend(path for _, path in export_manifest_split)
        if secondary_export is not None:
            footprint.extend(
                secondary_export.output_path / animestudio_type_name(spec) for spec in expanded_secondary_types
            )
    footprint.extend(
        path for path in (object_index_jsonl, managed_reference_diagnostics_jsonl, document_store, sprite_images)
        if path is not None
    )
    return AnimeStudioStageCommand(
        name=name,
        cmd=cmd,
        work_dir=work_dir,
        stale_paths=tuple(stale_paths),
        footprint=tuple(footprint),
        object_index_jsonl=object_index_jsonl,
        managed_reference_diagnostics_jsonl=managed_reference_diagnostics_jsonl,
        export_manifest_part=export_manifest_part,
        export_manifest_split=export_manifest_split,
    )


def animestudio_stage_ledger_inputs(command: AnimeStudioStageCommand, input_root: Path, output_root: Path,
                                    stage: str) -> list[Path]:
    """Files a call reads besides the game layers: the argv's paths plus, for exports, every published map."""
    layout = ExportLayout(output_root)
    game_root = input_root.parent.resolve()
    excluded = {Path(token) for token in command.cmd[:3]} | set(command.footprint) | set(command.stale_paths)
    paths: list[Path] = []
    for token in command.cmd[3:]:
        if not (len(token) > 2 and token[1] == ":") or token.startswith("--"):
            continue
        path = Path(token)
        if path in excluded or not path.exists():
            continue
        try:
            path.resolve().relative_to(game_root)
            continue  # installed layers are bound by the source fingerprint
        except ValueError:
            pass
        if path.is_dir() and (stage == "maps" or path == layout.cab_map_dir):
            continue  # an output folder, or the CAB maps added below
        paths.append(path)
    if stage != "maps":
        for layer in INSTALLED_LAYERS:
            paths.append(layout.asset_map_dir(layer))
        paths.append(layout.cab_map_dir)
    return paths


def run_animestudio_stage(
    *args: Any,
    ledger: StageLedger | None = None,
    ledger_key: str | None = None,
    **kwargs: Any,
) -> CommandResult:
    command = build_animestudio_stage_command(*args, **kwargs)
    name, cmd, work_dir = command.name, command.cmd, command.work_dir
    bound = inspect.signature(build_animestudio_stage_command).bind(*args, **kwargs).arguments
    reports_dir: Path = bound["reports_dir"]
    for stale_path in command.stale_paths:
        if stale_path.exists():
            stale_path.unlink()
    if ledger is not None and ledger_key is not None:
        ledger.forget(ledger_key)
    object_index_jsonl = command.object_index_jsonl
    managed_reference_diagnostics_jsonl = command.managed_reference_diagnostics_jsonl
    result = run_logged_command(name, cmd, work_dir, reports_dir, stream_output=True)
    result.object_index_jsonl = str(object_index_jsonl) if object_index_jsonl is not None else None
    result.managed_reference_diagnostics_jsonl = (
        str(managed_reference_diagnostics_jsonl)
        if managed_reference_diagnostics_jsonl is not None
        else None
    )
    if result.returncode == 0 and animestudio_cli_usage_error(result):
        log(f"  animestudio command {name} printed CLI usage/validation output; treating as failed")
        result = mark_command_result_failed(result)
    if result.returncode == 0 and command.export_manifest_part is not None:
        split_animestudio_export_manifest(command.export_manifest_part, command.export_manifest_split, name)
    if result.returncode != 0 and object_index_jsonl is not None:
        for failed_path in (object_index_jsonl, object_index_jsonl.with_name(object_index_jsonl.name + ".tmp")):
            if failed_path.exists():
                failed_path.unlink()
    if result.returncode != 0 and managed_reference_diagnostics_jsonl is not None:
        for failed_path in (
            managed_reference_diagnostics_jsonl,
            managed_reference_diagnostics_jsonl.with_name(managed_reference_diagnostics_jsonl.name + ".tmp"),
        ):
            if failed_path.exists():
                failed_path.unlink()
    if result.returncode == 0 and ledger is not None and ledger_key is not None:
        ledger.record(
            ledger_key,
            name=name,
            footprint_paths=list(command.footprint),
            stdout_log=Path(result.stdout_log),
            stderr_log=Path(result.stderr_log),
            duration_seconds=result.duration_seconds,
        )
    return result


def run_animestudio_call_tasks(
    tasks: list[dict[str, Any]],
    jobs: int,
    call_pool: AnimeStudioCallPool | None = None,
) -> None:
    if not tasks:
        return
    worker_count = call_pool.max_workers if call_pool is not None else max(1, jobs)
    log(
        f"  animestudio call pool: queueing {len(tasks)} task(s) "
        f"with workers={worker_count}"
    )

    def drain(pool: AnimeStudioCallPool) -> None:
        future_to_task = {
            pool.submit_stage(**task["kwargs"]): task
            for task in tasks
        }
        # A call that raises is reported after every other call has finished,
        # so the stage can still record the shards that did complete.
        first_error: BaseException | None = None
        for future in as_completed(future_to_task):
            task = future_to_task[future]
            try:
                result = future.result()
            except Exception as error:  # noqa: BLE001 - re-raised below
                if first_error is None:
                    first_error = error
                continue
            task["result"] = result
            kind = task.get("kind")
            if kind == "asset_shard":
                asset_work = task["asset_work"]
                shard = task["shard"]
                shard_index = int(shard["index"])
                asset_work.setdefault("result_by_shard", {})[shard_index] = result
                log(
                    f"  animestudio asset shard {task['stage']}:{task['item_name']} "
                    f"{shard_index}/{int(shard['count'])} for {task['source']}: "
                    f"returncode={result.returncode}"
                )
            elif kind == "merged_types":
                log(
                    f"  animestudio merged type task {task['stage']} "
                    f"({', '.join(task.get('item_names', []))}) for {task['source']}: "
                    f"returncode={result.returncode}"
                )
            elif kind == "type":
                log(
                    f"  animestudio type {task['stage']}:{task['item_name']} for {task['source']}: "
                    f"returncode={result.returncode}"
                )
            else:
                log(
                    f"  animestudio task {task.get('stage')} for {task.get('source')}: "
                    f"returncode={result.returncode}"
                )
        if first_error is not None:
            raise first_error

    if call_pool is not None:
        drain(call_pool)
    else:
        with AnimeStudioCallPool(worker_count) as local_pool:
            drain(local_pool)


def write_animestudio_parallel_log_index(
    source: str,
    stage: str,
    reports_dir: Path,
    results: list[CommandResult],
) -> tuple[str, str]:
    ensure_dir(reports_dir)
    stdout_log = reports_dir / f"{source}_animestudio_{stage}.stdout.log"
    stderr_log = reports_dir / f"{source}_animestudio_{stage}.stderr.log"

    lines = [
        f"Type-sliced AnimeStudio stage: {source} {stage}",
        f"processes: {len(results)}",
        "",
        "returncode\tstdout_log\tstderr_log\tcommand",
    ]
    for result in results:
        lines.append(
            f"{result.returncode}\t{result.stdout_log}\t{result.stderr_log}\t"
            f"{' '.join(result.argv)}"
        )
    stdout_log.write_text("\n".join(lines), encoding="utf-8")

    failed = [result for result in results if result.returncode != 0]
    err_lines = [
        f"Type-sliced AnimeStudio stage failures: {source} {stage}",
        f"failed_processes: {len(failed)}",
    ]
    for result in failed:
        err_lines.append(f"{result.name}\treturncode={result.returncode}\tstderr={result.stderr_log}")
    stderr_log.write_text("\n".join(err_lines), encoding="utf-8")
    return str(stdout_log), str(stderr_log)


def write_animestudio_asset_cache_log(
    source: str,
    stage: str,
    reports_dir: Path,
    asset_info: dict[str, Any],
) -> tuple[str, str]:
    ensure_dir(reports_dir)
    stdout_log = reports_dir / f"{source}_animestudio_{stage}.stdout.log"
    stderr_log = reports_dir / f"{source}_animestudio_{stage}.stderr.log"
    asset_infos = asset_info.get("asset_caches")
    if not isinstance(asset_infos, list):
        asset_infos = [asset_info]
    lines = [f"AnimeStudio asset cache satisfied stage: {source} {stage}"]
    for info in asset_infos:
        lines.extend(
            [
                "",
                f"type: {info.get('type')}",
                f"output_extension: {info.get('output_extension')}",
                f"matched_entries: {info.get('matched_entry_count')}",
                f"cached_entries: {info.get('cached_entry_count')}",
                f"pending_entries: {info.get('pending_entry_count')}",
                f"pruned_outputs: {info.get('pruned_output_count', 0)}",
                f"cache_path: {info.get('cache_path')}",
            ]
        )
    stdout_log.write_text("\n".join(lines), encoding="utf-8")
    stderr_log.write_text("", encoding="utf-8")
    return str(stdout_log), str(stderr_log)


def prepare_animestudio_asset_shards(
    source: str,
    output_root: Path,
    stage: str,
    plan: dict[str, Any],
    runnable_items: list[dict[str, Any]],
    jobs: int,
    asset_cache: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if stage != "convert_by_type" or len(runnable_items) != 1:
        return None

    item = runnable_items[0]
    type_spec = item.get("type_spec")
    type_name = animestudio_type_name(type_spec)
    options = plan["options"]
    if (
        not animestudio_asset_cache_supported(stage, options, type_name)
        or not options.get("asset_map_filter")
        or not animestudio_map_filter_is_safe((type_spec,))
    ):
        return None

    map_name = options.get("map_name")
    if not map_name:
        return None
    map_json = normalize_asset_map_path(map_name)
    if not map_json.exists():
        log(f"  animestudio asset shards {stage}:{type_name} for {source}: missing JSON map {map_json}; using normal path")
        return None

    started = time.time()
    map_entries_cache = plan.setdefault("_asset_map_entries_cache", {})
    map_entries_key = str(map_json)
    map_entries = map_entries_cache.get(map_entries_key)
    if map_entries is None:
        map_entries = load_animestudio_asset_map_entries(map_json)
        map_entries_cache[map_entries_key] = map_entries
    matched_entries = dedupe_asset_entries(
        filter_animestudio_asset_map_entries(
            map_path=map_json,
            type_name=type_name,
            names=options.get("names"),
            containers=options.get("containers"),
            entries=map_entries,
        )
    )
    matched_entries, unreferenced_count = effective_asset_entries(output_root, matched_entries)
    if unreferenced_count and not matched_entries:
        raise ValueError(
            f"assetOverlay.no-effective-assets: {source}/{type_name}; all {unreferenced_count} "
            "physical map entries are outside the selected VFS; broad fallback refused"
        )
    # A --sprite-images run checks every Sprite against AnimeStudio's own image,
    # so none may be reused from the cache.
    sprite_images = type_name == SPRITE_TYPE and bool(options.get("sprite_images"))
    cache_enabled = bool(options.get("asset_cache_enabled", True)) and not sprite_images
    if sprite_images:
        layer_images = animestudio_sprite_image_store_path(output_root, source)
        for stale in (layer_images, *layer_images.parent.glob(f"{source}/*.sqlite*")):
            if stale.exists():
                stale.unlink()
    if cache_enabled:
        gap = asset_cache_plan_evidence_gap(plan)
        if gap is not None:
            raise ValueError(
                f"AnimeStudio asset cache is enabled for {stage}:{type_name} on "
                f"{source} but the stage plan carries no {gap}; the cache key "
                "cannot be computed"
            )
    cache_path = animestudio_asset_cache_path(output_root)
    if cache_enabled:
        if asset_cache is None:
            asset_cache = load_animestudio_asset_cache(cache_path)
    else:
        asset_cache = default_animestudio_asset_cache()
    if not matched_entries:
        # Fail closed. An empty slice would queue zero shard jobs and mark the
        # type exported, silently replacing a whole type's output with nothing.
        log(
            f"  animestudio asset shards {stage}:{type_name} for {source}: "
            "asset map matched no entries; using the broad unsharded path"
        )
        return None

    cached_entries: list[dict[str, Any]] = []
    pending_entries: list[dict[str, Any]] = []
    adopted_cache_entries = 0
    store_stamps = animestudio_convert_store_stamps(output_root, source, type_name)
    for entry in matched_entries:
        output_path = predict_animestudio_convert_output_path(output_root, source, stage, entry)
        if output_path is None:
            pending_entries.append(entry)
            continue
        # Only compute the sha256 manifest/cache keys when the cache is enabled;
        # with --animestudio-no-asset-cache every matched entry is re-exported.
        if cache_enabled:
            manifest_key = asset_entry_manifest_key(entry, item, plan)
            cache_key = asset_entry_cache_key(entry, item, plan)
            stamp_kwargs = {
                "store_stamp": store_stamps.get(output_path.name.casefold()),
                "store_backed": is_store_file(output_path.name),
            }
            if asset_cache_entry_is_valid(asset_cache, manifest_key, cache_key, output_path, **stamp_kwargs):
                cached_entries.append(entry)
                continue
            if any(
                asset_cache_entry_is_valid(
                    asset_cache, manifest_key,
                    asset_entry_cache_key(entry, item, {**plan, "cli_signature": accepted}),
                    output_path, **stamp_kwargs,
                )
                for accepted in plan.get("accepted_cli_signatures") or ()
            ):
                asset_cache["entries"][manifest_key]["cache_key"] = cache_key
                adopted_cache_entries += 1
                cached_entries.append(entry)
                continue
        pending_entries.append(entry)
    if adopted_cache_entries:
        # Re-keyed entries are written now: a run that finds every entry cached
        # dispatches no shard and would otherwise never save them.
        save_animestudio_asset_cache(cache_path, asset_cache)
        log(
            f"  animestudio asset cache {stage}:{type_name} for {source}: re-keyed "
            f"{adopted_cache_entries} entries made by an accepted earlier CLI build"
        )

    requested_shards = int(options.get("asset_shards") or 0)
    if requested_shards <= 0:
        requested_shards = max(1, jobs)
    shard_entry_lists = split_asset_entries_into_shards(pending_entries, requested_shards)
    shards = [
        write_asset_shard_files(
            output_root=output_root,
            source=source,
            stage=stage,
            item_name=item["item_name"],
            shard_index=index,
            shard_count=len(shard_entry_lists),
            entries=entries,
        )
        for index, entries in enumerate(shard_entry_lists)
    ]
    elapsed = round(time.time() - started, 3)
    asset_info = {
        "enabled": cache_enabled,
        "cache_path": str(cache_path),
        "map_json": str(map_json),
        "type": type_name,
        "output_extension": animestudio_convert_output_extension(type_name),
        "matched_entry_count": len(matched_entries),
        "cached_entry_count": len(cached_entries),
        "pending_entry_count": len(pending_entries),
        "shard_count": len(shards),
        "prepare_seconds": elapsed,
    }
    plan["asset_cache"] = asset_info
    plan.setdefault("asset_caches", []).append(asset_info)
    log(
        f"  animestudio asset cache {stage}:{type_name} for {source}: "
        f"matched={len(matched_entries)} cached={len(cached_entries)} "
        f"pending={len(pending_entries)} shards={len(shards)} prepared_in={elapsed:.3f}s"
    )
    return {
        "item": item,
        "type_spec": type_spec,
        "type_name": type_name,
        "cache_enabled": cache_enabled,
        "sprite_images": sprite_images,
        "cache_path": cache_path,
        "asset_cache": asset_cache,
        "asset_info": asset_info,
        "matched_entries": matched_entries,
        "cached_entries": cached_entries,
        "pending_entries": pending_entries,
        "shards": shards,
    }


def begin_animestudio_asset_shard_work(
    source: str,
    output_root: Path,
    stage: str,
    asset_work: dict[str, Any],
) -> tuple[bool, list[str], list[str]]:
    item = asset_work["item"]
    type_name = asset_work["type_name"]
    asset_info = asset_work["asset_info"]
    shards = asset_work["shards"]

    if asset_work["cache_enabled"]:
        pruned_count = prune_unmatched_animestudio_asset_outputs(
            output_root=output_root,
            source=source,
            stage=stage,
            entries=asset_work["matched_entries"],
            type_name=type_name,
        )
    else:
        clear_animestudio_stage_outputs(output_root, source, stage, [item])
        pruned_count = 0
    removed_pending_output_count = remove_animestudio_asset_outputs(
        output_root=output_root,
        source=source,
        stage=stage,
        entries=asset_work["pending_entries"],
    )
    asset_info["pruned_output_count"] = pruned_count
    asset_info["removed_pending_output_count"] = removed_pending_output_count
    if pruned_count:
        log(f"  animestudio asset cache {stage}:{type_name} for {source}: pruned {pruned_count} stale outputs")
    if removed_pending_output_count:
        log(
            f"  animestudio asset cache {stage}:{type_name} for {source}: "
            f"removed {removed_pending_output_count} stale pending outputs before shard export"
        )

    if shards:
        return True, [], []

    missing_outputs_allowed = type_name in ANIMESTUDIO_ALLOW_MISSING_CONVERT_OUTPUT_TYPES
    status_summary = write_animestudio_asset_status_manifest(
        output_root=output_root,
        source=source,
        stage=stage,
        type_name=type_name,
        entries=asset_work["matched_entries"],
        missing_outputs_allowed=missing_outputs_allowed,
    )
    asset_info["updated_entry_count"] = 0
    asset_info["successful_shard_count"] = 0
    asset_info["failed_shard_count"] = 0
    asset_info["output_entry_count"] = status_summary["output_entry_count"]
    asset_info["missing_output_count"] = status_summary["missing_output_count"]
    asset_info["export_error_count"] = 0
    for key in (
        "manifest_path",
        "unique_output_path_count",
        "output_unique_path_count",
        "actual_output_file_count",
        "marker_output_count",
        "name_mismatch_output_count",
        "alternate_name_output_count",
        "alternate_name_reason_counts",
        "alternate_name_source_hint_counts",
        "alternate_name_case_normalized_count",
        "missing_unique_output_count",
        "allowed_missing_output_count",
        "suspicious_missing_output_count",
        "classified_no_payload_missing_output_count",
        "classified_mesh_expected_missing_output_count",
        "mesh_no_output_count",
        "mesh_expected_no_output_count",
        "mesh_suspicious_no_output_count",
        "animator_no_output_count",
        "animator_no_mesh_count",
        "animator_suspicious_no_output_count",
        "texture2d_no_output_count",
        "texture2d_no_payload_count",
        "texture2d_decode_failed_count",
        "duplicate_output_path_group_count",
        "duplicate_output_entry_count",
        "uncertain_duplicate_output_path_group_count",
        "uncertain_duplicate_output_entry_count",
        "cross_ab_output_collision_group_count",
        "cross_ab_output_collision_entry_count",
        "shared_output_reference_group_count",
        "shared_output_reference_entry_count",
        "same_asset_id_output_reference_group_count",
        "same_asset_id_output_reference_entry_count",
        "raw_hash_output_collision_group_count",
        "raw_hash_output_collision_entry_count",
        "identity_output_collision_group_count",
        "identity_output_collision_entry_count",
        "uncertain_output_collision_group_count",
        "uncertain_output_collision_entry_count",
        "source_group_count",
        "clean_source_group_count",
        "dirty_source_group_count",
    ):
        asset_info[key] = status_summary.get(key)
    missing_output_count = int(status_summary.get("missing_output_count") or 0)
    suspicious_missing_output_count = int(
        status_summary["suspicious_missing_output_count"]
        if "suspicious_missing_output_count" in status_summary
        else missing_output_count
    )
    if suspicious_missing_output_count and not missing_outputs_allowed:
        log(
            f"  animestudio asset cache {stage}:{type_name} for {source}: "
            f"marking failed because missing_outputs={missing_output_count} "
            f"suspicious_missing_outputs={suspicious_missing_output_count}"
        )
        return False, [], [item["item_name"]]
    return False, [item["item_name"]], []


def finalize_animestudio_asset_shard_work(
    source: str,
    output_root: Path,
    stage: str,
    plan: dict[str, Any],
    asset_work: dict[str, Any],
) -> tuple[list[CommandResult], list[str], list[str]]:
    item = asset_work["item"]
    type_name = asset_work["type_name"]
    asset_info = asset_work["asset_info"]
    shards = asset_work["shards"]
    result_by_shard = asset_work.get("result_by_shard", {})
    ordered_results = [
        result_by_shard[index]
        for index in sorted(result_by_shard)
    ]
    if stage == "convert_by_type":
        completed_calls: list[Path] = []
        for shard in shards:
            result = result_by_shard.get(int(shard["index"]))
            if result is None or result.returncode != 0:
                continue
            call_store = animestudio_document_store_path(
                output_root, source, (asset_work["type_spec"],),
                stage=stage, filter_data=Path(shard["filter_data"]),
            )
            if not call_store.is_file():
                raise UnityStoreError(f"completed Convert shard has no document store: {call_store}")
            completed_calls.append(call_store)
        # Converted media that is a store file (.fbx) is written loose by
        # AnimeStudio; pack it into the type store and drop the loose copy, or
        # the staged hardlink keeps every duplicated mesh on disk.
        type_dir = animestudio_stage_dir(output_root, source, stage) / type_name
        loose_documents = {
            path.name: path for path in (type_dir.iterdir() if type_dir.is_dir() else ())
            if path.is_file() and is_store_file(path.name)
        }
        if completed_calls or loose_documents:
            persistent = animestudio_convert_store_path(output_root, source, type_name)
            with UnityObjectStoreWriter(persistent) as writer:
                for call_store in completed_calls:
                    writer.merge_staged(type_name, [call_store], remove_missing=False)
                if loose_documents:
                    writer.sync_type(type_name, loose_documents, remove_missing=False)
            for call_store in completed_calls:
                call_store.unlink()
            for path in loose_documents.values():
                path.unlink()
    sprite_image_check = None
    if asset_work.get("sprite_images"):
        sprite_image_check = collect_sprite_image_checks(output_root, source, shards, result_by_shard)
        asset_info["sprite_image_check"] = {key: value for key, value in sprite_image_check.items() if key != "store"}
        log(
            f"  sprite images {source}: checked={sprite_image_check['checked']} "
            f"matched={sprite_image_check['matched']} mismatched={sprite_image_check['mismatched']} "
            f"missing_stores={len(sprite_image_check['missingStores'])}"
        )
        for mismatch in sprite_image_check["mismatches"][:10]:
            log(f"    crop differs from AnimeStudio's image: {mismatch}")
    document_stamps = (
        animestudio_convert_store_stamps(output_root, source, type_name)
        if stage == "convert_by_type" else {}
    )
    updated_cache_entries = 0
    if asset_work["cache_enabled"]:
        for shard in shards:
            result = result_by_shard.get(int(shard["index"]))
            if result is None or result.returncode != 0:
                continue
            updated_cache_entries += update_asset_cache_entries(
                cache=asset_work["asset_cache"],
                entries=shard["entries"],
                item=item,
                plan=plan,
                output_root=output_root,
                source=source,
                stage=stage,
                store_stamps=document_stamps,
            )
        # The in-memory cache was loaded from disk and is only mutated by adding
        # entries, so when nothing was updated the file is unchanged; skip the write.
        if updated_cache_entries:
            save_animestudio_asset_cache(asset_work["cache_path"], asset_work["asset_cache"])
    asset_info["updated_entry_count"] = updated_cache_entries
    asset_info["successful_shard_count"] = sum(1 for result in ordered_results if result.returncode == 0)
    asset_info["failed_shard_count"] = sum(1 for result in ordered_results if result.returncode != 0)
    log_issues = merge_animestudio_log_issues(ordered_results)
    export_error_count = int(log_issues.get("export_error_count") or 0)
    missing_outputs_allowed_for_type = type_name in ANIMESTUDIO_ALLOW_MISSING_CONVERT_OUTPUT_TYPES
    status_summary = write_animestudio_asset_status_manifest(
        output_root=output_root,
        source=source,
        stage=stage,
        type_name=type_name,
        entries=asset_work["matched_entries"],
        missing_outputs_allowed=missing_outputs_allowed_for_type,
        log_issues=log_issues,
    )
    asset_info["output_entry_count"] = status_summary["output_entry_count"]
    asset_info["missing_output_count"] = status_summary["missing_output_count"]
    asset_info["export_error_count"] = export_error_count
    for key in (
        "manifest_path",
        "unique_output_path_count",
        "output_unique_path_count",
        "actual_output_file_count",
        "marker_output_count",
        "name_mismatch_output_count",
        "alternate_name_output_count",
        "alternate_name_reason_counts",
        "alternate_name_source_hint_counts",
        "alternate_name_case_normalized_count",
        "missing_unique_output_count",
        "allowed_missing_output_count",
        "suspicious_missing_output_count",
        "classified_no_payload_missing_output_count",
        "classified_mesh_expected_missing_output_count",
        "texture2d_no_output_count",
        "texture2d_no_payload_count",
        "texture2d_decode_failed_count",
        "mesh_no_output_count",
        "mesh_expected_no_output_count",
        "mesh_suspicious_no_output_count",
        "animator_no_output_count",
        "animator_no_mesh_count",
        "animator_suspicious_no_output_count",
        "duplicate_output_path_group_count",
        "duplicate_output_entry_count",
        "uncertain_duplicate_output_path_group_count",
        "uncertain_duplicate_output_entry_count",
        "cross_ab_output_collision_group_count",
        "cross_ab_output_collision_entry_count",
        "shared_output_reference_group_count",
        "shared_output_reference_entry_count",
        "same_asset_id_output_reference_group_count",
        "same_asset_id_output_reference_entry_count",
        "raw_hash_output_collision_group_count",
        "raw_hash_output_collision_entry_count",
        "identity_output_collision_group_count",
        "identity_output_collision_entry_count",
        "uncertain_output_collision_group_count",
        "uncertain_output_collision_entry_count",
        "source_group_count",
        "clean_source_group_count",
        "dirty_source_group_count",
        "unmapped_export_error_count",
    ):
        asset_info[key] = status_summary.get(key)
    missing_output_count = int(status_summary.get("missing_output_count") or 0)
    suspicious_missing_output_count = int(status_summary.get("suspicious_missing_output_count") or 0)
    texture2d_decode_failed_count = int(status_summary.get("texture2d_decode_failed_count") or 0)
    mesh_suspicious_no_output_count = int(status_summary.get("mesh_suspicious_no_output_count") or 0)
    classified_mesh_expected_missing_output_count = int(
        status_summary.get("classified_mesh_expected_missing_output_count") or 0
    )
    all_shards_returned_cleanly = (
        bool(ordered_results)
        and len(ordered_results) == len(shards)
        and all(result.returncode == 0 for result in ordered_results)
    )
    missing_outputs_allowed = (
        missing_outputs_allowed_for_type
        and export_error_count == 0
        and all_shards_returned_cleanly
    )
    texture2d_missing_outputs_explained = (
        type_name == "Texture2D"
        and missing_output_count > 0
        and suspicious_missing_output_count == 0
        and texture2d_decode_failed_count == 0
        and export_error_count == 0
        and all_shards_returned_cleanly
    )
    mesh_missing_outputs_explained = (
        type_name == "Mesh"
        and missing_output_count > 0
        and suspicious_missing_output_count == 0
        and mesh_suspicious_no_output_count == 0
        and classified_mesh_expected_missing_output_count == missing_output_count
        and export_error_count == 0
        and all_shards_returned_cleanly
    )
    if not missing_outputs_allowed and not texture2d_missing_outputs_explained and not mesh_missing_outputs_explained:
        asset_info["allowed_missing_output_count"] = 0
    all_succeeded = (
        all_shards_returned_cleanly
        and (
            missing_output_count == 0
            or missing_outputs_allowed
            or texture2d_missing_outputs_explained
            or mesh_missing_outputs_explained
        )
        and export_error_count == 0
        and texture2d_decode_failed_count == 0
        and mesh_suspicious_no_output_count == 0
        and (sprite_image_check is None or sprite_image_check["ok"])
    )
    if sprite_image_check is not None and not sprite_image_check["ok"]:
        log(
            f"  animestudio asset shards {stage}:{type_name} for {source}: marking failed because "
            f"{sprite_image_check['mismatched']} crop document(s) do not reproduce AnimeStudio's image "
            f"and {len(sprite_image_check['missingStores'])} completed call(s) wrote no image store"
        )
    if missing_output_count and missing_outputs_allowed:
        log(
            f"  animestudio asset shards {stage}:{type_name} for {source}: "
            f"allowed {missing_output_count} no-output {type_name} entries"
        )
    elif missing_output_count and texture2d_missing_outputs_explained:
        log(
            f"  animestudio asset shards {stage}:{type_name} for {source}: "
            f"allowed {asset_info.get('allowed_missing_output_count') or missing_output_count} no-payload Texture2D entries"
        )
    elif missing_output_count and mesh_missing_outputs_explained:
        log(
            f"  animestudio asset shards {stage}:{type_name} for {source}: "
            f"allowed {classified_mesh_expected_missing_output_count} zero-vertex Mesh no-output entries"
        )
    if not all_succeeded and (
        suspicious_missing_output_count
        or export_error_count
        or texture2d_decode_failed_count
        or mesh_suspicious_no_output_count
        or len(ordered_results) != len(shards)
    ):
        log(
            f"  animestudio asset shards {stage}:{type_name} for {source}: "
            f"marking failed because missing_outputs={missing_output_count} "
            f"suspicious_missing_outputs={suspicious_missing_output_count} "
            f"export_errors={export_error_count} "
            f"texture2d_decode_failed={texture2d_decode_failed_count} "
            f"mesh_suspicious_no_output={mesh_suspicious_no_output_count} "
            f"completed_shards={len(ordered_results)}/{len(shards)}"
        )
    return (
        ordered_results,
        [item["item_name"]] if all_succeeded else [],
        [] if all_succeeded else [item["item_name"]],
    )


def should_merge_animestudio_type_jobs(
    stage: str,
    normal_items: list[dict[str, Any]],
    mode: str,
    *,
    asset_map_filter: bool = False,
) -> bool:
    if stage == "maps" or len(normal_items) <= 1:
        return False
    if mode == "parallel":
        return False
    if mode in ("merged", "grouped"):
        return True
    # A broad Endfield JSON load can retain hundreds of thousands of
    # MonoBehaviours while exporting later types.  Keep auto-mode Story types
    # in isolated processes; merging remains safe for map-filtered asset JSON.
    return stage == "json_by_type" and asset_map_filter


def animestudio_type_job_groups(
    stage: str,
    normal_items: list[dict[str, Any]],
    mode: str,
    *,
    asset_map_filter: bool = False,
) -> list[list[dict[str, Any]]]:
    """Split a stage's non-sharded type items into AnimeStudio calls.

    Every call re-parses the whole layer, so merging saves one full load per
    type. `grouped` keeps the types whose broad load retains a huge object
    graph (ANIMESTUDIO_ISOLATED_JSON_TYPES) and the map-filtered types in their
    own calls and merges the rest; the CLI resolves PPtr target names independently of which types
    share a call, so the merged rows equal the isolated ones.
    """
    if not should_merge_animestudio_type_jobs(stage, normal_items, mode, asset_map_filter=asset_map_filter):
        return [[item] for item in normal_items]
    if mode != "grouped":
        return [list(normal_items)]
    # Map-filtered types stay alone too: a call takes the asset-map load only
    # when every one of its types is map-covered, so merging one with a
    # broad type would turn its 30 s filtered load into a full one.
    alone = ANIMESTUDIO_ISOLATED_JSON_TYPES | ANIMESTUDIO_JSON_MAP_FILTER_TYPES
    isolated = [[item] for item in normal_items if item["item_name"] in alone]
    merged = [item for item in normal_items if item["item_name"] not in alone]
    if len(merged) == 1:
        isolated.append(merged)
        merged = []
    return isolated + ([merged] if merged else [])


def animestudio_plan_runnable_items(plan: dict[str, Any]) -> list[dict[str, Any]]:
    run_item_names = set(plan.get("run_items", []))
    return [
        item for item in plan.get("items", [])
        if item["item_name"] in run_item_names
    ]


def build_animestudio_stage_merge_attempt(
    source: str,
    output_root: Path,
    selected_stages: tuple[str, ...],
    stage_plans: dict[str, dict[str, Any]],
    stage_merge_feature: dict[str, Any],
) -> dict[str, Any] | None:
    if stage_merge_feature.get("requested_mode") != "aggressive":
        return None

    primary_stage = ANIMESTUDIO_STAGE_MERGE_PRIMARY_STAGE
    secondary_stage = ANIMESTUDIO_STAGE_MERGE_SECONDARY_STAGE
    attempt: dict[str, Any] = {
        "source": source,
        "requested_mode": stage_merge_feature.get("requested_mode"),
        "effective_mode": "never",
        "supported": bool(stage_merge_feature.get("supported")),
        "mergeable": False,
        "ran_this_run": False,
        "primary_stage": primary_stage,
        "secondary_stage": secondary_stage,
        "primary_items": [],
        "secondary_items": [],
        "primary_types": [],
        "secondary_types": [],
        "secondary_output_root": str(animestudio_stage_dir(output_root, source, secondary_stage)),
        "cli_flags": dict(ANIMESTUDIO_SECONDARY_EXPORT_FLAGS),
        "reason": stage_merge_feature.get("reason"),
    }
    if not stage_merge_feature.get("supported"):
        return attempt
    if primary_stage not in selected_stages or secondary_stage not in selected_stages:
        attempt["reason"] = "both convert_by_type and json_by_type must be selected"
        return attempt

    primary_plan = stage_plans.get(primary_stage)
    secondary_plan = stage_plans.get(secondary_stage)
    if not primary_plan or not secondary_plan:
        attempt["reason"] = "both stage plans must exist"
        return attempt
    if not primary_plan.get("should_run") or not secondary_plan.get("should_run"):
        attempt["reason"] = "both stages need pending run items"
        return attempt

    primary_items = animestudio_plan_runnable_items(primary_plan)
    secondary_items = animestudio_plan_runnable_items(secondary_plan)
    primary_types = tuple(item["type_spec"] for item in primary_items if item.get("type_spec") is not None)
    secondary_types = tuple(item["type_spec"] for item in secondary_items if item.get("type_spec") is not None)
    if not primary_types or not secondary_types:
        attempt["reason"] = "both stages need concrete type specs"
        return attempt

    primary_options = primary_plan.get("options") or {}
    secondary_options = secondary_plan.get("options") or {}
    if primary_options.get("export_type") != "Convert" or secondary_options.get("export_type") != "JSON":
        attempt["reason"] = "only Convert primary plus JSON secondary exports are mergeable"
        return attempt

    unsafe_primary_types = [
        animestudio_type_name(type_spec)
        for type_spec in primary_types
        if not animestudio_map_filter_is_safe((type_spec,))
    ]
    if unsafe_primary_types:
        attempt["reason"] = "primary convert types require broad dependency loading and must stay separate"
        attempt["unsafe_primary_types"] = unsafe_primary_types
        return attempt

    cacheable_primary_types = [
        animestudio_type_name(type_spec)
        for type_spec in primary_types
        if animestudio_asset_cache_supported(primary_stage, primary_options, animestudio_type_name(type_spec))
    ]
    if cacheable_primary_types:
        attempt["reason"] = "cacheable convert types should stay on the sharded asset-cache path"
        attempt["cacheable_primary_types"] = cacheable_primary_types
        return attempt

    mismatches: dict[str, dict[str, Any]] = {}
    for key in ANIMESTUDIO_STAGE_MERGE_SHARED_OPTION_KEYS:
        primary_value = normalize_animestudio_option_for_compare(primary_options.get(key))
        secondary_value = normalize_animestudio_option_for_compare(secondary_options.get(key))
        if primary_value != secondary_value:
            mismatches[key] = {"primary": primary_value, "secondary": secondary_value}
    if mismatches:
        attempt["reason"] = "primary and secondary stage options differ"
        attempt["option_mismatches"] = mismatches
        return attempt

    # The CLI has one document-store target per process. Each stage must keep
    # its own completed store so its type cache and publication gates agree.
    attempt["reason"] = "Convert and JSON document stores require separate stage calls"
    return attempt


def mark_animestudio_stage_plan_from_merge(
    plan: dict[str, Any],
    attempt: dict[str, Any],
    role: str,
    item_names: list[str],
    result: CommandResult,
) -> None:
    plan["command_results"] = [result]
    plan["succeeded_items"] = list(item_names) if result.returncode == 0 else []
    plan["failed_items"] = [] if result.returncode == 0 else list(item_names)
    plan["stdout_log"] = result.stdout_log
    plan["stderr_log"] = result.stderr_log
    paired_stage = attempt["secondary_stage"] if role == "primary" else attempt["primary_stage"]
    plan["stage_merge"] = {
        "requested_mode": attempt.get("requested_mode"),
        "effective_mode": attempt.get("effective_mode"),
        "role": role,
        "paired_stage": paired_stage,
        "command_name": attempt.get("command_name"),
        "reason": attempt.get("reason"),
        "asset_cache_bypassed": attempt.get("asset_cache_bypassed", False),
    }


def run_animestudio_stage_merge_plan(
    source: str,
    input_root: Path,
    output_root: Path,
    reports_dir: Path,
    animestudio_exe: Path,
    animestudio_dummy_dlls: Path | None,
    stage_plans: dict[str, dict[str, Any]],
    attempt: dict[str, Any],
    object_index_enabled: bool = False,
    call_pool: AnimeStudioCallPool | None = None,
) -> list[CommandResult]:
    primary_stage = attempt["primary_stage"]
    secondary_stage = attempt["secondary_stage"]
    primary_plan = stage_plans[primary_stage]
    secondary_plan = stage_plans[secondary_stage]
    primary_options = primary_plan["options"]
    secondary_options = secondary_plan["options"]
    primary_items = animestudio_plan_runnable_items(primary_plan)
    secondary_items = animestudio_plan_runnable_items(secondary_plan)
    primary_types = tuple(attempt.get("primary_types") or ())
    secondary_types = tuple(attempt.get("secondary_types") or ())

    clear_animestudio_stage_outputs(output_root, source, primary_stage, primary_items)
    clear_animestudio_stage_outputs(output_root, source, secondary_stage, secondary_items)
    secondary_export = AnimeStudioSecondaryExport(
        stage=secondary_stage,
        output_path=animestudio_stage_dir(output_root, source, secondary_stage),
        export_type=secondary_options["export_type"],
        types=secondary_types,
    )
    merge_task = {
        "kind": "stage_merge",
        "source": source,
        "stage": f"{primary_stage}+{secondary_stage}",
        "kwargs": {
            "source": source,
            "input_root": input_root,
            "output_root": output_root,
            "reports_dir": reports_dir,
            "animestudio_exe": animestudio_exe,
            "animestudio_dummy_dlls": animestudio_dummy_dlls,
            "mono_behaviour_type_tree_priority": primary_options.get("mono_behaviour_type_tree_priority"),
            "stage": primary_stage,
            "export_type": primary_options.get("export_type"),
            "map_op": primary_options.get("map_op"),
            "map_type": primary_options.get("map_type"),
            "map_name": primary_options.get("map_name"),
            "names": primary_options.get("names"),
            "containers": primary_options.get("containers"),
            "filter_data": primary_options.get("filter_data"),
            "types": primary_types,
            "command_name": attempt.get("command_name"),
            "secondary_export": secondary_export,
            "object_index_enabled": object_index_enabled,
            "managed_reference_diagnostics_enabled": bool(
                primary_options.get("managed_reference_diagnostics_enabled")
                or secondary_options.get("managed_reference_diagnostics_enabled")
            ),
            "managed_reference_diagnostic_types": tuple(
                ordered_unique(
                    list(primary_options.get("managed_reference_diagnostic_types") or ())
                    + list(secondary_options.get("managed_reference_diagnostic_types") or ())
                )
            ),
            "managed_reference_diagnostics_include_exact_matches": bool(
                primary_options.get("managed_reference_diagnostics_include_exact_matches")
                or secondary_options.get("managed_reference_diagnostics_include_exact_matches")
            ),
        },
    }
    run_animestudio_call_tasks([merge_task], jobs=1, call_pool=call_pool)
    result = merge_task["result"]
    attempt["ran_this_run"] = True
    attempt["returncode"] = result.returncode
    attempt["stdout_log"] = result.stdout_log
    attempt["stderr_log"] = result.stderr_log
    mark_animestudio_stage_plan_from_merge(primary_plan, attempt, "primary", attempt["primary_items"], result)
    mark_animestudio_stage_plan_from_merge(secondary_plan, attempt, "secondary", attempt["secondary_items"], result)
    return [result]


LEDGER_TASK_KWARGS = ("ledger", "ledger_key")


def reuse_animestudio_ledger_calls(
    normal_tasks: list[dict[str, Any]],
    call_tasks: list[dict[str, Any]],
    *,
    ledger: StageLedger | None,
    signatures: dict[str, Any],
    accepted_cli_signatures: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
) -> None:
    """Answer finished calls from the ledger and drop them from ``call_tasks``.

    Then every remaining normal call's type outputs are cleared here, once and
    sequentially, before any call is dispatched: the outputs a reused call left
    behind stay in place, and no clear runs concurrently with another clear or
    with a running call in the same stage directory (a clear scans every staged
    store there, so a parallel clear raced on a sibling's store).
    """
    for task in normal_tasks:
        kwargs = task["kwargs"]
        if ledger is None:
            continue
        command = build_animestudio_stage_command(
            **{key: value for key, value in kwargs.items() if key not in LEDGER_TASK_KWARGS}
        )
        ledger_inputs = animestudio_stage_ledger_inputs(
            command, kwargs["input_root"], kwargs["output_root"], kwargs["stage"]
        )
        key = ledger.key(command.cmd, ledger_inputs, signatures)
        if key is None:
            continue
        kwargs["ledger"] = ledger
        kwargs["ledger_key"] = key
        entry = ledger.lookup(key, list(command.footprint))
        for accepted in accepted_cli_signatures:
            if entry is not None:
                break
            old_key = ledger.key(command.cmd, ledger_inputs, {**signatures, "cli": accepted})
            if old_key is not None:
                entry = ledger.adopt(old_key, key, list(command.footprint))
        if entry is None:
            continue
        reports_dir = Path(kwargs["reports_dir"])
        stdout_log = reports_dir / f"{command.name}.stdout.log"
        stderr_log = reports_dir / f"{command.name}.stderr.log"
        ledger.restore_logs(entry, stdout_log, stderr_log)
        task["result"] = CommandResult(
            name=command.name,
            argv=command.cmd,
            cwd=str(command.work_dir),
            returncode=0,
            duration_seconds=0.0,
            stdout_log=str(stdout_log),
            stderr_log=str(stderr_log),
            object_index_jsonl=str(command.object_index_jsonl) if command.object_index_jsonl else None,
            managed_reference_diagnostics_jsonl=(
                str(command.managed_reference_diagnostics_jsonl)
                if command.managed_reference_diagnostics_jsonl else None
            ),
        )
        task["ledger_reuse"] = (entry, command.footprint)
        call_tasks[:] = [queued for queued in call_tasks if queued is not task]
        log(
            f"  animestudio {kwargs['stage']} for {kwargs['source']}: reused finished call "
            f"{command.name} ({', '.join(task['item_names'])}; "
            f"originally {float(entry.get('duration_seconds') or 0):.0f}s)"
        )
    for task in normal_tasks:
        if "result" in task:
            continue
        kwargs = task["kwargs"]
        clear_animestudio_stage_outputs(kwargs["output_root"], kwargs["source"], kwargs["stage"], task["items"])


def confirm_animestudio_ledger_reuse(normal_tasks: list[dict[str, Any]], ledger: StageLedger | None) -> None:
    """Fail a reused call whose outputs another call of this run disturbed."""
    if ledger is None:
        return
    for task in normal_tasks:
        reuse = task.get("ledger_reuse")
        if reuse is None:
            continue
        entry, footprint = reuse
        if not ledger.still_valid(entry, list(footprint)):
            ledger.forget(task["kwargs"]["ledger_key"])
            log(f"  animestudio reused call {task['result'].name}: outputs changed during the run; failing it")
            task["result"] = mark_command_result_failed(task["result"])


def run_animestudio_stage_plan(
    source: str,
    input_root: Path,
    output_root: Path,
    reports_dir: Path,
    animestudio_exe: Path,
    animestudio_dummy_dlls: Path | None,
    stage: str,
    plan: dict[str, Any],
    jobs: int,
    type_job_mode: str,
    object_index_enabled: bool = False,
    call_pool: AnimeStudioCallPool | None = None,
    broad_json_jobs: int = 1,
    ledger: StageLedger | None = None,
) -> list[CommandResult]:
    options = plan["options"]
    runnable_items = animestudio_plan_runnable_items(plan)
    if not runnable_items:
        plan["command_results"] = []
        plan["succeeded_items"] = []
        plan["failed_items"] = []
        return []

    all_results: list[CommandResult] = []
    succeeded: list[str] = []
    failed: list[str] = []
    normal_items: list[dict[str, Any]] = []
    asset_works: list[dict[str, Any]] = []

    shared_asset_cache: dict[str, Any] | None = None
    if stage == "convert_by_type" and bool(options.get("asset_cache_enabled", True)):
        shared_asset_cache = load_animestudio_asset_cache(animestudio_asset_cache_path(output_root))

    if stage != "maps":
        for item in runnable_items:
            asset_work = prepare_animestudio_asset_shards(
                source=source,
                output_root=output_root,
                stage=stage,
                plan=plan,
                runnable_items=[item],
                jobs=jobs,
                asset_cache=shared_asset_cache,
            )
            if asset_work is None:
                normal_items.append(item)
            else:
                asset_works.append(asset_work)
    else:
        normal_items = list(runnable_items)

    pending_asset_works: list[dict[str, Any]] = []
    for asset_work in asset_works:
        has_tasks, item_succeeded, item_failed = begin_animestudio_asset_shard_work(
            source=source,
            output_root=output_root,
            stage=stage,
            asset_work=asset_work,
        )
        succeeded.extend(item_succeeded)
        failed.extend(item_failed)
        if has_tasks:
            pending_asset_works.append(asset_work)

    auto_sequential_type_jobs = (
        stage == "json_by_type"
        and type_job_mode in ("auto", "grouped")
        and not options.get("asset_map_filter")
        and len(normal_items) > 1
    )
    task_groups: list[list[dict[str, Any]]] = []
    normal_task_groups: list[dict[str, Any]] = []

    def normal_task_kwargs(
        item_names: list[str],
        type_specs: tuple[str, ...],
        command_name: str | None,
    ) -> dict[str, Any]:
        map_op = options.get("map_op")
        map_type = options.get("map_type")
        map_name = options.get("map_name")
        if animestudio_json_map_filter_applies(stage, options, type_specs):
            # Load this type through the asset map instead of every bundle in
            # the source. The map covers these types completely, so the emitted
            # set is unchanged while the ignored bundles are never parsed.
            map_op = "AssetMap,Load"
            map_type = "MessagePack"
            map_name = str(options["json_map_filter_map"])
            log(
                f"  animestudio {stage} for {source}: map-filtered load for "
                f"{', '.join(item_names)}"
            )
        names = animestudio_effective_names(stage, options, type_specs)
        if animestudio_story_name_filter_applies(stage, options, type_specs):
            log(
                f"  animestudio {stage} for {source}: exporting only "
                f"story-globbed MonoBehaviour names ({names})"
            )
        return {
            "source": source,
            "input_root": input_root,
            "output_root": output_root,
            "reports_dir": reports_dir,
            "animestudio_exe": animestudio_exe,
            "animestudio_dummy_dlls": animestudio_dummy_dlls,
            "mono_behaviour_type_tree_priority": options.get("mono_behaviour_type_tree_priority"),
            "stage": stage,
            "export_type": options.get("export_type"),
            "map_op": map_op,
            "map_type": map_type,
            "map_name": map_name,
            "names": names,
            "containers": options.get("containers"),
            "filter_data": options.get("filter_data"),
            "types": type_specs,
            "command_name": command_name,
            "object_index_enabled": object_index_enabled,
            "managed_reference_diagnostics_enabled": bool(
                options.get("managed_reference_diagnostics_enabled")
            ),
            "managed_reference_diagnostic_types": tuple(
                options.get("managed_reference_diagnostic_types") or ()
            ),
            "managed_reference_diagnostics_include_exact_matches": bool(
                options.get("managed_reference_diagnostics_include_exact_matches")
            ),
        }

    job_groups = (
        [normal_items]
        if normal_items and stage == "maps"
        else animestudio_type_job_groups(
            stage,
            normal_items,
            type_job_mode,
            asset_map_filter=bool(options.get("asset_map_filter")),
        )
    )
    for group_items in job_groups:
        item_names = [item["item_name"] for item in group_items]
        if stage == "maps" or len(group_items) > 1:
            if len(group_items) > 1:
                log(
                    f"  animestudio stage {stage} for {source}: merging {len(group_items)} type jobs "
                    f"({', '.join(item_names)})"
                )
            group_type_specs = (
                plan.get("type_specs_to_run", ())
                if stage == "maps"
                else tuple(item["type_spec"] for item in group_items if item.get("type_spec") is not None)
            )
            task = {
                "kind": "merged_types" if len(group_items) > 1 else "type",
                "source": source,
                "stage": stage,
                "item_name": "merged" if len(group_items) > 1 else item_names[0],
                "item_names": item_names,
                "items": group_items,
                "kwargs": normal_task_kwargs(item_names, group_type_specs, None),
            }
        else:
            item = group_items[0]
            type_spec = item["type_spec"]
            command_name = (
                None
                if len(job_groups) == 1
                else f"{source}_animestudio_{stage}_{animestudio_log_suffix(item['item_name'])}"
            )
            task = {
                "kind": "type",
                "source": source,
                "stage": stage,
                "item_name": item["item_name"],
                "item_names": item_names,
                "items": group_items,
                "kwargs": normal_task_kwargs(
                    item_names,
                    (type_spec,) if type_spec is not None else (),
                    command_name,
                ),
            }
        normal_task_groups.append(task)
        task_groups.append([task])

    for asset_work in pending_asset_works:
        type_spec = asset_work["type_spec"]
        type_name = asset_work["type_name"]
        shards = asset_work["shards"]
        log(
            f"  animestudio asset shards {stage}:{type_name} for {source}: "
            f"queueing {len(shards)} shard job(s)"
        )
        group: list[dict[str, Any]] = []
        for shard in shards:
            shard_index = int(shard["index"])
            command_name = (
                f"{source}_animestudio_{stage}_{animestudio_log_suffix(type_name)}_"
                f"shard{shard_index:02d}_of_{int(shard['count']):02d}"
            )
            group.append(
                {
                    "kind": "asset_shard",
                    "source": source,
                    "stage": stage,
                    "item_name": type_name,
                    "item_names": [asset_work["item"]["item_name"]],
                    "asset_work": asset_work,
                    "shard": shard,
                    "kwargs": {
                        "source": source,
                        "input_root": input_root,
                        "output_root": output_root,
                        "reports_dir": reports_dir,
                        "animestudio_exe": animestudio_exe,
                        "animestudio_dummy_dlls": animestudio_dummy_dlls,
                        "mono_behaviour_type_tree_priority": options.get("mono_behaviour_type_tree_priority"),
                        "stage": stage,
                        "export_type": options.get("export_type"),
                        "names": shard["names"],
                        "filter_data": shard["filter_data"],
                        "document_store_shard": True,
                        "types": (type_spec,) if type_spec is not None else (),
                        "command_name": command_name,
                        "object_index_enabled": object_index_enabled,
                        "managed_reference_diagnostics_enabled": bool(
                            options.get("managed_reference_diagnostics_enabled")
                        ),
                        "managed_reference_diagnostic_types": tuple(
                            options.get("managed_reference_diagnostic_types") or ()
                        ),
                        "managed_reference_diagnostics_include_exact_matches": bool(
                            options.get("managed_reference_diagnostics_include_exact_matches")
                        ),
                        "sprite_images": (
                            animestudio_sprite_image_store_path(output_root, source, Path(shard["filter_data"]))
                            if asset_work.get("sprite_images") else None
                        ),
                    },
                }
            )
        task_groups.append(group)

    call_tasks: list[dict[str, Any]] = []
    while any(task_groups):
        for group in task_groups:
            if group:
                call_tasks.append(group.pop(0))

    if len(call_tasks) > 1:
        for task in call_tasks:
            if task["kwargs"].get("command_name") is None:
                item_suffix = task["item_name"]
                task["kwargs"]["command_name"] = f"{source}_animestudio_{stage}_{animestudio_log_suffix(item_suffix)}"

    reuse_animestudio_ledger_calls(
        normal_task_groups,
        call_tasks,
        ledger=ledger,
        signatures={
            "cli": plan.get("cli_signature"),
            "dummy_dlls": plan.get("dummy_dll_signature"),
            "source": plan.get("source_fingerprint"),
        },
        accepted_cli_signatures=plan.get("accepted_cli_signatures") or (),
    )

    def run_sequential_batches() -> None:
        # A broad Endfield JSON load can retain hundreds of thousands of
        # MonoBehaviours, so these types are isolated rather than merged. The
        # batch size bounds how many of those loads are resident at once:
        # 1 reproduces the strictly sequential default, and each extra unit
        # costs roughly one more peak broad-load process.
        batch = max(1, min(broad_json_jobs, len(call_tasks)))
        if batch == 1:
            log(
                f"  animestudio stage {stage} for {source}: running {len(call_tasks)} "
                "broad type jobs sequentially for process isolation"
            )
        else:
            log(
                f"  animestudio stage {stage} for {source}: running {len(call_tasks)} "
                f"broad type jobs {batch} at a time for bounded peak memory"
            )
        for start in range(0, len(call_tasks), batch):
            run_animestudio_call_tasks(
                call_tasks[start:start + batch],
                jobs=batch,
                call_pool=call_pool,
            )

    call_error: BaseException | None = None
    try:
        if call_tasks and auto_sequential_type_jobs:
            run_sequential_batches()
        elif call_tasks:
            run_animestudio_call_tasks(call_tasks, jobs=jobs, call_pool=call_pool)
    except Exception as error:  # noqa: BLE001 - re-raised after recording
        call_error = error

    if call_error is None:
        confirm_animestudio_ledger_reuse(normal_task_groups, ledger)

    for asset_work in pending_asset_works:
        item_results, item_succeeded, item_failed = finalize_animestudio_asset_shard_work(
            source=source,
            output_root=output_root,
            stage=stage,
            plan=plan,
            asset_work=asset_work,
        )
        all_results.extend(item_results)
        succeeded.extend(item_succeeded)
        failed.extend(item_failed)

    if call_error is not None:
        raise call_error

    for task in normal_task_groups:
        result = task.get("result")
        if result is None:
            continue
        all_results.append(result)
        item_names = task["item_names"]
        if result.returncode == 0:
            succeeded.extend(item_names)
        else:
            failed.extend(item_names)

    default_stdout_log = str(reports_dir / f"{source}_animestudio_{stage}.stdout.log")
    default_stderr_log = str(reports_dir / f"{source}_animestudio_{stage}.stderr.log")
    if not all_results and plan.get("asset_caches"):
        stdout_log, stderr_log = write_animestudio_asset_cache_log(
            source=source,
            stage=stage,
            reports_dir=reports_dir,
            asset_info={"asset_caches": plan.get("asset_caches", [])},
        )
    elif len(all_results) == 1 and all_results[0].stdout_log == default_stdout_log:
        stdout_log = all_results[0].stdout_log
        stderr_log = all_results[0].stderr_log
    else:
        stdout_log, stderr_log = write_animestudio_parallel_log_index(source, stage, reports_dir, all_results)

    plan["command_results"] = all_results
    plan["succeeded_items"] = list(dict.fromkeys(succeeded))
    plan["failed_items"] = list(dict.fromkeys(failed))
    plan["stdout_log"] = stdout_log if all_results or plan.get("asset_caches") else default_stdout_log
    plan["stderr_log"] = stderr_log if all_results or plan.get("asset_caches") else default_stderr_log
    refresh_animestudio_plan_output_counts(output_root, source, stage, plan)
    return all_results


def build_animestudio_object_index_stage_signature(
    source: str,
    stage_plans: dict[str, dict[str, Any]],
    results: list[CommandResult],
    cli_provenance: dict[str, Any],
    source_fingerprint: dict[str, Any],
) -> dict[str, Any]:
    relevant_items: list[dict[str, Any]] = []
    for stage in sorted(stage_plans):
        plan = stage_plans[stage]
        for item in plan.get("items", []):
            type_spec = item.get("type_spec")
            if (
                stage != "json_by_type"
                or type_spec is None
                or animestudio_type_name(type_spec) not in ANIMESTUDIO_OBJECT_INDEX_TYPES
            ):
                continue
            relevant_items.append(
                {
                    "item_name": item.get("item_name"),
                    "stage_signature": item.get("stage_signature"),
                }
            )
    payload = {
        "source": source,
        "part_schema_version": ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION,
        "merge_contract": ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT,
        "identity": ANIMESTUDIO_OBJECT_INDEX_IDENTITY,
        "external_resolution": ANIMESTUDIO_OBJECT_INDEX_EXTERNAL_RESOLUTION,
        "scalar_policy": ANIMESTUDIO_OBJECT_INDEX_SCALAR_POLICY,
        "cli": cli_provenance,
        "source_fingerprint": {
            key: source_fingerprint.get(key)
            for key in ("files", "bytes", "fingerprint")
        },
        "commands": sorted(result.name for result in results),
        "items": sorted(relevant_items, key=lambda item: str(item.get("item_name") or "")),
    }
    return {"sha256": stable_hash(payload), "payload": payload}


def merge_animestudio_object_index_for_source(
    output_root: Path,
    source: str,
    stage_plans: dict[str, dict[str, Any]],
    cli_provenance: dict[str, Any],
    source_fingerprint: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    results_by_part: dict[str, CommandResult] = {}
    collision_error: str | None = None
    for plan in stage_plans.values():
        for result in plan.get("command_results", []):
            if not result.object_index_jsonl:
                continue
            previous = results_by_part.get(result.object_index_jsonl)
            if previous is not None and previous.name != result.name:
                collision_error = (
                    "object-index part path collision: "
                    f"{result.object_index_jsonl}"
                )
            results_by_part[result.object_index_jsonl] = result
    if not results_by_part:
        return None, None

    results = sorted(results_by_part.values(), key=lambda result: result.name)
    output_dir = animestudio_object_index_dir(output_root, source)
    ensure_dir(output_dir)
    published_summary = output_dir / "summary.json"
    for stale_summary in (published_summary, published_summary.with_name(published_summary.name + ".tmp")):
        if stale_summary.exists():
            stale_summary.unlink()

    try:
        if collision_error is not None:
            raise AnimeStudioObjectIndexMergeError(collision_error)
        failed_names = [result.name for result in results if result.returncode != 0]
        if failed_names:
            raise AnimeStudioObjectIndexMergeError(
                "worker command(s) failed: " + ", ".join(failed_names)
            )
        parts = [Path(result.object_index_jsonl) for result in results if result.object_index_jsonl]
        stage_signature = build_animestudio_object_index_stage_signature(
            source,
            stage_plans,
            results,
            cli_provenance,
            source_fingerprint,
        )
        return (
            merge_animestudio_object_index_parts(
                parts,
                output_dir,
                stage_signature=stage_signature,
            ),
            None,
        )
    except (AnimeStudioObjectIndexMergeError, OSError, ValueError) as exc:
        for name in (
            "objects.jsonl.gz.tmp",
            "schemas.jsonl.gz.tmp",
            "summary.json.tmp",
            ".merge.sqlite3.tmp",
        ):
            temporary = output_dir / name
            if temporary.exists():
                temporary.unlink()
        return (
            {
                "schemaVersion": ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION,
                "mergeContract": ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT,
                "complete": False,
                "inputParts": [Path(path).name for path in sorted(results_by_part)],
                "errors": [str(exc)],
            },
            str(exc),
        )


def validate_animestudio_object_index_cli_provenance(
    provenance: Any,
) -> dict[str, Any]:
    if not isinstance(provenance, dict):
        raise ValueError("published stage signature has no CLI provenance")

    def is_sha256(value: Any) -> bool:
        return bool(
            isinstance(value, str)
            and len(value) == 64
            and all(character in "0123456789abcdef" for character in value.lower())
        )

    def validate_file_signature(value: Any, context: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError(f"published {context} signature is missing")
        name = value.get("name")
        byte_count = value.get("bytes")
        sha256 = value.get("sha256")
        if not isinstance(name, str) or not name:
            raise ValueError(f"published {context} name is missing")
        if isinstance(byte_count, bool) or not isinstance(byte_count, int) or byte_count < 0:
            raise ValueError(f"published {context} byte count is invalid")
        if not is_sha256(sha256):
            raise ValueError(f"published {context} SHA-256 is invalid")
        return {"name": name, "bytes": byte_count, "sha256": sha256.lower()}

    entrypoint = validate_file_signature(provenance.get("entrypoint"), "CLI entrypoint")
    raw_assemblies = provenance.get("implementationAssemblies")
    if not isinstance(raw_assemblies, list) or not raw_assemblies:
        raise ValueError("published CLI implementation assembly provenance is missing")
    assemblies = [
        validate_file_signature(item, "CLI implementation assembly")
        for item in raw_assemblies
    ]
    assembly_names = [item["name"] for item in assemblies]
    if len(set(assembly_names)) != len(assembly_names):
        raise ValueError("published CLI implementation assembly names are duplicated")
    if assembly_names != sorted(assembly_names, key=str.casefold):
        raise ValueError("published CLI implementation assemblies are not canonical")
    missing = sorted(
        ANIMESTUDIO_OBJECT_INDEX_REQUIRED_IMPLEMENTATION_ASSEMBLIES
        - set(assembly_names)
    )
    if missing:
        raise ValueError(
            "published CLI provenance is missing required implementation assemblies: "
            + ", ".join(missing)
        )
    normalized: dict[str, Any] = {
        "entrypoint": entrypoint,
        "implementationAssemblies": assemblies,
    }
    dummy_dlls = provenance.get("dummyDlls")
    if dummy_dlls is not None:
        if not isinstance(dummy_dlls, dict):
            raise ValueError("published DummyDll provenance is invalid")
        for key in ("dll_count", "bytes"):
            value = dummy_dlls.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"published DummyDll {key} is invalid")
        dummy_fingerprint = dummy_dlls.get("fingerprint")
        if not is_sha256(dummy_fingerprint):
            raise ValueError("published DummyDll fingerprint is invalid")
        normalized["dummyDlls"] = {
            "dll_count": dummy_dlls["dll_count"],
            "bytes": dummy_dlls["bytes"],
            "fingerprint": dummy_fingerprint,
        }
    expected_fingerprint = provenance.get("fingerprint")
    actual_fingerprint = stable_hash(normalized)
    if expected_fingerprint != actual_fingerprint:
        raise ValueError("published CLI provenance fingerprint does not match")
    normalized["fingerprint"] = actual_fingerprint
    return normalized


def normalize_animestudio_object_index_source_fingerprint(
    value: Any,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("published stage signature has no source fingerprint")
    files = value.get("files")
    byte_count = value.get("bytes")
    fingerprint = value.get("fingerprint")
    if isinstance(files, bool) or not isinstance(files, int) or files < 0:
        raise ValueError("published source file count is invalid")
    if isinstance(byte_count, bool) or not isinstance(byte_count, int) or byte_count < 0:
        raise ValueError("published source byte count is invalid")
    if (
        not isinstance(fingerprint, str)
        or len(fingerprint) != 64
        or any(character not in "0123456789abcdef" for character in fingerprint.lower())
    ):
        raise ValueError("published source fingerprint is invalid")
    return {"files": files, "bytes": byte_count, "fingerprint": fingerprint}


def load_animestudio_object_index_summary(
    output_root: Path,
    source: str,
    *,
    expected_cli_provenance: dict[str, Any] | None = None,
    expected_source_fingerprint: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    output_dir = animestudio_object_index_dir(output_root, source)
    summary_path = output_dir / "summary.json"
    if not summary_path.is_file():
        return None
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if not isinstance(summary, dict) or summary.get("complete") is not True:
            raise ValueError("published summary is not complete")
        if summary.get("schemaVersion") != ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION:
            raise ValueError("published summary uses an unsupported schema version")
        if summary.get("mergeContract") != ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT:
            raise ValueError("published summary uses an unsupported merge contract")
        stage_signature = summary.get("stageSignature")
        if not isinstance(stage_signature, dict):
            raise ValueError("published summary has no stage signature")
        signature_payload = stage_signature.get("payload")
        signature_hash = stage_signature.get("sha256")
        if not isinstance(signature_payload, dict) or not isinstance(signature_hash, str):
            raise ValueError("published stage signature is malformed")
        if stable_hash(signature_payload) != signature_hash:
            raise ValueError("published stage signature hash does not match")
        if signature_payload.get("source") != source:
            raise ValueError("published stage signature source does not match")
        if signature_payload.get("part_schema_version") != ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION:
            raise ValueError("published stage signature uses an unsupported part schema")
        if signature_payload.get("merge_contract") != ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT:
            raise ValueError("published stage signature uses an unsupported merge contract")
        if signature_payload.get("identity") != ANIMESTUDIO_OBJECT_INDEX_IDENTITY:
            raise ValueError("published stage signature uses an unsupported identity contract")
        if signature_payload.get("external_resolution") != ANIMESTUDIO_OBJECT_INDEX_EXTERNAL_RESOLUTION:
            raise ValueError("published stage signature uses an unsupported external-resolution contract")
        if signature_payload.get("scalar_policy") != ANIMESTUDIO_OBJECT_INDEX_SCALAR_POLICY:
            raise ValueError("published stage signature uses an unsupported scalar policy")
        published_cli = validate_animestudio_object_index_cli_provenance(
            signature_payload.get("cli")
        )
        published_source = normalize_animestudio_object_index_source_fingerprint(
            signature_payload.get("source_fingerprint")
        )
        if expected_cli_provenance is not None:
            current_cli = validate_animestudio_object_index_cli_provenance(
                expected_cli_provenance
            )
            if published_cli != current_cli:
                raise ValueError("published object index was built with different CLI provenance")
        if expected_source_fingerprint is not None:
            current_source = normalize_animestudio_object_index_source_fingerprint(
                expected_source_fingerprint
            )
            if published_source != current_source:
                raise ValueError(
                    "published object index was built from a different source fingerprint; "
                    f"expected={current_source}; actual={published_source}"
                )
        outputs = summary.get("outputs")
        if not isinstance(outputs, dict):
            raise ValueError("published summary has no outputs")
        for output_name in ("objects", "schemas"):
            output = outputs.get(output_name)
            if not isinstance(output, dict):
                raise ValueError(f"published summary has no {output_name} output")
            relative_name = str(output.get("path") or "")
            if not relative_name or Path(relative_name).name != relative_name:
                raise ValueError(f"published {output_name} path is not a local filename")
            output_path = output_dir / relative_name
            if not output_path.is_file():
                raise ValueError(f"published {output_name} output is missing")
            actual_hash = sha256_animestudio_object_index_file(output_path)
            if actual_hash != output.get("sha256"):
                raise ValueError(f"published {output_name} hash does not match")
        return summary
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "schemaVersion": ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION,
            "mergeContract": ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT,
            "complete": False,
            "errors": [str(exc)],
            "summaryPath": str(summary_path),
        }


def summarize_animestudio_source(
    output_root: Path,
    source: str,
    source_report_dir: Path,
    command_results_by_name: dict[str, CommandResult],
    previous_summary: dict[str, Any],
    selected_stages: tuple[str, ...],
    stage_plans: dict[str, dict[str, Any]],
    source_fingerprint: dict[str, Any],
    object_index_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    previous_source = ((previous_summary.get("animestudio") or {}).get("sources") or {}).get(source, {})

    def stage_file_count(stage_name: str) -> int:
        # Output counts are informational only. They are gathered here, once per
        # stage after the run, rather than during planning (the removed cache used
        # to compute them for free). A plan may still carry counts from elsewhere;
        # use those when present, otherwise do a single recursive walk.
        plan = stage_plans.get(stage_name)
        if plan is not None:
            counts = plan.get("item_file_counts")
            if isinstance(counts, dict) and counts:
                return sum(int(value) for value in counts.values())
        return count_animestudio_stage_outputs(output_root, source, stage_name)

    result: dict[str, Any] = {
        "root": str(animestudio_source_root(output_root, source)),
        "source_fingerprint": source_fingerprint,
        "maps": {
            "output_root": str(animestudio_stage_dir(output_root, source, "maps")),
            "file_count": stage_file_count("maps"),
            "returncode": previous_source.get("maps", {}).get("returncode"),
            "stdout_log": previous_source.get("maps", {}).get(
                "stdout_log", str(source_report_dir / f"{source}_animestudio_maps.stdout.log")
            ),
            "stderr_log": previous_source.get("maps", {}).get(
                "stderr_log", str(source_report_dir / f"{source}_animestudio_maps.stderr.log")
            ),
        },
        "convert_by_type": {
            "output_root": str(animestudio_stage_dir(output_root, source, "convert_by_type")),
            "file_count": stage_file_count("convert_by_type"),
            "returncode": previous_source.get("convert_by_type", {}).get("returncode"),
            "stdout_log": previous_source.get("convert_by_type", {}).get(
                "stdout_log", str(source_report_dir / f"{source}_animestudio_convert_by_type.stdout.log")
            ),
            "stderr_log": previous_source.get("convert_by_type", {}).get(
                "stderr_log", str(source_report_dir / f"{source}_animestudio_convert_by_type.stderr.log")
            ),
        },
        "json_by_type": {
            "output_root": str(animestudio_stage_dir(output_root, source, "json_by_type")),
            "file_count": stage_file_count("json_by_type"),
            "returncode": previous_source.get("json_by_type", {}).get("returncode"),
            "stdout_log": previous_source.get("json_by_type", {}).get(
                "stdout_log", str(source_report_dir / f"{source}_animestudio_json_by_type.stdout.log")
            ),
            "stderr_log": previous_source.get("json_by_type", {}).get(
                "stderr_log", str(source_report_dir / f"{source}_animestudio_json_by_type.stderr.log")
            ),
        },
    }
    # The merged summary is a commit marker bound to compressed output hashes.
    # Never revive a prior report entry when the marker is absent or invalid.
    result["object_index"] = object_index_summary
    for stage in ANIMESTUDIO_STAGES:
        current = command_results_by_name.get(f"{source}_animestudio_{stage}")
        plan = stage_plans.get(stage)
        plan_results = plan.get("command_results", []) if plan else []
        previous_stage = previous_source.get(stage, {})
        result[stage]["selected"] = stage in selected_stages
        result[stage]["ran_this_run"] = current is not None or bool(plan_results)
        result[stage]["selected_items"] = plan.get("selected_items", []) if plan else previous_stage.get("selected_items", [])
        result[stage]["cached_items"] = plan.get("cached_items", []) if plan else previous_stage.get("cached_items", [])
        result[stage]["run_items"] = plan.get("run_items", []) if plan else previous_stage.get("run_items", [])
        result[stage]["succeeded_items"] = plan.get("succeeded_items", []) if plan else previous_stage.get("succeeded_items", [])
        result[stage]["failed_items"] = plan.get("failed_items", []) if plan else previous_stage.get("failed_items", [])
        result[stage]["forced_refresh_items"] = (
            plan.get("forced_refresh_items", []) if plan else previous_stage.get("forced_refresh_items", [])
        )
        result[stage]["item_file_counts"] = plan.get("item_file_counts", {}) if plan else previous_stage.get("item_file_counts", {})
        result[stage]["item_marker_file_counts"] = (
            plan.get("item_marker_file_counts", {})
            if plan
            else previous_stage.get("item_marker_file_counts", {})
        )
        marker_counts = result[stage]["item_marker_file_counts"]
        if isinstance(marker_counts, dict):
            result[stage]["marker_file_count"] = sum(
                int(value) for value in marker_counts.values()
            )
            file_counts = result[stage]["item_file_counts"]
            total_files = sum(int(value) for value in file_counts.values()) if isinstance(file_counts, dict) else 0
            result[stage]["marker_file_ratio"] = (
                result[stage]["marker_file_count"] / total_files
                if total_files
                else 0.0
            )
        result[stage]["cache_state"] = plan.get("cache_state") if plan else previous_stage.get("cache_state")
        if plan and plan.get("stage_merge"):
            result[stage]["stage_merge"] = plan["stage_merge"]
        elif previous_stage.get("stage_merge"):
            result[stage]["stage_merge"] = previous_stage["stage_merge"]
        if plan and plan.get("asset_caches"):
            result[stage]["asset_caches"] = plan["asset_caches"]
        elif previous_stage.get("asset_caches"):
            result[stage]["asset_caches"] = previous_stage["asset_caches"]
        if plan and plan.get("asset_cache"):
            result[stage]["asset_cache"] = plan["asset_cache"]
        elif previous_stage.get("asset_cache"):
            result[stage]["asset_cache"] = previous_stage["asset_cache"]
        if current is not None:
            result[stage]["returncode"] = current.returncode
            result[stage]["stdout_log"] = current.stdout_log
            result[stage]["stderr_log"] = current.stderr_log
        elif plan_results:
            result[stage]["returncode"] = (
                0
                if all(item.returncode == 0 for item in plan_results) and not plan.get("failed_items")
                else 1
            )
            result[stage]["stdout_log"] = plan.get("stdout_log", result[stage].get("stdout_log"))
            result[stage]["stderr_log"] = plan.get("stderr_log", result[stage].get("stderr_log"))
        elif plan and plan.get("stdout_log"):
            result[stage]["returncode"] = 0 if not plan.get("failed_items") else 1
            result[stage]["stdout_log"] = plan.get("stdout_log", result[stage].get("stdout_log"))
            result[stage]["stderr_log"] = plan.get("stderr_log", result[stage].get("stderr_log"))
            result[stage]["ran_this_run"] = True
        if plan_results:
            result[stage]["runs"] = [asdict(item) for item in plan_results]
            result[stage]["log_issues"] = merge_animestudio_log_issues(plan_results)
        else:
            result[stage]["log_issues"] = summarize_animestudio_log_issues(
                result[stage].get("stdout_log"),
                result[stage].get("stderr_log"),
            )
    result["total_files"] = sum(item["file_count"] for item in result.values() if isinstance(item, dict) and "file_count" in item)
    return result


def build_failed_decode_text(
    structured_failures: dict[str, list[dict[str, str]]],
    raw_failures: dict[str, list[dict[str, Any]]],
    sources: tuple[str, ...],
) -> list[str]:
    lines: list[str] = []
    for source in sources:
        sf = structured_failures.get(source, [])
        rf = raw_failures.get(source, [])
        if not sf and not rf:
            continue
        lines.append(f"[{source}]")
        for item in sf:
            lines.append(f"structured\t{item['file']}\t{item['reason']}")
        for item in rf:
            file_name = item.get("file") or "<chunk>"
            chunk = item.get("chunk") or "-"
            lines.append(f"raw_vfs\t{chunk}\t{file_name}\t{item['reason']}")
        lines.append("")
    return lines


def build_manifest_missing_text(
    structured_manifest: dict[str, list[dict[str, str]]],
    raw_manifest_chunks: dict[str, list[dict[str, Any]]],
    sources: tuple[str, ...],
) -> list[str]:
    lines: list[str] = []
    for source in sources:
        structured_count = len(structured_manifest.get(source, []))
        raw_chunks = raw_manifest_chunks.get(source, [])
        if structured_count == 0 and not raw_chunks:
            continue
        lines.append(f"[{source}]")
        if structured_count:
            lines.append(f"structured_manifest_reference_count\t{structured_count}")
        for item in raw_chunks:
            lines.append(
                "raw_vfs_missing_chunk"
                f"\t{item['block']}"
                f"\t{item['chunk']}"
                f"\treferenced_files={item['referenced_file_count']}"
                f"\t{item['reason']}"
            )
        lines.append("")
    return lines


def should_build_vfs_indexes(*, skip_vfs_index: bool, skip_animestudio: bool) -> bool:
    """Overlay identity needs fresh indexes for every AnimeStudio scope."""
    return not skip_vfs_index and not skip_animestudio


def main() -> int:
    args = parse_args()
    game_root = args.game_root.resolve()
    output_root = args.output.resolve()
    if args.structured_incremental_manifest and args.report_only:
        raise SystemExit("--structured-incremental-manifest cannot be used with --report-only")
    v1_folders = [name for name in LAYOUT_V1_FOLDERS if (output_root / name).exists()]
    if v1_folders:
        raise SystemExit(
            f"{output_root} still has layout-v1 folders {v1_folders}. "
            f"Run: python -m scripts.game_data.extraction.migrate_export_layout --export-root \"{output_root}\""
        )
    reports_root = ensure_dir(DEFAULT_REPORTS.resolve())
    report_run_id = current_report_run_id()
    reports_runs_root = ensure_dir(reports_root / "runs")
    reports_dir = ensure_dir(reports_runs_root / report_run_id)
    # Command output is parsed by the exporter, so it is a build intermediate.
    # Human-readable summaries remain diagnostic outputs in reports/.
    command_logs_dir = ensure_dir(ExportLayout(output_root).work_dir / "command_logs" / report_run_id)
    structured_dumper = args.structured_dumper.resolve()
    animestudio = args.animestudio.resolve()
    selected_sources = ordered_unique(args.sources)
    selected_animestudio_stages = ordered_unique(args.animestudio_stages)
    animestudio_object_index_requested = bool(args.animestudio_object_index)
    extraction: ExtractionScope = args.extraction
    animestudio_object_index_enabled = animestudio_object_index_is_enabled(
        animestudio_object_index_requested,
        extraction,
        bool(args.skip_animestudio),
    )
    managed_reference_diagnostics_enabled = bool(args.animestudio_managed_reference_diagnostics)
    managed_reference_diagnostic_types = tuple(
        ordered_unique(args.animestudio_managed_reference_diagnostic_type)
    )
    managed_reference_diagnostics_include_exact_matches = bool(
        args.animestudio_managed_reference_diagnostics_include_exact_matches
    )
    if managed_reference_diagnostic_types and not managed_reference_diagnostics_enabled:
        raise SystemExit(
            "--animestudio-managed-reference-diagnostic-type requires "
            "--animestudio-managed-reference-diagnostics"
        )
    if (
        managed_reference_diagnostics_include_exact_matches
        and not managed_reference_diagnostics_enabled
    ):
        raise SystemExit(
            "--animestudio-managed-reference-diagnostics-include-exact-matches requires "
            "--animestudio-managed-reference-diagnostics"
        )
    if (
        managed_reference_diagnostics_include_exact_matches
        and not managed_reference_diagnostic_types
    ):
        raise SystemExit(
            "--animestudio-managed-reference-diagnostics-include-exact-matches requires "
            "at least one --animestudio-managed-reference-diagnostic-type"
        )
    if managed_reference_diagnostics_enabled and (
        args.skip_animestudio or "MonoBehaviour" not in extraction.json_types
    ):
        raise SystemExit(
            "--animestudio-managed-reference-diagnostics requires a MonoBehaviour JSON export"
        )
    if args.sprite_images and (args.skip_animestudio or SPRITE_TYPE not in extraction.convert_types):
        raise SystemExit("--sprite-images requires Sprite among the Convert classes")
    structured_dump_plan = structured_dump_steps(extraction.structured_blocks)
    stage_options = animestudio_stage_options(extraction)
    # Overlay skip lists need both layers' indexes even for Story-only exports.
    # A first-time Story export has no cached indexes to reuse. noddy55168
    # reported this and proposed the fix in
    # https://github.com/Variante/endfield_research_kit/pull/6.
    vfs_index_enabled = should_build_vfs_indexes(
        skip_vfs_index=args.skip_vfs_index,
        skip_animestudio=args.skip_animestudio,
    )
    webui_texture_name_filter: Path | None = None
    webui_texture_name_filter_signature: dict[str, Any] | None = None
    if not args.skip_animestudio and extraction.webui_textures_only:
        webui_texture_name_filter, webui_texture_name_filter_signature = write_webui_texture_name_filter(output_root)
    if args.animestudio_jobs < 1:
        raise SystemExit("--asset-jobs must be at least 1")
    if args.animestudio_shards < 0:
        raise SystemExit("--animestudio-shards must be 0 or greater")
    animestudio_jobs = args.animestudio_jobs

    if not game_root.exists():
        raise SystemExit(f"Game root not found: {game_root}")
    uses_unity_model_dependencies = not args.skip_animestudio and bool(MODEL_TYPES & set(extraction.convert_types))
    unity_model_dependencies = builtin_inputs(game_root) if uses_unity_model_dependencies else []
    if not structured_dumper.exists() and (not args.skip_structured or vfs_index_enabled):
        raise SystemExit(f"structured dumper not found: {structured_dumper}")
    if not animestudio.exists() and not args.skip_animestudio:
        raise SystemExit(f"AnimeStudio CLI not found: {animestudio}")
    if args.skip_animestudio:
        animestudio_dummy_dlls = None
        animestudio_dummy_dll_source = None
    else:
        animestudio_dummy_dlls, animestudio_dummy_dll_source = resolve_animestudio_dummy_dlls(
            args.animestudio_dummy_dlls,
            game_root,
        )
    animestudio_mono_behaviour_type_tree_priority = animestudio_cli_type_tree_priority(
        args.animestudio_mono_behaviour_type_tree_priority
    )
    # The converter's own identity. Both the object index and the cross-run
    # asset cache need it, so it is hashed once here and shared.
    animestudio_asset_cache_enabled = not (
        args.skip_animestudio or args.animestudio_no_asset_cache
    )
    animestudio_cli_signature: dict[str, Any] | None = None
    animestudio_dummy_dll_signature: dict[str, Any] | None = None
    if animestudio_object_index_enabled or animestudio_asset_cache_enabled:
        animestudio_cli_signature = build_animestudio_object_index_cli_provenance(
            animestudio
        )
        animestudio_dummy_dll_signature = compact_dummy_dll_signature(
            build_dummy_dll_signature(animestudio_dummy_dlls)
        )
    accepted_cli_signatures = tuple(
        load_accepted_animestudio_cli_signature(path) for path in args.animestudio_accept_cli_signature
    )
    for path, accepted in zip(args.animestudio_accept_cli_signature, accepted_cli_signatures):
        log(f"  accepting records of AnimeStudio build {accepted.get('fingerprint')} from {path}")
    # Finished non-sharded calls are reused on a rerun under the same gates
    # as the asset cache (see animestudio_stage_ledger.py).
    animestudio_stage_ledger = StageLedger.open(
        animestudio_work_dir(output_root),
        enabled=animestudio_asset_cache_enabled and not args.report_only,
    )
    animestudio_object_index_cli_provenance: dict[str, Any] = {}
    if animestudio_object_index_enabled:
        animestudio_object_index_cli_provenance = dict(animestudio_cli_signature or {})
        if animestudio_dummy_dll_signature is not None:
            animestudio_object_index_cli_provenance["dummyDlls"] = dict(
                animestudio_dummy_dll_signature
            )
            animestudio_object_index_cli_provenance["fingerprint"] = stable_hash(
                {
                    key: value
                    for key, value in animestudio_object_index_cli_provenance.items()
                    if key != "fingerprint"
                }
            )
    # "no dummy DLLs" is itself a fact the cache key has to carry, so the cache
    # evidence is always a dict even when none were resolved.
    animestudio_asset_cache_dummy_evidence = animestudio_dummy_dll_signature or {
        "dll_count": 0,
        "bytes": 0,
        "fingerprint": None,
    }
    if args.skip_animestudio:
        animestudio_stage_merge_feature = {
            "contract": "secondary_export_v1",
            "requested_mode": args.animestudio_stage_merge_mode,
            "effective_mode": "disabled",
            "primary_stage": ANIMESTUDIO_STAGE_MERGE_PRIMARY_STAGE,
            "secondary_stage": ANIMESTUDIO_STAGE_MERGE_SECONDARY_STAGE,
            "flags": dict(ANIMESTUDIO_SECONDARY_EXPORT_FLAGS),
            "supported": False,
            "probed": False,
            "reason": "AnimeStudio export is skipped",
        }
    else:
        animestudio_stage_merge_feature = detect_animestudio_stage_merge_feature(
            animestudio,
            args.animestudio_stage_merge_mode,
        )

    ensure_dir(output_root)
    log("starting full export")
    log(f"  game root: {game_root}")
    log(f"  output root: {output_root}")
    log(f"  reports root: {reports_root}")
    log(f"  reports run id: {report_run_id}")
    log(f"  reports run dir: {reports_dir}")
    log(f"  selected sources: {', '.join(selected_sources)}")
    log(f"  structured export: {'disabled' if args.skip_structured else 'enabled'}")
    if not args.skip_structured:
        log(f"  structured blocks: {', '.join(extraction.structured_blocks)}")
        log(f"  structured dump plan: {describe_structured_dump_steps(structured_dump_plan)}")
    log(f"  vfs index: {'enabled' if vfs_index_enabled else 'disabled'}")
    log("  raw vfs export: disabled")
    log(f"  animestudio export: {'disabled' if args.skip_animestudio else 'enabled'}")
    log(f"  animestudio JSON classes: {', '.join(extraction.json_classes) or 'none'}")
    log(
        "  animestudio Convert classes: "
        f"{', '.join(extraction.convert_classes) or 'none'}"
        f"{' (WebUI-referenced Texture2D names only)' if extraction.webui_textures_only else ''}"
    )
    log(f"  animestudio stages: {', '.join(selected_animestudio_stages)}")
    log(f"  animestudio type job mode: {args.animestudio_type_job_mode}")
    log(f"  animestudio broad json jobs: {args.animestudio_broad_json_jobs}")
    log(
        "  animestudio stage merge mode: "
        f"{args.animestudio_stage_merge_mode} "
        f"(effective: {animestudio_stage_merge_feature.get('effective_mode')})"
    )
    if animestudio_stage_merge_feature.get("missing_flags") and args.animestudio_stage_merge_mode == "aggressive":
        log(
            "  animestudio stage merge disabled; missing CLI flags: "
            f"{', '.join(animestudio_stage_merge_feature.get('missing_flags') or [])}"
        )
    log(f"  animestudio jobs: {animestudio_jobs}")
    log(
        "  animestudio asset shards: "
        f"{args.animestudio_shards if args.animestudio_shards else f'auto ({animestudio_jobs})'}"
    )
    log(
        "  animestudio asset cache: "
        + (
            "enabled (per-asset Hash + CLI + options + source fingerprint)"
            if animestudio_asset_cache_enabled
            else "disabled (--animestudio-no-asset-cache; every asset re-exports)"
        )
    )
    log(f"  animestudio MonoBehaviour TypeTree priority: {animestudio_mono_behaviour_type_tree_priority}")
    log(
        "  animestudio original-data object index: "
        f"{'enabled' if animestudio_object_index_enabled else 'disabled'}"
    )
    log(
        "  animestudio managed-reference diagnostics: "
        f"{'enabled' if managed_reference_diagnostics_enabled else 'disabled'}"
    )
    if managed_reference_diagnostics_enabled:
        log(
            "  animestudio managed-reference diagnostic types: "
            + (", ".join(managed_reference_diagnostic_types) or "all partial managed references")
        )
        log(
            "  animestudio managed-reference include exact matches: "
            f"{'enabled' if managed_reference_diagnostics_include_exact_matches else 'disabled'}"
        )
    if animestudio_object_index_requested and not animestudio_object_index_enabled:
        log(
            "  animestudio object index ignored: no MonoBehaviour or PlayableDirector "
            "JSON is exported, so the Story object index cannot be replaced"
        )
    if webui_texture_name_filter is not None and webui_texture_name_filter_signature is not None:
        log(
            f"  animestudio WebUI texture filter: {webui_texture_name_filter} "
            f"({webui_texture_name_filter_signature.get('pattern_count', 0)} patterns)"
        )
    if animestudio_dummy_dlls:
        log(f"  animestudio dummy dlls: {animestudio_dummy_dlls} ({animestudio_dummy_dll_source})")
    else:
        log("  animestudio dummy dlls: not configured")
        if animestudio_mono_behaviour_type_tree_priority == "ScriptFirst":
            log("  warning: script-first requested without DummyDlls; AnimeStudio will use serialized fallback behavior")
    log("  source inventory: disabled")
    log(f"  report-only mode: {'enabled' if args.report_only else 'disabled'}")
    previous_summary_path = ExportLayout(output_root).export_summary_path
    previous_summary = load_previous_summary(previous_summary_path)

    source_sizes = collect_source_sizes(game_root, selected_sources)
    for source in selected_sources:
        info = source_sizes[source]
        log(
            f"source size {source}: files={info['files']} "
            f"bytes={info['bytes']} gb={info['gigabytes']}"
        )
    structured_incremental_manifest: dict[str, Any] | None = None
    if args.structured_incremental_manifest:
        try:
            structured_incremental_manifest = load_structured_incremental_manifest(
                args.structured_incremental_manifest.resolve(),
                game_root=game_root,
                output_root=output_root,
                selected_sources=selected_sources,
                current_source_sizes=source_sizes,
                structured_dump_mode=args.structured_dump_mode,
            )
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        log(
            "  structured export: local changed-only files already applied; "
            "validated exact current source fingerprints"
        )
    inventory_summary: dict[str, Any] | None = None
    if previous_summary.get("inventory"):
        inventory_summary = previous_summary["inventory"]
        log("reusing previous inventory summary")

    command_results: list[CommandResult] = []
    command_results_by_name: dict[str, CommandResult] = {}
    vfs_index_summary: dict[str, Any] = dict(previous_summary.get("vfs_index") or {})
    structured_summary: dict[str, Any] = (
        dict(previous_summary.get("structured") or {})
        if structured_incremental_manifest is not None
        else {}
    )
    raw_summary: dict[str, Any] = {}
    structured_failures_by_source: dict[str, list[dict[str, str]]] = {}
    structured_manifest_by_source: dict[str, list[dict[str, str]]] = {}
    raw_failures_by_source: dict[str, list[dict[str, Any]]] = {}
    raw_manifest_chunks_by_source: dict[str, list[dict[str, Any]]] = {}
    animestudio_summary: dict[str, Any] = {
        "enabled": not args.skip_animestudio,
        "exe": str(animestudio),
        "exe_signature": animestudio_cli_signature,
        "dummy_dlls": str(animestudio_dummy_dlls) if animestudio_dummy_dlls else None,
        "dummy_dlls_source": animestudio_dummy_dll_source,
        "dummy_dll_signature": animestudio_dummy_dll_signature,
        "game": ANIMESTUDIO_GAME,
        "json_types": list(extraction.json_classes),
        "convert_types": list(extraction.convert_classes),
        "webui_textures_only": extraction.webui_textures_only,
        "webui_texture_name_filter": str(webui_texture_name_filter) if webui_texture_name_filter else None,
        "webui_texture_name_filter_signature": webui_texture_name_filter_signature,
        "mono_behaviour_type_tree_priority": animestudio_mono_behaviour_type_tree_priority,
        "object_index_requested": animestudio_object_index_requested,
        "object_index_enabled": animestudio_object_index_enabled,
        "object_index_merge_contract": ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT,
        "managed_reference_diagnostics_enabled": managed_reference_diagnostics_enabled,
        "managed_reference_diagnostic_types": list(managed_reference_diagnostic_types),
        "managed_reference_diagnostics_include_exact_matches": (
            managed_reference_diagnostics_include_exact_matches
        ),
        "jobs": animestudio_jobs,
        "type_job_mode": args.animestudio_type_job_mode,
        "stage_merge_mode": args.animestudio_stage_merge_mode,
        "stage_merge_feature": animestudio_stage_merge_feature,
        "stage_merge_attempts": [],
        "asset_shards": args.animestudio_shards,
        "asset_cache_enabled": animestudio_asset_cache_enabled,
        "asset_cache_opt_out": bool(args.animestudio_no_asset_cache),
        "asset_cache_schema_version": ANIMESTUDIO_ASSET_CACHE_SCHEMA_VERSION,
        "sources_selected": list(selected_sources),
        "stages_selected": list(selected_animestudio_stages),
        "sources": {},
    }
    reuse_incremental_extraction = bool(structured_incremental_manifest is not None and args.skip_animestudio)
    if reuse_incremental_extraction:
        raw_summary = dict(previous_summary.get("raw_vfs") or {})
        animestudio_summary = dict(previous_summary.get("animestudio") or animestudio_summary)
        animestudio_summary["reused_without_export"] = True

    if not args.report_only:
        # Readers refuse the root until finish_write below, so a failed or
        # interrupted export is never read as complete.
        ExportLayout(output_root).begin_write(producer="export_full_from_game")
    # Every installed layer's VFS catalogue is indexed before any export, even
    # in a run that exports only some layers: the base layer's export must skip
    # the bundles the newer manifest replaced, and game/ is always the newest
    # layer's view.
    installed_layers = tuple(
        layer for layer in INSTALLED_LAYERS if (game_root / layer / "VFS").is_dir()
    )
    cache_source_sizes = dict(source_sizes)
    missing_cache_layers = tuple(layer for layer in installed_layers if layer not in cache_source_sizes)
    if missing_cache_layers:
        cache_source_sizes.update(collect_source_sizes(game_root, missing_cache_layers))
    for source in installed_layers:
        source_root = game_root / source
        source_report_dir = ensure_dir(command_logs_dir / source)
        current_vfs_index_paths = [
            vfs_index_path(output_root, source, block_name)
            for block_name, _cli_block_name in VFS_INDEX_BLOCKS
        ]
        if vfs_index_enabled and not args.report_only:
            for block_name, cli_block_name in VFS_INDEX_BLOCKS:
                current_vfs_index_path = vfs_index_path(output_root, source, block_name)
                log(f"  vfs {block_name} index path: {current_vfs_index_path}")
                cmd = [
                    str(structured_dumper),
                    "vfs-index",
                    "-s",
                    str(source_root),
                    "-o",
                    str(current_vfs_index_path),
                    "-b",
                    cli_block_name,
                ]
                fallback_source = "Persistent" if source == "StreamingAssets" else "StreamingAssets"
                fallback_root = game_root / fallback_source
                if fallback_root.exists():
                    cmd.extend(["--fallback-assets", str(fallback_root)])
                result = run_logged_command(vfs_index_command_name(source, block_name), cmd, ROOT, source_report_dir)
                command_results.append(result)
                command_results_by_name[result.name] = result
                if result.returncode != 0:
                    return report_vfs_index_failure(
                        game_root=game_root, output_root=output_root,
                        reports_root=reports_root, reports_dir=reports_dir,
                        run_id=report_run_id, sources=list(selected_sources),
                        source_sizes=source_sizes, commands=command_results,
                    )

        if vfs_index_enabled or any(path.exists() for path in current_vfs_index_paths):
            vfs_index_summary[source] = summarize_vfs_indexes(output_root, source, command_results_by_name)
            if vfs_index_summary[source].get("exists"):
                log(
                    f"  vfs index summary {source}: "
                    f"files={vfs_index_summary[source].get('file_count')} "
                    f"chunks={vfs_index_summary[source].get('chunk_count')} "
                    f"missing_chunks={vfs_index_summary[source].get('missing_chunk_count')}"
                )


    structured_dump_layer = effective_structured_layer(game_root, installed_layers)
    log(f"structured dump layer (effective VFS view): {structured_dump_layer}")
    ANIMESTUDIO_SKIP_SOURCES_FILES.clear()
    overlay_skip_signatures: dict[str, str] = {}
    if not args.skip_animestudio and not args.report_only:
        ANIMESTUDIO_SKIP_SOURCES_FILES.update(
            write_overlay_skip_lists(output_root, installed_layers, overlay_skip_signatures)
        )

    def animestudio_common_stage_options(source: str, stage: str) -> dict[str, Any]:
        options = dict(stage_options[stage])
        options["mono_behaviour_type_tree_priority"] = animestudio_mono_behaviour_type_tree_priority
        options["object_index_enabled"] = animestudio_object_index_enabled
        options["managed_reference_diagnostics_enabled"] = (
            managed_reference_diagnostics_enabled and stage == "json_by_type"
        )
        options["managed_reference_diagnostic_types"] = managed_reference_diagnostic_types
        options["managed_reference_diagnostics_include_exact_matches"] = (
            managed_reference_diagnostics_include_exact_matches
        )
        options["asset_cache_enabled"] = animestudio_asset_cache_enabled
        options["unity_dependencies"] = unity_model_dependencies
        options["sprite_images"] = bool(args.sprite_images)
        options["overlay_skip_sha256"] = overlay_skip_signatures.get(source)
        options["asset_shards"] = args.animestudio_shards
        if stage == "maps":
            options["map_name"] = f"endfield_{source.lower()}_assets"
        return options

    def plan_layer_animestudio_stage(source: str, stage: str, options: dict[str, Any]) -> dict[str, Any]:
        return plan_animestudio_stage(
            source=source,
            output_root=output_root,
            stage=stage,
            options=options,
            cli_signature=animestudio_cli_signature,
            accepted_cli_signatures=accepted_cli_signatures,
            dummy_dll_signature=animestudio_asset_cache_dummy_evidence,
            source_fingerprint=animestudio_cache_source_fingerprint(
                source, cache_source_sizes, overlay_skip_signatures.get(source),
            ),
        )

    # Each layer's export loads the other layer's CAB map as its fallback
    # (`--fallback_cab_map`), so every installed layer's map must describe
    # this build before any layer exports. Building them inside the
    # per-layer loop left StreamingAssets reading the previous build's
    # Persistent map, whose chunks a client update had deleted. The loop
    # below reuses these plans instead of running maps again.
    maps_prepass_plans: dict[str, dict[str, Any]] = {}
    if (
        not args.skip_animestudio
        and not args.report_only
        and "maps" in selected_animestudio_stages
    ):
        with AnimeStudioCallPool(animestudio_jobs) as maps_call_pool:
            for source in installed_layers:
                maps_plan = plan_layer_animestudio_stage(
                    source, "maps", animestudio_common_stage_options(source, "maps")
                )
                maps_prepass_plans[source] = maps_plan
                if not maps_plan["should_run"]:
                    log(f"  animestudio maps pre-pass {source}: cache hit")
                    continue
                log(f"  animestudio maps pre-pass {source}: running {', '.join(maps_plan['run_items'])}")
                maps_results = run_animestudio_stage_plan(
                    source=source,
                    input_root=game_root / source,
                    output_root=output_root,
                    reports_dir=ensure_dir(command_logs_dir / source),
                    animestudio_exe=animestudio,
                    animestudio_dummy_dlls=animestudio_dummy_dlls,
                    stage="maps",
                    plan=maps_plan,
                    jobs=animestudio_jobs,
                    type_job_mode=args.animestudio_type_job_mode,
                    object_index_enabled=animestudio_object_index_enabled,
                    call_pool=maps_call_pool,
                    broad_json_jobs=args.animestudio_broad_json_jobs,
                    ledger=animestudio_stage_ledger,
                )
                command_results.extend(maps_results)
                for result in maps_results:
                    command_results_by_name[result.name] = result
                if maps_plan.get("succeeded_items"):
                    write_animestudio_report_only_asset_statuses(
                        output_root=output_root,
                        source=source,
                        stage="maps",
                        plan=maps_plan,
                        item_names=set(maps_plan["succeeded_items"]),
                        skip_existing_types=True,
                    )
                refresh_animestudio_plan_output_counts(output_root, source, "maps", maps_plan)

    # Set when this run dumps the effective layer; only then is its staging
    # current enough to publish into game/.
    structured_dumped_this_run = False
    # Per-layer Unity types whose stage item finished (ran or reused a valid
    # cache) in this run, and every stage item that failed. Publishing uses
    # these, not the mere presence of a staging folder.
    unity_types_completed: dict[str, set[str]] = {}
    unity_stage_failures: list[str] = []
    for source in selected_sources:
        source_root = game_root / source
        source_report_dir = ensure_dir(command_logs_dir / source)
        source_structured_dump_plan = structured_dump_steps_for_source(structured_dump_plan, source)
        log(f"processing source {source}")
        log(f"  source root: {source_root}")
        log(f"  source reports: {source_report_dir}")

        if not args.skip_structured and not args.report_only and source == structured_dump_layer:
            structured_dumped_this_run = True
            structured_out = reset_structured_output_dir(output_root, source)
            log(f"  structured output dir: {structured_out}")
            fallback_source = "Persistent" if source == "StreamingAssets" else "StreamingAssets"
            fallback_root = game_root / fallback_source
            if fallback_root is not None and fallback_root.exists():
                log(f"  using fallback assets from {fallback_root}")
            for step in source_structured_dump_plan:
                command_name = structured_dump_command_name(source, step, len(source_structured_dump_plan))
                cmd = [str(structured_dumper), "dump", "-s", str(source_root), "-o", str(structured_out)]
                if "json-data" in (step.get("block_types") or ()):
                    cmd.extend(["--packed-game-store", str(structured_out / "packed_game_files.sqlite")])
                for block_type in step.get("block_types") or ():
                    cmd.extend(["-b", str(block_type)])
                for file_regex in step.get("file_regexes") or ():
                    cmd.extend(["--file-regex", str(file_regex)])
                if fallback_root is not None and fallback_root.exists():
                    cmd.extend(["--fallback-assets", str(fallback_root)])
                result = run_logged_command(command_name, cmd, ROOT, source_report_dir)
                command_results.append(result)
                command_results_by_name[result.name] = result

        if not args.skip_structured and source == structured_dump_layer:
            previous_structured = (previous_summary.get("structured") or {}).get(source, {})
            structured_steps: list[dict[str, Any]] = []
            stdout_parts: list[str] = []
            stderr_parts: list[str] = []
            returncodes: list[int] = []
            for step in source_structured_dump_plan:
                command_name = structured_dump_command_name(source, step, len(source_structured_dump_plan))
                stdout_log = source_report_dir / f"{command_name}.stdout.log"
                stderr_log = source_report_dir / f"{command_name}.stderr.log"
                stdout_text = stdout_log.read_text(encoding="utf-8") if stdout_log.exists() else ""
                stderr_text = stderr_log.read_text(encoding="utf-8") if stderr_log.exists() else ""
                stdout_parts.append(stdout_text)
                stderr_parts.append(stderr_text)
                current_structured_step = command_results_by_name.get(command_name)
                if current_structured_step is not None:
                    returncodes.append(current_structured_step.returncode)
                structured_steps.append(
                    {
                        "name": step["name"],
                        "command_name": command_name,
                        "returncode": current_structured_step.returncode if current_structured_step is not None else None,
                        "block_types": list(step.get("block_types") or ["all"]),
                        "file_regexes": list(step.get("file_regexes") or ()),
                        "warning_failure_count": parse_warning_failure_count(stdout_text),
                        "stdout_log": str(stdout_log),
                        "stderr_log": str(stderr_log),
                    }
                )
            stderr_text = "\n".join(part for part in stderr_parts if part)
            stdout_text = "\n".join(part for part in stdout_parts if part)
            all_failures = parse_structured_failures(stderr_text)
            actual_failures, manifest_only = split_structured_failures(source, all_failures)
            structured_failures_by_source[source] = actual_failures
            structured_manifest_by_source[source] = manifest_only
            current_structured_returncode = next((code for code in returncodes if code != 0), returncodes[-1] if returncodes else None)
            structured_summary[source] = {
                "output_root": str(
                    structured_output_dir(output_root, source)
                    if returncodes
                    else resolve_existing_structured_output_dir(output_root, source)
                ),
                "returncode": (
                    current_structured_returncode if current_structured_returncode is not None else previous_structured.get("returncode")
                ),
                "dump_mode": args.structured_dump_mode or ("custom" if args.structured is not None else "focused"),
                "blocks": list(extraction.structured_blocks),
                "dump_plan": describe_structured_dump_steps(source_structured_dump_plan),
                "steps": structured_steps,
                "block_types": sorted(
                    {str(block_type) for step in structured_steps for block_type in step.get("block_types", [])}
                ),
                "warning_failure_count": sum(int(step.get("warning_failure_count") or 0) for step in structured_steps),
                "actual_failure_count": len(actual_failures),
                "manifest_reference_count": len(manifest_only),
                "stdout_log": "; ".join(step["stdout_log"] for step in structured_steps),
                "stderr_log": "; ".join(step["stderr_log"] for step in structured_steps),
            }
            log(
                f"  structured summary {source}: "
                f"actual_failures={structured_summary[source]['actual_failure_count']} "
                f"manifest_refs={structured_summary[source]['manifest_reference_count']} "
                f"warnings={structured_summary[source]['warning_failure_count']}"
            )

        animestudio_stage_plans: dict[str, dict[str, Any]] = {}
        animestudio_object_index_summary: dict[str, Any] | None = None
        if not args.skip_animestudio:
            log(f"  animestudio broad export root: {animestudio_source_root(output_root, source)}")
            for stage in selected_animestudio_stages:
                options = animestudio_common_stage_options(source, stage)
                if (
                    stage == "json_by_type"
                    and args.animestudio_story_monobehaviour_names
                ):
                    options["story_monobehaviour_names"] = (
                        args.animestudio_story_monobehaviour_names
                    )
                if (
                    stage == "json_by_type"
                    and not options.get("asset_map_filter")
                    and not args.no_animestudio_json_map_filter
                ):
                    json_map_path = (
                        animestudio_stage_dir(output_root, source, "maps")
                        / f"endfield_{source.lower()}_assets.map"
                    )
                    if json_map_path.exists() or "maps" in selected_animestudio_stages:
                        options["json_map_filter_map"] = str(json_map_path)
                    else:
                        log(
                            f"  animestudio json map filter for {source}: missing {json_map_path}; "
                            "keeping broad type loads"
                        )
                if options.get("asset_map_filter"):
                    map_path = animestudio_stage_dir(output_root, source, "maps") / f"endfield_{source.lower()}_assets.map"
                    if not map_path.exists() and "maps" not in selected_animestudio_stages and not args.report_only:
                        raise SystemExit(
                            "Map-filtered AnimeStudio asset export requires an asset map. "
                            f"Include `maps` in --animestudio-stages before this stage. Missing: {map_path}"
                        )
                    options["map_op"] = "AssetMap,Load"
                    options["map_type"] = "MessagePack"
                    options["map_name"] = str(map_path)
                    if options.get("webui_asset_filter"):
                        options["names"] = str(webui_texture_name_filter) if webui_texture_name_filter else None
                        options["webui_asset_filter_signature"] = webui_texture_name_filter_signature
                plan = (
                    maps_prepass_plans[source]
                    if stage == "maps" and source in maps_prepass_plans
                    else plan_layer_animestudio_stage(source, stage, options)
                )
                animestudio_stage_plans[stage] = plan
                log(
                    f"  animestudio stage plan {stage}: "
                    f"selected={len(plan['selected_items'])} "
                    f"cached={len(plan['cached_items'])} "
                    f"run={len(plan['run_items'])} "
                    f"state={plan['cache_state']}"
                )
                if plan["forced_refresh_items"]:
                    log(f"    forced refresh: {', '.join(plan['forced_refresh_items'])}")
                if plan["cached_items"]:
                    log(f"    cache hits: {', '.join(plan['cached_items'])}")
                if plan["run_items"]:
                    log(f"    pending items: {', '.join(plan['run_items'])}")

            carrier_refresh_will_run = (
                not args.report_only
                and animestudio_object_index_plan_is_relevant(
                    animestudio_stage_plans
                )
            )
            if carrier_refresh_will_run:
                invalidate_animestudio_object_index_commit_marker(
                    output_root,
                    source,
                )
                animestudio_object_index_summary = {
                    "schemaVersion": ANIMESTUDIO_OBJECT_INDEX_PART_SCHEMA_VERSION,
                    "mergeContract": ANIMESTUDIO_OBJECT_INDEX_MERGE_CONTRACT,
                    "enabled": animestudio_object_index_enabled,
                    "complete": False,
                    "reason": (
                        "current Story carrier refresh has not published its replacement "
                        "object index; prior commit marker invalidated"
                        if animestudio_object_index_enabled
                        else
                        "current Story carrier JSON was refreshed without "
                        "--animestudio-object-index; prior commit marker invalidated"
                    ),
                    "sourceFingerprint": {
                        key: source_sizes[source].get(key)
                        for key in ("files", "bytes", "fingerprint")
                    },
                }
            else:
                animestudio_object_index_summary = (
                    load_animestudio_object_index_summary(
                        output_root,
                        source,
                        expected_cli_provenance=(
                            animestudio_object_index_cli_provenance
                            if animestudio_object_index_enabled
                            else None
                        ),
                        expected_source_fingerprint=source_sizes[source],
                    )
                )

            stage_merge_attempt = build_animestudio_stage_merge_attempt(
                source=source,
                output_root=output_root,
                selected_stages=selected_animestudio_stages,
                stage_plans=animestudio_stage_plans,
                stage_merge_feature=animestudio_stage_merge_feature,
            )
            if stage_merge_attempt is not None:
                animestudio_summary.setdefault("stage_merge_attempts", []).append(stage_merge_attempt)
                if stage_merge_attempt.get("mergeable"):
                    log(
                        f"  animestudio stage merge for {source}: will merge "
                        f"{stage_merge_attempt['primary_stage']} + {stage_merge_attempt['secondary_stage']} "
                        f"({stage_merge_attempt['reason']})"
                    )
                else:
                    log(f"  animestudio stage merge for {source}: split stages ({stage_merge_attempt['reason']})")

            if not args.report_only:
                merged_stage_names: set[str] = set()

                def remember_animestudio_results(stage_results: list[CommandResult]) -> None:
                    command_results.extend(stage_results)
                    for result in stage_results:
                        command_results_by_name[result.name] = result

                def finish_animestudio_stage(stage: str) -> None:
                    plan = animestudio_stage_plans[stage]
                    succeeded_items = set(plan.get("succeeded_items", []))
                    if succeeded_items:
                        write_animestudio_report_only_asset_statuses(
                            output_root=output_root,
                            source=source,
                            stage=stage,
                            plan=plan,
                            item_names=succeeded_items,
                            skip_existing_types=True,
                        )
                    # Asset status publication may have touched only one type;
                    # refresh the complete per-type inventory after every stage
                    # (including merged and shard-backed stages).
                    refresh_animestudio_plan_output_counts(output_root, source, stage, plan)
                    failed_items = plan.get("failed_items", [])
                    if failed_items:
                        log(f"  animestudio stage {stage} for {source} failed items: {', '.join(failed_items)}")
                    if stage in UNITY_STAGING_STAGES:
                        failed_set = set(failed_items)
                        for item in plan.get("items", []):
                            item_name = str(item.get("item_name") or "")
                            type_name = str(item.get("type_spec") or item_name).split(":", 1)[0]
                            if item_name in failed_set:
                                unity_stage_failures.append(f"{source}/{stage}/{item_name}")
                            elif type_name:
                                unity_types_completed.setdefault(source, set()).add(type_name)

                def run_stage_driver(stage: str, call_pool: AnimeStudioCallPool) -> list[CommandResult]:
                    plan = animestudio_stage_plans[stage]
                    log(f"  animestudio stage {stage} for {source}: running {', '.join(plan['run_items'])}")
                    return run_animestudio_stage_plan(
                        source=source,
                        input_root=source_root,
                        output_root=output_root,
                        reports_dir=source_report_dir,
                        animestudio_exe=animestudio,
                        animestudio_dummy_dlls=animestudio_dummy_dlls,
                        stage=stage,
                        plan=plan,
                        jobs=animestudio_jobs,
                        type_job_mode=args.animestudio_type_job_mode,
                        object_index_enabled=animestudio_object_index_enabled,
                        call_pool=call_pool,
                        broad_json_jobs=args.animestudio_broad_json_jobs,
                        ledger=animestudio_stage_ledger,
                    )

                with AnimeStudioCallPool(animestudio_jobs) as animestudio_call_pool:
                    log(f"  animestudio call pool for {source}: workers={animestudio_call_pool.max_workers}")

                    if "maps" in selected_animestudio_stages:
                        maps_plan = animestudio_stage_plans["maps"]
                        if source in maps_prepass_plans:
                            log(f"  animestudio stage maps for {source}: built by the maps pre-pass")
                        elif maps_plan["should_run"]:
                            stage_results = run_stage_driver("maps", animestudio_call_pool)
                            remember_animestudio_results(stage_results)
                            finish_animestudio_stage("maps")
                        else:
                            log(f"  animestudio stage maps for {source}: cache hit, skipping")

                    complete_overlay_skip_list(output_root, source)

                    if stage_merge_attempt and stage_merge_attempt.get("mergeable"):
                        stage_results = run_animestudio_stage_merge_plan(
                            source=source,
                            input_root=source_root,
                            output_root=output_root,
                            reports_dir=source_report_dir,
                            animestudio_exe=animestudio,
                            animestudio_dummy_dlls=animestudio_dummy_dlls,
                            stage_plans=animestudio_stage_plans,
                            attempt=stage_merge_attempt,
                            object_index_enabled=animestudio_object_index_enabled,
                            call_pool=animestudio_call_pool,
                        )
                        remember_animestudio_results(stage_results)
                        merged_stage_names.update(
                            (stage_merge_attempt["primary_stage"], stage_merge_attempt["secondary_stage"])
                        )
                        for stage in merged_stage_names:
                            finish_animestudio_stage(stage)

                    stages_to_run: list[str] = []
                    for stage in selected_animestudio_stages:
                        if stage == "maps" or stage in merged_stage_names:
                            continue
                        plan = animestudio_stage_plans[stage]
                        if not plan["should_run"]:
                            log(f"  animestudio stage {stage} for {source}: cache hit, skipping")
                            continue
                        stages_to_run.append(stage)

                    if len(stages_to_run) > 1:
                        log(
                            f"  animestudio stage drivers for {source}: "
                            f"sharing {animestudio_call_pool.max_workers} workers across {', '.join(stages_to_run)}"
                        )
                    if len(stages_to_run) == 1:
                        stage = stages_to_run[0]
                        stage_results = run_stage_driver(stage, animestudio_call_pool)
                        remember_animestudio_results(stage_results)
                        finish_animestudio_stage(stage)
                    elif stages_to_run:
                        with ThreadPoolExecutor(max_workers=len(stages_to_run)) as stage_executor:
                            future_to_stage = {
                                stage_executor.submit(run_stage_driver, stage, animestudio_call_pool): stage
                                for stage in stages_to_run
                            }
                            for future in as_completed(future_to_stage):
                                stage = future_to_stage[future]
                                stage_results = future.result()
                                remember_animestudio_results(stage_results)
                                finish_animestudio_stage(stage)
            else:
                for stage in selected_animestudio_stages:
                    plan = animestudio_stage_plans[stage]
                    write_animestudio_report_only_asset_statuses(
                        output_root=output_root,
                        source=source,
                        stage=stage,
                        plan=plan,
                    )
                    refresh_animestudio_plan_output_counts(output_root, source, stage, plan)
                    if plan["run_items"]:
                        log(
                            f"  animestudio report-only {stage} for {source}: "
                            f"would refresh {', '.join(plan['run_items'])}"
                        )
                    else:
                        log(f"  animestudio report-only {stage} for {source}: cache hit")

            if animestudio_object_index_enabled and not args.report_only:
                (
                    new_object_index_summary,
                    object_index_error,
                ) = merge_animestudio_object_index_for_source(
                    output_root=output_root,
                    source=source,
                    stage_plans=animestudio_stage_plans,
                    cli_provenance=animestudio_object_index_cli_provenance,
                    source_fingerprint=source_sizes[source],
                )
                if new_object_index_summary is not None:
                    animestudio_object_index_summary = new_object_index_summary
                if object_index_error is not None:
                    failure_name = f"{source}_animestudio_object_index_merge"
                    stdout_log = source_report_dir / f"{failure_name}.stdout.log"
                    stderr_log = source_report_dir / f"{failure_name}.stderr.log"
                    stdout_log.write_text("", encoding="utf-8")
                    stderr_log.write_text(object_index_error + "\n", encoding="utf-8")
                    failure_result = CommandResult(
                        name=failure_name,
                        argv=["internal:animestudio-object-index-merge"],
                        cwd=str(ROOT),
                        returncode=1,
                        duration_seconds=0.0,
                        stdout_log=str(stdout_log),
                        stderr_log=str(stderr_log),
                    )
                    command_results.append(failure_result)
                    command_results_by_name[failure_name] = failure_result
                    log(f"  animestudio object index for {source}: failed: {object_index_error}")
                elif new_object_index_summary is None:
                    log(
                        f"  animestudio object index for {source}: no selected "
                        "MonoBehaviour/PlayableDirector JSON worker"
                    )
                else:
                    counts = animestudio_object_index_summary.get("counts") or {}
                    log(
                        f"  animestudio object index for {source}: "
                        f"objects={counts.get('objects', 0)} "
                        f"monoScripts={counts.get('monoScripts', 0)} "
                        f"schemas={counts.get('schemas', 0)}"
                    )

            animestudio_summary["sources"][source] = summarize_animestudio_source(
                output_root=output_root,
                source=source,
                source_report_dir=source_report_dir,
                command_results_by_name=command_results_by_name,
                previous_summary=previous_summary,
                selected_stages=selected_animestudio_stages,
                stage_plans=animestudio_stage_plans,
                source_fingerprint=source_sizes[source],
                object_index_summary=animestudio_object_index_summary,
            )
            source_info = animestudio_summary["sources"][source]
            log(
                f"  animestudio summary {source}: "
                f"maps={source_info['maps']['file_count']} "
                f"convert={source_info['convert_by_type']['file_count']} "
                f"json={source_info['json_by_type']['file_count']}"
            )

    publish_summary: dict[str, Any] = {}
    if uses_unity_model_dependencies and builtin_inputs(game_root) != unity_model_dependencies:
        raise RuntimeError("Selected Unity resource dependencies changed during extraction; refusing publication")
    failed_before_publish = [item.name for item in command_results if item.returncode != 0]
    # A stage can exit 0 yet report failed items (for example missing outputs);
    # those block publication just like a failed command.
    failed_before_publish += unity_stage_failures
    if not args.report_only and failed_before_publish:
        # Leave game/ untouched and the marker at "writing": a failed run must
        # neither look complete nor delete what an earlier run published.
        log(f"  publish skipped: {len(failed_before_publish)} command(s) failed: {failed_before_publish[:5]}")
        publish_summary["skipped"] = failed_before_publish
    elif not args.report_only:
        if not args.skip_structured:
            if structured_dumped_this_run:
                publish_summary["structured"] = publish_structured_dump(output_root, structured_dump_layer)
            else:
                log(f"  structured publish skipped: {structured_dump_layer} was not dumped in this run")
        if not args.skip_animestudio:
            unity_layers = tuple(layer for layer in INSTALLED_LAYERS if (game_root / layer / "VFS").is_dir())
            publish_summary["unity"] = publish_unity_outputs(
                output_root,
                unity_layers,
                completed_types=unity_types_completed,
            )
            published_types = set(publish_summary["unity"].get("types") or ())
            sprite_images = publish_sprite_images(output_root, unity_layers, published_types, bool(args.sprite_images))
            if sprite_images is not None:
                publish_summary["spriteImages"] = sprite_images
            if SPRITE_TYPE in published_types:
                # Every published crop must name a published texture of its recorded size.
                sprite_textures = check_sprite_textures(output_root)
                publish_summary["spriteTextures"] = sprite_textures
                log(
                    f"  Sprite crops: checked={sprite_textures['checked']} problems={sprite_textures['problemCount']} "
                    f"scaled={sprite_textures['scaled']} transformed={sprite_textures['transformed']}"
                )
                for problem in sprite_textures["problems"][:10]:
                    log(f"    {problem['document']}: {problem['texture']}: {problem['problem']}")
                if not sprite_textures["ok"]:
                    unity_stage_failures.append(
                        f"Sprite: {sprite_textures['problemCount']} crop document(s) name no matching exported texture"
                    )
        refreshed_blocks: tuple[str, ...] = ()
        if "structured" in publish_summary:
            refreshed_blocks = extraction.structured_blocks
        if structured_incremental_manifest is not None:
            refreshed_blocks = tuple(dict.fromkeys((*refreshed_blocks, *STRUCTURED_LEVELS[
                str(structured_incremental_manifest.get("structuredDumpMode") or "focused")
            ])))
        publish_summary["provenance"] = record_extraction_provenance(
            output_root,
            structured_blocks=refreshed_blocks,
            unity_types=tuple((publish_summary.get("unity") or {}).get("types") or ()),
            partial_unity_types=partial_unity_exports(args, extraction),
            asset_map_refreshed=not args.skip_animestudio and "maps" in selected_animestudio_stages,
            source_sizes=source_sizes,
            previous_summary=previous_summary,
            run_id=report_run_id,
            unity_auxiliary_inputs={kind: unity_model_dependencies for kind in MODEL_TYPES} if uses_unity_model_dependencies else None,
        )

    unresolved_dir = ensure_dir(ExportLayout(output_root).extraction_failures_dir)
    log(f"writing unresolved summaries to {unresolved_dir}")
    failed_txt = unresolved_dir / "failed_to_decode.txt"
    manifest_txt = unresolved_dir / "manifest_reference_missing.txt"
    failed_lines = failed_txt.read_text(encoding="utf-8").splitlines() if failed_txt.is_file() else []
    manifest_lines = manifest_txt.read_text(encoding="utf-8").splitlines() if manifest_txt.is_file() else []
    if not reuse_incremental_extraction:
        failed_lines = build_failed_decode_text(structured_failures_by_source, raw_failures_by_source, selected_sources)
        failed_txt.write_text("\n".join(failed_lines) if failed_lines else "", encoding="utf-8")
        manifest_lines = build_manifest_missing_text(
            structured_manifest_by_source,
            raw_manifest_chunks_by_source,
            selected_sources,
        )
        manifest_txt.write_text("\n".join(manifest_lines) if manifest_lines else "", encoding="utf-8")
    command_failures = [item for item in command_results if item.returncode != 0]
    summary_commands = [asdict(item) for item in command_results]
    if (args.report_only or reuse_incremental_extraction) and not summary_commands:
        summary_commands = previous_summary.get("commands", [])

    structured_source_sizes = structured_freshness_source_sizes(
        skip_structured=args.skip_structured,
        selected_sources=selected_sources,
        current_source_sizes=source_sizes,
        previous_summary=previous_summary,
    )
    if structured_incremental_manifest is not None:
        structured_source_sizes = source_sizes
    summary = {
        "game_root": str(game_root),
        "output_root": str(output_root),
        "reports_root": str(reports_root),
        "reports_run_root": str(reports_dir),
        "report_run_id": report_run_id,
        "sources_selected": list(selected_sources),
        # `source_sizes` is the freshness authority for structured Story/Table
        # outputs. Asset-only runs expose their current scan separately without
        # claiming that untouched structured data came from the current build.
        "source_sizes": structured_source_sizes,
        "current_source_sizes": source_sizes,
        "structured_source_sizes_preserved": bool(args.skip_structured and structured_incremental_manifest is None),
        "structured_incremental": structured_incremental_manifest,
        "inventory": inventory_summary,
        "commands": summary_commands,
        "vfs_index": vfs_index_summary,
        "structured": structured_summary,
        "raw_vfs": raw_summary,
        "animestudio": animestudio_summary,
        "failed_to_decode_txt": str(failed_txt),
        "manifest_reference_missing_txt": str(manifest_txt),
        "command_failure_count": len(command_failures),
        "command_failures": [asdict(item) for item in command_failures],
    }
    log(f"writing json summary to {reports_dir / 'export_full_summary.json'}")
    write_json(reports_dir / "export_full_summary.json", summary)
    log(f"updating latest json summary at {reports_root / 'export_full_summary.json'}")
    write_json(reports_root / "export_full_summary.json", summary)

    md_lines = [
        "# Full Export Summary",
        "",
        f"- Game root: `{game_root}`",
        f"- Output root: `{output_root}`",
        f"- Selected sources: `{', '.join(selected_sources)}`",
        "",
        "## Source Sizes",
    ]
    for source in selected_sources:
        info = source_sizes[source]
        md_lines.append(
            f"- `{source}`: `{info['files']}` files, `{info['gigabytes']}` GB"
        )

    if inventory_summary:
        md_lines.extend(
            [
                "",
                "## Source Inventory",
                f"- Inventory JSON: `{inventory_summary['inventory_json']}`",
                f"- Top-level file copy dir: `{inventory_summary['top_level_file_copy_dir']}`",
                f"- Indexed entries: `{inventory_summary['entry_count']}`",
            ]
        )

    md_lines.extend(["", "## VFS Index"])
    if not vfs_index_enabled and not vfs_index_summary:
        md_lines.append("- Skipped")
    else:
        for source in selected_sources:
            info = vfs_index_summary.get(source, {})
            if not info:
                md_lines.append(f"- `{source}`: skipped")
                continue
            md_lines.append(
                f"- `{source}`: exists=`{info.get('exists')}`, "
                f"files=`{info.get('file_count')}`, "
                f"chunks=`{info.get('chunk_count')}`, "
                f"missing_chunks=`{info.get('missing_chunk_count')}`"
            )
            block_infos = info.get("blocks") if isinstance(info, dict) else None
            if isinstance(block_infos, dict):
                for block_name in info.get("block_names", block_infos.keys()):
                    block_info = block_infos.get(block_name, {})
                    md_lines.append(
                        f"  - `{block_name}`: exists=`{block_info.get('exists')}`, "
                        f"files=`{block_info.get('file_count')}`, "
                        f"chunks=`{block_info.get('chunk_count')}`, "
                        f"missing_chunks=`{block_info.get('missing_chunk_count')}`"
                    )
                    md_lines.append(f"    index: `{block_info.get('index_path')}`")
                    if block_info.get("stdout_log"):
                        md_lines.append(f"    stdout: `{block_info.get('stdout_log')}`")
                    if block_info.get("stderr_log"):
                        md_lines.append(f"    stderr: `{block_info.get('stderr_log')}`")
            else:
                md_lines.append(f"  index: `{info.get('index_path')}`")
                if info.get("stdout_log"):
                    md_lines.append(f"  stdout: `{info.get('stdout_log')}`")
                if info.get("stderr_log"):
                    md_lines.append(f"  stderr: `{info.get('stderr_log')}`")

    md_lines.extend(["", "## Structured Export"])
    if structured_incremental_manifest is not None:
        md_lines.append("- Local changed-only structured files were applied before this AnimeStudio run.")
        md_lines.append("- Updates integration: `disabled`")
        for info in structured_incremental_manifest.get("sources") or []:
            md_lines.append(
                f"- `{info.get('source')}`: added=`{info.get('added')}`, "
                f"modified=`{info.get('modified')}`, deleted=`{info.get('deleted')}`, "
                f"unchanged=`{info.get('unchanged')}`"
            )
    elif args.skip_structured:
        md_lines.append("- Skipped")
    else:
        for source in selected_sources:
            info = structured_summary.get(source, {})
            md_lines.append(
                f"- `{source}`: returncode=`{info.get('returncode')}`, "
                f"mode=`{info.get('dump_mode')}`, "
                f"actual_failures=`{info.get('actual_failure_count')}`, "
                f"manifest_refs=`{info.get('manifest_reference_count')}`"
            )
            md_lines.append(f"  plan: `{info.get('dump_plan') or 'unknown'}`")
            for step in info.get("steps") or []:
                block_types = step.get("block_types") or []
                block_type_text = ", ".join(str(item) for item in block_types) or "unknown"
                file_regexes = step.get("file_regexes") or []
                filter_text = f"; file_regexes={', '.join(str(item) for item in file_regexes)}" if file_regexes else ""
                md_lines.append(
                    f"  step `{step.get('name')}`: returncode=`{step.get('returncode')}`, "
                    f"block_types=`{block_type_text}`{filter_text}"
                )
            md_lines.append(f"  stdout: `{info.get('stdout_log')}`")
            md_lines.append(f"  stderr: `{info.get('stderr_log')}`")

    md_lines.extend(["", "## Raw VFS Export"])
    md_lines.append("- Skipped")

    md_lines.extend(["", "## AnimeStudio Export"])
    if reuse_incremental_extraction:
        md_lines.append("- Reused previous bundle-derived outputs; no AnimeStudio export was run")
    elif args.skip_animestudio:
        md_lines.append("- Skipped")
    else:
        md_lines.append(f"- Executable: `{animestudio}`")
        md_lines.append(f"- Game: `{ANIMESTUDIO_GAME}`")
        md_lines.append(f"- JSON classes: `{', '.join(extraction.json_classes) or 'none'}`")
        md_lines.append(
            f"- Convert classes: `{', '.join(extraction.convert_classes) or 'none'}`"
            + (" (WebUI-referenced Texture2D names only)" if extraction.webui_textures_only else "")
        )
        md_lines.append(f"- Selected stages: `{', '.join(selected_animestudio_stages)}`")
        md_lines.append(f"- Type job mode: `{args.animestudio_type_job_mode}`")
        stage_merge_feature = animestudio_summary.get("stage_merge_feature") or {}
        md_lines.append(
            f"- Stage merge mode: `{args.animestudio_stage_merge_mode}` "
            f"(effective `{stage_merge_feature.get('effective_mode')}`)"
        )
        if stage_merge_feature.get("missing_flags") and args.animestudio_stage_merge_mode == "aggressive":
            md_lines.append(
                "- Stage merge missing CLI flags: "
                f"`{', '.join(stage_merge_feature.get('missing_flags') or [])}`"
            )
        md_lines.append(f"- Parallel jobs: `{animestudio_jobs}`")
        md_lines.append(
            "- Asset shards: "
            f"`{args.animestudio_shards if args.animestudio_shards else f'auto ({animestudio_jobs})'}`"
        )
        md_lines.append(
            "- Asset cache: "
            + (
                "`enabled` (per-asset Hash + CLI signature + stage options + source fingerprint)"
                if animestudio_asset_cache_enabled
                else "`disabled` (--animestudio-no-asset-cache; every asset re-exports)"
            )
        )
        md_lines.append(f"- MonoBehaviour TypeTree priority: `{animestudio_mono_behaviour_type_tree_priority}`")
        md_lines.append(
            "- Original-data object index: "
            f"requested=`{animestudio_object_index_requested}`, "
            f"enabled=`{animestudio_object_index_enabled}`"
        )
        md_lines.append(
            f"- DummyDlls: `{animestudio_dummy_dlls}`"
            if animestudio_dummy_dlls
            else "- DummyDlls: `not configured`"
        )
        if animestudio_dummy_dll_source:
            md_lines.append(f"- DummyDll source: `{animestudio_dummy_dll_source}`")
        for source in selected_sources:
            info = animestudio_summary["sources"].get(source, {})
            md_lines.append(
                f"- `{source}`: maps=`{info.get('maps', {}).get('file_count')}`, "
                f"convert=`{info.get('convert_by_type', {}).get('file_count')}`, "
                f"json=`{info.get('json_by_type', {}).get('file_count')}`"
            )
            md_lines.append(f"  maps log: `{info.get('maps', {}).get('stdout_log')}`")
            md_lines.append(f"  convert log: `{info.get('convert_by_type', {}).get('stdout_log')}`")
            md_lines.append(f"  json log: `{info.get('json_by_type', {}).get('stdout_log')}`")
            object_index = info.get("object_index") or {}
            object_counts = object_index.get("counts") or {}
            md_lines.append(
                "  object index: "
                f"complete=`{object_index.get('complete')}`, "
                f"objects=`{object_counts.get('objects')}`, "
                f"monoScripts=`{object_counts.get('monoScripts')}`, "
                f"schemas=`{object_counts.get('schemas')}`, "
                f"errors=`{len(object_index.get('errors') or [])}`"
            )
            if object_index.get("reason"):
                md_lines.append(
                    f"    reason: `{object_index.get('reason')}`"
                )
            for object_index_error in (object_index.get("errors") or [])[:5]:
                md_lines.append(f"    error: `{object_index_error}`")
            for stage in selected_animestudio_stages:
                stage_info = info.get(stage, {})
                md_lines.append(
                    f"  {stage}: state=`{stage_info.get('cache_state')}`, "
                    f"selected=`{len(stage_info.get('selected_items') or [])}`, "
                    f"cached=`{len(stage_info.get('cached_items') or [])}`, "
                    f"run=`{len(stage_info.get('run_items') or [])}`, "
                    f"succeeded=`{len(stage_info.get('succeeded_items') or [])}`, "
                    f"failed=`{len(stage_info.get('failed_items') or [])}`"
                )
                stage_merge = stage_info.get("stage_merge") or {}
                if stage_merge:
                    md_lines.append(
                        "    stage merge: "
                        f"role=`{stage_merge.get('role')}`, "
                        f"paired_stage=`{stage_merge.get('paired_stage')}`, "
                        f"command=`{stage_merge.get('command_name')}`, "
                        f"asset_cache_bypassed=`{stage_merge.get('asset_cache_bypassed')}`"
                    )
                asset_caches = stage_info.get("asset_caches")
                if not asset_caches:
                    asset_cache = stage_info.get("asset_cache") or {}
                    asset_caches = [asset_cache] if asset_cache else []
                for asset_cache in asset_caches:
                    md_lines.append(
                        "    asset cache: "
                        f"type=`{asset_cache.get('type')}`, "
                        f"extension=`{asset_cache.get('output_extension')}`, "
                        f"matched=`{asset_cache.get('matched_entry_count')}`, "
                        f"cached=`{asset_cache.get('cached_entry_count')}`, "
                        f"pending=`{asset_cache.get('pending_entry_count')}`, "
                        f"shards=`{asset_cache.get('shard_count')}`, "
                        f"updated=`{asset_cache.get('updated_entry_count', 0)}`, "
                        f"pruned=`{asset_cache.get('pruned_output_count', 0)}`, "
                        f"removed_pending=`{asset_cache.get('removed_pending_output_count', 0)}`, "
                        f"missing_outputs=`{asset_cache.get('missing_output_count', 0)}`, "
                        f"missing_unique=`{asset_cache.get('missing_unique_output_count', 0)}`, "
                        f"allowed_missing=`{asset_cache.get('allowed_missing_output_count', 0)}`, "
                        f"alternate_names=`{asset_cache.get('alternate_name_output_count', asset_cache.get('name_mismatch_output_count', 0))}`, "
                        f"cross_ab_paths=`{asset_cache.get('cross_ab_output_collision_group_count', 0)}`, "
                        f"shared_refs=`{asset_cache.get('shared_output_reference_group_count', 0)}`, "
                        f"same_asset_refs=`{asset_cache.get('same_asset_id_output_reference_group_count', 0)}`, "
                        f"raw_hash_collisions=`{asset_cache.get('raw_hash_output_collision_group_count', 0)}`, "
                        f"identity_collisions=`{asset_cache.get('identity_output_collision_group_count', 0)}`, "
                        f"uncertain_collisions=`{asset_cache.get('uncertain_output_collision_group_count', asset_cache.get('cross_ab_output_collision_group_count', 0))}`, "
                        f"dirty_abs=`{asset_cache.get('dirty_source_group_count', 0)}`, "
                        f"export_errors=`{asset_cache.get('export_error_count', 0)}`, "
                        f"prepare_seconds=`{asset_cache.get('prepare_seconds')}`, "
                        f"status_manifest=`{asset_cache.get('manifest_path')}`"
                    )
                issues = stage_info.get("log_issues") or {}
                if any(
                    int(issues.get(key) or 0)
                    for key in (
                        "error_count",
                        "warning_count",
                        "exception_count",
                        "end_of_stream_count",
                        "export_error_count",
                    )
                ):
                    md_lines.append(
                        "    log issues: "
                        f"errors=`{issues.get('error_count', 0)}`, "
                        f"warnings=`{issues.get('warning_count', 0)}`, "
                        f"exceptions=`{issues.get('exception_count', 0)}`, "
                        f"eof=`{issues.get('end_of_stream_count', 0)}`, "
                        f"export_errors=`{issues.get('export_error_count', 0)}`, "
                        f"story_like_export_errors=`{issues.get('story_like_export_error_count', 0)}`, "
                        f"metadata_only_json=`{issues.get('metadata_only_json_count', 0)}`, "
                        f"partial_mono=`{issues.get('partial_mono_behaviour_count', 0)}`, "
                        f"animator_no_output=`{issues.get('animator_no_output_count', 0)}`, "
                        f"animator_no_mesh=`{issues.get('animator_no_mesh_count', 0)}`"
                    )
                    samples = issues.get("story_like_export_error_samples") or issues.get("export_error_samples") or []
                    for sample in samples[:3]:
                        md_lines.append(
                            "    export error sample: "
                            f"`{sample.get('asset')}`"
                            + (f" - {sample.get('reason')}" if sample.get("reason") else "")
                        )
                    if not samples:
                        for sample in (issues.get("partial_mono_behaviour_samples") or [])[:3]:
                            md_lines.append(
                                "    partial MonoBehaviour sample: "
                                f"`{sample.get('asset')}`"
                                + (f" - {sample.get('exception')}: {sample.get('reason')}" if sample.get("exception") else "")
                            )
                    if not samples:
                        for sample in (issues.get("metadata_only_json_samples") or [])[:3]:
                            md_lines.append(
                                "    metadata-only sample: "
                                f"`{sample.get('asset')}`"
                                + (f" - {sample.get('exception')}" if sample.get("exception") else "")
                            )
                    if not samples:
                        for sample in (issues.get("animator_no_output_samples") or [])[:3]:
                            md_lines.append(
                                "    animator no-output sample: "
                                f"`{sample.get('name')}`"
                                + (f" - {sample.get('reason')}" if sample.get("reason") else "")
                            )

    md_lines.extend(
        [
            "",
            "## Failed To Decode",
            f"- File: `{failed_txt}`",
            f"- Entries: `{sum(1 for line in failed_lines if line and not line.startswith('['))}`",
            "",
            "## Manifest-Only Missing References",
            f"- File: `{manifest_txt}`",
            f"- Entries: `{sum(1 for line in manifest_lines if line and not line.startswith('['))}`",
        ]
    )
    summary_md = reports_dir / "export_full_summary.md"
    summary_md.write_text("\n".join(md_lines), encoding="utf-8")
    log(f"writing markdown summary to {summary_md}")
    latest_summary_md = reports_root / "export_full_summary.md"
    latest_summary_md.write_text("\n".join(md_lines), encoding="utf-8")
    log(f"updating latest markdown summary at {latest_summary_md}")
    prune_export_report_runs(reports_runs_root, reports_dir, args.report_runs_to_keep)
    failed_entry_count = sum(1 for line in failed_lines if line and not line.startswith("["))
    manifest_entry_count = sum(1 for line in manifest_lines if line and not line.startswith("["))
    log(
        "finished full export: "
        f"commands={len(summary['commands'])} "
        f"command_failures={len(command_failures)} "
        f"failed_entries={failed_entry_count} "
        f"manifest_entries={manifest_entry_count}"
    )

    brief_summary = {
        "summary_json": str(reports_root / "export_full_summary.json"),
        "summary_md": str(latest_summary_md),
        "commands": len(summary["commands"]),
        "command_failures": len(command_failures),
        "failed_entries": failed_entry_count,
        "manifest_entries": manifest_entry_count,
    }
    print(json.dumps(brief_summary, indent=2, ensure_ascii=False))
    if command_failures or unity_stage_failures:
        for failure in command_failures:
            log(
                f"command failed: {failure.name} "
                f"returncode={failure.returncode} stderr={failure.stderr_log}"
            )
        for item in unity_stage_failures:
            # A stage can exit 0 with failed items; the root stays "writing".
            log(f"stage item failed: {item}")
        return 1
    if not args.report_only:
        metadata_summary = ExportLayout(output_root).export_summary_path
        metadata_summary.parent.mkdir(parents=True, exist_ok=True)
        write_json(metadata_summary, summary)
        ExportLayout(output_root).finish_write(producer="export_full_from_game", publish=publish_summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
