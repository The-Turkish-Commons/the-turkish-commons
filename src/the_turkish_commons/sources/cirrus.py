"""CirrusSearch index dumps of Wikimedia wikis (``docs/wikipedia.md``, ``docs/wiktionary.md``,
``docs/wikibooks.md``).

The dumps are published weekly at
https://dumps.wikimedia.org/other/cirrus_search_index/<YYYYMMDD>/index_name=<wiki>_content/
as ``<wiki>_content-<YYYYMMDD>-<NNNNN>.json.bz2`` files: JSON lines, each page record
after a bulk ``{"index": ...}`` line.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import quote

import orjson
from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

_URL_SAFE = "/:(),'!*@;$"


def dump_snapshot(filename: str, wiki: str) -> str:
    """``trwiki_content-20261213`` for ``trwiki_content-20261213-00000.json.bz2``."""
    match = re.match(
        rf"^({re.escape(wiki)}_content-[0-9]{{8}})-[0-9]{{5}}\.json(?:\.bz2|\.gz)?$", filename
    )
    if match is None:
        raise ValueError(
            f"{filename!r} is not a {wiki} CirrusSearch dump file "
            f"({wiki}_content-YYYYMMDD-NNNNN.json.bz2)"
        )
    return match.group(1)


def page_url(base: str, title: str) -> str:
    """``base`` + the title with underscores for spaces, percent-encoded."""
    return base + quote(title.replace(" ", "_"), safe=_URL_SAFE)


class CirrusDumpReader(JsonlReader):
    """Read the content pages of CirrusSearch dump files into documents.

    Bulk action lines are skipped. Redirects (``skipped_redirect``) and pages outside
    ``namespaces`` or with another content model (``skipped_not_article``) are
    counted, not read. Subclasses turn the other records into documents
    (``_document``). The snapshot is the dump name and the fetch date the date the
    dump file was last written.
    """

    wiki: ClassVar[str]
    namespaces: ClassVar[frozenset[int]] = frozenset({0})
    """The namespaces read: the article namespace unless a wiki keeps content in others."""

    def __init__(self, raw_dir: str | Path, paths_file: str | Path) -> None:
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression="infer", add_file_path=False
        )
        self.raw_dir = Path(raw_dir)

    # datatrove annotates this as its DocumentsPipeline NewType, which a generator cannot return.
    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        snapshot = dump_snapshot(Path(filepath).name, self.wiki)
        modified = (self.raw_dir / filepath).stat().st_mtime
        fetch_date = datetime.fromtimestamp(modified, UTC).date().isoformat()
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle):
                with self.track_time():
                    try:
                        record = orjson.loads(line)
                    except orjson.JSONDecodeError as error:
                        raise ValueError(f"{filepath}:{line_number}: invalid JSON") from error
                    document = self._record(record, snapshot, fetch_date)
                if document is not None:
                    yield document

    def _record(self, record: Any, snapshot: str, fetch_date: str) -> Document | None:
        if not isinstance(record, dict):
            raise ValueError("a dump line is not a JSON object")
        if set(record) == {"index"}:
            return None  # bulk action line
        if record.get("page_type") != "primary":
            self.stat_update("skipped_redirect")
            return None
        if (
            record.get("namespace") not in self.namespaces
            or record.get("content_model") != "wikitext"
        ):
            self.stat_update("skipped_not_article")
            return None
        return self._document(record, snapshot, fetch_date)

    def _document(self, record: dict[str, Any], snapshot: str, fetch_date: str) -> Document | None:
        """A document (possibly marked as rejected) for an article page, or ``None``."""
        raise NotImplementedError
