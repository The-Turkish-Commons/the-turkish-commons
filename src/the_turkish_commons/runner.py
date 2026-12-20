"""Run one source end to end (``ttc run``): inputs -> split -> process.

Directory layout (all under the configuration's ``data_dir``)::

    raw/<source>/<snapshot>/              inputs; complete files are never modified
    interim/<source>/<run_id>/            shards, rejections, logs, manifests, reports
    processed/<version>/<subset>/<source_id>/   Parquet

Output guard: a new run refuses to start if its interim directory already
exists or if the version directory already holds output for the same
``source_id``; ``resume=True`` continues an existing run instead (the stage
manifests then refuse any change of configuration, code or inputs).
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from the_turkish_commons.config import InputSpec, RunConfig, run_side_inputs
from the_turkish_commons.download import ChecksumMismatchError, Downloader, file_digest
from the_turkish_commons.dt.stages import (
    PROCESS_STAGE,
    SPLIT_STAGE,
    LanguageSettings,
    RunLayout,
    build_process_stage,
    build_split_stage,
    run_stage,
)
from the_turkish_commons.license_snapshot import LicenseSnapshot, load_license_snapshot
from the_turkish_commons.lid import FastTextIdentifier
from the_turkish_commons.provenance import get_pipeline_version, write_json_atomic
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec, get_source

logger = logging.getLogger(__name__)

PATHS_FILE = "inputs.txt"


class OutputExistsError(RuntimeError):
    """The run would overwrite or mix with existing output (or there is nothing to resume)."""


class InputError(RuntimeError):
    """A local input is missing or conflicts with the raw data already in place."""


class ModelError(RuntimeError):
    """The language model is missing or is not the file the configuration names."""


def language_settings(config: RunConfig) -> LanguageSettings | None:
    """The language step of a run, after checking the model file against its SHA-256."""
    language = config.language
    if language is None:
        return None
    if not language.model.is_file():
        raise ModelError(f"language model not found: {language.model}")
    digest = file_digest(language.model, "sha256")
    if digest != language.sha256:
        raise ModelError(
            f"{language.model}: SHA-256 is {digest}, the configuration names {language.sha256}"
        )
    return LanguageSettings(
        FastTextIdentifier(str(language.model), language.sha256),
        language.languages,
        language.min_score,
        language.mode,
        language.min_chars,
        language.min_turkish,
    )


@dataclass(frozen=True)
class RunResult:
    raw_files: tuple[Path, ...]
    interim_dir: Path
    processed_dir: Path
    reports: dict[str, Path]


def check_outputs(config: RunConfig, source_id: str, *, resume: bool) -> None:
    started = config.interim_dir.is_dir() and any(config.interim_dir.iterdir())
    if resume:
        if not started:
            raise OutputExistsError(f"nothing to resume: {config.interim_dir} is missing or empty")
        return
    if started:
        raise OutputExistsError(
            f"{config.interim_dir} already exists; use --resume to continue that run, "
            "or choose a new run_id"
        )
    existing = sorted(config.processed_dir.glob(f"*/{source_id}/*.parquet"))
    if existing:
        raise OutputExistsError(
            f"{config.processed_dir} already holds output for source_id {source_id!r} "
            f"(e.g. {existing[0]}); choose a new version or remove that output"
        )


def _place_local(spec: InputSpec, dest: Path) -> None:
    source = spec.path
    if source is None or not source.is_file():
        raise InputError(f"input file not found: {source}")
    if dest.exists():
        if file_digest(dest, "sha256") != file_digest(source, "sha256"):
            raise InputError(
                f"{dest} already exists with different content; raw data is never replaced. "
                "Use a new snapshot or file name."
            )
        return
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(source, part)
    part.replace(dest)


def prepare_inputs(config: RunConfig, downloader: Downloader | None = None) -> tuple[Path, ...]:
    """Download or copy every input into ``config.raw_dir`` and verify its checksum."""
    config.raw_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for spec in config.inputs:
        dest = config.raw_dir / spec.filename
        if spec.url is not None:
            if downloader is None:
                settings = config.download
                downloader = Downloader(
                    min_interval=settings.min_interval,
                    timeout=settings.timeout,
                    retries=settings.retries,
                    respect_robots=settings.respect_robots,
                )
            downloader.fetch(spec.url, dest, checksum=spec.checksum)
        else:
            _place_local(spec, dest)
            if spec.checksum is not None:
                actual = file_digest(dest, spec.checksum.algorithm)
                if actual != spec.checksum.value:
                    raise ChecksumMismatchError(
                        f"{dest}: {spec.checksum.algorithm} is {actual}, "
                        f"expected {spec.checksum.value}"
                    )
        paths.append(dest)
    return tuple(paths)


def license_snapshot(config: RunConfig, spec: SourceSpec) -> LicenseSnapshot | None:
    """The copy of the source's license page, checked against its record and the page."""
    if spec.license_page is None or config.license_snapshot is None:
        return None
    try:
        return load_license_snapshot(config.raw_dir / config.license_snapshot, spec.license_page)
    except ValueError as error:
        raise InputError(f"{config.source}: {error}") from error


def _write_paths_file(path: Path, names: Sequence[str]) -> None:
    content = "".join(f"{name}\n" for name in names)
    if path.exists() and path.read_text(encoding="utf-8") != content:
        raise OutputExistsError(f"{path} lists other inputs than the configuration")
    path.write_text(content, encoding="utf-8")


def run_source(
    config: RunConfig,
    *,
    resume: bool = False,
    workers: int | None = None,
    downloader: Downloader | None = None,
) -> RunResult:
    """Prepare the inputs, then run (or resume) the split and process stages."""
    spec = get_source(config.source)
    spec.check_options(config.source_options)
    source_id = spec.source_id(config.source_options)
    check_outputs(config, source_id, resume=resume)
    language = language_settings(config)
    raw_files = prepare_inputs(config, downloader)
    snapshot = license_snapshot(config, spec)

    layout = RunLayout(config.interim_dir)
    layout.root.mkdir(parents=True, exist_ok=True)
    side_inputs = run_side_inputs(spec, config.source_options, config.license_snapshot)
    names = tuple(path.name for path in raw_files if path.name not in side_inputs)
    paths_file = layout.root / PATHS_FILE
    _write_paths_file(paths_file, names)
    try:
        reader = spec.build_reader(
            SourceInputs(
                config.raw_dir,
                names,
                paths_file,
                config.snapshot,
                identifier=language.identifier if language else None,
            ),
            config.source_options,
        )
    except ValueError as error:
        raise InputError(f"{config.source}: {error}") from error

    pipeline_version = get_pipeline_version()
    worker_count = workers or config.workers
    split = build_split_stage(
        reader,
        layout,
        pipeline_version=pipeline_version,
        tasks=config.tasks,
        workers=worker_count,
        reader_config={
            "source": config.source,
            "snapshot": config.snapshot,
            "source_id": source_id,
            "files": list(names),
            "side_inputs": sorted(side_inputs),
            "options": dict(config.source_options),
            "license_snapshot": None
            if snapshot is None
            else {
                "file": snapshot.file,
                "evidence": snapshot.evidence,
                "sha256": snapshot.sha256,
                "retrieved_at": snapshot.retrieved_at,
            },
        },
        license_snapshot=snapshot,
    )
    run_stage(split, layout, inputs=raw_files)
    process = build_process_stage(
        layout,
        config.processed_dir,
        pipeline_version=pipeline_version,
        filters=spec.filters(config.source_options),
        flag_steps=spec.flag_steps,
        tasks=config.tasks,
        workers=worker_count,
        language=language,
    )
    run_stage(process, layout)
    result = RunResult(
        raw_files=raw_files,
        interim_dir=layout.root,
        processed_dir=config.processed_dir,
        reports={stage: layout.report_path(stage) for stage in (SPLIT_STAGE, PROCESS_STAGE)},
    )
    write_json_atomic(
        layout.root / "run.json",
        {
            "source": config.source,
            "source_id": source_id,
            "snapshot": config.snapshot,
            "run_id": config.run_id,
            "version": config.version,
            "pipeline_version": pipeline_version,
            "license_snapshot": config.license_snapshot,
            "raw_files": [str(path) for path in raw_files],
            "processed_dir": str(config.processed_dir),
        },
    )
    logger.info("run complete", extra={"source": config.source, "run_id": config.run_id})
    return result
