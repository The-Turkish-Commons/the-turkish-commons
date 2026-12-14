"""Foreign-script marking, flag mode, the Turkish language score and the schema 0.2 fields."""

from __future__ import annotations

from typing import Any

import pytest
from datatrove.data import Document

from synthetic import FakeLanguageIdentifier, make_record, toy_spam_rule
from the_turkish_commons.core.language import LanguagePrediction
from the_turkish_commons.core.script import (
    NON_LATIN_PARAGRAPH,
    ScriptRule,
    count_letters,
    script_stats,
)
from the_turkish_commons.dt.steps import (
    FLAGS_KEY,
    REJECTION_KEY,
    CoreFilter,
    LanguageFilter,
    ScriptMarker,
)
from the_turkish_commons.schema import SCHEMA_VERSION, to_row, validate_document

TURKISH = "Göçmen kuşlar ılık güneyde kışı geçirir; İğdır ve Şırnak'ta görülür."
RUSSIAN = "Перелётные птицы зимуют на юге и возвращаются весной в свои гнёзда."


def as_document(record: dict[str, Any], text: str | None = None) -> Document:
    return Document(
        text=record["text"] if text is None else text,
        id=record["id"],
        metadata=dict(record["metadata"]),
    )


def run(step: Any, documents: list[Document]) -> list[Document]:
    return list(step.run(iter(documents)))


class TestScriptCore:
    def test_turkish_letters_are_latin(self) -> None:
        letters, non_latin = count_letters(TURKISH)
        assert letters > 40 and non_latin == 0

    def test_other_scripts_are_counted(self) -> None:
        assert count_letters("Москва") == (6, 6)
        assert count_letters("東京 Tokyo") == (7, 2)

    def test_common_and_inherited_characters_are_not_letters(self) -> None:
        # IPA stress and length marks are Common script; θ is Greek.
        ipa = (
            "/\N{MODIFIER LETTER VERTICAL LINE}ju\N{MODIFIER LETTER TRIANGULAR COLON}"
            "b\N{LATIN LETTER SMALL CAPITAL I}k/ θ"
        )
        assert count_letters(ipa) == (6, 1)
        assert count_letters("123 !? — ₺") == (0, 0)

    def test_paragraph_flags(self) -> None:
        text = f"{TURKISH}\n\n{RUSSIAN}\n\nKısa not: Москва"
        stats = script_stats(text)
        assert (stats.paragraphs, stats.flagged_paragraphs) == (3, 1)
        assert 0.4 < stats.non_latin_ratio < 0.6

    def test_short_inline_spans_are_not_flagged(self) -> None:
        text = f"{TURKISH} Rusçası «Москва» olarak yazılır."
        stats = script_stats(text)
        assert stats.flagged_paragraphs == 0 and stats.non_latin_letters == 6

    def test_threshold(self) -> None:
        text = f"{TURKISH} {RUSSIAN}"
        assert script_stats(text, ScriptRule(paragraph_threshold=0.3)).flagged_paragraphs == 1
        assert script_stats(text, ScriptRule(paragraph_threshold=0.6)).flagged_paragraphs == 0

    def test_empty_text(self) -> None:
        stats = script_stats("")
        assert (stats.letters, stats.non_latin_ratio, stats.paragraphs) == (0, 0.0, 0)

    @pytest.mark.parametrize("kwargs", [{"paragraph_threshold": 1.0}, {"min_paragraph_letters": 0}])
    def test_rule_validation(self, kwargs: dict[str, Any]) -> None:
        with pytest.raises(ValueError):
            ScriptRule(**kwargs)


class TestScriptMarker:
    def test_marks_without_changing_text(self) -> None:
        record = make_record(1)
        text = f"{TURKISH}\n\n{RUSSIAN}"
        (document,) = run(ScriptMarker(), [as_document(record, text)])
        assert document.text == text
        assert 0.4 < document.metadata["non_latin_ratio"] < 0.6
        assert document.metadata[FLAGS_KEY] == [NON_LATIN_PARAGRAPH]

    def test_latin_document(self) -> None:
        (document,) = run(ScriptMarker(), [as_document(make_record(2), TURKISH)])
        assert document.metadata["non_latin_ratio"] == 0.0
        assert document.metadata[FLAGS_KEY] == []

    def test_stats(self) -> None:
        marker = ScriptMarker()
        documents = [as_document(make_record(i), t) for i, t in enumerate([TURKISH, RUSSIAN])]
        run(marker, documents)
        assert marker.stats["total"].total == 2
        assert marker.stats[NON_LATIN_PARAGRAPH].total == 1
        assert marker.stats["has_non_latin"].total == 1


class TestFlagMode:
    def test_flag_mode_keeps_and_flags(self) -> None:
        step = CoreFilter("toy_spam", toy_spam_rule, mode="flag")
        spam = as_document(make_record(3, spam=True, pii_checked=True))
        clean = as_document(make_record(4, pii_checked=True))
        kept = run(step, [spam, clean])
        assert [d.id for d in kept] == [spam.id, clean.id]
        assert spam.metadata[FLAGS_KEY] == ["toy_spam"]
        assert clean.metadata[FLAGS_KEY] == []
        assert REJECTION_KEY not in spam.metadata
        assert step.stats["flagged"].total == 1
        assert step.stats["flagged_toy_spam"].total == 1

    def test_flags_are_not_repeated(self) -> None:
        step = CoreFilter("toy_spam", toy_spam_rule, mode="flag")
        document = as_document(make_record(5, spam=True, pii_checked=True))
        document.metadata[FLAGS_KEY] = ["toy_spam"]
        run(step, [document])
        assert document.metadata[FLAGS_KEY] == ["toy_spam"]

    def test_unknown_mode(self) -> None:
        with pytest.raises(ValueError, match="mode"):
            CoreFilter("toy_spam", toy_spam_rule, mode="ignore")


class TestTurkishScore:
    def test_language_filter_records_the_turkish_score(self) -> None:
        step = LanguageFilter(FakeLanguageIdentifier(0.8), frozenset({"tur_Latn"}), 0.5)
        turkish = as_document(make_record(6, pii_checked=True), "Dağ ğ " + TURKISH)
        english = as_document(make_record(7, pii_checked=True), "Birds migrate south.")
        kept = run(step, [turkish, english])
        assert [d.id for d in kept] == [turkish.id]
        assert turkish.metadata["lid_score"] == 0.8
        assert english.metadata["lid_score"] == pytest.approx(0.2)

    def test_prediction_validation(self) -> None:
        assert LanguagePrediction("eng_Latn", 0.9, turkish_score=0.05).turkish_score == 0.05
        assert LanguagePrediction("tur_Latn", 0.9).turkish_score == 0.9
        assert LanguagePrediction("eng_Latn", 0.9).turkish_score is None
        with pytest.raises(ValueError, match="turkish_score"):
            LanguagePrediction("tur_Latn", 0.9, turkish_score=1.5)


class TestSchemaV2:
    def valid(self) -> dict[str, Any]:
        return make_record(8, pii_checked=True)

    def test_version(self) -> None:
        assert SCHEMA_VERSION == "0.2.0"

    def test_valid_record(self) -> None:
        record = self.valid()
        metadata = {**record["metadata"], "pipeline_version": "test"}
        metadata.update(lid_score=0.97, non_latin_ratio=0.0312, quality_flags=["ascii_turkish"])
        assert validate_document(record["id"], record["text"], metadata) == []
        row = to_row(record["id"], record["text"], metadata)
        assert (row["lid_score"], row["non_latin_ratio"], row["quality_flags"]) == (
            0.97,
            0.0312,
            ["ascii_turkish"],
        )

    @pytest.mark.parametrize(
        ("change", "error"),
        [
            ({"non_latin_ratio": None}, "non_latin_ratio:missing"),
            ({"non_latin_ratio": 1.2}, "non_latin_ratio:bad_value"),
            ({"non_latin_ratio": True}, "non_latin_ratio:bad_value"),
            ({"lid_score": -0.1}, "lid_score:bad_value"),
            ({"quality_flags": "spam"}, "quality_flags:bad_value"),
            ({"quality_flags": ["Not A Label"]}, "quality_flags:bad_value"),
            ({"quality_flags": ["spam", "spam"]}, "quality_flags:bad_value"),
        ],
    )
    def test_invalid_values(self, change: dict[str, Any], error: str) -> None:
        record = self.valid()
        metadata = {**record["metadata"], "pipeline_version": "test", **change}
        errors = [str(e) for e in validate_document(record["id"], record["text"], metadata)]
        assert error in errors

    def test_missing_flags(self) -> None:
        record = self.valid()
        metadata = {**record["metadata"], "pipeline_version": "test"}
        del metadata["quality_flags"]
        errors = [str(e) for e in validate_document(record["id"], record["text"], metadata)]
        assert "quality_flags:missing" in errors
