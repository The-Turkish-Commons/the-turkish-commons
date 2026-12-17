"""Mevzuat table fixes from the seventh review of v0.1-dev3.

Each case is invented HTML with the shape of a page the review found.
"""

from __future__ import annotations

from the_turkish_commons.core.mevzuat import html_to_text


def _cell(text: str, width: float, colspan: int = 1) -> str:
    span = f' colspan="{colspan}"' if colspan > 1 else ""
    return f'<td{span} style="width:{width}pt"><p>{text}</p></td>'


def test_columns_follow_the_cells_left_edges() -> None:
    # A word processor's table: the header splits "TÜR ADI" over two columns, a data row
    # gives its name cells other spans, so the grid columns of one column differ by row.
    header = (
        "<tr>" + _cell("FAMİLYASI", 60) + _cell("TÜR ADI", 120, 2) + _cell("TARİH", 50) + "</tr>"
    )
    names = (
        "<tr>"
        + _cell("", 60)
        + _cell("LATİNCE", 60)
        + _cell("TÜRKÇE", 60)
        + _cell("", 50)
        + "</tr>"
    )
    data = (
        "<tr>"
        + _cell("Gramineae", 60)
        + _cell("Triticum aestivum", 30)
        + _cell("", 30)
        + _cell("Ekmeklik Buğday", 60)
        + _cell("09.10.2003", 50)
        + "</tr>"
    )
    more = (
        "<tr>"
        + _cell("Rutaceae", 60)
        + _cell("Citrus limon", 60)
        + _cell("Limon", 60)
        + _cell("02.09.2004", 50)
        + "</tr>"
    )
    text = html_to_text(f"<table>{header}{names}{data}{more}</table>")
    lines = [line for line in text.splitlines() if line.startswith("| ")]
    assert lines == [
        "| FAMİLYASI | TÜR ADI LATİNCE | TÜRKÇE | TARİH |",
        "| Gramineae | Triticum aestivum | Ekmeklik Buğday | 09.10.2003 |",
        "| Rutaceae | Citrus limon | Limon | 02.09.2004 |",
    ]


def test_rows_keep_their_spans_when_widths_disagree() -> None:
    # Widths that would give the table more columns than its spans do are not trusted.
    rows = [
        ("Ülke", 80, "Oran", 80, "Tutar", 80),
        ("Malezya", 50, "%20", 110, "74,58", 80),
        ("Vietnam", 110, "%30", 50, "12,00", 80),
    ]
    html = (
        "<table>"
        + "".join(
            "<tr>" + _cell(a, wa) + _cell(b, wb) + _cell(c, wc) + "</tr>"
            for a, wa, b, wb, c, wc in rows
        )
        + "</table>"
    )
    lines = [line for line in html_to_text(html).splitlines() if line.startswith("| ")]
    assert lines == [
        "| Ülke | Oran | Tutar |",
        "| Malezya | %20 | 74,58 |",
        "| Vietnam | %30 | 12,00 |",
    ]


def test_long_list_cell_stays_in_its_table() -> None:
    varieties = ", ".join(f"Çeşit {number}" for number in range(120))
    html = (
        "<table><tr><td><p>Tür</p></td><td><p>Çeşitler</p></td><td><p>Tarih</p></td></tr>"
        f"<tr><td><p>Buğday</p></td><td><p>{varieties}</p></td><td><p>09.10.2003</p></td></tr>"
        "<tr><td><p>Arpa</p></td><td><p>Bolayır</p></td><td><p>02.09.2004</p></td></tr></table>"
    )
    text = html_to_text(html)
    assert f"| Buğday | {varieties} | 09.10.2003 |" in text
