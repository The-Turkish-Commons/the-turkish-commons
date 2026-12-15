"""Text of mevzuat.gov.tr documents (``docs/mevzuat.md``).

The site shows each document's consolidated text as HTML exported from Word:
one ``<p>`` per paragraph, its lines wrapped anywhere, the header (number and
dates) and some content in tables, and amendment footnotes at the end.
``html_to_text`` turns it into paragraphs separated by blank lines; table rows
become one line each. Documents the site has as PDF only (presidential
circulars) come as the PDF's text layer and are only tidied (``pdf_to_text``).

``remove_signature_block`` removes the signature block at the end of a text
(the names and titles of the signatories), as the license policy requires.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

DOC_TYPES = {
    "0": "kanun",  # Ottoman-era laws and regulations still in force (tertip 1)
    "1": "kanun",
    "2": "tüzük",
    "6": "tüzük",
    "3": "yönetmelik",
    "7": "yönetmelik",
    "8": "yönetmelik",
    "9": "tebliğ",
    "21": "yönetmelik",
    "22": "genelge",
}
"""mevzuat.gov.tr type codes of group A -> ``doc_type``.

Other codes are out of scope, among them 17 (the rules of procedure, "içtüzük",
of parliament and high courts), which Article 31 of the Copyright Law does not
name; the license policy admits only the types it names.
"""

_BLOCK_TAGS = frozenset(
    {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "hr", "blockquote"}
)
_SKIP_TAGS = frozenset({"script", "style", "head", "title", "noscript"})
_SPACES = re.compile(r"[ \t\r\n\f\v\xa0\u2000-\u200a\u202f\u205f\u3000]+")


def _clean(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


@dataclass
class _Context:
    """Where text goes: the document, or a table cell (paragraphs and the current one)."""

    paragraphs: list[str] = field(default_factory=list)
    text: list[str] = field(default_factory=list)

    def flush(self) -> None:
        paragraph = _clean("".join(self.text))
        if paragraph:
            self.paragraphs.append(paragraph)
        self.text = []


@dataclass
class _Table:
    row: list[_Context] | None = None
    cell: _Context | None = None
    implicit: bool = False
    """Opened by a row or cell outside any table; closed with that row or cell."""


class _Collector(HTMLParser):
    """Paragraphs of a page; see ``html_to_text`` for tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.document = _Context()
        self._tables: list[_Table] = []
        self._skip = 0

    @property
    def blocks(self) -> list[str]:
        return self.document.paragraphs

    def _context(self) -> _Context:
        for table in reversed(self._tables):
            if table.cell is not None:
                return table.cell
        return self.document

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag == "table":
            self._context().flush()
            self._tables.append(_Table())
        elif tag == "tr":
            table = self._table()
            self._end_row(table)
            table.row = []
        elif tag in ("td", "th"):
            table = self._table()
            if table.row is None:
                table.row = []
            self._end_cell(table)
            table.cell = _Context()
        elif tag == "br":
            self._context().text.append(" ")
        elif tag in _BLOCK_TAGS:
            self._context().flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "table" and self._tables:
            table = self._tables.pop()
            self._end_row(table)
        elif tag == "tr" and self._tables:
            self._end_row(self._tables[-1])
            self._close_implicit()
        elif tag in ("td", "th") and self._tables:
            self._end_cell(self._tables[-1])
            self._close_implicit()
        elif tag in _BLOCK_TAGS:
            self._context().flush()

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._context().text.append(data)

    def _table(self) -> _Table:
        if not self._tables:  # a row or cell outside any table
            self._context().flush()
            self._tables.append(_Table(implicit=True))
        return self._tables[-1]

    def _close_implicit(self) -> None:
        if self._tables and self._tables[-1].implicit:
            self._end_row(self._tables.pop())

    def _end_cell(self, table: _Table) -> None:
        if table.cell is not None and table.row is not None:
            table.cell.flush()
            table.row.append(table.cell)
        table.cell = None

    def _end_row(self, table: _Table) -> None:
        self._end_cell(table)
        row, table.row = table.row, None
        if not row:
            return
        target = self._context()  # the enclosing cell or the document
        target.flush()
        cells = [cell.paragraphs for cell in row if cell.paragraphs]
        if all(len(paragraphs) == 1 for paragraphs in cells):
            line = (" " if len(cells) <= 2 else " | ").join(p[0] for p in cells)
            if line:
                target.paragraphs.append(line)
        else:  # a layout table: its cells hold the document's paragraphs
            for paragraphs in cells:
                target.paragraphs.extend(paragraphs)

    def close(self) -> None:
        super().close()
        while self._tables:
            self._end_row(self._tables.pop())
        self.document.flush()


def html_to_text(html: str) -> str:
    """Paragraphs of a document page's HTML, separated by blank lines.

    A table row whose cells hold one paragraph each becomes one line, its cells
    joined by a space (one or two cells) or `` | ``. A row with a cell of several
    paragraphs is a layout table, which some pages wrap around their whole text:
    its paragraphs are kept as they are.
    """
    collector = _Collector()
    collector.feed(html)
    collector.close()
    return "\n\n".join(collector.blocks)


_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")


def pdf_to_text(text: str) -> str:
    """Tidy a PDF text layer: join lines within paragraphs, keep blank-line breaks."""
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        joined = _HYPHEN_BREAK.sub(r"\1\2", block.strip())
        cleaned = _clean(joined)
        if cleaned:
            paragraphs.append(cleaned)
    return "\n\n".join(paragraphs)


@dataclass(frozen=True, slots=True)
class SignatureRemoval:
    text: str
    removed: tuple[str, ...]
    """The removed paragraphs, for counting and review (not stored with documents)."""


_TITLES = re.compile(
    r"^(?:T\.?C\.? )?(?:Cumhurbaşkanı|Cumhurbaşkan Yardımcısı|Başbakan(?: Yardımcısı)?|"
    r"Devlet Bakanı|[\wçğıöşüÇĞİÖŞÜ ]{0,40} Bakanı(?: V\.)?|Rektör(?:ü)?(?: V\.)?|"
    r"Başkan(?:ı)?(?: V\.)?|Genel Müdür(?:ü)?(?: V\.)?|Müsteşar(?:ı)?|Vali(?:si)?)$",
    re.IGNORECASE,
)
_NAME = re.compile(
    r"^(?:[A-ZÇĞİÖŞÜ][a-zçğıöşüâîû]+\.? ){1,3}[A-ZÇĞİÖŞÜ]{2,}(?:[ -][A-ZÇĞİÖŞÜ]{2,})?$"
)


def _is_signature_line(paragraph: str) -> bool:
    words = paragraph.split()
    if not words or len(words) > 8 or any(char.isdigit() for char in paragraph):
        return False
    if _NAME.match(paragraph):
        return True
    return bool(_TITLES.match(paragraph.rstrip(".,")))


def remove_signature_block(text: str) -> SignatureRemoval:
    """Remove the paragraphs at the end that are only names or titles of signatories.

    Signature blocks look like "Recep Tayyip ERDOĞAN" / "CUMHURBAŞKANI" or a
    title such as "Adalet Bakanı" on a line of its own. Only trailing lines are
    removed, so names in the body are left to the PII step.
    """
    paragraphs = text.split("\n\n")
    removed: list[str] = []
    while paragraphs and _is_signature_line(paragraphs[-1].strip()):
        removed.append(paragraphs.pop().strip())
    return SignatureRemoval("\n\n".join(paragraphs), tuple(reversed(removed)))


_RG_HEADER = re.compile(
    r"^.{0,80}(?:GENELGE|Genelge) \d{4}/\d+ Sayfa ?: ?\d+ RESM[ÎI] GAZETE .{0,40}Sayı ?: ?\d+$"
)


def pdf_body(text: str) -> str:
    """A PDF's text without the Official Gazette page header, if that is all it has."""
    return "\n\n".join(
        paragraph for paragraph in text.split("\n\n") if not _RG_HEADER.match(paragraph)
    )
