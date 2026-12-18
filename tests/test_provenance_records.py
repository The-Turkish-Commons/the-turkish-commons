"""ttc provenance: the records of the runs behind a release, gathered for publishing."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from synthetic import (
    mixed_records,
    snapshot_inputs,
    write_jsonl_gz,
    write_license_snapshot,
)
from test_tatoeba_source import EXPORT, LICENSES, LINES, write_export, write_licenses
from the_turkish_commons import cli
from the_turkish_commons.config import parse_config
from the_turkish_commons.provenance_records import (
    RUN_FILES,
    ProvenanceError,
    build_provenance,
)
from the_turkish_commons.release import build_release
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources.tatoeba import SOURCE as TATOEBA

VERSION = "v0.0"


def run(tmp_path: Path, data: dict[str, Any]) -> Path:
    base = {"data_dir": str(tmp_path / "data"), "version": VERSION, "snapshot": "2026-12-12"}
    return run_source(parse_config(base | data, tmp_path)).interim_dir


@pytest.fixture
def release(tmp_path: Path) -> tuple[Path, list[Path]]:
    """A release of two runs: a JSONL source and Tatoeba with its side inputs."""
    inputs = tmp_path / "in"
    write_jsonl_gz(inputs / "docs.jsonl.gz", mixed_records(12))
    write_export(inputs / EXPORT, LINES)
    write_licenses(inputs / LICENSES)
    write_license_snapshot(inputs, TATOEBA.license_page)
    jsonl = run(
        tmp_path,
        {
            "source": "jsonl",
            "run_id": "jsonl-run",
            "inputs": [{"path": str(inputs / "docs.jsonl.gz")}],
            "source_options": {"source_id": "fixture_src"},
        },
    )
    tatoeba = run(
        tmp_path,
        {
            "source": "tatoeba",
            "run_id": "tatoeba-run",
            "inputs": [
                *({"path": str(inputs / name)} for name in (EXPORT, LICENSES, f"{LICENSES}.json")),
                *snapshot_inputs(inputs),
            ],
            "source_options": {"licenses": LICENSES},
            "license_snapshot": "license.html",
        },
    )
    output = tmp_path / "release"
    build_release(tmp_path / "data" / "processed" / VERSION, output, name=VERSION)
    return output, [jsonl, tatoeba]


def files_under(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def test_build_provenance(tmp_path: Path, release: tuple[Path, list[Path]]) -> None:
    release_dir, runs = release
    output = tmp_path / "provenance" / VERSION
    withheld = tmp_path / "withheld"
    result = build_provenance(release_dir, output, runs, withheld_dir=withheld)

    files = files_under(output)
    for source_id, run_id in (("fixture_src", "jsonl-run"), ("tatoeba", "tatoeba-run")):
        for name in RUN_FILES:
            assert f"runs/{source_id}/{run_id}/{name}" in files
    rejections = {name for name in files if "/rejections/" in name}
    assert rejections == {
        "runs/fixture_src/jsonl-run/rejections/validate/00000.jsonl.gz",
        "runs/tatoeba/tatoeba-run/rejections/reader/00000.jsonl.gz",
    }
    side_inputs = {name for name in files if name.startswith("side-inputs/")}
    assert side_inputs == {
        "side-inputs/tatoeba/licenses.tsv",
        "side-inputs/tatoeba/licenses.tsv.json",
        "side-inputs/tatoeba/license.html.json",
    }
    # The copy of the license page is withheld and goes to its own directory.
    assert "side-inputs/tatoeba/license.html" not in files
    copy = withheld / "side-inputs" / "tatoeba" / "license.html"
    assert copy.read_bytes() == (tmp_path / "in" / "license.html").read_bytes()
    assert result.record["withheld"] == [
        {
            "source_id": "tatoeba",
            "run_id": "tatoeba-run",
            "file": "side-inputs/tatoeba/license.html",
            "sha256": hashlib.sha256(copy.read_bytes()).hexdigest(),
        }
    ]
    assert json.loads((withheld / "withheld.json").read_text()) == result.record["withheld"]

    sums = (output / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert {line.split("  ", 1)[1] for line in sums} == files - {"SHA256SUMS"}
    for line in sums:
        digest, name = line.split("  ", 1)
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest
    readme = (output / "README.md").read_text(encoding="utf-8")
    assert "# Provenance records of v0.0" in readme
    row = "| `tatoeba` | `tatoeba-run` | `license.html.json`, `licenses.tsv`, `licenses.tsv.json` |"
    assert row in readme
    assert "| `fixture_src` | `jsonl-run` | none |" in readme
    assert "`side-inputs/tatoeba/license.html`" in readme
    assert not output.with_name(f"{VERSION}.partial").exists()


def test_cli(tmp_path: Path, release: tuple[Path, list[Path]]) -> None:
    release_dir, runs = release
    output = tmp_path / "provenance"
    arguments = ["provenance", str(release_dir), str(output)]
    for directory in runs:
        arguments += ["--run", str(directory)]
    assert cli.main(arguments) == 0
    assert (output / "SHA256SUMS").is_file()
    assert cli.main(arguments) == 1  # never overwrites


def test_every_source_needs_its_run(tmp_path: Path, release: tuple[Path, list[Path]]) -> None:
    release_dir, (jsonl, tatoeba) = release
    with pytest.raises(ProvenanceError, match="no run given for tatoeba"):
        build_provenance(release_dir, tmp_path / "out", [jsonl])
    with pytest.raises(ProvenanceError, match="more than one run for tatoeba"):
        build_provenance(release_dir, tmp_path / "out", [jsonl, tatoeba, tatoeba])


def test_runs_must_belong_to_the_release(tmp_path: Path, release: tuple[Path, list[Path]]) -> None:
    release_dir, (jsonl, tatoeba) = release
    record = json.loads((tatoeba / "run.json").read_text(encoding="utf-8"))
    (tatoeba / "run.json").write_text(json.dumps(record | {"version": "v9"}), encoding="utf-8")
    with pytest.raises(ProvenanceError, match="wrote into version 'v9'"):
        build_provenance(release_dir, tmp_path / "out", [jsonl, tatoeba])


def test_incomplete_runs_are_refused(tmp_path: Path, release: tuple[Path, list[Path]]) -> None:
    release_dir, (jsonl, tatoeba) = release
    (tatoeba / "report.process.json").unlink()
    with pytest.raises(ProvenanceError, match=r"not a complete run: report\.process\.json missing"):
        build_provenance(release_dir, tmp_path / "out", [jsonl, tatoeba])


def test_changed_side_inputs_are_refused(tmp_path: Path, release: tuple[Path, list[Path]]) -> None:
    release_dir, (jsonl, tatoeba) = release
    raw = next((tmp_path / "data" / "raw" / "tatoeba").rglob(LICENSES))
    raw.write_text(raw.read_text(encoding="utf-8") + "999\tPROBLEM\n", encoding="utf-8")
    with pytest.raises(ProvenanceError, match="has changed since the run"):
        build_provenance(release_dir, tmp_path / "out", [jsonl, tatoeba])
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.partial").exists()


def test_rejection_records_never_carry_text(
    tmp_path: Path, release: tuple[Path, list[Path]]
) -> None:
    release_dir, (jsonl, tatoeba) = release
    path = next((tatoeba / "rejections").rglob("*.jsonl.gz"))
    record = {"id": "x", "source_id": "tatoeba", "step": "reader", "reason": "r", "text": "Metin."}
    path.write_bytes(gzip.compress((json.dumps(record) + "\n").encode()))
    with pytest.raises(ProvenanceError, match="a rejection record has text"):
        build_provenance(release_dir, tmp_path / "out", [jsonl, tatoeba])
