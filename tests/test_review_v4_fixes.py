"""Extraction fixes from the third and fourth reviews of v0.1-dev3.

The findings are in ``docs/review-v0.1-findings.md``.

Each case is invented text with the shape of a page the reviews found.
"""

from __future__ import annotations

import re
from pathlib import Path

import mwparserfromhell
import pytest

import the_turkish_commons.core.wiki_extract as wiki_extract
from the_turkish_commons.core.wiki_extract import (
    align,
    extract_article,
    latex_math,
    strip_leftover_markup,
    to_markdown,
)
from the_turkish_commons.core.wikibooks import exclusion, strip_navigation
from the_turkish_commons.core.wikipedia import WIKIPEDIA_OPTIONS
from the_turkish_commons.core.wikitable import render_cell
from the_turkish_commons.core.wikitext import (
    DEFAULT_OPTIONS,
    Line,
    PageStructure,
    Piece,
    WikitextOptions,
    page_structure,
    strip_quotes,
)
from the_turkish_commons.core.wiktionary import entry_markdown, extract_entry, is_negated_ability
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.sources.registry import SourceInputs
from the_turkish_commons.sources.wiktionary import SOURCE as WIKTIONARY


def wikipedia(source_text: str, text: str) -> str:
    return to_markdown(extract_article(text, source_text, WIKIPEDIA_OPTIONS).blocks)


def plain(source_text: str, text: str, options: WikitextOptions = DEFAULT_OPTIONS) -> str:
    return to_markdown(extract_article(text, source_text, options).blocks)


def test_quotes_are_read_as_mediawiki_reads_them() -> None:
    assert strip_quotes("''Armada'''nın filosu") == "Armada'nın filosu"
    assert strip_quotes("Na'''ch'''t") == "Nacht"
    assert strip_quotes("''''kalın''''") == "'kalın'"
    assert strip_quotes("'''Ali''' ve ''Veli''") == "Ali ve Veli"


def test_html_cells_in_a_wikitext_table() -> None:
    source = (
        "== Tanışma ==\n{| class=wikitable\n|-\n<th>1.</th>\n<th>1.</th>\n</tr>\n<tr>\n"
        "<td>'''Bu benim babam.'''</td>\n<td>''Bu mənim atamdır.''</td>\n</tr>\n|}\n"
    )
    text = "Tanışma 1. 1. Bu benim babam. Bu mənim atamdır."
    assert plain(source, text) == (
        "## Tanışma\n\n| 1. | 1. |\n|---|---|\n| Bu benim babam. | Bu mənim atamdır. |"
    )


def test_includeonly_content_is_not_shown() -> None:
    source = "Kupa finali oynandı.\n\n{|\n|-\n| A || B\n<includeonly>|}</includeonly>\n|}\n\nSonra."
    assert wikipedia(source, "Kupa finali oynandı. A B Sonra.") == (
        "Kupa finali oynandı.\n\n| A | B |\n|---|---|\n\nSonra."
    )


def test_name_of_a_missing_template_is_removed() -> None:
    source = "Takım {{Mftk-oyuncu yok|x}} burada oynadı.\n\nBaşka cümle."
    text = "Takım Şablon:Mftk-oyuncu yok burada oynadı. Başka cümle."
    assert wikipedia(source, text) == "Takım burada oynadı.\n\nBaşka cümle."


def test_box_parameter_outside_the_box_is_dropped() -> None:
    elements = page_structure("Giriş.\n| resim = y.png\nX bir şehirdir.").elements
    assert [element.text for element in elements if isinstance(element, Line)] == [
        "Giriş. X bir şehirdir."
    ]


def test_infobox_parameters_not_in_the_search_text_are_dropped() -> None:
    def line(text: str, block: int) -> Line:
        return Line(text=text, tokens=tuple(re.findall(r"\w+", text)), block=block)

    page = PageStructure(
        elements=(
            line("| ad = Kral | yıl = 1962 | dil = Felemenkçe", 1),
            line("Kral İçin Mektup bir romandır.", 2),
            line("Roman çocuklar için yazıldı.", 3),
        ),
        dropped_sections=(),
        lines_joined=0,
    )
    assert to_markdown(align("Kral İçin Mektup bir romandır.", page).blocks) == (
        "Kral İçin Mektup bir romandır.\n\nRoman çocuklar için yazıldı."
    )


def test_lead_after_unparsed_infobox_parameters_is_kept() -> None:
    def piece(text: str) -> Piece:
        return Piece(text=text, tokens=tuple(re.findall(r"\w+", text)))

    pieces = (
        piece("| harita = Bingöl.svg | harita boyutu = 250pik"),
        piece("| latd = 39 | latm = 12 | longd = 40 | longm = 15"),
        piece("Aşağıköy, Bingöl ilinin bir köyüdür."),
    )
    page = PageStructure(
        elements=(
            Line(
                text=" ".join(p.text for p in pieces),
                tokens=tuple(token for p in pieces for token in p.tokens),
                block=1,
                pieces=pieces,
            ),
            Line(text="Köyün adı eskidir.", tokens=("Köyün", "adı", "eskidir"), block=2),
        ),
        dropped_sections=(),
        lines_joined=0,
    )
    text = "Aşağıköy, Bingöl ilinin bir köyüdür. Köyün adı eskidir."
    assert to_markdown(align(text, page).blocks) == (
        "Aşağıköy, Bingöl ilinin bir köyüdür.\n\nKöyün adı eskidir."
    )


def test_stray_tags_in_table_cells() -> None:
    assert render_cell(mwparserfromhell.parse("Halk Partisi</span>")) == "Halk Partisi"
    assert render_cell(mwparserfromhell.parse("<font color=red>Ali</font>")) == "Ali"


def test_flag_and_value_templates_in_cells() -> None:
    def cell(wikitext: str) -> str:
        return render_cell(mwparserfromhell.parse(wikitext))

    assert cell("{{bayraksimge|TUR}} [[Ankara]]") == "Ankara"
    assert cell("{{bayraksimge|TUR}}") == "TUR"
    assert cell("{{bayraksporcu|Ali Veli|TUR}}") == "Ali Veli (TUR)"
    assert cell("{{tarih|2020-05-01|ymd}}") == "1 Mayıs 2020"
    assert cell("{{evet}}") == "Evet"


def test_column_with_only_a_header_is_dropped() -> None:
    source = (
        "Bu bir sayfadır.\n\n{| class=wikitable\n! Ad !! Not !! Puan\n"
        "|-\n| Ali || || 5\n|-\n| Veli || || 7\n|}\n\nSon."
    )
    assert wikipedia(source, "Bu bir sayfadır. Ad Not Puan Ali 5 Veli 7 Son.") == (
        "Bu bir sayfadır.\n\n| Ad | Puan |\n|---|---|\n| Ali | 5 |\n| Veli | 7 |\n\nSon."
    )


def test_nested_displaystyle() -> None:
    assert latex_math("x için {\\displaystyle {\\displaystyle a+b}} olur") == "x için $a+b$ olur"


def test_formula_line_kept_as_tex() -> None:
    source = "Denklem şöyledir:\n\n<math>a^2+b^2=c^2</math>\n\nBu Pisagor teoremidir."
    text = (
        "Denklem şöyledir: a 2 + b 2 = c 2 {\\displaystyle a^{2}+b^{2}=c^{2}} "
        "Bu Pisagor teoremidir."
    )
    assert wikipedia(source, text) == (
        "Denklem şöyledir:\n\n$a^2+b^2=c^2$\n\nBu Pisagor teoremidir."
    )


def test_language_tags_and_empty_headings() -> None:
    assert strip_leftover_markup("Junge Adler [de] bir filmdir.") == "Junge Adler bir filmdir."
    source = "Giriş cümlesi burada.\n\n== Boş başlık ==\n{{Ana madde|X}}\n\n== Dolu ==\nİçerik."
    text = "Giriş cümlesi burada. Boş başlık Dolu İçerik."
    assert wikipedia(source, text) == "Giriş cümlesi burada.\n\n## Dolu\n\nİçerik."


def test_quotation_and_column_list_templates() -> None:
    source = "Atatürk şöyle dedi:\n{{Alıntı|Yurtta sulh, cihanda sulh.|Mustafa Kemal}}\nBu ünlüdür."
    assert wikipedia(source, "Atatürk şöyle dedi: Bu ünlüdür.") == (
        "Atatürk şöyle dedi:\n\nYurtta sulh, cihanda sulh.\n\nBu ünlüdür."
    )
    source = (
        "Takımlar şunlardır:\n{{Sütunlu liste|2|\n* Ankara\n* İzmir\n* Bursa\n}}\nHepsi katıldı."
    )
    assert wikipedia(source, "Takımlar şunlardır: Hepsi katıldı.") == (
        "Takımlar şunlardır:\n\n- Ankara\n- İzmir\n- Bursa\n\nHepsi katıldı."
    )


def test_match_box_text_is_cut() -> None:
    source = "Kupa maçı oynandı.\n\n{{Futbol maçı kutusu|takım1=A|takım2=B}}\n\nSonra kutlandı."
    text = "Kupa maçı oynandı. Ankaragücü v Bursaspor Sonra kutlandı."
    assert wikipedia(source, text) == "Kupa maçı oynandı.\n\nSonra kutlandı."


FIRST = ["Arenas", "Bolívar", "Cádiz", "Deportivo", "Eibar", "Ferrol"]
SECOND = ["Getafe", "Huesca", "Ibiza", "Jaén", "Kelme", "Lugo"]


def team_page() -> tuple[str, str]:
    """Team lists in columns that the search text leaves out, then match boxes whose
    search text names the same teams (``Eibar v Huesca``)."""
    pairs = [
        (FIRST[4], SECOND[1]),
        (FIRST[1], SECOND[3]),
        (FIRST[5], FIRST[0]),
        (SECOND[0], FIRST[3]),
        (FIRST[2], SECOND[5]),
    ]

    def columns(teams: list[str]) -> str:
        items = "".join(f"* [[{team}]]\n" for team in teams)
        return "{{Sütun-başla}}\n" + items + "{{Sütun-sonu}}\n\n"

    source = (
        "Birinci lig takımları:\n"
        + columns(FIRST)
        + "İkinci lig takımları:\n"
        + columns(SECOND)
        + "Üçüncü lig takımları da katıldı.\n\n"
        + "".join(f"{{{{Maç kutusu|{a}|{b}}}}}\n" for a, b in pairs)
    )
    text = "Birinci lig takımları: İkinci lig takımları: Üçüncü lig takımları da katıldı. " + (
        " ".join(f"{a} v {b}" for a, b in pairs)
    )
    return source, text


def test_list_items_found_out_of_order_are_not_aligned() -> None:
    source, text = team_page()
    expected = (
        "Birinci lig takımları:\n\n"
        + "\n".join(f"- {team}" for team in FIRST)
        + "\n\nİkinci lig takımları:\n\n"
        + "\n".join(f"- {team}" for team in SECOND)
        + "\n\nÜçüncü lig takımları da katıldı."
    )
    assert wikipedia(source, text) == expected


def test_list_items_found_out_of_order_without_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the rounds that drop such items, they pull the next paragraph's text in."""
    monkeypatch.setattr(wiki_extract, "_LOCATE_ROUNDS", 0)
    source, text = team_page()
    assert " v " in wikipedia(source, text)


def test_negated_ability_forms() -> None:
    for word in ("atabilmeyeceksin", "görebilmezlermiş", "gelebilmiyor", "yapabilmedi"):
        assert is_negated_ability(word), word
    for word in ("abanabilmelerimiz", "gelebilir", "yapabilmek", "bilmez"):
        assert not is_negated_ability(word), word


def test_inflection_written_by_hand() -> None:
    source = (
        "==Türkçe==\n===Eylem===\n"
        "# [[aktarılmak]] fiilinin bildirme kipi geniş zaman 1. çokluk şahıs olumlu çekimi\n"
    )
    text = "aktarılırız aktarılmak fiilinin bildirme kipi geniş zaman 1. çokluk şahıs olumlu çekimi"
    entry = extract_entry(source, text, "aktarılırız")
    assert entry is not None
    assert (entry.doc_type, entry.stats.inflections) == ("inflected_form", 1)
    assert entry_markdown(entry).endswith("1. çokluk şahıs olumlu çekimi")


def test_reader_rejects_negated_ability_forms(tmp_path: Path) -> None:
    dump = "trwiktionary_content-20261213-00000.json.bz2"
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / dump).write_bytes(b"")
    paths_file = tmp_path / "inputs.txt"
    paths_file.write_text(f"{dump}\n", encoding="utf-8")
    reader = WIKTIONARY.build_reader(SourceInputs(raw, (dump,), paths_file), {})
    record = {
        "title": "gelebilmezler",
        "page_id": 7,
        "version": 1,
        "source_text": "==Türkçe==\n===Eylem===\n# {{tr-çekim|gelebilmek|söz=eylem}}\n",
        "text": (
            "gelebilmezler gelebilmek sözcüğünün bildirme kipi geniş zaman basit üçüncü "
            "çoğul şahıs olumsuz çekimi"
        ),
    }
    document = reader._document(record, "trwiktionary_content-20261213", "2026-12-14")  # type: ignore[attr-defined]
    assert document is not None
    assert document.metadata[REJECTION_KEY]["reason"] == "negated_ability_form"


def test_wikibooks_navigation_is_removed() -> None:
    text = (
        "# Kitap\n\n"
        "1. Program Nedir? Gelişim: %20\n"
        "2. Derleyici Gelişim: %00 (30 Ekim 2019 itibariyle)\n\n"
        "BEŞ inek Önceki 1 2 3 4 5 6 Sonraki\n\n"
        "Kitap geri dön\n\n"
        "Yazdırılabilir HTML Sürümü\n\n"
        "- rendre - geri dönmek, geri vermek"
    )
    assert strip_navigation(text) == (
        "# Kitap\n\n1. Program Nedir?\n2. Derleyici\n\nBEŞ inek\n\n"
        "- rendre - geri dönmek, geri vermek"
    )


def test_wikibooks_printable_copy_is_excluded() -> None:
    assert exclusion("Vikiçocuk:Renkler/Yazdırılabilir sürüm", [], []) == (
        "print_version",
        None,
    )
    assert exclusion("Vikiçocuk:Renkler", [], []) is None


def test_table_cells_with_attributes_are_not_box_parameters() -> None:
    source = (
        'Giriş.\n| colspan="5" style="border: none;"|Jesse bir portal bulur.\n|align=left| Paris'
    )
    lines = [e.text for e in page_structure(source).elements if isinstance(e, Line)]
    assert "Jesse bir portal bulur." in lines[0]
    assert "Paris" in lines[0]
    source = "Giriş.\n| şampiyon = [[Real Madrid CF|Real Madrid]]\nX bir kupadır."
    lines = [e.text for e in page_structure(source).elements if isinstance(e, Line)]
    assert lines == ["Giriş. X bir kupadır."]


def test_link_beside_a_bracketed_tag_is_not_a_nested_list() -> None:
    assert strip_leftover_markup("[[H2O]] [en]") == "H2O"
    assert strip_leftover_markup("x = [[1, 2], [3, 4]]") == "x = [[1, 2], [3, 4]]"
    assert (
        strip_leftover_markup("Pilot [[[Türkçe]]: Günler Sonra]") == "Pilot [Türkçe: Günler Sonra]"
    )


def test_links_in_brackets_and_math_in_a_line() -> None:
    ipa = "[[[benjamino]] [en:Help]](telaffuz)"
    assert strip_leftover_markup(ipa) == "[benjamino en:Help(telaffuz)"
    assert strip_leftover_markup("$[[3,4]]=3$ ve [[Burgtheater]]") == "$[[3,4]]=3$ ve Burgtheater"


def test_line_start_does_not_take_a_formula_end() -> None:
    text = "{\\displaystyle |q|<1} (için yakınsaktır."
    position = text.index("için")
    start = wiki_extract._back_over_lead(text, position, ["("])
    assert text[start:] == "(için yakınsaktır."
    assert wiki_extract._back_over_lead("a ; \\, b", 7, [";", "\\", ","]) == 2
