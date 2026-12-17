"""Wikitext tables to Markdown, with the output of common cell templates.

The search text of a CirrusSearch record has no tables, so tables come from the
wikitext. Cells are rendered from their wikitext: links to their text, tags to
their contents; references, comments, files and categories are removed.
Templates are not expanded by MediaWiki here, so ``TEMPLATES`` reproduces the
visible output of the templates found most often in Turkish Wikipedia table
cells (dates, ages, sortable names, small/centred text, ...). Other templates
are removed. Row and column spans are resolved: a cell that spans rows is
repeated in each of them; one that spans columns leaves the other columns empty.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import mwparserfromhell
from mwparserfromhell.nodes import Comment, ExternalLink, Tag, Template, Text, Wikilink
from mwparserfromhell.wikicode import Wikicode

MAX_SPAN = 50
"""Row and column spans are capped, so a broken attribute cannot blow up a table."""

_MEDIA_OR_CATEGORY = re.compile(
    r"^\s*:?\s*(dosya|file|resim|image|kategori|category|ortam|media)\s*:", re.IGNORECASE
)
_REMOVED_TAGS = frozenset({"ref", "references", "templatestyles", "indicator", "gallery"})
_SPACES = re.compile(r"\s+")
_ICON_START, _ICON_END = "\ue010", "\ue011"
_ICON = re.compile(f"{_ICON_START}([^{_ICON_END}]*){_ICON_END}")
_COUNTRY_CODE = re.compile(r"[A-Z]{3}")
# Layout tags that the wikitext left unclosed or unmatched, which the parser keeps as text.
_STRAY_TAG = re.compile(
    r"</?(?:span|font|div|small|big|center|abbr|p|tr|td|th|tbody)\b[^<>]*>", re.IGNORECASE
)
_ISO_DATE = re.compile(r"^(-?\d{1,4})-(\d{1,2})(?:-(\d{1,2}))?$")
_MONTHS = (
    "Ocak",
    "Şubat",
    "Mart",
    "Nisan",
    "Mayıs",
    "Haziran",
    "Temmuz",
    "Ağustos",
    "Eylül",
    "Ekim",
    "Kasım",
    "Aralık",
)
_ENGLISH_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_MONTH_NUMBERS = {
    **{name.lower(): number for number, name in enumerate(_MONTHS, start=1)},
    **{name: number for number, name in enumerate(_ENGLISH_MONTHS, start=1)},
    **{name[:3]: number for number, name in enumerate(_ENGLISH_MONTHS, start=1)},
}


@dataclass(frozen=True, slots=True)
class Args:
    """A template's arguments, as raw wikitext."""

    positional: tuple[str, ...]
    named: dict[str, str]

    def get(self, *keys: int | str, default: str = "") -> str:
        """The first non-empty argument among ``keys`` (1-based positions or names)."""
        for key in keys:
            if isinstance(key, int):
                value = self.positional[key - 1] if 0 < key <= len(self.positional) else ""
            else:
                value = self.named.get(key, "")
            if value.strip():
                return value.strip()
        return default


Resolver = Callable[[Args], str]
"""Returns the template's visible output as wikitext ("" for none)."""


def _args(template: Template) -> Args:
    positional: list[str] = []
    named: dict[str, str] = {}
    for param in template.params:
        name = str(param.name).strip()
        if param.showkey:
            named[name] = str(param.value)
        else:
            positional.append(str(param.value))
    return Args(tuple(positional), named)


def _month(value: str) -> int | None:
    value = value.strip()
    if value.isdigit():
        number = int(value)
        return number if 1 <= number <= 12 else None
    return _MONTH_NUMBERS.get(value.lower().rstrip("."))


def _format_date(year: str, month: int | None, day: str) -> str:
    parts = []
    if month is not None and day.strip().isdigit():
        parts.append(str(int(day)))
    if month is not None:
        parts.append(_MONTHS[month - 1])
    parts.append(year.strip())
    return " ".join(parts)


def _sortable_date(args: Args) -> str:
    """``dts``/``stit``: a date such as "20 Nisan 1889"."""
    first = args.get(1)
    if len([value for value in args.positional if value.strip()]) == 1:
        match = _ISO_DATE.match(first)
        if match:
            month = int(match.group(2))
            return _format_date(
                match.group(1), month if 1 <= month <= 12 else None, match.group(3) or ""
            )
        words = first.replace(",", " ").split()
        months = [_month(word) for word in words]
        if any(months) and any(
            word.lstrip("-").isdigit() and len(word.lstrip("-")) >= 3 for word in words
        ):
            month = next(number for number in months if number)
            year = next(
                word for word in words if word.lstrip("-").isdigit() and len(word.lstrip("-")) >= 3
            )
            day = next((word for word in words if word.isdigit() and len(word) <= 2), "")
            return _format_date(year, month, day)
        return first
    return _format_date(first, _month(args.get(2)), args.get(3))


def _age_years_days(args: Args) -> str:
    """``ayd``: the age between two dates in years and days, e.g. "56 yıl, 10 gün"."""
    try:
        numbers = [int(args.get(position)) for position in range(1, 7)]
        start, end = date(*numbers[:3]), date(*numbers[3:])
    except (ValueError, TypeError):
        return ""  # an age "until today" would depend on the processing date
    years = end.year - start.year - ((end.month, end.day) < (start.month, start.day))
    if years < 0:
        return ""
    try:
        anniversary = start.replace(year=start.year + years)
    except ValueError:  # 29 February in a common year
        anniversary = date(start.year + years, 3, 1)
    return f"{years} yıl, {(end - anniversary).days} gün"


def _first(args: Args) -> str:
    return args.get(1)


def _second_or_first(args: Args) -> str:
    return args.get(2, 1)


def _sort_name(args: Args) -> str:
    return f"{args.get(1, 'first')} {args.get(2, 'last')}".strip()


def _ranking(args: Args) -> str:
    """``sıralama``: its second argument (often only a medal icon), else the first."""
    return args.get(2, 1)


def _country(args: Args) -> str:
    return args.get("name", 1)


_RANGE_WORDS = frozenset({"-", "\u2013", "to", "ile", "x", "\u00d7", "and", "ve", "or", "veya"})


def _convert(args: Args) -> str:
    """``convert``/``dönüştürme``: the value and unit as written, without the conversion."""
    value, second = args.get(1), args.get(2)
    if second in _RANGE_WORDS:
        return f"{value}\u2013{args.get(3)} {args.get(4)}".strip()
    return f"{value} {second}".strip()


def _athlete(args: Args) -> str:
    """``bayraksporcu``/``flagIOCathlete``: a flag, the name and the country code."""
    name, code = args.get(1), args.get(2)
    return f"{name} ({code})" if name and code else name or code


def _icon(args: Args) -> str:
    """A flag icon: its country code, kept only if the cell has no other text."""
    code = args.get(1)
    return f"{_ICON_START}{code}{_ICON_END}" if code else ""


def _date_first(args: Args) -> str:
    """``tarih``: a date written as its first argument; the rest is the format."""
    return _sortable_date(Args((args.get(1),), {}))


def _joined(args: Args) -> str:
    return ", ".join(value.strip() for value in args.positional if value.strip())


def _items(args: Args) -> str:
    """``daraltılabilir liste``/``collapsible list``: the items, without the title."""
    return "; ".join(value.strip() for value in args.positional if value.strip())


_TURKISH_NUMBER = re.compile(r"^\d{1,3}(?:\.\d{3})+(?:,\d+)?$|^\d+(?:,\d+)?$")


def _number(text: str) -> float | None:
    """A number written the Turkish way (``1.314``, ``29,4``) or the English way."""
    text = text.strip().replace("\u00a0", "").replace(" ", "")
    if _TURKISH_NUMBER.match(text):
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _percentage(args: Args) -> str:
    """``yüzde``/``percentage``: the first number as a share of the second, with the
    given number of decimals, written the Turkish way (``%36,80``)."""
    part, whole = _number(args.get(1)), _number(args.get(2))
    if part is None or not whole:
        return ""
    decimals = args.get(3).strip()
    places = int(decimals) if decimals.isdigit() and int(decimals) <= 6 else 0
    return "%" + f"{100 * part / whole:.{places}f}".replace(".", ",")


def _fixed(text: str) -> Resolver:
    return lambda args: text


def _nothing(args: Args) -> str:
    return ""


TEMPLATES: dict[str, Resolver] = {
    # dates and ages
    "dts": _sortable_date,
    "stit": _sortable_date,
    "sıralanabilir tablo için tarih": _sortable_date,
    "ayd": _age_years_days,
    "yıl ve gün cinsinden yaşı": _age_years_days,
    # names and sort keys
    "ad sırala": _sort_name,
    "sortname": _sort_name,
    "sort": _second_or_first,
    "sırala": _second_or_first,
    "sıralama": _ranking,
    "nts": _first,
    # text wrappers
    "küçük": _first,
    "small": _first,
    "ortala": _first,
    "center": _first,
    "nowrap": _first,
    "kısaltma": _first,
    "abbr": _first,
    "dil": _second_or_first,
    "lang": _second_or_first,
    "ill": _first,
    "ipa": _second_or_first,
    "ufa": _first,
    "de": _first,  # Wikibooks: German text in the language courses
    "ipa link": _first,
    "ipaslink": _first,
    "ipablink": _first,
    "escyıl": _first,
    # measurements
    "convert": _convert,
    "dönüştürme": _convert,
    "çevir": _convert,
    # flags with a country name
    "bayrak": _country,
    "bayrakülke": _country,
    "flag": _country,
    "esc": _first,
    "kayma": _first,
    "bb-büyük": _country,
    # flags with a country code only: the code is the text that is left
    **dict.fromkeys(("fb", "fbk", "fbw", "bb", "mff", "flagioc", "bayrakioc", "flagteam"), _first),
    "fbu": _second_or_first,
    # athletes: name and country code
    **dict.fromkeys(
        (
            "bayraksporcu",
            "flagiocathlete",
            "flagathlete",
            "bayrakiocsporcu",
            "bayrakiocmadalyalistesi",
            "biocm",
            "bioc2m",
            "bioc2s",
        ),
        _athlete,
    ),
    # more text wrappers and values
    "sup": _first,
    "değer": _first,
    "val": _first,
    "rekor": _first,
    "unicode": _first,
    "yaklaşık": _first,
    "dikey başlık": _first,
    "vert header": _first,
    "harf çevirisi": _second_or_first,
    "diller arası bağlantı": _first,
    "ödül kategorisi": _second_or_first,
    "yatay liste": _joined,
    "daraltılabilir liste": _items,
    "collapsible list": _items,
    "yüzde": _percentage,
    "percentage": _percentage,
    "ya": lambda args: args.get("text", 1),
    "evet2": lambda args: args.get(1, default="Evet"),
    "başlangıç tarihi": _sortable_date,
    "tarih": _date_first,
    "yıl ve güne göre yaş": _age_years_days,
    # fixed text
    "·": _fixed("·"),
    "!": _fixed("|"),
    "n/a": lambda args: args.get(1, default="-"),
    "na": lambda args: args.get(1, default="-"),
    "tabletba": _fixed("Belirlenecek"),
    "evet": _fixed("Evet"),
    "hayır": _fixed("Hayır"),
    "tik": _fixed("\u2713"),
    "artış": _fixed("\u2191"),
    "azalış": _fixed("\u2193"),
    "sabit": _fixed("="),
    "altın1": _fixed("1"),
    "gümüş2": _fixed("2"),
    "bronz3": _fixed("3"),
    "gold medal": _fixed("Altın"),
    "silver medal": _fixed("Gümüş"),
    "bronze medal": _fixed("Bronz"),
    "kazandı": _fixed("Kazandı"),
    "won": _fixed("Kazandı"),
    "adaylık": _fixed("Adaylık"),
    "nom": _fixed("Adaylık"),
    # icons and notes without text
    "bayraksimge": _icon,
    "flagicon": _icon,
    "ffsimge": _icon,
    # sort keys that are not shown
    "hs": _nothing,
    "ntsh": _nothing,
    "0": _nothing,
    "efn": _nothing,
    "not": _nothing,
}
"""Template name (lower case, spaces for underscores) -> resolver."""


def template_key(name: str) -> str:
    return _SPACES.sub(" ", name.replace("_", " ")).strip().lower()


_EDGE = "\x00"
_EDGE_BEFORE_PUNCTUATION = re.compile(r"\x00+(?=[,;:.!?)\]])|(?<=[(\[])\x00+")


def render_cell(code: Wikicode) -> str:
    """Plain text of a table cell's wikitext, on one line."""
    _render(code)
    text = _STRAY_TAG.sub(" ", str(code.strip_code(normalize=True, collapse=True)))
    # A template's text is set off by spaces, except before punctuation ("/a/, /e/").
    text = _EDGE_BEFORE_PUNCTUATION.sub("", text).replace(_EDGE, " ")
    if _ICON_START in text:
        # A flag icon alone in its cell stands for the country: its code is kept then.
        alone = not any(char.isalnum() for char in _ICON.sub("", text))
        text = _ICON.sub(r"\1" if alone else "", text)
    return _SPACES.sub(" ", text).strip()


def _render(code: Wikicode, depth: int = 0) -> None:
    for node in list(code.nodes):
        if isinstance(node, Template):
            name = str(node.name).strip()
            resolver = TEMPLATES.get(template_key(name))
            output = resolver(_args(node)) if resolver is not None and depth < 5 else ""
            if resolver is None and not node.params and _COUNTRY_CODE.fullmatch(name):
                output = name  # ``{{TUR}}``: a flag and the country
            inner = mwparserfromhell.parse(output)
            _render(inner, depth + 1)
            code.replace(
                node,
                Text(f"{_EDGE}{inner.strip_code(normalize=True, collapse=True)}{_EDGE}"),
                recursive=False,
            )
        elif isinstance(node, Comment):
            code.remove(node, recursive=False)
        elif isinstance(node, Tag):
            tag = str(node.tag).strip().lower()
            if tag in _REMOVED_TAGS or tag == "table" or _hidden(node):
                code.remove(node, recursive=False)
            elif tag == "br":
                code.replace(node, Text(" "), recursive=False)
            elif node.contents is not None:
                _render(node.contents, depth)
        elif isinstance(node, Wikilink):
            if _MEDIA_OR_CATEGORY.match(str(node.title)):
                code.remove(node, recursive=False)
            elif node.text is not None:
                _render(node.text, depth)
        elif isinstance(node, ExternalLink) and node.title is not None:
            _render(node.title, depth)


_HIDDEN_STYLE = re.compile(r"display\s*:\s*none", re.IGNORECASE)


def _hidden(tag: Tag) -> bool:
    """A tag the page does not show: a sort key such as ``<span style="display:none">
    01.0</span>`` or ``<span class="sortkey">``, which reads as part of the cell otherwise."""
    if tag.has("style") and _HIDDEN_STYLE.search(str(tag.get("style").value)):
        return True
    return tag.has("class") and "sortkey" in str(tag.get("class").value).split()


_ATTRIBUTE = (
    r"""(?:colspan|rowspan|style|class|align|valign|bgcolor|width|scope)\s*=\s*"""
    r"""(?:"[^"]*"|'[^']*'|[^\s"'|]+)"""
)
_ATTRIBUTES_ONLY = re.compile(rf"^\s*\|?\s*(?:{_ATTRIBUTE}\s*)+\|?\s*$", re.IGNORECASE)
_ATTRIBUTES_FIRST = re.compile(rf"^\s*((?:{_ATTRIBUTE}\s+)+)(?=\S)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class _Cell:
    text: str
    colspan: int
    rowspan: int
    items: tuple[str, ...] = ()
    """The cell's list items, when it holds a list (``*`` or ``#`` lines)."""
    lead: str = ""
    """The cell's text before its list, such as a label ("Şehirler")."""
    header: bool = False
    """A heading cell (``!``)."""


_LIST_ITEM_LINE = re.compile(r"^[ \t]*[*#]+[ \t]*(.*\S)", re.MULTILINE)
MAX_LEAD = 80
"""A cell's text before its list is kept as a label only up to this many characters."""
_NOT_A_LABEL = re.compile(
    r"[|{}<>=]"  # markup the cell renderer left: a nested table, template arguments
    r"|taslaktır|is a stub|hakkında bir maddedir|Vikipedi'yi geliştirerek",  # stub notices
    re.IGNORECASE,
)


def _label(raw: str) -> str:
    """The text before a cell's list, when it reads as a short label ("Şehirler")."""
    text = render_cell(mwparserfromhell.parse(raw)).strip()
    if len(text) > MAX_LEAD or "\n" in text or _NOT_A_LABEL.search(text):
        return ""
    return text


def _span(tag: Tag, name: str) -> int:
    for attribute in tag.attributes:
        if str(attribute.name).strip().lower() == name:
            match = re.search(r"\d+", str(attribute.value or ""))
            return max(1, min(MAX_SPAN, int(match.group()))) if match else 1
    return 1


def _cell(tag: Tag) -> _Cell:
    raw = str(tag.contents) if tag.contents is not None else ""
    found = _LIST_ITEM_LINE.findall(raw)
    items = tuple(
        item for item in (render_cell(mwparserfromhell.parse(line)) for line in found) if item
    )
    first = _LIST_ITEM_LINE.search(raw)
    lead = _label(raw[: first.start()]) if first else ""
    if len(items) < 2:
        items, lead = (), ""
    text = render_cell(tag.contents) if tag.contents is not None else ""
    colspan, rowspan = _span(tag, "colspan"), _span(tag, "rowspan")
    if _ATTRIBUTES_ONLY.match(text):
        # ``| colspan="3" {{N/A}}``: a template gives the ``|`` that ends the attributes,
        # so they are read as the cell's text.
        colspan = max(colspan, _attribute_span(text, "colspan"))
        rowspan = max(rowspan, _attribute_span(text, "rowspan"))
        text = ""
    elif (attributes := _ATTRIBUTES_FIRST.match(text)) and not tag.attributes:
        # ``|colspan=2 align=center {{N/A|Adaylıktan çekildi}}``: the same with a text.
        colspan = max(colspan, _attribute_span(attributes.group(1), "colspan"))
        rowspan = max(rowspan, _attribute_span(attributes.group(1), "rowspan"))
        text = text[attributes.end() :]
    header = str(tag.tag).lower() == "th"
    return _Cell(text.replace("|", "\\|"), colspan, rowspan, items, lead, header)


def _attribute_span(text: str, name: str) -> int:
    match = re.search(rf"\b{name}\s*=\s*[\"']?(\d+)", text, re.IGNORECASE)
    return max(1, min(MAX_SPAN, int(match.group(1)))) if match else 1


def _is_cell(node: object) -> bool:
    return isinstance(node, Tag) and str(node.tag).lower() in ("td", "th") and not _is_caption(node)


def _is_caption(node: object) -> bool:
    """``|+ caption``: mwparserfromhell reads it as a ``|`` cell whose text starts with
    "+", or whose first attribute does (``|+ style="..." | caption``)."""
    if not isinstance(node, Tag):
        return False
    if str(node.tag).lower() == "caption":
        return True
    return node.wiki_markup == "|" and str(node).startswith("|+")


def _caption(node: Tag) -> str:
    text = str(node.contents or "")
    return render_cell(mwparserfromhell.parse(text[1:] if text.startswith("+") else text))


def table_to_markdown(table: Tag) -> str:
    """A wikitext table as Markdown (caption first, as a line of its own).

    A table with a single cell is a layout box: its text is returned as is.
    """
    caption = ""
    rows: list[list[_Cell]] = []
    implicit: list[_Cell] = []  # cells before the first row mark belong to a row too
    for node in table.contents.nodes if table.contents is not None else ():
        if not isinstance(node, Tag):
            continue
        if _is_caption(node):
            caption = _caption(node)
        elif _is_cell(node):
            implicit.append(_cell(node))
        elif str(node.tag).lower() == "tr":
            if implicit:
                rows.append(implicit)
                implicit = []
            cells = []
            for child in node.contents.nodes if node.contents is not None else ():
                if _is_caption(child) and isinstance(child, Tag):
                    caption = _caption(child)
                elif _is_cell(child) and isinstance(child, Tag):
                    cells.append(_cell(child))
            if cells:
                rows.append(cells)
    if implicit:
        rows.append(implicit)
    if len(rows) == 1 and any(cell.items for cell in rows[0]):
        # A row of columns that hold lists (a layout table): the lists, one after another.
        parts = [caption] if caption else []
        for cell in rows[0]:
            if cell.items:
                items = "\n".join(f"- {item}" for item in cell.items)
                parts.append(f"{cell.lead}\n\n{items}" if cell.lead else items)
            elif cell.text:
                parts.append(cell.text)
        return "\n\n".join(parts)
    # Rows of empty cells above the table (a coloured bar over the heading) are not rows.
    while rows and not any(cell.text.strip() or cell.rowspan > 1 for cell in rows[0]):
        rows = rows[1:]
    before, rows, after = _outside_rows(rows)
    if (
        len(rows) > 2
        and len(rows[0]) == 1
        and rows[0][0].header
        and rows[0][0].colspan > 1
        and all(cell.header for cell in rows[1])
    ):
        # A title across the whole table ("Japonya" over "Yıl | Maç | Gol") is a line above it.
        before = [*before, _plain(rows[0][0])]
        rows = rows[1:]
    grid = _grid(rows)
    if not grid:
        return "\n\n".join(part for part in (caption, *before, *after) if part)
    width = max(len(row) for row in grid)
    if len(grid) == 1 and width == 1:
        return "\n\n".join(part for part in (caption, *before, grid[0][0], *after) if part)
    headings = 0
    while (
        headings < min(len(rows), 3)
        and len(rows[headings]) > 1
        and all(cell.header for cell in rows[headings])
    ):
        headings += 1
    spans = any(cell.colspan > 1 or cell.rowspan > 1 for cell in rows[0])
    if 2 <= headings < len(grid) and spans:
        # A heading over two or three rows ("Adaylık" over "Parti", "Aday") is one row.
        # A cell that spans rows sits in each of them, so it is named once.
        merged = []
        for c in range(width):
            pieces: list[str] = []
            for row in grid[:headings]:
                if c < len(row) and row[c] and (not pieces or pieces[-1] != row[c]):
                    pieces.append(row[c])
            merged.append(" ".join(pieces))
        grid = [merged, *grid[headings:]]
    lines = [caption] if caption and not before else []
    for index, row in enumerate(grid):
        padded = row + [""] * (width - len(row))
        lines.append("| " + " | ".join(padded) + " |")
        if index == 0:
            lines.append("|" + "---|" * width)
    above = [caption, *before] if before else []
    return "\n\n".join(part for part in (*above, "\n".join(lines), *after) if part)


def _plain(cell: _Cell) -> str:
    return cell.text.replace("\\|", "|").strip()


_NOTE_ROW = re.compile(r"[^:|\n]{2,40}:\s*\S")
"""A row across the table that labels a note: "Kaynak: YerelNET", "Seçilen Başkan: ..."."""


def _outside_rows(rows: list[list[_Cell]]) -> tuple[list[str], list[list[_Cell]], list[str]]:
    """Rows that are not part of the table's grid: lines before it and after it.

    Before: rows of cells above the table's heading row ("Toplam seçmen sayısı",
    "Toplam sandık sayısı" over their figures, above "Parti | Aday | Oy"). Two such
    rows become one line of labels and values. After: rows at the end with one cell
    across the table that is a labelled note ("Kaynak: YerelNET", "Seçilen Başkan: ...").
    """
    before: list[str] = []
    heading = next(
        (i for i, row in enumerate(rows[:4]) if len(row) >= 2 and all(c.header for c in row)),
        None,
    )
    # A one-cell heading row right above the heading row ("Sonuçlar") titles the table.
    titles = [row for row in rows[:heading] if len(row) == 1 and row[0].header] if heading else []
    top = [row for row in rows[:heading] if row not in titles] if heading else []
    if heading and top and not any(cell.header for row in top for cell in row):
        labels, values = [*top, []][:2]
        if len(top) == 2 and len(labels) == len(values) and all(map(_plain, labels)):
            before.append(
                "; ".join(f"{_plain(a)}: {_plain(b)}" for a, b in zip(labels, values, strict=True))
            )
        else:
            before.extend(" ".join(_plain(c) for c in row if _plain(c)) for row in top)
        before.extend(_plain(row[0]) for row in titles)
        rows = rows[heading:]
    after: list[str] = []
    while (
        len(rows) > 2
        and len(rows[-1]) == 1
        and rows[-1][0].colspan >= 2
        and _NOTE_ROW.match(_plain(rows[-1][0]))
    ):
        after.insert(0, _plain(rows[-1][0]))
        rows = rows[:-1]
    return [line for line in before if line], rows, [line for line in after if line]


def _grid(rows: list[list[_Cell]]) -> list[list[str]]:
    placed: dict[tuple[int, int], str] = {}
    spanned: dict[tuple[int, int], int] = {}  # a cell covered by a colspan -> its first column
    for row_index, cells in enumerate(rows):
        column = 0
        for cell in cells:
            while (row_index, column) in placed:
                column += 1
            for down in range(cell.rowspan):
                for across in range(cell.colspan):
                    placed[(row_index + down, column + across)] = cell.text if across == 0 else ""
                    if across:
                        spanned[(row_index + down, column + across)] = column
            column += cell.colspan
    if not placed:
        return []
    height = len(rows)  # spans past the last row are ignored
    width = 1 + max(column for _, column in placed)
    indexes = [
        row for row in range(height) if any(placed.get((row, column)) for column in range(width))
    ]
    grid = [[placed.get((row, column), "") for column in range(width)] for row in indexes]
    # A column with only its heading filled (its cells were icons or other templates
    # with no text) says nothing once there are rows below the heading. Nor does one
    # whose only text is in cells that span into the next columns (a colour bar under
    # "Kıs." in election tables): that text moves to the first of those columns that
    # is kept and empty, or the column stays.
    first = 1 if len(grid) >= 3 else 0

    def counts(row: int, column: int) -> bool:
        if not grid[row][column]:
            return False
        return not any(
            spanned.get((indexes[row], other)) == column for other in range(column + 1, width)
        )

    kept = [c for c in range(width) if any(counts(r, c) for r in range(first, len(grid)))]
    moves: list[tuple[int, int, int]] = []
    for column in range(width):
        if column in kept:
            continue
        for row in range(len(grid)):
            if not grid[row][column]:
                continue
            over = [
                c
                for c in kept
                if spanned.get((indexes[row], c)) == column
                and not grid[row][c]
                and (row, c) not in {(r, t) for r, _, t in moves}
            ]
            if over:
                moves.append((row, column, over[0]))
            elif row >= first:
                kept.append(column)
                break
    kept.sort()
    for row, column, target in moves:
        if column not in kept:
            grid[row][target] = grid[row][column]
    return [[row[column] for column in kept] for row in grid]
