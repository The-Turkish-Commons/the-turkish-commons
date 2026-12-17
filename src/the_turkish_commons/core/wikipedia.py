"""Which Turkish Wikipedia pages are left out of the corpus, and why.

Left out (``docs/content-policy.md``):

- disambiguation pages (category "Anlam ayrımı sayfaları");
- biographies of living people:

  1. pages in the category "Yaşayan insanlar", in every case;
  2. pages whose Wikidata item is a human (P31=Q5) without a date of death
     (P570), unless the person was born before 1900 (P569) or the page is in a
     death category ("... ölenler"). Without a birth date, and without a death
     category, the page is left out.

The Wikidata part needs the list of such humans with their birth dates. It is
the result of ``WIKIDATA_HUMANS_QUERY`` (run on a QLever endpoint, saved as TSV)
and a raw input of the run.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from the_turkish_commons.core.wikitext import WikitextOptions

LIVING_PEOPLE_CATEGORY = "Yaşayan insanlar"
DISAMBIGUATION_CATEGORY = "Anlam ayrımı sayfaları"
BIRTH_YEAR_LIMIT = 1900
"""People born before this year are not treated as living without a date of death."""

WIKIDATA_HUMANS_QUERY = """\
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX schema: <http://schema.org/>
SELECT ?item ?birth WHERE {
  ?article schema:about ?item ;
           schema:isPartOf <https://tr.wikipedia.org/> .
  ?item wdt:P31 wd:Q5 .
  FILTER NOT EXISTS { ?item wdt:P570 ?death }
  OPTIONAL { ?item wdt:P569 ?birth }
}
"""
"""Humans with a Turkish Wikipedia article and no date of death, with their dates of birth."""

WIKIDATA_HUMANS_HEADER = "?item\t?birth"

_ITEM = re.compile(r"^<?(?:https?://www\.wikidata\.org/entity/)?(Q[1-9][0-9]*)>?$")
_YEAR = re.compile(r'^"?([+-]?[0-9]{1,6})-[0-9]{2}-[0-9]{2}T')


@dataclass(frozen=True, slots=True)
class Exclusion:
    reason: str
    """``disambiguation`` or ``living_person``."""
    detail: str
    """``category``, ``wikidata_no_birth_date`` or ``wikidata_born_1900_or_later``."""


def parse_wikidata_humans(lines: Iterable[str]) -> dict[str, tuple[int, ...]]:
    """Read the TSV result of ``WIKIDATA_HUMANS_QUERY``: QID -> birth years.

    A human without a (readable) birth date maps to an empty tuple. Raises
    ``ValueError`` on a wrong header or an unreadable item.
    """
    humans: dict[str, list[int]] = {}
    rows = iter(lines)
    header = next(rows, "").rstrip("\r\n")
    if header != WIKIDATA_HUMANS_HEADER:
        raise ValueError(f"expected the header {WIKIDATA_HUMANS_HEADER!r}, got {header[:80]!r}")
    for number, row in enumerate(rows, start=2):
        row = row.rstrip("\r\n")
        if not row:
            continue
        item, _, birth = row.partition("\t")
        match = _ITEM.match(item)
        if match is None:
            raise ValueError(f"line {number}: not a Wikidata item: {item[:80]!r}")
        years = humans.setdefault(match.group(1), [])
        year = _YEAR.match(birth)
        if year is not None:
            years.append(int(year.group(1)))
    return {qid: tuple(years) for qid, years in humans.items()}


def is_death_category(category: str) -> bool:
    """Categories such as "1950'de ölenler" or "İstanbul ilinde ölenler"."""
    words = category.split()
    return len(words) > 1 and words[-1] == "ölenler"


def exclusion(
    categories: Sequence[str],
    wikidata_item: str | None,
    humans: Mapping[str, tuple[int, ...]],
) -> Exclusion | None:
    """Why a page is left out, or None if it is kept."""
    if DISAMBIGUATION_CATEGORY in categories:
        return Exclusion("disambiguation", "category")
    if LIVING_PEOPLE_CATEGORY in categories:
        return Exclusion("living_person", "category")
    if wikidata_item is None or wikidata_item not in humans:
        return None
    if any(is_death_category(category) for category in categories):
        return None
    years = humans[wikidata_item]
    if not years:
        return Exclusion("living_person", "wikidata_no_birth_date")
    if max(years) >= BIRTH_YEAR_LIMIT:
        return Exclusion("living_person", "wikidata_born_1900_or_later")
    return None


MATCH_BOX_TEMPLATES = frozenset(
    {
        "Futbol maçı kutusu",
        "Kapanabilir futbol maçı kutusu",
        "Futbolkutusu",
        "Football box",
        "Footballbox",
        "Football box collapsible",
        "Footballbox collapsible",
        "#invoke:futbol maçı kutusu",
        "#invoke:Futbol maçı kutusu",
        "Basketbol maçı kutusu",
        "Kapanabilir basketbol maçı kutusu",
        "Buz hokeyi maçı kutusu",
    }
)
"""Match boxes. The search text has only the team names of each (``Belçika v
Kazakistan``): the date, score, goals and venue are in a table it leaves out. A page
of results would read as a run of names, so their text is cut."""

LIST_AND_QUOTE_TEMPLATES: Mapping[str, str | tuple[str, ...]] = MappingProxyType(
    {
        **dict.fromkeys(
            (
                "Sütunlu liste",
                "Columns-list",
                "Düz liste",
                "Flat list",
                "Flatlist",
                "Plain list",
                "Plainlist",
            ),
            ("2", "1"),
        ),
        **dict.fromkeys(
            ("Alıntı", "Quote", "Blockquote", "Cquote"), ("text", "metin", "alıntı", "1")
        ),
        "SAlıntı": ("2", "1"),
    }
)
"""Templates around a list in columns or a quotation: their list or quoted text is the
article's own. The search text often leaves a quotation out, and the list templates'
own markup kept a parse from seeing the items. ``{{Sütunlu liste|2|...}}`` gives its
column count first; a quotation's second parameter is its author."""

WIKIPEDIA_OPTIONS = WikitextOptions(
    layout=LIST_AND_QUOTE_TEMPLATES,
    cut=MATCH_BOX_TEMPLATES,
    blocks=frozenset({"Alıntı", "Quote", "Blockquote", "Cquote", "SAlıntı"}),
)


# Inline maintenance tags that templates such as {{kaynak belirtilmeli}} show in
# the search text. Editorial brackets inside quotations ("[sic]", "[bir]") stay.
MAINTENANCE_TAGS = (
    "kaynak belirtilmeli",
    "tam kaynak belirtilmeli",
    "kaynak belirt",
    "daha iyi kaynak gerekli",
    "birincil olmayan kaynak gerekli",
    "üçüncül kaynak gerekli",
    "kaynak güvenilir mi?",
    "kaynağınca desteklenmiyor",
    "alıntı gerekli",
    "referans gereklidir",
    "sayfa belirt",
    "anlam ayrımı gerekli",
    "netleştirme gerekli",
    "daha geniş açıklama gerekli",
    "özgün araştırma?",
    "güncellenmeli",
    "kim?",
    "kime göre?",
    "kimin tarafından?",
    "ne zaman?",
    "nerede?",
    "hangileri?",
)
_MAINTENANCE_TAG = re.compile(
    r"[ \t]*\[\s*(?:"
    + "|".join(re.escape(tag) for tag in sorted(MAINTENANCE_TAGS, key=len, reverse=True))
    + r")\s*\]"
)
# Error messages that MediaWiki rendered into the page for broken references,
# modules or templates, and a chat tool's citation marker pasted into one article.
_RENDERED_ERROR = re.compile(
    r"[ \t]*(?:"
    r"Kaynak hatası: [^\n]*?\(Bkz: Kaynak gösterme\)"
    r"|Lua hatası(?: \d+ satırında Modül:[^:\n]+)?: "
    r"(?:attempt to [^\n]*?\(a nil value\)\.?|too many expensive function calls\.)"
    r"|:contentReference\[oaicite:\d+\]\{index=\d+\}"
    r")"
)
# A sentence glued to the next one ("etmişlerdir.Vokalde"): a lowercase word of
# three letters or more, a full stop, then a capitalised word. Tokens that look
# like domain names, code or abbreviations are left alone, and so is a capitalised
# word before the full stop: a name space (``System.Data``), an abbreviation
# (``Kdz.Ereğli``, ``Çev.Yavuzer``) or a name (``India.Arie``).
_GLUED_SENTENCE = re.compile(
    r"(?<![\w./@:\\-])([a-zçğıöşüâîû]{3,})"
    r"\.([A-ZÇĞİÖŞÜÂÎÛ][a-zçğıöşüâîû]{2,})(?![\w.(/@-])"
)
_EXTRA_BLANK_LINES = re.compile(r"\n{3,}")
# The sort key that the "as of" template hides next to its date: ``Ocak 2017
# (2017-01) itibarıyla``.
_AS_OF_KEY = re.compile(r"\b(\d{4}) \(\1-\d{2}(?:-\d{2})?\)(?= itibarıyla)")
# The axis label left of a population chart (``Kişi``) after the sentence that
# introduces the chart, which the search text does not have.
_CHART_LABEL = "Kişi"
_NOT_A_SENTENCE_END = frozenset({"bölg", "alph", "yandex", "misli", "dizi"})
_NOT_A_SENTENCE_START = frozenset(
    {"com", "net", "org", "gov", "edu", "info", "length", "count", "text", "value", "name"}
)


def _drop_tag(match: re.Match[str]) -> str:
    """A tag between a sentence's full stop and the next sentence leaves a space."""
    text, start, end = match.string, match.start(), match.end()
    if start and end < len(text) and text[start - 1] in ".!?" and text[end].isalpha():
        return " "
    return ""


def _space_glued_sentence(match: re.Match[str]) -> str:
    before, after = match.group(1), match.group(2)
    if before.lower() in _NOT_A_SENTENCE_END or after.lower() in _NOT_A_SENTENCE_START:
        return match.group(0)
    return f"{before}. {after}"


def _last_text(lines: list[str]) -> str:
    return next((line for line in reversed(lines) if line.strip()), "")


def clean_article_text(text: str) -> str:
    """Remove maintenance tags, rendered error messages, the hidden sort key of "as
    of" dates and the axis label of a population chart, and put a space after a full
    stop that glues two sentences. Code blocks are left as they are; glued
    sentences are fixed outside tables only."""
    lines: list[str] = []
    in_code = False
    dropped = False
    for line in text.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code:
            cleaned = _RENDERED_ERROR.sub("", _MAINTENANCE_TAG.sub(_drop_tag, line))
            cleaned = _AS_OF_KEY.sub(r"\1", cleaned)
            if cleaned == _CHART_LABEL and _last_text(lines).endswith(":"):
                cleaned = ""
            if not cleaned.startswith("|"):
                cleaned = _GLUED_SENTENCE.sub(_space_glued_sentence, cleaned)
            if cleaned != line:
                cleaned = cleaned.rstrip()
                if not cleaned.strip():
                    dropped = True
                    continue  # the line only held a tag or an error message
            line = cleaned
        lines.append(line)
    text = "\n".join(lines)
    return _EXTRA_BLANK_LINES.sub("\n\n", text).strip("\n") if dropped else text


_TO_SUPERSCRIPT = str.maketrans("0123456789+-\u2212", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻")
_LETTER = "0-9A-Za-zÇĞİÖŞÜçğıöşüâîûÂÎÛ"
_SOURCE_SUPERSCRIPT = re.compile(r"<sup>\s*([+\-\u2212]?\d{1,3})\s*</sup>", re.IGNORECASE)
_LINK_END = re.compile(r"\[\[(?:[^|\[\]]*\|)?([^|\[\]]*)\]\]$")
_LINK_START = re.compile(r"^\s*\[\[(?:[^|\[\]]*\|)?")
_BASE = re.compile(rf"([{_LETTER}]{{1,6}})$")
_NEXT_WORD = re.compile(rf"\s*([{_LETTER}]{{1,4}})")


def _source_superscripts(source_text: str) -> list[tuple[str, str, str]]:
    """The numeric superscripts of the wikitext: (the word before, the number, the
    start of the word after), for "10<sup>-14</sup> [[bar]]" ("10", "-14", "bar")."""
    found = []
    for match in _SOURCE_SUPERSCRIPT.finditer(source_text):
        before = _LINK_END.sub(r"\1", source_text[max(0, match.start() - 80) : match.start()])
        base = _BASE.search(before)
        if base is None:
            continue
        after = _LINK_START.sub(" ", source_text[match.end() : match.end() + 80])
        following = _NEXT_WORD.match(after)
        found.append((base.group(1), match.group(1), following.group(1) if following else ""))
    return found


def restore_superscripts(text: str, source_text: str) -> str:
    """Put back the numeric superscripts that the rendered text writes as plain digits:
    "10-14 bar" is "10⁻¹⁴ bar" and "km2" is "km²" where the wikitext has
    ``10<sup>-14</sup>`` and ``km<sup>2</sup>``. Each one is looked for in order, with
    the word before and after it, so that a number that only reads the same
    ("106 kişi") is left alone; one that is not found (in an infobox or a reference
    that the text leaves out) is skipped."""
    cursor = 0
    for base, number, following in _source_superscripts(source_text):
        digits = number.lstrip("+-\u2212")
        signs = (
            "[-\u2212]"
            if number[:1] in "-\u2212"
            else re.escape(number[:1])
            if number[:1] == "+"
            else ""
        )
        after = rf"(?=[\s(]*{re.escape(following)})" if following else rf"(?![{_LETTER}])"
        pattern = re.compile(rf"(?<![{_LETTER}]){re.escape(base)}({signs}{digits})(?!\d){after}")
        match = pattern.search(text, cursor)
        if match is None:
            continue
        raised = match.group(1).translate(_TO_SUPERSCRIPT)
        text = f"{text[: match.start(1)]}{raised}{text[match.end(1) :]}"
        cursor = match.start(1) + len(raised)
    return text
