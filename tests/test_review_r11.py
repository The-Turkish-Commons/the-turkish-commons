"""Round-11 review (Grok's round-10 reply): superscripts in formulas, code lines with
a call after a full stop, a lone mark after a space and a third phone number."""

from the_turkish_commons.core.pii import mask_pii
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikipedia import clean_article_text, restore_superscripts


def test_superscript_is_not_raised_inside_a_formula() -> None:
    source = "Bir seri 3<sup>2</sup> ile başlar. <math>\\frac{1}{32}</math>"
    text = "$\\Bigg(\\frac{1}{18}+\\frac{1}{32}\\Bigg)$ ve 32"
    assert restore_superscripts(text, source) == text


def test_superscript_after_a_formula_is_still_raised() -> None:
    source = "<math>a^2</math> alanı 5 km<sup>2</sup> olan"
    assert restore_superscripts("$a^2$ alanı 5 km2 olan", source) == "$a^2$ alanı 5 km² olan"


def test_superscript_after_a_number_needs_the_same_neighbours() -> None:
    source = "Sayı 2<sup>32</sup>'dir ve 1 GHz = 10<sup>9</sup> Hz"
    text = "Sayı 232'dir ve 1 GHz = 109 Hz"
    assert restore_superscripts(text, source) == "Sayı 2³²'dir ve 1 GHz = 10⁹ Hz"
    # the same digits in a fraction or after another sign are left alone
    assert restore_superscripts("{1}{232} ve =109Hz", source) == "{1}{232} ve =109Hz"


def test_superscript_after_an_entity() -> None:
    source = "kütle 1,4&nbsp;&times;&nbsp;10<sup>9</sup>&nbsp;M"
    assert restore_superscripts("kütle 1,4 \u00d7 109 M", source) == "kütle 1,4 \u00d7 10⁹ M"


def test_superscript_is_not_raised_in_code() -> None:
    source = "x<sup>2</sup>"
    assert restore_superscripts("`x2` ve x2", source) == "`x2` ve x²"


def test_glued_full_stop_before_a_call_is_kept() -> None:
    assert clean_article_text("sonuc.Yazdir ();") == "sonuc.Yazdir ();"
    assert clean_article_text("nesne.Ekle (deger);") == "nesne.Ekle (deger);"
    assert clean_article_text("olur.Basit bir örnek;") == "olur. Basit bir örnek;"


def test_glued_full_stop_before_a_bracket_that_explains_a_word_is_split() -> None:
    assert (
        clean_article_text("ücreti ödemiştir.Galatasaray (futbol takımı), 20 Temmuz")
        == "ücreti ödemiştir. Galatasaray (futbol takımı), 20 Temmuz"
    )
    assert (
        clean_article_text("kullanmaktadır.Sugar (yazılım) adlı")
        == "kullanmaktadır. Sugar (yazılım) adlı"
    )
    assert (
        clean_article_text("arkadaşı.Zoofagus (Yaşam yiyen) hasta")
        == "arkadaşı. Zoofagus (Yaşam yiyen) hasta"
    )


def test_glued_full_stop_before_a_short_sentence_start() -> None:
    assert clean_article_text("gerekir.Bu bölümden") == "gerekir. Bu bölümden"
    assert clean_article_text("verin.Bu rezilliğe") == "verin. Bu rezilliğe"
    assert clean_article_text("harfi.Ng ile") == "harfi.Ng ile"


def test_lone_full_stop_after_a_space_loses_the_space() -> None:
    source = "Dosyayı [http://example.org/download.html download.html] .\n\nSonraki satır burada."
    text = "Dosyayı download.html . Sonraki satır burada."
    markdown = to_markdown(extract_article(text, source).blocks)
    assert "download.html.\n" in markdown


def test_third_phone_number_is_masked() -> None:
    result = mask_pii("Tel: 0312 204 87 51/0312 204 87 52/212 87 52")
    assert result.text == "Tel: <PHONE>/<PHONE>/<PHONE>"


def test_wikisource_rule_for_glued_sentences() -> None:
    from the_turkish_commons.core.wikipedia import space_glued_sentences

    text = "Acaba uyandı mı? dedim.Evin önüne\n```\nnesne.Yaz\n```\n| a.Bb |"
    assert space_glued_sentences(text) == (
        "Acaba uyandı mı? dedim. Evin önüne\n```\nnesne.Yaz\n```\n| a.Bb |"
    )
