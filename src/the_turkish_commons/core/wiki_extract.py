"""A+ extraction of a Wikipedia article: the search text, cut along the wikitext structure.

The inputs are two fields of a CirrusSearch index record:

- ``text`` ("A"): the article text with its templates expanded, so dates, units,
  names and numbers produced by templates are there, but without paragraph
  breaks or headings, and with reference lists at the end;
- ``source_text``: the wikitext, read by ``the_turkish_commons.core.wikitext``
  into headings and lines ("B").

Each B line is located in A with word anchors, and the A span becomes the line's
text. Anchors never cross a template mark, and a line not found within the
search window is looked up once more with a unique anchor in the rest of A
(template output, such as a long generated list, can push it far). Then:

- A text between located lines (or before the first one):
  - spanning a left-out section or gallery: cut;
  - at most ``SMALL_GAP`` words: attached to the neighbouring line if there is
    evidence that it belongs to it (no space between them, or the line starts
    or ends with template output there), otherwise dropped;
  - longer: kept as a block of its own (``a_only``), usually template output.
- A text after the last located line (reference and link lists): cut.
- Tables come from the wikitext (A has none) and keep their place.
- Code blocks come from the wikitext too. A has their code flattened: it is
  located like a line and replaced by the code block (A text spanning a code
  block that is not located is cut).
- A paragraph with preformatted lines is located as a whole, and its A text is
  cut back into those lines.
- A B line that cannot be located keeps its own wikitext rendering
  (``origin="b"``), so that its content is not lost silently, unless every one
  of its words is in the ``a_only`` block kept for the same gap.

``to_markdown`` also removes markup that the search text and the wikitext rendering
leave behind outside code blocks: behaviour switches (``__NOTOC__``,
``__İÇİNDEKİLER__``), transclusion tags (``<noinclude>``, ``<onlyinclude>``),
layout tags (``<center>``, ``<small>``) and Parsoid tags with an ``mw`` id
(``<i id="mwAB">x</i>`` becomes ``x``).
"""

from __future__ import annotations

import itertools
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from the_turkish_commons.core.wikitext import (
    DEFAULT_OPTIONS,
    TEMPLATE_MARK,
    Boundary,
    Code,
    Formula,
    Line,
    PageStructure,
    Piece,
    SectionHeading,
    Table,
    WikitextOptions,
    page_structure,
)

SMALL_GAP = 12
"""Unlocated A text of at most this many words is attached to a neighbouring line or dropped."""

_WINDOW = 400  # words after the previous line that are searched for a line's start
_SHORT_ANCHOR_WINDOW = 30  # the same, for anchors of fewer than 3 words
_ANCHOR = 4  # anchor length in words
_TRIES = 6  # anchor positions tried per segment
_LOCATE_ROUNDS = 4  # locating passes, each leaving out more stray list items
_STRAY_RUN = 5  # list items in a run before most of them must be found in A
_SHORT_ITEM = 3  # words of a list item that can be found in A by chance
_ITEM_SLACK = 3  # words that A can have between two list items beside the items' own
_WORD = re.compile(r"\w+")
_SPACES = re.compile(r"\s+")
_STRIPPED_MARKUP = re.compile(
    r"( ?)(?:__[A-ZÇĞİÖŞÜ]{3,}__"  # behaviour switch
    r"|(?i:</?(?:noinclude|includeonly|onlyinclude|center|small|font)\b[^>]*>)"
    r'|<br id="mw[^"]*"[^>]*>'
    r"|\[(?:edit|değiştir|düzenle|kaynağı değiştir)(?: \| (?:kaynağı )?değiştir)?\])"  # edit link
    r"( ?)"
)
_TEMPLATE_NAME = re.compile(
    r"\{\{\s*(?:(?:Şablon|Template|şablon|template):)?([^{}|#:\n]+?)\s*[|}]"
)
_EDIT_URL = re.compile(r"[?&]action=edit\b")
# A line of nothing but layout tags that the wikitext left open or unmatched, such as
# ``<div id="Belgium v Kazakhstan">`` before a match box or a lone ``</tr>``.
_TAG_LINE = re.compile(
    r"\s*(?:</?(?:div|span|tr|td|th|table|tbody|p|font|center|small)\b[^>\n]*>\s*)+",
    re.IGNORECASE,
)
# A Wikibooks navigation line: "Yemek listesine dön", "Önceki ders -- Sonraki ders",
# "Önceki 1 2 3 Sonraki".
_NAV_LINE = re.compile(
    r"\s*(?:\w+(?: \w+){0,2} listesine dön"
    r"|(?:Dolaşım\s+)?Önceki (?:ders|sayfa)[\s\-\u2013\u2014|]*Sonraki (?:ders|sayfa)"
    r"|Önceki(?:\s+\d+)+\s+Sonraki)\s*"
)
# A line of table markup with nothing but attributes, left when a table was not closed
# (an outer layout table around other tables): ``{| table width=100% | width=50% |``.
# ``| width="33%" valign="top" |``: a cell's attributes, of a table that did not parse.
_CELL_ATTRIBUTES_LINE = re.compile(
    r"\s*\|\s*(?:[\w-]+\s*=\s*(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s|\"']+)\s*)+\|\s*"
)
_TABLE_MARKUP_LINE = re.compile(
    r"\s*(?:\{\||\|\}|\|-(?!-))"
    r"(?:\s*+(?:[\w-]++(?:\s*=\s*(?:\"[^\"\n]*+\"|'[^'\n]*+'|[^\s|\"']++))?+|\|))*+\s*"
)
# Parentheses that only held an image or a template without text: ``Divehi ()``. Not
# a call in code: ``int main ()`` at the end of a line, ``Yazdir ();``, ``Yazdir () const``.
_EMPTY_PARENS = re.compile(r"(?:^|[ \t])\([ \t]*[,;:]?[ \t]*\)(?=[ \t]+(?!const\b|\{)|[,.:])")
# Maintenance banners that the search text keeps (the others are left out of it).
_BANNER = re.compile(
    r"(?:Bu sayfa Vikikitap'a taşınmaya adaydır\..*?Vikikitap'a da taşınamazlar\."
    r"(?: Bkz\. Vikipedi:Silinmeye aday sayfalar/\S[^\n]*)?"
    r"|Bu sayfada devam eden bir çalışma vardır\..*?şablon sayfadan kaldırılacaktır\."
    r")[ \t]*"
)
# An HTML list left in the text (``<ol start="17">`` and ``<li>`` items on one line).
_HTML_LIST = re.compile(r"</?(?:ol|ul)\b[^<>]*>|</li>", re.IGNORECASE)
_HTML_ITEM = re.compile(r"<li\b[^<>]*>", re.IGNORECASE)
# Cell attributes between table pipes, of a table that did not parse:
# ``|valign="top"| |width="45%"|`` or ``Tür! style="background:#efefef;" \| S.A``.
_ATTRIBUTE_RUN = re.compile(
    r"(?<=[|!])[ \t]*(?:(?:colspan|rowspan|style|class|align|valign|bgcolor|width|scope)"
    r"[ \t]*=[ \t]*(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s|\"']+)[ \t]*)+\\?\|",
    re.IGNORECASE,
)
_PIPES_LINE = re.compile(r"[ \t]*\|[ \t|]*")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
# Bold and italic quotes that the search text shows because the wikitext had them
# wrong: two or three apostrophes.
_QUOTES_IN_WORD = re.compile(r"(?<=\w)'{2,3}(?=\w)")
_QUOTED = re.compile(r"'{2,3}([^'\n]{1,300}?)'{2,3}")
_QUOTES = re.compile(r"(?<=\S)'{2,3}|'{2,3}(?=\S)")  # not "tek tırnak '' ile", about quotes
_EMPTY_PARENS_LINE = re.compile(r"[ \t]*\([ \t]*\)[ \t]*")
# A line of code: an empty ``()`` there is a call, not a leftover.
_CODE_LINE = re.compile(r"[{}]|::|<<|->|;\s*$")
# Link markup that the search text kept because the wikitext had it wrong: ``[[a|[b]]``,
# ``[a|b]]``, ``[[a|b]``, ``[[a]]``. The shown text stays.
_LINK_LEFTOVER = re.compile(
    r"\[\[?(?P<target>[^\[\]|\n]+)(?:\|\[?(?P<shown>[^\[\]|\n]+))?\]\]\]?"
    r"|\[\[(?P<target2>[^\[\]|\n]+)\|(?P<shown2>[^\[\]|\n]+)\](?!\])"
)
_RAW_TABLE_MARKUP = re.compile(r"\{\||\|\}|\|-(?![-\d])")  # not ``|-6|``, an absolute value
# Leftover template markup (``_drop_templates``).
_UNSET_PARAMETER = re.compile(r"\{\{\{[^{}\n]*\}\}\}")
_INLINE_MATH = re.compile(r"(\$[^$\n]+\$)")
_TEMPLATE_BRACES = re.compile(r"\{\{|\}\}")
_TEMPLATE_PIPE = re.compile(r"\\?\|")
_TEMPLATE_HEAD = re.compile(r"[^{}|\n]*(?:\\?\|)?")
_NAMED_PARAMETER = re.compile(r"\|\s*[^\s|={}][^|={}\n]*=")
_INFOBOX_PARAMETER = re.compile(r"(?:^|\s)\|\s*\w+\s*=(?=\s)")
_INFOBOX_PARAMETERS = 2  # such parameters in a line not found in A that make it a box
# Link brackets left alone after ``_LINK_LEFTOVER``: ``Mitkin (Миткин]]/[[Митькин)``.
_STRAY_LINK = re.compile(r"\[\[|\]\]")
# A line of code that starts with "#" (a C preprocessor directive, a shebang), which
# MediaWiki shows as a numbered list item when the page did not mark it as code.
_DIRECTIVE = re.compile(r"(?:include|define|undef|ifn?def|endif|pragma)\b|!/")
_BRACKETS = re.compile(r"\[{1,2}|\]{1,2}")
_PARSOID_TAG = re.compile(r'<(\w+) id="mw[^"]*"[^>]*>(.*?)</\1>', re.DOTALL)
_MATH_TEX = re.compile(r"\{\\(?:display|text)style\b ?")
_TEX_COMMAND = re.compile(r"\\([A-Za-z]+)")
_ALNUM = re.compile(r"[^\W_]")
_NON_SPACE = re.compile(r"\S+")
_LETTER = re.compile(r"[^\W\d_]")
_STOP_WORDS = frozenset(
    {"ve", "ile", "veya", "ya", "da", "de", "ki", "bir", "bu", "şu", "o", "için", "olarak"}
    | {"ise", "gibi", "and", "or", "the", "of", "a", "an", "is"}
)
_GREEK = {
    "alpha": "\N{GREEK SMALL LETTER ALPHA}",
    "beta": "\N{GREEK SMALL LETTER BETA}",
    "gamma": "\N{GREEK SMALL LETTER GAMMA}",
    "delta": "\N{GREEK SMALL LETTER DELTA}",
    "epsilon": "\N{GREEK LUNATE EPSILON SYMBOL}",
    "varepsilon": "\N{GREEK SMALL LETTER EPSILON}",
    "zeta": "\N{GREEK SMALL LETTER ZETA}",
    "eta": "\N{GREEK SMALL LETTER ETA}",
    "theta": "\N{GREEK SMALL LETTER THETA}",
    "vartheta": "\N{GREEK THETA SYMBOL}",
    "iota": "\N{GREEK SMALL LETTER IOTA}",
    "kappa": "\N{GREEK SMALL LETTER KAPPA}",
    "lambda": "\N{GREEK SMALL LETTER LAMDA}",
    "mu": "\N{GREEK SMALL LETTER MU}",
    "nu": "\N{GREEK SMALL LETTER NU}",
    "xi": "\N{GREEK SMALL LETTER XI}",
    "pi": "\N{GREEK SMALL LETTER PI}",
    "varpi": "\N{GREEK PI SYMBOL}",
    "rho": "\N{GREEK SMALL LETTER RHO}",
    "varrho": "\N{GREEK RHO SYMBOL}",
    "sigma": "\N{GREEK SMALL LETTER SIGMA}",
    "varsigma": "\N{GREEK SMALL LETTER FINAL SIGMA}",
    "tau": "\N{GREEK SMALL LETTER TAU}",
    "upsilon": "\N{GREEK SMALL LETTER UPSILON}",
    "phi": "\N{GREEK PHI SYMBOL}",
    "varphi": "\N{GREEK SMALL LETTER PHI}",
    "chi": "\N{GREEK SMALL LETTER CHI}",
    "psi": "\N{GREEK SMALL LETTER PSI}",
    "omega": "\N{GREEK SMALL LETTER OMEGA}",
    "Gamma": "\N{GREEK CAPITAL LETTER GAMMA}",
    "Delta": "\N{GREEK CAPITAL LETTER DELTA}",
    "Theta": "\N{GREEK CAPITAL LETTER THETA}",
    "Lambda": "\N{GREEK CAPITAL LETTER LAMDA}",
    "Xi": "\N{GREEK CAPITAL LETTER XI}",
    "Pi": "\N{GREEK CAPITAL LETTER PI}",
    "Sigma": "\N{GREEK CAPITAL LETTER SIGMA}",
    "Upsilon": "\N{GREEK CAPITAL LETTER UPSILON}",
    "Phi": "\N{GREEK CAPITAL LETTER PHI}",
    "Psi": "\N{GREEK CAPITAL LETTER PSI}",
    "Omega": "\N{GREEK CAPITAL LETTER OMEGA}",
}
"""TeX commands for Greek letters and the letters in the MathML rendering."""


@dataclass(frozen=True, slots=True)
class OutputLine:
    text: str
    marker: str = ""
    """List markup of the wikitext line (``*``, ``#*``, ...); empty for paragraph text."""
    origin: Literal["a", "b"] = "a"
    """``a``: text located in the search text; ``b``: the wikitext's own rendering."""
    start: int = 0
    """The item's own number, for an HTML list that starts past 1; else 0."""


@dataclass(frozen=True, slots=True)
class Block:
    kind: Literal["heading", "text", "a_only", "table", "code", "formula"]
    lines: tuple[OutputLine, ...]
    level: int = 0
    """Heading level (number of ``=`` signs); 0 for other blocks."""


@dataclass(frozen=True, slots=True)
class ExtractionStats:
    lines: int
    """Wikitext lines with words."""
    lines_located: int
    fallback_lines: int
    """Lines kept with their wikitext rendering because they were not found in A."""
    fallback_chars: int
    a_only_chars: int
    """A text kept as blocks of its own."""
    gaps_attached: int
    gaps_dropped: int
    """Small A gaps dropped for lack of evidence."""
    gap_chars_dropped: int
    cut_chars: int
    """A text cut: with left-out sections, galleries and code blocks not located, and
    after the last located line."""
    tables: int = 0
    table_chars: int = 0
    code_blocks: int = 0
    code_located: int = 0
    """Code blocks whose flattened code was located in A."""
    code_chars: int = 0


@dataclass(frozen=True, slots=True)
class Extraction:
    blocks: tuple[Block, ...]
    dropped_sections: tuple[str, ...]
    """Titles of the sections left out."""
    stats: ExtractionStats


def extract_article(
    text: str, source_text: str, options: WikitextOptions = DEFAULT_OPTIONS
) -> Extraction:
    """Extract an article from a CirrusSearch record's ``text`` and ``source_text``."""
    structure = page_structure(source_text, options)
    return align(_without_missing_templates(text, source_text), structure)


def _without_missing_templates(text: str, source_text: str) -> str:
    """The search text without the links that MediaWiki shows for templates that do
    not exist on the wiki (``Şablon:Mftk-futbolcu no caps``), named in the wikitext."""
    if "Şablon:" not in text and "Template:" not in text:
        return text
    names = {_SPACES.sub(" ", name).strip() for name in _TEMPLATE_NAME.findall(source_text)}
    # The first letter of a page name is not case-sensitive in MediaWiki.
    for name in sorted(names, key=len, reverse=True):
        if not name:
            continue
        pattern = rf"(?:Şablon|Template):(?i:{re.escape(name[0])}){re.escape(name[1:])}(?!\w)"
        text = re.sub(pattern, " ", text)
    return text


def to_markdown(blocks: Sequence[Block]) -> str:
    """Render blocks as Markdown: ``##`` headings, ``-`` and ``1.`` list items, tables.

    Blocks are separated by blank lines. The article title is not added here (it
    is prefixed on export).
    """
    parts: list[tuple[int, str]] = []  # (heading level, or 0 for content; Markdown)
    for block in blocks:
        if block.kind in ("code", "formula"):
            parts.append((0, block.lines[0].text))
        elif block.kind == "heading":
            title = strip_leftover_markup(latex_math(block.lines[0].text))
            if title:
                level = max(block.level, 2)
                parts.append((level, f"{'#' * level} {title}"))
        elif block.kind == "table":
            parts.append((0, strip_leftover_markup(block.lines[0].text, table=True)))
        else:
            text = strip_leftover_markup(latex_math("\n".join(_render_lines(block.lines))))
            if not _is_flattened_table(text):
                parts.append((0, text))
    kept = [(level, text) for level, text in parts if text]
    # A section whose content was all leftover markup is left without its heading.
    return "\n\n".join(
        text
        for index, (level, text) in enumerate(kept)
        if not level or _has_content(kept[index + 1 :], level)
    )


def _has_content(following: Sequence[tuple[int, str]], level: int) -> bool:
    """Whether content comes before the next heading of the same or a higher level."""
    for other_level, _ in following:
        if not other_level:
            return True
        if other_level <= level:
            return False
    return False


def _is_flattened_table(text: str) -> bool:
    """A paragraph that is a table's markup run together (``{| class=... !Ad!Yıl |-``).

    Such a table could not be parsed from the wikitext (often a layout table around
    other tables) and reached the text with its markup on one line; it cannot be read
    as a table or as prose. Markdown tables are table blocks and never come here.
    """
    if not text.startswith(("{|", "|")):
        return False
    return _RAW_TABLE_MARKUP.search(_INLINE_MATH.sub("", text)) is not None


_LANGUAGE_CODES = (
    "en|de|fr|ru|es|it|ja|zh|ar|fa|pt|nl|pl|sv|uk|cs|hu|el|he|ko|ro|bg|sr|hr|fi|da|no|"
    "nb|az|ka|hy|ca|la|id|vi|th|eu|et|lv|lt|sk|sl|ms|ur|hi|bn|ta|kk|uz|ky|tk|tt|ba|ku|"
    "ckb|arz|sq|mk|bs|be|eo|is|ga|cy|gl|af|sw|tl|ps|ug|mn|ceb"
)
_LANGUAGE_TAG = re.compile(
    rf"(?<=[A-Za-z\u00c0-\u024f0-9)\"'\u2019]) \[(?:{_LANGUAGE_CODES}|Wikidata|d)\](?!\()"
)
"""``Junge Adler [de]``: an interlanguage link template shows the language of the
article that the Turkish one does not have yet. It follows a Latin-script word, so
"Д д [d]" or a table cell "| [d] |" (sounds in IPA) is kept."""


def strip_leftover_markup(text: str, *, table: bool = False) -> str:
    """Remove behaviour switches and leftover tags; drop lines that only held them.

    Template and link markup that the search text shows because the wikitext had it
    wrong is removed too (``_drop_templates``). In a table, an unclosed template does
    not take the rest of the table with it.
    """
    previous = None
    while previous != text:  # nested Parsoid tags
        previous, text = text, _PARSOID_TAG.sub(r"\2", text)
    text = _drop_templates(text, cut_unclosed=not table)
    lines = []
    for line in text.split("\n"):
        if (
            _EDIT_URL.search(line)
            or _TABLE_MARKUP_LINE.fullmatch(line)
            or _CELL_ATTRIBUTES_LINE.fullmatch(line)
            or _NAV_LINE.fullmatch(line)
            or _TAG_LINE.fullmatch(line)
            or _EMPTY_PARENS_LINE.fullmatch(line)
        ):
            continue  # a navigation box or line, table markup, or "()" left of a file link
        cleaned = _strip_links(line)
        cleaned = _STRIPPED_MARKUP.sub(_one_space, cleaned)
        if not _CODE_LINE.search(cleaned):
            cleaned = _LANGUAGE_TAG.sub("", _EMPTY_PARENS.sub("", cleaned))
            cleaned = _BANNER.sub("", _fix_quotes(cleaned))
            cleaned = _ATTRIBUTE_RUN.sub("", cleaned)
            if _PIPES_LINE.fullmatch(cleaned):
                continue  # only the pipes of attribute cells were left
            # A table row keeps its cells; a list made from a layout table does not.
            if _HTML_ITEM.search(cleaned):
                if not (table and cleaned.startswith("|")):
                    lines.extend(_html_items(cleaned))
                    continue
                cleaned = _cell_items(cleaned)
            cleaned = _HTML_LIST.sub("", cleaned)
        cleaned = cleaned.rstrip()
        if cleaned.strip() or not line.strip():
            lines.append(cleaned)
    return "\n".join(lines).strip("\n")


def _fix_quotes(line: str) -> str:
    """Bold and italic quotes left in the text, outside ``$...$`` math: within a word
    (``Babil''e``) they stand for an apostrophe, around words for quotation marks,
    and alone next to a word (``Luchs''``) they are dropped; alone between spaces they are
    text about quote characters and stay."""
    if "''" not in line:
        return line
    parts = _INLINE_MATH.split(line)
    for index in range(0, len(parts), 2):  # odd indexes are math
        part = _QUOTES_IN_WORD.sub("'", parts[index])
        part = _QUOTED.sub(lambda match: f'"{match.group(1).strip()}"', part)
        parts[index] = _QUOTES.sub("", part)
    return "".join(parts)


def _html_items(line: str) -> list[str]:
    """A line with an HTML list (``<ol start="17"> <li>A <li>B``) as Markdown items."""
    first, *items = _HTML_ITEM.split(line)
    lines = [_HTML_LIST.sub("", first).rstrip()] if _HTML_LIST.sub("", first).strip() else []
    for item in items:
        text = _HTML_LIST.sub("", item).strip()
        if text:
            lines.append(f"- {text}")
    return lines


def _cell_items(row: str) -> str:
    """A table row whose cells hold HTML list items: ``| <li>GSM <li>GPRS |`` becomes
    ``| GSM; GPRS |``, so the row keeps its cells."""
    cells = _CELL_SPLIT.split(row)
    for index in range(1, len(cells) - 1):
        first, *items = _HTML_ITEM.split(cells[index])
        texts = [_HTML_LIST.sub("", part).strip().rstrip(",;").rstrip() for part in (first, *items)]
        head, rest = texts[0], "; ".join(text for text in texts[1:] if text)
        cells[index] = f" {' '.join(text for text in (head, rest) if text)} "
    return "|".join(cells)


def _strip_links(line: str) -> str:
    """Remove link markup from the line's text outside ``$...$`` math (TeX brackets
    such as ``\\left[[`` stay), unless the text is a list of lists."""
    parts = _INLINE_MATH.split(line)
    text = "".join(parts[::2])
    if _is_nested_list(text):
        return line
    for index in range(0, len(parts), 2):  # odd indexes are math
        parts[index] = _STRAY_LINK.sub("", _LINK_LEFTOVER.sub(_link_text, parts[index]))
    return "".join(parts)


def _is_nested_list(line: str) -> bool:
    """Whether the line's link-like brackets are a list of lists (``[[1, 2], [3]]``):
    text then, not a broken link.

    Each bracket group with ``[[`` or ``]]`` must nest properly, hold inner lists
    (single brackets) and have only separators between them; ``[[H2O]] [en]`` and
    ``[[a], b [c]]`` are broken links.
    """
    depth = 0
    group: list[re.Match[str]] = []
    groups: list[list[re.Match[str]]] = []
    for match in _BRACKETS.finditer(line):
        run = match.group()
        depth += len(run) if run[0] == "[" else -len(run)
        if depth < 0:
            return False
        group.append(match)
        if depth == 0:
            groups.append(group)
            group = []
    if depth or group:
        return False
    linked = [g for g in groups if any(len(m.group()) == 2 for m in g)]
    return bool(linked) and all(_is_list_group(line, g) for g in linked)


def _is_list_group(line: str, group: list[re.Match[str]]) -> bool:
    """A group holds sibling lists: a single ``]`` then a single ``[`` somewhere, and
    only separators between each closing and opening bracket (``[[[Arapça]]: ...]``
    and ``[[[ipa]] [en:Help]]`` are links in brackets)."""
    pairs = [
        (closing, opening)
        for closing, opening in itertools.pairwise(group)
        if closing.group()[0] == "]" and opening.group()[0] == "["
    ]
    return any(
        closing.group() == "]" and opening.group() == "[" for closing, opening in pairs
    ) and all(
        not line[closing.end() : opening.start()].strip(" \t,;") for closing, opening in pairs
    )


def _drop_templates(text: str, *, cut_unclosed: bool) -> str:
    """Remove template markup left in the text, outside ``$...$`` math.

    - An unset parameter (``{{{3}}}``) is removed.
    - A closed template with named parameters (an infobox shown as text) or without
      parameters (``{{DISPLAYTITLE:...}}``, ``{{IMDb'de film}}``) is removed; one with
      only unnamed parameters (``{{küçük|metin}}``) is replaced by their text.
    - An unclosed template with named parameters is removed with the rest of the block
      when ``cut_unclosed`` is set (only an infobox follows it there); otherwise, and
      for an unclosed template without them, only its ``{{name|`` is removed.
    - A ``}}`` left alone is removed.
    """
    if "{{" not in text and "}}" not in text:
        return text
    parts = _INLINE_MATH.split(_UNSET_PARAMETER.sub("", text))
    for index in range(0, len(parts), 2):  # odd indexes are math
        parts[index] = _drop_template_markup(parts[index], cut_unclosed=cut_unclosed)
    return "".join(parts)


def _drop_template_markup(text: str, *, cut_unclosed: bool) -> str:
    kept: list[str] = []
    position = 0
    while (start := text.find("{{", position)) != -1:
        kept.append(text[position:start])
        end = _template_end(text, start)
        body = text[start + 2 : end - 2 if end != -1 else len(text)]
        if end == -1:
            if cut_unclosed and _NAMED_PARAMETER.search(body):
                position = len(text)
                break
            position = start + 2 + _TEMPLATE_HEAD.match(body).end()  # type: ignore[union-attr]
            continue
        params = _TEMPLATE_PIPE.split(body)[1:]
        if params and not _NAMED_PARAMETER.search(body):
            kept.append(" ".join(param.strip() for param in params))
        elif text[end : end + 1] == " " and (start == 0 or text[start - 1] in " \n"):
            end += 1  # one space, not two, where the template stood
        position = end
    kept.append(text[position:])
    return "".join(kept).replace("}}", "")


def _template_end(text: str, start: int) -> int:
    """The index after the ``}}`` that closes the template at ``start``, or -1."""
    depth = 0
    for match in _TEMPLATE_BRACES.finditer(text, start):
        depth += 1 if match.group() == "{{" else -1
        if depth == 0:
            return match.end()
    return -1


def _link_text(match: re.Match[str]) -> str:
    for group in ("shown", "shown2", "target", "target2"):
        if match.group(group):
            return match.group(group)
    return ""


def latex_math(text: str) -> str:
    """Keep one form of each formula of the search text: its TeX, as ``$...$``.

    The search text has a formula twice: the text of its MathML rendering, as
    space-separated symbols (``ψ ( z ) = Γ ' ( z ) Γ ( z )``), followed by its TeX
    in braces (``{\\displaystyle \\psi (z)={\\frac {\\Gamma '(z)}{\\Gamma (z)}}}``). The
    TeX is kept; the rendered symbols before it are removed as far as they can be
    told from the words around them (``_rendered_start``).
    """
    if "style" not in text:
        return text
    parts: list[str] = []
    position = 0
    for match in _MATH_TEX.finditer(text):
        if match.start() < position:
            continue
        end = _balanced_end(text, match.start())
        if end is None:
            continue
        tex = _unwrap_style(text[match.end() : end - 1].strip())
        start = _rendered_start(text, position, match.start(), tex)
        parts.append(text[position:start])
        parts.append(f"${tex}$" if tex else "")
        position = end
    parts.append(text[position:])
    return "".join(parts)


def _unwrap_style(tex: str) -> str:
    """The TeX without the ``{\\displaystyle ...}`` groups that wrap all of it."""
    while (match := _MATH_TEX.match(tex)) and _balanced_end(tex, 0) == len(tex):
        tex = tex[match.end() : -1].strip()
    return tex


def _balanced_end(text: str, start: int) -> int | None:
    """End of the brace group opening at ``start``, on the same line; None if unbalanced."""
    depth = 0
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        elif char == "\n":
            return None
    return None


def _rendered_start(text: str, floor: int, end: int, tex: str) -> int:
    """Start of the rendered symbols of a formula that end at ``end``.

    Going back word by word, a word is a rendered symbol if it has no letters, or
    if its letters are in the TeX (as written, or as the Greek letters of its
    commands) and it is short or written in the TeX as it is. A common Turkish or
    English word that the TeX does not have stops it.
    """
    greek = {_GREEK[name] for name in _TEX_COMMAND.findall(tex) if name in _GREEK}
    plain = _TEX_COMMAND.sub(lambda match: f" {match.group(1)} ", tex)
    plain_words = set(plain.split())
    start = end
    for match in reversed(list(_NON_SPACE.finditer(text, floor, end))):
        if text[match.end() : start].strip():
            break
        word = match.group()
        letters = _LETTER.findall(word)
        if letters:
            if word.lower() in _STOP_WORDS and word not in plain_words:
                break
            if not all(letter in greek or letter in plain for letter in letters):
                break
            if len(word) > 3 and word not in plain and not all(c in greek for c in letters):
                break
        start = match.start()
    return start


def _one_space(match: re.Match[str]) -> str:
    """Keep one of the spaces around removed markup, so words stay apart, but none at a line's
    start or end."""
    if match.start() == 0 or match.end() == len(match.string):
        return ""
    return " " if match.group(1) or match.group(2) else ""


@dataclass(frozen=True, slots=True)
class _Span:
    start: int
    end: int
    """Word indices in A, inclusive."""
    start_evidence: bool
    """The line starts with template output or words not found in A."""
    end_evidence: bool


class _Words:
    """The words of A, with their positions."""

    def __init__(self, text: str) -> None:
        self.starts: list[int] = []
        self.ends: list[int] = []
        self.words: list[str] = []
        self.positions: dict[str, list[int]] = {}
        for index, match in enumerate(_WORD.finditer(text)):
            self.starts.append(match.start())
            self.ends.append(match.end())
            self.words.append(match.group())
            self.positions.setdefault(match.group(), []).append(index)

    def _matches(self, position: int, anchor: Sequence[str]) -> bool:
        return position + len(anchor) <= len(self.words) and all(
            self.words[position + offset] == anchor[offset] for offset in range(1, len(anchor))
        )

    def find(self, anchor: Sequence[str], low: int, high: int) -> int | None:
        """First position in ``[low, high]`` where ``anchor`` starts."""
        candidates = self.positions.get(anchor[0], [])
        for position in candidates[bisect_left(candidates, low) :]:
            if position > high:
                return None
            if self._matches(position, anchor):
                return position
        return None

    def find_unique(self, anchor: Sequence[str], low: int) -> int | None:
        """The position at or after ``low`` where ``anchor`` starts, if there is exactly one."""
        found: int | None = None
        candidates = self.positions.get(anchor[0], [])
        for position in candidates[bisect_left(candidates, low) :]:
            if self._matches(position, anchor):
                if found is not None:
                    return None
                found = position
        return found


def _segments(tokens: Sequence[str]) -> list[list[str]]:
    """Split a line's tokens at template marks."""
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token == TEMPLATE_MARK:
            segments.append([])
        else:
            segments[-1].append(token)
    return segments


def _find_start(words: _Words, segments: list[list[str]], cursor: int) -> tuple[int, bool] | None:
    skipped = False
    for number, segment in enumerate(segments):
        if not segment:
            continue
        for offset in range(min(_TRIES, len(segment))):
            anchor = segment[offset : offset + _ANCHOR]
            window = _WINDOW if len(anchor) >= 3 else _SHORT_ANCHOR_WINDOW
            position = words.find(anchor, cursor, cursor + window)
            if position is not None:
                return position, skipped or number > 0 or offset > 0
        skipped = True
    # Template output (e.g. a long generated list) can push the line past the window.
    for number, segment in enumerate(segments):
        if len(segment) >= _ANCHOR:
            position = words.find_unique(segment[:_ANCHOR], cursor)
            if position is not None:
                return position, number > 0
    return None


def _find_end(
    words: _Words, segments: list[list[str]], low: int, high: int
) -> tuple[int, bool] | None:
    skipped = False
    last = len(segments) - 1
    for number in range(last, -1, -1):
        segment = segments[number]
        if not segment:
            continue
        for offset in range(min(_TRIES, len(segment))):
            anchor = segment[max(0, len(segment) - offset - _ANCHOR) : len(segment) - offset]
            position = words.find(anchor, low, high)
            if position is not None:
                return position + len(anchor) - 1, skipped or number < last or offset > 0
        skipped = True
    return None


def _locate(words: _Words, tokens: Sequence[str], cursor: int) -> _Span | None:
    segments = _segments(tokens)
    line_words = sum(len(segment) for segment in segments)
    start = _find_start(words, segments, cursor)
    if start is None:
        return None
    position, start_evidence = start
    # A's span is rarely shorter than the line (A only adds template output), so an end
    # that would make it much shorter is an earlier repeat of the line's last words.
    low = position + max(0, int(line_words * 0.6) - 4)
    high = position + 2 * line_words + 80 + 60 * (len(segments) - 1)
    end = _find_end(words, segments, low, high)
    if end is None or end[0] < position:
        return None
    return _Span(position, end[0], start_evidence, end[1])


def _normalize(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def _all_words_in(words: Sequence[str], text: str) -> bool:
    """Whether ``text`` has each of ``words`` (as often as it occurs in ``words``)."""
    return not Counter(words) - Counter(_WORD.findall(text))


def _is_cut(element: object) -> bool:
    """Search text spanning this element is cut: left out on purpose, or kept from wikitext."""
    if isinstance(element, Code):
        return True
    return isinstance(element, Boundary) and element.kind in ("section", "gallery", "cut")


@dataclass
class _Counts:
    gaps_attached: int = 0
    gaps_dropped: int = 0
    gap_chars_dropped: int = 0
    a_only_chars: int = 0
    cut_chars: int = 0
    fallback_lines: int = 0
    fallback_chars: int = 0
    inserted: dict[int, list[str]] = field(default_factory=dict)
    """A-only text to insert before an element."""
    kept_gaps: dict[int, str] = field(default_factory=dict)
    """A-only text kept for the gap that ends at a located line (key)."""
    hidden_formulas: set[int] = field(default_factory=set)
    """Formula lines left out: A text around them was kept, with their rendering."""
    tight_ends: set[int] = field(default_factory=set)
    """Lines that took a lone ``.``, ``)`` or ``]`` after a space: the space is dropped."""


def align(a_text: str, page: PageStructure) -> Extraction:
    """Locate the page's lines in ``a_text`` and build the article's blocks."""
    words = _Words(a_text)
    elements = page.elements
    lines = sum(isinstance(element, Line) for element in elements)
    skipped: set[int] = set()
    located = _locate_all(words, elements, skipped)
    for _ in range(_LOCATE_ROUNDS):
        scattered, sparse = _stray_items(elements, located)
        scattered -= skipped
        sparse -= skipped | scattered
        if sparse:
            # A list mostly not found is taken from the wikitext only if more of the
            # page is found in A without its few found items.
            trial = _locate_all(words, elements, skipped | scattered | sparse)
            if _located_words(trial, elements) <= _located_words(located, elements):
                sparse = set()
        if not scattered and not sparse:
            break
        skipped |= scattered | sparse
        located = _locate_all(words, elements, skipped)

    order = sorted(located)
    spans = {index: _char_span(a_text, words, located[index]) for index in order}
    floor = 0
    for index in order:
        element = elements[index]
        if isinstance(element, Code):
            spans[index] = _code_chars(a_text, words, located[index], spans[index], element)
        elif isinstance(element, Line):
            spans[index][0] = _lead_symbols(a_text, words, located[index], element, floor)
            spans[index][0] = min(spans[index][0], spans[index][1])
        floor = max(floor, spans[index][1])
    counts = _Counts()
    previous = -1
    for current in order:
        start = spans[previous][1] if previous >= 0 else 0
        end = spans[current][0]
        if end > start and previous >= 0:
            taken = _closing_brackets(
                a_text[start:end], a_text, spans[previous], elements[previous]
            )
            if taken and _is_lone_mark(a_text[start : start + taken]):
                counts.tight_ends.add(previous)
            spans[previous][1] += taken
            start = spans[previous][1]
        if end > start:
            _handle_gap(a_text[start:end], previous, current, elements, located, spans, counts)
        previous = current
    if order:
        last = order[-1]
        tail = a_text[spans[last][1] :]
        taken = _closing_brackets(_WORD.split(tail, 1)[0], a_text, spans[last], elements[last])
        if taken and _is_lone_mark(tail[:taken]):
            counts.tight_ends.add(last)
        spans[last][1] += taken
    tail_start = spans[order[-1]][1] if order else 0
    counts.cut_chars += len(a_text[tail_start:].strip())

    blocks = _build_blocks(a_text, words, elements, order, located, spans, counts)
    code_located = sum(isinstance(elements[index], Code) for index in order)
    stats = ExtractionStats(
        lines=lines,
        lines_located=len(order) - code_located,
        fallback_lines=counts.fallback_lines,
        fallback_chars=counts.fallback_chars,
        a_only_chars=counts.a_only_chars,
        gaps_attached=counts.gaps_attached,
        gaps_dropped=counts.gaps_dropped,
        gap_chars_dropped=counts.gap_chars_dropped,
        cut_chars=counts.cut_chars,
        tables=sum(isinstance(element, Table) for element in elements),
        table_chars=sum(
            len(element.markdown) for element in elements if isinstance(element, Table)
        ),
        code_blocks=sum(isinstance(element, Code) for element in elements),
        code_located=code_located,
        code_chars=sum(len(element.markdown) for element in elements if isinstance(element, Code)),
    )
    return Extraction(tuple(_drop_empty_headings(blocks)), page.dropped_sections, stats)


def _locate_all(words: _Words, elements: Sequence[object], skipped: set[int]) -> dict[int, _Span]:
    """Locate the lines and code blocks in A, in order, leaving out ``skipped``."""
    located: dict[int, _Span] = {}
    cursor = 0
    for index, element in enumerate(elements):
        if index in skipped:
            continue
        if not isinstance(element, Line) and (not isinstance(element, Code) or not element.tokens):
            continue
        span = _locate(words, element.tokens, cursor)
        if span is not None:
            located[index] = span
            cursor = span.end + 1
    return located


def _located_words(located: dict[int, _Span], elements: Sequence[object]) -> int:
    return sum(
        _words_in(element) for index in located if isinstance(element := elements[index], Line)
    )


def _stray_items(
    elements: Sequence[object], located: dict[int, _Span]
) -> tuple[set[int], set[int]]:
    """The short list items of lists whose found items are scattered over A, and of
    lists that are mostly not found in A.

    A list that the search text leaves out (one laid out in columns, for instance)
    has items of a word or two, such as team names, that turn up later in A in other
    text; taking them as found there would skip the lines before them. Such a list
    is taken from the wikitext.
    """
    scattered: set[int] = set()
    sparse: set[int] = set()
    run: list[int] = []

    def close() -> None:
        found = [index for index in run if index in located]
        if found and len(run) >= _STRAY_RUN:
            if _scattered(found, located, elements):
                scattered.update(run)
            elif len(found) < len(run) / 2:
                sparse.update(run)
        run.clear()

    for index, element in enumerate(elements):
        if isinstance(element, Boundary) and element.kind == "box":
            continue
        if isinstance(element, Line) and element.marker and _short(element):
            run.append(index)
        else:
            close()
    close()
    return scattered, sparse


def _scattered(found: list[int], located: dict[int, _Span], elements: Sequence[object]) -> bool:
    """Whether at least half of the found items are far from the one before them in A:
    more words apart than the items between them have."""
    pairs = list(itertools.pairwise(found))
    far = 0
    for first, second in pairs:
        between = sum(
            _words_in(element)
            for element in elements[first + 1 : second]
            if isinstance(element, Line)
        )
        if located[second].start - located[first].end - 1 > between + _ITEM_SLACK:
            far += 1
    return len(pairs) >= 2 and 2 * far >= len(pairs)


def _words_in(line: Line) -> int:
    return sum(token != TEMPLATE_MARK for token in line.tokens)


def _short(line: Line) -> bool:
    return _words_in(line) <= _SHORT_ITEM


def _split_pieces(
    a_text: str, words: _Words, span: _Span, chars: list[int], pieces: Sequence[Piece]
) -> str:
    """The A text of a located paragraph, cut into the lines of its pieces.

    Each piece after the first starts where its first words are found, after the
    previous piece; a piece whose words are not found stays on the previous line.
    """
    start, end = chars
    cuts = [(start, pieces[0].indent)]
    previous, previous_words = span.start, _word_count(pieces[0])
    for piece in pieces[1:]:
        anchor = next((segment[:_ANCHOR] for segment in _segments(piece.tokens) if segment), [])
        low = previous + max(1, int(previous_words * 0.6))
        position = words.find(anchor, low, span.end) if anchor else None
        if position is None:
            previous_words += _word_count(piece)
            continue
        offset = words.starts[position]
        while offset > cuts[-1][0] and not a_text[offset - 1].isspace():
            offset -= 1  # punctuation before the first word, such as "//" or "("
        offset = _piece_lead(a_text, offset, words.starts[position], piece, cuts[-1][0])
        cuts.append((offset, piece.indent))
        previous, previous_words = position, _word_count(piece)
    lines = []
    for (offset, indent), (next_offset, _) in zip(cuts, [*cuts[1:], (end, 0)], strict=True):
        text = _normalize(a_text[offset:next_offset])
        if text:
            lines.append(" " * indent + text)
    return "\n".join(lines)


def _piece_lead(a_text: str, offset: int, word: int, piece: Piece, floor: int) -> int:
    """Where a preformatted line starts in A: before the symbols that the line has
    before its first word and A has before it after a space, such as the ``*`` of
    " * Fiil kökü", which would otherwise end the line before it; not before
    ``floor``. Symbols already between ``offset`` and the first ``word`` ("--" of
    "--Ozellik") are not looked for again."""
    first = _WORD.search(piece.text)
    lead = [char for char in piece.text[: first.start() if first else 0] if not char.isspace()]
    covered = "".join(a_text[offset:word].split())
    if covered and "".join(lead).endswith(covered):
        lead = lead[: len(lead) - len(covered)]
    if not lead:
        return offset
    start = _back_over_lead(a_text, offset, lead)
    if start <= floor or "".join(a_text[start:offset].split()) != "".join(lead):
        return offset
    return start


def _code_chars(a_text: str, words: _Words, span: _Span, chars: list[int], code: Code) -> list[int]:
    """Widen a located code block's span over the symbols before its first word and
    after its last one (``{``, ``});``), so that they are not taken for text."""
    body = code.markdown.split("\n", 1)[1].rsplit("\n", 1)[0]
    pieces = _WORD.split(body)
    lead = sum(not char.isspace() for char in pieces[0])
    trail = sum(not char.isspace() for char in pieces[-1])
    start = _over_symbols(a_text, words.starts[span.start], -1, lead)
    end = _over_symbols(a_text, words.ends[span.end], 1, trail)
    return [min(start, chars[0]), max(end, chars[1])]


def _lead_symbols(a_text: str, words: _Words, span: _Span, line: Line, floor: int) -> int:
    """Where a located line starts, widened over the symbols that it has before its
    first word (``\\,`` in a definition list ``; \\, : thin space``), not before
    ``floor``."""
    first = _WORD.search(line.text)
    lead = [char for char in line.text[: first.start() if first else 0] if not char.isspace()]
    start = _back_over_lead(a_text, words.starts[span.start], lead)
    return max(floor, min(start, _char_span(a_text, words, span)[0]))


def _over_symbols(text: str, position: int, step: int, count: int) -> int:
    """Move from ``position`` over spaces and up to ``count`` other non-word characters."""
    while count > 0:
        index = position - 1 if step < 0 else position
        if not 0 <= index < len(text) or _WORD.match(text, index):
            break
        if not text[index].isspace():
            count -= 1
        position += step
    return position


def _back_over_lead(text: str, position: int, lead: list[str]) -> int:
    """Move back from ``position`` over spaces and the ``lead`` characters, last first;
    stop at any other character (``}`` ending a formula before ``(için``)."""
    expected = lead[::-1]
    while expected and position > 0:
        char = text[position - 1]
        if char.isspace():
            position -= 1
        elif char == expected[0]:
            expected.pop(0)
            position -= 1
        else:
            break
    return position


def _word_count(piece: Piece) -> int:
    return sum(token != TEMPLATE_MARK for token in piece.tokens)


def _char_span(text: str, words: _Words, span: _Span) -> list[int]:
    """Character range of a word span, widened to punctuation attached to it."""
    start, end = words.starts[span.start], words.ends[span.end]
    while start > 0 and not text[start - 1].isspace() and not text[start - 1].isalnum():
        start -= 1
    while end < len(text) and not text[end].isspace() and not text[end].isalnum():
        end += 1
    return [start, end]


_BRACKET_PAIRS = {")": "(", "]": "["}
_LINE_END_MARKS = frozenset(".?!…")
_LONE_MARKS = frozenset(".)]")
_TIGHT_END = re.compile(r"(?<=\S)\s+([.)\]])$")


def _is_lone_mark(taken: str) -> bool:
    """A single full stop or closing bracket after a space (``download.html .``): the
    line keeps the mark without the space. Longer marks keep it (``cd ..``)."""
    return taken[:1].isspace() and taken.strip() in _LONE_MARKS


def _closing_brackets(gap: str, a_text: str, span: Sequence[int], element: object) -> int:
    """How much of a gap without words belongs to the line before it: the closing
    bracket or line-end mark that ends the line after a space (``(Benim adım ...)``,
    ``cd ..``), which the line's words do not reach. Taken only when the line's own
    wikitext ends with the same characters, and a bracket only when it is open in the
    line's A text."""
    core = gap.rstrip()
    stripped = core.strip()
    if not isinstance(element, Line) or not stripped or len(stripped) > 6 or _WORD.search(stripped):
        return 0
    if not _SPACES.sub("", element.text).endswith(_SPACES.sub("", stripped)):
        return 0
    closing = stripped[-1]
    if closing in _BRACKET_PAIRS:
        line = a_text[span[0] : span[1]]
        if line.count(_BRACKET_PAIRS[closing]) <= line.count(closing):
            return 0
    elif closing not in _LINE_END_MARKS:
        return 0
    return len(core)


def _handle_gap(
    gap: str,
    previous: int,
    current: int,
    elements: Sequence[object],
    located: dict[int, _Span],
    spans: dict[int, list[int]],
    counts: _Counts,
) -> None:
    """Handle the A text between the located lines ``previous`` (-1: none) and ``current``."""
    size = len(_WORD.findall(gap))
    if size == 0:
        return
    # A code block keeps its wikitext rendering, so A text attached to it would be lost.
    current_is_line = isinstance(elements[current], Line)
    previous_is_line = previous >= 0 and isinstance(elements[previous], Line)
    between = range(previous + 1, current)
    formulas = {index for index in between if isinstance(elements[index], Formula)}
    if any(_is_cut(elements[index]) for index in between):
        counts.cut_chars += len(gap.strip())
        return
    if formulas and len(formulas) == len(between) and _is_rendering(gap, formulas, elements):
        # The gap is the formulas' rendering: their TeX from the wikitext is kept.
        counts.cut_chars += len(gap.strip())
        return
    if _is_formula_lines_rendering(gap, between, current, elements, located):
        # The rendering of formula lines across a heading, or of the formula that
        # starts the next line: their TeX from the wikitext is kept.
        counts.cut_chars += len(gap.strip())
        return
    # Other A text is there too, which the formulas cannot be told apart from: the
    # gap is handled as without them, and they are left out so as not to be shown twice.
    counts.hidden_formulas |= formulas
    if (
        size <= SMALL_GAP
        and current_is_line
        and (not gap[-1].isspace() or located[current].start_evidence)
    ):
        spans[current][0] -= len(gap)
        counts.gaps_attached += 1
    elif (
        size <= SMALL_GAP
        and previous_is_line
        and (not gap[0].isspace() or located[previous].end_evidence)
    ):
        spans[previous][1] += len(gap)
        counts.gaps_attached += 1
    elif size <= SMALL_GAP:
        counts.gaps_dropped += 1
        counts.gap_chars_dropped += len(gap.strip())
    else:
        target = next((i for i in between if isinstance(elements[i], Line)), None)
        if target is None:
            target = next((i for i in between if not isinstance(elements[i], Line)), current)
        counts.inserted.setdefault(target, []).append(_normalize(gap))
        counts.a_only_chars += len(gap.strip())
        counts.kept_gaps[current] = gap


def _is_rendering(gap: str, formulas: set[int], elements: Sequence[object]) -> bool:
    """Whether the gap can be just the formulas' rendering: not much more letters and
    digits than their TeX has (beside its commands), once its own TeX is taken out.

    A line that is not found in A leaves its text in the gap too; it is not cut then.
    """
    tex = "".join(
        element.markdown
        for index in sorted(formulas)
        if isinstance(element := elements[index], Formula)
    )
    allowed = len(_ALNUM.findall(_TEX_COMMAND.sub("", tex)))
    return len(_ALNUM.findall(_without_tex(gap))) <= 1.5 * allowed + 6


def _is_formula_lines_rendering(
    gap: str,
    between: range,
    current: int,
    elements: Sequence[object],
    located: dict[int, _Span],
) -> bool:
    """Whether the gap is only the rendering of formulas that are kept as TeX: lines of
        formulas alone between (list items too), lines with formulas between that were not
        found in A (their ``formula_text`` is kept), and the formulas that start the next line
        or follow its first word or two (a line whose words were found after them, which
    then takes its ``formula_text``).

        Headings and boxes between are allowed: the search text has no text for them.
    """
    tex: list[str] = []
    for index in between:
        element = elements[index]
        if isinstance(element, Formula):
            tex.append(element.markdown)
        elif isinstance(element, Line) and element.formula_text:
            tex.append(element.formula_text)  # not found in A: taken from the wikitext
        elif not isinstance(element, SectionHeading | Boundary):
            return False
    following = elements[current]
    if (
        isinstance(following, Line)
        and following.formula_text
        and TEMPLATE_MARK in following.tokens[:3]
        and located[current].start_evidence
    ):
        tex.append(following.formula_text)
    if not tex:
        return False
    allowed = len(_ALNUM.findall(_TEX_COMMAND.sub("", "".join(tex))))
    return len(_ALNUM.findall(_without_tex(gap))) <= 1.5 * allowed + 6


def _without_tex(text: str) -> str:
    """The text without the ``{\\displaystyle ...}`` TeX groups of the search text."""
    parts: list[str] = []
    position = 0
    for match in _MATH_TEX.finditer(text):
        if match.start() < position:
            continue
        end = _balanced_end(text, match.start())
        if end is None:
            continue
        parts.append(text[position : match.start()])
        position = end
    parts.append(text[position:])
    return "".join(parts)


def _build_blocks(
    a_text: str,
    words: _Words,
    elements: Sequence[object],
    order: list[int],
    located: dict[int, _Span],
    spans: dict[int, list[int]],
    counts: _Counts,
) -> list[Block]:
    blocks: list[Block] = []
    open_lines: list[OutputLine] = []
    open_block = 0

    def close() -> None:
        nonlocal open_block
        if open_lines:
            blocks.append(Block("text", tuple(open_lines)))
            open_lines.clear()
        open_block = 0

    def add(line: OutputLine, block: int) -> None:
        nonlocal open_block
        if open_block != block:
            close()
            open_block = block
        open_lines.append(line)

    for index, element in enumerate(elements):
        if isinstance(element, Boundary) and element.kind == "box":
            close()
        for extra in counts.inserted.get(index, ()):
            close()
            blocks.append(Block("a_only", (OutputLine(extra),)))
        if isinstance(element, SectionHeading):
            close()
            blocks.append(Block("heading", (OutputLine(element.title),), element.level))
        elif isinstance(element, Table):
            close()
            blocks.append(Block("table", (OutputLine(element.markdown),)))
        elif isinstance(element, Code):
            close()
            blocks.append(Block("code", (OutputLine(element.markdown),)))
        elif isinstance(element, Formula) and index in counts.hidden_formulas:
            close()
        elif isinstance(element, Formula):
            close()
            blocks.append(Block("formula", (OutputLine(element.markdown),)))
        elif isinstance(element, Boundary):
            close()
        elif isinstance(element, Line) and index in spans and element.pieces:
            text = _split_pieces(a_text, words, located[index], spans[index], element.pieces)
            if index in counts.tight_ends:
                text = _TIGHT_END.sub(r"\1", text)
            add(OutputLine(text, element.marker, start=element.start), element.block)
        elif isinstance(element, Line) and index in spans:
            start, end = spans[index]
            text = _normalize(a_text[start:end])
            if index in counts.tight_ends:
                text = _TIGHT_END.sub(r"\1", text)
            if element.formula_text and not _MATH_TEX.search(text):
                text = element.formula_text  # its formulas are only flattened symbols in A
            add(OutputLine(text, element.marker, start=element.start), element.block)
        elif isinstance(element, Line):
            following = bisect_right(order, index)
            kept = counts.kept_gaps.get(order[following]) if following < len(order) else None
            line_words = [token for token in element.tokens if token != TEMPLATE_MARK]
            if kept is not None and _all_words_in(line_words, kept):
                close()  # its words are all in the A-only block kept for this gap
                continue
            pieces = element.pieces
            if len(_INFOBOX_PARAMETER.findall(element.text)) >= _INFOBOX_PARAMETERS:
                # a box's parameters, left as text by a template that does not parse;
                # keep only parts after them that hold none, e.g. the lead sentence
                pieces = tuple(p for p in pieces if not _INFOBOX_PARAMETER.search(p.text))
                if not pieces:
                    close()
                    continue
            text = (
                "\n".join(" " * piece.indent + piece.text for piece in pieces)
                or element.formula_text
                or element.text
            )
            add(OutputLine(text, element.marker, "b", element.start), element.block)
            counts.fallback_lines += 1
            counts.fallback_chars += len(element.text)
    close()
    return blocks


def _drop_empty_headings(blocks: list[Block]) -> list[Block]:
    """Drop headings with no content before the next heading of the same or a higher level."""
    kept: list[Block] = []
    for index, block in enumerate(blocks):
        if block.kind == "heading":
            following = next(
                (
                    other
                    for other in blocks[index + 1 :]
                    if other.kind != "heading" or other.level <= block.level
                ),
                None,
            )
            if following is None or following.kind == "heading":
                continue
        kept.append(block)
    return kept


def _render_lines(lines: Sequence[OutputLine]) -> list[str]:
    rendered: list[str] = []
    numbers: dict[int, int] = {}
    directives = False  # a run of "#" lines that starts with a directive is code
    for line in lines:
        directives = line.marker == "#" and (directives or bool(_DIRECTIVE.match(line.text)))
        if directives:
            rendered.append(f"#{line.text}" if _DIRECTIVE.match(line.text) else f"# {line.text}")
            continue
        depth = len(line.marker)
        for deeper in [level for level in numbers if level > depth]:
            del numbers[deeper]  # a nested numbered list restarts
        if not line.marker:
            numbers.clear()
            rendered.append(line.text)
            continue
        indent = "  " * (depth - 1)
        if line.marker[-1] == "#":
            numbers[depth] = line.start if line.start else numbers.get(depth, 0) + 1
            rendered.append(f"{indent}{numbers[depth]}. {line.text}")
        else:
            numbers.pop(depth, None)
            bullet = "- " if line.marker[-1] == "*" else ""
            rendered.append(f"{indent}{bullet}{line.text}")
    return rendered
