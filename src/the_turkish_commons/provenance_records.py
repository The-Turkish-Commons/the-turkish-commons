"""Gather the records of the runs behind a release (``ttc provenance``, ``docs/provenance.md``).

``build_provenance`` copies, for each run that wrote into the release's processed version:

- ``runs/<source_id>/<run_id>/``: ``run.json``, ``inputs.txt``, the stage manifests and
  reports, and the rejection records (ID, source, step, reason, detail; never the text);
- ``side-inputs/<source_id>/``: the run's side inputs, the files it read besides its
  documents (e.g. the Wikidata list, the Tatoeba license exceptions, the mevzuat pack
  record, the record of the license page copy), checked against the SHA-256 in the
  run's split manifest.

The copy of a license page is withheld: redistributing a site's page may be a copyright
question of its own, so only its record is published, and the copy goes to a separate
directory when one is given. ``README.md`` describes the folder and ``SHA256SUMS`` holds
the SHA-256 of every file in it. The folder is written to ``<output>.partial`` and renamed
when complete.

Every run must be complete, must belong to the release's processed version, and every
source of the release must have exactly one run. Rejection records with any field other
than the five above stop the command, so that no document text is published by mistake.
"""

from __future__ import annotations

import gzip
import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from the_turkish_commons.provenance import sha256_file, write_json_atomic

RUN_FILES = (
    "run.json",
    "inputs.txt",
    "manifest.split.json",
    "manifest.process.json",
    "report.split.json",
    "report.process.json",
)
"""Files every complete run has (``runner.run_source``)."""

REJECTION_FIELDS = frozenset({"id", "source_id", "step", "reason", "detail"})


class ProvenanceError(RuntimeError):
    """The records cannot be gathered: a run is incomplete, missing, out of the release,
    or its files changed since it ran."""


@dataclass(frozen=True)
class SideInput:
    name: str
    path: Path
    sha256: str
    withheld: bool = False


@dataclass(frozen=True)
class Run:
    directory: Path
    source_id: str
    run_id: str
    version: str
    side_inputs: tuple[SideInput, ...] = field(default=())


@dataclass(frozen=True)
class ProvenanceResult:
    output_dir: Path
    record: dict[str, Any]


def build_provenance(
    release_dir: Path,
    output_dir: Path,
    run_dirs: Sequence[Path],
    *,
    withheld_dir: Path | None = None,
) -> ProvenanceResult:
    """Copy the records of ``run_dirs`` into ``output_dir`` for the release in ``release_dir``."""
    release = _read_json(release_dir / "release.json", "release record")
    partial = output_dir.with_name(output_dir.name + ".partial")
    for path in (output_dir, partial, *([withheld_dir] if withheld_dir else [])):
        if path.exists():
            raise ProvenanceError(f"{path} already exists; remove it or choose another output")
    runs = [_read_run(directory) for directory in run_dirs]
    _check_runs(release, runs)

    files: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    for run in runs:
        target = partial / "runs" / run.source_id / run.run_id
        for name in RUN_FILES:
            _copy(run.directory / name, target / name)
        for rejections in sorted((run.directory / "rejections").glob("*/*.jsonl.gz")):
            _check_rejections(rejections)
            _copy(rejections, target / rejections.relative_to(run.directory))
        for side in run.side_inputs:
            relative = PurePosixPath("side-inputs", run.source_id, side.name)
            entry = {"source_id": run.source_id, "run_id": run.run_id, "file": str(relative)}
            if side.withheld:
                withheld.append({**entry, "sha256": side.sha256})
                if withheld_dir is not None:
                    _copy(side.path, withheld_dir / relative)
                continue
            _copy(side.path, partial / relative)
            files.append({**entry, "sha256": side.sha256})

    name = str(release["name"])
    readme = _readme(name, runs, withheld)
    if incremental := release.get("incremental"):
        readme += (
            "\nThis records only newly added sources. Previous runs remain under "
            "`provenance/`; the pinned parent release manifest is at "
            f"`{incremental['parent']['manifest_path']}`.\n"
        )
    (partial / "README.md").write_text(readme, encoding="utf-8")
    sums = sorted(path for path in partial.rglob("*") if path.is_file())
    (partial / "SHA256SUMS").write_text(
        "".join(f"{sha256_file(path)}  {path.relative_to(partial).as_posix()}\n" for path in sums),
        encoding="utf-8",
    )
    record = {
        "release": name,
        "runs": [{"source_id": run.source_id, "run_id": run.run_id} for run in runs],
        "side_inputs": files,
        "withheld": withheld,
        "files": len(sums) + 1,
    }
    partial.rename(output_dir)
    if withheld_dir is not None and withheld:
        write_json_atomic(withheld_dir / "withheld.json", withheld)
    return ProvenanceResult(output_dir, record)


def _read_json(path: Path, what: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ProvenanceError(f"cannot read the {what} {path}: {error}") from None
    if not isinstance(data, dict):
        raise ProvenanceError(f"the {what} {path} is not a JSON object")
    return data


def _read_run(directory: Path) -> Run:
    missing = [name for name in RUN_FILES if not (directory / name).is_file()]
    if missing:
        raise ProvenanceError(f"{directory} is not a complete run: {', '.join(missing)} missing")
    run = _read_json(directory / "run.json", "run record")
    manifest = _read_json(directory / "manifest.split.json", "split manifest")
    reader_config = manifest.get("config", {}).get("reader_config", {})
    copy = reader_config.get("license_snapshot") or {}
    recorded = {Path(item["path"]).name: item for item in manifest.get("inputs", [])}
    side_inputs = []
    for name in reader_config.get("side_inputs", []):
        item = recorded.get(name)
        if item is None:
            raise ProvenanceError(f"{directory}: side input {name} is not in the split manifest")
        path = Path(item["path"])
        if not path.is_file() or sha256_file(path) != item["sha256"]:
            raise ProvenanceError(
                f"{directory}: side input {path} is missing or has changed since the run"
            )
        side_inputs.append(SideInput(name, path, item["sha256"], withheld=name == copy.get("file")))
    return Run(
        directory,
        str(run["source_id"]),
        str(run["run_id"]),
        str(run["version"]),
        tuple(side_inputs),
    )


def _check_runs(release: dict[str, Any], runs: Sequence[Run]) -> None:
    version = Path(str(release["processed_dir"])).name
    for run in runs:
        if run.version != version:
            raise ProvenanceError(
                f"{run.directory} wrote into version {run.version!r}, "
                f"but the release was built from {version!r}"
            )
    released = {str(entry["source_id"]) for entry in release["sources"]}
    if incremental := release.get("incremental"):
        added = set(incremental["added_sources"])
        if not added or not added <= released:
            raise ProvenanceError("invalid additive source list")
        released = added
    given = [run.source_id for run in runs]
    twice = sorted({source for source in given if given.count(source) > 1})
    if twice:
        raise ProvenanceError(f"more than one run for {', '.join(twice)}; give the one released")
    if missing := sorted(released - set(given)):
        raise ProvenanceError(f"no run given for {', '.join(missing)}")
    if extra := sorted(set(given) - released):
        raise ProvenanceError(f"runs of sources that are not in the release: {', '.join(extra)}")


def _check_rejections(path: Path) -> None:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            fields = set(json.loads(line))
            if not fields <= REJECTION_FIELDS:
                extra = ", ".join(sorted(fields - REJECTION_FIELDS))
                raise ProvenanceError(f"{path}:{number}: a rejection record has {extra}")


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def _readme(name: str, runs: Sequence[Run], withheld: Sequence[dict[str, Any]]) -> str:
    lines = [
        f"# Provenance records of {name}",
        "",
        f"The records of the runs that produced release {name} (`release.json` in the dataset "
        "root), gathered by `ttc provenance` (`docs/provenance.md` in the code repository). No "
        "document text, raw dump or collected page is included.",
        "",
        "- `runs/<source_id>/<run_id>/`: for each source, the run whose output went into the "
        "release. `run.json` (source, snapshot, version, code version), `inputs.txt`, "
        "`manifest.<stage>.json` (configuration, code version, input hashes, environment), "
        "`report.<stage>.json` (counts) and `rejections/` (one record per left-out document: "
        "ID, step, reason, detail; never the text).",
        "- `side-inputs/<source_id>/`: the files each run read besides its documents, as the run "
        "used them; their SHA-256 is in the run's `manifest.split.json`.",
        "- `SHA256SUMS`: the SHA-256 of every file here.",
        "",
        "| Source | Run | Side inputs |",
        "|---|---|---|",
    ]
    for run in runs:
        names = ", ".join(f"`{side.name}`" for side in run.side_inputs if not side.withheld)
        lines.append(f"| `{run.source_id}` | `{run.run_id}` | {names or 'none'} |")
    if withheld:
        lines += [
            "",
            "The copies of the pages the licenses rest on are not published here: redistributing "
            "a site's page may be a copyright question of its own. They are kept in the "
            "project's own storage. Their records (`<copy>.json`) are in `side-inputs/`, and "
            "each document carries the copy's SHA-256 as `license_snapshot_sha256`.",
            "",
            "| File | SHA-256 |",
            "|---|---|",
            *(f"| `{entry['file']}` | `{entry['sha256']}` |" for entry in withheld),
        ]
    return "\n".join(lines) + "\n"
