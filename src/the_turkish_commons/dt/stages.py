"""Pipeline stages and how to run them resumably.

A source run has two stages:

1. ``split``: a source reader turns raw files into JSONL shards. datatrove
   distributes whole files to tasks, so a single large dump would otherwise be
   one task; small shards let the next stage run in parallel and resume at a
   fine granularity. Documents the reader marked as rejected are dropped here,
   with rejection records under the ``reader`` step. If the run has a copy of the
   source's license page, every document gets its SHA-256.
2. ``process``: shards go through the standard transforms (mojibake repair,
   normalization, PII masking), foreign-script marking, the source's filters
   (each dropping or only flagging), optional language identification and
   schema validation into Parquet, with rejection records per step.

Both stages run under datatrove's ``LocalPipelineExecutor``, which records
completed tasks and skips them when relaunched. ``run_stage`` adds a manifest
check before running and a stats report merged over all completed tasks after.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import types
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from datatrove.executor.local import LocalPipelineExecutor
from datatrove.pipeline.base import PipelineStep
from datatrove.utils.stats import MetricStats, PipelineStats

from the_turkish_commons.core.decision import TextRule, is_valid_label
from the_turkish_commons.core.language import LanguageIdentifier
from the_turkish_commons.core.mojibake import fix_mojibake
from the_turkish_commons.core.normalize import normalize_text
from the_turkish_commons.core.pii import mask_pii
from the_turkish_commons.core.script import ScriptRule
from the_turkish_commons.dt.readers import ShardReader
from the_turkish_commons.dt.steps import (
    DROP,
    FLAG,
    LANGUAGE_STEP,
    READER_STEP,
    SCRIPT_STEP,
    VALIDATE_STEP,
    CoreFilter,
    CoreTransform,
    LanguageFilter,
    LicenseSnapshotStamp,
    PiiMasker,
    ReaderRejections,
    SchemaValidator,
    ScriptMarker,
)
from the_turkish_commons.dt.writers import (
    DEFAULT_PARQUET_FILE_SIZE,
    DEFAULT_SHARD_SIZE,
    processed_writer,
    rejection_writer,
    shard_writer,
)
from the_turkish_commons.license_snapshot import LicenseSnapshot
from the_turkish_commons.provenance import (
    InputFile,
    RunManifest,
    ensure_run_manifest,
    write_json_atomic,
)
from the_turkish_commons.schema import SCHEMA_VERSION

logger = logging.getLogger(__name__)

SPLIT_STAGE = "split"
PROCESS_STAGE = "process"

TRANSFORM_STEPS = ("fix_mojibake", "normalize", "mask_pii")
"""Steps every process stage runs first, in this order. They are not optional:
the schema requires NFC text and the content policy requires PII masking."""

RESERVED_STEPS = frozenset(
    {*TRANSFORM_STEPS, SCRIPT_STEP, READER_STEP, LANGUAGE_STEP, VALIDATE_STEP}
)


@dataclass(frozen=True)
class RunLayout:
    """Directory layout of one source run, e.g. ``data/interim/<source>/<run_id>/``.

    ``root`` contains ``shards/``, ``rejections/<step>/``, ``logs/<stage>/``
    (datatrove logs, per-task stats and completion markers) and
    ``manifest.<stage>.json`` / ``report.<stage>.json`` files.
    """

    root: Path

    @property
    def run_id(self) -> str:
        return self.root.name

    @property
    def shards_dir(self) -> Path:
        return self.root / "shards"

    @property
    def rejections_dir(self) -> Path:
        return self.root / "rejections"

    def logs_dir(self, stage: str) -> Path:
        return self.root / "logs" / stage

    def manifest_path(self, stage: str) -> Path:
        return self.root / f"manifest.{stage}.json"

    def report_path(self, stage: str) -> Path:
        return self.root / f"report.{stage}.json"


@dataclass(frozen=True)
class Stage:
    """A configured stage, ready to run with ``run_stage``."""

    name: str
    executor: LocalPipelineExecutor
    config: dict[str, Any]
    pipeline_version: str


class StageIncompleteError(RuntimeError):
    """Some tasks of a stage did not complete."""


@dataclass(frozen=True)
class LanguageSettings:
    """Language identification for a process stage."""

    identifier: LanguageIdentifier
    languages: frozenset[str]
    min_score: float
    mode: str = DROP
    """``drop`` rejects documents in other languages or below ``min_score``; ``flag`` only
    adds the reason to ``quality_flags``."""
    min_chars: int = 0
    """Prose shorter than this is identified but neither flagged nor dropped."""
    min_turkish: float | None = None
    """When set, documents are judged by their probability of Turkish alone."""


def _qualname(obj: object) -> str:
    named = isinstance(obj, type | types.FunctionType | types.BuiltinFunctionType)
    target = obj if named else type(obj)
    return f"{getattr(target, '__module__', '?')}.{getattr(target, '__qualname__', '?')}"


def _describe(obj: object) -> dict[str, Any]:
    """Identify a rule or model for the manifest, including its parameters if it is a dataclass."""
    description: dict[str, Any] = {"type": _qualname(obj)}
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        description["params"] = json.loads(json.dumps(dataclasses.asdict(obj), default=str))
    return description


def build_split_stage(
    reader: PipelineStep,
    layout: RunLayout,
    *,
    pipeline_version: str,
    tasks: int = 1,
    workers: int = 1,
    shard_size: int = DEFAULT_SHARD_SIZE,
    reader_config: dict[str, Any] | None = None,
    license_snapshot: LicenseSnapshot | None = None,
) -> Stage:
    """Stage 1: ``reader`` -> reader rejections -> [license page SHA-256] -> JSONL shards.

    ``reader_config`` should describe the reader's settings; it is recorded in
    the manifest so that a resumed run cannot silently use different ones. With
    ``license_snapshot``, every kept document gets the copy's SHA-256 as
    ``license_snapshot_sha256``; its ``license_evidence`` must be the copied page.
    """
    pipeline: list[PipelineStep | Callable[..., Any]] = [
        reader,
        ReaderRejections(rejection_writer(layout.rejections_dir, READER_STEP)),
    ]
    if license_snapshot is not None:
        pipeline.append(LicenseSnapshotStamp(license_snapshot.evidence, license_snapshot.sha256))
    pipeline.append(shard_writer(layout.shards_dir, max_file_size=shard_size))
    executor = LocalPipelineExecutor(
        pipeline=pipeline,
        tasks=tasks,
        workers=workers,
        logging_dir=str(layout.logs_dir(SPLIT_STAGE)),
    )
    config = {
        "reader": _qualname(reader),
        "reader_config": reader_config or {},
        "tasks": tasks,
        "shard_size": shard_size,
    }
    return Stage(SPLIT_STAGE, executor, config, pipeline_version)


def build_process_stage(
    layout: RunLayout,
    output_dir: Path,
    *,
    pipeline_version: str,
    filters: Sequence[tuple[str, TextRule]] = (),
    flag_steps: Collection[str] = (),
    script: ScriptRule | None = None,
    language: LanguageSettings | None = None,
    tasks: int = 1,
    workers: int = 1,
    parquet_file_size: int = DEFAULT_PARQUET_FILE_SIZE,
) -> Stage:
    """Stage 2: shards -> transforms -> script -> filters -> language -> validation -> Parquet.

    The transforms in ``TRANSFORM_STEPS`` always run first, then the ``script``
    step records ``non_latin_ratio`` and flags mostly non-Latin paragraphs
    (``script`` overrides its default rule). ``filters`` is a sequence of
    ``(step, rule)`` pairs applied next, in order; each step writes its
    rejections to ``layout.rejections_dir / step``, except the steps named in
    ``flag_steps``, which only add their reason to ``quality_flags``. With
    ``language``, the language is identified after the filters (so that
    cheaper, more specific filters give the rejection reason first) and stored
    in ``lang``, ``lang_score`` and ``lid_score``; without it, those fields stay
    null.

    ``workers`` only affects speed, so it is not part of the recorded config;
    ``tasks`` determines how shards are assigned and must not change when
    resuming.
    """
    steps = [step for step, _ in filters]
    for step in steps:
        if not is_valid_label(step):
            raise ValueError(f"step must be a snake_case label, got {step!r}")
    if len(set(steps)) != len(steps) or RESERVED_STEPS & set(steps):
        raise ValueError(
            f"step names must be unique and not one of {sorted(RESERVED_STEPS)}: {steps}"
        )
    unknown_flag_steps = sorted(set(flag_steps) - set(steps))
    if unknown_flag_steps:
        raise ValueError(f"flag_steps must name filter steps, got {unknown_flag_steps}")
    script_rule = script or ScriptRule()
    modes = {step: FLAG if step in flag_steps else DROP for step in steps}

    pipeline: list[PipelineStep | Callable[..., Any]] = [
        ShardReader(layout.shards_dir),
        CoreTransform("fix_mojibake", fix_mojibake),
        CoreTransform("normalize", normalize_text),
        PiiMasker("mask_pii", mask_pii),
        ScriptMarker(script_rule),
    ]
    pipeline += [
        CoreFilter(
            step,
            rule,
            rejections=rejection_writer(layout.rejections_dir, step),
            mode=modes[step],
        )
        for step, rule in filters
    ]
    if language is not None:
        pipeline.append(
            LanguageFilter(
                language.identifier,
                language.languages,
                language.min_score,
                rejections=rejection_writer(layout.rejections_dir, LANGUAGE_STEP),
                mode=language.mode,
                min_chars=language.min_chars,
                min_turkish=language.min_turkish,
            )
        )
    pipeline.append(
        SchemaValidator(
            pipeline_version, rejections=rejection_writer(layout.rejections_dir, VALIDATE_STEP)
        )
    )
    pipeline.append(processed_writer(output_dir, max_file_size=parquet_file_size))
    executor = LocalPipelineExecutor(
        pipeline=pipeline,
        tasks=tasks,
        workers=workers,
        logging_dir=str(layout.logs_dir(PROCESS_STAGE)),
    )
    config = {
        "transforms": list(TRANSFORM_STEPS),
        "script": _describe(script_rule),
        "filters": [
            {"step": step, "rule": _describe(rule), "mode": modes[step]} for step, rule in filters
        ],
        "language": None
        if language is None
        else {
            "identifier": _describe(language.identifier),
            "languages": sorted(language.languages),
            "min_score": language.min_score,
            "mode": language.mode,
            "min_chars": language.min_chars,
            "min_turkish": language.min_turkish,
        },
        "tasks": tasks,
        "output_dir": str(output_dir),
        "parquet_file_size": parquet_file_size,
        "schema_version": SCHEMA_VERSION,
    }
    return Stage(PROCESS_STAGE, executor, config, pipeline_version)


def merged_stats(logging_dir: Path) -> list[dict[str, Any]]:
    """Merge the per-task stats of every completed task in a stage.

    datatrove's own ``stats.json`` only covers the tasks run by the latest
    launch, so after a resume it undercounts. Per-task files under ``stats/``
    cover every completed task. Returns one entry per pipeline step, in order,
    with the total of each metric.
    """
    stats_files = sorted((logging_dir / "stats").glob("*.json"))
    merged = sum(
        (
            PipelineStats.from_json(json.loads(path.read_text(encoding="utf-8")))
            for path in stats_files
        ),
        start=PipelineStats(),
    )
    return [
        {"step": step.name, "metrics": {key: _total(value) for key, value in step.stats.items()}}
        for step in merged.stats
    ]


def _total(value: Any) -> float:
    # Stats loaded from disk hold raw JSON values (a number, or a dict with
    # "total") until they are added to other stats, which turns them into
    # MetricStats objects. A single stats file is never added, so handle both.
    if isinstance(value, MetricStats):
        return float(value.total)
    if isinstance(value, dict):
        return float(value["total"])
    return float(value)


def run_stage(stage: Stage, layout: RunLayout, inputs: Sequence[Path] = ()) -> list[dict[str, Any]]:
    """Run (or resume) a stage and return its merged stats.

    Before running, the stage's manifest is written or, when resuming, checked
    against the recorded one (``ManifestMismatchError`` on any difference).
    Tasks completed by an earlier launch are skipped. After all tasks are
    complete, the merged stats are written to ``layout.report_path(stage)``.
    """
    manifest = RunManifest(
        run_id=layout.run_id,
        stage=stage.name,
        config=stage.config,
        pipeline_version=stage.pipeline_version,
        inputs=tuple(InputFile.from_path(path) for path in sorted(inputs)),
    )
    ensure_run_manifest(layout.manifest_path(stage.name), manifest)
    log_fields = {"run_id": layout.run_id, "stage": stage.name}
    logger.info("stage started", extra=log_fields)

    stage.executor.run()

    incomplete = stage.executor.get_incomplete_ranks(skip_completed=True)
    if incomplete:
        raise StageIncompleteError(f"stage {stage.name!r} has incomplete tasks: {incomplete}")
    report = merged_stats(layout.logs_dir(stage.name))
    write_json_atomic(layout.report_path(stage.name), report)
    logger.info("stage finished", extra=log_fields)
    return report
