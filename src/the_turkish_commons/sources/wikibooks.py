"""Turkish Wikibooks (Vikikitap) pages from a CirrusSearch index dump (``docs/wikibooks.md``).

Input: the dump file, ``trwikibooks_content-<YYYYMMDD>-<NNNNN>.json.bz2`` from
https://dumps.wikimedia.org/other/cirrus_search_index/<YYYYMMDD>/index_name=trwikibooks_content/.

Options:

- ``excluded_books`` (required): names of the books left out, a list that may be
  empty. A book is the part of a page's full title before the first ``/``.
- ``language_lesson_books`` (optional): names of the books that teach another
  language. Their pages are kept with the quality flag ``language_lesson``, because
  much of their text is in the language taught.

Each primary page in a content namespace (books, the Yemek cookbook and Vikiçocuk)
becomes a document whose text is extracted like a Wikipedia article's
(``the_turkish_commons.core.wiki_extract``), or a reader rejection
(``excluded_book``, ``translation_pending``, ``print_version``, ``empty_text``,
``extraction_error``). Progress notes, page bars and back links that Wikibooks
templates put in the text are removed (``strip_navigation``).
Redirects and other namespaces are not documents and are only counted. The
snapshot is the dump name (``trwikibooks_content-<YYYYMMDD>``) and the fetch date
the date the dump file was last written.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar

from datatrove.data import Document, DocumentsPipeline

from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikibooks import (
    DOC_TYPES,
    book_name,
    exclusion,
    full_title,
    has_prose,
    strip_navigation,
)
from the_turkish_commons.core.wikipedia import clean_article_text, restore_superscripts
from the_turkish_commons.core.wikitext import heading_key
from the_turkish_commons.dt.steps import READER_STEP, add_flag, mark_rejected
from the_turkish_commons.sources import cirrus
from the_turkish_commons.sources.cirrus import CirrusDumpReader
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

logger = logging.getLogger(__name__)

SOURCE_ID = "wikibooks_tr"
LANGUAGE_LESSON = "language_lesson"
"""Quality flag of the pages of books that teach another language."""
WIKI = "trwikibooks"
PAGE_URL = "https://tr.wikibooks.org/wiki/"
LICENSE = "CC-BY-SA-4.0"
LICENSE_EVIDENCE = "https://dumps.wikimedia.org/legal.html"


def page_url(page_title: str) -> str:
    return cirrus.page_url(PAGE_URL, page_title)


class CirrusWikibooksReader(CirrusDumpReader):
    """Read a CirrusSearch dump of Turkish Wikibooks into page documents."""

    name = "ttc:wikibooks_cirrus"
    wiki = WIKI
    content_fields: ClassVar[cirrus.FieldTypes] = {"namespace_text": (str,), "template": (list,)}
    namespaces = frozenset(DOC_TYPES)

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        excluded_books: Sequence[str],
        language_lesson_books: Sequence[str] = (),
    ) -> None:
        super().__init__(raw_dir, paths_file)
        self.excluded_books = frozenset(excluded_books)
        self.language_lesson_books = frozenset(language_lesson_books)
        overlap = sorted(self.excluded_books & self.language_lesson_books)
        if overlap:
            raise ValueError(f"books both excluded and language lessons: {overlap}")
        self.books_found: set[str] = set()

    # datatrove annotates this with its DocumentsPipeline NewType, which a generator cannot
    # return and None does not match; the signature is otherwise datatrove's.
    def run(  # type: ignore[override]
        self,
        data: DocumentsPipeline = None,  # type: ignore[assignment]
        rank: int = 0,
        world_size: int = 1,
    ) -> Iterator[Document]:
        yield from super().run(data, rank, world_size)
        missing = sorted((self.excluded_books | self.language_lesson_books) - self.books_found)
        if missing:
            # A misspelt name would let the book in: say which names matched no page.
            logger.warning(
                "listed books not found in the files of this task",
                extra={"books": missing, "rank": rank},
            )

    def _document(self, record: dict[str, Any], snapshot: str, fetch_date: str) -> Document:
        namespace = record["namespace"]
        title = full_title(record["title"], record["namespace_text"])
        source_doc_id = str(record["page_id"])
        url = page_url(title)
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": source_doc_id,
            "url": url,
            "title": title,
            "snapshot": snapshot,
            "fetch_date": fetch_date,
            "content_sha256": content_sha256(record["source_text"]),
            "rights_basis": "open_license",
            "license": LICENSE,
            "license_evidence": LICENSE_EVIDENCE,
            "attribution": f"Wikibooks contributors, {url}",
            "doc_type": DOC_TYPES[namespace],
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
            "revision": record["version"],
        }
        document = Document(text="", id=document_id(SOURCE_ID, source_doc_id), metadata=metadata)
        self.stat_update(f"doc_type_{DOC_TYPES[namespace]}")
        book = book_name(title)
        if book in self.excluded_books or book in self.language_lesson_books:
            self.books_found.add(book)
        excluded = exclusion(title, list(record["template"]), self.excluded_books)
        if excluded is not None:
            detail = excluded.detail
            label = excluded.reason if detail is None else f"{excluded.reason}:{detail}"
            self.stat_update(label)
            mark_rejected(document, READER_STEP, excluded.reason, excluded.detail)
            return document
        try:
            extraction = extract_article(record["text"], record["source_text"])
        except Exception as error:  # one unparsable page must not stop the dump
            mark_rejected(document, READER_STEP, "extraction_error", type(error).__name__)
            return document
        document.text = restore_superscripts(
            clean_article_text(strip_navigation(to_markdown(extraction.blocks))),
            record["source_text"],
        )
        stats = dataclasses.asdict(extraction.stats)
        metadata["extraction"] = stats
        metadata["dropped_sections"] = list(extraction.dropped_sections)
        for key, value in stats.items():
            self.stat_update(f"extraction_{key}", value=value)
        for title_dropped in extraction.dropped_sections:
            self.stat_update(f"dropped_section:{heading_key(title_dropped)}")
        if not document.text.strip():
            mark_rejected(document, READER_STEP, "empty_text", None)
        elif not has_prose(document.text, title, book in self.language_lesson_books):
            self.stat_update("no_prose")
            mark_rejected(document, READER_STEP, "no_prose", f"{len(document.text)} characters")
        elif book in self.language_lesson_books:
            add_flag(document, LANGUAGE_LESSON)
            self.stat_update(LANGUAGE_LESSON)
        return document


def _books(options: Mapping[str, Any], key: str) -> list[str]:
    books = options.get(key, [])
    if not isinstance(books, list) or not all(isinstance(book, str) for book in books):
        raise ValueError(f"{key} must be a list of book names")
    for book in books:
        if not book or book != book.strip() or "/" in book:
            raise ValueError(f"{key}: {book!r} is not a book name")
    duplicates = sorted({book for book in books if books.count(book) > 1})
    if duplicates:
        raise ValueError(f"{key}: {duplicates} listed more than once")
    return books


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> CirrusWikibooksReader:
    excluded = _books(options, "excluded_books")
    lessons = _books(options, "language_lesson_books")
    for name in inputs.files:
        cirrus.dump_snapshot(name, WIKI)
    return CirrusWikibooksReader(inputs.raw_dir, inputs.paths_file, excluded, lessons)


SOURCE = SourceSpec(
    name="wikibooks",
    description="Turkish Wikibooks pages from a CirrusSearch index dump",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
    required_options=frozenset({"excluded_books"}),
    optional_options=frozenset({"language_lesson_books"}),
    license_page=LicensePage(LICENSE_EVIDENCE),
)
