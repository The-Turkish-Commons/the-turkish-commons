import gzip
from pathlib import Path
from typing import Any

import pytest
from datatrove.data import Document, DocumentsPipeline

from synthetic import make_record, read_jsonl_gz, toy_spam_rule
from ttc.dt.readers import ShardReader
from ttc.dt.steps import REJECTION_KEY, SUBSET_KEY, CoreFilter, SchemaValidator
from ttc.dt.writers import REJECTION_FIELDS, rejection_writer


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
        document = as_document(make_record(1, license_id="CC0-1.0"))
        validator = SchemaValidator("abc123")
        assert validator.filter(document) is True
        assert document.metadata["pipeline_version"] == "abc123"
        assert document.metadata[SUBSET_KEY] == "cc0"

    def test_rejects_invalid_records(self) -> None:
        document = as_document(make_record(1, license_id="CC-BY-NC-4.0"))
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
        with pytest.raises(ValueError, match="invalid JSON"):
            list(ShardReader(tmp_path / "shards").run())

    def test_missing_text_fails(self, tmp_path: Path) -> None:
        self.write_shard(tmp_path / "shards", ['{"id": "a", "text": ""}'])
        with pytest.raises(ValueError, match="no text"):
            list(ShardReader(tmp_path / "shards").run())


def test_metadata_cannot_override_rank_in_file_names(tmp_path: Path) -> None:
    from ttc.dt.writers import shard_writer

    record = make_record(1)
    document = as_document(record)
    document.metadata["rank"] = "clash"
    with shard_writer(tmp_path) as writer:
        writer.write(document, rank=3)
    assert [p.name for p in tmp_path.iterdir()] == ["000_00003.jsonl.gz"]
