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

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

import mwparserfromhell
from mwparserfromhell.nodes import Comment, ExternalLink, Heading, Tag, Template, Text, Wikilink
from mwparserfromhell.wikicode import Wikicode

from the_turkish_commons.core.wikitable import table_to_markdown

TEMPLATE_MARK = "\ue000"
"""Token for removed template output (a private-use character)."""

_GALLERY = "\ue001"
_ITEM = "\ue002"  # followed by one list markup character: *, #, ; or :
_TABLE = "\ue003"  # followed by the table's index in the section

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

_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_HEADING_LINE = re.compile(r"^(={1,6})[ \t]*(.+?)[ \t]*\1[ \t]*$", re.MULTILINE)
_MEDIA_OR_CATEGORY = re.compile(
    r"^\s*:?\s*(dosya|file|resim|image|kategori|category|ortam|media)\s*:", re.IGNORECASE
)
_INTERLANGUAGE = re.compile(r"^\s*[a-z]{2,3}(-[a-z]+)*\s*:")
_ITEM_MARKUP = re.compile(f"{_ITEM}[*#;:]")
_TOKEN = re.compile(rf"\w+|{TEMPLATE_MARK}")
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


@dataclass(frozen=True, slots=True)
class Boundary:
    """Something the search text may contain but the wikitext lines do not.

    ``section`` and ``gallery``: left out on purpose, so search text between the
    lines around it is cut. ``box``: a template on a line of its own (infobox,
    quote box, rating box). It ends the paragraph, and the search text next to it
    is not attached to the neighbouring lines without other evidence.
    """

    kind: Literal["section", "gallery", "box"]
    title: str = ""
    level: int = 0


@dataclass(frozen=True, slots=True)
class Table:
    """A table, already in Markdown (or plain text for a single-cell layout table)."""

    markdown: str


Element = SectionHeading | Line | Boundary | Table


@dataclass(frozen=True, slots=True)
class PageStructure:
    elements: tuple[Element, ...]
    dropped_sections: tuple[str, ...]
    """Titles of the sections left out (not their subsections), in page order."""
    lines_joined: int
    """Wrapped wikitext lines joined into their paragraph."""


def page_structure(source_text: str) -> PageStructure:
    """Read the headings, paragraph lines and list items of a wikitext page."""
    builder = _Builder()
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
    (e.g. an unclosed ``''``) cannot swallow the headings after it."""
    text = _COMMENT.sub("", source_text)
    position, title, level = 0, None, 0
    for match in _HEADING_LINE.finditer(text):
        yield title, level, text[position : match.start()]
        title, level, position = match.group(2), len(match.group(1)), match.end()
    yield title, level, text[position:]


def _plain_title(raw_title: str) -> str:
    code = mwparserfromhell.parse(raw_title)
    _scrub(code, None)
    plain = str(code.strip_code()).replace(TEMPLATE_MARK, "")
    return _normalize_spaces(_ITEM_MARKUP.sub(" ", plain))


class _Builder:
    def __init__(self) -> None:
        self.elements: list[Element] = []
        self.dropped_sections: list[str] = []
        self.lines_joined = 0
        self.block = 0

    def add_body(self, raw_body: str) -> None:
        code = mwparserfromhell.parse(raw_body)
        tables: list[str] = []
        _scrub(code, tables)
        for node in [node for node in code.nodes if isinstance(node, Heading)]:
            code.remove(node, recursive=False)
        body = str(code.strip_code(normalize=True, collapse=True, keep_template_params=False))
        for paragraph in body.split("\n\n"):
            self._add_paragraph(paragraph, tables)

    def _add_paragraph(self, paragraph: str, tables: list[str]) -> None:
        units: list[tuple[str, list[str]]] = []  # (list marker, wrapped lines)
        for raw in paragraph.split("\n"):
            stripped = raw.strip(" \t\xa0")
            if stripped.startswith(_TABLE) and stripped[1:].isdigit():
                self._flush(units)
                markdown = tables[int(stripped[1:])]
                if markdown.strip():
                    self.elements.append(Table(markdown))
                continue
            if stripped == _GALLERY:
                self._flush(units)
                self.elements.append(Boundary("gallery", "gallery"))
                continue
            marker, rest = _split_marker(stripped)
            if not _WORD_CHAR.search(_ITEM_MARKUP.sub("", rest).replace(TEMPLATE_MARK, "")):
                if TEMPLATE_MARK in rest:
                    # A template on a line of its own is a box, not inline text.
                    self._flush(units)
                    self.elements.append(Boundary("box"))
                continue
            if not marker and units and not units[-1][0]:
                units[-1][1].append(rest)  # a wrapped line of the same paragraph
                self.lines_joined += 1
            else:
                units.append((marker, [rest]))
        self._flush(units)

    def _flush(self, units: list[tuple[str, list[str]]]) -> None:
        lines: list[Line] = []
        for marker, parts in units:
            raw_line = _ITEM_MARKUP.sub(" ", " ".join(parts))
            tokens = tuple(_TOKEN.findall(raw_line))
            if all(token == TEMPLATE_MARK for token in tokens):
                continue
            text = _clean_line(raw_line.replace(TEMPLATE_MARK, " "))
            lines.append(Line(text, tokens, self.block + 1, marker))
        units.clear()
        if lines:
            self.block += 1
            self.elements.extend(lines)


def _split_marker(line: str) -> tuple[str, str]:
    marker = []
    position = 0
    while line.startswith(_ITEM, position) and position + 1 < len(line):
        marker.append(line[position + 1])
        position += 2
    return "".join(marker), line[position:].lstrip(" \t\xa0")


def _scrub(code: Wikicode, tables: list[str] | None) -> None:
    """Remove what the search text leaves out; mark what it renders differently.

    Tables are converted and collected in ``tables`` (removed if it is None); a
    placeholder paragraph keeps their place.
    """
    for node in list(code.nodes):
        if isinstance(node, Template):
            code.replace(node, Text(TEMPLATE_MARK), recursive=False)
        elif isinstance(node, Comment):
            code.remove(node, recursive=False)
        elif isinstance(node, Tag):
            _scrub_tag(code, node, tables)
        elif isinstance(node, Wikilink):
            title = str(node.title)
            if _MEDIA_OR_CATEGORY.match(title) or _INTERLANGUAGE.match(title):
                code.remove(node, recursive=False)
            elif node.text is not None:
                _scrub(node.text, tables)
        elif isinstance(node, ExternalLink) and node.title is not None:
            _scrub(node.title, tables)


def _scrub_tag(code: Wikicode, node: Tag, tables: list[str] | None) -> None:
    tag = str(node.tag).strip().lower()
    markup = (node.wiki_markup or "").strip()
    if tag in _REMOVED_TAGS or (tag == "table" and tables is None):
        code.remove(node, recursive=False)
    elif tag == "table" and tables is not None:
        tables.append(table_to_markdown(node))
        code.replace(node, Text(f"\n\n{_TABLE}{len(tables) - 1}\n\n"), recursive=False)
    elif tag in _MARKED_TAGS:
        code.replace(node, Text(TEMPLATE_MARK), recursive=False)
    elif tag == "gallery":
        code.replace(node, Text(f"\n\n{_GALLERY}\n\n"), recursive=False)
    elif tag == "br":
        code.replace(node, Text(" "), recursive=False)
    elif tag in _LIST_TAGS and markup and markup[-1] in _LIST_MARKUP:
        code.replace(node, Text(_ITEM + markup[-1]), recursive=False)
    elif node.contents is not None:
        _scrub(node.contents, tables)


def _normalize_spaces(text: str) -> str:
    return _SPACES.sub(" ", text.replace("\xa0", " ")).strip()


def _clean_line(line: str) -> str:
    line = _QUOTE_MARKUP.sub("", line)
    line = _EMPTY_PARENS.sub("", line)
    line = _SPACE_BEFORE_PUNCT.sub(r"\1", line)
    line = _SPACE_AFTER_OPEN.sub("(", line)
    line = _SPACE_BEFORE_CLOSE.sub(")", line)
    return _normalize_spaces(line)
