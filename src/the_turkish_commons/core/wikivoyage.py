"""Turkish Wikivoyage (Vikigezgin) page rules (``docs/wikivoyage.md``).

Wikivoyage's listing and marker templates (``görün``, ``yapın``, ``yiyin``, ``uyuyun``,
``marker``) render a place's coordinates in front of its name, the two numbers (and the marker's
number) written together with no space (``-33.4375-70.651 Santiago``, ``40.76935429.4267936
Osman Hamdi Bey Müzesi``), and its phone number after a ``☏`` sign. The coordinates are
removed. A phone number after ``☏`` is a business's contact detail, but it may be in any
country's format, which ``core.pii`` does not recognise, so it is masked here; e-mail
addresses are masked by the
``mask_pii`` step like any other.
"""

from __future__ import annotations

import re

from the_turkish_commons.core.pii import PHONE_TAG

DOC_TYPE = "travel_guide"

# Latitude and longitude written together: a number with a decimal point followed, with no
# space, by another, standing alone as a word and followed by a name. Population figures
# written with thousands points ("1.783.431 kişi", "20.579.000'dir"), dates and price ranges
# look the same, but are not followed by a capitalised word, so only that case is removed
# (checked on the 2026-12-13 dump: docs/wikivoyage.md).
_COORDINATES = re.compile(
    r"(?<![\w.,-])-?\d{1,2}\.\d+-?\d{1,3}\.\d+(?![\w.,])[ \t\u00a0]+(?=(\w+))"
)
# "☏ +90 232 274-21-87", "☏ +49 2241 - 96985-33", "☏ + 264-61-221 355", "faks: +90 ...".
_LISTING_PHONE = re.compile(r"(☏|\b[Ff]aks:)[ \t\u00a0]*\+?[ \t\u00a0]*\(?\d[\d \t\u00a0()./-]*\d")
DISAMBIGUATION_TEMPLATE = "Şablon:Anlam ayrımı"
DISAMBIGUATION_CATEGORY = "Anlam ayrımı"
MAIN_PAGES = frozenset({"Anasayfa", "Ana Sayfa"})
"""The wiki's main page: links to the project, not a travel guide."""
_HEADING = re.compile(r"#{1,6} ")
_CURRENCIES = frozenset({"TL", "TRY", "YTL", "USD", "EUR", "GBP", "CHF", "RUB", "UAH", "JPY"})


def strip_coordinates(text: str) -> str:
    """Remove the coordinates that marker and listing templates render before a name."""
    return _COORDINATES.sub(_coordinates, text)


def _coordinates(match: re.Match[str]) -> str:
    word = match.group(1)
    # A capitalised name follows coordinates (including acronyms such as "TCG Gayret"); a
    # currency code after a price range ("3.50-4.20 TL") does not count.
    is_name = word[0].isupper() and word not in _CURRENCIES
    return "" if is_name else match.group(0)


def mask_listing_phones(text: str) -> str:
    """Replace the number after a listing's ``☏`` sign with ``<PHONE>``."""
    return _LISTING_PHONE.sub(lambda m: f"{m.group(1)} {PHONE_TAG}", text)


def clean_listings(text: str) -> str:
    """Both of the above, and the lines they leave empty or blank-padded tidied."""
    out: list[str] = []
    for raw in text.split("\n"):
        line = mask_listing_phones(strip_coordinates(raw))
        if line != raw:
            line = line.strip(" \t\u00a0")
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    return "\n".join(out).strip()


def exclusion(title: str, templates: list[str], categories: list[str]) -> str | None:
    """The reason a page is not a travel guide: ``main_page`` or ``disambiguation``."""
    if title in MAIN_PAGES:
        return "main_page"
    if DISAMBIGUATION_TEMPLATE in templates or DISAMBIGUATION_CATEGORY in categories:
        return "disambiguation"
    return None


STUB_WORDS = 50
"""A page with fewer words than this, once extracted, is a stub (source candidates §6-8)."""


def is_stub(text: str) -> bool:
    """Whether a page has fewer than ``STUB_WORDS`` whitespace-separated words, headings
    included."""
    return len(text.split()) < STUB_WORDS


def has_body(text: str) -> bool:
    """Whether a page has any line that is not a section heading (a skeleton page has none)."""
    return any(line.strip() and not _HEADING.match(line) for line in text.split("\n"))
