"""Additive releases preserve the parent while filtering incoming sources."""

from __future__ import annotations

import gzip
import json
from functools import partial
from pathlib import Path

import pytest

from test_baseline import REVISION, TEXT, parent  # noqa: F401
from test_publish_script import check
from test_release import read, row, write
from the_turkish_commons.baseline import build_baseline_index, verify_baseline
from the_turkish_commons.cli import main
from the_turkish_commons.incremental import build_incremental_release
from the_turkish_commons.provenance import sha256_file
from the_turkish_commons.provenance_records import ProvenanceError, Run, _check_runs
from the_turkish_commons.release import ReleaseError


def test_append(parent: Path, tmp_path: Path) -> None:  # noqa: F811
    digest = sha256_file(parent / "release.json")
    baseline = verify_baseline(parent, revision=REVISION, manifest_sha256=digest)
    index = tmp_path / "index.sqlite"
    build_baseline_index(baseline, index)
    incoming = tmp_path / "delta"
    write(
        incoming / "cc_by_sa" / "new_tr" / "000_00000.parquet",
        [
            row("exact", "new_tr", TEXT, title="Deneme"),
            row("near", "new_tr", TEXT + " ek", title="Deneme"),
            row("short", "new_tr", "Farklı bir metin."),
            row("new", "new_tr", "Benzersiz yeni belge."),
            row("new2", "new_tr", "Benzersiz yeni belge."),
        ],
    )
    output = tmp_path / "release"
    result = build_incremental_release(
        incoming,
        output,
        name="v0.2.1",
        parent_dir=parent,
        parent_revision=REVISION,
        parent_manifest_sha256=digest,
        index=index,
    )
    record = result.record
    delta = record["incremental"]
    new_run = Run(tmp_path, "new_tr", "run", incoming.name)
    _check_runs(record, [new_run])
    with pytest.raises(ProvenanceError, match="not in the release"):
        _check_runs(record, [new_run, Run(tmp_path, "wikipedia_tr", "old", incoming.name)])
    assert delta["added_documents"] == 1
    assert delta["added_sources"] == ["new_tr"]
    assert delta["baseline_matches"] == {
        "baseline_exact": 1,
        "baseline_id": 1,
        "baseline_near": 1,
    }
    for shard in baseline.shards:
        assert (output / shard.path).read_bytes() == (parent / shard.path).read_bytes()
    assert sha256_file(output / delta["parent"]["manifest_path"]) == digest
    assert read(output / delta["added_outputs"][0]["path"])[0]["id"] == "new"
    for reason in delta["baseline_matches"]:
        with gzip.open(output / "rejections" / f"{reason}.jsonl.gz", "rt") as handle:
            entries = [json.loads(line) for line in handle]
        assert len(entries) == 1 and "text" not in entries[0]
    assert not list(output.rglob("*.sqlite"))
    checked = check(output)
    assert checked.returncode == 0, checked.stderr
    assert (
        verify_baseline(
            output,
            revision="b" * 40,
            manifest_sha256=sha256_file(output / "release.json"),
        ).documents
        == 3
    )
    (output / delta["parent"]["manifest_path"]).write_text("{}")
    assert check(output).returncode != 0


def test_refuse_overlap_and_empty(parent: Path, tmp_path: Path) -> None:  # noqa: F811
    digest = sha256_file(parent / "release.json")
    index = tmp_path / "index.sqlite"
    build_baseline_index(
        verify_baseline(parent, revision=REVISION, manifest_sha256=digest),
        index,
    )
    incoming = tmp_path / "incoming"
    output = tmp_path / "out"
    build = partial(
        build_incremental_release,
        name="v0.2.1",
        parent_dir=parent,
        parent_revision=REVISION,
        parent_manifest_sha256=digest,
        index=index,
    )
    path = incoming / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet"
    write(path, [row("fresh", "wikipedia_tr", "Yeni.")])
    with pytest.raises(ReleaseError, match="new sources"):
        build(incoming, output)
    path.unlink()
    write(
        incoming / "cc_by_sa" / "new_tr" / "000_00000.parquet",
        [row("exact", "new_tr", TEXT, title="Deneme")],
    )
    with pytest.raises(ReleaseError, match="no new documents"):
        build(incoming, output)
    assert not output.exists()
    assert sha256_file(parent / "release.json") == digest


def test_cli_requires_all_parent_options(tmp_path: Path) -> None:
    assert (
        main(
            [
                "release",
                str(tmp_path),
                str(tmp_path / "out"),
                "--name",
                "v0.3",
                "--parent",
                str(tmp_path),
            ]
        )
        == 1
    )
