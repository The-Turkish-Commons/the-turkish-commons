"""core.pdf: reading untrusted PDFs, layout cleanup, apparatus removal and the PDF checks.

Every PDF here is synthetic (``tests/pdf_fixtures.py``); the repository holds no real PDF."""

from __future__ import annotations

import pytest

from pdf_fixtures import make_pdf
from the_turkish_commons.core.license_marks import LicenseName
from the_turkish_commons.core.pdf import (
    PdfLimits,
    PdfLine,
    PdfPage,
    PdfRejected,
    ai_generation_statement,
    article_text,
    check_pdf_bytes,
    clean_text,
    full_text,
    garbled_ratio,
    join_lines,
    pdf_license_conflicts,
    read_pdf,
    remove_author_lines,
    remove_tables,
    strip_apparatus,
)
from the_turkish_commons.core.pii import is_valid_orcid, mask_pii

PROSE = "of the body text runs on across the whole width of the page like ordinary prose."
WORDS = (
    "alpha",
    "bravo",
    "charlie",
    "delta",
    "echo",
    "foxtrot",
    "golf",
    "hotel",
    "india",
    "juliet",
    "kilo",
    "lima",
    "mike",
)


def _body(page: int, lines: int = 30) -> list[tuple[float, float, float, str]]:
    return [
        (72, 760 - 14 * i, 11, f"Page {WORDS[page]} line {WORDS[i % 13]}{i} {PROSE}")
        for i in range(lines)
    ]


# -- reading ----------------------------------------------------------------------------------


def test_signature_and_size_are_checked_before_parsing() -> None:
    with pytest.raises(PdfRejected) as error:
        check_pdf_bytes(b"<!DOCTYPE html><html>Just a moment...</html>")
    assert error.value.reason == "not_pdf"
    with pytest.raises(PdfRejected) as error:
        check_pdf_bytes(b"%PDF-1.4" + b"0" * 100, PdfLimits(max_bytes=50))
    assert error.value.reason == "too_large"


def test_read_pdf_returns_lines_with_heights_and_hyphen_flag() -> None:
    body = _body(1)
    body[5] = (72, 690, 11, "and this word is hyphen-")
    body[6] = (72, 676, 11, "ated across the line break in running text of the page.")
    body.append((72, 60, 8, "1 A footnote in small type."))
    pages = read_pdf(make_pdf([body]))
    assert len(pages) == 1
    texts = [line.text for line in pages[0].lines]
    assert (
        "and this word is hyphen\x02ated across the line break in running text of the page."
        in texts
    )
    note = next(line for line in pages[0].lines if line.text.startswith("1 A footnote"))
    prose = next(line for line in pages[0].lines if line.text.startswith("Page bravo line alpha0"))
    assert note.height < prose.height
    assert note.y < prose.y


def test_read_pdf_limits_pages_and_needs_a_text_layer() -> None:
    with pytest.raises(PdfRejected) as error:
        read_pdf(make_pdf([_body(1), _body(2), _body(3)]), PdfLimits(max_pages=2))
    assert error.value.reason == "too_many_pages"
    with pytest.raises(PdfRejected) as error:
        read_pdf(make_pdf([[(72, 700, 11, "x")]]))
    assert error.value.reason == "no_text_layer"


def test_read_pdf_rejects_a_broken_file() -> None:
    with pytest.raises(PdfRejected) as error:
        read_pdf(b"%PDF-1.4\n" + b"not a pdf body " * 40)
    assert error.value.reason == "unreadable"


def test_article_text_drops_headers_page_numbers_and_footnotes() -> None:
    pages = []
    for number in range(1, 5):
        lines = [(72, 800, 8, "Journal of Synthetic Studies 2026"), *_body(number, 25)]
        lines.append((72, 80, 8, f"{number} A footnote about {WORDS[number]} in small type."))
        lines.append((290, 40, 11, str(100 + number)))
        pages.append(lines)
    result = article_text(read_pdf(make_pdf(pages)))
    assert "Journal of Synthetic Studies" not in result.text
    assert "A footnote" not in result.text
    assert "\n101\n" not in f"\n{result.text}\n"
    assert "Page echo line kilo23" in result.text
    # the page numbers repeat at the page edge once digits are folded, like a running footer
    assert result.removed == {"header_footer": 8, "footnote": 4}


def test_article_text_drops_a_four_line_running_header() -> None:
    header = (
        "doi: 10.0000/sbx.12 url: https://doi.org/10.0000/sbx.12",
        "E-ISSN: 0000-000X",
        "www.example.org",
        "Example Journal of Studies, 6 (2), 230-249, 2019",
    )
    pages = []
    for number in range(1, 5):
        lines = [(72, 812 - 12 * row, 8, text) for row, text in enumerate(header)]
        pages.append([*lines, *_body(number, 25)])
    result = article_text(read_pdf(make_pdf(pages)))
    assert "doi.org" not in result.text
    assert "www.example.org" not in result.text
    assert "Example Journal of Studies" not in result.text  # the fourth line from the top
    assert "Page echo line kilo23" in result.text
    assert result.removed == {"header_footer": 16}


# -- layout functions -------------------------------------------------------------------------


def test_join_lines_joins_hyphenation_and_keeps_real_hyphens() -> None:
    lines = [
        "Türk-Yunan ilişkileri üzerine yazılan bu uzun satır, bir paragrafın ilk satırıdır ve",
        "devam eden satırda karşılaştı\x02",
        "rılmalı bir sözcük bölünmüştür; paragraf burada daha da sürer ve uzun bir satırla biter",
        "Kısa son satır.",
        "Yeni paragraf, önceki kısa satırın ardından başlayan uzun bir satırla burada açılıyor.",
    ]
    text = join_lines(lines)
    assert "Türk-Yunan" in text
    assert "karşılaştırılmalı" in text
    assert text.count("\n\n") == 1
    assert text.split("\n\n")[1].startswith("Yeni paragraf")


def test_join_lines_starts_paragraphs_at_headings_and_labels() -> None:
    text = join_lines(
        [
            "Bir giriş cümlesi uzun bir satır olarak burada yer alıyor ve",
            "Kaynakça",
            "Yazar, A. (2020). Kitap.",
            "Abstract: English text.",
        ]
    )
    assert text.split("\n\n") == [
        "Bir giriş cümlesi uzun bir satır olarak burada yer alıyor ve",
        "Kaynakça",
        "Yazar, A. (2020). Kitap.",
        "Abstract: English text.",
    ]


def test_remove_tables_drops_numeric_runs_and_captions() -> None:
    def line(text: str) -> PdfLine:
        return PdfLine(text, 10, 500)

    lines = [
        line("Bu paragraf normal bir cümledir ve korunmalıdır."),
        line("Tablo 2: Katılımcıların yaş dağılımı"),
        line("Yaş"),
        line("18-25"),
        line("42"),
        line("26-35"),
        line("17"),
        line("Sonraki paragraf da korunur."),
    ]
    kept, removed = remove_tables(lines)
    assert [item.text for item in kept] == [
        "Bu paragraf normal bir cümledir ve korunmalıdır.",
        "Sonraki paragraf da korunur.",
    ]
    assert removed == 6


def test_footnotes_need_both_smaller_type_and_a_place_below_the_body() -> None:
    page = PdfPage(
        1,
        595,
        842,
        (
            PdfLine("Body line at the top of the page in body type.", 13, 700),
            PdfLine("A smaller block quotation between body lines.", 10, 650),
            PdfLine("Body line in body type lower down the page.", 13, 400),
            PdfLine("12 A footnote below the body.", 10, 100),
        ),
    )
    result = article_text([page])
    assert "block quotation" in result.text
    assert "footnote" not in result.text


# -- apparatus --------------------------------------------------------------------------------


def test_strip_apparatus_keeps_the_turkish_abstract_and_body_only() -> None:
    text = "\n\n".join(
        [
            "Synthetic Journal of Studies e-ISSN 0000-0000 DOI: 10.0000/x",
            "MAKALE BAŞLIĞI",
            "Ad SOYAD, Örnek Üniversitesi",
            "Öz",
            "Bu çalışma örnek bir konuyu inceler.",
            "Anahtar Kelimeler: örnek, deneme",
            "Abstract",
            "This study examines a sample topic.",
            "Keywords: sample, test",
            "Giriş",
            "Gövde metni burada başlar ve sürer.",
            "Geliş Tarihi: 01.01.2026 Kabul Tarihi: 02.02.2026",
            "Yapay Zekâ Kullanım Beyanı: Bu çalışmada yapay zekâ kullanılmamıştır.",
            "Kaynakça",
            "Yazar, A. (2020). Bir kitap. Ankara.",
            "Extended Abstract",
            "This extended abstract repeats the study in English.",
        ]
    )
    body, removed = strip_apparatus(text)
    assert body.split("\n\n") == [
        "Öz",
        "Bu çalışma örnek bir konuyu inceler.",
        "Anahtar Kelimeler: örnek, deneme",
        "Giriş",
        "Gövde metni burada başlar ve sürer.",
    ]
    assert removed == {
        "front_matter": 3,
        "foreign_abstract": 3,
        "metadata": 1,
        "declaration": 1,
        "references": 2,
        "extended_abstract": 2,
    }


def test_an_abstract_without_keywords_line_stops_after_a_few_paragraphs() -> None:
    paragraphs = ["Abstract", "English text."] + [f"Türkçe paragraf {i}." for i in range(10)]
    body, removed = strip_apparatus("\n\n".join(paragraphs))
    assert removed["foreign_abstract"] == 4
    assert body.split("\n\n")[0] == "Türkçe paragraf 2."
    assert len(body.split("\n\n")) == 8


def test_extended_abstract_before_the_body_ends_at_the_introduction() -> None:
    body, removed = strip_apparatus(
        "\n\n".join(["Extended Abstract", "English summary.", "Giriş", "Gövde."])
    )
    assert body == "Giriş\n\nGövde."
    assert removed == {"extended_abstract": 2}


# -- characters and checks --------------------------------------------------------------------


def test_clean_text_normalizes_and_repairs_dotted_i() -> None:
    decomposed = "Deyi\u0307mlerde c\u0327ok\x0f"
    assert clean_text(decomposed) == "Deyimlerde çok"


def test_garbled_ratio_counts_broken_character_maps() -> None:
    assert garbled_ratio("Türkçe metin düzgün okunuyor ve hiçbir sorun yok.") == 0.0
    assert garbled_ratio("Araştırma Der1isi, Geo1raphy ve (cid:12)(cid:13) bozuk.") > 0.2
    assert garbled_ratio("1234 5678") == 1.0
    # glyphs read as punctuation and digits: few letters among the visible characters
    assert garbled_ratio("Öz 6-( . -).3 7) 8/9 -(./( /( 80 0:0 <8 8)-)./9 /=8/( )2(.( .>") == 1.0


def test_pdf_license_conflicts() -> None:
    page = LicenseName("by", "4.0")
    conflicts, _ = pdf_license_conflicts(
        "Bu eser Creative Commons Atıf 4.0 Lisansı ile lisanslanmıştır. This work is licensed "
        "under Creative Commons Attribution-NonCommercial 4.0 International License.",
        page,
    )
    assert conflicts == ["CC-BY-NC-4.0"]
    assert pdf_license_conflicts("© 2026 Yazar. Bu makale CC BY 4.0 lisanslıdır.", page) == (
        [],
        ["CC-BY-4.0"],
    )
    assert pdf_license_conflicts("© 2026 Dergi. Tüm hakları saklıdır.", page)[0] == [
        "all_rights_reserved"
    ]
    assert pdf_license_conflicts("Licensed under CC BY 3.0.", page)[0] == ["CC-BY-3.0"]


def test_full_text_keeps_everything_for_the_checks() -> None:
    page = PdfPage(
        1, 595, 842, (PdfLine("header line", 5, 800), PdfLine("hyph\x02 enated", 10, 500))
    )
    assert full_text([page]) == "header line\nhyphenated"


@pytest.mark.parametrize(
    "text",
    [
        "Bu makale ChatGPT kullanılarak Türkçeye çevrilmiştir.",
        "Bu çalışmanın metni yapay zekâ ile üretilmiştir.",
        "This article was translated using DeepL by the authors.",
        "The authors used ChatGPT to translate the manuscript into Turkish.",
    ],
)
def test_ai_generation_statement_found(text: str) -> None:
    assert ai_generation_statement(f"Giriş metni. {text} Sonraki cümle.") is not None


@pytest.mark.parametrize(
    "text",
    [
        "Bu çalışmanın hazırlanma sürecinde yapay zekâ ile üretilmiş içerik kullanılmamıştır.",
        "No AI tools were used and this article was not translated using DeepL.",
        "Weisman (2021), bir yapay zekâ programı tarafından oluşturulan metinleri inceler.",
        "This article examines the challenges generated by artificial intelligence (AI).",
        "Bu araştırmada ChatGPT ile oluşturulmuş görseller yer almaktadır.",
        "Uzmanlara göre yapay zekâ aracılığı ile oluşturulan metinlerin kalitesi düşüktür.",
    ],
)
def test_ai_generation_statement_ignores_negations_and_studies(text: str) -> None:
    assert ai_generation_statement(text) is None


def test_orcid_ids_are_masked_when_their_check_character_is_valid() -> None:
    assert is_valid_orcid("0000-0002-1825-0097")
    assert is_valid_orcid("https://orcid.org/0000-0002-1694-233X")
    assert not is_valid_orcid("0000-0002-1825-0098")
    masked = mask_pii("ORCID: https://orcid.org/0000-0002-1825-0097, kod 1234-5678-9012-3456")
    assert masked.text == "ORCID: <ORCID>, kod 1234-5678-9012-3456"
    assert masked.changes == {"orcid": 1}


def _line(text: str) -> PdfLine:
    return PdfLine(text, 11.0, 0.0)


def test_author_contact_lines_and_their_affiliations_are_removed() -> None:
    lines = [
        _line("Makale Başlığı Üzerine Bir İnceleme"),
        _line("Ad SOYAD"),
        _line("Dr. Öğr. Üyesi, Örnek Üniversitesi, Edebiyat Fakültesi, Tarih Bölümü,"),
        _line("ad.soyad@ornek.edu.tr, ORCID: 0000-0002-1825-0097"),
        _line("Bu makale bir üniversitede yapılan çalışmayı anlatır ve sürer."),
        _line("Gövde metni burada devam eder ve @kullanici adı geçer."),
    ]
    kept, removed = remove_author_lines(lines)
    assert [line.text for line in kept] == [
        "Makale Başlığı Üzerine Bir İnceleme",
        "Ad SOYAD",
        "Bu makale bir üniversitede yapılan çalışmayı anlatır ve sürer.",
        "Gövde metni burada devam eder ve @kullanici adı geçer.",
    ]
    assert removed == 2


def test_informant_list_at_the_end_is_removed_with_what_follows() -> None:
    body = [f"Gövde paragrafı {i} uzun bir cümleyle sürüp gider ve konu işlenir." for i in range(8)]
    text = "\n\n".join(
        [
            *body,
            "Kaynak Kişiler Ali VELİ, 65 yaşında, ilkokul mezunu, Köyde ikâmet etmektedir.",
            "Ayşe YILMAZ, 70 yaşında, ev hanımı, Köyde ikâmet etmektedir.",
        ]
    )
    stripped, removed = strip_apparatus(text)
    assert stripped == "\n\n".join(body)
    assert removed == {"informants": 2}


def test_an_early_informants_heading_is_body_text() -> None:
    text = "\n\n".join(["Kaynak Kişiler", "Derlemede on iki kişiyle görüşüldü.", "Gövde."])
    stripped, removed = strip_apparatus(text)
    assert stripped == text
    assert removed == {}


def test_informant_fields_in_catalogue_entries_are_removed() -> None:
    entry = (
        "Ürünün Yöredeki Adı: Atkılı Kaynak Kişi: Fadime ATİK, 68 yaşında, Antalya doğumlu "
        "Görüşme Tarihi: 18.10.2003 Dal Yanış: motif açıklaması sürer."
    )
    stripped, removed = strip_apparatus(entry)
    assert "Fadime" not in stripped
    assert "Görüşme Tarihi: 18.10.2003 Dal Yanış" in stripped
    assert removed == {"informant_field": 1}


def test_a_reference_list_without_heading_is_cut_from_the_end() -> None:
    body = [
        f"Gövde paragrafı {i} uzun bir cümleyle sürüp gider ve konu işlenir." for i in range(12)
    ]
    references = " ".join(
        f"Yazar{i}, A. (20{10 + i}). Kitap adı {i}. Ankara: Yayınevi." for i in range(6)
    )
    text = "\n\n".join([*body, "Son paragraf sonuçla biter. KAYNAKÇA " + references])
    stripped, removed = strip_apparatus(text)
    assert stripped == "\n\n".join([*body, "Son paragraf sonuçla biter."])
    assert removed == {"references": 1}


def test_citations_in_the_body_are_not_a_reference_list() -> None:
    body = " ".join(
        f"Bu görüşü Yazar{i}, A. (2020) da paylaşır ve uzun bir tartışmayla açıklar, "
        "konunun ayrıntıları burada sayfalarca sürer ve okuyucuya yeni bilgiler sunar."
        for i in range(10)
    )
    stripped, removed = strip_apparatus(body)
    assert stripped == body
    assert removed == {}


def test_a_bibliography_article_is_not_cut_in_half() -> None:
    entries = [
        f"Yazar{i}, A. (20{10 + i % 10}). Kitap adı {i}. Ankara: Yayınevi." for i in range(40)
    ]
    text = "\n\n".join(["Giriş paragrafı kısa bir açıklama yapar.", " ".join(entries)])
    stripped, removed = strip_apparatus(text)
    assert stripped == text
    assert removed == {}
