"""Section, paragraph and list structure of a wikitext page.

The CirrusSearch index of a wiki has each page's text with its templates
expanded, but without paragraph breaks or headings. The page's wikitext has the
structure but not the template output. ``page_structure`` reads the structure
from the wikitext: headings, and the lines of paragraphs and list items as word
tokens. Where a template (or a tag that renders to text, such as ``<math>``) was,
a line's tokens contain ``TEMPLATE_MARK``: the search text has output there that
the wikitext does not. ``the_turkish_commons.core.wiki_extract`` uses these lines
to find and cut the matching parts of the search text.

Sections whose heading is in ``DROPPED_SECTIONS`` (references, notes, external
links, see also, galleries, ...) are left out together with their subsections;
galleries are left out wherever they are. Tables are converted to Markdown where
they are (``the_turkish_commons.core.wikitable``): the search text has none.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

import mwparserfromhell
from mwparserfromhell.nodes import Comment, ExternalLink, Heading, Tag, Template, Text, Wikilink
from mwparserfromhell.wikicode import Wikicode

from the_turkish_commons.core.wikitable import table_to_markdown

TEMPLATE_MARK = "\ue000"
"""Token for removed template output (a private-use character)."""

_GALLERY = "\ue001"
_CUT = "\ue004"  # a template whose rendered text is cut (``WikitextOptions.cut``)
_ITEM = "\ue002"  # followed by one list markup character: *, #, ; or :
_TABLE = "\ue003"  # followed by the index of the table or code block in the section
_START = "\ue005"  # around the number of an item of an ``<ol start="17">`` list
# After TEMPLATE_MARK, a character from this private-use plane names a formula: its
# index in the section's collected blocks is the character minus the base.
_FORMULA_BASE = 0xF0000
_FORMULA_LIMIT = 0xFFFFD - _FORMULA_BASE
_FORMULA_REF = re.compile("[\U000f0000-\U000ffffd]")
# Formulas and code, where quotes are text; hidden behind _KEPT while quotes go.
_QUOTED_TEXT = re.compile(
    r"<(math|chem|ce|syntaxhighlight|source|pre|nowiki|code|tt)\b[^>]*(?<!/)>.*?</\1\s*>",
    re.DOTALL | re.IGNORECASE,
)
_KEPT = ""
_KEPT_MARK = re.compile(_KEPT)
_FORMULA_RESIDUE = re.compile(r"[\s,.;:()]+")  # what may stand between formulas on a line

_REMOVED_TAGS = frozenset(
    {
        "ref",
        "references",
        "templatestyles",
        "indicator",
        "categorytree",
        "inputbox",
        "charinsert",
    }
)
# Code blocks, kept verbatim as fenced Markdown; ``inline`` ones are kept as text.
_CODE_TAGS = frozenset({"syntaxhighlight", "source", "pre"})
# An unclosed paragraph tag, which the parser leaves as text: <p>, </p>, <p class="x">.
_PARAGRAPH_TAG = re.compile(r"</?p(?:\s[^<>]*)?/?>", re.IGNORECASE)
# Tags whose rendered output is in the search text: they leave a mark like templates.
_MARKED_TAGS = frozenset(
    {
        "math",
        "chem",
        "ce",
        "score",
        "timeline",
        "imagemap",
        "syntaxhighlight",
        "source",
        "pre",
        "graph",
        "mapframe",
        "maplink",
        "hiero",
    }
)
_LIST_TAGS = frozenset({"li", "dt", "dd"})
_LIST_MARKUP = frozenset("*#;:")

# Code and nowiki, whose content is text: comments and heading lines there are kept.
_VERBATIM = re.compile(
    r"<(syntaxhighlight|source|pre|nowiki)\b[^>]*(?<!/)>.*?</\1\s*>", re.DOTALL | re.IGNORECASE
)
_PARAMETER_LINE = re.compile(r"\|\s*\w[\w ]*?\s*=(?!\s*\")")
_LINK_OR_TEMPLATE = re.compile(r"\[\[[^\[\]]*\]\]|\{\{[^{}]*\}\}")
_COMMENT_OR_VERBATIM = re.compile(
    r"(?P<verbatim><(syntaxhighlight|source|pre|nowiki)\b[^>]*(?<!/)>.*?</\2\s*>)"
    r"|<!--.*?(?:-->|\Z)"
    r"|<includeonly\s*>.*?(?:</includeonly\s*>|\Z)"
    r"|</?(?:noinclude|onlyinclude)\s*>",
    re.DOTALL | re.IGNORECASE,
)
"""Code and ``<nowiki>`` (kept), or a comment, ``<includeonly>`` content (only shown
where the page is transcluded) or a ``<noinclude>`` / ``<onlyinclude>`` tag (removed)."""
_POEM_LINE = re.compile(r"\n(?=[^\n])")
_TEMPLATE_PREFIX = re.compile(r"^(?:şablon|template)\s*:\s*", re.IGNORECASE)
_HEADING_LINE = re.compile(r"^(={1,6})[ \t]*(.+?)[ \t]*\1[ \t]*$", re.MULTILINE)
_INDENTED_TABLE = re.compile(r"^[ \t]*:+[ \t]*\{\|")
_TEMPLATE_LINE = re.compile(r"^\{\{.*\}\}$")
_MEDIA_OR_CATEGORY = re.compile(
    r"^\s*:?\s*(dosya|file|resim|image|kategori|category|ortam|media)\s*:", re.IGNORECASE
)
_INTERLANGUAGE = re.compile(r"^\s*[a-z]{2,3}(-[a-z]+)*\s*:")
_SHELF = re.compile(r"^\s*:?\s*(kitaplık|shelf)\s*:", re.IGNORECASE)  # Wikibooks navigation
_REMOVED_LINKS = (_MEDIA_OR_CATEGORY, _INTERLANGUAGE, _SHELF)
_ITEM_MARKUP = re.compile(f"{_ITEM}[*#;:]")
_OL_OPEN = re.compile(r"<ol\b([^<>]*)>(?![^\n]*</ol)", re.IGNORECASE)
_OL_START = re.compile(r"\bstart\s*=\s*[\"']?(\d+)", re.IGNORECASE)
_START_NUMBER = re.compile(f"{_START}(\\d+){_START}")
_TOKEN = re.compile(rf"\w+|{TEMPLATE_MARK}")
_WORD_TOKEN = re.compile(r"\w+")
_WORD_CHAR = re.compile(r"\w")
_EMPTY_PARENS = re.compile(r"\(\s*[,;:\u2013-]?\s*\)")
_SPACE_BEFORE_PUNCT = re.compile(r"[ \t\xa0]+([,.;:!?])")
_SPACE_AFTER_OPEN = re.compile(r"\(\s+")
_SPACE_BEFORE_CLOSE = re.compile(r"\s+\)")
_SPACES = re.compile(r"\s+")
_QUOTE_MARKUP = re.compile(r"'{2,}")  # bold/italic markup left by unbalanced quotes


def heading_key(title: str) -> str:
    """Case- and punctuation-insensitive form of a heading, with Turkish casing (İ/i, I/ı)."""
    lowered = title.replace("İ", "i").replace("I", "ı").lower()
    return " ".join(re.sub(r"\W+", " ", lowered).split())


DROPPED_SECTIONS = frozenset(
    heading_key(title)
    for title in (
        "Kaynakça",
        "Kaynaklar",
        "Kaynak",
        "Ek kaynaklar",
        "Genel kaynaklar",
        "Notlar",
        "Not",
        "Not listesi",
        "Dipnotlar",
        "Dipnot",
        "Dış bağlantılar",
        "Dış bağlantı",
        "Bağlantılar",
        "Ayrıca bakınız",
        "Ayrıca bakın",
        "Ayrıca",
        "Konuyla ilgili yayınlar",
        "Bibliyografya",
        "Bibliyografi",
        "Literatür",
        "Ek okuma",
        "İleri okuma",
        "Kaynakça ve notlar",
        "Notlar ve kaynakça",
        "Notlar ve kaynaklar",
        "Galeri",
        "Fotoğraf galerisi",
    )
)
"""Heading keys of sections left out with their subsections. Content sections such
as "Eserleri" (works) or "Yayınları" (publications) are kept."""


@dataclass(frozen=True, slots=True)
class SectionHeading:
    title: str
    level: int
    """Number of ``=`` signs: 2 for a top-level section."""


@dataclass(frozen=True, slots=True)
class Piece:
    """Part of a paragraph shown on a line of its own: a preformatted line, or the
    paragraph text (its wrapped lines joined) before or after preformatted lines."""

    text: str
    """Rendered from the wikitext alone, without template output."""
    tokens: tuple[str, ...]
    indent: int = 0
    """Spaces before a preformatted line, after the one that makes it preformatted."""


@dataclass(frozen=True, slots=True)
class Line:
    """A paragraph (its wrapped lines joined) or a list item."""

    text: str
    """The line rendered from the wikitext alone, without template output."""
    tokens: tuple[str, ...]
    """Word tokens and ``TEMPLATE_MARK``, in order."""
    block: int
    """Lines with the same block number form one paragraph or list."""
    marker: str = ""
    """List markup, e.g. ``*``, ``**`` or ``#*``; empty for paragraph text."""
    pieces: tuple[Piece, ...] = ()
    """For a paragraph with preformatted lines (wikitext lines starting with a space,
    shown as such by MediaWiki), the parts that keep their own line; else empty."""
    formula_text: str = ""
    """The line with its formulas as ``$TeX$``, when every ``TEMPLATE_MARK`` of the
    line is a ``<math>`` formula; else empty. The search text may have such formulas
    only as flattened symbols (Wikibooks, some Wikipedia pages): then the line is
    taken from here."""
    start: int = 0
    """For an item of an HTML list opened with ``<ol start="17">``, its number; else 0."""


@dataclass(frozen=True, slots=True)
class Boundary:
    """Something the search text may contain but the wikitext lines do not.

    ``section``, ``gallery`` and ``cut`` (a template in ``WikitextOptions.cut``):
    left out on purpose, so search text between the lines around it is cut.
    ``box``: a template on a line of its own (infobox, quote box, rating box). It
    ends the paragraph, and the search text next to it is not attached to the
    neighbouring lines without other evidence.
    """

    kind: Literal["section", "gallery", "box", "cut"]
    title: str = ""
    level: int = 0


@dataclass(frozen=True, slots=True)
class Table:
    """A table, already in Markdown (or plain text for a single-cell layout table)."""

    markdown: str


@dataclass(frozen=True, slots=True)
class Code:
    """A code block (``<syntaxhighlight>``, ``<source>``, ``<pre>``) as fenced Markdown.

    The search text has the code too, flattened: the A+ extraction locates it there
    with ``tokens``, like a line, and keeps this block instead of the flattened text.
    """

    markdown: str
    tokens: tuple[str, ...] = ()
    """Word tokens of the code."""


@dataclass(frozen=True, slots=True)
class Formula:
    """A line of ``<math>`` formulas alone, as ``$TeX$`` (with the punctuation between).

    The search text has such a line as flattened symbols, or as symbols followed by
    the TeX: the A+ extraction cuts that text and keeps this block instead.
    """

    markdown: str


Element = SectionHeading | Line | Boundary | Table | Code | Formula
_Collected = Table | Code | Formula


@dataclass(frozen=True, slots=True)
class PageStructure:
    elements: tuple[Element, ...]
    dropped_sections: tuple[str, ...]
    """Titles of the sections left out (not their subsections), in page order."""
    lines_joined: int
    """Wrapped wikitext lines joined into their paragraph."""


@dataclass(frozen=True, slots=True)
class WikitextOptions:
    """How a wiki's own templates are read; the default reads every template as output
    that only the search text has.

    Template names are compared with their first letter in upper case and without a
    namespace prefix (``Orta`` for ``{{orta|...}}`` and ``{{Şablon:Orta|...}}``).
    """

    layout: Mapping[str, str | tuple[str, ...]] = field(default_factory=dict)
    """Layout templates -> the parameter holding the text they show (``"1"`` for the
    first positional one), or several to try in turn: the first one that is there and
    holds more than a number. The template is replaced by that text."""
    cut: frozenset[str] = frozenset()
    """Boxes around the text (headers, footers, notices): their rendered text is cut."""
    blocks: frozenset[str] = frozenset()
    """Layout templates whose text is a paragraph of its own (a quotation), not part of
    the line around it."""
    columns: frozenset[str] = frozenset()
    """Templates that set out text in columns on one line (``{{rh|left|center|right}}``):
    they show all their parameters, the positional ones and then ``left``, ``center`` and
    ``right``, separated by spaces."""
    spacers: frozenset[str] = frozenset()
    """Templates that only add blank space (``{{gap|1em}}``, an empty ``<span>``): they
    leave nothing, as in the search text, which runs the words on either side together
    (``Ali{{gap|3em}}Fuat`` is ``AliFuat`` there), so the line can be found in it."""


DEFAULT_OPTIONS = WikitextOptions()


def page_structure(source_text: str, options: WikitextOptions = DEFAULT_OPTIONS) -> PageStructure:
    """Read the headings, paragraph lines and list items of a wikitext page."""
    builder = _Builder(options)
    drop_level: int | None = None
    for raw_title, level, raw_body in _sections(source_text):
        if raw_title is not None:
            title = _plain_title(raw_title)
            if drop_level is not None and level <= drop_level:
                drop_level = None
            if drop_level is None and heading_key(title) in DROPPED_SECTIONS:
                drop_level = level
                builder.dropped_sections.append(title)
                builder.elements.append(Boundary("section", title, level))
            if drop_level is not None:
                continue
            if title:
                builder.elements.append(SectionHeading(title, level))
        builder.add_body(raw_body)
    return PageStructure(
        tuple(builder.elements), tuple(builder.dropped_sections), builder.lines_joined
    )


def _sections(source_text: str) -> Iterator[tuple[str | None, int, str]]:
    """Split by heading lines before parsing, so that unbalanced inline markup
    (e.g. an unclosed ``''``) cannot swallow the headings after it.

    Comments and ``<includeonly>`` content are removed, except inside code and
    ``<nowiki>``, where they are text;
    heading lines there are not headings either.
    """
    text = _COMMENT_OR_VERBATIM.sub(lambda match: match.group("verbatim") or "", source_text)
    text = _prepare_tables(text, [match.span() for match in _VERBATIM.finditer(text)])
    verbatim = [match.span() for match in _VERBATIM.finditer(text)]
    verbatim += _closed_tables(text, verbatim)
    position, title, level = 0, None, 0
    for match in _HEADING_LINE.finditer(text):
        if any(start <= match.start() < end for start, end in verbatim):
            continue
        yield title, level, text[position : match.start()]
        title, level, position = match.group(2), len(match.group(1)), match.end()
    yield title, level, text[position:]


def _lines_with_offsets(text: str) -> Iterator[tuple[int, str]]:
    position = 0
    for line in text.split("\n"):
        yield position, line
        position += len(line) + 1


def _inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


_ROW_START = re.compile(r"\|[-+](?![\d.,])")
"""``|-`` or ``|+`` starting a table row or caption; not ``|-6|=6`` (an absolute value)."""


def _prepare_tables(text: str, verbatim: list[tuple[int, int]]) -> str:
    """Make tables that MediaWiki shows but the parser would not see into ordinary tables.

    - A table indented with ``:`` (``::{| ...``) loses the indent.
    - Table rows outside any table and template, as left by a template that opens
      the table (``{{Seçim tablosu|...}}`` followed by ``|-`` rows and ``|}``), get
      the ``{|`` they lack, and a ``|}`` where the rows end without one. The rows end
      at ``|}``, a heading, a template on a line of its own, or a blank line not
      followed by more table markup.
    - A ``|}`` outside any table and template is dropped.
    - ``{{!}}`` and ``{{!!}}`` outside templates, written in tables for ``|`` and
      ``||``, become those.
    - Bold and italic quotes are removed from the lines of tables, where they are not
      shown anyway (cells keep their text only). An unbalanced one, as in
      ``''Armada'''nın``, would otherwise make the parser take the rest of the table
      into one cell. They are read as MediaWiki reads them (``strip_quotes``), so an
      apostrophe among them stays.
    - HTML row and cell tags inside a wikitext table become table markup.
    - An empty attribute value written without its closing quote (``width=" |``) is
      closed.
    """
    lines = list(_lines_with_offsets(text))
    out: list[str] = []
    templates = tables = 0
    in_rows = False
    previous = ""
    for index, (offset, line) in enumerate(lines):
        if _inside(offset, verbatim):
            out.append(line)
            continue
        if templates == 0:
            line = line.replace("{{!!}}", "||").replace("{{!}}", "|")
        stripped = line.strip()
        at_top = templates == 0 and tables == 0
        if at_top and _INDENTED_TABLE.match(line):
            line = line.lstrip(" \t:")
            stripped = line.strip()
        if templates == 0 and (tables or in_rows):
            line = _table_row(line)
            stripped = line.strip()
        if in_rows:
            ends_rows = (
                _HEADING_LINE.match(stripped) is not None
                or _TEMPLATE_LINE.match(stripped) is not None
                # a blank line inside a template in a cell does not end them
                or (not stripped and templates == 0 and not _next_is_table_markup(lines, index))
            )
            if ends_rows:
                out.append("|}")
                in_rows = False
                templates = 0
            elif stripped.startswith("|}"):
                in_rows = False
                templates = 0
                out.append(line)
                previous = stripped
                continue
            else:
                out.append(line)
                templates = max(0, templates + line.count("{{") - line.count("}}"))
                if stripped:
                    previous = stripped
                continue
        if at_top and (
            _ROW_START.match(stripped) is not None
            or (
                stripped.startswith(("!", "|"))
                and not stripped.startswith("|}")
                and previous.endswith("}}")
            )
        ):
            out.append("{|")
            out.append(_table_row(line))
            in_rows = True
            previous = stripped
            continue
        if at_top and stripped.startswith("|}"):
            continue
        out.append(line)
        if templates == 0 and stripped.startswith("{|"):
            tables += 1
        elif templates == 0 and tables and stripped.startswith("|}"):
            tables -= 1
        templates = max(0, templates + line.count("{{") - line.count("}}"))
        if stripped:
            previous = stripped
    if in_rows:
        out.append("|}")
    return "\n".join(out)


_QUOTE_RUN = re.compile(r"('{2,})")
_CELL_SEPARATOR = re.compile(r"(\|\||!!)")
_OPEN_EMPTY_VALUE = re.compile(r'(?<=[\w-])=" (?=\|)')
_HTML_CELL_TAG = re.compile(r"<(/?)(tr|td|th)\b[^>]*>", re.IGNORECASE)


def _table_row(line: str) -> str:
    line = _html_cells(line)
    line = "".join(
        strip_quotes(part) if index % 2 == 0 else part
        for index, part in enumerate(_CELL_SEPARATOR.split(line))
    )
    return _OPEN_EMPTY_VALUE.sub('="" ', line)


def strip_quotes(text: str) -> str:
    """Remove bold and italic quotes as MediaWiki reads them, keeping apostrophes.

    Four quotes are an apostrophe and bold; more than five are apostrophes and bold
    italic. When both bold and italic are left open, one bold is read as an apostrophe
    and an italic: one after a one-letter word first, then one after a longer word,
    then one after a space (``''Armada'''nın`` shows *Armada'nın*). Balanced markers
    inside a word are only removed (``Na'''ch'''t`` shows Na**ch**t).
    """
    parts = _QUOTE_RUN.split(text)
    if len(parts) == 1:
        return text
    bold = italic = 0
    for index in range(1, len(parts), 2):
        run = parts[index]
        if len(run) == 4:
            parts[index - 1] += "'"
            run = "'''"
        elif len(run) > 5:
            parts[index - 1] += "'" * (len(run) - 5)
            run = "'''''"
        parts[index] = run
        italic += len(run) in (2, 5)
        bold += len(run) in (3, 5)
    if italic % 2 and bold % 2:
        single = multi = space = None
        for index in range(1, len(parts), 2):
            if len(parts[index]) != 3:
                continue
            before = parts[index - 1]
            if before[-1:] == " ":
                space = index if space is None else space
            elif before[-2:-1] == " " or len(before) == 1:
                single = index
                break
            elif multi is None:
                multi = index
        chosen = next((i for i in (single, multi, space) if i is not None), None)
        if chosen is not None:
            parts[chosen - 1] += "'"
    return "".join(parts[::2])


def _strip_body_quotes(body: str) -> str:
    """Bold and italic quotes removed line by line as MediaWiki reads them
    (``strip_quotes``), outside formulas and code, where quotes are text (``f''(x)``).

    The parser would read them otherwise: ``''A'''nın`` would lose its apostrophe.
    """
    if "''" not in body:
        return body
    kept: list[str] = []

    def keep(match: re.Match[str]) -> str:
        kept.append(match.group())
        return _KEPT

    hidden = _QUOTED_TEXT.sub(keep, body)
    stripped = "\n".join(strip_quotes(line) for line in hidden.split("\n"))
    pieces = iter(kept)
    return _KEPT_MARK.sub(lambda _: next(pieces), stripped)


def _html_cells(line: str) -> str:
    """HTML row and cell tags in a wikitext table as table markup, a cell to a line
    (``<tr>`` is ``|-``, ``<td>a</td>`` is ``|a``). MediaWiki shows the two alike, but
    the parser loses a table that mixes them."""
    if not _HTML_CELL_TAG.search(line):
        return line
    out: list[str] = []
    position = 0
    for match in _HTML_CELL_TAG.finditer(line):
        _append_text(out, line[position : match.start()])
        position = match.end()
        if not match.group(1):
            tag = match.group(2).lower()
            out.append("|-" if tag == "tr" else "|" if tag == "td" else "!")
    _append_text(out, line[position:])
    return "\n".join(out)


def _is_box_parameter(line: str) -> bool:
    """``| altyazı = Turkovac``: a box parameter, not a table cell with attributes
    (``| colspan="5" style="…"|text``, ``|align=left| Paris``), whose text follows
    another ``|``."""
    match = _PARAMETER_LINE.match(line)
    if match is None:
        return False
    return "|" not in _LINK_OR_TEMPLATE.sub("", line[match.end() :])


def _append_text(out: list[str], text: str) -> None:
    if not text.strip():
        return
    if out:
        out[-1] += text
    else:
        out.append(text)


def _next_is_table_markup(lines: list[tuple[int, str]], index: int) -> bool:
    for _, line in lines[index + 1 :]:
        if line.strip():
            return line.strip().startswith(("|", "!"))
    return False


def _closed_tables(text: str, verbatim: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Spans of tables, outside templates, that are closed: a heading line there is
    table content, not a section heading."""
    spans: list[tuple[int, int]] = []
    templates = depth = start = 0
    for offset, line in _lines_with_offsets(text):
        if _inside(offset, verbatim):
            continue
        stripped = line.strip()
        if templates == 0 and stripped.startswith("{|"):
            if depth == 0:
                start = offset
            depth += 1
        elif templates == 0 and depth and stripped.startswith("|}"):
            depth -= 1
            if depth == 0:
                spans.append((start, offset + len(line)))
        templates = max(0, templates + line.count("{{") - line.count("}}"))
    return spans


def _plain_title(raw_title: str) -> str:
    code = mwparserfromhell.parse(raw_title)
    _scrub(code, None, DEFAULT_OPTIONS)
    plain = str(code.strip_code()).replace(TEMPLATE_MARK, "").replace(_CUT, "")
    plain = _FORMULA_REF.sub("", plain)
    return _normalize_spaces(_ITEM_MARKUP.sub(" ", plain))


class _Builder:
    def __init__(self, options: WikitextOptions) -> None:
        self.options = options
        self.elements: list[Element] = []
        self.dropped_sections: list[str] = []
        self.lines_joined = 0
        self.block = 0

    def add_body(self, raw_body: str) -> None:
        code = mwparserfromhell.parse(_strip_body_quotes(raw_body))
        tables: list[_Collected] = []
        _scrub(code, tables, self.options)
        for node in [node for node in code.nodes if isinstance(node, Heading)]:
            code.remove(node, recursive=False)
        body = str(code.strip_code(normalize=True, collapse=True, keep_template_params=False))
        body = _number_open_lists(body)
        for paragraph in body.split("\n\n"):
            self._add_paragraph(paragraph, tables)

    def _add_paragraph(self, paragraph: str, tables: list[_Collected]) -> None:
        units: list[tuple[str, list[_Raw], int]] = []  # (list marker, wrapped lines, start)
        for raw in paragraph.split("\n"):
            stripped = raw.strip(" \t\xa0")
            if stripped.startswith(_TABLE) and stripped[1:].isdigit():
                self._flush(units, tables)
                element = tables[int(stripped[1:])]
                if element.markdown.strip():
                    self.elements.append(element)
                continue
            if stripped == _GALLERY:
                self._flush(units, tables)
                self.elements.append(Boundary("gallery", "gallery"))
                continue
            if stripped == _CUT:
                self._flush(units, tables)
                self.elements.append(Boundary("cut"))
                continue
            if _is_box_parameter(stripped):
                continue  # a box's parameter left outside it by a box closed too early
            marker, rest = _split_marker(stripped)
            start = 0
            numbered = _START_NUMBER.match(rest)
            if numbered:
                start, rest = int(numbered.group(1)), rest[numbered.end() :].lstrip(" \t\xa0")
            if not _WORD_CHAR.search(_ITEM_MARKUP.sub("", rest).replace(TEMPLATE_MARK, "")):
                formula = _formula_line(rest, tables)
                if formula:
                    self._flush(units, tables)
                    self.elements.append(Formula(formula))
                elif TEMPLATE_MARK in rest:
                    # A template on a line of its own is a box, not inline text.
                    self._flush(units, tables)
                    self.elements.append(Boundary("box"))
                continue
            # A line starting with a space is shown preformatted (often code or a list of
            # words). It is still located as part of its paragraph, but keeps its line.
            indent = len(raw) - len(raw.lstrip(" ")) - 1 if raw.startswith(" ") else None
            if not marker and units and not units[-1][0]:
                units[-1][1].append(_Raw(rest, indent))  # a wrapped line of the same paragraph
                self.lines_joined += 1
            else:
                units.append((marker, [_Raw(rest, indent)], start))
        self._flush(units, tables)

    def _flush(
        self, units: list[tuple[str, list[_Raw], int]], tables: Sequence[_Collected]
    ) -> None:
        lines: list[Line] = []
        for marker, parts, start in units:
            raw_line = _ITEM_MARKUP.sub(" ", " ".join(part.text for part in parts))
            tokens = tuple(_TOKEN.findall(raw_line))
            if all(token == TEMPLATE_MARK for token in tokens):
                continue
            text = _plain_line(raw_line)
            formula = _formula_text(raw_line, tables)
            lines.append(Line(text, tokens, self.block + 1, marker, _pieces(parts), formula, start))
        units.clear()
        if lines:
            self.block += 1
            self.elements.extend(lines)


class _Raw(NamedTuple):
    text: str
    indent: int | None
    """Spaces after the first one of a preformatted line; None for other lines."""


def _pieces(parts: list[_Raw]) -> tuple[Piece, ...]:
    """A paragraph's preformatted lines and the text between them, if it has any."""
    if all(part.indent is None for part in parts):
        return ()
    groups: list[tuple[int, list[str]]] = []
    for part in parts:
        if part.indent is None and groups and groups[-1][0] < 0:
            groups[-1][1].append(part.text)  # wrapped paragraph text
        else:
            groups.append((-1 if part.indent is None else part.indent, [part.text]))
    pieces: list[Piece] = []
    for indent, texts in groups:
        raw = _ITEM_MARKUP.sub(" ", " ".join(texts))
        tokens = tuple(_TOKEN.findall(raw))
        if any(token != TEMPLATE_MARK for token in tokens):
            pieces.append(Piece(_plain_line(raw), tokens, max(indent, 0)))
    return tuple(pieces) if len(pieces) > 1 else ()


def _plain_line(raw: str) -> str:
    """A line's text without template output or formulas."""
    return _clean_line(_FORMULA_REF.sub("", raw.replace(TEMPLATE_MARK, " ")))


def _formula_text(raw: str, tables: Sequence[_Collected]) -> str:
    """The line with its formulas as ``$TeX$``, if it has formulas and every mark in
    it is one; else empty."""
    references = _FORMULA_REF.findall(raw)
    if not references or raw.count(TEMPLATE_MARK) != len(references):
        return ""
    # Cleaned before the TeX goes in, so that the TeX is kept as written.
    cleaned = _clean_line(raw.replace(TEMPLATE_MARK, " "))
    shown = _FORMULA_REF.sub(lambda match: _formula(match.group(), tables), cleaned)
    return _normalize_spaces(shown)


def _formula_line(rest: str, tables: Sequence[_Collected]) -> str:
    """A line of formulas alone, as ``$TeX$`` with the punctuation between; else empty.

    Anything else on the line (``|`` or ``=`` of a template whose markup is broken,
    say) leaves it a box.
    """
    rest = _ITEM_MARKUP.sub(" ", rest)
    if _FORMULA_RESIDUE.sub("", _FORMULA_REF.sub("", rest.replace(TEMPLATE_MARK, ""))):
        return ""
    return _formula_text(rest, tables)


def _formula(reference: str, tables: Sequence[_Collected]) -> str:
    index = ord(reference) - _FORMULA_BASE
    element = tables[index] if index < len(tables) else None
    return element.markdown if isinstance(element, Formula) else ""


def _split_marker(line: str) -> tuple[str, str]:
    marker = []
    position = 0
    while line.startswith(_ITEM, position) and position + 1 < len(line):
        marker.append(line[position + 1])
        position += 2
    return "".join(marker), line[position:].lstrip(" \t\xa0")


def _scrub(code: Wikicode, tables: list[_Collected] | None, options: WikitextOptions) -> None:
    """Remove what the search text leaves out; mark what it renders differently.

    Tables and code blocks are converted and collected in ``tables`` (tables are
    removed and code blocks marked if it is None); a placeholder paragraph keeps
    their place.
    """
    for node in list(code.nodes):
        if isinstance(node, Template):
            _scrub_template(code, node, tables, options)
        elif isinstance(node, Comment):
            code.remove(node, recursive=False)
        elif isinstance(node, Tag):
            _scrub_tag(code, node, tables, options)
        elif isinstance(node, Wikilink):
            title = str(node.title)
            if any(
                pattern.match(title) for pattern in (_MEDIA_OR_CATEGORY, _INTERLANGUAGE, _SHELF)
            ):
                code.remove(node, recursive=False)
            elif node.text is not None:
                _scrub(node.text, tables, options)
        elif isinstance(node, ExternalLink) and node.title is not None:
            _scrub(node.title, tables, options)
        elif isinstance(node, Text) and "<" in node.value:
            index = code.index(node)
            line_start = index == 0 or str(code.nodes[index - 1]).endswith("\n")
            node.value = _paragraph_tags_as_spaces(node.value, line_start)


def _paragraph_tags_as_spaces(text: str, line_start: bool) -> str:
    """An unclosed ``<p>`` or ``</p>``, which mwparserfromhell leaves as text (MediaWiki
    starts a paragraph there, ``Erzurum<p>20/6/335``), as a space, like ``<br>``; at the
    start of a line (``line_start`` for the start of ``text``), as nothing, because a
    line that starts with a space is preformatted text."""

    def replace(match: re.Match[str]) -> str:
        start = match.start()
        at_line_start = text[start - 1] == "\n" if start else line_start
        return "" if at_line_start else " "

    return _PARAGRAPH_TAG.sub(replace, text)


def template_key(name: object) -> str:
    """A template's name as ``WikitextOptions`` lists it: no namespace prefix, single
    spaces, first letter in upper case (``Orta`` for ``Şablon:orta``)."""
    key = _SPACES.sub(" ", _TEMPLATE_PREFIX.sub("", str(name).strip()).replace("_", " "))
    return key[:1].upper() + key[1:]


def _scrub_template(
    code: Wikicode, node: Template, tables: list[_Collected] | None, options: WikitextOptions
) -> None:
    named = options.layout or options.cut or options.columns or options.spacers
    key = template_key(node.name) if named else ""
    parameter = _shown_parameter(node, options.layout.get(key, ()))
    if key in options.cut:
        code.replace(node, Text(f"\n\n{_CUT}\n\n"), recursive=False)
    elif key in options.spacers:
        code.remove(node, recursive=False)
    elif key in options.columns:
        shown = mwparserfromhell.parse(" ".join(_column_texts(node)))
        _scrub(shown, tables, options)
        code.replace(node, shown, recursive=False)
    elif parameter is not None:
        shown = node.get(parameter).value
        _scrub(shown, tables, options)
        if key in options.blocks:
            shown.insert(0, "\n\n")
            shown.append("\n\n")
        code.replace(node, shown, recursive=False)
    else:
        code.replace(node, Text(TEMPLATE_MARK), recursive=False)


def _column_texts(node: Template) -> list[str]:
    """The non-empty parameters of a column template: positional ones in order, then
    ``left``, ``center`` and ``right``."""
    positional = sorted(
        (param for param in node.params if str(param.name).strip().isdigit()),
        key=lambda param: int(str(param.name).strip()),
    )
    named = [node.get(name) for name in ("left", "center", "right") if node.has(name)]
    texts = (str(param.value).strip() for param in (*positional, *named))
    return [text for text in texts if text]


def _shown_parameter(node: Template, names: str | tuple[str, ...]) -> str | None:
    """The first of the layout parameters that the template has and that holds more
    than a number (``{{Sütunlu liste|2|...}}`` gives its column count first)."""
    for name in (names,) if isinstance(names, str) else names:
        if node.has(name) and not str(node.get(name).value).strip().isdigit():
            return name
    return None


def _scrub_tag(
    code: Wikicode, node: Tag, tables: list[_Collected] | None, options: WikitextOptions
) -> None:
    tag = str(node.tag).strip().lower()
    markup = (node.wiki_markup or "").strip()
    if tag in _REMOVED_TAGS or (tag == "table" and tables is None):
        code.remove(node, recursive=False)
    elif tag == "table" and tables is not None:
        tables.append(Table(table_to_markdown(node)))
        code.replace(node, Text(f"\n\n{_TABLE}{len(tables) - 1}\n\n"), recursive=False)
    elif tag in _CODE_TAGS and tables is not None and _is_inline(node):
        code.replace(node, Text(_code_content(node, tag)), recursive=False)
    elif tag in _CODE_TAGS and tables is not None:
        tables.append(_code_block(node, tag))
        code.replace(node, Text(f"\n\n{_TABLE}{len(tables) - 1}\n\n"), recursive=False)
    elif tag == "math" and tables is not None and len(tables) < _FORMULA_LIMIT:
        tex = _normalize_spaces(str(node.contents or ""))
        tables.append(Formula(f"${tex}$" if tex else ""))
        reference = chr(_FORMULA_BASE + len(tables) - 1)
        code.replace(node, Text(TEMPLATE_MARK + reference), recursive=False)
    elif tag in _MARKED_TAGS:
        code.replace(node, Text(TEMPLATE_MARK), recursive=False)
    elif tag == "gallery":
        code.replace(node, Text(f"\n\n{_GALLERY}\n\n"), recursive=False)
    elif tag == "br":
        code.replace(node, Text(" "), recursive=False)
    elif tag in _LIST_TAGS and markup and markup[-1] in _LIST_MARKUP:
        code.replace(node, Text(_ITEM + markup[-1]), recursive=False)
    elif tag == "li" and node.wiki_markup is None:
        # An HTML list item (``<ol start="17">`` and ``<li>`` lines): a list item of its
        # own, also when the items share a line.
        index = code.index(node)
        start = index == 0 or str(code.nodes[index - 1]).endswith("\n")
        item = Wikicode([Text(("" if start else "\n") + _ITEM + "*")])
        if node.contents is not None:
            _scrub(node.contents, tables, options)
            item.append(node.contents)
        code.replace(node, item, recursive=False)
    elif tag == "poem" and node.contents is not None:
        _scrub(node.contents, tables, options)
        code.replace(node, _poem_lines(node.contents), recursive=False)
    elif node.contents is not None:
        _scrub(node.contents, tables, options)


def _number_open_lists(body: str) -> str:
    """Number the items of an HTML list that starts past 1 (``<ol start="17">``, often
    the second column of a seed list) and is never closed: its ``<li>`` items, already
    list items, up to the first line that is not one, get their own numbers, so the list
    goes on from 17 and an item dropped on the way does not shift the rest."""
    if "<ol" not in body.lower():
        return body
    lines = body.split("\n")
    number = 0  # the number of the next item; 0 outside such a list
    for index, line in enumerate(lines):
        opened = _OL_OPEN.search(line)
        if opened:
            start = _OL_START.search(opened.group(1))
            number = int(start.group(1)) if start and int(start.group(1)) > 1 else 0
            continue
        if not number:
            continue
        if not line.lstrip(" \t").startswith(_ITEM + "*"):
            number = 0
            continue
        lines[index] = line.replace(_ITEM + "*", f"{_ITEM}#{_START}{number}{_START}", 1)
        number += 1
    return "\n".join(lines)


def _poem_lines(contents: Wikicode) -> Wikicode:
    """A poem's lines, each starting with a space, so that it keeps its own line
    (``Piece``) as MediaWiki shows it; blank lines still separate stanzas."""
    for child in contents.nodes:
        if isinstance(child, Text):
            child.value = _POEM_LINE.sub("\n ", child.value)
    first = contents.nodes[0] if contents.nodes else None
    if isinstance(first, Text) and not first.value.startswith("\n"):
        first.value = "\n " + first.value
    elif first is not None and not isinstance(first, Text):
        contents.insert(0, Text("\n "))
    contents.append(Text("\n"))
    return contents


def _is_inline(node: Tag) -> bool:
    """``inline``, or ``enclose="none"`` as older pages write it."""
    if node.has("inline"):
        return True
    return node.has("enclose") and str(node.get("enclose").value).strip().lower() == "none"


def _code_content(node: Tag, tag: str) -> str:
    """The code as written; ``<pre>`` content is wikitext, so its entities are decoded."""
    content = str(node.contents) if node.contents is not None else ""
    return html.unescape(content) if tag == "pre" else content


def _code_block(node: Tag, tag: str) -> Code:
    """Fenced Markdown with the language of ``lang=`` (empty if there is no code)."""
    lines = _code_content(node, tag).split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return Code("")
    language = str(node.get("lang").value).strip() if node.has("lang") else ""
    body = "\n".join(line.rstrip() for line in lines)
    fence = "````" if "```" in body else "```"
    return Code(f"{fence}{language}\n{body}\n{fence}", tuple(_WORD_TOKEN.findall(body)))


def _normalize_spaces(text: str) -> str:
    return _SPACES.sub(" ", text.replace("\xa0", " ")).strip()


def _clean_line(line: str) -> str:
    line = _QUOTE_MARKUP.sub("", line)
    line = _EMPTY_PARENS.sub("", line)
    line = _SPACE_BEFORE_PUNCT.sub(r"\1", line)
    line = _SPACE_AFTER_OPEN.sub("(", line)
    line = _SPACE_BEFORE_CLOSE.sub(")", line)
    return _normalize_spaces(line)
