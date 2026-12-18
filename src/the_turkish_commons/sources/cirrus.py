"""CirrusSearch index dumps of Wikimedia wikis (``docs/wikipedia.md``, ``docs/wiktionary.md``,
``docs/wikibooks.md``).

The dumps are published weekly at
https://dumps.wikimedia.org/other/cirrus_search_index/<YYYYMMDD>/index_name=<wiki>_content/
as ``<wiki>_content-<YYYYMMDD>-<NNNNN>.json.bz2`` files: JSON lines, each page record
after a bulk ``{"index": ...}`` line.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import quote

import orjson
from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

_URL_SAFE = "/:(),'!*@;$"

logger = logging.getLogger(__name__)

FieldTypes = Mapping[str, tuple[type, ...]]
"""Field name -> the types its value may have (``int`` never matches a ``bool``)."""

PAGE_FIELDS: FieldTypes = {"page_type": (str,)}
"""Fields every page record has: the redirect check reads them."""

PRIMARY_FIELDS: FieldTypes = {"namespace": (int,), "content_model": (str,)}
"""Fields every primary page has: the namespace and content model checks read them."""

CONTENT_FIELDS: FieldTypes = {
    "title": (str,),
    "page_id": (int,),
    "version": (int,),
    "text": (str,),
    "source_text": (str,),
}
"""Fields every content page that a reader reads has."""

MAX_CONTRACT_VIOLATION_RATE = 0.001
"""A dump file whose page records break the contract more often than this stops the run."""

FAIL_FAST_RECORDS = 100
"""If the first this many page records of a file all break the contract, stop at once."""

_EXAMPLES = 5


def contract_violations(record: Mapping[str, Any], fields: FieldTypes) -> list[str]:
    """The fields of ``fields`` that ``record`` lacks or holds with another type."""
    broken = []
    for name, types in fields.items():
        value = record.get(name)
        if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
            broken.append(name)
    return broken


@dataclass
class InputContract:
    """Counts the records of one dump file that break the reader's input contract.

    A dump whose format changed (a renamed or retyped field) would otherwise be read
    as redirects, other namespaces or empty pages, and a run could end with no
    documents and no error. A record that breaks the contract is not read and is counted
    as ``contract_violation`` and ``contract_violation_<field>``. ``finish`` raises when
    more than ``MAX_CONTRACT_VIOLATION_RATE`` of the page records broke it, or when the
    file had page records but none was a primary page; ``check`` raises as soon as the
    first ``FAIL_FAST_RECORDS`` page records all broke it.
    """

    filepath: str
    pages: int = 0
    """Page records seen (bulk action lines are not page records)."""
    violations: int = 0
    primary: int = 0
    examples: list[str] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    def check(self, record: Mapping[str, Any], fields: FieldTypes, line_number: int) -> bool:
        """``True`` if ``record`` has ``fields``; otherwise counts it and returns ``False``.

        Call it at most once per failing record: a record that breaks the contract is not
        checked again.
        """
        broken = contract_violations(record, fields)
        if not broken:
            return True
        self.violations += 1
        for name in ("contract_violation", *(f"contract_violation_{name}" for name in broken)):
            self.stats[name] = self.stats.get(name, 0) + 1
        if len(self.examples) < _EXAMPLES:
            self.examples.append(f"line {line_number}: {', '.join(broken)}")
        if self.pages == FAIL_FAST_RECORDS and self.violations == self.pages:
            raise ValueError(
                f"{self.filepath}: the first {self.pages} records break the input contract "
                f"({'; '.join(self.examples)}). Has the dump format changed?"
            )
        return False

    def finish(self) -> None:
        """Log any violations; raise if there were too many or no primary pages at all."""
        if self.violations:
            self._report_violations()
        if self.pages and not self.primary:
            raise ValueError(
                f"{self.filepath}: {self.pages} page records and no primary page "
                "(page_type 'primary'). Has the dump format changed?"
            )

    def _report_violations(self) -> None:
        rate = self.violations / self.pages
        message = (
            f"{self.filepath}: {self.violations} of {self.pages} records break the input "
            f"contract ({'; '.join(self.examples)})"
        )
        if rate > MAX_CONTRACT_VIOLATION_RATE:
            raise ValueError(
                f"{message}, more than {MAX_CONTRACT_VIOLATION_RATE:.1%}. "
                "Has the dump format changed?"
            )
        logger.warning(message)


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
    counted, not read. Every record is checked against the input contract
    (``InputContract``) first: ``PAGE_FIELDS``, then ``PRIMARY_FIELDS`` for a primary
    page, then ``CONTENT_FIELDS`` and ``content_fields`` for a page that is read.
    Subclasses turn the other records into documents (``_document``) and can read the
    contracted fields directly. The snapshot is the dump name and the fetch date the
    date the dump file was last written.
    """

    wiki: ClassVar[str]
    namespaces: ClassVar[frozenset[int]] = frozenset({0})
    """The namespaces read: the article namespace unless a wiki keeps content in others."""
    content_fields: ClassVar[FieldTypes] = {}
    """Fields this reader needs beyond ``CONTENT_FIELDS``."""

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
        contract = InputContract(filepath)
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle, start=1):
                with self.track_time():
                    try:
                        record = orjson.loads(line)
                    except orjson.JSONDecodeError as error:
                        raise ValueError(f"{filepath}:{line_number}: invalid JSON") from error
                    record = self._contracted(record, contract, line_number)
                    document = (
                        None if record is None else self._document(record, snapshot, fetch_date)
                    )
                if document is not None:
                    yield document
        self.finish_contract(contract)

    def _contracted(
        self, record: Any, contract: InputContract, line_number: int
    ) -> dict[str, Any] | None:
        """``record`` if it is a content page to read, else ``None`` (counted)."""
        if not isinstance(record, dict):
            raise ValueError("a dump line is not a JSON object")
        if set(record) == {"index"}:
            return None  # bulk action line
        contract.pages += 1
        if not contract.check(record, PAGE_FIELDS, line_number):
            return None
        if record["page_type"] != "primary":
            self.stat_update("skipped_redirect")
            return None
        contract.primary += 1
        if not contract.check(record, PRIMARY_FIELDS, line_number):
            return None
        if record["namespace"] not in self.namespaces or record["content_model"] != "wikitext":
            self.stat_update("skipped_not_article")
            return None
        if not contract.check(record, {**CONTENT_FIELDS, **self.content_fields}, line_number):
            return None
        return record

    def finish_contract(self, contract: InputContract) -> None:
        """Add the contract counts of a dump file to the stats, then ``contract.finish()``."""
        for name, value in contract.stats.items():
            self.stat_update(name, value=value)
        contract.finish()

    def _document(self, record: dict[str, Any], snapshot: str, fetch_date: str) -> Document | None:
        """A document (possibly marked as rejected) for an article page, or ``None``."""
        raise NotImplementedError
