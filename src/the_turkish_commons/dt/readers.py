"""Readers for TTC intermediate data."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader


class ShardReader(JsonlReader):
    """Read the JSONL shards written by the split stage (or the files listed in ``paths_file``).

    datatrove's ``JsonlReader`` logs a warning and skips lines it cannot parse,
    and silently drops documents without text. Shards are written by TTC itself,
    so either case means corruption or a bug: this reader raises instead, which
    fails the task rather than losing documents without a rejection record.
    """

    name = "ttc:shards"

    def __init__(self, shards_dir: str | Path, paths_file: str | Path | None = None) -> None:
        super().__init__(
            str(shards_dir),
            paths_file=None if paths_file is None else str(paths_file),
            compression="infer",
            add_file_path=False,
        )

    # datatrove annotates this as its DocumentsPipeline NewType, which a generator cannot return.
    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        import orjson

        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle):
                with self.track_time():
                    try:
                        data = orjson.loads(line)
                    except orjson.JSONDecodeError as error:
                        raise ValueError(f"{filepath}:{line_number + 1}: invalid JSON") from error
                    document = self.get_document_from_dict(data, filepath, line_number)
                    if document is None:
                        raise ValueError(f"{filepath}:{line_number + 1}: document has no text")
                yield document
