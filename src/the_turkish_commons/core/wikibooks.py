"""Turkish Wikibooks (Vikikitap) page rules (``docs/wikibooks.md``).

Pages are grouped into books by their title: a book's pages are named
``<book>/<chapter>`` (``C Sharp Programlama Dili/Diziler``), so a page's book is its
full title up to the first ``/``. Pages outside the main namespace keep their
namespace prefix (``Yemek:Köfteler``, ``Vikiçocuk:Diller/Türkçe``).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import NamedTuple

DOC_TYPES: Mapping[int, str] = {0: "book", 100: "cookbook", 110: "wikijunior"}
"""Content namespaces of Turkish Wikibooks and the ``doc_type`` of their pages:
the main namespace (books), Yemek (the cookbook's recipes) and Vikiçocuk (Wikijunior)."""

TRANSLATION_TEMPLATE = "Şablon:Çeviri"
"""Marks a page as waiting for translation into Turkish (much of it is in another language)."""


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
    """
    book = book_name(page_title)
    if book in excluded_books:
        return Exclusion("excluded_book", book)
    if TRANSLATION_TEMPLATE in templates:
        return Exclusion("translation_pending", None)
    return None
