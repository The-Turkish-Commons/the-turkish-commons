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

import html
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
  OPTIONAL { ?item wdt:P569 ?date . BIND(YEAR(?date) AS ?birth) }
}
"""
"""Humans with a Turkish Wikipedia article and no date of death, with the years of their dates
of birth. Only the year is asked for: the rule needs nothing more, and the list is published
with the release's records (``docs/provenance.md``)."""

WIKIDATA_HUMANS_HEADER = "?item\t?birth"

_ITEM = re.compile(r"^<?(?:https?://www\.wikidata\.org/entity/)?(Q[1-9][0-9]*)>?$")
_YEAR = re.compile(r'^"?([+-]?[0-9]{1,6})"?(?:\^\^<[^<>]*>)?$')
"""A year as QLever exports it: ``1950``, ``-450`` or a typed literal ``"1950"^^<...#int>``."""


@dataclass(frozen=True, slots=True)
class Exclusion:
    reason: str
    """``disambiguation`` or ``living_person``."""
    detail: str
    """``category``, ``wikidata_no_birth_date`` or ``wikidata_born_1900_or_later``."""


def parse_wikidata_humans(lines: Iterable[str]) -> dict[str, tuple[int, ...]]:
    """Read the TSV result of ``WIKIDATA_HUMANS_QUERY``: QID -> birth years.

    A human without a birth date (or with an unknown one) maps to an empty tuple. Raises
    ``ValueError`` on a wrong header, an unreadable item or a birth value that is not a
    year, such as a full date from an older query.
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
        if not birth:
            continue
        year = _YEAR.match(birth)
        if year is None:
            raise ValueError(f"line {number}: not a year of birth: {birth[:80]!r}")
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
    r"\.([A-ZÇĞİÖŞÜÂÎÛ][a-zçğıöşüâîû]{2,}|Bu|Şu|Ne|En|O)(?![\w.(/@-])"
)
# A call after the full stop (``sonuc.Yazdir ();``) joins a name and a method, not
# two sentences: a bracket that closes on the same line and ends a statement with ``;``.
# A bracket that only explains the next word (``ödemiştir.Galatasaray (futbol takımı)``)
# starts a sentence.
_CODE_CALL = re.compile(r"\s*\([^()\n]*\)\s*;")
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
    if _CODE_CALL.match(match.string, match.end()):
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


def space_glued_sentences(text: str) -> str:
    """Put a space after a full stop that glues two sentences ("dedim.Evin"), outside
    code blocks and tables: the one rule of ``clean_article_text`` that other wiki
    sources need."""
    lines: list[str] = []
    in_code = False
    for line in text.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and not line.startswith("|"):
            line = _GLUED_SENTENCE.sub(_space_glued_sentence, line)
        lines.append(line)
    return "\n".join(lines)


_TO_SUPERSCRIPT = str.maketrans("0123456789+-\u2212", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻")
_LETTER = "0-9A-Za-zÇĞİÖŞÜçğıöşüâîûÂÎÛ"
_SOURCE_SUPERSCRIPT = re.compile(r"<sup>\s*([+\-\u2212]?\d{1,3})\s*</sup>", re.IGNORECASE)
_LINK_END = re.compile(r"\[\[(?:[^|\[\]]*\|)?([^|\[\]]*)\]\]$")
_LINK_START = re.compile(r"^\s*\[\[(?:[^|\[\]]*\|)?")
_BASE = re.compile(rf"([{_LETTER}]{{1,6}})$")
_NEXT_WORD = re.compile(rf"\s*([{_LETTER}]{{1,4}})")


@dataclass(frozen=True)
class _SourceSuperscript:
    base: str
    """The word or number before it: ``10`` in ``10<sup>-14</sup>``."""
    number: str
    following: str
    """The start of the word after it, or empty."""
    before: str
    """The character before the base, as the page shows it (a space for any space)."""
    after: str
    """The character after it, as the page shows it (a space for any space)."""


def _shown_char(text: str) -> str:
    """The first character that ``text`` shows, with entities read and any space as " "."""
    shown = html.unescape(text)[:1]
    return " " if not shown or shown.isspace() else shown


def _source_superscripts(source_text: str) -> list[_SourceSuperscript]:
    """The numeric superscripts of the wikitext, for "10<sup>-14</sup> [[bar]]":
    the word before ("10"), the number ("-14"), the start of the word after ("bar")
    and the characters around them."""
    found = []
    for match in _SOURCE_SUPERSCRIPT.finditer(source_text):
        before = _LINK_END.sub(r"\1", source_text[max(0, match.start() - 400) : match.start()])
        base = _BASE.search(before)
        if base is None:
            continue
        after = _OUTER_SUP_END.sub(
            "}", _LINK_START.sub(" ", source_text[match.end() : match.end() + 80])
        )
        following = _NEXT_WORD.match(after)
        previous = _TEMPLATE_PARAMETER.sub("|", before[: base.start()])
        previous = _OUTER_SUP_START.sub("{", _EXTERNAL_LABEL_START.sub("", previous))
        entity = _TRAILING_ENTITY.search(previous)
        found.append(
            _SourceSuperscript(
                base.group(1),
                match.group(1),
                following.group(1) if following else "",
                _shown_char(entity.group() if entity else previous[-1:]),
                _shown_char(after),
            )
        )
    return found


_TRAILING_ENTITY = re.compile(r"&#?\w+;$")
# The start of an external link's label (``[https://… 2<sup>105</sup>]``), which the
# page does not show: the character before the superscript is the one before "[".
# A superscript inside another (``10<sup>10<sup>100</sup></sup>``): the outer tags
# count as markup, which the page does not show.
# A named template parameter (``{{math|1=3987<sup>12</sup>}}``): the page shows
# neither the name nor the "=".
_TEMPLATE_PARAMETER = re.compile(r"\|\s*\w+\s*=\s*$")
_OUTER_SUP_START = re.compile(r"<sup>$", re.IGNORECASE)
_OUTER_SUP_END = re.compile(r"^</sup>", re.IGNORECASE)
_EXTERNAL_LABEL_START = re.compile(r"\[(?:https?:)?//[^\s\]]+ +$")
_MATH_SPAN = re.compile(r"\$\$.+?\$\$|\$[^$\n]+\$|`[^`\n]+`", re.DOTALL)
_FENCE = re.compile(r"^```.*?^```", re.DOTALL | re.MULTILINE)


def _protected_spans(text: str) -> list[tuple[int, int]]:
    """Formulas and code in the text, where digits are never raised."""
    spans = [match.span() for match in _FENCE.finditer(text)]
    spans += [match.span() for match in _MATH_SPAN.finditer(text)]
    return spans


def _inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


# Wiki markup next to a superscript (``:55<sup>2</sup>``, ``{{math|3<sup>2</sup>}}``),
# which the page does not show: the text may have a space or a cell border there.
_MARKUP = frozenset("'[]{}|:*#;!")
_BEFORE_MARKUP = frozenset(" |'(\"")
_AFTER_MARKUP = frozenset(" |'),.;:\"")


def _same_neighbours(text: str, match: re.Match[str], found: _SourceSuperscript) -> bool:
    """After a number, a match counts only where the characters on both sides are the
    ones around the superscript in the wikitext (``(10`` and ``10⁹ Hz``), or a space
    or a border where the wikitext has markup."""
    before = _shown_char(text[match.start() - 1]) if match.start() else " "
    after = _shown_char(text[match.end(1) :])
    if _NUMBER_GOES_ON.match(text, match.end(1)) and found.after != after:
        return False
    if found.after == "<" and (found.base == "10" or found.number[:1] in _SIGNS):
        # A tag after a power of ten (``10<sup>-6</sup><ref>``) shows as nothing.
        return _neighbour(found.before, before, _BEFORE_MARKUP) and after in _AFTER_TAG
    # the word after may follow with no space: ``10<sup>8</sup> {{solar mass}}`` is "10⁸M☉"
    glued = bool(found.following) and found.after == " " and after == found.following[:1]
    return _neighbour(found.before, before, _BEFORE_MARKUP) and (
        glued or _neighbour(found.after, after, _AFTER_MARKUP)
    )


_SIGNS = frozenset("+-\u2212")
_AFTER_TAG = _AFTER_MARKUP | {"$"}
# A thousands or decimal separator and more digits: "268,435,456" is one number.
_NUMBER_GOES_ON = re.compile(r"[.,]\d")


def _neighbour(source: str, shown: str, after_markup: frozenset[str]) -> bool:
    return shown == source or (source in _MARKUP and shown in after_markup)


def restore_superscripts(text: str, source_text: str) -> str:
    """Put back the numeric superscripts that the rendered text writes as plain digits:
    "10-14 bar" is "10⁻¹⁴ bar" and "km2" is "km²" where the wikitext has
    ``10<sup>-14</sup>`` and ``km<sup>2</sup>``. Each one is looked for in order, with
    the word before and after it, so that a number that only reads the same
    ("106 kişi") is left alone; one that is not found (in an infobox or a reference
    that the text leaves out) is skipped. Formulas (``$…$``) and code are never
    touched, and after a number (``10<sup>9</sup>``) the characters on both sides
    must match the wikitext's, so that ``\\frac{1}{32}`` does not become ``3²``."""
    protected = _protected_spans(text)
    cursor = 0
    for found in _source_superscripts(source_text):
        number = found.number
        digits = number.lstrip("+-\u2212")
        signs = (
            "[-\u2212]"
            if number[:1] in "-\u2212"
            else re.escape(number[:1])
            if number[:1] == "+"
            else ""
        )
        following = found.following
        after = rf"(?=[\s(]*{re.escape(following)})" if following else rf"(?![{_LETTER}])"
        pattern = re.compile(
            rf"(?<![{_LETTER}]){re.escape(found.base)}({signs}{digits})(?!\d){after}"
        )
        numeric = found.base.isdigit()
        position = cursor
        while (match := pattern.search(text, position)) is not None:
            if not _inside(match.start(), protected) and (
                not numeric or _same_neighbours(text, match, found)
            ):
                break
            position = match.start() + 1
        if match is None:
            continue
        raised = match.group(1).translate(_TO_SUPERSCRIPT)
        text = f"{text[: match.start(1)]}{raised}{text[match.end(1) :]}"
        cursor = match.start(1) + len(raised)
    return text
