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


def test_gazette_captions_over_an_empty_column_stay_lines() -> None:
    rows = [
        "<tr>" + _cell("", 5) + _cell("Yönetmeliğin Yayımlandığı Resmî Gazete'nin") + "</tr>",
        "<tr>" + _cell("Tarihi") + _cell("Sayısı") + "</tr>",
        "<tr>" + _cell("31/3/2017") + _cell("30024") + "</tr>",
        "<tr>"
        + _cell("Yönetmelikte Değişiklik Yapan Yönetmeliklerin Yayımlandığı Resmî Gazetelerin")
        + "</tr>",
        "<tr>" + _cell("Tarihi") + _cell("Sayısı") + "</tr>",
        "<tr>" + _cell("1.") + _cell("12/1/2021") + _cell("31362") + "</tr>",
    ]
    text = html_to_text("<table>" + "".join(rows) + "</table>")
    assert text.startswith("Yönetmeliğin Yayımlandığı Resmî Gazete'nin\n\n| Tarihi | Sayısı |")
