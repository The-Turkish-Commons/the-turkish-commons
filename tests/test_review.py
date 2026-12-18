"""Tests for review samples (``the_turkish_commons.review``)."""

from __future__ import annotations

import hashlib
import json
import random
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from the_turkish_commons.cli import main
from the_turkish_commons.review import ReviewError, build_review_sample, sample_key
from the_turkish_commons.schema import ARROW_SCHEMA


def row(doc_id: str, source_id: str, text: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": doc_id,
        "text": text,
        "source_id": source_id,
        "source_doc_id": doc_id,
        "url": f"https://example.org/{doc_id}",
        "title": fields.pop("title", None),
        "snapshot": "2026-12-13",
        "fetch_date": date(2026, 12, 14),
        "content_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "rights_basis": "open_license",
        "license": "CC-BY-SA-4.0",
        "license_url": fields.pop("license_url", None),
        "license_evidence": "https://example.org/license",
        "license_snapshot_sha256": None,
        "attribution": None,
        "doc_type": fields.pop("doc_type", None),
        "rg_section": None,
        "lang": None,
        "lang_score": None,
        "lid_score": fields.pop("lid_score", None),
        "non_latin_ratio": fields.pop("non_latin_ratio", 0.0),
        "pii_redactions": [],
        "quality_flags": fields.pop("quality_flags", []),
        "pipeline_version": "test",
        **fields,
    }


def write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=ARROW_SCHEMA), path)


@pytest.fixture
def processed(tmp_path: Path) -> Path:
    root = tmp_path / "processed" / "v0.1-test"
    write(
        root / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet",
        [
            row(
                f"a{number}",
                "wikipedia_tr",
                f"Madde {number}.",
                title=f"Madde {number}",
                lid_score=0.99,
                quality_flags=["non_latin_paragraph"] if number % 10 == 0 else [],
            )
            for number in range(50)
        ],
    )
    write(
        root / "cc_by_sa" / "wikipedia_tr" / "001_00000.parquet",
        [row(f"b{number}", "wikipedia_tr", f"Başka {number}.") for number in range(20)],
    )
    write(
        root / "cc_by" / "tatoeba" / "000_00000.parquet",
        [
            row("t1", "tatoeba", "Merhaba.", quality_flags=["ascii_turkish", "low_lid"]),
            row("t2", "tatoeba", "~~~~ code ~~~~"),
        ],
    )
    return root


def expected(ids: list[str], seed: str, size: int) -> list[str]:
    return sorted(ids, key=lambda doc_id: sample_key(seed, doc_id))[:size]


def test_build_review_sample(tmp_path: Path, processed: Path) -> None:
    output = tmp_path / "review"
    result = build_review_sample(processed, output, size=5, seed="s")
    assert result.output_dir == output
    assert not output.with_name("review.partial").exists()
    assert sorted(path.name for path in output.iterdir()) == [
        "sample.json",
        "tatoeba.ascii_turkish.md",
        "tatoeba.low_lid.md",
        "tatoeba.md",
        "wikipedia_tr.md",
        "wikipedia_tr.non_latin_paragraph.md",
    ]
    record = json.loads((output / "sample.json").read_text())
    assert record["documents"] == {"tatoeba": 2, "wikipedia_tr": 70}
    samples = {(entry["source_id"], entry["flag"]): entry for entry in record["samples"]}
    wikipedia = [f"a{number}" for number in range(50)] + [f"b{number}" for number in range(20)]
    assert samples[("wikipedia_tr", None)]["ids"] == expected(wikipedia, "s", 5)
    flagged = [f"a{number}" for number in range(0, 50, 10)]
    assert samples[("wikipedia_tr", "non_latin_paragraph")]["drawn_from"] == 5
    assert samples[("wikipedia_tr", "non_latin_paragraph")]["ids"] == expected(flagged, "s", 5)
    assert samples[("tatoeba", None)]["ids"] == expected(["t1", "t2"], "s", 5)
    assert samples[("tatoeba", "low_lid")]["ids"] == ["t1"]


def test_sample_does_not_depend_on_file_order(tmp_path: Path) -> None:
    rows = [row(f"d{number}", "wikipedia_tr", f"Metin {number}.") for number in range(200)]
    first, second = tmp_path / "first", tmp_path / "second"
    write(first / "cc_by_sa" / "wikipedia_tr" / "000.parquet", rows)
    shuffled = rows[:]
    random.Random(1).shuffle(shuffled)
    write(second / "cc_by_sa" / "wikipedia_tr" / "000.parquet", shuffled[:120])
    write(second / "cc_by_sa" / "wikipedia_tr" / "001.parquet", shuffled[120:])
    one = build_review_sample(first, tmp_path / "one", size=30)
    two = build_review_sample(second, tmp_path / "two", size=30)
    assert one.record["samples"][0]["ids"] == two.record["samples"][0]["ids"]
    other = build_review_sample(first, tmp_path / "three", size=30, seed="1")
    assert other.record["samples"][0]["ids"] != one.record["samples"][0]["ids"]


def test_markdown(tmp_path: Path, processed: Path) -> None:
    output = tmp_path / "review"
    build_review_sample(processed, output, size=5, seed="s", max_chars=6)
    text = (output / "tatoeba.md").read_text()
    assert text.startswith("# tatoeba: random sample\n\n2 of 2 documents.\n")
    assert "- url: https://example.org/t1\n" in text
    assert "- quality_flags: ascii_turkish, low_lid\n" in text
    assert "- verdict: \n" in text
    assert "Merhab\n[... 2 more characters]" in text
    # A fence longer than any run of tildes in the text keeps the text inside it.
    assert "\n~~~~~\n~~~~ c\n[... 8 more characters]\n~~~~~\n" in text
    wikipedia = (output / "wikipedia_tr.non_latin_paragraph.md").read_text()
    assert "5 of 5 documents." in wikipedia
    assert "- lid_score: 0.990\n" in wikipedia


def test_errors(tmp_path: Path, processed: Path) -> None:
    with pytest.raises(ReviewError, match="not a directory"):
        build_review_sample(tmp_path / "missing", tmp_path / "out")
    (tmp_path / "empty").mkdir()
    with pytest.raises(ReviewError, match="no Parquet files"):
        build_review_sample(tmp_path / "empty", tmp_path / "out")
    with pytest.raises(ReviewError, match="at least 1"):
        build_review_sample(processed, tmp_path / "out", size=0)
    (tmp_path / "out").mkdir()
    with pytest.raises(ReviewError, match="already exists"):
        build_review_sample(processed, tmp_path / "out")


def test_cli(tmp_path: Path, processed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    output = tmp_path / "review"
    assert main(["review-sample", str(processed), str(output), "--size", "3"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["output"] == str(output)
    assert "wikipedia_tr.md" in summary["files"]
    assert main(["review-sample", str(processed), str(output)]) == 1
    assert "already exists" in capsys.readouterr().err
