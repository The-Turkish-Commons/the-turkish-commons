"""Journal articles: OAI-PMH records and article landing pages (``docs/journals.md``).

Plain functions used by ``sources.journal``:

- ``parse_oai_page`` reads one OAI-PMH ``ListRecords`` response in ``oai_dc``.
- ``oai_rejection`` applies the source's scope to a record before any article request: an open
  license URL in ``dc:rights``, an allowed article type, Turkish, an article PDF galley, and the
  source's issue or year range.
- ``article_page`` reads the facts of an article landing page and ``page_rejection`` applies the
  page gates: the article's own license (``DC.Rights`` or a license block that is not part of the
  site's header, footer or sidebar) must be exactly the source license and the only one; the
  article type must be a research article or note; the page must not opt out of AI use.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, field
from html import unescape

from the_turkish_commons.core.license_marks import license_from_url
from the_turkish_commons.core.optout import is_page_opted_out, page_opt_outs
from the_turkish_commons.core.webpage import scan_page

_OAI = "{http://www.openarchives.org/OAI/2.0/}"
_DC = "{http://purl.org/dc/elements/1.1/}"
_MAX_OAI_BYTES = 64 * 1024 * 1024

EXCLUDED_TYPE = re.compile(
    r"kitap|book|^review$|review\s+article|derleme|editör|editor|söyleşi|röportaj|interview|"
    r"çeviri|translation|belge|document|duyuru|announcement|düzeltme|corrigendum|erratum|"
    r"kitabiyat|tanıtım|obituary|anma|vefat|in\s+memoriam|haber|news|bildiri\s+özeti",
    re.I,
)
"""Article types (OAI ``dc:type`` or the page's section) that are not research articles or
notes: book reviews, review articles, editorials, interviews, translations, document editions,
notices, corrections, obituaries and news."""

RESEARCH_SECTION = re.compile(
    r"^(?:makaleler\s*\((?:dosya|özel\s+sayı|special\s+issue)\)|makaleler|makale|araştırma\s+makalesi|araştırma\s+makaleleri|hakemli\s+araştırma\s+"
    r"makalesi|araştırma\s+notu|araştırma\s+notları|research\s+articles?|research\s+article\s*"
    r"\(general\s+section\)|research\s+notes?|articles?)$",
    re.I,
)
"""Page sections (OJS ``DC.Type.articleType``) that hold research articles or notes."""


@dataclass(frozen=True, slots=True)
class OaiRecord:
    identifier: str
    deleted: bool
    landing_urls: tuple[str, ...] = ()
    galley_urls: tuple[str, ...] = ()
    rights: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    date: str = ""
    sources: tuple[str, ...] = ()
    title: str = ""

    @property
    def issue(self) -> int | None:
        """The issue number in ``dc:source`` ("Sayı 98", "No. 98"), if any."""
        for value in self.sources:
            found = re.search(r"(?:Sayı|No\.|Issue)\s*(\d+)", value)
            if found:
                return int(found.group(1))
        return None


def parse_oai_page(payload: bytes) -> tuple[list[OaiRecord], str | None]:
    """Records of one ``ListRecords`` response and its resumption token (None at the end).

    Raises ``ValueError`` on an OAI error other than ``noRecordsMatch`` or on oversized or
    malformed XML. DTDs and entities are refused.
    """
    if len(payload) > _MAX_OAI_BYTES:
        raise ValueError("OAI response too large")
    if b"<!DOCTYPE" in payload[:2048] or b"<!ENTITY" in payload:
        raise ValueError("OAI response declares a DTD or entities")
    root = ET.fromstring(payload)
    error = root.find(f"{_OAI}error")
    if error is not None:
        if error.get("code") == "noRecordsMatch":
            return [], None
        raise ValueError(f"OAI error {error.get('code')}: {(error.text or '').strip()[:200]}")
    records = []
    for record in root.iter(f"{_OAI}record"):
        header = record.find(f"{_OAI}header")
        if header is None:
            continue
        identifier = (header.findtext(f"{_OAI}identifier") or "").strip()
        if header.get("status") == "deleted":
            records.append(OaiRecord(identifier, True))
            continue

        def values(tag: str, record: ET.Element = record) -> tuple[str, ...]:
            return tuple(
                (element.text or "").strip()
                for element in record.iter(f"{_DC}{tag}")
                if (element.text or "").strip()
            )

        identifiers = values("identifier")
        relations = values("relation")
        records.append(
            OaiRecord(
                identifier=identifier,
                deleted=False,
                landing_urls=tuple(
                    url for url in identifiers if re.search(r"/article/view/\d+$", url)
                ),
                galley_urls=tuple(
                    url for url in relations if re.search(r"/article/view/\d+/\d+$", url)
                ),
                rights=values("rights"),
                types=tuple(value for value in values("type") if not value.startswith("info:")),
                languages=values("language"),
                date=(values("date") or ("",))[0],
                sources=values("source"),
                title=(values("title") or ("",))[0],
            )
        )
    token = root.find(f".//{_OAI}resumptionToken")
    text = (token.text or "").strip() if token is not None else ""
    return records, text or None


@dataclass(frozen=True, slots=True)
class Scope:
    """A source's article scope, applied to OAI records and pages."""

    license: str = "CC-BY-4.0"
    min_issue: int | None = None
    min_year: int | None = None
    excluded_sections: tuple[str, ...] = ()
    page_language: bool = True
    """Whether the page's language tag is the article's (false where it is the site's interface
    language, as on TEAD; language identification on the text still runs)."""
    research_sections: tuple[str, ...] = ()
    """Further page sections that hold this journal's research articles, as reviewed (ATED names
    its research sections by field: "Science Education Research Articles"). Matched exactly."""
    stricter_license: str | None = None
    """The license the documents carry when the journal's own license signals conflict and the
    stricter accepted license applies (content policy, "Conflicting license signals"): records
    and pages may then state ``license`` or this one, and documents carry this one."""

    @property
    def licenses(self) -> frozenset[str]:
        """The licenses the journal's records, pages and PDFs may state."""
        return frozenset(name for name in (self.license, self.stricter_license) if name)

    @property
    def document_license(self) -> str:
        """The license every kept document carries."""
        return self.stricter_license or self.license


def oai_rejection(record: OaiRecord, scope: Scope) -> str | None:
    """Why a record is out of scope before any request, or None."""
    if record.deleted:
        return "deleted"
    labels = {
        name.label for value in record.rights if (name := license_from_url(value)) is not None
    }
    if not labels & scope.licenses:
        return "oai_license"
    if any(EXCLUDED_TYPE.search(value) for value in record.types):
        return "article_type"
    if record.languages and not any(
        value.lower() in ("tr", "tur", "tr_tr", "tr-tr", "turkish", "türkçe")
        for value in record.languages
    ):
        return "language"
    if not record.landing_urls or not record.galley_urls:
        return "no_galley"
    if scope.min_issue is not None and (record.issue is None or record.issue < scope.min_issue):
        return "issue_out_of_scope"
    if scope.min_year is not None and not (
        record.date[:4].isdigit() and int(record.date[:4]) >= scope.min_year
    ):
        return "year_out_of_scope"
    return None


@dataclass(slots=True)
class ArticlePage:
    title: str | None = None
    authors: tuple[str, ...] = ()
    section: str = ""
    language: str = ""
    doi: str | None = None
    dc_rights: tuple[str, ...] = ()
    own_licenses: frozenset[str] = frozenset()
    """License labels on the page outside its header, footer and sidebar, and in DC.Rights."""
    opt_outs: list[str] = field(default_factory=list)
    pdf_links: tuple[str, ...] = ()


_META = re.compile(r"<meta\s+([^>]+)>", re.I)
_ATTR = re.compile(r'([\w:.-]+)\s*=\s*"([^"]*)"|([\w:.-]+)\s*=\s*\'([^\']*)\'')


def _metas(html: str) -> list[tuple[str, str]]:
    found = []
    for match in _META.finditer(html):
        attributes: dict[str, str] = {}
        for attribute in _ATTR.finditer(match.group(1)):
            key = (attribute.group(1) or attribute.group(3) or "").lower()
            attributes[key] = unescape(attribute.group(2) or attribute.group(4) or "")
        if "name" in attributes and "content" in attributes:
            found.append((attributes["name"].strip(), attributes["content"].strip()))
    return found


def article_page(html: str, headers: Sequence[tuple[str, str]] = ()) -> ArticlePage:
    """The facts of an OJS-style article landing page that the gates and provenance use."""
    metas = _metas(html)

    def meta(*names: str) -> list[str]:
        wanted = {name.lower() for name in names}
        return [value for name, value in metas if name.lower() in wanted and value]

    scan = scan_page(html)
    rights = tuple(meta("DC.Rights"))
    own = {
        mark.license.label
        for mark in scan.marks
        if mark.license is not None and mark.position not in ("footer", "sidebar")
    }
    own.update(name.label for value in rights if (name := license_from_url(value)) is not None)
    # citation_title is in the article's own language, like citation_language; DC.Title can be
    # in the site's interface language instead (ATED: English titles of Turkish articles).
    titles = meta("citation_title") or meta("DC.Title")
    dois = meta("citation_doi", "DC.Identifier.DOI")
    title = titles[0] if titles else None
    doi = dois[0] if dois else None
    pdf_links = tuple(
        dict.fromkeys(
            unescape(link)
            for link in re.findall(r'href="([^"]+/article/(?:view|download)/\d+/\d+)"', html)
        )
    )
    return ArticlePage(
        title=title,
        authors=tuple(dict.fromkeys(meta("citation_author", "DC.Creator.PersonalName"))),
        section=(meta("DC.Type.articleType") or [""])[0],
        language=(meta("citation_language", "DC.Language") or [""])[0].lower(),
        doi=doi,
        dc_rights=rights,
        own_licenses=frozenset(own),
        opt_outs=page_opt_outs(scan.robots, scan.tdm_reservation, headers),
        pdf_links=pdf_links,
    )


_LINK = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_GALLEY_ID = re.compile(r"/article/(?:view|download)/(\d+)/(\d+)$")
_TURKISH_LABEL = re.compile(r"\((?:türkçe|turkish)\)", re.I)


def turkish_galley(html: str, galleys: Sequence[str]) -> str | None:
    """The galley in ``galleys`` that the landing page labels as Turkish, if exactly one is.

    OJS adds a galley's language to its link label when it differs from the page's interface
    language: "pdf (Türkçe)" on an English page. A journal that publishes each article with an
    English translation can list the translation's galley first (ATED), so the first galley is
    not always the Turkish text.
    """
    labelled: set[tuple[str, str]] = set()
    for link in _LINK.finditer(html):
        href = re.search(r'href\s*=\s*"([^"]+)"', link.group(1))
        found = _GALLEY_ID.search(unescape(href.group(1))) if href else None
        label = unescape(re.sub(r"<[^>]+>", " ", link.group(2)))
        if found and _TURKISH_LABEL.search(label):
            labelled.add((found.group(1), found.group(2)))
    matches = [
        galley
        for galley in galleys
        if (found := _GALLEY_ID.search(galley)) and (found.group(1), found.group(2)) in labelled
    ]
    return matches[0] if len(matches) == 1 else None


def page_rejection(page: ArticlePage, scope: Scope) -> tuple[str, str | None] | None:
    """``(reason, detail)`` if the page fails a gate, else None."""
    if is_page_opted_out(page.opt_outs):
        return "ai_opt_out", ", ".join(page.opt_outs)
    if not page.own_licenses & scope.licenses:
        detail = ", ".join(sorted(page.own_licenses)) or None
        return ("license_mismatch" if page.own_licenses else "license_signal_missing"), detail
    if page.own_licenses - scope.licenses or (
        scope.stricter_license is None and len(page.own_licenses) > 1
    ):
        return "license_conflict", ", ".join(sorted(page.own_licenses))
    section = page.section.strip()
    if section in scope.excluded_sections or (
        section and not RESEARCH_SECTION.match(section) and section not in scope.research_sections
    ):
        return "article_type", section[:100]
    if scope.page_language and page.language and not page.language.startswith("tr"):
        return "language", page.language[:20]
    if not page.authors:
        return "author_attribution_missing", None
    return None
