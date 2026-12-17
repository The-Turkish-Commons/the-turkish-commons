"""Fixes from the ninth review of v0.1 (Mevzuat table cells)."""

from the_turkish_commons.core.mevzuat import _join_cell


def test_items_are_joined_with_a_semicolon() -> None:
    assert _join_cell(["Brassica napus", "Sorgum"]) == "Brassica napus; Sorgum"
    assert _join_cell(["Birinci madde.", "İkinci madde."]) == "Birinci madde.; İkinci madde."


def test_a_line_that_goes_on_is_joined_with_a_space() -> None:
    # Köy Okulları: the source breaks lines inside a sentence.
    assert _join_cell(["1702 sayılı Kanunun 63 üncü", "maddeler"]) == (
        "1702 sayılı Kanunun 63 üncü maddeler"
    )
    assert _join_cell(["789 Sayılı Kanunun", "5 inci maddesi."]) == (
        "789 Sayılı Kanunun 5 inci maddesi."
    )


def test_a_comma_is_not_followed_by_a_semicolon() -> None:
    # Tohumculuk 2007/33 wrote ",;".
    assert _join_cell(["Brassicaceae,", "Cruciferae"]) == "Brassicaceae, Cruciferae"
    assert _join_cell(["a;", "B"]) == "a; B"


def test_a_repeated_item_is_kept() -> None:
    # Lists of dates and "-" columns repeat on purpose.
    assert _join_cell(["21.4.1971", "21.4.1971"]) == "21.4.1971; 21.4.1971"
    assert _join_cell(["-", "-", "-"]) == "-; -; -"


def test_a_line_after_a_closing_label_keeps_its_semicolon() -> None:
    assert _join_cell(["Tür (Latince)", "açıklama"]) == "Tür (Latince); açıklama"


def test_a_list_of_short_lowercase_names_keeps_its_semicolons() -> None:
    names = ["adipiplon", "agatolimod", "alacizumab pegol", "aleplasinin"]
    assert _join_cell(names) == "adipiplon; agatolimod; alacizumab pegol; aleplasinin"


def test_a_line_after_a_joining_word_goes_on() -> None:
    assert _join_cell(["16 ve", "yukarı yaş"]) == "16 ve yukarı yaş"


def test_an_item_label_starts_a_new_item() -> None:
    assert _join_cell(["a) 2016 tarihli Kenya Anayasası", "b) Bilgiye Erişim Kanunu"]) == (
        "a) 2016 tarihli Kenya Anayasası; b) Bilgiye Erişim Kanunu"
    )


def test_lines_next_to_a_slash_are_joined_without_a_semicolon() -> None:
    assert _join_cell(["Tuğg./", "Tuğa."]) == "Tuğg./Tuğa."
    assert _join_cell(["MW saniye", "/MVA"]) == "MW saniye/MVA"
    assert (
        _join_cell(["İştigal sahası /", "Field of activity"])
        == "İştigal sahası / Field of activity"
    )


def test_a_bare_number_goes_with_the_next_line() -> None:
    assert _join_cell(["2.", "Dönem"]) == "2. Dönem"
    assert _join_cell(["2", "Dönem"]) == "2; Dönem"
