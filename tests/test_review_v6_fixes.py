"""Mevzuat, Wikibooks and Wikipedia table fixes from the sixth review of v0.1-dev3.

The findings are in ``docs/review-v0.1-findings.md``.

Each case is invented HTML with the shape of a page the review found.
"""

# ruff: noqa: RUF001 - Mevzuat text uses the en dash and the typographic apostrophe.

from __future__ import annotations

from pathlib import Path

import mwparserfromhell
import pytest

from the_turkish_commons.core.mevzuat import html_to_text, tidy_text
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikibooks import has_prose, strip_navigation
from the_turkish_commons.core.wikitable import table_to_markdown
from the_turkish_commons.sources.mevzuat import MevzuatReader


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<p>Hacim (m<sup>3</sup>) olarak</p>", "Hacim (m³) olarak"),
        ("<p>Basınç 5 kg/cm<sup>2</sup> olur</p>", "Basınç 5 kg/cm² olur"),
        ("<p>Debi 40 Nm<sup>3</sup>/saat</p>", "Debi 40 Nm³/saat"),
        ("<p>Alan 250.000m<sup>2</sup> kadar</p>", "Alan 250.000m² kadar"),
        ("<p>1300 cm<sup>3 </sup>e kadar</p>", "1300 cm³ e kadar"),
        ("<p>Kapasite: M<sup>2</sup></p>", "Kapasite: M²"),
        ("<p>Sıcaklık 300 <sup>0</sup>C olur</p>", "Sıcaklık 300 °C olur"),
        ("<p>atalet momenti (cm<sup>4</sup>),</p>", "atalet momenti (cm⁴),"),
        ("<p>hafıza (FLASH E<sup>2</sup>PROM), entegre</p>", "hafıza (FLASH E²PROM), entegre"),
        ("<p>Kapsam<sup>2</sup></p>", "Kapsam[2]"),
        ("<p>Madde 3 – Tanımlar<sup>(3)</sup></p>", "Madde 3 – Tanımlar[3]"),
    ],
)
def test_units_and_footnotes(html: str, expected: str) -> None:
    assert html_to_text(html) == expected


def test_gazette_history_table() -> None:
    """The history table of a regulation: a spanning left cell and empty numbered rows."""
    html = (
        "<table>"
        '<tr><td rowspan="2">Yönetmeliğin Yayımlandığı Resmî Gazete’nin</td>'
        "<td>Tarihi</td><td>Sayısı</td></tr>"
        "<tr><td>22/3/2012</td><td>28241</td></tr>"
        '<tr><td colspan="3">Yönetmelikte Değişiklik Yapan Yönetmeliklerin'
        " Yayımlandığı Resmî Gazetelerin</td></tr>"
        "<tr><td></td><td>Tarihi</td><td>Sayısı</td></tr>"
        "<tr><td>1</td><td>7/1/2018</td><td>30294</td></tr>"
        "<tr><td>2</td><td></td><td></td></tr>"
        "<tr><td>3</td><td></td><td></td></tr>"
        "</table>"
    )
    text = html_to_text(html)
    assert "| 22/3/2012 | 28241 |" in text
    assert "| 1 | 7/1/2018 | 30294 |" in text
    assert "| 2 |" not in text and "\n\n2\n\n" not in text


def test_rowspan_keeps_columns() -> None:
    """A cell that spans two rows leaves its column empty on the second row."""
    html = (
        "<table>"
        "<tr><td>Kanun No</td><td>Maddeler</td><td>Yürürlük</td></tr>"
        '<tr><td rowspan="2">3582</td><td>1</td><td>16/6/1989</td></tr>'
        "<tr><td>2, 7, 8</td><td>4/7/1989</td></tr>"
        "</table>"
    )
    text = html_to_text(html)
    assert "| 3582 | 1 | 16/6/1989 |" in text
    assert "|  | 2, 7, 8 | 4/7/1989 |" in text


def test_two_row_header_and_subheadings() -> None:
    """A header over two rows becomes one header; a sub-heading row stays in the table."""
    html = (
        "<table>"
        '<tr><td rowspan="2">Silindir Hacmi (cm<sup>3</sup>)</td>'
        '<td colspan="3">Yıllık Vergi (TL)</td></tr>'
        "<tr><td>1-3 yaş</td><td>4-6 yaş</td><td>7 ve yukarı yaş</td></tr>"
        '<tr><td colspan="4">1-Otomobil ve benzerleri</td></tr>'
        "<tr><td>1300 cm<sup>3</sup> ve aşağısı</td><td>328</td><td>229</td><td>130</td></tr>"
        '<tr><td colspan="4">2-Motosikletler</td></tr>'
        "<tr><td>100-250 cm<sup>3</sup></td><td>60</td><td>45</td><td>30</td></tr>"
        "</table>"
    )
    text = html_to_text(html)
    assert text.startswith("| Silindir Hacmi (cm³) | Yıllık Vergi (TL) 1-3 yaş | 4-6 yaş |")
    assert "| 1-Otomobil ve benzerleri |  |  |  |" in text
    assert "| 100-250 cm³ | 60 | 45 | 30 |" in text
    assert text.count("\n|---") == 1


def test_cells_that_list_items() -> None:
    """A data cell of several short paragraphs (plant varieties) stays one cell."""
    html = (
        "<table>"
        "<tr><td>Familyası</td><td>Tür</td><td>Çeşitler</td></tr>"
        "<tr><td>Gramineae</td><td>Triticum durum</td><td>Kunduru, Gediz</td></tr>"
        "<tr><td>Vitaceae</td><td>Vitis sp.</td>"
        "<td><p>99 R</p><p>110 R</p><p>Dogridge</p><p>Ramsey</p></td></tr>"
        "</table>"
    )
    text = html_to_text(html)
    assert "| Vitaceae | Vitis sp. | 99 R; 110 R; Dogridge; Ramsey |" in text


def test_layout_table_still_paragraphs() -> None:
    """A table that only lays out a page keeps its paragraphs."""
    html = (
        "<table><tr><td>"
        "<p>Amaç</p><p>MADDE 1 – Bu Yönetmeliğin amacı bir şey belirlemektir.</p>"
        "<p>Kapsam</p><p>MADDE 2 – Bu Yönetmelik her şeyi kapsar.</p>"
        "</td></tr></table>"
    )
    assert html_to_text(html) == (
        "Amaç\n\nMADDE 1 – Bu Yönetmeliğin amacı bir şey belirlemektir.\n\n"
        "Kapsam\n\nMADDE 2 – Bu Yönetmelik her şeyi kapsar."
    )


def test_labels_and_values_stay_lines() -> None:
    """The header of a communiqué ("Kurum", "Tebliğ No") is not a table."""
    html = (
        "<table>"
        "<tr><td>Kurum</td><td>Maliye Bakanlığı</td></tr>"
        "<tr><td>Tebliğ No</td><td>2006/37</td></tr>"
        "<tr><td>Resmî Gazete Sayısı</td><td>26267</td></tr>"
        "</table>"
    )
    assert html_to_text(html) == (
        "Kurum Maliye Bakanlığı\n\nTebliğ No 2006/37\n\nResmî Gazete Sayısı 26267"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Madde 1 – Metin.\n\nEkleri için tıklayınız.\n\nMadde 2 – Metin.", None),
        ("Madde 1 – Metin.\n\nEKLERİ GÖRMEK İÇİN TIKLAYINIZ\n\nMadde 2 – Metin.", None),
        ("Madde 1 – Metin.\n\nDevamı İçin Tıklayınız\n\nMadde 2 – Metin.", None),
        ("Madde 1 – Metin.\n\n__________\n\nMadde 2 – Metin.", None),
        (
            "Madde 1 – Metin.[5]\n\n[5]23/7/2006 tarihli Kanunla değişmiştir.",
            "Madde 1 – Metin.[5]\n\n[5] 23/7/2006 tarihli Kanunla değişmiştir.",
        ),
        (
            "(Değişik:RG-10/12/2022-32039)[1]Konsolide özkaynak: tanım.",
            "(Değişik:RG-10/12/2022-32039)[1] Konsolide özkaynak: tanım.",
        ),
        ("Unvanları[7][8][9]\n\nMadde 13 – Metin.", "Unvanları[7][8][9]\n\nMadde 13 – Metin."),
        ("Öğrencilerin yaptıkları işler.", "Öğrencilerin yaptıkları işler."),
    ],
)
def test_tidy_text(text: str, expected: str | None) -> None:
    assert tidy_text(text) == (expected or "Madde 1 – Metin.\n\nMadde 2 – Metin.")


def test_reader_tidies_accepted_text(tmp_path: Path) -> None:
    paths = tmp_path / "paths.txt"
    paths.write_text("x\n")
    reader = MevzuatReader(tmp_path, paths, "2026-12-15")
    base = {
        "key": "9.5.1",
        "mevzuat_tur": "9",
        "mevzuat_no": "1",
        "mevzuat_tertip": "5",
        "page_sha256": "a" * 64,
    }
    body = "<p>" + "Bu Tebliğ bir örnektir. " * 6 + "</p><p>Ekleri için tıklayınız.</p>"
    document = reader._document({**base, "title": "ÖRNEK TEBLİĞ", "html": body})
    assert "tıklayınız" not in document.text
    assert document.text.startswith("Bu Tebliğ")


def convert(wikitext: str) -> str:
    tables = mwparserfromhell.parse(wikitext).filter_tags(
        recursive=False, matches=lambda node: str(node.tag) == "table"
    )
    assert len(tables) == 1
    return table_to_markdown(tables[0])


def test_election_table_heading() -> None:
    """Voter and ballot box counts above the heading row go before the table; the
    group row joins the heading; a labelled note at the end goes after it."""
    wikitext = (
        "{|\n"
        '| colspan="2" | Toplam seçmen sayısı\n| colspan="2" | Toplam sandık sayısı\n|-\n'
        '| colspan="2" | 9.525\n| colspan="2" | 36\n|-\n'
        '! colspan="2" | Adaylık\n! colspan="2" | Sonuçlar\n|-\n'
        "! Parti !! Aday !! Oy sayısı !! Oy oranı\n|-\n"
        "| A Partisi || Ali || 2.680 || %36,05\n|-\n"
        "| B Partisi || Veli || 2.257 || %30,36\n|-\n"
        '| colspan="4" | Kaynak: YerelNET\n'
        "|}"
    )
    assert convert(wikitext) == (
        "Toplam seçmen sayısı: 9.525; Toplam sandık sayısı: 36\n\n"
        "| Adaylık Parti | Aday | Sonuçlar Oy sayısı | Oy oranı |\n"
        "|---|---|---|---|\n"
        "| A Partisi | Ali | 2.680 | %36,05 |\n"
        "| B Partisi | Veli | 2.257 | %30,36 |\n\n"
        "Kaynak: YerelNET"
    )


def test_election_table_with_a_title_row() -> None:
    wikitext = (
        "{|\n"
        '| colspan="2" | Toplam seçmen sayısı\n| colspan="2" | Toplam sandık sayısı\n|-\n'
        '| colspan="2" | 4.285.644\n| colspan="2" | 12.275\n|-\n'
        '! colspan="4" | Sonuçlar\n|-\n'
        "! İttifak !! Parti !! Toplam !! Oy oranı\n|-\n"
        "| Cumhur || AK Parti || 1.292.472 || %32,5\n"
        "|}"
    )
    assert convert(wikitext) == (
        "Toplam seçmen sayısı: 4.285.644; Toplam sandık sayısı: 12.275\n\nSonuçlar\n\n"
        "| İttifak | Parti | Toplam | Oy oranı |\n|---|---|---|---|\n"
        "| Cumhur | AK Parti | 1.292.472 | %32,5 |"
    )


def test_heading_rows_name_a_spanning_cell_once() -> None:
    """A cell that spans both heading rows is not repeated; a row that names a
    section of the table ends the heading."""
    wikitext = (
        "{|\n"
        '! rowspan="2" | Yıl\n! colspan="2" | Koparma\n! rowspan="2" | Derece\n|-\n'
        "! 1 !! 2\n|-\n"
        '! colspan="4" | Dünya Şampiyonası\n|-\n'
        "| 2019 || 150 || 155 || 3\n"
        "|}"
    )
    assert convert(wikitext).startswith(
        "| Yıl | Koparma 1 | 2 | Derece |\n|---|---|---|---|\n| Dünya Şampiyonası |"
    )


def test_title_row_over_heading() -> None:
    title = '{|\n! colspan="3" | Japonya\n|-\n! Yıl !! Maç !! Gol\n|-\n| 2014 || 3 || 0\n|}'
    assert convert(title) == "Japonya\n\n| Yıl | Maç | Gol |\n|---|---|---|\n| 2014 | 3 | 0 |"
    village = (
        "{|\n"
        '! colspan="2" | Yıllara göre köy nüfus verileri\n|-\n'
        "| 2022 || 120\n|-\n"
        "| 2021 || 125\n"
        "|}"
    )
    assert convert(village).startswith("| Yıllara göre köy nüfus verileri |  |\n|---|---|\n")


def test_wikibooks_page_bars() -> None:
    text = (
        "Enzimler tepkimeyi hızlandırır.\n\n"
        "<< Biyokimya'ya giriş | Termodinamik | Kataliz\n\n"
        "←Kurulum | Notasyon Kuralları→\n\n"
        "← Kullanılan Diyagramlar — Origami — Başlangıç Düzeyi → "
        "Origami Nedir?— Origaminin Tarihi\n\n"
        "<< ve >> operatörleri kaydırma yapar."
    )
    assert strip_navigation(text) == (
        "Enzimler tepkimeyi hızlandırır.\n\n<< ve >> operatörleri kaydırma yapar."
    )


@pytest.mark.parametrize(
    ("text", "prose"),
    [
        ("## İçindekiler\n\n- Giriş\n- Action türleri\n- Model bağlama", False),
        ("- BACKUP\n- BACKUP CERTIFICATE\n- BEGIN", False),
        ("İçindekiler Sayfası Göktürk Kağanlığı", False),
        ("Kıymayı soğanla yoğurun.", True),
        ("- Soğanları ince ince doğrayıp biraz yağda kavurun", True),
        ("Bir satır yazdıralım:\n```\nprint(1)\n```", True),
        ("```\nprint(1)\n```", False),
        ("- Giriş\n" * 120, False),  # a list of names at any length (eighth review)
        ("- Giriş\n" * 60 + "\nBu kitap Python dilini anlatır.", True),
        ("- die Uhr: saat\n- die Uhren: saatler\n- ich: ben\n- ja: evet\n- jung: genç", True),
        ("a = a\n\ne = e\n\ni = i\n\no = o\n\nu = u", True),
        ("- Yemek:Mozaik Pasta\n- Yemek:Etimekli Pasta", False),
        ("- ja: evet\n- jung: genç", False),
    ],
)
def test_wikibooks_prose(text: str, prose: bool) -> None:
    assert has_prose(text) is prose


@pytest.mark.parametrize(
    ("text", "title", "prose"),
    [
        (
            '- Bölüm 1 - İlk program - "Merhaba Dünya"\n- Armstrong sayı',
            "C++/Kod Örnekleri/İçerik",
            False,
        ),
        (
            "- Bölüm 1 - Programlama dili nedir?\n- Bölüm 2 - Program nedir?",
            "C++/Başlangıç/İçerik",
            False,
        ),
        (
            "Fince yaklaşık altı milyon kişi tarafından konuşulur.\n\n- Alfabe",
            "Fince/İçindekiler",
            True,
        ),
        # A list of chapter names is not text on any page (eighth review).
        ('- Bölüm 1 - İlk program - "Merhaba Dünya"\n- Armstrong sayı', "C++/Kod Örnekleri", False),
        ("- Bölüm 1 - İlk program yazılır.\n- Armstrong sayı", "C++/Kod Örnekleri", True),
        ("| Belgrad, Knez Mihailova Caddesi | SIRPÇA српски језик |\n|---|---|", "Sırpça", False),
        (
            "- Alfabe\n- Dersler\n\n| Ελληνική Δημοκρατία | Κυπριακή Δημοκρατία |\n|---|---|",
            "Çağdaş Yunanca",
            False,
        ),
        ("| Yıl | Maç |\n|---|---|\n| 2014 | 3 |", "Futbol", True),
    ],
)
def test_wikibooks_contents_and_info_box(text: str, title: str, prose: bool) -> None:
    assert has_prose(text, title) is prose


def test_html_list_from_17_keeps_its_numbers() -> None:
    # The seed list of 2006 Wimbledon: 1-16 in wikitext, 17-32 in an <ol> never closed.
    wikitext = (
        "Liste:\n# Ayşe\n# Fatma\n{{Sütun-2}}\n"
        '<ol start="17">\n<li>{{IRE}}\n<li>Ali\n<li>Veli\n\nSon.'
    )
    result = to_markdown(extract_article("Liste: Ayşe Fatma Ali Veli Son.", wikitext).blocks)
    assert "1. Ayşe\n2. Fatma" in result
    assert "18. Ali\n19. Veli" in result  # the flag-only item 17 is dropped, not renumbered
    closed = 'Liste:\n<ol start="3">\n<li>Ali</li>\n<li>Veli</li>\n</ol>\n\nSon.'
    assert "- Ali\n- Veli" in to_markdown(extract_article("Liste: Ali Veli Son.", closed).blocks)
