"""Turkish Wiktionary entries from a CirrusSearch index dump (``docs/wiktionary.md``).

Input: the dump file, ``trwiktionary_content-<YYYYMMDD>-<NNNNN>.json.bz2`` from
https://dumps.wikimedia.org/other/cirrus_search_index/<YYYYMMDD>/index_name=trwiktionary_content/.

Each article page with a Türkçe section becomes a document with its definitions and
editor examples (``the_turkish_commons.core.wiktionary``) and a ``doc_type`` of ``entry``
or ``inflected_form``. A page whose Türkçe section has no definition left is rejected
(``no_definitions``); one that cannot be parsed, as ``extraction_error``. An inflected
form that negates ``-(y)Abil-`` (``atabilmeyeceksin``), which inflection tables generate
but Turkish does not write, is rejected as ``negated_ability_form``. Pages without
a Türkçe section (words of other languages only) are not documents and are only counted
(``skipped_no_turkish``), like redirects and other namespaces. The snapshot is the dump
name (``trwiktionary_content-<YYYYMMDD>``) and the fetch date the date the dump file was
last written.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from datatrove.data import Document

from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.wiktionary import (
    INFLECTED_FORM,
    entry_markdown,
    extract_entry,
    is_negated_ability,
    turkish_section,
)
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources import cirrus
from the_turkish_commons.sources.cirrus import CirrusDumpReader
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

SOURCE_ID = "wiktionary_tr"
WIKI = "trwiktionary"
ENTRY_URL = "https://tr.wiktionary.org/wiki/"
LICENSE = "CC-BY-SA-4.0"
LICENSE_EVIDENCE = "https://dumps.wikimedia.org/legal.html"


def entry_url(title: str) -> str:
    return cirrus.page_url(ENTRY_URL, title)


class CirrusWiktionaryReader(CirrusDumpReader):
    """Read a CirrusSearch dump of Turkish Wiktionary into entry documents."""

    name = "ttc:wiktionary_cirrus"
    wiki = WIKI

    def _document(self, record: dict[str, Any], snapshot: str, fetch_date: str) -> Document | None:
        source_text = record["source_text"]
        if turkish_section(source_text) is None:
            self.stat_update("skipped_no_turkish")
            return None
        title = record["title"]
        source_doc_id = str(record["page_id"])
        url = entry_url(title)
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": source_doc_id,
            "url": url,
            "title": title,
            "snapshot": snapshot,
            "fetch_date": fetch_date,
            "content_sha256": content_sha256(source_text),
            "rights_basis": "open_license",
            "license": LICENSE,
            "license_evidence": LICENSE_EVIDENCE,
            "attribution": f"Wiktionary contributors, {url}",
            "doc_type": None,
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
            "revision": record["version"],
        }
        document = Document(text="", id=document_id(SOURCE_ID, source_doc_id), metadata=metadata)
        try:
            entry = extract_entry(source_text, record["text"], title)
        except Exception as error:  # one unparsable page must not stop the dump
            mark_rejected(document, READER_STEP, "extraction_error", type(error).__name__)
            return document
        if entry is None:  # pragma: no cover - turkish_section found the section above
            raise AssertionError("the Türkçe section disappeared")
        stats = dataclasses.asdict(entry.stats)
        metadata["extraction"] = stats
        for key, value in stats.items():
            self.stat_update(f"extraction_{key}", value=value)
        for name in entry.unknown_templates:
            self.stat_update(f"unknown_template:{name}")
        if not entry.parts:
            mark_rejected(document, READER_STEP, "no_definitions", None)
            return document
        if entry.doc_type == INFLECTED_FORM and is_negated_ability(title):
            self.stat_update("negated_ability_form")
            mark_rejected(document, READER_STEP, "negated_ability_form", None)
            return document
        metadata["doc_type"] = entry.doc_type
        self.stat_update(f"doc_type_{entry.doc_type}")
        document.text = entry_markdown(entry)
        return document


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> CirrusWiktionaryReader:
    for name in inputs.files:
        cirrus.dump_snapshot(name, WIKI)
    return CirrusWiktionaryReader(inputs.raw_dir, inputs.paths_file)


SOURCE = SourceSpec(
    name="wiktionary",
    description="Turkish Wiktionary entries from a CirrusSearch index dump",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
    license_page=LicensePage(LICENSE_EVIDENCE),
)
