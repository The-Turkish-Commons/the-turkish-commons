"""Extraction fixes from the fifth review of v0.1-dev3.

The findings are in ``docs/review-v0.1-findings.md``.

Each case is invented text with the shape of a page the review found.
"""

from __future__ import annotations

import mwparserfromhell

from the_turkish_commons.core.wiki_extract import (
    extract_article,
    strip_leftover_markup,
    to_markdown,
)
from the_turkish_commons.core.wikibooks import strip_navigation
from the_turkish_commons.core.wikitable import render_cell, table_to_markdown
from the_turkish_commons.core.wikitext import _prepare_tables


def convert(wikitext: str) -> str:
    tables = mwparserfromhell.parse(wikitext).filter_tags(
        recursive=False, matches=lambda node: str(node.tag) == "table"
    )
    assert len(tables) == 1
    return table_to_markdown(tables[0])


def markdown(search_text: str, wikitext: str) -> str:
    return to_markdown(extract_article(search_text, wikitext).blocks)


def test_percentage_templates() -> None:
    assert render_cell(mwparserfromhell.parse("{{yüzde|3680|10000|2}}")) == "%36,80"
    assert render_cell(mwparserfromhell.parse("{{percentage|1|4}}")) == "%25"


def test_attributes_before_the_cell_text() -> None:
    wikitext = (
        "{|\n! Aday !! Parti !! Oy\n|-\n| Ali || A || 10\n|-\n"
        "|colspan=2 align=center {{N/A|Adaylıktan çekildi}}\n| -\n|}"
    )
    assert "align" not in convert(wikitext)
    assert "Adaylıktan çekildi" in convert(wikitext)


def test_colour_column_is_dropped() -> None:
    # The first column only holds colour cells; the party name spans it in the header.
    wikitext = (
        '{|\n! colspan="2" | Parti !! Oy\n|-\n'
        '| style="background:#f00" | || A Partisi || 10\n|-\n'
        '| style="background:#00f" | || B Partisi || 20\n|}'
    )
    assert convert(wikitext) == (
        "| Parti | Oy |\n|---|---|\n| A Partisi | 10 |\n| B Partisi | 20 |"
    )


def test_layout_table_of_lists_becomes_lists() -> None:
    wikitext = "{|\n|\n* Ali\n* Veli\n|\n* Ayşe\n* Fatma\n|}"
    assert convert(wikitext) == "- Ali\n- Veli\n\n- Ayşe\n- Fatma"
    labelled = "{|\n|\n'''Şehirler'''\n* Calw\n* Nagold\n|\nBeldeler\n* Dobel\n* Ebhausen\n|}"
    assert convert(labelled) == ("Şehirler\n\n- Calw\n- Nagold\n\nBeldeler\n\n- Dobel\n- Ebhausen")


def test_layout_table_drops_a_lead_that_is_not_a_label() -> None:
    nested = "{|\n|\n{| class=wikitable\n|-\n! Seri başı\n|-\n|\n* Ali\n* Veli\n|}\n|}"
    assert "{|" not in convert(nested) and "Seri başı" not in convert(nested).split("- Ali")[0]
    arguments = "{|\n|\nlist1 =\n* Ali\n* Veli\n|}"
    assert convert(arguments) == "- Ali\n- Veli"
    stub = "{|\n|\nBu madde bir taslaktır.\n* Ali\n* Veli\n|}"
    assert convert(stub) == "- Ali\n- Veli"
    long = "{|\n|\n" + "Uzun bir açıklama cümlesi. " * 5 + "\n* Ali\n* Veli\n|}"
    assert convert(long) == "- Ali\n- Veli"


def test_absolute_value_is_not_a_table_row() -> None:
    wikitext = "Örnek 1 aşağıdadır.\n\n== Örnek 1 ==\nMutlak değer <math>|-6|=6</math> olur.\n"
    search_text = "Örnek 1 aşağıdadır. Örnek 1 Mutlak değer |-6|=6 olur."
    result = markdown(search_text, wikitext)
    assert "## Örnek 1" in result
    assert "|-6|=6" in result


def test_html_list_items() -> None:
    wikitext = "Sonuçlar:\n<ol start=17><li>Ali</li><li>Veli</li></ol>\nSon."
    result = markdown("Sonuçlar: Ali Veli Son.", wikitext)
    assert "<li>" not in result and "<ol" not in result
    assert "- Ali" in result and "- Veli" in result
    assert strip_leftover_markup("<ul><li>Bir</li><li>İki</li></ul>") == "- Bir\n- İki"


def test_wiki_quotes() -> None:
    assert strip_leftover_markup("Ankara''nın merkezi") == "Ankara'nın merkezi"
    assert strip_leftover_markup("film ''The Experts'' oldu") == 'film "The Experts" oldu'
    assert strip_leftover_markup("''The Experts oldu") == "The Experts oldu"
    assert strip_leftover_markup("tek tırnak '' ya da çift") == "tek tırnak '' ya da çift"
    # Math keeps its primes.
    assert strip_leftover_markup("$f''(x)$ türevi") == "$f''(x)$ türevi"


def test_banners_and_cell_attribute_lines() -> None:
    text = (
        "Bu sayfa Vikikitap'a taşınmaya adaydır. Bu sayfa bir kılavuz gibi yazılmıştır. "
        "Kılavuzlar Vikikitap'a da taşınamazlar.\n"
        '| width="33%" valign="top" |\nAsıl metin.'
    )
    assert strip_leftover_markup(text) == "Asıl metin."
    work = (
        "Bu sayfada devam eden bir çalışma vardır. Çalışma bitince "
        "şablon sayfadan kaldırılacaktır. Değişkenler kutudur."
    )
    assert strip_leftover_markup(work) == "Değişkenler kutudur."


def test_empty_parentheses_line() -> None:
    assert strip_leftover_markup("Başlık\n( )\nMetin") == "Başlık\nMetin"


def test_language_tags() -> None:
    assert strip_leftover_markup("Junge Adler [de] bir filmdir.") == "Junge Adler bir filmdir."
    # After Cyrillic letters and in table cells, "[d]" is text.
    assert strip_leftover_markup("Д д [d] sesi") == "Д д [d] sesi"
    assert strip_leftover_markup("| Д | [d] |", table=True) == "| Д | [d] |"


def test_wikibooks_breadcrumbs() -> None:
    long = "Değişkenler bir değeri bir adla saklar ve program boyunca o adla kullanılır."
    text = f"< Python listesine dön\n< Kitaplık:Python {long}\nMetin.\n```\n< a\n```"
    assert strip_navigation(text) == f"{long}\nMetin.\n```\n< a\n```"


B = chr(92)


def test_formula_line_with_text_after_it() -> None:
    """A formula line followed by words ("olarak verilir") is kept once, as TeX."""
    wikitext = (
        "Fonksiyonun tanımı bilinir.\n\n== Bağıntı ==\n[[bağıntı]]\n"
        ":<math>f^{(m)}(z+1)= f^{(m)}(z) + (-1)^m BS; m!</math> şeklindedir.\n\n"
        "== Çarpım ==\n[[çarpım kuralı]]\n<math>m>1</math> için\n"
        ":<math>k^{m} f(kz) = BSsum_{n=0}^{k-1} \nf(z+n)</math> olarak verilir.\n\n"
        "ve <math>m=0</math> için başka ad verilir.\n"
    ).replace("BS", B)
    search_text = (
        "Fonksiyonun tanımı bilinir. bağıntı "
        "f ( m ) ( z + 1 ) = f ( m ) ( z ) + ( \u2212 1 ) m m ! "
        "{BSdisplaystyle f^{(m)}(z+1)=f^{(m)}(z)+(-1)^{m}BS;m!} şeklindedir. çarpım kuralı "
        "m > 1 {BSdisplaystyle m>1} için k m f ( k z ) = ∑ n = 0 k \u2212 1 f ( z + n ) "
        "{BSdisplaystyle k^{m}f(kz)=BSsum _{n=0}^{k-1}f(z+n)} olarak verilir. ve m = 0 "
        "{BSdisplaystyle m=0} için başka ad verilir."
    ).replace("BS", B)
    result = markdown(search_text, wikitext)
    assert "displaystyle" not in result
    assert result.count("k^{m}") == 1
    assert "f(z+n)$ olarak verilir." in result
    assert result.count("(-1)^m") + result.count("(-1)^{m}") == 1


def test_html_items_in_cells_and_attribute_cells() -> None:
    row = "| Birleşik Krallık | <li>GSM <li>GPRS, | <li>UMTS <li>HSDPA | TBC |"
    assert (
        strip_leftover_markup(row, table=True)
        == "| Birleşik Krallık | GSM; GPRS | UMTS; HSDPA | TBC |"
    )
    # A list made from a layout table is not a table row.
    assert strip_leftover_markup("- X\n\n<li>Din Daeng <li>Bueng Kum", table=True) == (
        "- X\n\n- Din Daeng\n- Bueng Kum"
    )
    layout = 'Önce\n|valign="top"| |width="45%" valign="top"|\n- 12 sezon: Sultangazispor'
    assert strip_leftover_markup(layout) == "Önce\n- 12 sezon: Sultangazispor"
    cells = '|style="background-color: " | | MEMLEKET |Memleket Partisi |8.870'
    assert strip_leftover_markup(cells) == "| | MEMLEKET |Memleket Partisi |8.870"
    header = "| No | Tarih | width=35px\\|Maçlar | Sonuçlar |"
    assert strip_leftover_markup(header, table=True) == "| No | Tarih |Maçlar | Sonuçlar |"
    # Text about attributes stays.
    prose = 'Sütunları birleştirmek için colspan="" ya da rowspan="" kullanılır.'
    assert strip_leftover_markup(prose) == prose


def test_collapsible_list_in_a_cell() -> None:
    cell = mwparserfromhell.parse("{{Daraltılabilir liste|title=Adaylar|1. Ali|2. Veli}}")
    assert render_cell(cell) == "1. Ali; 2. Veli"
    assert render_cell(mwparserfromhell.parse("{{collapsible list|1. Ali}}")) == "1. Ali"


def test_template_opened_rows_survive_a_blank_line_in_a_cell_template() -> None:
    source = (
        "Seçim yapıldı.\n\n{{Seçim tablosu|başlık=Sonuç}}\n! Parti !! Adaylar\n|-\n"
        "| ANAP || {{Daraltılabilir liste|title=Adaylar\n|1. Ali\n|2. Veli\n\n}}\n|-\n"
        "| DYP || {{Daraltılabilir liste|1. Can}}\n|}\n\nSonuç böyle oldu."
    )
    text = markdown("Seçim yapıldı. Sonuç böyle oldu.", source)
    assert "| ANAP | 1. Ali; 2. Veli |" in text
    assert "| DYP | 1. Can |" in text


def test_template_opened_rows_end_at_their_close_with_an_open_template() -> None:
    # An unclosed template in the rows must not keep them open past their |}.
    source = (
        "Takımlar şunlardır.\n\n{{Sütun-başla}}\n|-\n| {{Harita|yer=\n|}\n\n"
        '== İstatistikler ==\n\n{| class="wikitable"\n! Oyuncu !! Sayı\n|-\n| Ali || 22\n|}\n\n'
        "Sezon böyle bitti."
    )
    prepared = _prepare_tables(source, [])
    assert prepared.endswith("Sezon böyle bitti.")
    assert prepared.count("|}") == 2
    text = markdown("Takımlar şunlardır. Sezon böyle bitti.", source)
    assert "## İstatistikler" in text
    assert "| Ali | 22 |" in text
