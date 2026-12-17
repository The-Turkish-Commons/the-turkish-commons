"""Fixes from the third self-review of round 10."""

import pytest

from the_turkish_commons.core.mevzuat import html_to_text
from the_turkish_commons.core.wikipedia import clean_article_text


@pytest.mark.parametrize(
    "text",
    [
        "System.Data isim alanındaki sınıflar",
        "Kdz.Ereğli ve Çev.Yavuzer",
        "India.Arie şarkısı",
        "Product.Price alanı",
    ],
)
def test_capitalised_word_before_a_full_stop_is_not_split(text: str) -> None:
    assert clean_article_text(text) == text


def test_lowercase_sentence_end_still_gets_its_space() -> None:
    assert clean_article_text("Kek pişirilir.Çıkan kekler") == "Kek pişirilir. Çıkan kekler"


def _cell(text: str, rowspan: int = 1) -> str:
    span = f" rowspan={rowspan}" if rowspan > 1 else ""
    return f"<td{span}><p>{text}</p></td>"


def test_rows_under_a_rowspan_stay_in_the_table() -> None:
    producers = [f"PT Firma {letter}" for letter in "ABCDEFG"]
    rows = [
        "<tr>" + "".join(_cell(t) for t in ("GTP", "Madde", "Ülke", "Üretici", "Önlem")) + "</tr>",
        "<tr>"
        + _cell("55.08", 10)
        + _cell("İplik", 10)
        + _cell("Hindistan")
        + _cell("Rswm Limited")
        + _cell("0,29")
        + "</tr>",
        "<tr>" + _cell("Endonezya", 9) + _cell("PT Kamaltex") + _cell("0,25", 8) + "</tr>",
        *("<tr>" + _cell(name) + "</tr>" for name in producers),
        "<tr>" + _cell("Diğerleri") + _cell("0,40") + "</tr>",
    ]
    text = html_to_text("<table>" + "".join(rows) + "</table>")
    lines = text.splitlines()
    assert all(line.startswith("|") for line in lines)
    assert "|  |  |  | PT Firma C |  |" in lines
    assert lines[-1] == "|  |  |  | Diğerleri | 0,40 |"
