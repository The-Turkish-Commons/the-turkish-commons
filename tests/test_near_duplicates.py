"""MinHash near-duplicate removal and the negative index in the release step (plan §8)."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import random
from pathlib import Path

import numpy as np
import pytest

from test_domain_reviews import accepted
from test_release import read, row, write
from the_turkish_commons.cli import main
from the_turkish_commons.core.domains import DomainReviews, parse_reviews
from the_turkish_commons.core.minhash import (
    BANDS,
    HASHES,
    MIN_WORDS,
    band_hashes,
    cluster,
    signature,
    similarity,
)
from the_turkish_commons.core.release import near_duplicate_order
from the_turkish_commons.release import ReleaseError, build_negative_index, build_release

VOCABULARY = [f"sözcük{n}" for n in range(5000)]


def text(seed: int, words: int = 300) -> str:
    generator = random.Random(seed)
    return " ".join(generator.choice(VOCABULARY) for _ in range(words)) + "."


def edited(original: str, every: int) -> str:
    """The text with one word in ``every`` replaced."""
    words = original.split()
    for index in range(0, len(words), every):
        words[index] = "değişik"
    return " ".join(words)


class TestMinHash:
    def test_signature_is_stable_and_ignores_case_and_punctuation(self) -> None:
        first = signature(text(1))
        assert first is not None and first.shape == (HASHES,) and first.dtype == np.uint32
        again = signature(text(1).upper().replace(" ", " , "))
        assert again is not None and np.array_equal(first, again)

    def test_short_texts_have_no_signature(self) -> None:
        assert signature(" ".join(["söz"] * (MIN_WORDS - 1))) is None
        assert signature(text(2, words=MIN_WORDS)) is not None

    def test_similar_texts_share_a_band_and_different_ones_do_not(self) -> None:
        original = signature(text(3))
        close = signature(edited(text(3), 100))
        other = signature(text(4))
        assert original is not None and close is not None and other is not None
        assert similarity(original, close) > 0.8 > similarity(original, other)
        bands = np.vstack([band_hashes(original), band_hashes(close), band_hashes(other)])
        assert bands.shape == (3, BANDS)
        found = cluster(bands, ["a", "b", "c"])
        assert found.find(0) == found.find(1) != found.find(2)

    def test_exempt_source_keeps_its_own_near_duplicates(self) -> None:
        signatures = [signature(text(5)), signature(edited(text(5), 100))]
        bands = np.vstack([band_hashes(s) for s in signatures if s is not None])
        found = cluster(bands, ["mevzuat", "mevzuat"], frozenset({"mevzuat"}))
        assert found.find(0) != found.find(1)
        found = cluster(bands, ["mevzuat", "commoncrawl"], frozenset({"mevzuat"}))
        assert found.find(0) == found.find(1)

    def test_keep_order(self) -> None:
        orders = [
            near_duplicate_order("open_license", "commoncrawl", "a"),
            near_duplicate_order("open_license", "wikipedia_tr", "z"),
            near_duplicate_order("public_domain", "commoncrawl", "y"),
        ]
        assert sorted(orders)[0] == orders[2]  # rights basis first
        assert sorted(orders)[1] == orders[1]  # then not the web


@pytest.fixture
def near_processed(tmp_path: Path) -> Path:
    root = tmp_path / "processed" / "v0.2-test"
    write(
        root / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet",
        [row("w1", "wikipedia_tr", text(10)), row("w2", "wikipedia_tr", text(11))],
    )
    write(
        root / "cc_by" / "commoncrawl" / "000_00000.parquet",
        [
            web_row("c1", edited(text(10), 100)),  # copy of w1
            web_row("c2", text(12)),
            web_row("c3", edited(text(13), 100)),  # an excluded text
        ],
    )
    return root


def web_row(doc_id: str, body: str, host: str = "www.ornek.org") -> dict[str, object]:
    return row(
        doc_id,
        "commoncrawl",
        body,
        license=("CC-BY-4.0", "open_license"),
        url=f"https://{host}/{doc_id}",
        snapshot="CC-MAIN-2026-51",
        doc_type="web_page",
    )


@pytest.fixture
def domains() -> DomainReviews:
    return parse_reviews({"domains": [accepted()]})


def domains_file(path: Path, reviews: list[dict[str, object]]) -> Path:
    lines = []
    for review in reviews:
        lines.append("[[domains]]")
        nested = {k: v for k, v in review.items() if isinstance(v, list)}
        for key, value in review.items():
            if key not in nested:
                lines.append(f"{key} = {toml_value(value)}")
        for key, items in nested.items():
            for item in items:
                lines.append(f"[[domains.{key}]]")
                lines += [f"{k} = {toml_value(v)}" for k, v in item.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    if isinstance(value, dt.date):
        return value.isoformat()
    return json.dumps(value, ensure_ascii=False)


def rejections(output: Path, reason: str) -> list[dict[str, str]]:
    with gzip.open(output / "rejections" / f"{reason}.jsonl.gz", "rt") as handle:
        return [json.loads(line) for line in handle]


class TestRelease:
    def test_web_copy_gives_way(
        self, tmp_path: Path, near_processed: Path, domains: DomainReviews
    ) -> None:
        output = tmp_path / "release"
        result = build_release(near_processed, output, name="v0.2", domains=domains)
        web = read(output / "cc_by" / "commoncrawl" / "000_00000.parquet")
        assert [r["id"] for r in web] == ["c2", "c3"]
        found = rejections(output, "near_duplicate")
        assert [(r["id"], r["detail"]) for r in found] == [("c1", "w1")]
        assert all("text" not in r for r in found)
        counts = {s["source_id"]: s for s in result.record["sources"]}
        assert counts["commoncrawl"]["near_duplicates"] == 1
        assert counts["commoncrawl"]["documents"] == 2
        # 1 of 3 web pages is more than 10%: the cluster is listed for a hand check.
        review = result.record["near_duplicates"]["review"]
        assert [r["source_id"] for r in review] == ["commoncrawl"]
        assert review[0]["clusters"] == [["w1", "c1"]]

    def test_switched_off(
        self, tmp_path: Path, near_processed: Path, domains: DomainReviews
    ) -> None:
        output = tmp_path / "release"
        build_release(near_processed, output, name="v0.2", near_duplicates=False, domains=domains)
        assert len(read(output / "cc_by" / "commoncrawl" / "000_00000.parquet")) == 3
        assert rejections(output, "near_duplicate") == []

    def test_negative_index(
        self, tmp_path: Path, near_processed: Path, domains: DomainReviews
    ) -> None:
        excluded = tmp_path / "excluded.jsonl"
        excluded.write_text(json.dumps({"text": text(13)}) + "\n", encoding="utf-8")
        short = tmp_path / "short.jsonl.gz"
        with gzip.open(short, "wt") as handle:
            handle.write(json.dumps({"text": "kısa"}) + "\n")
        index = tmp_path / "negative.parquet"
        summary = build_negative_index([("living_people", excluded), ("other", short)], index)
        assert summary["counts"] == {
            "living_people:read": 1,
            "living_people:signed": 1,
            "other:read": 1,
        }
        assert b"s\xc3\xb6zc\xc3\xbck" not in index.read_bytes()  # hashes only, no text
        with pytest.raises(ReleaseError, match="already exists"):
            build_negative_index([("x", excluded)], index)

        output = tmp_path / "release"
        result = build_release(
            near_processed, output, name="v0.2", negative_index=index, domains=domains
        )
        web = read(output / "cc_by" / "commoncrawl" / "000_00000.parquet")
        assert [r["id"] for r in web] == ["c2"]
        assert [(r["id"], r["detail"]) for r in rejections(output, "matches_excluded_text")] == [
            ("c3", "living_people")
        ]
        assert result.record["near_duplicates"]["negative_index"]["sha256"]

    def test_cli(self, tmp_path: Path, near_processed: Path) -> None:
        excluded = tmp_path / "excluded.jsonl"
        excluded.write_text(json.dumps({"text": text(13)}) + "\n", encoding="utf-8")
        index = tmp_path / "negative.parquet"
        assert main(["negative-index", str(index), f"bios={excluded}"]) == 0
        assert main(["negative-index", str(tmp_path / "x.parquet"), "nolabel"]) == 2
        output = tmp_path / "release"
        code = main(
            [
                "release",
                str(near_processed),
                str(output),
                "--name",
                "v0.2",
                "--exempt",
                "wikipedia_tr",
                "--negative-index",
                str(index),
                "--domains",
                str(domains_file(tmp_path / "domains.toml", [accepted()])),
            ]
        )
        assert code == 0
        record = json.loads((output / "release.json").read_text(encoding="utf-8"))
        assert record["near_duplicates"]["exempt_sources"] == ["wikipedia_tr"]
