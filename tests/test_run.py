"""``ttc run``: configuration, inputs, output guard, reader rejections and the CLI."""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from synthetic import SOURCE_ID, make_record, read_jsonl_gz, write_jsonl_gz
from the_turkish_commons.cli import main
from the_turkish_commons.config import ConfigError, load_config
from the_turkish_commons.download import Checksum, ChecksumMismatchError, DownloadResult
from the_turkish_commons.dt.stages import PROCESS_STAGE, SPLIT_STAGE
from the_turkish_commons.dt.writers import REJECTION_FIELDS
from the_turkish_commons.runner import (
    InputError,
    OutputExistsError,
    output_source_id,
    run_source,
)

KEPT = 6


def write_inputs(directory: Path) -> Path:
    """Six documents of the configured source and one of another source."""
    records = [make_record(index) for index in range(KEPT)]
    stray = make_record(99)
    stray["metadata"]["source_id"] = "other_source"
    return write_jsonl_gz(directory / "docs.jsonl.gz", [*records, stray])


def write_config(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def basic_config(tmp_path: Path, *, run_id: str = "run-1", extra: str = "") -> Path:
    write_inputs(tmp_path / "local")
    return write_config(
        tmp_path / "config.toml",
        f"""
source = "jsonl"
snapshot = "2026-12-01"
run_id = "{run_id}"
version = "v0.1-test"

[run]
tasks = 2

[[inputs]]
path = "local/docs.jsonl.gz"
{extra}

[source_options]
source_id = "{SOURCE_ID}"
""",
    )


def processed_rows(processed_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(processed_dir.glob("*/*.parquet")):
        rows.extend(pq.read_table(path).to_pylist())
    return rows


def test_config_defaults_and_paths(tmp_path: Path) -> None:
    config = load_config(basic_config(tmp_path))
    assert (config.source, config.snapshot, config.run_id, config.version) == (
        "jsonl",
        "2026-12-01",
        "run-1",
        "v0.1-test",
    )
    assert config.data_dir == tmp_path / "data"
    assert config.raw_dir == tmp_path / "data" / "raw" / "jsonl" / "2026-12-01"
    assert config.interim_dir == tmp_path / "data" / "interim" / "jsonl" / "run-1"
    assert config.processed_dir == tmp_path / "data" / "processed" / "v0.1-test"
    assert (config.tasks, config.workers) == (2, 1)
    assert config.download.respect_robots and config.download.min_interval == 1.0
    (spec,) = config.inputs
    assert (spec.filename, spec.path, spec.url) == (
        "docs.jsonl.gz",
        tmp_path / "local" / "docs.jsonl.gz",
        None,
    )
    assert dict(config.source_options) == {"source_id": SOURCE_ID}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (('version = "v0.1-test"', 'version = "v0.1-test"\ncolour = "red"'), "unknown keys"),
        (('run_id = "run-1"\n', ""), "missing keys"),
        (('source = "jsonl"', 'source = "nope"'), "unknown source"),
        (
            ('path = "local/docs.jsonl.gz"', 'path = "a"\nurl = "https://example.org/a"'),
            "exactly one",
        ),
        (('path = "local/docs.jsonl.gz"', 'url = "ftp://example.org/a.gz"'), "http"),
        (
            ('path = "local/docs.jsonl.gz"', 'path = "local/docs.jsonl.gz"\nsha256 = "abc"'),
            "hex digest",
        ),
        (("tasks = 2", "tasks = 0"), "integer >= 1"),
        (('run_id = "run-1"', 'run_id = "../escape"'), "letters, digits"),
        ((f'source_id = "{SOURCE_ID}"', 'source_id = "Not A Label"'), "snake_case"),
        ((f'source_id = "{SOURCE_ID}"', f'source_id = "{SOURCE_ID}"\nextra = 1'), "unknown"),
    ],
)
def test_invalid_configurations(tmp_path: Path, change: tuple[str, str], message: str) -> None:
    path = basic_config(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert change[0] in text
    path.write_text(text.replace(change[0], change[1], 1), encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(path)


def test_unsafe_input_names_need_an_explicit_filename(tmp_path: Path) -> None:
    path = basic_config(tmp_path)
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace('path = "local/docs.jsonl.gz"', 'url = "https://example.org/a%20b.gz"'),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="set 'filename'"):
        load_config(path)
    path.write_text(
        text.replace(
            'path = "local/docs.jsonl.gz"',
            'url = "https://example.org/a%20b.gz"\nfilename = "a-b.gz"',
        ),
        encoding="utf-8",
    )
    assert load_config(path).inputs[0].filename == "a-b.gz"


def test_duplicate_input_names_are_refused(tmp_path: Path) -> None:
    path = basic_config(tmp_path, extra='\n[[inputs]]\nurl = "https://example.org/x/docs.jsonl.gz"')
    with pytest.raises(ConfigError, match="unique"):
        load_config(path)


def test_missing_or_broken_config_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"missing\.toml"):
        load_config(tmp_path / "missing.toml")
    broken = write_config(tmp_path / "broken.toml", "source = ")
    with pytest.raises(ConfigError, match=r"broken\.toml"):
        load_config(broken)


def test_run_end_to_end(tmp_path: Path) -> None:
    config = load_config(basic_config(tmp_path))
    result = run_source(config)

    assert result.raw_files == (config.raw_dir / "docs.jsonl.gz",)
    assert result.raw_files[0].read_bytes() == (tmp_path / "local" / "docs.jsonl.gz").read_bytes()
    rows = processed_rows(config.processed_dir)
    assert len(rows) == KEPT
    assert {row["source_id"] for row in rows} == {SOURCE_ID}
    assert all(
        output_source_id(path.name) == SOURCE_ID
        for path in config.processed_dir.glob("*/*.parquet")
    )

    rejected = read_jsonl_gz(
        sorted((config.interim_dir / "rejections" / "reader").glob("*.jsonl.gz"))
    )
    assert [(row["step"], row["reason"]) for row in rejected] == [("reader", "source_id_mismatch")]
    assert set(rejected[0]) == set(REJECTION_FIELDS)
    for stage in (SPLIT_STAGE, PROCESS_STAGE):
        assert result.reports[stage].is_file()
    run_info = json.loads((config.interim_dir / "run.json").read_text(encoding="utf-8"))
    assert run_info["source_id"] == SOURCE_ID
    assert (config.interim_dir / "inputs.txt").read_text(encoding="utf-8") == "docs.jsonl.gz\n"


def test_output_guard_and_resume(tmp_path: Path) -> None:
    config = load_config(basic_config(tmp_path))
    run_source(config)
    before = sorted(p.name for p in config.processed_dir.glob("*/*.parquet"))

    with pytest.raises(OutputExistsError, match="--resume"):
        run_source(config)
    # Resuming a completed run changes nothing.
    run_source(config, resume=True)
    assert sorted(p.name for p in config.processed_dir.glob("*/*.parquet")) == before
    assert len(processed_rows(config.processed_dir)) == KEPT

    # A new run of the same source must not write into the same version.
    second = load_config(basic_config(tmp_path, run_id="run-2"))
    with pytest.raises(OutputExistsError, match="already holds output"):
        run_source(second)
    with pytest.raises(OutputExistsError, match="nothing to resume"):
        run_source(second, resume=True)


def test_raw_inputs_are_never_replaced(tmp_path: Path) -> None:
    config = load_config(basic_config(tmp_path))
    run_source(config)
    write_jsonl_gz(tmp_path / "local" / "docs.jsonl.gz", [make_record(7)])
    shutil.rmtree(config.interim_dir)
    shutil.rmtree(config.processed_dir)
    with pytest.raises(InputError, match="never replaced"):
        run_source(config)


def test_local_input_checksum_is_verified(tmp_path: Path) -> None:
    config = load_config(basic_config(tmp_path, extra=f'sha256 = "{"0" * 64}"'))
    with pytest.raises(ChecksumMismatchError):
        run_source(config)
    good = hashlib.sha256((tmp_path / "local" / "docs.jsonl.gz").read_bytes()).hexdigest()
    shutil.rmtree(config.data_dir)
    config = load_config(basic_config(tmp_path, extra=f'sha256 = "{good}"'))
    assert len(run_source(config).raw_files) == 1


def test_rewritten_inputs_keep_their_checksum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``basic_config`` rewrites the input; its checksum must not depend on the clock."""
    first = write_inputs(tmp_path / "local").read_bytes()
    monkeypatch.setattr(time, "time", lambda: 2_000_000_000.0)
    second = write_inputs(tmp_path / "local").read_bytes()
    assert first == second


class StubDownloader:
    """Stands in for ``Downloader``: copies a local file instead of fetching ``url``."""

    def __init__(self, source: Path) -> None:
        self.source = source
        self.calls: list[tuple[str, Path, Checksum | None]] = []

    def fetch(self, url: str, dest: Path, *, checksum: Checksum | None = None) -> DownloadResult:
        self.calls.append((url, dest, checksum))
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.source, dest)
        return DownloadResult(url, dest, dest.stat().st_size, "", dest.stat().st_size, False)


def test_url_inputs_use_the_downloader(tmp_path: Path) -> None:
    local = write_inputs(tmp_path / "remote")
    digest = hashlib.sha256(local.read_bytes()).hexdigest()
    path = write_config(
        tmp_path / "config.toml",
        f"""
source = "jsonl"
snapshot = "2026-12-01"
run_id = "run-1"
version = "v0.1-test"

[[inputs]]
url = "https://example.org/dumps/docs%2D2026.jsonl.gz"
sha256 = "{digest}"

[source_options]
source_id = "{SOURCE_ID}"
""",
    )
    config = load_config(path)
    assert config.inputs[0].filename == "docs-2026.jsonl.gz"
    stub = StubDownloader(local)
    run_source(config, downloader=stub)  # type: ignore[arg-type]
    ((url, dest, checksum),) = stub.calls
    assert url == "https://example.org/dumps/docs%2D2026.jsonl.gz"
    assert dest == config.raw_dir / "docs-2026.jsonl.gz"
    assert checksum == Checksum("sha256", digest)
    assert len(processed_rows(config.processed_dir)) == KEPT


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config_path = basic_config(tmp_path)
    assert main(["run", str(config_path)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["processed_dir"] == str(tmp_path / "data" / "processed" / "v0.1-test")

    assert main(["run", str(config_path)]) == 1
    assert "--resume" in capsys.readouterr().err
    assert main(["run", str(config_path), "--resume"]) == 0
    capsys.readouterr()

    assert main(["run", str(tmp_path / "missing.toml")]) == 2
    assert "missing.toml" in capsys.readouterr().err

    assert main(["sources"]) == 0
    assert capsys.readouterr().out.startswith("jsonl\t")


def test_output_source_id() -> None:
    assert output_source_id("000_wikipedia_tr_00001.parquet") == "wikipedia_tr"
    assert output_source_id("wikipedia_tr_00001.parquet") == "wikipedia_tr"
    assert output_source_id("000_wiki_2_00003.parquet") == "wiki_2"
