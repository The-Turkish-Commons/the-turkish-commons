"""Writers for shards, rejection records and processed Parquet files."""

from __future__ import annotations

from pathlib import Path
from string import Template
from typing import Any

from datatrove.data import Document
from datatrove.pipeline.writers.disk_base import DiskWriter
from datatrove.pipeline.writers.jsonl import JsonlWriter
from datatrove.pipeline.writers.parquet import ParquetWriter

from the_turkish_commons.core.decision import is_valid_label
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.schema import ARROW_SCHEMA, to_row

DEFAULT_SHARD_SIZE = 64 * 2**20
"""Approximate uncompressed size of one intermediate JSONL shard."""

DEFAULT_PARQUET_FILE_SIZE = 256 * 2**20
"""Approximate size of one processed Parquet file."""

REJECTION_FIELDS = ("id", "source_id", "step", "reason", "detail")


class _RankFirstFilenames:
    """Fill filename templates with the task rank taking priority over metadata.

    datatrove fills templates from the document metadata *after* the rank, so a
    document with a metadata key named ``rank`` would make different tasks write
    to the same file and overwrite each other's output.
    """

    output_filename: Template

    def _get_output_filename(self, document: Document, rank: int | str = 0, **kwargs: Any) -> str:
        values = {**document.metadata, "id": document.id, **kwargs, "rank": str(rank).zfill(5)}
        return self.output_filename.substitute(values)


class _JsonlWriter(_RankFirstFilenames, JsonlWriter):
    pass


class _ParquetWriter(_RankFirstFilenames, ParquetWriter):
    pass


class _RejectionAdapter:
    """Turn a rejected document into a rejection record. Never includes the text.

    A class rather than a closure so that it pickles for multi-process runs.
    """

    def __init__(self, step: str) -> None:
        self.step = step

    def __call__(self, _writer: DiskWriter, document: Document) -> dict[str, Any]:
        info = document.metadata.get(REJECTION_KEY) or {}
        return {
            "id": document.id,
            "source_id": document.metadata.get("source_id"),
            "step": info.get("step", self.step),
            "reason": info.get("reason") or document.metadata.get("filter_reason") or "unspecified",
            "detail": info.get("detail"),
        }


def rejection_writer(rejections_dir: str | Path, step: str) -> JsonlWriter:
    """Writer for one step's rejections: ``<rejections_dir>/<step>/<rank>.jsonl.gz``."""
    if not is_valid_label(step):
        raise ValueError(f"step must be a snake_case label, got {step!r}")
    return _JsonlWriter(
        output_folder=str(Path(rejections_dir) / step),
        output_filename="${rank}.jsonl.gz",
        compression="gzip",
        adapter=_RejectionAdapter(step),
    )


def shard_writer(shards_dir: str | Path, max_file_size: int = DEFAULT_SHARD_SIZE) -> JsonlWriter:
    """Writer for intermediate shards: ``<shards_dir>/<counter>_<rank>.jsonl.gz``."""
    return _JsonlWriter(
        output_folder=str(shards_dir),
        output_filename="${rank}.jsonl.gz",
        compression="gzip",
        max_file_size=max_file_size,
    )


def _to_row_adapter(_writer: DiskWriter, document: Document) -> dict[str, Any]:
    return to_row(document.id, document.text, document.metadata)


def processed_writer(
    output_dir: str | Path, max_file_size: int = DEFAULT_PARQUET_FILE_SIZE
) -> ParquetWriter:
    """Writer for validated documents.

    Files go to ``<output_dir>/<subset>/<source_id>/<counter>_<rank>.parquet`` with
    exactly the columns of ``ARROW_SCHEMA`` (decision F2-14): the license decides the top
    folder, the source the one below it, so that one source can be read or downloaded
    alone without crossing a license boundary. Must come after ``SchemaValidator``, which
    sets the subset.
    """
    return _ParquetWriter(
        output_folder=str(output_dir),
        output_filename="${subset}/${source_id}/${rank}.parquet",
        compression="zstd",
        adapter=_to_row_adapter,
        schema=ARROW_SCHEMA,
        max_file_size=max_file_size,
    )
