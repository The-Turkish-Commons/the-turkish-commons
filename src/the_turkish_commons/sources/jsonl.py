"""Generic source: JSONL files of documents that already carry their provenance.

Each line is ``{"id", "text", "metadata"}``, with the metadata fields described
in ``docs/schema.md``. Useful for small hand-curated inputs and for tests. A record
without ``content_sha256`` gets the SHA-256 of its text as given.

Options:
- ``source_id`` (required): every record must carry this ``source_id``; records
  with another one are rejected by the reader (``source_id_mismatch``).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from datatrove.data import Document

from the_turkish_commons.core.decision import is_valid_label
from the_turkish_commons.core.ids import content_sha256
from the_turkish_commons.dt.readers import ShardReader
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec


class JsonlSourceReader(ShardReader):
    """Strict JSONL reader (see ``ShardReader``) that checks each record's ``source_id``."""

    name = "ttc:jsonl_source"

    def __init__(self, raw_dir: str | Path, paths_file: str | Path, source_id: str) -> None:
        super().__init__(raw_dir, paths_file=paths_file)
        self.source_id = source_id

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        for document in super().read_file(filepath):
            document.metadata.setdefault("content_sha256", content_sha256(document.text))
            found = document.metadata.get("source_id")
            if found != self.source_id:
                mark_rejected(
                    document,
                    READER_STEP,
                    "source_id_mismatch",
                    f"expected {self.source_id!r}, got {found!r}",
                )
            yield document


def _source_id(options: Mapping[str, Any]) -> str:
    source_id = options["source_id"]
    if not isinstance(source_id, str) or not is_valid_label(source_id):
        raise ValueError(f"source_id must be a snake_case label, got {source_id!r}")
    return source_id


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> JsonlSourceReader:
    return JsonlSourceReader(inputs.raw_dir, inputs.paths_file, _source_id(options))


SOURCE = SourceSpec(
    name="jsonl",
    description="JSONL documents that already carry their provenance metadata",
    source_id=_source_id,
    build_reader=_build_reader,
    required_options=frozenset({"source_id"}),
)
