"""End-to-end tests: split -> process on synthetic data, including resuming."""

from __future__ import annotations

import gzip
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from datatrove.pipeline.readers.jsonl import JsonlReader

from synthetic import (
    CrashingRule,
    doc_token,
    mixed_records,
    read_jsonl_gz,
    toy_spam_rule,
    write_jsonl_gz,
)
from ttc.dt.stages import (
    PROCESS_STAGE,
    SPLIT_STAGE,
    RunLayout,
    build_process_stage,
    build_split_stage,
    run_stage,
)
from ttc.dt.writers import REJECTION_FIELDS
from ttc.provenance import ManifestMismatchError
from ttc.schema import ARROW_SCHEMA, SCHEMA_VERSION

DOCS = 60
TASKS = 3
VERSION = "test-version"


def metrics(report: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Report entries keyed by step name without datatrove's type prefix."""
    return {entry["step"].split(": ", 1)[1]: entry["metrics"] for entry in report}


def expected_outcomes() -> tuple[dict[str, str], set[str], set[str]]:
    """(kept id -> subset, ids rejected as spam, ids rejected by validation)."""
    kept: dict[str, str] = {}
    spam: set[str] = set()
    invalid: set[str] = set()
    for record in mixed_records(DOCS):
        if "SPAM" in record["text"]:
            spam.add(record["id"])
        elif record["metadata"]["license"] == "CC-BY-NC-4.0":
            invalid.add(record["id"])
        elif record["metadata"]["license"] == "CC0-1.0":
            kept[record["id"]] = "cc0"
        else:
            kept[record["id"]] = "cc_by_sa"
    return kept, spam, invalid


@pytest.fixture
def split_run(tmp_path: Path) -> RunLayout:
    """Raw input as one file, split into several small shards."""
    raw = write_jsonl_gz(tmp_path / "raw" / "fixture.jsonl.gz", mixed_records(DOCS))
    layout = RunLayout(tmp_path / "interim" / "fixture_src" / "run-1")
    reader = JsonlReader(str(raw.parent), add_file_path=False)
    stage = build_split_stage(reader, layout, pipeline_version=VERSION, shard_size=2_000)
    report = run_stage(stage, layout, inputs=[raw])
    assert metrics(report)["🐿 Jsonl"]["total"] == DOCS
    assert len(shard_files(layout)) >= 2 * TASKS
    return layout


def shard_files(layout: RunLayout) -> list[Path]:
    return sorted(layout.shards_dir.glob("*.jsonl.gz"))


def read_output(output_dir: Path) -> dict[str, str]:
    """Processed rows as id -> subset, checking schema and uniqueness on the way."""
    rows: dict[str, str] = {}
    for path in sorted(output_dir.rglob("*.parquet")):
        table = pq.read_table(path)
        assert table.schema.remove_metadata().equals(ARROW_SCHEMA.remove_metadata())
        assert table.schema.metadata[b"ttc_schema_version"] == SCHEMA_VERSION.encode()
        subset = path.parent.name
        for doc_id, license_id in zip(
            table.column("id").to_pylist(), table.column("license").to_pylist(), strict=True
        ):
            assert doc_id not in rows, f"duplicate document {doc_id}"
            assert (subset == "cc0") == (license_id == "CC0-1.0")
            rows[doc_id] = subset
        assert set(table.column("pipeline_version").to_pylist()) == {VERSION}
    return rows


def read_rejections(layout: RunLayout) -> list[dict[str, Any]]:
    return read_jsonl_gz(sorted(layout.rejections_dir.rglob("*.jsonl.gz")))


def test_end_to_end(split_run: RunLayout, tmp_path: Path) -> None:
    layout = split_run
    output_dir = tmp_path / "processed" / "v0.0"
    stage = build_process_stage(
        layout,
        output_dir,
        pipeline_version=VERSION,
        filters=[("toy_spam", toy_spam_rule)],
        tasks=TASKS,
    )
    report = run_stage(stage, layout, inputs=shard_files(layout))
    kept, spam, invalid = expected_outcomes()

    assert read_output(output_dir) == kept
    assert {p.name for p in output_dir.iterdir()} == {"cc0", "cc_by_sa"}

    rejections = read_rejections(layout)
    assert all(set(r) == set(REJECTION_FIELDS) for r in rejections)
    by_step: dict[str, set[str]] = {}
    for record in rejections:
        by_step.setdefault(record["step"], set()).add(record["id"])
    assert by_step == {"toy_spam": spam, "validate": invalid}
    assert all("license:not_allowed" in r["detail"] for r in rejections if r["step"] == "validate")
    for path in layout.rejections_dir.rglob("*.jsonl.gz"):
        assert "sentetik" not in gzip.decompress(path.read_bytes()).decode()

    steps = metrics(report)
    assert steps["ttc:shards"]["documents"] == DOCS
    assert steps["ttc:toy_spam"]["dropped_toy_spam"] == len(spam)
    assert steps["ttc:validate"]["dropped_invalid_record"] == len(invalid)
    assert steps["ttc:validate"]["invalid_license_not_allowed"] == len(invalid)
    assert steps["📒 Parquet"]["total"] == len(kept)

    for stage_name in (SPLIT_STAGE, PROCESS_STAGE):
        manifest = json.loads(layout.manifest_path(stage_name).read_text())
        assert manifest["run_id"] == "run-1"
        assert manifest["pipeline_version"] == VERSION
        assert all(len(entry["sha256"]) == 64 for entry in manifest["inputs"])
        assert layout.report_path(stage_name).exists()


def test_resume_after_crash(split_run: RunLayout, tmp_path: Path) -> None:
    layout = split_run
    output_dir = tmp_path / "processed" / "v0.0"
    shards = shard_files(layout)

    # Crash in the last task, so that earlier tasks complete before it.
    crash_shard = next(i for i in reversed(range(len(shards))) if i % TASKS == TASKS - 1)
    first_line = json.loads(gzip.decompress(shards[crash_shard].read_bytes()).splitlines()[0])
    token = next(doc_token(i) for i in range(DOCS) if doc_token(i) in first_line["text"])
    flag = tmp_path / "crash.flag"
    flag.touch()

    def build() -> Any:
        return build_process_stage(
            layout,
            output_dir,
            pipeline_version=VERSION,
            filters=[("toy_spam", toy_spam_rule), ("crash", CrashingRule(flag, token))],
            tasks=TASKS,
        )

    with pytest.raises(RuntimeError, match="simulated crash"):
        run_stage(build(), layout, inputs=shards)
    completions = layout.logs_dir(PROCESS_STAGE) / "completions"
    assert sorted(p.name for p in completions.iterdir()) == ["00000", "00001"]

    flag.unlink()
    report = run_stage(build(), layout, inputs=shards)

    kept, spam, invalid = expected_outcomes()
    assert read_output(output_dir) == kept
    rejected_ids = Counter(r["id"] for r in read_rejections(layout))
    assert set(rejected_ids) == spam | invalid
    assert max(rejected_ids.values()) == 1

    # datatrove's stats.json only covers the relaunch; the merged report covers all tasks.
    relaunch_stats = json.loads((layout.logs_dir(PROCESS_STAGE) / "stats.json").read_text())
    relaunch_docs = relaunch_stats[0]["stats"]["documents"]
    relaunch_docs = relaunch_docs["total"] if isinstance(relaunch_docs, dict) else relaunch_docs
    assert relaunch_docs < DOCS
    assert metrics(report)["ttc:shards"]["documents"] == DOCS


def test_resume_with_different_task_count_is_refused(split_run: RunLayout, tmp_path: Path) -> None:
    layout = split_run
    output_dir = tmp_path / "processed" / "v0.0"
    shards = shard_files(layout)
    run_stage(
        build_process_stage(layout, output_dir, pipeline_version=VERSION, tasks=TASKS),
        layout,
        inputs=shards,
    )
    with pytest.raises(ManifestMismatchError, match="config"):
        run_stage(
            build_process_stage(layout, output_dir, pipeline_version=VERSION, tasks=TASKS + 1),
            layout,
            inputs=shards,
        )


def test_parallel_workers(split_run: RunLayout, tmp_path: Path) -> None:
    """Steps must survive pickling into worker processes."""
    layout = split_run
    output_dir = tmp_path / "processed" / "v0.0"
    stage = build_process_stage(
        layout,
        output_dir,
        pipeline_version=VERSION,
        filters=[("toy_spam", toy_spam_rule)],
        tasks=TASKS,
        workers=2,
    )
    run_stage(stage, layout, inputs=shard_files(layout))
    kept, _, _ = expected_outcomes()
    assert read_output(output_dir) == kept


def test_step_names_must_be_unique(split_run: RunLayout, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unique"):
        build_process_stage(
            split_run,
            tmp_path / "out",
            pipeline_version=VERSION,
            filters=[("toy_spam", toy_spam_rule), ("toy_spam", toy_spam_rule)],
        )
    with pytest.raises(ValueError, match="unique"):
        build_process_stage(
            split_run,
            tmp_path / "out",
            pipeline_version=VERSION,
            filters=[("validate", toy_spam_rule)],
        )
