"""Wikipedia A+ extraction on small synthetic wikitext / search-text pairs.

The first six tests reproduce the failure patterns found in the extraction pilot
(Phase 2 plan, section 4.1) with invented text.
"""

from __future__ import annotations

from the_turkish_commons.core.wiki_extract import (
    SMALL_GAP,
    Extraction,
    extract_article,
    to_markdown,
)
from the_turkish_commons.core.wikitext import (
    DROPPED_SECTIONS,
    TEMPLATE_MARK,
    Boundary,
    Line,
    SectionHeading,
    heading_key,
    page_structure,
)


def kinds(extraction: Extraction) -> list[tuple[str, list[str]]]:
    return [(block.kind, [line.origin for line in block.lines]) for block in extraction.blocks]


def test_dropped_section_variants() -> None:
    """Heading variants of left-out sections (case, punctuation) are matched."""
    wikitext = (
        "'''Kuzgun Vadisi''' bir romandır. Yazar onu 1969 yılında yayımladı.\n\n"
        "== Konu ==\nRoman bir şirketin çöküşünü anlatır.\n\n"
        "== BİBLİYOGRAFİ ==\n* Birinci baskı, 1969.\n* İkinci baskı, 1977.\n\n"
        "== Dış Bağlantılar: ==\n* [http://example.org Resmî site]\n"
    )
    search_text = (
        "Kuzgun Vadisi bir romandır. Yazar onu 1969 yılında yayımladı. Roman bir şirketin "
        "çöküşünü anlatır. Birinci baskı, 1969. İkinci baskı, 1977. Resmî site"
    )
    extraction = extract_article(search_text, wikitext)
    assert to_markdown(extraction.blocks) == (
        "Kuzgun Vadisi bir romandır. Yazar onu 1969 yılında yayımladı.\n\n"
        "## Konu\n\nRoman bir şirketin çöküşünü anlatır."
    )
    assert extraction.dropped_sections == ("BİBLİYOGRAFİ", "Dış Bağlantılar:")
    assert extraction.stats.cut_chars == len("Birinci baskı, 1969. İkinci baskı, 1977. Resmî site")


def test_box_title_is_not_attached_without_evidence() -> None:
    """A box template's title, bare in the search text, is not glued to a paragraph."""
    wikitext = (
        "Oyun 2017 yılında piyasaya çıktı ve olumlu eleştiriler aldı.\n"
        "{{Puan kutusu\n| başlık = Değerlendirme\n| puan1 = 8/10\n}}\n"
        "Genişleme paketi dört yeni mevsim ekledi.\n"
    )
    search_text = (
        "Oyun 2017 yılında piyasaya çıktı ve olumlu eleştiriler aldı. Değerlendirme "
        "Genişleme paketi dört yeni mevsim ekledi."
    )
    extraction = extract_article(search_text, wikitext)
    assert to_markdown(extraction.blocks) == (
        "Oyun 2017 yılında piyasaya çıktı ve olumlu eleştiriler aldı.\n\n"
        "Genişleme paketi dört yeni mevsim ekledi."
    )
    assert (extraction.stats.gaps_dropped, extraction.stats.gap_chars_dropped) == (1, 13)


def test_wrapped_lines_are_one_paragraph() -> None:
    wikitext = (
        "'''Örnek Devleti''' ({{dil-de|Beispielstaat}}),\n1955 yılında kurulan bir devlettir.\n"
    )
    search_text = "Örnek Devleti (Almanca: Beispielstaat), 1955 yılında kurulan bir devlettir."
    assert page_structure(wikitext).lines_joined == 1
    assert to_markdown(extract_article(search_text, wikitext).blocks) == search_text


def test_anchors_do_not_cross_templates() -> None:
    """The start anchor comes from the words before the template, not across it."""
    wikitext = (
        "'''Örnekköy İstasyonu''' ({{dil-de|Bahnhof Örnekköy}}) Örnekköy ilçesinde bir istasyondur."
    )
    search_text = (
        "Örnekköy İstasyonu (Almanca: Bahnhof Örnekköy) Örnekköy ilçesinde bir istasyondur."
    )
    assert to_markdown(extract_article(search_text, wikitext).blocks) == search_text


def test_line_beyond_the_window_and_generated_list() -> None:
    """Template output can push a line past the search window; it is found by a unique
    anchor, and the generated text is kept as its own block. A short line inside that
    text is not repeated from the wikitext."""
    films = " ".join(f"Film{i} ({1950 + i % 50})" for i in range(300))
    wikitext = (
        "Oyuncu birçok filmde rol aldı ve ödüller kazandı.\n\n{{Filmografi listesi}}\n\n"
        "Kısa satır.\n\nSonraki yıllarda tiyatroya geri döndü ve yönetmenlik yaptı.\n"
    )
    search_text = (
        f"Oyuncu birçok filmde rol aldı ve ödüller kazandı. {films} Kısa satır. "
        "Sonraki yıllarda tiyatroya geri döndü ve yönetmenlik yaptı."
    )
    extraction = extract_article(search_text, wikitext)
    assert kinds(extraction) == [("text", ["a"]), ("a_only", ["a"]), ("text", ["a"])]
    assert extraction.blocks[1].lines[0].text == f"{films} Kısa satır."
    stats = extraction.stats
    assert (stats.lines, stats.lines_located, stats.fallback_lines) == (3, 2, 0)
    assert stats.a_only_chars == len(f"{films} Kısa satır.")


def test_fallback_kept_when_a_word_is_not_in_the_generated_text() -> None:
    """A line is only left to the generated block if all of its words are in it: here the
    block repeats "Model Alfa" but not "505", which would otherwise be lost."""
    generated = " ".join(f"Model Alfa {100 + i}" for i in range(200))
    wikitext = (
        "Ürün ailesi şöyledir.\n\n{{Ürün tablosu}}\n\nModel Alfa 505.\n\n"
        "Son paragraf burada yer alır ve biter.\n"
    )
    search_text = f"Ürün ailesi şöyledir. {generated} Son paragraf burada yer alır ve biter."
    extraction = extract_article(search_text, wikitext)
    assert kinds(extraction) == [
        ("text", ["a"]),
        ("a_only", ["a"]),
        ("text", ["b"]),
        ("text", ["a"]),
    ]
    assert extraction.blocks[2].lines[0].text == "Model Alfa 505."


def test_lines_missing_from_the_search_text_keep_the_wikitext() -> None:
    wikitext = (
        "Albüm 2001 yılında yayımlandı.\n\n=== Şarkı listesi ===\n"
        "# Birinci şarkı\n# İkinci şarkı\n# Üçüncü şarkı\n\nAlbüm listelerde ilk ona girdi.\n"
    )
    search_text = "Albüm 2001 yılında yayımlandı. Albüm listelerde ilk ona girdi."
    extraction = extract_article(search_text, wikitext)
    assert to_markdown(extraction.blocks) == (
        "Albüm 2001 yılında yayımlandı.\n\n### Şarkı listesi\n\n"
        "1. Birinci şarkı\n2. İkinci şarkı\n3. Üçüncü şarkı\n\nAlbüm listelerde ilk ona girdi."
    )
    assert kinds(extraction)[2] == ("text", ["b", "b", "b"])
    assert (extraction.stats.fallback_lines, extraction.stats.fallback_chars) == (3, 37)


def test_small_gap_attached_with_template_evidence() -> None:
    """Text before a line that starts with a template belongs to that line."""
    wikitext = (
        "Önceki paragraf burada biter.\n\n{{lang|fr|Bonjour}} kelimesi selam anlamına gelir.\n"
    )
    search_text = "Önceki paragraf burada biter. Bonjour kelimesi selam anlamına gelir."
    extraction = extract_article(search_text, wikitext)
    assert [block.lines[0].text for block in extraction.blocks] == [
        "Önceki paragraf burada biter.",
        "Bonjour kelimesi selam anlamına gelir.",
    ]
    assert extraction.stats.gaps_attached == 1


def test_small_gap_glued_to_a_word_is_attached() -> None:
    wikitext = "İlk cümle burada.\n\nKasabanın {{nüfus}} kişilik nüfusu vardır.\n"
    search_text = "İlk cümle burada. Kasabanın 12.345 kişilik nüfusu vardır."
    extraction = extract_article(search_text, wikitext)
    assert extraction.blocks[1].lines[0].text == "Kasabanın 12.345 kişilik nüfusu vardır."


def test_inline_template_output_is_kept() -> None:
    wikitext = "Dağın yüksekliği {{convert|3000|m}} olarak ölçülmüştür."
    search_text = "Dağın yüksekliği 3.000 metre (9.800 ft) olarak ölçülmüştür."
    assert to_markdown(extract_article(search_text, wikitext).blocks) == search_text


def test_gallery_captions_are_cut() -> None:
    wikitext = (
        "Birinci paragraf burada yer alıyor.\n\n<gallery>\nDosya:A.jpg|Birinci resim altyazısı\n"
        "</gallery>\n\nİkinci paragraf burada yer alıyor.\n"
    )
    search_text = (
        "Birinci paragraf burada yer alıyor. Birinci resim altyazısı İkinci paragraf burada "
        "yer alıyor."
    )
    extraction = extract_article(search_text, wikitext)
    assert "altyazısı" not in to_markdown(extraction.blocks)
    assert extraction.stats.cut_chars == len("Birinci resim altyazısı")


def test_references_comments_links_and_empty_headings() -> None:
    wikitext = (
        "Giriş cümlesi burada yer alır.<ref>Kaynak metni 2001.</ref> <!-- gizli not -->\n\n"
        "== Boş bölüm ==\n\n== Tarih ==\n=== Erken dönem ===\nErken dönemde kasaba küçüktü.\n\n"
        "[[Kategori:Örnek]]\n[[Dosya:Resim.jpg|küçükresim|Altyazı]]\n[[en:Example]]\n"
    )
    search_text = "Giriş cümlesi burada yer alır. Erken dönemde kasaba küçüktü. Kaynak metni 2001."
    extraction = extract_article(search_text, wikitext)
    assert to_markdown(extraction.blocks) == (
        "Giriş cümlesi burada yer alır.\n\n## Tarih\n\n### Erken dönem\n\n"
        "Erken dönemde kasaba küçüktü."
    )
    assert extraction.stats.cut_chars == len("Kaynak metni 2001.")


def test_list_markdown() -> None:
    wikitext = "* Bir\n** İki\n* Üç\n# Dört\n# Beş\n#* Altı\n# Yedi\n; Terim : Açıklama\n"
    search_text = "Bir İki Üç Dört Beş Altı Yedi Terim Açıklama"
    assert to_markdown(extract_article(search_text, wikitext).blocks) == (
        "- Bir\n  - İki\n- Üç\n1. Dört\n2. Beş\n  - Altı\n3. Yedi\nTerim Açıklama"
    )


def test_nothing_located() -> None:
    wikitext = "Bu satır arama metninde yok."
    extraction = extract_article("Tamamen başka bir metin.", wikitext)
    assert to_markdown(extraction.blocks) == "Bu satır arama metninde yok."
    assert extraction.stats.cut_chars == len("Tamamen başka bir metin.")
    assert extract_article("", "").blocks == ()


def test_long_gap_between_lines_is_kept_once() -> None:
    generated = " ".join(f"öğe{i}" for i in range(SMALL_GAP + 1))
    wikitext = "Birinci satır burada.\n\n{{Kutu}}\n\nİkinci satır burada.\n"
    search_text = f"Birinci satır burada. {generated} İkinci satır burada."
    extraction = extract_article(search_text, wikitext)
    assert [block.kind for block in extraction.blocks] == ["text", "a_only", "text"]
    assert extraction.blocks[1].lines[0].text == generated


def test_structure_elements() -> None:
    wikitext = (
        "''Kapanmayan italik giriş.\n\n== Bölüm ==\nMetin {{şablon}} burada.\n"
        "{{Bilgi kutusu}}\n\n== Notlar ==\nNot metni.\n=== Alt not ===\nAlt metin.\n"
        "== Son ==\n<gallery>\nDosya:B.jpg|Yazı\n</gallery>\n"
    )
    structure = page_structure(wikitext)
    assert structure.elements == (
        Line("Kapanmayan italik giriş.", ("Kapanmayan", "italik", "giriş"), 1),
        SectionHeading("Bölüm", 2),
        Line("Metin burada.", ("Metin", TEMPLATE_MARK, "burada"), 2),
        Boundary("box"),
        Boundary("section", "Notlar", 2),
        SectionHeading("Son", 2),
        Boundary("gallery", "gallery"),
    )
    assert structure.dropped_sections == ("Notlar",)


def test_heading_keys() -> None:
    assert heading_key("BİBLİYOGRAFİ") == "bibliyografi"
    assert heading_key(" Dış  Bağlantılar: ") == "dış bağlantılar"
    assert heading_key("Ayrıca bakınız") in DROPPED_SECTIONS
    assert heading_key("Eserleri") not in DROPPED_SECTIONS
