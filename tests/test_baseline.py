"""Parent release verification and resumable duplicate matching with synthetic data."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from test_release import row, write
from the_turkish_commons.baseline import (
    BaselineError,
    BaselineMatch,
    _index_shard,
    build_baseline_index,
    find_match,
    open_baseline_index,
    verify_baseline,
)
from the_turkish_commons.provenance import sha256_file
from the_turkish_commons.release import build_release

REVISION = "a" * 40
TEXT = " ".join(f"sözcük{i}" for i in range(200))


@pytest.fixture
def parent(tmp_path: Path) -> Path:
    processed = tmp_path / "processed"
    write(
        processed / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet",
        [row("parent", "wikipedia_tr", TEXT, title="Deneme")],
    )
    write(
        processed / "cc_by_sa" / "wiktionary_tr" / "000_00000.parquet",
        [row("short", "wiktionary_tr", "Kısa metin.")],
    )
    root = tmp_path / "parent"
    build_release(processed, root, name="v0.2")
    return root


def test_index(parent: Path, tmp_path: Path) -> None:
    digest = sha256_file(parent / "release.json")
    baseline = verify_baseline(parent, revision=REVISION, manifest_sha256=digest)
    assert baseline.documents == 2
    output = tmp_path / "baseline.sqlite"
    result = build_baseline_index(baseline, output)
    assert result["documents"] == "2"
    with closing(open_baseline_index(output, baseline)) as db:
        assert find_match(
            db, doc_id="new", source="new", text=f"# Deneme\n\n{TEXT}"
        ) == BaselineMatch("baseline_exact", "parent")
        assert find_match(db, doc_id="short", source="new", text="different") == BaselineMatch(
            "baseline_id", "short"
        )
        assert find_match(
            db, doc_id="new", source="new", text=f"# Deneme\n\n{TEXT} ek"
        ) == BaselineMatch("baseline_near", "parent")
        assert (
            find_match(
                db,
                doc_id="new",
                source="wikipedia_tr",
                text=f"# Deneme\n\n{TEXT} ek",
                exempt_sources=frozenset({"wikipedia_tr"}),
            )
            is None
        )
        assert find_match(db, doc_id="new", source="new", text="benzersiz") is None
        with pytest.raises(sqlite3.OperationalError):
            db.execute("DELETE FROM documents")
    assert sha256_file(parent / "release.json") == digest
    for shard in baseline.shards:
        assert sha256_file(parent / shard.path) == shard.sha256


def test_manifest_and_data_integrity(parent: Path) -> None:
    digest = sha256_file(parent / "release.json")
    with pytest.raises(BaselineError, match="SHA-256 mismatch"):
        verify_baseline(parent, revision=REVISION, manifest_sha256="0" * 64)
    baseline = verify_baseline(parent, revision=REVISION, manifest_sha256=digest)
    path = parent / baseline.shards[0].path
    with path.open("ab") as handle:
        handle.write(b"tamper")
    with pytest.raises(BaselineError, match="shard SHA-256"):
        verify_baseline(parent, revision=REVISION, manifest_sha256=digest)


def test_manifest_path_traversal(parent: Path) -> None:
    path = parent / "release.json"
    data = json.loads(path.read_text())
    data["outputs"][0]["path"] = "../other/evil.parquet"
    path.write_text(json.dumps(data))
    with pytest.raises(BaselineError, match="invalid or repeated"):
        verify_baseline(parent, revision=REVISION, manifest_sha256=sha256_file(path))


def test_resume(parent: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = verify_baseline(
        parent, revision=REVISION, manifest_sha256=sha256_file(parent / "release.json")
    )
    output = tmp_path / "index.sqlite"
    calls = []

    def interrupt(db: sqlite3.Connection, root: Path, shard: object) -> None:
        from the_turkish_commons.baseline import Shard

        assert isinstance(shard, Shard)
        calls.append(shard.path)
        if len(calls) == 2:
            raise RuntimeError("interrupted")
        _index_shard(db, root, shard)

    with monkeypatch.context() as patch:
        patch.setattr("the_turkish_commons.baseline._index_shard", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            build_baseline_index(baseline, output)
    assert not output.exists()
    assert output.with_name("index.sqlite.partial").exists()
    build_baseline_index(baseline, output)
    with closing(open_baseline_index(output, baseline)) as db:
        assert db.execute("SELECT COUNT(*) FROM documents").fetchone() == (2,)
        assert db.execute("SELECT COUNT(*) FROM completed").fetchone() == (2,)


def test_cli_and_identity(parent: Path, tmp_path: Path) -> None:
    from the_turkish_commons.cli import main

    digest = sha256_file(parent / "release.json")
    output = tmp_path / "cli.sqlite"
    args = [
        "baseline-index",
        str(parent),
        str(output),
        "--revision",
        REVISION,
        "--manifest-sha256",
        digest,
    ]
    assert main(args) == 0
    assert main(args) == 1  # refuse overwrite
    different_parent = verify_baseline(parent, revision="b" * 40, manifest_sha256=digest)
    with pytest.raises(BaselineError, match="different parent"):
        open_baseline_index(output, different_parent)
