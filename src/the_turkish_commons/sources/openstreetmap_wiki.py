"""Turkish pages from the OpenStreetMap Wiki's allowed XML dump.

The reader streams the gzip XML, keeps only namespace-0 pages whose title starts
with ``Tr:``, and uses the latest revision. It strips markup, templates, file
links, categories and comments. Pages with an explicit incompatible rights
notice are rejected. The public dump itself is an allowed ``/dump/`` path in
the pinned robots.txt snapshot; page URLs are never crawled.
"""

from __future__ import annotations

import gzip
import hashlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

import mwparserfromhell
from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.decision import TextRule
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.optout import (
    blocked_ai_crawlers,
    content_signal_opt_outs,
    is_allowed,
    parse_robots,
)
from the_turkish_commons.download import file_digest
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

SOURCE_ID = "openstreetmap_wiki_tr"
LICENSE = "CC-BY-SA-2.0"
LICENSE_EVIDENCE = "https://wiki.openstreetmap.org/wiki/Wiki_content_license"
ROBOTS_SHA256 = "66a4e381993281c9d2aa71b57cc037ad2d741b5895adb154245af156dd0bcb75"
_NONFREE_TEMPLATE = re.compile(
    r"(?i)^\s*(?:non[ -]?free|unfree|copyright|all rights reserved|license[ /]?(?:nc|nd)|"
    r"cc[ -]?by[ -]?nc|cc[ -]?by[ -]?nd|cc[ -]?by[ -]?sa[ -]?(?!2[.]0)|"
    r"cc0|gfdl|gnu free documentation license)"
)


def _tag(element: ET.Element, name: str) -> ET.Element | None:
    return next((child for child in element if child.tag.rsplit("}", 1)[-1] == name), None)


def _text(element: ET.Element | None) -> str | None:
    return None if element is None else element.text


# Narrow, explicit translation disclosures; lack of a signal remains unknown.
_TRANSLATION_DISCLOSURE = re.compile(
    r"(?i)Türkçe (?:bir )?(?:çevirisi|özeti)dir|"
    r"İngilizce sayfanın (?:birebir )?(?:kopyası|çevirisi)dır|"
    r"this page (?:is|was) (?:a |the )?translation of"
)
_MACHINE_TRANSLATION_DISCLOSURE = re.compile(
    r"(?i)bu (?:sayfa|metin) (?:makine|otomatik) çevirisi(?:dir)?|"
    r"bu (?:sayfa|metin) otomatik olarak çevrilmiştir|"
    r"this page (?:is|was) (?:machine|automatically) translated"
)
_TRANSLATION_TEMPLATES = frozenset({"translated page", "translated from", "çeviri sayfası"})
_MACHINE_TRANSLATION_TEMPLATES = frozenset(
    {"machine translation", "machine translated", "otomatik çeviri"}
)
_REMOVED = "\ue000"
_RESIDUAL_MARKUP = re.compile(r"\[\[|\]\]|\{\{|\}\}|<\/?(?:nowiki|ref|gallery)\b", re.I)


def _translation_mark(raw: str) -> bool | None:
    if _MACHINE_TRANSLATION_DISCLOSURE.search(raw):
        raise ValueError("machine_generated")
    code = mwparserfromhell.parse(raw)
    names = {str(t.name).replace("_", " ").strip().casefold() for t in code.filter_templates()}
    if names & _MACHINE_TRANSLATION_TEMPLATES:
        raise ValueError("machine_generated")
    if names & _TRANSLATION_TEMPLATES:
        return True
    return True if _TRANSLATION_DISCLOSURE.search(raw) else None


def _clean_wikitext(raw: str) -> str:
    code = mwparserfromhell.parse(raw)
    templates = list(code.filter_templates(recursive=True))
    for template in templates:
        if _NONFREE_TEMPLATE.search(str(template.name).strip()):
            raise ValueError("explicit_nonfree_template")
    # Mark omitted inline constructs and drop the affected line rather than mutilate prose.
    for template in templates:
        if code.contains(template):
            code.replace(template, _REMOVED)
    for tag in list(code.filter_tags(recursive=True)):
        if str(tag.tag).strip().lower() == "ref" and code.contains(tag):
            code.remove(tag)
            continue
        if str(tag.tag).strip().lower() in {
            "nowiki",
            "gallery",
            "math",
            "syntaxhighlight",
            "source",
            "code",
        } and code.contains(tag):
            code.replace(tag, _REMOVED)
    for link in list(code.filter_wikilinks(recursive=True)):
        target = str(link.title).strip().lower()
        if target.startswith(("file:", "image:", "category:", "kategoria:", "dosya:")):
            code.remove(link)
    cleaned = code.strip_code(normalize=True, collapse=True)
    return "\n".join(
        line.rstrip()
        for line in cleaned.splitlines()
        if _REMOVED not in line and not _RESIDUAL_MARKUP.search(line)
    ).strip()


class OpenStreetMapWikiReader(JsonlReader):
    """Bounded-memory XML export reader for the current Turkish wiki pages."""

    name = "ttc:openstreetmap_wiki"

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        snapshot: str,
        robots_file: str,
    ) -> None:
        super().__init__(str(raw_dir), paths_file=str(paths_file), add_file_path=False)
        self.raw_dir = Path(raw_dir)
        self.snapshot = snapshot
        path = self.raw_dir / robots_file
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{robots_file}: expected a regular robots.txt snapshot")
        actual = file_digest(path, "sha256")
        if actual != ROBOTS_SHA256:
            raise ValueError(f"OpenStreetMap Wiki robots.txt changed: {actual}")
        self.robots = parse_robots(path.read_text(encoding="utf-8"))
        if content_signal_opt_outs(self.robots):
            raise ValueError("OpenStreetMap Wiki robots.txt has a content training opt-out")
        if blocked_ai_crawlers(self.robots, "/dump/dump.xml.gz"):
            raise ValueError(
                "OpenStreetMap Wiki robots.txt blocks an AI-training crawler on /dump/"
            )
        generic = self.robots.group_for("TTC")
        if generic is not None and not is_allowed(generic[1], "/dump/dump.xml.gz"):
            raise ValueError("OpenStreetMap Wiki robots.txt disallows the XML dump")

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        path = self.raw_dir / filepath
        if path.suffix != ".gz":
            raise ValueError(f"{filepath}: expected a gzip XML dump")
        with gzip.open(path, "rb") as handle:
            root: ET.Element | None = None
            for event, element in ET.iterparse(handle, events=("start", "end")):
                if root is None and event == "start":
                    root = element
                if event != "end" or element.tag.rsplit("}", 1)[-1] != "page":
                    continue
                document = self._page(element)
                if root is not None:
                    root.clear()
                if document is not None:
                    yield document

    def _page(self, page: ET.Element) -> Document | None:
        title = _text(_tag(page, "title")) or ""
        namespace = _text(_tag(page, "ns"))
        page_id = _text(_tag(page, "id"))
        if namespace != "0" or not title.lower().startswith("tr:"):
            self.stat_update("out_of_scope_pages")
            return None
        if re.match(r"(?i)^tr:(?:user|user[ _]talk)(?::|/|$)", title):
            self.stat_update("excluded_user_pages")
            return None
        page_id = page_id or ""
        if not page_id.isdigit():
            self.stat_update("invalid_page_id")
            return None

        revisions = [child for child in page if child.tag.rsplit("}", 1)[-1] == "revision"]
        if not revisions:
            self.stat_update("missing_revision")
            return None
        revision = revisions[-1]
        revision_id = _text(_tag(revision, "id")) or ""
        raw = _text(_tag(revision, "text"))
        if not revision_id.isdigit() or raw is None:
            self.stat_update("missing_revision_text")
            return None
        page_path = "/wiki/" + quote(title.replace(" ", "_"), safe="():")
        url = f"https://wiki.openstreetmap.org{page_path}?oldid={revision_id}"
        history_url = (
            "https://wiki.openstreetmap.org/w/index.php?title="
            + quote(title, safe="():")
            + "&action=history"
        )
        source_doc_id = f"{page_id}:{revision_id}"
        try:
            fetch_date = (
                self.snapshot
                if "-" in self.snapshot
                else f"{self.snapshot[:4]}-{self.snapshot[4:6]}-{self.snapshot[6:8]}"
            )
            date.fromisoformat(fetch_date)
        except (ValueError, IndexError) as error:
            raise ValueError(
                f"snapshot must contain a YYYY-MM-DD date, got {self.snapshot!r}"
            ) from error
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": source_doc_id,
            "url": url,
            "title": title[3:] if title.lower().startswith("tr:") else title,
            "snapshot": self.snapshot,
            "fetch_date": fetch_date,
            "content_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "rights_basis": "open_license",
            "license": LICENSE,
            "license_evidence": LICENSE_EVIDENCE,
            "attribution": (
                f"OpenStreetMap Wiki contributors (page history: {history_url}), {url}"
            ),
            "doc_type": "wiki_page",
            "is_translation": None,
            "revision": revision_id,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
        }
        document = Document(text="", id=document_id(SOURCE_ID, source_doc_id), metadata=metadata)
        try:
            document.metadata["is_translation"] = _translation_mark(raw)
            document.text = _clean_wikitext(raw)
        except ValueError as error:
            mark_rejected(document, READER_STEP, str(error), None)
            return document
        if not document.text.strip():
            mark_rejected(document, READER_STEP, "empty_text", None)
        return document


def _robots_file(options: Mapping[str, Any]) -> str:
    value = options["robots_file"]
    if not isinstance(value, str) or not value or Path(value).name != value:
        raise ValueError("robots_file must name a file among the run inputs")
    return value


def _source_id(_options: Mapping[str, Any]) -> str:
    return SOURCE_ID


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> OpenStreetMapWikiReader:
    if len(inputs.files) != 1:
        raise ValueError(f"expected one XML dump, got {len(inputs.files)} files")
    return OpenStreetMapWikiReader(
        inputs.raw_dir, inputs.paths_file, inputs.snapshot, _robots_file(options)
    )


def _side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
    return frozenset({_robots_file(options)})


def _filters(options: Mapping[str, Any]) -> Sequence[tuple[str, TextRule]]:
    from the_turkish_commons.sources.commoncrawl import _filters as commoncrawl_filters

    return commoncrawl_filters(options)


SOURCE = SourceSpec(
    name="openstreetmap_wiki",
    description="Turkish namespace-0 pages from the OpenStreetMap Wiki XML dump",
    source_id=_source_id,
    build_reader=_build_reader,
    filters=_filters,
    flag_steps=frozenset({"fineweb_quality", "gopher_quality"}),
    side_inputs=_side_inputs,
    required_options=frozenset({"robots_file"}),
    license_page=LicensePage(LICENSE_EVIDENCE),
)
