"""Round-10 self-review, fourth sample: closing brackets, Wiktionary readings, Shift JIS
quotes in mevzuat, indented Wikisource paragraphs, "as of" keys and chart labels."""

from the_turkish_commons.core.mevzuat import html_to_text
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikipedia import clean_article_text
from the_turkish_commons.core.wikisource import indented_paragraphs
from the_turkish_commons.core.wiktionary import _split_readings


def test_closing_bracket_after_a_space_stays_with_its_line() -> None:
    source = (
        "Giriş cümlesi burada yazılıdır.\n\n"
        "* What is your name? (Senin adın nedir?)\n"
        "* My name is ... (Benim adım ...)\n\n"
        "Sonraki paragraf burada devam eder."
    )
    text = (
        "Giriş cümlesi burada yazılıdır. What is your name? (Senin adın nedir?) "
        "My name is ... (Benim adım ...) Sonraki paragraf burada devam eder."
    )
    markdown = to_markdown(extract_article(text, source).blocks)
    assert "- My name is ... (Benim adım ...)\n" in markdown


def test_closing_bracket_of_the_last_line_is_kept() -> None:
    markdown = to_markdown(
        extract_article("Son satır (örnek ...) Kaynakça", "Son satır (örnek ...)").blocks
    )
    assert markdown == "Son satır (örnek ...)"


def test_bracket_not_in_the_wikitext_line_is_not_taken() -> None:
    markdown = to_markdown(
        extract_article("Son satır örnek ... ) Kaynakça", "Son satır örnek ...").blocks
    )
    assert ")" not in markdown


def test_wiktionary_readings_are_separated() -> None:
    tags = [
        "ikinci",
        "tekil",
        "şahıs",
        "belirtme",
        "çoğul",
        "üçüncü",
        "tekil",
        "şahıs",
        "belirtme",
        "çoğul",
    ]
    assert _split_readings(tags) == [
        "ikinci tekil şahıs belirtme çoğul",
        "üçüncü tekil şahıs belirtme çoğul",
    ]
    tags = ["çoğul", "üçüncü", "tekil", "şahıs", "iyelik", "çoğul"]
    assert _split_readings(tags) == ["çoğul", "üçüncü tekil şahıs iyelik çoğul"]
    tags = [
        "tamlayan",
        "tekil",
        "üçüncü",
        "tekil",
        "şahıs/üçüncü",
        "çoğul",
        "şahıs",
        "iyelik",
        "tekil",
    ]
    assert _split_readings(tags) == [
        "tamlayan tekil",
        "üçüncü tekil şahıs/üçüncü çoğul şahıs iyelik tekil",
    ]
    tags = [
        "dilek-istek",
        "kipi",
        "basit",
        "birinci",
        "çoğul",
        "şahıs",
        "olumlu",
        "dilek-emir",
        "kipi",
        "basit",
        "birinci",
        "çoğul",
        "şahıs",
        "olumlu",
    ]
    assert _split_readings(tags) == [
        "dilek-istek kipi basit birinci çoğul şahıs olumlu",
        "dilek-emir kipi basit birinci çoğul şahıs olumlu",
    ]
    assert _split_readings(["üçüncü", "tekil", "şahıs", "iyelik"]) == ["üçüncü tekil şahıs iyelik"]


def test_shift_jis_quotes_in_mevzuat() -> None:
    assert html_to_text("<p>T&uuml;rkiye\x81fde \x81gX\x81h</p>") == "Türkiye\u2019de \u201cX\u201d"


def test_indented_lines_become_paragraphs() -> None:
    text = "{{girinti|2}}Bir.\n{{girinti|2}}«İki?» dedi\n{{Girinti}}üç"
    assert indented_paragraphs(text) == (
        "{{girinti|2}}Bir.\n\n{{girinti|2}}«İki?» dedi\n\n{{Girinti}}üç"
    )
    # Inside a template's arguments the line is left as it is.
    assert indented_paragraphs("{{x|\n{{girinti}}y}}") == "{{x|\n{{girinti}}y}}"


def test_as_of_sort_key_and_chart_label() -> None:
    text = (
        "Nüfus (Ocak 2017 (2017-01) itibarıyla) 5.\n\n"
        "Nüfus şu gösterimde görülebilir:\n\nKişi\n\n## Spor\n\nKişi"
    )
    assert clean_article_text(text) == (
        "Nüfus (Ocak 2017 itibarıyla) 5.\n\nNüfus şu gösterimde görülebilir:\n\n## Spor\n\nKişi"
    )
    # Another year in the brackets is not the template's key.
    assert clean_article_text("x (2015 (2016-01) itibarıyla)") == "x (2015 (2016-01) itibarıyla)"


def test_wiktionary_markdown_separates_readings() -> None:
    from the_turkish_commons.core.wiktionary import _separated_readings

    assert _separated_readings(
        "sera sözcüğünün çekimi: ikinci tekil şahıs belirtme çoğul "
        "üçüncü tekil şahıs belirtme çoğul"
    ) == (
        "sera sözcüğünün çekimi: ikinci tekil şahıs belirtme çoğul; "
        "üçüncü tekil şahıs belirtme çoğul"
    )
    assert _separated_readings("çita sözcüğünün çekimi: tamlayan çoğul.") == (
        "çita sözcüğünün çekimi: tamlayan çoğul."
    )
    assert _separated_readings("gelmek sözcüğünün olumsuz çekimi") == (
        "gelmek sözcüğünün olumsuz çekimi"
    )
