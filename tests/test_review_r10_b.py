"""Fixes from the second self-review of v0.1 (round 10)."""

from the_turkish_commons.core.wikipedia import restore_superscripts


def test_numeric_superscripts_come_back() -> None:
    minus = "\u2212"
    source = (
        f"basınç yaklaşık 10<sup>{minus}14</sup> [[bar]] olan; "
        "alanı 120 [[kilometrekare|km]]<sup>2</sup>dir"
    )
    text = f"basınç yaklaşık 10{minus}14 bar olan; alanı 120 km2dir"
    assert restore_superscripts(text, source) == "basınç yaklaşık 10⁻¹⁴ bar olan; alanı 120 km²dir"


def test_a_number_that_only_reads_the_same_is_left_alone() -> None:
    # the superscript is in an infobox that the text leaves out
    source = "{{bilgi kutusu|nüfus=10<sup>6</sup> kişi}} Şehirde 106 okul var."
    text = "Şehirde 106 okul var."
    assert restore_superscripts(text, source) == text


def test_superscripts_are_matched_in_order() -> None:
    source = "a 2<sup>3</sup> b ve 2<sup>3</sup> c"
    assert restore_superscripts("a 23 b ve 23 c", source) == "a 2³ b ve 2³ c"
