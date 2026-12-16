"""Turkish Wikibooks (Vikikitap) page rules (``docs/wikibooks.md``).

Pages are grouped into books by their title: a book's pages are named
``<book>/<chapter>`` (``C Sharp Programlama Dili/Diziler``), so a page's book is its
full title up to the first ``/``. Pages outside the main namespace keep their
namespace prefix (``Yemek:Köfteler``, ``Vikiçocuk:Diller/Türkçe``).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import NamedTuple

DOC_TYPES: Mapping[int, str] = {0: "book", 100: "cookbook", 110: "wikijunior"}
"""Content namespaces of Turkish Wikibooks and the ``doc_type`` of their pages:
the main namespace (books), Yemek (the cookbook's recipes) and Vikiçocuk (Wikijunior)."""

TRANSLATION_TEMPLATE = "Şablon:Çeviri"
"""Marks a page as waiting for translation into Turkish (much of it is in another language)."""

PRINT_VERSION = "yazdırılabilir sürüm"
"""The last part of the title of a page that repeats its book on one page for printing
(``Vikiçocuk:Renkler/Yazdırılabilir sürüm``)."""

# A chapter's progress note from the progress templates: "Gelişim: %20",
# "Gelişim: %00 (30 Ekim 2019 itibariyle)".
_PROGRESS = re.compile(r"[ \t]*Gelişim: ?%[ \t]?\d+(?:[ \t]*\([^()\n]*itibar[ıi]yl[ae]\))?")
# A page bar of numbered pages inside a line: "BEŞ inek Önceki 1 2 3 … 20 Sonraki".
_PAGER = re.compile(r"[ \t]*Önceki(?:[ \t]+\d+){3,}[ \t]+Sonraki\b")
# A line that only links back to the book or offers its printable copy:
# "Gambas geri dön", "Yazdırılabilir HTML Sürümü".
_NAVIGATION_LINE = re.compile(
    r"[ \t]*(?:\w+(?: \w+){0,2} geri dön|Yazdırılabilir(?: HTML)? [Ss]ürüm(?:ü)?)[ \t]*"
)
# A breadcrumb back to the book or a list: "< Yemek listesine dön", "< Yemek Tarifleri |
# Dolmalar", "< Programlama"; one in front of other text: "< Kitaplık:Dil Konuyla ...".
_BREADCRUMB_LINE = re.compile(r"[ \t]*<[ \t]+[^<>\n]{1,80}")
_BREADCRUMB = re.compile(r"^[ \t]*<[ \t]+Kitaplık:\S+[ \t]+")


class Exclusion(NamedTuple):
    reason: str
    detail: str | None


def full_title(title: str, namespace_text: str) -> str:
    """The page name with its namespace prefix, as in the page's URL."""
    return f"{namespace_text}:{title}" if namespace_text else title


def book_name(page_title: str) -> str:
    """The book of a page: its full title up to the first ``/``."""
    return page_title.split("/", 1)[0].strip()


def exclusion(
    page_title: str, templates: Collection[str], excluded_books: Collection[str]
) -> Exclusion | None:
    """Why a page is left out, if it is.

    ``excluded_book``: its book is on the run's list of excluded books.
    ``translation_pending``: it carries the template for pages waiting for translation.
    ``print_version``: it is a book's printable copy, which repeats the book's pages.
    """
    book = book_name(page_title)
    if book in excluded_books:
        return Exclusion("excluded_book", book)
    if "/" in page_title and page_title.rsplit("/", 1)[1].strip().casefold() == PRINT_VERSION:
        return Exclusion("print_version", None)
    if TRANSLATION_TEMPLATE in templates:
        return Exclusion("translation_pending", None)
    return None


def strip_navigation(text: str) -> str:
    """Remove the progress notes, page bars, back links and breadcrumbs ("< Yemek
    listesine dön") that Wikibooks templates put in a page's text, and drop the lines
    left empty by them. Code blocks are left as they are."""
    lines = []
    in_code = False
    for line in text.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
        if in_code or line.startswith("```"):
            lines.append(line)
            continue
        if _NAVIGATION_LINE.fullmatch(line) or _BREADCRUMB_LINE.fullmatch(line):
            continue
        cleaned = _PAGER.sub("", _PROGRESS.sub("", _BREADCRUMB.sub("", line)))
        if cleaned.strip() or not line.strip():
            lines.append(cleaned.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
