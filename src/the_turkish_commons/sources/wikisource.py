"""Turkish Wikisource (Vikikaynak) works from a CirrusSearch index dump (``docs/wikisource.md``).

Input: the dump file, ``trwikisource_content-<YYYYMMDD>-<NNNNN>.json.bz2`` from
https://dumps.wikimedia.org/other/cirrus_search_index/<YYYYMMDD>/index_name=trwikisource_content/.

The source has no options: the works kept are the reviewed list in
``the_turkish_commons.core.wikisource``. The dump is read twice. The first pass reads the
header box of every work page (author, translator) and which scanned books each page
shows. The second turns each primary page of the main namespace into a document, its
``<pages>`` tags replaced by the wikitext of the scanned pages they show, or into a reader
rejection (``not_selected``, ``translation``, ``not_public_domain``, ``later_edition``,
``scan_not_reviewed``, ``missing_page``, ``section_not_found``, ``bad_page_list``,
``no_index``, ``empty_text``, ``extraction_error``). Scanned pages (``Sayfa``) are read only to
be shown in works.
"""

from __future__ import annotations

import dataclasses
import logging
from collections import defaultdict
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import orjson
from datatrove.data import Document, DocumentsPipeline

from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.licenses import PUBLIC_DOMAIN
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikipedia import space_glued_sentences
from the_turkish_commons.core.wikisource import (
    ALL_WORKS_OF,
    PAGE_NAMESPACE,
    WIKISOURCE_OPTIONS,
    WORKS,
    Header,
    TransclusionError,
    Work,
    exclusion,
    expand_pages,
    header,
    indented_paragraphs,
    is_contents_page,
    referenced_indexes,
    selected_work,
    work_root,
)
from the_turkish_commons.core.wikitext import heading_key
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources import cirrus
from the_turkish_commons.sources.cirrus import CirrusDumpReader
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec

logger = logging.getLogger(__name__)

SOURCE_ID = "wikisource_tr"
WIKI = "trwikisource"
PAGE_URL = "https://tr.wikisource.org/wiki/"
LICENSE_EVIDENCE = "docs/wikisource.md#works"


def page_url(page_title: str) -> str:
    return cirrus.page_url(PAGE_URL, page_title)


# Scanned pages (Page namespace) have ProofreadPage's own content model in the dump, not
# wikitext; reading only wikitext dropped every scanned page and so every transcluded work.
_CONTENT_MODEL: dict[object, str] = {0: "wikitext", PAGE_NAMESPACE: "proofread-page"}


class CirrusWikisourceReader(CirrusDumpReader):
    """Read a CirrusSearch dump of Turkish Wikisource into the documents of the listed works."""

    name = "ttc:wikisource_cirrus"
    wiki = WIKI

    def __init__(self, raw_dir: str | Path, paths_file: str | Path) -> None:
        super().__init__(raw_dir, paths_file)
        self.works_found: set[str] = set()
        self.authors_found: set[str] = set()

    # datatrove annotates this with its DocumentsPipeline NewType, which a generator cannot
    # return and None does not match; the signature is otherwise datatrove's.
    def run(  # type: ignore[override]
        self,
        data: DocumentsPipeline = None,  # type: ignore[assignment]
        rank: int = 0,
        world_size: int = 1,
    ) -> Iterator[Document]:
        yield from super().run(data, rank, world_size)
        missing = sorted({work.title for work in WORKS} - self.works_found) + sorted(
            {work.author for work in ALL_WORKS_OF} - self.authors_found
        )
        if missing:
            # A renamed page would drop a work silently: say which entries matched nothing.
            logger.warning(
                "listed works not found in the files of this task",
                extra={"works": missing, "rank": rank},
            )

    # datatrove annotates this as its DocumentsPipeline NewType, which a generator cannot return.
    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        snapshot = cirrus.dump_snapshot(Path(filepath).name, self.wiki)
        modified = (self.raw_dir / filepath).stat().st_mtime
        fetch_date = datetime.fromtimestamp(modified, UTC).date().isoformat()
        snapshot_year = int(snapshot.rsplit("-", 1)[1][:4])

        headers: dict[str, Header] = {}
        indexes_of: dict[str, set[str]] = {}
        for record in self._content_records(filepath):
            if record["namespace"] != 0:
                continue
            title = record["title"]
            source_text = record["source_text"]
            if "/" not in title:
                headers[title] = header(source_text)
            indexes = referenced_indexes(source_text)
            if indexes:
                indexes_of[title] = indexes

        needed: set[str] = set()
        for title, indexes in indexes_of.items():
            root = work_root(title)
            if selected_work(title, headers.get(root, Header(None, None)).author) is not None:
                needed |= indexes
        pages: dict[str, str] = {}
        numbers: dict[str, list[int]] = defaultdict(list)
        kept: list[dict[str, Any]] = []
        for record in self._content_records(filepath, count=True):
            if record["namespace"] == PAGE_NAMESPACE:
                title = record["title"]
                index, _, number = title.rpartition("/")
                if index in needed and number.isdigit():
                    pages[title] = record["source_text"]
                    numbers[index].append(int(number))
                continue
            if self._work(record, headers) is None:
                yield self._document(
                    record, snapshot, fetch_date, headers, {}, numbers, snapshot_year
                )
            else:
                kept.append(record)
        for values in numbers.values():
            values.sort()
        for record in kept:
            yield self._document(
                record, snapshot, fetch_date, headers, pages, numbers, snapshot_year
            )

    def _content_records(self, filepath: str, *, count: bool = False) -> Iterator[dict[str, Any]]:
        """Primary pages of the main namespace (wikitext) and page namespace (proofread-page).

        Records that break the input contract (``cirrus.InputContract``) are not
        yielded. With ``count``, every other page (a redirect, another namespace) is
        counted as ``skipped_not_article`` and the contract counts go to the stats; only
        the last pass counts, so each page counts once. Either pass raises when the dump
        format looks changed.
        """
        contract = cirrus.InputContract(filepath)
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle, start=1):
                try:
                    record = orjson.loads(line)
                except orjson.JSONDecodeError as error:
                    raise ValueError(f"{filepath}:{line_number}: invalid JSON") from error
                if not isinstance(record, dict):
                    raise ValueError("a dump line is not a JSON object")
                if set(record) == {"index"}:
                    continue
                contract.pages += 1
                if not contract.check(record, cirrus.PAGE_FIELDS, line_number):
                    continue
                if record["page_type"] == "primary":
                    contract.primary += 1
                    if not contract.check(record, cirrus.PRIMARY_FIELDS, line_number):
                        continue
                if record["page_type"] != "primary" or record[
                    "content_model"
                ] != _CONTENT_MODEL.get(record["namespace"]):
                    if count:
                        self.stat_update("skipped_not_article")
                    continue
                if not contract.check(record, cirrus.CONTENT_FIELDS, line_number):
                    continue
                yield record
        if count:
            self.finish_contract(contract)
        else:
            contract.finish()

    @staticmethod
    def _work(record: Mapping[str, Any], headers: Mapping[str, Header]) -> Work | None:
        title = record["title"]
        author = headers.get(work_root(title), Header(None, None)).author
        return selected_work(title, author)

    def _document(  # type: ignore[override]
        self,
        record: dict[str, Any],
        snapshot: str,
        fetch_date: str,
        headers: Mapping[str, Header],
        pages: Mapping[str, str],
        numbers: Mapping[str, list[int]],
        snapshot_year: int,
    ) -> Document:
        with self.track_time():
            return self._make_document(
                record, snapshot, fetch_date, headers, pages, numbers, snapshot_year
            )

    def _make_document(
        self,
        record: dict[str, Any],
        snapshot: str,
        fetch_date: str,
        headers: Mapping[str, Header],
        pages: Mapping[str, str],
        numbers: Mapping[str, list[int]],
        snapshot_year: int,
    ) -> Document:
        title = record["title"]
        source_doc_id = str(record["page_id"])
        url = page_url(title)
        work = self._work(record, headers)
        author = work.author if work is not None else None
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": source_doc_id,
            "url": url,
            "title": title,
            "snapshot": snapshot,
            "fetch_date": fetch_date,
            "rights_basis": "public_domain",
            "license": PUBLIC_DOMAIN,
            "license_evidence": LICENSE_EVIDENCE,
            "attribution": f"{author}; Wikisource contributors, {url}"
            if author
            else f"Wikisource contributors, {url}",
            "doc_type": "work",
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
            "revision": record["version"],
        }
        document = Document(text="", id=document_id(SOURCE_ID, source_doc_id), metadata=metadata)
        if work is not None:
            if work.title:
                self.works_found.add(work.title)
            else:
                self.authors_found.add(work.author)
            metadata["author"] = work.author
            metadata["author_died"] = work.died
            metadata["first_published"] = work.first_published
            if work.edition is not None:
                metadata["edition"] = f"{work.edition.publisher}, {work.edition.year}"
        root_header = headers.get(work_root(title), Header(None, None))
        excluded = exclusion(
            work,
            root_header,
            snapshot_year,
            referenced_indexes(str(record.get("source_text") or "")),
        )
        if excluded is not None:
            self.stat_update(excluded.reason)
            mark_rejected(document, READER_STEP, excluded.reason, excluded.detail)
            return document
        source_text = record["source_text"]
        if is_contents_page(source_text, title):
            self.stat_update("contents_page")
            mark_rejected(document, READER_STEP, "contents_page", None)
            return document
        try:
            expanded = expand_pages(
                source_text,
                pages,
                lambda index: numbers.get(index, []),
                skip_front_matter="/" not in title,
            )
        except TransclusionError as error:
            self.stat_update(error.reason)
            mark_rejected(document, READER_STEP, error.reason, error.detail)
            return document
        if expanded is not source_text:
            self.stat_update("pages_expanded")
        metadata["content_sha256"] = content_sha256(expanded)
        try:
            extraction = extract_article(
                record["text"], indented_paragraphs(expanded), WIKISOURCE_OPTIONS
            )
        except Exception as error:  # one unparsable page must not stop the dump
            mark_rejected(document, READER_STEP, "extraction_error", type(error).__name__)
            return document
        document.text = space_glued_sentences(to_markdown(extraction.blocks))
        stats = dataclasses.asdict(extraction.stats)
        metadata["extraction"] = stats
        metadata["dropped_sections"] = list(extraction.dropped_sections)
        for key, value in stats.items():
            self.stat_update(f"extraction_{key}", value=value)
        for title_dropped in extraction.dropped_sections:
            self.stat_update(f"dropped_section:{heading_key(title_dropped)}")
        if not document.text.strip():
            mark_rejected(document, READER_STEP, "empty_text", None)
        else:
            self.stat_update("kept")
        return document


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> CirrusWikisourceReader:
    for name in inputs.files:
        cirrus.dump_snapshot(name, WIKI)
    return CirrusWikisourceReader(inputs.raw_dir, inputs.paths_file)


SOURCE = SourceSpec(
    name="wikisource",
    description="Turkish Wikisource works on the reviewed list, from a CirrusSearch index dump",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
)
