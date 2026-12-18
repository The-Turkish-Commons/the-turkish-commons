"""Wikipedia A+ extraction on small synthetic wikitext / search-text pairs.

The first six tests reproduce the failure patterns found in the extraction pilot
(Phase 2 plan, section 4.1) with invented text.
"""

from __future__ import annotations

from the_turkish_commons.core.wiki_extract import (
    SMALL_GAP,
    Block,
    Extraction,
    OutputLine,
    extract_article,
    latex_math,
    strip_leftover_markup,
    to_markdown,
)
from the_turkish_commons.core.wikitext import (
    DROPPED_SECTIONS,
    TEMPLATE_MARK,
    Boundary,
    Code,
    Line,
    SectionHeading,
    WikitextOptions,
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


def test_unclosed_paragraph_tags_are_spaces() -> None:
    # mwparserfromhell leaves an unclosed <p> as text; MediaWiki starts a paragraph there.
    wikitext = "Telgraf şöyle başlıyordu: Erzurum<p>20/6/335</p>, gayet müstaceldir.<P>Son.\n"
    search_text = "Telgraf şöyle başlıyordu: Erzurum 20/6/335 , gayet müstaceldir. Son."
    markdown = to_markdown(extract_article(search_text, wikitext).blocks)
    assert "<" not in markdown
    assert "Erzurum 20/6/335" in markdown and "müstaceldir. Son." in markdown
    # At the start of a line the tag leaves nothing: a line that starts with a space
    # would be preformatted text, which keeps its wrapped lines apart.
    wikitext = (
        "Giriş cümlesi burada.\n\n<p >2018-19 sezonunda oynadığı 26\nmaçta 13 galibiyet aldı.\n"
    )
    search_text = "Giriş cümlesi burada. 2018-19 sezonunda oynadığı 26 maçta 13 galibiyet aldı."
    lines = [line for line in page_structure(wikitext).elements if isinstance(line, Line)]
    assert [line.pieces for line in lines] == [(), ()]  # no preformatted parts
    assert to_markdown(extract_article(search_text, wikitext).blocks) == (
        "Giriş cümlesi burada.\n\n2018-19 sezonunda oynadığı 26 maçta 13 galibiyet aldı."
    )


def test_spacer_templates_leave_nothing() -> None:
    # {{gap}} renders as an empty <span>: the search text runs the words together.
    wikitext = (
        "Altında imzalar vardı.\n\n15 K. Kumandanı{{gap|1em}}Kâzım Karabekir\n\n"
        "Sadrazam Paristen kovulmuştu ve İstanbuldan geçen ricalı siyasiye beyanat verdi.\n"
    )
    search_text = (
        "Altında imzalar vardı. 15 K. KumandanıKâzım Karabekir Sadrazam Paristen kovulmuştu "
        "ve İstanbuldan geçen ricalı siyasiye beyanat verdi."
    )
    spacers = WikitextOptions(spacers=frozenset({"Gap"}))
    lines = [
        element.tokens
        for element in page_structure(wikitext, spacers).elements
        if isinstance(element, Line)
    ]
    assert list(lines[1]) == ["15", "K", "KumandanıKâzım", "Karabekir"]
    extraction = extract_article(search_text, wikitext, spacers)
    assert extraction.stats.lines_located == 3
    markdown = to_markdown(extraction.blocks)
    assert markdown.count("Sadrazam Paristen kovulmuştu") == 1
    assert markdown.count("Karabekir") == 1
    # Without the option, each spacer is a template mark in the line's tokens.
    default = [line for line in page_structure(wikitext).elements if isinstance(line, Line)]
    assert TEMPLATE_MARK in default[1].tokens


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


def test_code_blocks() -> None:
    wikitext = (
        "Bir sınıf şöyle tanımlanır:\n"
        '<syntaxhighlight lang="csharp">\nclass A\n{\n    class B {}  \n}\n</syntaxhighlight>\n'
        '<source lang="csharp" enclose="none">B</source> sınıfı A sınıfının içindedir ve '
        '<syntaxhighlight lang="csharp" inline>new A()</syntaxhighlight> bir nesne oluşturur.\n\n'
        "<pre>\nif (x &lt; 3 &amp;&amp; y) {} <!-- not -->\n</pre>\n\n<source>\n\n</source>\n"
        "{{kod|y}} değişkeni koşulda kullanılır.\n"
    )
    search_text = (
        "Bir sınıf şöyle tanımlanır: class A { class B {} } B sınıfı A sınıfının içindedir ve "
        "new A() bir nesne oluşturur. if (x < 3 && y) {} <!-- not --> y değişkeni koşulda "
        "kullanılır."
    )
    csharp = "```csharp\nclass A\n{\n    class B {}\n}\n```"
    pre = "```\nif (x < 3 && y) {} <!-- not -->\n```"
    extraction = extract_article(search_text, wikitext)
    assert to_markdown(extraction.blocks) == (
        f"Bir sınıf şöyle tanımlanır:\n\n{csharp}\n\n"
        "B sınıfı A sınıfının içindedir ve new A() bir nesne oluşturur.\n\n"
        f"{pre}\n\ny değişkeni koşulda kullanılır."
    )
    assert [block.kind for block in extraction.blocks] == ["text", "code", "text", "code", "text"]
    stats = extraction.stats
    assert (stats.code_blocks, stats.code_located, stats.code_chars) == (
        2,
        2,
        len(csharp) + len(pre),
    )
    # The template output after the code is attached to its line, not taken for code.
    assert (stats.lines, stats.lines_located, stats.gaps_attached) == (3, 3, 1)
    assert (stats.cut_chars, stats.a_only_chars, stats.gaps_dropped) == (0, 0, 0)


def test_code_symbols_are_not_attached_to_the_next_line() -> None:
    wikitext = "Örnek:\n<pre>\nint f() { return 0; }\n</pre>\n{{kod|f}} sıfır döndürür.\n"
    search_text = "Örnek: int f() { return 0; } f sıfır döndürür."
    assert to_markdown(extract_article(search_text, wikitext).blocks) == (
        "Örnek:\n\n```\nint f() { return 0; }\n```\n\nf sıfır döndürür."
    )


def test_code_block_not_in_the_search_text() -> None:
    wikitext = "Önce bu satır gelir.\n<pre>\nkod satırı\n</pre>\nSonra bu satır gelir.\n"
    search_text = "Önce bu satır gelir. başka bir çıktı Sonra bu satır gelir."
    extraction = extract_article(search_text, wikitext)
    assert to_markdown(extraction.blocks) == (
        "Önce bu satır gelir.\n\n```\nkod satırı\n```\n\nSonra bu satır gelir."
    )
    assert (extraction.stats.code_located, extraction.stats.cut_chars) == (
        0,
        len("başka bir çıktı"),
    )


def test_code_keeps_comments_and_heading_lines() -> None:
    wikitext = (
        "<syntaxhighlight lang=wikitext>\n== Başlık ==\n<!-- açıklama -->\n</syntaxhighlight>\n"
        "<!-- gizli -->Metin.\n<nowiki>== Yazı ==</nowiki>\n"
    )
    structure = page_structure(wikitext)
    assert structure.elements[0] == Code(
        "```wikitext\n== Başlık ==\n<!-- açıklama -->\n```", ("Başlık", "açıklama")
    )
    assert [element.text for element in structure.elements[1:] if isinstance(element, Line)] == [
        "Metin. == Yazı =="
    ]
    assert not any(isinstance(element, SectionHeading) for element in structure.elements)


def test_code_block_fences() -> None:
    wikitext = "<syntaxhighlight lang=markdown>\n```python\nprint(1)\n```\n</syntaxhighlight>\n"
    structure = page_structure(wikitext)
    assert structure.elements == (
        Code("````markdown\n```python\nprint(1)\n```\n````", ("python", "print", "1")),
    )


def test_preformatted_lines_keep_their_lines() -> None:
    wikitext = (
        "Renkler şunlardır:\n blau = mavi\n   //rot = kırmızı\n"
        "Bu cümle önceki satırlara\neklenmez ama kendi satırına katılır.\n"
    )
    search_text = (
        "Renkler şunlardır: blau = mavi //rot = kırmızı Bu cümle önceki satırlara eklenmez ama "
        "kendi satırına katılır."
    )
    structure = page_structure(wikitext)
    (line,) = structure.elements
    assert isinstance(line, Line)
    assert [(piece.text, piece.indent) for piece in line.pieces] == [
        ("Renkler şunlardır:", 0),
        ("blau = mavi", 0),
        ("//rot = kırmızı", 2),
        ("Bu cümle önceki satırlara eklenmez ama kendi satırına katılır.", 0),
    ]
    assert structure.lines_joined == 4  # located as one paragraph, as before
    expected = (
        "Renkler şunlardır:\nblau = mavi\n  //rot = kırmızı\n"
        "Bu cümle önceki satırlara eklenmez ama kendi satırına katılır."
    )
    assert to_markdown(extract_article(search_text, wikitext).blocks) == expected
    # Not found in the search text: the wikitext rendering keeps the same lines.
    assert to_markdown(extract_article("Başka bir metin.", wikitext).blocks) == expected


def test_preformatted_piece_not_found_stays_on_the_previous_line() -> None:
    # A preformatted line is cut at its first word: template output before it stays above.
    wikitext = "Adımlar:\n {{adım|1}} başla\n bitir\n"
    search_text = "Adımlar: 1. adım: başla bitir"
    assert to_markdown(extract_article(search_text, wikitext).blocks) == (
        "Adımlar: 1. adım:\nbaşla\nbitir"
    )
    wikitext = "Adımlar şunlar:\n x y\n w z\nSon söz burada.\n"
    search_text = "Adımlar şunlar: x y q z Son söz burada."
    assert to_markdown(extract_article(search_text, wikitext).blocks) == (
        "Adımlar şunlar:\nx y q z\nSon söz burada."
    )


def test_preformatted_line_keeps_its_list_mark() -> None:
    # The "*" of " * Fiil kökü" starts its own line, not the end of the line above
    # ("Korece/.../Saygılı Düzey" ended its lines in " *").
    wikitext = (
        "Daha detaylı olarak:\n\n 1. Son ünlü ㅏ ise: -아요\n"
        "   * Kök ㅏ ile bitiyorsa tek ㅏ olur. → -ㅏ요\n"
        "   * Kök ㅗ ile bitiyorsa ㅘ olur. → -ㅘ요\n"
    )
    search_text = (
        "Daha detaylı olarak: 1. Son ünlü ㅏ ise: -아요 * Kök ㅏ ile bitiyorsa tek ㅏ olur. "
        "→ -ㅏ요 * Kök ㅗ ile bitiyorsa ㅘ olur. → -ㅘ요"
    )
    text = to_markdown(extract_article(search_text, wikitext).blocks)
    assert not any(line.endswith("*") for line in text.split("\n"))
    assert "  * Kök ㅏ ile bitiyorsa tek ㅏ olur. → -ㅏ요" in text.split("\n")
    assert "  * Kök ㅗ ile bitiyorsa ㅘ olur. → -ㅘ요" in text.split("\n")


def test_preformatted_line_glued_symbols_are_not_taken_twice() -> None:
    # "--Ozellik" starts at its own "--", not inside the "----------" line above.
    wikitext = "Çıktı şöyledir:\n set edildi: 1\n ----------\n --Ozellik get edildi\n"
    search_text = "Çıktı şöyledir: set edildi: 1 ---------- --Ozellik get edildi"
    text = to_markdown(extract_article(search_text, wikitext).blocks)
    assert text.split("\n")[-1] == "--Ozellik get edildi"
    assert "----------" in text


def test_heading_keys() -> None:
    assert heading_key("BİBLİYOGRAFİ") == "bibliyografi"
    assert heading_key(" Dış  Bağlantılar: ") == "dış bağlantılar"
    assert heading_key("Ayrıca bakınız") in DROPPED_SECTIONS
    assert heading_key("Eserleri") not in DROPPED_SECTIONS


def test_leftover_markup_is_removed() -> None:
    blocks = (
        Block(
            "text", (OutputLine("__NOTOC__"), OutputLine('Giriş <i id="mwAiY">metni</i> burada.'))
        ),
        Block("heading", (OutputLine("__İÇİNDEKİLER__"),), level=2),
        Block("heading", (OutputLine("<small>Tarih</small>"),), level=2),
        Block("text", (OutputLine("<noinclude>"),)),
        Block("table", (OutputLine("| <center> Takım | <center> Puan |\n|---|---|\n| A | 3 |"),)),
        Block("code", (OutputLine("```html\n<center>Ortalanmış metin</center>\n```"),)),
    )
    assert to_markdown(blocks) == (
        "Giriş metni burada.\n\n## Tarih\n\n| Takım | Puan |\n|---|---|\n| A | 3 |\n\n"
        "```html\n<center>Ortalanmış metin</center>\n```"
    )


def test_strip_leftover_markup() -> None:
    assert strip_leftover_markup('<b id="mwAB"><i id="mwAC">İç</i> içe</b>') == "İç içe"
    assert strip_leftover_markup("Satır bir\n__TOC__\n\nSatır iki") == "Satır bir\n\nSatır iki"
    assert strip_leftover_markup('| KOR<br id="mw9w"><br>Hot 100 |') == "| KOR<br>Hot 100 |"
    assert strip_leftover_markup("__TOC__ Giriş") == "Giriş"
    # Capitals in prose and other tags are left alone.
    assert strip_leftover_markup("__init__ ve <smallcaps>x</smallcaps>") == (
        "__init__ ve <smallcaps>x</smallcaps>"
    )


def test_code_blocks_keep_blank_lines_around_them() -> None:
    blocks = (
        Block("text", (OutputLine("Şimdi bu kuralları örneklendirelim:"),)),
        Block("code", (OutputLine("```csharp\nclass A {}\n```"),)),
        Block("text", (OutputLine("__TOC__ Burada B sınıfı A sınıfından türetilmiştir."),)),
    )
    assert to_markdown(blocks) == (
        "Şimdi bu kuralları örneklendirelim:\n\n```csharp\nclass A {}\n```\n\n"
        "Burada B sınıfı A sınıfından türetilmiştir."
    )


def _markdown(source: str, search_text: str) -> str:
    return to_markdown(extract_article(search_text, source).blocks)


def test_table_rows_opened_by_a_template_become_a_table() -> None:
    source = (
        "Seçimde ilçe belediye başkanları seçildi.\n\n{{Seçim tablosu|başlık=Sonuç}}\n"
        "! Parti !! Oy\n|-\n| ANAP || 120\n|-\n| DYP || 80\n|}\n\nSonuç böyle oldu."
    )
    assert _markdown(source, "Seçimde ilçe belediye başkanları seçildi. Sonuç böyle oldu.") == (
        "Seçimde ilçe belediye başkanları seçildi.\n\n"
        "| Parti | Oy |\n|---|---|\n| ANAP | 120 |\n| DYP | 80 |\n\nSonuç böyle oldu."
    )


def test_indented_table_with_pipe_templates() -> None:
    source = (
        'Beldeler şunlardır.\n\n::{| class="wikitable"\n! Belde {{!!}} Nüfus\n|-\n'
        "| Ayvacık {{!}}{{!}} 10\n|}\n\nSon söz burada."
    )
    assert _markdown(source, "Beldeler şunlardır. Son söz burada.") == (
        "Beldeler şunlardır.\n\n| Belde | Nüfus |\n|---|---|\n| Ayvacık | 10 |\n\nSon söz burada."
    )


def test_heading_inside_a_table_does_not_split_it() -> None:
    source = (
        'Oyuncular aşağıdadır.\n\n{| class="wikitable"\n! Ad !! Rol\n|-\n| Ali || Kahraman\n'
        "|-\n=== Yan roller ===\n|-\n| Veli || Kötü\n|}\n\nListe sona erdi."
    )
    assert _markdown(source, "Oyuncular aşağıdadır. Liste sona erdi.") == (
        "Oyuncular aşağıdadır.\n\n| Ad | Rol |\n|---|---|\n| Ali | Kahraman |\n| Veli | Kötü |"
        "\n\nListe sona erdi."
    )


def test_latex_math_keeps_the_tex() -> None:
    assert (
        latex_math(
            "Fonksiyon ψ ( z ) = Γ \N{PRIME} ( z ) Γ ( z ) "
            "{\\displaystyle \\psi (z)={\\frac {\\Gamma '(z)}{\\Gamma (z)}}} olarak tanımlanır."
        )
        == "Fonksiyon $\\psi (z)={\\frac {\\Gamma '(z)}{\\Gamma (z)}}$ olarak tanımlanır."
    )
    assert latex_math("göre: P 49 {\\displaystyle {\\mathfrak {P}}^{49}} ) Yunanca") == (
        "göre: ${\\mathfrak {P}}^{49}$ ) Yunanca"
    )
    assert latex_math("Formülsüz metin.") == "Formülsüz metin."


def test_leftover_links_edit_markers_and_empty_parentheses() -> None:
    assert strip_leftover_markup(
        "Böylece [Oxyrhynchus Papirüsleri|[Oxyrhynchus Papirüsler Koleksiyonu]]'na"
    ) == ("Böylece Oxyrhynchus Papirüsler Koleksiyonu'na")
    assert strip_leftover_markup("Hidrojen bağı[edit] Ana") == "Hidrojen bağı Ana"
    assert strip_leftover_markup("[değiştir] 5.5 volt") == "5.5 volt"
    assert strip_leftover_markup(
        "Önce\nLaTeX/Top · https://tr.wikibooks.org/w/index.php?title=x&action=edit\nSonra"
    ) == ("Önce\nSonra")
    assert strip_leftover_markup("Maldivce (Dhivehi veya Divehi (), resmî dil") == (
        "Maldivce (Dhivehi veya Divehi, resmî dil"
    )
    # Footnote marks, function calls and parentheses with text are left alone.
    assert strip_leftover_markup("[1] kaynak [a] b") == "[1] kaynak [a] b"
    assert strip_leftover_markup("print() ve f(x) (bkz.)") == "print() ve f(x) (bkz.)"


def test_shelf_links_are_removed() -> None:
    source = "Bu derste harfleri öğreniyoruz.\n\n[[Kitaplık:Dil|Dil kitaplığı]]"
    assert _markdown(source, "Bu derste harfleri öğreniyoruz. Dil kitaplığı") == (
        "Bu derste harfleri öğreniyoruz."
    )


def test_unbalanced_quotes_and_open_attribute_values_in_tables() -> None:
    source = (
        'Yapımlar aşağıdadır.\n\n{| class="wikitable"\n! Yıl !! Not\n|-\n'
        "| 2004 || ''Armada'''nın devamı.\n|-\n"
        '! style="background:#eee; width=" |Ödül\n| Akon\n|}\n\nListe bitti.'
    )
    assert _markdown(source, "Yapımlar aşağıdadır. Liste bitti.") == (
        "Yapımlar aşağıdadır.\n\n| Yıl | Not |\n|---|---|\n| 2004 | Armada'nın devamı. |\n"
        "| Ödül | Akon |\n\nListe bitti."
    )


def test_single_row_after_a_template_becomes_a_table() -> None:
    source = (
        "Görev boştur.\n\n{{Görevliler|başlık=Liste\n}}\n"
        "| colspan=\"8\"|''Boş'' (2024'ten beri)\n|}\n\nSon."
    )
    assert _markdown(source, "Görev boştur. Son.") == (
        "Görev boştur.\n\nBoş (2024'ten beri)\n\nSon."
    )


def test_table_markup_lines_are_dropped() -> None:
    assert strip_leftover_markup('Önce\n{| table width=100% | width=50% valign="top" |\nSonra') == (
        "Önce\nSonra"
    )
    assert strip_leftover_markup("| a | b |\n|---|---|\n| c | d |", table=True) == (
        "| a | b |\n|---|---|\n| c | d |"
    )


def test_navigation_lines_are_dropped() -> None:
    text = (
        "Tarif\nKokteyl listesine dön\nÖnceki ders -- Sonraki ders\n"
        "Dolaşım Önceki sayfa Sonraki sayfa\nÖnceki 1 2 3 Sonraki\nSon"
    )
    assert strip_leftover_markup(text) == "Tarif\nSon"
    # Prose that only mentions these words stays.
    kept = "Önceki derste sıfatları gördük, sonraki derste zarflar var."
    assert strip_leftover_markup(kept) == kept


def test_template_leftovers() -> None:
    assert strip_leftover_markup(
        "{{Takso memeli | ad = Cava | resim = x.jpg | dış = }} Cava kaplanı bir alt türdü."
    ) == ("Cava kaplanı bir alt türdü.")
    # An unclosed infobox takes the rest of the block with it.
    assert strip_leftover_markup("{{Ülke bilgi kutusu | adı = Lüks\n | nüfus = 5") == ""
    assert strip_leftover_markup("Vanikoridae {{Küçük|Gray, 1845]]") == "Vanikoridae Gray, 1845"
    assert strip_leftover_markup("Mitkin {{küçük|(Mitkin]]/[[Mitkin)}}") == (
        "Mitkin (Mitkin/Mitkin)"
    )
    assert strip_leftover_markup("LCCN-72085615-{{{3}}}") == "LCCN-72085615-"
    assert strip_leftover_markup("{{DISPLAYTITLE:Prison Break}}Prison Break yayını") == (
        "Prison Break yayını"
    )
    assert strip_leftover_markup("film (1926, {{IMDb'de film}} veri yok).") == (
        "film (1926, veri yok)."
    )
    assert strip_leftover_markup("590 mph (510 kn)}} hızla") == "590 mph (510 kn) hızla"
    # TeX braces in math are kept.
    assert strip_leftover_markup("Formül $\\frac{{a}}{b}$ burada.") == (
        "Formül $\\frac{{a}}{b}$ burada."
    )
    # In a table, an unclosed template does not remove the rows after it.
    assert strip_leftover_markup("| a | {{x\\|k=v | b |\n| c | d |", table=True) == (
        "| a | k=v | b |\n| c | d |"
    )


def test_flattened_table_paragraphs_are_dropped() -> None:
    block = Block("text", (OutputLine('{| class="wikitable"!Ad!Yıl |-|Ali|1990 |}'),))
    prose = Block("text", (OutputLine("Ali 1990'da doğdu."),))
    math = Block("text", (OutputLine("|x| $\\|f\\|_{r}|}$ eşitsizliği"),))
    assert (
        to_markdown([block, prose, math]) == "Ali 1990'da doğdu.\n\n|x| $\\|f\\|_{r}|}$ eşitsizliği"
    )
