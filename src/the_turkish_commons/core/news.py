"""Page-level news signals (content policy, news; license policy §5).

On sites that are not news publishers, a page is left out if any of these fires:

- ``schema_news_article``: schema.org ``NewsArticle`` or one of its subtypes;
- ``url_section``: a section of the URL path named for news, announcements or the press
  (``/haber/``, ``/duyurular/``, ``/basin-bulteni/``, ``/news/``, ...);
- ``agency_credit``: a news agency's credit at the start of the text (``(AA)``, ``İHA``, ...);
- ``first_published``: a note that the piece first appeared in a newspaper or another outlet.

The register classifier, the fifth signal of the policy, is a model and runs outside ``core``.
Each signal is measured on a hand-labelled sample in the phase 3 pilot.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import unquote, urlsplit

NEWS_TYPES = frozenset(
    {
        "NewsArticle",
        "AnalysisNewsArticle",
        "AskPublicNewsArticle",
        "BackgroundNewsArticle",
        "OpinionNewsArticle",
        "ReportageNewsArticle",
        "ReviewNewsArticle",
    }
)
"""schema.org's ``NewsArticle`` and its subtypes."""

NEWS_SECTIONS = frozenset(
    {
        "haber",
        "haberler",
        "duyuru",
        "duyurular",
        "basin",
        "basindan",
        "basin-bulteni",
        "basin-bultenleri",
        "basin-aciklamasi",
        "basin-aciklamalari",
        "basin-odasi",
        "son-dakika",
        "gundem",
        "news",
        "press",
        "press-release",
        "press-releases",
        "announcements",
    }
)
"""Path sections, after Turkish letters are spelled in ASCII and extensions dropped. The English
names are measured in the pilot like the Turkish ones."""

_ASCII = str.maketrans(
    {
        "ı": "i",
        "İ": "i",
        "ş": "s",
        "Ş": "s",
        "ğ": "g",
        "Ğ": "g",
        "ü": "u",
        "Ü": "u",
        "ö": "o",
        "Ö": "o",
        "ç": "c",
        "Ç": "c",
        "â": "a",
        "î": "i",
        "û": "u",
    }
)
_EXTENSION = re.compile(r"\.(?:s?html?|php\d?|aspx?|jsp|cfm)$")

_AGENCY = re.compile(
    r"\((?P<code>AA|[İI]HA|DHA|ANKA|ANHA|[İI]LKHA|UBA|Reuters|AFP|Sputnik|Xinhua|DPA|EFE|"
    r"Bianet|Haber\s+Merkezi)\)|"
    r"(?P<name>Anadolu\s+Ajans[ıi]|[İI]hlas\s+Haber\s+Ajans[ıi]|Demir[öo]ren\s+Haber\s+Ajans[ıi]|"
    r"ANKA\s+Haber\s+Ajans[ıi]|AA\s+muhabiri|[İI]HA\s+muhabiri|DHA\s+muhabiri)"
)
_AGENCY_SPAN = 400
"""How far into the text an agency credit is looked for."""

_FIRST_PUBLISHED = re.compile(
    r"ilk\s+(?:olarak|kez|defa|kez\s+olarak)\b[^.\n]{0,120}?\byay[ıi]n?mlan|"
    r"\b(?:gazete(?:si|sinde|de)|dergi(?:si|sinde)|haber\s+sitesinde)\b[^.\n]{0,60}?"
    r"\byay[ıi]n?mlan(?:m[ıi][şs]t[ıi]r|d[ıi])|"
    r"\b(?:originally|first)\s+(?:published|appeared)\s+(?:in|on|at|by)\b",
    re.IGNORECASE,
)


def schema_news(types: Iterable[str]) -> list[str]:
    """The ``NewsArticle`` family types among schema.org ``types``."""
    return sorted({value for value in types if value in NEWS_TYPES})


def news_sections(url: str) -> list[str]:
    """The URL path's sections that are in ``NEWS_SECTIONS``."""
    path = urlsplit(url).path
    found = []
    for segment in path.split("/"):
        name = unquote(segment).translate(_ASCII).lower()
        name = _EXTENSION.sub("", name)
        if name in NEWS_SECTIONS:
            found.append(name)
    return sorted(set(found))


def agency_credit(text: str) -> str | None:
    """A news agency's credit in the first characters of ``text``, as written; None if none."""
    match = _AGENCY.search(text[:_AGENCY_SPAN])
    return match.group(0) if match else None


def first_published_note(text: str) -> bool:
    """True if ``text`` says the piece first appeared elsewhere ("ilk olarak ... gazetesinde
    yayımlanmıştır", "originally published in ...")."""
    return _FIRST_PUBLISHED.search(text) is not None


def news_signals(url: str, schema_types: Iterable[str], text: str) -> list[str]:
    """The signals that fire for a page: ``schema_news_article``, ``url_section``,
    ``agency_credit``, ``first_published``."""
    signals = []
    if schema_news(schema_types):
        signals.append("schema_news_article")
    if news_sections(url):
        signals.append("url_section")
    if agency_credit(text):
        signals.append("agency_credit")
    if first_published_note(text):
        signals.append("first_published")
    return signals
