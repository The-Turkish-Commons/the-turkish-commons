"""Round-11 self-check: superscripts after a number in an external link's label, in a
nested <sup>, and a number that goes on after a separator."""

from the_turkish_commons.core.wikipedia import restore_superscripts


def test_superscript_in_an_external_link_label() -> None:
    url = "https://example.org/" + "a" * 120
    source = f"| Hayır ([{url} 2<sup>105</sup>])"
    assert restore_superscripts("| Hayır (2105) |", source) == "| Hayır (2¹⁰⁵) |"


def test_superscript_next_to_a_tag() -> None:
    source = "olarak 10<sup>10<sup>100</sup></sup> yazılır"
    assert restore_superscripts("olarak 10(10100) yazılır", source) == "olarak 10(10¹⁰⁰) yazılır"


def test_number_that_goes_on_after_a_separator_is_left_alone() -> None:
    source = "|'''2<sup>68</sup>''' || '''=''' || '''295,147'''"
    text = "| 228 | = | 268,435,456 | 268 | = | 295,147 |"
    assert restore_superscripts(text, source) == "| 228 | = | 268,435,456 | 2⁶⁸ | = | 295,147 |"


def test_superscript_before_a_tag_does_not_match_other_digits() -> None:
    source = "|<center>0-0<br>1-1<sup>1</sup></center>||Reforma"
    text = "| 1910-11 | British Club | 1-0 | Reforma |"
    assert restore_superscripts(text, source) == text


def test_power_of_ten_before_a_reference() -> None:
    source = "|| (0,06-18) \u00d7 10<sup>\u221219</sup><ref name=a/> ||"
    assert (
        restore_superscripts("| (0,06-18) \u00d7 10\u221219 |", source)
        == "| (0,06-18) \u00d7 10⁻¹⁹ |"
    )


def test_superscript_in_a_named_template_parameter() -> None:
    source = "{{math|1=3987<sup>12</sup> + 4365<sup>12</sup>}}"
    assert restore_superscripts("görünen 398712 + 436512 =", source) == "görünen 3987¹² + 4365¹² ="


def test_superscript_before_a_word_with_no_space() -> None:
    source = "toplam kütlesi 6 \u00d7 10<sup>8</sup> M☉ ya da"
    text = "toplam kütlesi 6 \u00d7 108M☉ ya da"
    assert restore_superscripts(text, source) == "toplam kütlesi 6 \u00d7 10⁸M☉ ya da"
