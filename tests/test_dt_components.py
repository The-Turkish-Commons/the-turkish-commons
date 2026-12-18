import gzip
from pathlib import Path
from typing import Any

import pytest
from datatrove.data import Document, DocumentsPipeline

from synthetic import make_record, read_jsonl_gz, toy_spam_rule
from the_turkish_commons.dt.readers import ShardReader
from the_turkish_commons.dt.steps import REJECTION_KEY, SUBSET_KEY, CoreFilter, SchemaValidator
from the_turkish_commons.dt.writers import REJECTION_FIELDS, rejection_writer


def as_document(record: dict[str, Any]) -> Document:
    return Document(text=record["text"], id=record["id"], metadata=dict(record["metadata"]))


def pipe(documents: list[Document]) -> DocumentsPipeline:
    return DocumentsPipeline(document for document in documents)


class TestCoreFilter:
    def test_step_must_be_label(self) -> None:
        with pytest.raises(ValueError):
            CoreFilter("Bad Step", toy_spam_rule)

    def test_keeps_and_rejects(self) -> None:
        kept, spam = as_document(make_record(1)), as_document(make_record(2, spam=True))
        step = CoreFilter("toy_spam", toy_spam_rule)

        assert step.filter(kept) is True
        assert step.filter(spam) == (False, "toy_spam")
        assert spam.metadata[REJECTION_KEY] == {
            "step": "toy_spam",
            "reason": "toy_spam",
            "detail": "marker found",
        }

    def test_stats(self) -> None:
        documents = [as_document(make_record(i, spam=i % 2 == 0)) for i in range(6)]
        step = CoreFilter("toy_spam", toy_spam_rule)
        out = list(step.run(pipe(documents)))
        assert len(out) == 3
        assert step.stats.name.endswith("ttc:toy_spam")
        assert step.stats["dropped_toy_spam"].total == 3
        assert step.stats["forwarded"].total == 3


class TestSchemaValidator:
    def test_stamps_version_and_subset(self) -> None:
        document = as_document(make_record(1, license_id="CC0-1.0", pii_checked=True))
        validator = SchemaValidator("abc123")
        assert validator.filter(document) is True
        assert document.metadata["pipeline_version"] == "abc123"
        assert document.metadata[SUBSET_KEY] == "cc0"

    def test_rejects_invalid_records(self) -> None:
        document = as_document(make_record(1, license_id="CC-BY-NC-4.0", pii_checked=True))
        validator = SchemaValidator("abc123")
        assert list(validator.run(pipe([document]))) == []
        assert document.metadata[REJECTION_KEY]["reason"] == "invalid_record"
        assert "license:not_allowed" in document.metadata[REJECTION_KEY]["detail"]
        assert validator.stats["invalid_license_not_allowed"].total == 1

    def test_requires_version(self) -> None:
        with pytest.raises(ValueError):
            SchemaValidator("")


def test_rejection_records_never_contain_text(tmp_path: Path) -> None:
    documents = [as_document(make_record(i, spam=True)) for i in range(3)]
    step = CoreFilter("toy_spam", toy_spam_rule, rejections=rejection_writer(tmp_path, "toy_spam"))
    assert list(step.run(pipe(documents))) == []

    files = sorted((tmp_path / "toy_spam").glob("*.jsonl.gz"))
    assert [f.name for f in files] == ["00000.jsonl.gz"]
    records = read_jsonl_gz(files)
    assert [r["id"] for r in records] == [d.id for d in documents]
    for record in records:
        assert set(record) == set(REJECTION_FIELDS)
        assert record["step"] == "toy_spam"
        assert record["reason"] == "toy_spam"
    raw = gzip.decompress(files[0].read_bytes()).decode()
    assert "sentetik" not in raw


class TestShardReader:
    def write_shard(self, folder: Path, lines: list[str]) -> None:
        folder.mkdir()
        with gzip.open(folder / "000_00000.jsonl.gz", "wt", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def test_reads_documents_with_metadata(self, tmp_path: Path) -> None:
        import json

        record = make_record(1)
        self.write_shard(tmp_path / "shards", [json.dumps(record)])
        documents = list(ShardReader(tmp_path / "shards").run())
        assert [d.id for d in documents] == [record["id"]]
        assert documents[0].metadata == record["metadata"]

    def test_invalid_json_fails(self, tmp_path: Path) -> None:
        self.write_shard(tmp_path / "shards", ['{"id": "a", "text": "ok"}', "{not json"])
        with pytest.raises(ValueError, match=":2: invalid JSON"):
            list(ShardReader(tmp_path / "shards").run())

    def test_missing_text_fails(self, tmp_path: Path) -> None:
        self.write_shard(tmp_path / "shards", ['{"id": "a", "text": ""}'])
        with pytest.raises(ValueError, match="no text"):
            list(ShardReader(tmp_path / "shards").run())


def test_metadata_cannot_override_rank_in_file_names(tmp_path: Path) -> None:
    from the_turkish_commons.dt.writers import shard_writer

    record = make_record(1)
    document = as_document(record)
    document.metadata["rank"] = "clash"
    with shard_writer(tmp_path) as writer:
        writer.write(document, rank=3)
    assert [p.name for p in tmp_path.iterdir()] == ["000_00003.jsonl.gz"]


class TestCoreTransform:
    def test_rewrites_text_and_counts_changes(self) -> None:
        from the_turkish_commons.core.pii import mask_pii
        from the_turkish_commons.dt.steps import CoreTransform

        documents = [
            as_document(make_record(1, email=True)),
            as_document(make_record(2)),
        ]
        step = CoreTransform("mask_pii", mask_pii)
        out = list(step.run(pipe(documents)))
        assert "<EMAIL>" in out[0].text
        assert "example.org" not in out[0].text
        assert step.stats["changed"].total == 1
        assert step.stats["email"].total == 1
        assert "pii_redactions" not in out[0].metadata

    def test_step_must_be_label(self) -> None:
        from the_turkish_commons.core.normalize import normalize_text
        from the_turkish_commons.dt.steps import CoreTransform

        with pytest.raises(ValueError):
            CoreTransform("Normalize Text", normalize_text)


class TestPiiMasker:
    def test_records_redactions(self) -> None:
        from the_turkish_commons.core.pii import mask_pii
        from the_turkish_commons.dt.steps import PiiMasker

        masked, clean = as_document(make_record(1, email=True)), as_document(make_record(2))
        list(PiiMasker("mask_pii", mask_pii).run(pipe([masked, clean])))
        assert masked.metadata["pii_redactions"] == [{"type": "email", "count": 1}]
        assert clean.metadata["pii_redactions"] == []

    def test_merges_with_existing_counts(self) -> None:
        from the_turkish_commons.core.pii import mask_pii
        from the_turkish_commons.dt.steps import PiiMasker

        document = as_document(make_record(1, email=True))
        document.metadata["pii_redactions"] = [{"type": "email", "count": 2}]
        list(PiiMasker("mask_pii", mask_pii).run(pipe([document])))
        assert document.metadata["pii_redactions"] == [{"type": "email", "count": 3}]


class TestLanguageFilter:
    def test_keeps_expected_language(self) -> None:
        from synthetic import FakeLanguageIdentifier
        from the_turkish_commons.dt.steps import LanguageFilter

        step = LanguageFilter(FakeLanguageIdentifier(), frozenset({"tur_Latn"}), 0.5)
        document = as_document(make_record(1))
        assert step.filter(document) is True
        assert (document.metadata["lang"], document.metadata["lang_score"]) == ("tur_Latn", 0.9)

    def test_rejects_other_language_and_low_scores(self) -> None:
        from synthetic import FakeLanguageIdentifier
        from the_turkish_commons.dt.steps import LanguageFilter

        english = as_document(make_record(1))
        english.text = "An English sentence."
        step = LanguageFilter(FakeLanguageIdentifier(), frozenset({"tur_Latn"}), 0.5)
        assert step.filter(english) == (False, "wrong_language")
        assert english.metadata[REJECTION_KEY]["detail"] == "eng_Latn:0.900"

        unsure = LanguageFilter(FakeLanguageIdentifier(0.3), frozenset({"tur_Latn"}), 0.5)
        assert unsure.filter(as_document(make_record(2))) == (False, "low_language_score")

    def test_settings_are_validated(self) -> None:
        from synthetic import FakeLanguageIdentifier
        from the_turkish_commons.dt.steps import LanguageFilter

        with pytest.raises(ValueError):
            LanguageFilter(FakeLanguageIdentifier(), frozenset({"tr"}), 0.5)
        with pytest.raises(ValueError):
            LanguageFilter(FakeLanguageIdentifier(), frozenset({"tur_Latn"}), 1.5)
        with pytest.raises(ValueError):
            LanguageFilter(FakeLanguageIdentifier(), frozenset({"tur_Latn"}), 0.5, min_chars=-1)

    def test_min_turkish_judges_by_the_probability_of_turkish(self) -> None:
        from synthetic import FakeLanguageIdentifier
        from the_turkish_commons.dt.steps import LanguageFilter

        # English at 0.995 leaves Turkish 0.005, below 0.01; at 0.95 it leaves 0.05.
        sure = LanguageFilter(
            FakeLanguageIdentifier(0.995), frozenset({"tur_Latn"}), 0.5, min_turkish=0.01
        )
        unsure = LanguageFilter(
            FakeLanguageIdentifier(0.95), frozenset({"tur_Latn"}), 0.5, min_turkish=0.01
        )
        english = as_document(make_record(1))
        english.text = "An English sentence that is long enough to be judged here."
        assert sure.filter(english) == (False, "wrong_language")
        other = as_document(make_record(2))
        other.text = english.text
        assert unsure.filter(other) is True
        with pytest.raises(ValueError):
            LanguageFilter(FakeLanguageIdentifier(), frozenset({"tur_Latn"}), 0.5, min_turkish=2)

    @pytest.mark.parametrize("mode", ["flag", "drop"])
    def test_short_prose_is_identified_but_not_judged(self, mode: str) -> None:
        from synthetic import FakeLanguageIdentifier
        from the_turkish_commons.dt.steps import LanguageFilter

        step = LanguageFilter(
            FakeLanguageIdentifier(), frozenset({"tur_Latn"}), 0.5, mode=mode, min_chars=40
        )
        short = as_document(make_record(1))
        # Table rows are not prose, so only the short sentence counts towards min_chars.
        short.text = "An English sentence.\n\n| a long table row that is not counted at all |"
        assert step.filter(short) is True
        assert short.metadata["lang"] == "eng_Latn"
        assert not short.metadata.get("quality_flags")
        assert step.stats["too_short"].total == 1

        long = as_document(make_record(2))
        long.text = "An English sentence that is long enough to be judged by the model."
        expected = True if mode == "flag" else (False, "wrong_language")
        assert step.filter(long) == expected

    def test_short_non_latin_prose_is_still_judged(self) -> None:
        from dataclasses import dataclass

        from the_turkish_commons.core.language import LanguagePrediction
        from the_turkish_commons.dt.steps import LanguageFilter

        @dataclass(frozen=True)
        class Fixed:
            lang: str

            def predict(self, text: str) -> LanguagePrediction:
                return LanguagePrediction(self.lang, 0.9, turkish_score=0.0)

        tatar = as_document(make_record(1))
        tatar.text = "Мин монда яшәү вакытын озайта аламмы?"
        step = LanguageFilter(
            Fixed("tat_Cyrl"), frozenset({"tur_Latn"}), 0.5, mode="flag", min_chars=40
        )
        assert step.filter(tatar) is True
        assert tatar.metadata["quality_flags"] == ["wrong_language"]

        # A Latin label on mostly Cyrillic letters is judged too.
        latin_label = as_document(make_record(2))
        latin_label.text = tatar.text
        step = LanguageFilter(
            Fixed("crh_Latn"), frozenset({"tur_Latn"}), 0.5, mode="flag", min_chars=40
        )
        assert step.filter(latin_label) is True
        assert latin_label.metadata["quality_flags"] == ["wrong_language"]
