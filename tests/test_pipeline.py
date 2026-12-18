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
    Case,
    CrashingRule,
    FakeLanguageIdentifier,
    doc_token,
    make_record,
    mixed_records,
    read_jsonl_gz,
    toy_spam_rule,
    write_jsonl_gz,
)
from the_turkish_commons.dt.stages import (
    PROCESS_STAGE,
    SPLIT_STAGE,
    LanguageSettings,
    RunLayout,
    build_process_stage,
    build_split_stage,
    run_stage,
)
from the_turkish_commons.dt.writers import REJECTION_FIELDS
from the_turkish_commons.provenance import ManifestMismatchError
from the_turkish_commons.schema import ARROW_SCHEMA, SCHEMA_VERSION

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


def split(tmp_path: Path, records: list[dict[str, Any]]) -> RunLayout:
    """Write raw input as one file and split it into several small shards."""
    raw = write_jsonl_gz(tmp_path / "raw" / "fixture.jsonl.gz", records)
    layout = RunLayout(tmp_path / "interim" / "fixture_src" / "run-1")
    reader = JsonlReader(str(raw.parent), add_file_path=False)
    stage = build_split_stage(reader, layout, pipeline_version=VERSION, shard_size=2_000)
    report = run_stage(stage, layout, inputs=[raw])
    assert metrics(report)["🐿 Jsonl"]["total"] == len(records)
    assert len(shard_files(layout)) >= 2 * TASKS
    return layout


@pytest.fixture
def split_run(tmp_path: Path) -> RunLayout:
    return split(tmp_path, mixed_records(DOCS))


def shard_files(layout: RunLayout) -> list[Path]:
    return sorted(layout.shards_dir.glob("*.jsonl.gz"))


def read_output(output_dir: Path) -> dict[str, dict[str, Any]]:
    """Processed rows by id (plus their subset), checking schema and uniqueness on the way."""
    rows: dict[str, dict[str, Any]] = {}
    for path in sorted(output_dir.rglob("*.parquet")):
        table = pq.read_table(path)
        assert table.schema.remove_metadata().equals(ARROW_SCHEMA.remove_metadata())
        assert table.schema.metadata[b"ttc_schema_version"] == SCHEMA_VERSION.encode()
        subset, folder = path.parent.parent.name, path.parent.name  # <subset>/<source_id>/
        for row in table.to_pylist():
            assert row["id"] not in rows, f"duplicate document {row['id']}"
            assert folder == row["source_id"]
            assert (subset == "cc0") == (row["license"] == "CC0-1.0")
            assert row["pipeline_version"] == VERSION
            rows[row["id"]] = row | {"subset": subset}
    return rows


def subsets(rows: dict[str, dict[str, Any]]) -> dict[str, str]:
    return {doc_id: row["subset"] for doc_id, row in rows.items()}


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

    rows = read_output(output_dir)
    assert subsets(rows) == kept
    assert {p.name for p in output_dir.iterdir()} == {"cc0", "cc_by_sa"}
    for case in map(Case, range(DOCS)):
        doc_id = case.record()["id"]
        if doc_id in rows:
            assert rows[doc_id]["text"] == case.expected_text()
            expected_pii = [{"type": "email", "count": 1}] if case.email else []
            assert rows[doc_id]["pii_redactions"] == expected_pii
            assert rows[doc_id]["lang"] is None
            assert rows[doc_id]["lid_score"] is None
            assert rows[doc_id]["non_latin_ratio"] == 0.0
            assert rows[doc_id]["quality_flags"] == []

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
    cases = [Case(i) for i in range(DOCS)]
    assert steps["ttc:shards"]["documents"] == DOCS
    assert steps["ttc:fix_mojibake"]["utf8_mojibake"] == sum(c.mojibake for c in cases)
    assert steps["ttc:normalize"]["changed"] == sum(c.messy for c in cases)
    assert steps["ttc:mask_pii"]["email"] == sum(c.email for c in cases)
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
    config = json.loads(layout.manifest_path(PROCESS_STAGE).read_text())["config"]
    assert config["transforms"] == ["fix_mojibake", "normalize", "mask_pii"]
    assert config["filters"] == [
        {"step": "toy_spam", "rule": {"type": "synthetic.toy_spam_rule"}, "mode": "drop"}
    ]
    assert config["script"] == {
        "type": "the_turkish_commons.core.script.ScriptRule",
        "params": {"paragraph_threshold": 0.3, "min_paragraph_letters": 20},
    }
    assert config["language"] is None


def test_flag_mode_and_script_marks(tmp_path: Path) -> None:
    foreign = make_record(DOCS)
    foreign["text"] = (
        f"Kuşlar göçer {doc_token(DOCS)}.\n\n"
        "Перелётные птицы зимуют на юге и возвращаются весной в свои гнёзда."
    )
    records = [*mixed_records(DOCS), foreign]
    layout = split(tmp_path, records)
    output_dir = tmp_path / "processed" / "v0.0"
    stage = build_process_stage(
        layout,
        output_dir,
        pipeline_version=VERSION,
        filters=[("toy_spam", toy_spam_rule)],
        flag_steps={"toy_spam"},
        tasks=TASKS,
    )
    run_stage(stage, layout, inputs=shard_files(layout))

    kept, spam, _ = expected_outcomes()
    rows = read_output(output_dir)
    assert set(rows) == set(kept) | spam | {foreign["id"]}
    assert all(rows[doc_id]["quality_flags"] == ["toy_spam"] for doc_id in spam)
    assert rows[foreign["id"]]["quality_flags"] == ["non_latin_paragraph"]
    assert 0.5 < rows[foreign["id"]]["non_latin_ratio"] < 1.0
    assert {r["step"] for r in read_rejections(layout)} == {"validate"}
    config = json.loads(layout.manifest_path(PROCESS_STAGE).read_text())["config"]
    assert config["filters"][0]["mode"] == "flag"


def test_flag_steps_must_be_filters(split_run: RunLayout, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="flag_steps"):
        build_process_stage(
            split_run,
            tmp_path / "out",
            pipeline_version=VERSION,
            filters=[("toy_spam", toy_spam_rule)],
            flag_steps={"other"},
        )


def test_language_identification(tmp_path: Path) -> None:
    english = make_record(DOCS)
    english["text"] = f"This is an English sentence {doc_token(DOCS)} without Turkish letters."
    layout = split(tmp_path, [*mixed_records(DOCS), english])
    output_dir = tmp_path / "processed" / "v0.0"
    language = LanguageSettings(FakeLanguageIdentifier(), frozenset({"tur_Latn"}), min_score=0.5)
    stage = build_process_stage(
        layout, output_dir, pipeline_version=VERSION, language=language, tasks=TASKS
    )
    run_stage(stage, layout, inputs=shard_files(layout))

    rows = read_output(output_dir)
    assert english["id"] not in rows
    assert all(row["lang"] == "tur_Latn" for row in rows.values())
    assert all(row["lang_score"] == pytest.approx(0.9) for row in rows.values())
    assert all(row["lid_score"] == pytest.approx(0.9) for row in rows.values())
    rejected = [r for r in read_rejections(layout) if r["step"] == "language"]
    assert rejected == [
        {
            "id": english["id"],
            "source_id": "fixture_src",
            "step": "language",
            "reason": "wrong_language",
            "detail": "eng_Latn:0.900",
        }
    ]
    config = json.loads(layout.manifest_path(PROCESS_STAGE).read_text())["config"]
    assert config["language"] == {
        "identifier": {"type": "synthetic.FakeLanguageIdentifier", "params": {"score": 0.9}},
        "languages": ["tur_Latn"],
        "min_score": 0.5,
        "mode": "drop",
        "min_chars": 0,
        "min_turkish": None,
    }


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
    assert subsets(read_output(output_dir)) == kept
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
    assert subsets(read_output(output_dir)) == kept


def test_step_names_must_be_unique(split_run: RunLayout, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unique"):
        build_process_stage(
            split_run,
            tmp_path / "out",
            pipeline_version=VERSION,
            filters=[("toy_spam", toy_spam_rule), ("toy_spam", toy_spam_rule)],
        )
    for reserved in ("validate", "normalize", "mask_pii", "language", "script", "reader"):
        with pytest.raises(ValueError, match="unique"):
            build_process_stage(
                split_run,
                tmp_path / "out",
                pipeline_version=VERSION,
                filters=[(reserved, toy_spam_rule)],
            )
