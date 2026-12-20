"""The local check of scripts/publish-release.sh (``--check-only``); the Hub steps are not run."""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from test_release import row, write
from the_turkish_commons.release import build_release

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "publish-release.sh"


def check(release: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), str(release), "--check-only"],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def release(tmp_path: Path) -> Path:
    root = tmp_path / "processed" / "v0.2-test"
    write(
        root / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet",
        [row("w1", "wikipedia_tr", "Ankara."), row("w2", "wikipedia_tr", "Ankara.")],
    )
    output = tmp_path / "release"
    build_release(root, output, name="v0.2-test")
    return output


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_check_only(release: Path) -> None:
    done = check(release)
    assert done.returncode == 0, done.stderr
    assert "v0.2-test: 1 data files match release.json; 1 documents" in done.stdout
    assert "nothing was uploaded" in done.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_check_finds_problems(release: Path) -> None:
    data = release / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet"
    data.write_bytes(data.read_bytes() + b"x")
    assert "SHA-256 differs" in check(release).stderr
    stray = release / "cc_by_sa" / "wikipedia_tr" / "001_00000.parquet"
    stray.write_bytes(b"")
    assert "differ from release.json" in check(release).stderr
    stray.unlink()
    with gzip.open(release / "rejections" / "near_duplicate.jsonl.gz", "wt") as handle:
        handle.write(json.dumps({"id": "x", "text": "Ankara."}) + "\n")
    assert "holds text" in check(release).stderr
    (release / "provenance" / "v0.2-test").mkdir(parents=True)
    (release / "provenance" / "v0.2-test" / "SHA256SUMS").write_text(
        "0" * 64 + "  run.json\n", encoding="utf-8"
    )
    failed = check(release)
    assert failed.returncode != 0
    assert "run.json: missing or SHA-256 differs" in failed.stderr
