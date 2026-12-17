"""Wikitext tables to Markdown, and the cell template resolvers."""

from __future__ import annotations

import mwparserfromhell
import pytest

from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikitable import TEMPLATES, render_cell, table_to_markdown


def convert(wikitext: str) -> str:
    tables = mwparserfromhell.parse(wikitext).filter_tags(
        recursive=False, matches=lambda node: str(node.tag) == "table"
    )
    assert len(tables) == 1
    return table_to_markdown(tables[0])


def cell(wikitext: str) -> str:
    return render_cell(mwparserfromhell.parse(wikitext))


def test_table_with_caption_and_header() -> None:
    wikitext = (
        '{| class="wikitable"\n|+ Örnek sonuçlar\n! Yıl !! Sonuç\n|-\n| 2010 || [[Birinci]]\n'
        "|-\n| 2011 || İkinci<ref>Kaynak.</ref>\n|}"
    )
    assert convert(wikitext) == (
        "Örnek sonuçlar\n| Yıl | Sonuç |\n|---|---|\n| 2010 | Birinci |\n| 2011 | İkinci |"
    )


def test_spans() -> None:
    wikitext = (
        '{|\n! A !! B !! C\n|-\n| rowspan="2" | x || colspan="2" | y\n|-\n| z || w\n|-\n'
        '| colspan="9999" | geniş\n|}'
    )
    # The span is capped at 50 columns, and the columns that only it reaches are empty in
    # every row, so they are dropped.
    assert convert(wikitext).split("\n") == [
        "| A | B | C |",
        "|---|---|---|",
        "| x | y |  |",
        "| x | z | w |",
        "| geniş |  |  |",
    ]


def test_implicit_first_row_caption_in_row_and_pipes() -> None:
    wikitext = "{|\n| a || b\n|-\n|+ Başlık\n| c || {{kısaltma|A|B}} x {{!}} y\n|}"
    assert convert(wikitext) == "Başlık\n| a | b |\n|---|---|\n| c | A x \\| y |"


def test_single_cell_layout_table() -> None:
    assert convert("{|\n| Bir alıntı metni.\n|}") == "Bir alıntı metni."
    assert convert("{|\n|}") == ""


@pytest.mark.parametrize(
    ("wikitext", "expected"),
    [
        ("{{dts|1889|4|20}}", "20 Nisan 1889"),
        ("{{Dts|1889|Nisan}}", "Nisan 1889"),
        ("{{stit|1889-04-20}}", "20 Nisan 1889"),
        ("{{dts|April 20, 1889}}", "20 Nisan 1889"),
        ("{{dts|1889}}", "1889"),
        ("{{dts|bilinmiyor}}", "bilinmiyor"),
        ("{{ayd|1889|4|20|1945|4|30}}", "56 yıl, 10 gün"),
        ("{{ayd|1904|2|29|1905|3|1}}", "1 yıl, 0 gün"),
        ("{{ayd|1889|4|20}}", ""),
        ("{{ad sırala|Ayşe|Örnek}}", "Ayşe Örnek"),
        ("{{Sortname|Ali|Deneme|dab=yazar}}", "Ali Deneme"),
        ("{{küçük|{{dts|2010|5|12}}}}", "12 Mayıs 2010"),
        ("{{n/a}}", "-"),
        ("{{N/a|Yok}}", "Yok"),
        ("{{bayrak|Türkiye}}", "Türkiye"),
        ("{{bayrakülke|Romanya|name=Romanya Krallığı}}", "Romanya Krallığı"),
        ("{{convert|226|Nm|lbft}}", "226 Nm"),
        ("{{UFA|/a/}}, {{UFA|/e/}}", "/a/, /e/"),
        ("yalın hâl/{{de|Nominativ}}", "yalın hâl/ Nominativ"),
        ("{{dönüştürme|1|ile|2|km}}", "1\u20132 km"),
        ("{{adaylık}}", "Adaylık"),
        ("{{bayraksimge|TUR}} Türkiye", "Türkiye"),
        ("{{bilinmeyen şablon|metin}} kalan", "kalan"),
        ("[[Dosya:Örnek.jpg|50px]] {{efn|not}} '''kalın'''", "kalın"),
    ],
)
def test_cell_templates(wikitext: str, expected: str) -> None:
    assert cell(wikitext) == expected


def test_template_names_are_normalized() -> None:
    assert cell("{{Ad_sırala|Ayşe|Örnek}}") == "Ayşe Örnek"
    assert all(name == name.lower().strip() for name in TEMPLATES)


def test_tables_keep_their_place_in_articles() -> None:
    wikitext = (
        "Kulüp 1950 yılında kuruldu.\n\n== Sezonlar ==\n"
        '{| class="wikitable"\n! Sezon !! Sıra\n|-\n| 1950 || {{dts|1950|5|1}}\n|}\n'
        "Kulüp sonraki yıllarda büyüdü.\n"
    )
    search_text = "Kulüp 1950 yılında kuruldu. Kulüp sonraki yıllarda büyüdü."
    extraction = extract_article(search_text, wikitext)
    assert to_markdown(extraction.blocks) == (
        "Kulüp 1950 yılında kuruldu.\n\n## Sezonlar\n\n"
        "| Sezon | Sıra |\n|---|---|\n| 1950 | 1 Mayıs 1950 |\n\n"
        "Kulüp sonraki yıllarda büyüdü."
    )
    assert (extraction.stats.tables, extraction.stats.lines_located) == (1, 2)


def test_heading_with_only_a_table_is_kept() -> None:
    wikitext = "Giriş cümlesi burada.\n\n== Liste ==\n{|\n! A !! B\n|-\n| 1 || 2\n|}\n"
    extraction = extract_article("Giriş cümlesi burada.", wikitext)
    assert [block.kind for block in extraction.blocks] == ["text", "heading", "table"]


def test_attribute_only_cells_and_empty_columns() -> None:
    wikitext = '{|\n! A !! B !! C\n|-\n| colspan="3" {{oBoş}}\n|-\n| 1 || 2 || 3\n|}'
    assert convert(wikitext) == "| A | B | C |\n|---|---|---|\n| 1 | 2 | 3 |"
    # A column that no row fills is dropped.
    assert convert("{|\n! A !! !! C\n|-\n| 1 || || 3\n|}") == "| A | C |\n|---|---|\n| 1 | 3 |"


def test_ipa_templates() -> None:
    assert convert("{|\n! Ses !! Örnek\n|-\n| {{IPA|-|ʈ}} || {{IPA link|ɖ}}\n|}") == (
        "| Ses | Örnek |\n|---|---|\n| ʈ | ɖ |"
    )
