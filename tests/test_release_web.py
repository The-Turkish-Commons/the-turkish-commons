"""Web documents at release: the domain re-check, translation counts and the card's web section."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from test_domain_reviews import accepted, rejected
from test_near_duplicates import text, web_row
from test_release import read, row, write
from the_turkish_commons.core.domains import parse_reviews
from the_turkish_commons.release import ReleaseError, build_release


def rejections(output: Path, reason: str) -> list[dict[str, str]]:
    with gzip.open(output / "rejections" / f"{reason}.jsonl.gz", "rt") as handle:
        return [json.loads(line) for line in handle]


@pytest.fixture
def processed(tmp_path: Path) -> Path:
    root = tmp_path / "processed" / "v0.2-test"
    write(
        root / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet",
        [row("w1", "wikipedia_tr", text(1))],
    )
    write(
        root / "cc_by" / "react_docs_tr" / "000_00000.parquet",
        [
            row(
                "r1",
                "react_docs_tr",
                text(2),
                license=("CC-BY-4.0", "open_license"),
                is_translation=True,
            ),
            row("r2", "react_docs_tr", text(3), license=("CC-BY-4.0", "open_license")),
        ],
    )
    write(
        root / "cc_by" / "commoncrawl" / "000_00000.parquet",
        [
            web_row("a0", text(1)),  # same text as w1; its ID sorts first
            web_row("c1", text(4)),
            web_row("c2", text(5), host="baska.example.net"),  # no review covers it
        ],
    )
    return root


def test_web_documents_need_reviews(tmp_path: Path, processed: Path) -> None:
    with pytest.raises(ReleaseError, match="--domains"):
        build_release(processed, tmp_path / "release", name="v0.2")
    assert not (tmp_path / "release.partial").exists()


def test_approved_domain(tmp_path: Path, processed: Path) -> None:
    output = tmp_path / "release"
    domains = parse_reviews({"domains": [accepted()]})
    result = build_release(processed, output, name="v0.2", domains=domains)
    web = read(output / "cc_by" / "commoncrawl" / "000_00000.parquet")
    assert [r["id"] for r in web] == ["a0", "c1"]
    assert [(r["id"], r["detail"]) for r in rejections(output, "not_approved")] == [("c2", "")]
    assert [r["id"] for r in rejections(output, "exact_duplicate")] == ["w1"]
    counts = {s["source_id"]: s for s in result.record["sources"]}
    assert counts["commoncrawl"]["not_approved"] == 1
    assert counts["commoncrawl"]["documents"] == 2
    assert counts["react_docs_tr"]["translations"] == 1
    assert result.record["subsets"]["cc_by"]["translations"] == 1
    assert result.record["web_domains"] == [
        {
            "domain": "ornek.org",
            "hosts": [],
            "include_paths": [],
            "exclude_paths": [],
            "license": "CC-BY-4.0",
            "owner": "Örnek Derneği",
            "attribution": "Örnek Derneği, ornek.org, CC BY 4.0",
            "crawl": "CC-MAIN-2026-51",
            "reviewed": "2026-12-20",
            "approved": "2026-12-21",
            "documents": 2,
        }
    ]
    card = (output / "README.md").read_text(encoding="utf-8")
    assert "## Web pages" in card
    assert "Web pages come from Common Crawl (`CC-MAIN-2026-51`)" in card
    assert "| `ornek.org` | Örnek Derneği | [CC-BY-4.0](" in card
    assert "| `CC-MAIN-2026-51` | 2026-12-21 | 2 |" in card
    assert "**AI opt-outs.**" in card and "`owner_request`" in card
    assert "site owners can ask for their whole site to be left out" in card
    assert "## Translations" in card
    assert "1 documents are human translations" in card
    assert "React documentation (Turkish translation) (1)" in card
    assert "Near-duplicates are removed with MinHash (word 5-grams, 14 bands of 8 hashes)" in card
    assert "1 web pages were removed because their domain is no longer approved." in card


def test_withdrawn_domain(tmp_path: Path, processed: Path) -> None:
    """A site owner's request: the review becomes a rejection and the pages leave at release,
    while a non-web copy of the same text stays."""
    output = tmp_path / "release"
    domains = parse_reviews({"domains": [rejected("ornek.org", reason="owner_request")]})
    result = build_release(processed, output, name="v0.2", domains=domains)
    assert not (output / "cc_by" / "commoncrawl").exists()
    assert [r["id"] for r in read(output / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet")] == [
        "w1"
    ]
    assert sorted((r["id"], r["detail"]) for r in rejections(output, "not_approved")) == [
        ("a0", "ornek.org"),
        ("c1", "ornek.org"),
        ("c2", ""),
    ]
    assert rejections(output, "exact_duplicate") == []
    assert result.record["web_domains"] == []
    card = (output / "README.md").read_text(encoding="utf-8")
    assert "| Site |" not in card
    assert "3 web pages were removed because their domain is no longer approved." in card


def test_card_without_web(tmp_path: Path) -> None:
    root = tmp_path / "processed" / "v0.2-test"
    write(
        root / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet",
        [row("w1", "wikipedia_tr", text(1))],
    )
    output = tmp_path / "release"
    build_release(root, output, name="v0.2", near_duplicates=False)
    card = (output / "README.md").read_text(encoding="utf-8")
    assert "## Web pages" not in card
    assert "## Translations" not in card
    assert "Near-duplicates" not in card
    assert "site owners" not in card


def test_scope_in_card(tmp_path: Path, processed: Path) -> None:
    review = accepted(hosts=["www.ornek.org"], exclude_paths=["/arsiv/"])
    output = tmp_path / "release"
    build_release(processed, output, name="v0.2", domains=parse_reviews({"domains": [review]}))
    card = (output / "README.md").read_text(encoding="utf-8")
    assert "| `www.ornek.org` (not `/arsiv/`) | Örnek Derneği |" in card
    assert "none matched" not in card  # no negative index was given
