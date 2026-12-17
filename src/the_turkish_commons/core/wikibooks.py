"""Turkish Wikibooks (Vikikitap) page rules (``docs/wikibooks.md``).

Pages are grouped into books by their title: a book's pages are named
``<book>/<chapter>`` (``C Sharp Programlama Dili/Diziler``), so a page's book is its
full title up to the first ``/``. Pages outside the main namespace keep their
namespace prefix (``Yemek:Köfteler``, ``Vikiçocuk:Diller/Türkçe``).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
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
# A line that only links back to the book, offers its printable copy or links to the rest
# of a chapter: "Gambas geri dön", "Yazdırılabilir HTML Sürümü", "Devamını oku".
_NAVIGATION_LINE = re.compile(
    r"[ \t]*(?:\w+(?: \w+){0,2} geri dön|Yazdırılabilir(?: HTML)? [Ss]ürüm(?:ü)?"
    r"|Devamını oku(?:[ \t]*[»→>.]+)?)[ \t]*"
)
# A breadcrumb back to the book or a list: "< Yemek listesine dön", "< Yemek Tarifleri |
# Dolmalar", "< Programlama"; one in front of other text: "< Kitaplık:Dil Konuyla ...".
_BREADCRUMB_LINE = re.compile(r"[ \t]*<[ \t]+[^<>\n]{1,80}")
_BREADCRUMB = re.compile(r"^[ \t]*<[ \t]+Kitaplık:\S+[ \t]+")
# A bar to the previous and next pages: "<< Biyokimya'ya giriş | Termodinamik | Kataliz",
# "←Kurulum | Notasyon Kuralları→", "← Kullanılan Diyagramlar — Origami — ... →".
_ARROW_LINE = re.compile(r"[ \t]*(?:<<|←)[^\n]{0,400}|[ \t]*(?:→|←)[ \t]*")
# A line of code that starts with "<<" (a C++ stream continued from the line before:
# "<< '\\n' << sanal_ << '\\n'; }") is not a bar: bars have no ";", braces, double
# quotes or backslashes.
_CODE_SIGN = re.compile(r"[;{}\"\\]")
_SENTENCE_END = re.compile(r"\w[.!?…][\"\u201d\u2019)]*(?:\s|$)")
_ITEM_MARK = re.compile(r"^\s*(?:[-*#>]+|\d+[.)])\s*")
_TABLE_RULE = re.compile(r"\|(?:\s*:?-+:?\s*\|)+")
CONTENTS_TITLES = frozenset({"İçerik", "İçindekiler"})
"""Last title parts of a book's contents page (``C++/Temeller/İçerik``)."""

NO_PROSE_LENGTH = 600
"""A page shorter than this with no sentence in it is a list of names (``no_prose``)."""
GLOSSARY_LINES = 5
_PAIR = re.compile(r"[^:=]{1,40}?\s*(?:[:=]|->|→|⇒)\s+\S")
"""A glossary line: a word or phrase, ``:``, ``=`` or an arrow, and its meaning."""
# A letter heading of a word list ordered by the alphabet: "### Aa", "### Çç".
_LETTER_HEADING = re.compile(r"#+[ \t]*(\w)(\w)[ \t]*")
LETTER_HEADINGS = 3
"""A page of a language course with this many letter headings is a vocabulary."""
# A see-also line: "Ayrıca bkz. Osmanlıca Vezinler", "- Ayrıca bakınız: ...".
_SEE_ALSO = re.compile(r"(?:[-*][ \t]*)?Ayrıca (?:bkz\.?|bak(?:ınız|\.))", re.IGNORECASE)
_URL = re.compile(r"https?://\S+|www\.\S+")


def _list_of_names(content: Sequence[str]) -> bool:
    """Whether every line is a list item of a few words, not a sentence (see
    :func:`has_prose`)."""
    items = pairs = long_items = 0
    for raw in content:
        if _SEE_ALSO.match(raw.strip()):
            continue
        if raw.startswith("|") or not _ITEM_MARK.match(raw):
            return False
        line = _URL.sub("", _ITEM_MARK.sub("", raw)).strip()
        words = len(line.split())
        if words >= 3 and _SENTENCE_END.search(line):
            return False
        items += 1
        long_items += words > 6
        pairs += bool(_PAIR.match(line))
    return items > 0 and long_items * 2 <= items and pairs < GLOSSARY_LINES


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
    """Remove the progress notes, page bars, back links, breadcrumbs ("< Yemek
    listesine dön") and bars to the previous and next pages ("<< Giriş | Termodinamik |
    Kataliz") that Wikibooks templates put in a page's text, and drop the lines
    left empty by them. Code blocks are left as they are, and so is a line of code
    outside them that starts with "<<" (``<< '\\n' << sanal_ << '\\n'; }``)."""
    lines = []
    in_code = False
    for line in text.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
        if in_code or line.startswith("```"):
            lines.append(line)
            continue
        if (
            _NAVIGATION_LINE.fullmatch(line)
            or _BREADCRUMB_LINE.fullmatch(line)
            or (
                _ARROW_LINE.fullmatch(line)
                and not _SENTENCE_END.search(line)
                and not _CODE_SIGN.search(line)
            )
        ):
            continue
        cleaned = _PAGER.sub("", _PROGRESS.sub("", _BREADCRUMB.sub("", line)))
        if cleaned.strip() or not line.strip():
            lines.append(cleaned.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")


def has_prose(text: str, page_title: str = "", language_lesson: bool = False) -> bool:
    """Whether a page holds text, not only a list of names.

    A page of :data:`NO_PROSE_LENGTH` characters or more has text, unless at least half of
    its lines hold a web address (a list of links: "Gambas/Bağlantılar"). Otherwise it has
    text if it has a table with a data row, a line of more than six words or a sentence of
    three words or more, or a glossary of :data:`GLOSSARY_LINES` or more word pairs
    ("die Uhr: saat", "a = a", "ich -> ben"). Code counts when a line outside the code
    explains it; a page of code alone ("Python/Koşul yapıları") does not. Web addresses and
    see-also lines ("Ayrıca bkz. Osmanlıca Vezinler") are not text.

    A page whose text is only list items, none of them a sentence, at most half of them
    longer than six words and fewer than :data:`GLOSSARY_LINES` of them word pairs, is a
    list of names at any length: a book's contents ("Blender 3D: Noob to Pro/İleri
    seviye örnekler"), a list of commands ("SQL/Tüm Komutlar/A") or of recipes
    ("Yemek:Çorbalar"); except on a page of a language course, whose lists are word
    lists. A book's contents ("İçindekiler - Giriş - Action türleri"), a list of
    commands, or a book's front page with only its info box (a table with a heading row
    and no data rows)
    is not text. On a contents page (``…/İçerik``, ``…/İçindekiler``) list items are chapter
    names, so only lines outside the list count. On a page of a language course
    (``language_lesson``) with :data:`LETTER_HEADINGS` or more letter headings ("### Aa"),
    list items of two to six words are word pairs ("- kahve kava", "- ben аз").
    """
    body: list[str] = []
    code_lines = 0
    in_code = False
    for line in text.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
        elif in_code:
            code_lines += 1
        else:
            body.append(line)
    content = [line for line in body if line.strip() and not line.startswith("#")]
    if not language_lesson and not code_lines and _list_of_names(content):
        return False
    links = sum(bool(_URL.search(line)) for line in content)
    if len(text) >= NO_PROSE_LENGTH and links * 2 < len(content):
        return True
    contents = page_title.rsplit("/", 1)[-1].strip() in CONTENTS_TITLES
    letters = 0
    for line in body:
        heading = _LETTER_HEADING.fullmatch(line)
        letters += bool(heading and heading[1] != heading[2] and heading[1].lower() == heading[2])
    vocabulary = language_lesson and letters >= LETTER_HEADINGS
    explained = False
    table_rows = 0
    pairs = 0
    for raw in body:
        if raw.startswith("|"):
            table_rows += not _TABLE_RULE.fullmatch(raw.strip())
            continue
        if _SEE_ALSO.match(raw.strip()):
            continue
        item = bool(_ITEM_MARK.match(raw))
        if contents and item:
            continue
        line = _URL.sub("", _ITEM_MARK.sub("", raw)).strip()
        words = len(line.split())
        if words > 6 or (words >= 3 and _SENTENCE_END.search(line)):
            return True
        explained = explained or words >= 3
        pairs += bool(_PAIR.match(line)) or (vocabulary and item and 2 <= words <= 6)
    return table_rows >= 2 or pairs >= GLOSSARY_LINES or (code_lines > 0 and explained)
