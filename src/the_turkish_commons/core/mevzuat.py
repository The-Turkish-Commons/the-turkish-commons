"""Text of mevzuat.gov.tr documents (``docs/mevzuat.md``).

The site shows each document's consolidated text as HTML exported from Word:
one ``<p>`` per paragraph, its lines wrapped anywhere, the header (number and
dates) and some content in tables, and amendment footnotes at the end.
``html_to_text`` turns it into paragraphs separated by blank lines: header rows
become "Label: value" lines, data tables markdown tables, and footnote marks
``[n]``. ``split_title`` removes the title lines at the start, which the release
writes once as a heading, and ``body_length`` measures what is left of a text
without its header and boilerplate (pages that only link to a PDF, say). Documents
the site has as PDF only (presidential circulars) come as the PDF's text layer and
are only tidied (``pdf_to_text``).

``remove_signature_block`` removes the signature block at the end of a text
(the names and titles of the signatories), as the license policy requires.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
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
    return _SPACES.sub(" ", text.replace("\xad", "")).strip()


@dataclass
class _Context:
    """Where text goes: the document, or a table cell (paragraphs and the current one)."""

    paragraphs: list[str] = field(default_factory=list)
    text: list[str] = field(default_factory=list)
    rowspan: int = 1
    colspan: int = 1
    width: float | None = None
    """The cell's width in points, from its ``style`` or ``width`` (pixels), if given."""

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
    rows: list[list[str]] = field(default_factory=list)
    """Rows of one-paragraph cells not yet written, one string per grid column ("" if empty)."""
    spans: list[list[tuple[int, int, int]]] = field(default_factory=list)
    """For each row in ``rows``, its cells' (column, colspan, rowspan)."""
    carry: dict[int, int] = field(default_factory=dict)
    """Grid columns still covered by a cell of an earlier row (``rowspan``): rows left."""
    boxes: list[list[tuple[int, float, float]] | None] = field(default_factory=list)
    """For each row in ``rows``, its cells' (column, left, right) in points, or None when a
    filled cell's width is unknown (see ``_align``)."""
    spanned: dict[int, tuple[float, float]] = field(default_factory=dict)
    """Left and right edges of the cells that span rows, by the grid columns they cover."""


_UNIT = re.compile(r"(?:^|[^a-zA-ZçğıöşüÇĞİÖŞÜâîû])(?:m|cm|mm|km|dm|Nm|nm|M|CM|MM|KM|E)\.?$")
"""A unit just before a ``<sup>``: "5 m", "kg/cm", "(m", "250.000m", "Nm" (normal m³).

A lone "E" is there for E²PROM, the only way the pages use a superscript after it.
"""
_SUPERSCRIPTS = {"2": "\u00b2", "3": "\u00b3", "4": "\u2074"}
_MARK = re.compile(r"^[(\[]?(\d{1,3}|\*)[)\]]?$")


def _superscript(content: str, before: str) -> str:
    """Text for a ``<sup>``: a footnote mark becomes ``[n]``, m2 becomes m², 10^6 stays one.

    A space at the end of the ``<sup>`` ("cm<sup>3 </sup>ve") is kept after it.
    """
    text = _mark(content, before)
    return text + " " if content[-1:].isspace() and text != content else text


def _mark(content: str, before: str) -> str:
    if content.strip() in ("o", "0") and before.rstrip()[-1:].isdigit():
        return "\u00b0"  # 20 <sup>o</sup>C, 300 <sup>0</sup>C
    mark = _MARK.match(content.strip())
    if mark is None:
        return content
    value = mark.group(1)
    if value in _SUPERSCRIPTS and _UNIT.search(before[-12:]) and before[-1:] != " ":
        return _SUPERSCRIPTS[value]
    if value != "*" and before[-1:].isdigit() and not content.strip().startswith(("(", "[")):
        return "^" + value
    return f"[{value}]"


class _Collector(HTMLParser):
    """Paragraphs of a page; see ``html_to_text`` for tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.document = _Context()
        self._tables: list[_Table] = []
        self._skip = 0
        self._sups: list[tuple[_Context, int]] = []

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
            spans = dict(attrs)
            table.cell = _Context(
                rowspan=_span(spans.get("rowspan")),
                colspan=_span(spans.get("colspan")),
                width=_cell_width(spans),
            )
        elif tag == "br":
            self._context().text.append(" ")
        elif tag == "sup":
            context = self._context()
            self._sups.append((context, len(context.text)))
        elif tag in _BLOCK_TAGS:
            self._context().flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "table" and self._tables:
            self._close_table()
        elif tag == "tr" and self._tables:
            self._end_row(self._tables[-1])
            self._close_implicit()
        elif tag in ("td", "th") and self._tables:
            self._end_cell(self._tables[-1])
            self._close_implicit()
        elif tag == "sup" and self._sups:
            context, start = self._sups.pop()
            if context is self._context() and start <= len(context.text):
                content = "".join(context.text[start:])
                before = "".join(context.text[:start])
                context.text[start:] = [_superscript(content, before)]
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
            self._close_table()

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
        boxes = _boxes(table, row)
        cells, spans = _place(table, row)
        filled = [paragraphs for paragraphs in cells if paragraphs]
        if all(len(paragraphs) == 1 and "\n" not in paragraphs[0] for paragraphs in filled):
            if filled:
                table.rows.append([paragraphs[0] if paragraphs else "" for paragraphs in cells])
                table.spans.append(spans)
                table.boxes.append(boxes)
        elif _list_cells(table, filled):  # a data row whose cells list several items
            table.rows.append([_join_cell(paragraphs) for paragraphs in cells])
            table.spans.append(spans)
            table.boxes.append(boxes)
        else:  # a layout table: its cells hold the document's paragraphs
            target = self._write_rows(table)
            for paragraphs in filled:
                target.paragraphs.extend(paragraphs)

    def _write_rows(self, table: _Table) -> _Context:
        """Write the table's pending rows to the enclosing cell or the document.

        Runs of rows with two or more cells become markdown tables (``_runs``),
        other rows a line each; a header over several rows is one row (``_merge_header``).
        """
        target = self._context()
        target.flush()
        rows, spans = _align(table.rows, table.spans, table.boxes)
        rows = _merge_header(rows, spans)
        rows = [_header_row(row) for row in rows if not _empty_numbered(row)]
        table.rows, table.spans, table.boxes = [], [], []
        for block in _runs(rows):
            if isinstance(block, str):
                target.paragraphs.append(block)
            else:
                target.paragraphs.append(_markdown_table(block))
        return target

    def _close_table(self) -> None:
        table = self._tables.pop()
        self._end_row(table)
        self._write_rows(table)

    def close(self) -> None:
        super().close()
        while self._tables:
            self._close_table()
        self.document.flush()


_POINTS = re.compile(r"(?:^|;)\s*width:\s*([\d.]+)pt", re.IGNORECASE)


def _cell_width(attrs: dict[str, str | None]) -> float | None:
    """A cell's width in points: ``style="width:74.4pt"``, else ``width="99"`` (pixels)."""
    points = _POINTS.search(attrs.get("style") or "")
    try:
        if points:
            return float(points.group(1))
        pixels = (attrs.get("width") or "").strip()
        return float(pixels) * 0.75 if pixels and not pixels.endswith("%") else None
    except ValueError:
        return None


def _boxes(table: _Table, row: list[_Context]) -> list[tuple[int, float, float]] | None:
    """The row's cells as (grid column, left, right) in points, or None when a filled cell's
    width is unknown. An empty cell of unknown width (a filler at a row's end) is left out;
    a cell of an earlier row spanning down takes its place on the line."""
    covered = {column for column, rows in table.carry.items() if rows > 0}
    boxes: list[tuple[int, float, float]] | None = []
    column = 0
    left = 0.0
    for cell in row:
        while column in covered:
            left = table.spanned.get(column, (left, left))[1]
            column += 1
        if cell.width is None:
            if cell.paragraphs or "".join(cell.text).strip():
                boxes = None
        else:
            if boxes is not None:
                boxes.append((column, left, left + cell.width))
            if cell.rowspan > 1:
                for offset in range(cell.colspan):
                    table.spanned[column + offset] = (left, left + cell.width)
            left += cell.width
        column += cell.colspan
    return boxes


_ALIGN = 10.0
"""Points within which the left edges of cells of different rows are one column."""


def _align(
    rows: list[list[str]],
    spans: list[list[tuple[int, int, int]]],
    boxes: list[list[tuple[int, float, float]] | None],
) -> tuple[list[list[str]], list[list[tuple[int, int, int]]]]:
    """Rows of a word processor's table put in columns by the cells' left edges.

    Such tables give the rows of one column different column spans ("Latince" under
    "TÜR ADI" in one row, two columns to its right in another), so a column is the cells
    whose left edges lie within :data:`_ALIGN` points of each other. Rows are kept as
    they are when a filled cell's width is unknown, or when the edges would give the table
    more columns than its spans do (widths that disagree from row to row).
    """
    if len(rows) < 2 or any(box is None or not box for box in boxes):
        return rows, spans
    edges = sorted({left for row in boxes if row for _, left, _ in row})
    starts: list[float] = []
    for edge in edges:
        if not starts or edge - starts[-1] > _ALIGN:
            starts.append(edge)

    if len(starts) > max(len(row) for row in rows):
        return rows, spans

    def index(left: float) -> int:
        return max(number for number, start in enumerate(starts) if start <= left + _ALIGN)

    aligned_rows = []
    aligned_spans = []
    for row, row_spans, row_boxes in zip(rows, spans, boxes, strict=True):
        assert row_boxes is not None
        new_row = [""] * len(starts)
        placed = {column: (left, right) for column, left, right in row_boxes}
        new_spans = []
        for column, _colspan, rowspan in row_spans:
            if column not in placed:
                return rows, spans
            left, right = placed[column]
            first = index(left)
            if new_row[first]:
                return rows, spans
            new_row[first] = row[column]
            width = sum(1 for start in starts[first:] if start < right - _ALIGN)
            new_spans.append((first, max(width, 1), rowspan))
        aligned_rows.append(new_row)
        aligned_spans.append(new_spans)
    return aligned_rows, aligned_spans


def _width(row: list[str]) -> int:
    return sum(1 for cell in row if cell)


def _span(value: str | None) -> int:
    try:
        return min(max(int(str(value).strip()), 1), 100)
    except ValueError:
        return 1


def _place(
    table: _Table, row: list[_Context]
) -> tuple[list[list[str]], list[tuple[int, int, int]]]:
    """The row's cells on the table's grid: each cell at its column, then empty columns
    for its colspan, and empty cells where a cell of an earlier row spans down (rowspan)."""
    covered = {column: rows for column, rows in table.carry.items() if rows > 0}
    grid: dict[int, list[str]] = {}
    spans: list[tuple[int, int, int]] = []
    carry: dict[int, int] = {column: rows - 1 for column, rows in covered.items() if rows > 1}
    column = 0
    for cell in row:
        while column in covered:
            column += 1
        grid[column] = cell.paragraphs
        if cell.paragraphs:
            spans.append((column, cell.colspan, cell.rowspan))
        if cell.rowspan > 1:
            for offset in range(cell.colspan):
                carry[column + offset] = cell.rowspan - 1
        column += cell.colspan
    table.carry = carry
    width = max([column, *(index + 1 for index in covered)])
    return [grid.get(index, []) for index in range(width)], spans


_ITEM = 100
_CELL = 3000
"""Longest paragraph of a data cell that lists items ("Dogridge", "Ramsey", ...)."""


def _list_cells(table: _Table, filled: list[list[str]]) -> bool:
    """Whether a row with cells of several paragraphs continues a data table: the table has
    data rows already, and the row has three or more cells or cells that list short items
    (the varieties of a plant). A layout table has one or two cells of whole paragraphs."""
    if (
        len(table.rows) >= 1
        and len(filled) >= 3
        and all(len(" ".join(cell)) <= _CELL for cell in filled)
    ):
        return True
    return (
        len(table.rows) >= 2
        and len(filled) >= 2
        and all(len(paragraph) <= _ITEM for cell in filled for paragraph in cell)
    )


_NUMBER = re.compile(r"^\d{1,3}\.?$")
_FIGURE = re.compile(r"^[\d\s.,/:%()\u2013-]+$")
"""A cell that is a number, a date or an amount: data, not a header."""


def _empty_numbered(row: list[str]) -> bool:
    """A row with only its sequence number ("2.") filled: a blank line of a form."""
    filled = [cell for cell in row if cell]
    return len(row) >= 2 and len(filled) == 1 and bool(_NUMBER.match(row[0]))


def _merge_header(
    rows: list[list[str]], spans: list[list[tuple[int, int, int]]]
) -> list[list[str]]:
    """Rows with a header over two or three lines, the first row taking the others' cells.

    The first row is a header over several lines when its cells span rows ("Motor Silindir
    Hacmi" over "1-3 yaş", "4-6 yaş") or a cell spans columns that the next row names
    ("TÜR ADI" over "LATİNCE", "TÜRKÇE"). A row with a figure in it is data, and a first
    row of one cell is a caption ("Yönetmeliğin Yayımlandığı Resmî Gazete'nin").
    """
    if len(rows) < 2 or _width(rows[0]) < 2:
        return rows
    depth = max(rowspan for _, _, rowspan in spans[0])
    if depth > 1:
        extra = min(depth, 3) - 1
    else:
        named = {column for column, _, _ in spans[1]}
        wide = [(column, colspan) for column, colspan, _ in spans[0] if colspan > 1]
        extra = int(any(sum(start <= c < start + n for c in named) >= 2 for start, n in wide))
    header = list(rows[0])
    merged = 0
    for row in rows[1 : 1 + extra]:
        if any(_FIGURE.match(cell) for cell in row if cell):
            break
        header += [""] * (len(row) - len(header))
        for index, cell in enumerate(row):
            if cell:
                header[index] = f"{header[index]} {cell}".strip()
        merged += 1
    return [header, *rows[1 + merged :]] if merged else rows


_JOINED = 150
"""Longest line of a table that is kept in it (a sub-heading such as "2-Motosikletler")."""


def _cells(row: list[str]) -> list[str]:
    return [cell for cell in row if cell]


def _two_columns(run: list[list[str]]) -> bool:
    """Two columns of a header ("Tarihi", "Sayısı") and figures under it ("22/3/2012", "28241").

    Two columns of labels and values ("Kurum", "Tarım Bakanlığı") stay lines.
    """
    first = _cells(run[0])
    return (
        len(first) == 2
        and not any(char.isdigit() for cell in first for char in cell)
        and all(len(cell) <= 40 for cell in first)
        and all(len(cell) <= 80 for row in run for cell in row)
        and all(_FIGURE.match(cell) for row in run[1:] for cell in _cells(row))
    )


def _runs(rows: list[list[str]]) -> list[str | list[list[str]]]:
    """Markdown tables (lists of rows) and lines: two or more consecutive rows of two or
    more cells, one with three or more (or a two-column header and data), make a table;
    up to three short lines between parts of a table with no new header stay in it."""
    groups: list[tuple[bool, list[list[str]]]] = []
    for row in rows:
        several = _width(row) >= 2
        if groups and groups[-1][0] == several:
            groups[-1][1].append(row)
        else:
            groups.append((several, [row]))
    blocks: list[str | list[list[str]]] = []
    current: list[list[str]] | None = None

    def joins(index: int, header: list[str]) -> bool:
        """Whether lines at ``index`` sit between parts of the table under ``header``."""
        several, run = groups[index]
        following = groups[index + 1] if index + 1 < len(groups) else None
        return (
            not several
            and following is not None
            and _cells(following[1][0]) != _cells(header)
            and len(run) <= 3
            and all(len(_cells(row)[0]) <= _JOINED for row in run)
        )

    for index, (several, run) in enumerate(groups):
        if current is not None:
            if several and _cells(run[0]) != _cells(current[0]):
                current.extend(run)
                continue
            if joins(index, current[0]):
                current.extend(run)
                continue
            current = None
        wide = several and max(map(_width, run)) >= 3
        if (several and len(run) >= 2 and (wide or _two_columns(run))) or (
            wide and index + 1 < len(groups) and joins(index + 1, run[0])
        ):
            current = list(run)
            blocks.append(current)
            continue
        for row in run:
            filled = _cells(row)
            blocks.append((" " if len(filled) <= 2 else " | ").join(filled))
    return blocks


def _header_row(row: list[str]) -> list[str]:
    """A header row such as "Kanun Numarası | : | 3294" as one cell, "Kanun Numarası: 3294"."""
    filled = [cell for cell in row if cell]
    if ":" in filled[1:]:
        colon = filled.index(":", 1)
        return [" ".join(filled[:colon]) + ": " + " ".join(filled[colon + 1 :])]
    if len(filled) == 2 and filled[1].startswith(":"):
        return [filled[0].rstrip() + ": " + filled[1][1:].strip()]
    return row


def _markdown_table(rows: list[list[str]]) -> str:
    columns = [
        index
        for index in range(max(len(row) for row in rows))
        if any(index < len(row) and row[index] for row in rows)
    ]
    lines = []
    for number, row in enumerate(rows):
        cells = [row[index].replace("|", "\\|") if index < len(row) else "" for index in columns]
        lines.append("| " + " | ".join(cells) + " |")
        if number == 0:
            lines.append("|" + "---|" * len(columns))
    return "\n".join(lines)


# Quotation marks that a few pages carry in Shift JIS (``Türkiye\x81fde``): the lead
# byte 0x81 was read as a C1 control and the trail byte as a letter.
_SHIFT_JIS_QUOTES = re.compile("\x81([efgh])")
_SHIFT_JIS_QUOTE = {"e": "\u2018", "f": "\u2019", "g": "\u201c", "h": "\u201d"}


def html_to_text(html: str) -> str:
    """Paragraphs of a document page's HTML, separated by blank lines.

    Rows whose cells hold one paragraph each are data: two or more consecutive
    rows of two or more filled cells, one with three or more, make a markdown table,
    other rows a line each, their cells joined by a space (one or two cells) or
    `` | ``, and a header row with a ":" cell reads "Label: value". A row with a
    cell of several paragraphs is a layout table, which some pages wrap around their
    whole text: its paragraphs are kept as they are.
    """
    if "\x81" in html:
        html = _SHIFT_JIS_QUOTES.sub(lambda match: _SHIFT_JIS_QUOTE[match.group(1)], html)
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


_MARKS = re.compile(r"\[\d{1,3}\]|\(\d{1,3}\)|\[\*\]")


def _letters(text: str) -> str:
    """Letters and digits of a text, Turkish-lowercased, without footnote marks."""
    lowered = _MARKS.sub("", text).replace("I", "ı").replace("İ", "i").lower()
    return "".join(char for char in lowered if char.isalnum())


def _similar(first: str, second: str) -> bool:
    if first == second:
        return True
    if not first or abs(len(first) - len(second)) > max(3, len(second) // 10):
        return False
    return SequenceMatcher(None, first, second, autojunk=False).ratio() >= 0.93


_INDEX_LINE = re.compile(
    r"^(?:Bakanlık Adı|Kurum|Birim|Tebliğin Adı|Tebliğ No|R\. ?Gazete (?:Tarihi|Sayısı)|"
    r"Resm[îi] Gazete (?:Tarihi|Sayısı))(?::| |$)"
)


def strip_index_header(text: str) -> str:
    """The text without the site's index lines at its start ("Bakanlık Adı: ...").

    Older communiqués open with lines the site added (ministry, name, number,
    gazette date and issue) before the official text, which repeats them. A page
    with and without them is the same document (two keys hold some of them).
    """
    paragraphs = text.split("\n\n")
    count = 0
    while count < min(len(paragraphs), 10) and _INDEX_LINE.match(paragraphs[count]):
        count += 1
    if count < 2:
        return text
    return "\n\n".join(paragraphs[count:])


_LINK_ONLY = re.compile(r"tıklayınız|tıklayın", re.IGNORECASE)
_TYPE_LINE = re.compile(
    r"^(?:[A-ZÇĞİÖŞÜ]+ ){0,2}(?:YÖNETMELİĞİ|YÖNETMELİK|KANUNU|KANUN|TEBLİĞİ|TEBLİĞ|TÜZÜĞÜ|TÜZÜK)"
    r"(?: ?(?:\[\d{1,3}\]|\(\d{1,3}\)|\*))*$"
)
"""A line that ends a title: "YÖNETMELİĞİ", "VE SINAV YÖNETMELİĞİ[1]"."""


def split_title(title: str | None, text: str, most: int = 12) -> tuple[str | None, str]:
    """The document's title and its text without the opening paragraphs that are the title.

    Pages write the title over several lines, with footnote marks, other case or
    a typo ("HAKKlNDA"); the paragraphs are removed when their letters together
    match the title's closely. Where the page's title is the listed one with a
    few more words ("... MERKEZİ" on the list, "... MERKEZİ YÖNETMELİĞİ" on the
    page), the page's is returned. The release writes the title once, as ``# title``.
    """
    target = _letters(title or "")
    if not target:
        return title, text
    slack = max(3, len(target) // 10)
    paragraphs = text.split("\n\n")
    letters = ""
    for count, paragraph in enumerate(paragraphs[:most], start=1):
        letters += _letters(paragraph)
        if _similar(letters, target):
            while count < len(paragraphs):  # the closest match, if a further line still fits
                longer = letters + _letters(paragraphs[count])
                if not (
                    _similar(longer, target)
                    and abs(len(longer) - len(target)) < abs(len(letters) - len(target))
                ):
                    break
                letters, count = longer, count + 1
            if count < len(paragraphs) and _TYPE_LINE.match(paragraphs[count]):
                opening = " ".join(paragraphs[: count + 1])  # "... MERKEZİ" / "YÖNETMELİĞİ"
                return _clean(_MARKS.sub("", opening)), "\n\n".join(paragraphs[count + 1 :])
            return title, "\n\n".join(paragraphs[count:])
        if len(letters) > len(target) + slack:
            head = paragraphs[:count]
            if (
                len(letters) - len(target) <= 60
                and _similar(letters[: len(target)], target)
                and all(part == part.upper() for part in head)
                and not _LINK_ONLY.search(head[-1])
            ):
                return _clean(_MARKS.sub("", " ".join(head))), "\n\n".join(paragraphs[count:])
            break
    return title, text


def strip_title(title: str | None, text: str) -> str:
    """The text without the opening paragraphs that are the title (``split_title``)."""
    return split_title(title, text)[1]


_MONTHS = "Ocak|Şubat|Mart|Nisan|Mayıs|Haziran|Temmuz|Ağustos|Eylül|Ekim|Kasım|Aralık"
_DAYS = "PAZARTESİ|SALI|ÇARŞAMBA|PERŞEMBE|CUMA|CUMARTESİ|PAZAR"
_LETTERHEAD = re.compile(
    rf"\d{{1,2}} (?:{_MONTHS}) \d{{4}}(?: (?:{_DAYS}))?(?: ?[\u2013-] ?Sayı ?: ?\d+)?|"
    r"\(\d?\.? ?Mükerrer\)|"
    r"RESM[ÎI] GAZETE|Resm[îi] Gazete Sayı ?: ?\d+(?: \(\d?\.? ?Mükerrer\))?|"
    r"Sayfa ?: ?\d+|Sayı ?: ?\d+|GENELGE(?: \d{4}/\d+)?|Cumhurbaşkanlığından ?:|"
    r"Konu ?:.*?(?=GENELGE \d{4}/\d+|$)|"
    r"(?:[A-ZÇĞİÖŞÜ][a-zçğıöşü]+ ){1,2}[A-ZÇĞİÖŞÜ]{2,} (?=CUMHURBAŞKANI)|CUMHURBAŞKANI|"
    r"\bEK(?:LER)? ?: ?.{0,160}$|\bEk ?: ?.{0,160}$|Yönetmelik Adı ?[\u2013-] ?\d+|Tebliğ olunur\.?"
)
"""The parts of a circular's letterhead and signature, and of gazette page headers."""
_NOT_BODY = re.compile(
    r"^(?:[-_*•—\s]+|\[\d{1,3}\] .*|\(\*\) .*|\* .*|Duyurulur\.?)$|"
    r"^\(?Bu [Yy]önetmelik.{0,200}iptal edil|Danıştay.{0,200}iptal edil"
)
"""Rules, footnotes ("[1] ..."), and notes that the document was annulled."""


def _is_header_line(paragraph: str) -> bool:
    if ":" not in paragraph or len(paragraph) > 160 or paragraph.startswith("|"):
        return False
    label = paragraph.split(":", 1)[0]
    return len(label.split()) <= 6 and not any(char.isdigit() for char in label)


def body_length(title: str | None, text: str) -> int:
    """Characters of the text after its title, header lines and boilerplate.

    A page that holds only its title and header ("Kanun Numarası: ..."), a link
    to its PDF ("Metni görmek için tıklayınız"), a note that it was annulled,
    or a circular's letterhead and signature has a body length near zero.
    """
    length = 0
    for paragraph in strip_title(title, text).split("\n\n"):
        paragraph = _clean(_LETTERHEAD.sub(" ", paragraph))
        if (
            not paragraph
            or _NOT_BODY.search(paragraph)
            or _is_header_line(paragraph)
            or _is_signature_line(paragraph)
            or (len(paragraph) < 300 and _LINK_ONLY.search(paragraph))
        ):
            continue
        length += len(paragraph)
    return length


_ORDINAL = re.compile(r"\d+ ?(?:inci|ıncı|uncu|üncü|nci|ncı|ncu|ncü|ci|cı|cu|cü)\b")


_ITEM_LABEL = re.compile(r"[a-zçğıöşü]{1,3}[).\-]\s")
_CONNECTOR = re.compile(r"\b(?:ve|veya|ile|ya da|yahut|ila|için|olan|olarak|gibi|kadar|dair|ait)$")


_BARE_NUMBER = re.compile(r"\d{1,3}\.")


def _join_cell(paragraphs: list[str]) -> str:
    """One line for a table cell that lists several items: the items are joined with
    "; ", but a line that goes on from the one before it is joined with a space. A
    line goes on when the line before ends with a comma or a joining word ("16 ve /
    yukarı yaş"), when this one starts with an ordinal ("789 Sayılı Kanunun / 5 inci
    maddesi"), or when the line before has three words or more and no closing
    punctuation and this one starts with a small letter that is not an item label
    like "b)" ("63 üncü / maddeler"). A list of short lowercase names ("adipiplon /
    agatolimod / alacizumab pegol") keeps its "; ", and so does an item that repeats
    the one before it: lists of dates and "-" columns repeat on purpose. A line next to
    a "/" is joined without a space ("Tuğg./ / Tuğa." is "Tuğg./Tuğa.", "MW/ / Hz" is
    "MW/Hz"; "sahası / / Field" keeps its spaces), and a bare number ("2.") goes with
    the line after it ("2. Dönem")."""
    text = ""
    previous = ""
    for paragraph in paragraphs:
        if not text:
            text = paragraph
        elif previous.endswith("/") or paragraph.startswith("/"):
            spaced = previous.endswith(" /") or paragraph.startswith("/ ")
            text = f"{text} {paragraph}" if spaced else f"{text}{paragraph}"
        elif (
            _BARE_NUMBER.fullmatch(previous)
            or previous.endswith((",", ";"))
            or _CONNECTOR.search(previous)
            or _ORDINAL.match(paragraph)
            or (
                not previous.endswith((".", ":", "!", "?", ")"))
                and len(previous.split()) >= 3
                and paragraph[:1].islower()
                and not _ITEM_LABEL.match(paragraph)
            )
        ):
            text = f"{text} {paragraph}"
        else:
            text = f"{text}; {paragraph}"
        previous = paragraph
    return text


_LINK_LINE = re.compile(r"\btıklayın(?:ız)?\b[\s.:!)]*$")
_RULE_LINE = re.compile(r"^[\s.\-=]*_{3,}[\s._\-=]*$")
_GLUED_MARK = re.compile(r"(\[\d{1,3}\])(?=[A-Za-zÇĞİÖŞÜçğıöşüâîû\d(])")
_UNIT_SUFFIX = re.compile(
    r"(?<![a-zA-ZçğıöşüÇĞİÖŞÜâîû])((?:m|cm|mm|km|dm|Nm|nm|M|CM|MM|KM)[²³⁴]) "
    r"(?=(?:e|a|ye|ya|yi|yı|den|dan|ten|tan|lik|lık|luk|lük|si|sı|dir|dır)"
    r"(?![\wçğıöşüâîû]))"
)
"""A space between a unit's superscript and the case suffix that belongs to it: pages
write "cm<sup>3 </sup>e kadar" and "m<sup>2</sup> den büyük" for "cm³e kadar", "m²den"."""


def _lower(text: str) -> str:
    """Lowercase with the Turkish dotted and dotless i."""
    return text.replace("I", "ı").replace("İ", "i").lower()


def tidy_text(text: str) -> str:
    """Drop the lines of a page that are not text, and space glued footnote marks.

    Dropped: a short line that only links to an annex or a page ("Ekleri için
    tıklayınız", "Devamı İçin Tıklayınız"), whose link is not kept, and a line of
    underscores that separates the footnotes. A footnote mark glued to the next
    word gets a space: "[5]23/7/2006 tarihli" becomes "[5] 23/7/2006 tarihli". A
    case suffix after a unit loses the space before it: "1600 cm³ e kadar" becomes
    "1600 cm³e kadar" (``_UNIT_SUFFIX``); "m² ve" and "m² de" (also) keep theirs.
    """
    paragraphs = [
        paragraph
        for paragraph in text.split("\n\n")
        if not _RULE_LINE.match(paragraph)
        and not (len(paragraph) <= _JOINED and _LINK_LINE.search(_lower(paragraph)))
    ]
    return _UNIT_SUFFIX.sub(r"\1", _GLUED_MARK.sub(r"\1 ", "\n\n".join(paragraphs)))


def letter_share(text: str) -> float:
    """Share of letters among the non-space characters (a broken PDF font yields symbols)."""
    visible = [char for char in text if not char.isspace()]
    return sum(char.isalpha() for char in visible) / len(visible) if visible else 0.0


MIXED_GAZETTE = "—— • ——"
"""The separator between documents on an Official Gazette page; a PDF with it holds others' text."""
