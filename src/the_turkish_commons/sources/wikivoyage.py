"""Turkish Wikivoyage (Vikigezgin) pages from a CirrusSearch index dump (``docs/wikivoyage.md``).

Input: the dump file, ``trwikivoyage_content-<YYYYMMDD>-<NNNNN>.json.bz2`` from
https://dumps.wikimedia.org/other/cirrus_search_index/<YYYYMMDD>/index_name=trwikivoyage_content/.

Each primary page of the main namespace becomes a document whose text is extracted like a
Wikibooks page (``the_turkish_commons.core.wiki_extract``), or a reader rejection
(``main_page``, ``disambiguation``, ``empty_text`` for pages that hold nothing but section
headings, ``stub`` for pages of fewer than 50 words, ``extraction_error``).
Listing and marker templates keep their text; the coordinates they render in front of a
place's name are removed and the phone number after ``☏`` is masked
(``the_turkish_commons.core.wikivoyage``). Redirects are only counted. The snapshot is the
dump name (``trwikivoyage_content-<YYYYMMDD>``) and the fetch date the date the dump file was
last written. The source takes no options.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any, ClassVar

from datatrove.data import Document

from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikipedia import clean_article_text, restore_superscripts
from the_turkish_commons.core.wikitext import heading_key
from the_turkish_commons.core.wikivoyage import (
    DOC_TYPE,
    STUB_WORDS,
    clean_listings,
    exclusion,
    has_body,
    is_stub,
)
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources import cirrus
from the_turkish_commons.sources.cirrus import CirrusDumpReader
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

SOURCE_ID = "wikivoyage_tr"
WIKI = "trwikivoyage"
PAGE_URL = "https://tr.wikivoyage.org/wiki/"
LICENSE = "CC-BY-SA-4.0"
LICENSE_EVIDENCE = "https://dumps.wikimedia.org/legal.html"


def page_url(page_title: str) -> str:
    return cirrus.page_url(PAGE_URL, page_title)


class CirrusWikivoyageReader(CirrusDumpReader):
    """Read a CirrusSearch dump of Turkish Wikivoyage into page documents."""

    name = "ttc:wikivoyage_cirrus"
    wiki = WIKI
    content_fields: ClassVar[cirrus.FieldTypes] = {"template": (list,), "category": (list,)}

    def _document(self, record: dict[str, Any], snapshot: str, fetch_date: str) -> Document:
        title = record["title"]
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
            "attribution": f"Wikivoyage contributors, {url}",
            "doc_type": DOC_TYPE,
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
            "revision": record["version"],
        }
        document = Document(text="", id=document_id(SOURCE_ID, source_doc_id), metadata=metadata)
        excluded = exclusion(title, list(record["template"]), list(record["category"]))
        if excluded is not None:
            self.stat_update(excluded)
            mark_rejected(document, READER_STEP, excluded, None)
            return document
        try:
            extraction = extract_article(record["text"], record["source_text"])
        except Exception as error:  # one unparsable page must not stop the dump
            mark_rejected(document, READER_STEP, "extraction_error", type(error).__name__)
            return document
        document.text = clean_listings(
            restore_superscripts(
                clean_article_text(to_markdown(extraction.blocks)), record["source_text"]
            )
        )
        stats = dataclasses.asdict(extraction.stats)
        metadata["extraction"] = stats
        metadata["dropped_sections"] = list(extraction.dropped_sections)
        for key, value in stats.items():
            self.stat_update(f"extraction_{key}", value=value)
        for title_dropped in extraction.dropped_sections:
            self.stat_update(f"dropped_section:{heading_key(title_dropped)}")
        if not has_body(document.text):
            mark_rejected(document, READER_STEP, "empty_text", None)
        elif is_stub(document.text):
            self.stat_update("stub")
            words = len(document.text.split())
            mark_rejected(document, READER_STEP, "stub", f"{words} words < {STUB_WORDS}")
        return document


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> CirrusWikivoyageReader:
    for name in inputs.files:
        cirrus.dump_snapshot(name, WIKI)
    return CirrusWikivoyageReader(inputs.raw_dir, inputs.paths_file)


SOURCE = SourceSpec(
    name="wikivoyage",
    description="Turkish Wikivoyage pages from a CirrusSearch index dump",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
    license_page=LicensePage(LICENSE_EVIDENCE),
)
