"""Tests for the text transforms and filters in the_turkish_commons.core."""

import unicodedata

import pytest

from the_turkish_commons.core.ascii_turkish import (
    FOLDED_WORDS,
    AsciiTurkishRule,
    ascii_turkish_stats,
)
from the_turkish_commons.core.language import LanguagePrediction, is_valid_lang_code
from the_turkish_commons.core.mojibake import fix_latin5_confusion, fix_mojibake
from the_turkish_commons.core.normalize import normalize_text
from the_turkish_commons.core.pii import is_valid_iban, is_valid_tckn, mask_pii
from the_turkish_commons.core.transform import Transformed

CLEAN = "Ağaç, çiçek ve şehir sözcükleri Türkçe karakter içerir. İstanbul'da Işık var."

QUOTES = (
    "\N{LEFT DOUBLE QUOTATION MARK}alıntı\N{RIGHT DOUBLE QUOTATION MARK} \N{EM DASH} "
    "\N{LEFT SINGLE QUOTATION MARK}tek\N{RIGHT SINGLE QUOTATION MARK}"
)


def make_tckn(first_nine: str) -> str:
    """Append the two check digits to nine digits (synthetic, for tests)."""
    d = [int(char) for char in first_nine]
    tenth = ((d[0] + d[2] + d[4] + d[6] + d[8]) * 7 - (d[1] + d[3] + d[5] + d[7])) % 10
    eleventh = (sum(d) + tenth) % 10
    return f"{first_nine}{tenth}{eleventh}"


class TestTransformed:
    def test_rejects_bad_changes(self) -> None:
        with pytest.raises(ValueError):
            Transformed("x", {"Bad Label": 1})
        with pytest.raises(ValueError):
            Transformed("x", {"email": 0})


class TestNormalize:
    def test_clean_text_is_unchanged(self) -> None:
        assert normalize_text(CLEAN) == Transformed(CLEAN, {})

    def test_line_breaks(self) -> None:
        result = normalize_text("a\r\nb\rc\N{LINE SEPARATOR}d\x0ce")
        assert result.text == "a\nb\nc\nd\ne"
        assert result.changes == {"line_breaks": 4}

    def test_invisible_characters(self) -> None:
        text = (
            "\N{ZERO WIDTH NO-BREAK SPACE}Tür\N{SOFT HYPHEN}ki\N{ZERO WIDTH SPACE}ye"
            "\N{RIGHT-TO-LEFT OVERRIDE}\x00"
        )
        result = normalize_text(text)
        assert result.text == "Türkiye"
        assert result.changes["invisible_chars"] == 5

    def test_noncharacters_are_removed_and_replacement_character_kept(self) -> None:
        result = normalize_text("a\U0010fffe b\ufffe c\ufdd0d\ufffd")
        assert result.text == "a b cd\ufffd"
        assert result.changes["invisible_chars"] == 3

    def test_zero_width_joiner_is_kept(self) -> None:
        text = "Yazılımcı: \N{WOMAN}\N{ZERO WIDTH JOINER}\N{PERSONAL COMPUTER}"
        assert normalize_text(text).text == text

    def test_nonstandard_spaces(self) -> None:
        result = normalize_text("100\N{NO-BREAK SPACE}TL\N{NARROW NO-BREAK SPACE}ödendi")
        assert result.text == "100 TL ödendi"
        assert result.changes == {"nonstandard_spaces": 2}

    def test_nfc(self) -> None:
        decomposed = "c\N{COMBINING CEDILLA}iI\N{COMBINING DOT ABOVE}"
        result = normalize_text(decomposed)
        assert result.text == "çiİ"
        assert result.changes == {"nfc": 1}

    def test_whitespace_keeps_indentation(self) -> None:
        result = normalize_text("  satır 1   \n\n\n\n  satır 2\t \n")
        assert result.text == "satır 1\n\n  satır 2"
        assert "whitespace" in result.changes

    def test_code_and_punctuation_are_kept(self) -> None:
        text = f"def f():\n    return 1  # {QUOTES}"
        assert normalize_text(text).text == text

    @pytest.mark.parametrize(
        "text",
        [
            "e\N{COMBINING ACUTE ACCENT} \r\n",
            "\N{NO-BREAK SPACE}u\N{COMBINING DIAERESIS}",
            "x\N{IDEOGRAPHIC SPACE}y",
        ],
    )
    def test_output_is_nfc(self, text: str) -> None:
        assert unicodedata.is_normalized("NFC", normalize_text(text).text)


class TestMojibake:
    @pytest.mark.parametrize("codec", ["cp1252", "latin-1"])
    def test_utf8_mojibake(self, codec: str) -> None:
        broken = CLEAN.encode("utf-8").decode(codec)
        assert broken != CLEAN
        assert fix_mojibake(broken) == Transformed(CLEAN, {"utf8_mojibake": 1})

    def test_double_encoded(self) -> None:
        broken = CLEAN.encode("utf-8").decode("cp1252").encode("utf-8").decode("cp1252")
        assert fix_mojibake(broken).text == CLEAN

    def test_latin5_read_as_latin1(self) -> None:
        broken = "Ýstanbul'da þehir hayatý çok güzel, daðlar da öyle."
        result = fix_mojibake(broken)
        assert result.text == "İstanbul'da şehir hayatı çok güzel, dağlar da öyle."
        assert result.changes == {"latin5_as_latin1": 4}

    @pytest.mark.parametrize(
        "text",
        [
            "Þetta er íslenskur texti með þ og ð.",  # Icelandic: real þ and ð
            "Şehir ve ý harfi",  # genuine Turkish letters present
            "Yalnızca bir ý var",  # one occurrence is not enough evidence
        ],
    )
    def test_latin5_repair_is_conservative(self, text: str) -> None:
        assert fix_latin5_confusion(text) == (text, 0)

    @pytest.mark.parametrize(
        "text",
        [
            CLEAN,
            "Kâğıt, hâlâ, rüzgâr ve İĞÜŞÖÇ ığüşöç",
            f"{QUOTES} \N{LATIN SMALL LIGATURE FI} \N{FULLWIDTH LATIN CAPITAL LETTER A}",
            "Naïve café",
        ],
    )
    def test_correct_text_is_unchanged(self, text: str) -> None:
        assert fix_mojibake(text) == Transformed(text, {})


class TestPiiValidators:
    def test_tckn(self) -> None:
        valid = make_tckn("100000001")
        assert valid == "10000000146"
        assert is_valid_tckn(valid)
        assert not is_valid_tckn("10000000147")
        assert not is_valid_tckn("12345678901")
        assert not is_valid_tckn("01000000146")
        assert not is_valid_tckn("1000000014")

    def test_iban(self) -> None:
        # Example IBANs from the SWIFT IBAN registry.
        assert is_valid_iban("TR33 0006 1005 1978 6457 8413 26")
        assert is_valid_iban("TR330006100519786457841326")
        assert is_valid_iban("GB82 WEST 1234 5698 7654 32")
        assert not is_valid_iban("TR33 0006 1005 1978 6457 8413 27")
        assert not is_valid_iban("TR33 0006 1005 1978 6457 8413")


class TestMaskPii:
    @pytest.mark.parametrize(
        ("text", "masked", "changes"),
        [
            ("E-posta: ali.veli@example.org.", "E-posta: <EMAIL>.", {"email": 1}),
            ("Yaz: AYSE_K+not@mail.example.com.tr", "Yaz: <EMAIL>", {"email": 1}),
            (
                "IBAN: TR33 0006 1005 1978 6457 8413 26 numaralı hesap",
                "IBAN: <IBAN> numaralı hesap",
                {"iban": 1},
            ),
            ("Hesap TR330006100519786457841326.", "Hesap <IBAN>.", {"iban": 1}),
            ("T.C. Kimlik No: 10000000146.", "T.C. Kimlik No: <TCKN>.", {"tckn": 1}),
        ],
    )
    def test_masks(self, text: str, masked: str, changes: dict[str, int]) -> None:
        assert mask_pii(text) == Transformed(masked, changes)

    @pytest.mark.parametrize(
        "number",
        [
            "0532 123 45 67",
            "0532-123-45-67",
            "05321234567",
            "0 532 123 45 67",
            "0 (532) 123 45 67",
            "(0312) 123 45 67",
            "0312 123 4567",
            "+90 532 123 45 67",
            "+90 (532) 123-45-67",
            "+905321234567",
            "0090 532 123 45 67",
            "532 123 45 67",
        ],
    )
    def test_masks_phone_numbers(self, number: str) -> None:
        assert mask_pii(f"Tel: {number}.") == Transformed("Tel: <PHONE>.", {"phone": 1})

    @pytest.mark.parametrize(
        "text",
        [
            "5846 sayılı Fikir ve Sanat Eserleri Kanunu m. 31/1-a ve ek m. 8",
            "Resmî Gazete Tarih: 14.12.2026 Sayı: 32745",
            "1923-2023 yılları arasında 2.500.000 TL ve 1.250,50 TL ödendi.",
            "ISBN 978-605-123-45-6",
            "Vergi No: 1234567890",
            "Numara: 12345678901",
            "IBAN: TR33 0006 1005 1978 6457 8413 27",
            "IP 192.168.1.1 ve koordinat 39.9334, 32.8597",
            "kullanici@localhost adresi",
            "Çağrı merkezi: 0850 222 00 00 ve 444 0 444",
            "Saat 12:30, oran 0,532",
            "Ürün kodu ABCD 1234 5678",
        ],
    )
    def test_leaves_other_numbers_alone(self, text: str) -> None:
        assert mask_pii(text) == Transformed(text, {})

    def test_counts_each_kind(self) -> None:
        text = (
            "a@example.org, b@example.org, tel 0532 123 45 67, "
            f"TCKN {make_tckn('123456789')}, IBAN TR33 0006 1005 1978 6457 8413 26"
        )
        result = mask_pii(text)
        assert result.changes == {"email": 2, "phone": 1, "tckn": 1, "iban": 1}
        assert result.text == "<EMAIL>, <EMAIL>, tel <PHONE>, TCKN <TCKN>, IBAN <IBAN>"


ASCII_TURKISH = (
    "Bugun hava cok guzel oldugu icin disari ciktik. Turkiye'nin en buyuk sehirlerinden biri "
    "olan Istanbul'da yasamak bazen zor olabilir ama cok keyifli. Ozellikle bahar aylarinda "
    "sehir cok guzel gorunuyor ve insanlar parklarda vakit geciriyor."
)
TURKISH = (
    "Bugün hava çok güzel olduğu için dışarı çıktık. Türkiye'nin en büyük şehirlerinden biri "
    "olan İstanbul'da yaşamak bazen zor olabilir ama çok keyifli. Özellikle bahar aylarında "
    "şehir çok güzel görünüyor ve insanlar parklarda vakit geçiriyor."
)
ENGLISH = (
    "The weather is very nice today, so we went outside. Istanbul is one of the largest cities "
    "in Turkiye and living there can be hard at times, but it is a lot of fun, especially in "
    "spring when people spend time in the parks."
)


class TestAsciiTurkish:
    def test_rejects_ascii_turkish(self) -> None:
        decision = AsciiTurkishRule()(ASCII_TURKISH)
        assert not decision.keep
        assert decision.reason == "ascii_turkish"

    @pytest.mark.parametrize("text", [TURKISH, ENGLISH, ASCII_TURKISH[:60]])
    def test_keeps_other_text(self, text: str) -> None:
        assert AsciiTurkishRule()(text).keep

    def test_thresholds_are_parameters(self) -> None:
        short = ASCII_TURKISH[:60]
        assert not AsciiTurkishRule(min_letters=20, min_folded_words=2)(short).keep

    def test_stats(self) -> None:
        stats = ascii_turkish_stats(ASCII_TURKISH)
        assert stats.turkish_letters == 0
        assert stats.folded_words >= 10
        assert ascii_turkish_stats(TURKISH).folded_words == 0

    def test_lexicon_excludes_ambiguous_forms(self) -> None:
        assert all(word.isascii() and word.islower() and len(word) >= 3 for word in FOLDED_WORDS)
        # Correct Turkish words or common English words and abbreviations.
        ambiguous = {"sinir", "koy", "koyu", "mudur", "iste", "turu", "adi", "kiler", "sonucu"}
        english = {"gore", "once", "sure", "gun", "isi", "aldi", "alti", "ask", "turk"}
        assert not FOLDED_WORDS & (ambiguous | english)


class TestLanguage:
    def test_codes(self) -> None:
        assert is_valid_lang_code("tur_Latn")
        assert not is_valid_lang_code("tr")
        assert not is_valid_lang_code("tur_latn")

    def test_prediction_is_validated(self) -> None:
        assert LanguagePrediction("tur_Latn", 0.97).score == 0.97
        with pytest.raises(ValueError):
            LanguagePrediction("tr", 0.9)
        with pytest.raises(ValueError):
            LanguagePrediction("tur_Latn", 1.2)
