"""Round-10 self-review, fifth sample: line-end marks after a space and the rest of
phone numbers next to a masked one."""

from the_turkish_commons.core.pii import mask_pii
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown


def test_dots_that_end_a_line_after_a_space_are_kept() -> None:
    source = (
        "Burada birkaç tane daha var:\n\n"
        '* <syntaxhighlight lang="bash" enclose="none">cd ..</syntaxhighlight>\n'
        "** Bu komut bir dizin üste çıkmak için kullanılır."
    )
    text = "Burada birkaç tane daha var: cd .. Bu komut bir dizin üste çıkmak için kullanılır."
    markdown = to_markdown(extract_article(text, source).blocks)
    assert "- cd ..\n" in markdown


def test_mark_not_in_the_wikitext_line_is_not_taken() -> None:
    markdown = to_markdown(extract_article("Son satır örnek ! Kaynakça", "Son satır örnek").blocks)
    assert "!" not in markdown


def test_phone_in_brackets_with_country_code() -> None:
    result = mask_pii("Tel: (+90 312) 204 77 17 Faks: (0 312) 212 87 11")
    assert result.text == "Tel: <PHONE> Faks: <PHONE>"


def test_second_number_and_extension_after_a_masked_one() -> None:
    assert mask_pii("Tel: (0312) 204 87 51 / 212 87 52").text == "Tel: <PHONE> / <PHONE>"
    assert mask_pii("Tel: 0312 204 75 31-26/ 212 87 52").text == "Tel: <PHONE>/ <PHONE>"
    assert mask_pii("Faks: 0312 204 86 33 veya 212 87 11").text == "Faks: <PHONE> veya <PHONE>"
    assert mask_pii("Faks:+ 90 312 212 87 11").text == "Faks:<PHONE>"


def test_numbers_after_a_masked_phone_that_are_not_phones_stay() -> None:
    assert mask_pii("Tel: 0312 204 77 17 ve 2004 yılında").text == "Tel: <PHONE> ve 2004 yılında"
    assert mask_pii("Tel: 0312 204 77 17, 5510 sayılı").text == "Tel: <PHONE>, 5510 sayılı"


def test_second_number_after_an_en_dash() -> None:
    result = mask_pii("Tel: (+90 312) 204 7531 \u2013 204 7532")
    assert result.text == "Tel: <PHONE> \u2013 <PHONE>"


def test_hidden_sort_keys_are_dropped_from_table_cells() -> None:
    table = (
        '{| class="wikitable sortable"\n! Sıra !! Bina\n|-\n'
        '| <span style="display:none">01.0</span>1 || Stratosphere Tower\n|-\n'
        '| <span class="sortkey">ZZZ</span>N/A || Başka Kule\n|}'
    )
    markdown = to_markdown(
        extract_article("Sıra Bina 1 Stratosphere Tower N/A Başka Kule", table).blocks
    )
    assert "01.0" not in markdown and "ZZZ" not in markdown
    assert "| 1 | Stratosphere Tower |" in markdown
