"""Retail sampler state (wrap, filter) of every exported Texture2D.

Exported PNGs carry pixels only; the sampler a material samples them with is
the serialized ``m_TextureSettings`` of the Texture2D object (FilterMode,
Aniso, MipBias, WrapU/V/W). This module re-reads exactly the objects the
selected export converted, named by its own Texture2D export manifests
(``meta/<layer>/export_manifest/*_Texture2D_*.jsonl``), with an AnimeStudio
``Dump`` scoped by ``--filter_data`` to those physical sources, and records the
settings per exported output path.

Evidence boundary: ``exact`` for the serialized settings of each listed object
(read from the bytes the manifest names). It does not prove a runtime sampler
override: a shader that declares an inline ``SamplerState`` or a script that
assigns ``wrapMode`` at runtime is outside this record. Persistent manifest
rows replace StreamingAssets rows for the same output, matching the overlay the
exporter published.

The record is pinned to the SHA256 of every manifest shard it read. A re-export
changes a shard and :func:`load` then returns nothing (fail closed) until the
record is rebuilt with ``python -m scripts.game_data.texture_samplers``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.game_data.corpus_common import atomic_write_json
from scripts.source_paths import INSTALLED_LAYERS, ExportLayout, configured_animestudio_cli

SCHEMA = "endfield.texture-samplers.v1"
#: Values recorded per output: [wrapU, wrapV, wrapW, filterMode, aniso, mipBias].
FIELDS = ("m_WrapU", "m_WrapV", "m_WrapW", "m_FilterMode", "m_Aniso", "m_MipBias")
BATCH_ROWS = 4000
_SETTING = re.compile(r"^\s*(?:int|float)\s+(m_\w+)\s*=\s*(-?[0-9.eE+-]+)\s*$")


def evidence_path(layout: ExportLayout) -> Path:
    return layout.evidence_dir / "assets" / "texture_samplers.json"


def manifest_shards(layout: ExportLayout, layer: str) -> list[Path]:
    root = layout.layer_meta(layer) / "export_manifest"
    return sorted(root.glob(f"{layer}_animestudio_convert_by_type_Texture2D_shard*.jsonl"))


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest().upper()


def _inputs(layout: ExportLayout) -> list[dict]:
    return [{"path": shard.relative_to(layout.root).as_posix(), "sha256": _sha256(shard)}
            for layer in INSTALLED_LAYERS for shard in manifest_shards(layout, layer)]


def manifest_rows(layout: ExportLayout) -> dict[str, dict]:
    """Output rel -> manifest row, Persistent over StreamingAssets."""
    rows: dict[str, dict] = {}
    for layer in ("StreamingAssets", "Persistent"):
        for shard in manifest_shards(layout, layer):
            with shard.open(encoding="utf-8") as stream:
                for line in stream:
                    row = json.loads(line)
                    if row.get("kind") == "output" and row.get("type") == "Texture2D":
                        rows[row["output"]] = row
    return rows


def parse_dump(text: str) -> list | None:
    """``m_TextureSettings`` values of one AnimeStudio Texture2D Dump."""
    start = text.find("GLTextureSettings m_TextureSettings")
    if start < 0:
        return None
    found = {}
    for line in text[start:].splitlines()[1:10]:
        match = _SETTING.match(line)
        if match and match.group(1) in FIELDS:
            value = float(match.group(2))
            found[match.group(1)] = int(value) if match.group(1) != "m_MipBias" else value
    if len(found) != len(FIELDS):
        return None
    return [found[name] for name in FIELDS]


def _dump_batch(cli: Path, rows: list[dict], work: Path) -> dict[str, list]:
    selection = [{"Source": row["source"], "Offset": row["sourceOffset"], "Name": row["name"],
                  "PathID": row["pathId"], "Type": "Texture2D"} for row in rows]
    filter_path, out = work / "filter.json", work / "out"
    filter_path.write_text(json.dumps(selection), encoding="utf-8")
    vfs = Path(rows[0]["source"]).parents[1]
    command = [str(cli), str(vfs), str(out), "--game", "ArknightsEndfield", "--filter_data", str(filter_path),
               "--types", "Texture2D:Both", "--export_type", "Dump", "--silent"]
    with (work / "export.log").open("wb") as log:
        completed = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False)
    if completed.returncode:
        raise ValueError(f"AnimeStudio Texture2D Dump returned {completed.returncode}; log={work / 'export.log'}")
    wanted = {Path(row["output"]).stem: row["output"] for row in rows}
    found = {}
    for dump in (out / "Texture2D").glob("*.txt"):
        output = wanted.get(dump.stem)
        if output is not None:
            settings = parse_dump(dump.read_text(encoding="utf-8", errors="replace"))
            if settings is not None:
                found[output] = settings
    shutil.rmtree(out, ignore_errors=True)
    return found


def build(layout: ExportLayout, cli: Path, *, batch_rows: int = BATCH_ROWS, log=print) -> dict:
    inputs = _inputs(layout)
    rows = manifest_rows(layout)
    by_source: dict[str, list[dict]] = {}
    for row in rows.values():
        by_source.setdefault(row["source"], []).append(row)
    settings: dict[str, list] = {}
    batch: list[dict] = []
    batches = []
    for source in sorted(by_source):
        # A batch never splits one physical chunk, and never mixes VFS roots.
        if batch and (len(batch) >= batch_rows or Path(batch[0]["source"]).parents[1] != Path(source).parents[1]):
            batches.append(batch)
            batch = []
        batch.extend(by_source[source])
    if batch:
        batches.append(batch)
    with tempfile.TemporaryDirectory(prefix="texture_samplers_") as temporary:
        for index, batch in enumerate(batches, 1):
            settings.update(_dump_batch(cli, batch, Path(temporary)))
            log(f"[texture-samplers] batch {index}/{len(batches)}: {len(settings)}/{len(rows)} outputs")
    if _inputs(layout) != inputs:
        raise ValueError("Texture2D export manifests changed during the sampler dump")
    missing = sorted(set(rows) - set(settings))
    record = {"schema": SCHEMA, "fields": list(FIELDS), "inputs": inputs,
              "evidenceBoundary": "exact serialized m_TextureSettings; runtime overrides unresolved",
              "missing": missing, "outputs": dict(sorted(settings.items()))}
    atomic_write_json(evidence_path(layout), record, sort_keys=True, skip_unchanged=True)
    return record


def load(layout: ExportLayout) -> tuple[dict[str, list], str]:
    """Current settings per output rel, or ``({}, reason)`` when not current."""
    path = evidence_path(layout)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {}, f"no texture sampler evidence ({error})"
    if record.get("schema") != SCHEMA or record.get("fields") != list(FIELDS):
        return {}, f"texture sampler evidence schema {record.get('schema')} != {SCHEMA}"
    if record.get("inputs") != _inputs(layout):
        return {}, "texture sampler evidence predates the current Texture2D export manifests"
    return record["outputs"], "current"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--export-root", type=Path, default=None)
    parser.add_argument("--animestudio", type=Path, default=configured_animestudio_cli())
    parser.add_argument("--check", action="store_true", help="report whether the saved record is current")
    args = parser.parse_args(argv)
    layout = (ExportLayout(args.export_root.resolve()) if args.export_root else ExportLayout.configured()).require()
    if args.check:
        outputs, reason = load(layout)
        print(f"[texture-samplers] {reason}: {len(outputs)} outputs")
        return 0 if outputs else 1
    record = build(layout, args.animestudio.resolve())
    print(f"[texture-samplers] wrote {evidence_path(layout)}: {len(record['outputs'])} outputs, "
          f"{len(record['missing'])} missing")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
