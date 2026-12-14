import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from the_turkish_commons.provenance import (
    PIPELINE_VERSION_ENV,
    UNKNOWN_VERSION,
    InputFile,
    ManifestMismatchError,
    RunManifest,
    ensure_run_manifest,
    get_pipeline_version,
    sha256_file,
)


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(PIPELINE_VERSION_ENV, raising=False)
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.org")
    git(root, "config", "user.name", "Test")
    (root / "code.py").write_text("x = 1\n")
    git(root, "add", "code.py")
    git(root, "commit", "-q", "-m", "init")
    return root


class TestPipelineVersion:
    def test_clean_checkout_is_commit(self, repo: Path) -> None:
        assert get_pipeline_version(repo) == git(repo, "rev-parse", "HEAD")

    def test_modified_checkout_is_dirty(self, repo: Path) -> None:
        (repo / "code.py").write_text("x = 2\n")
        assert get_pipeline_version(repo) == git(repo, "rev-parse", "HEAD") + "-dirty"

    def test_untracked_files_do_not_count(self, repo: Path) -> None:
        (repo / "scratch.txt").write_text("notes\n")
        assert not get_pipeline_version(repo).endswith("-dirty")

    def test_env_var_wins(self, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(PIPELINE_VERSION_ENV, "v0.1.0")
        assert get_pipeline_version(repo) == "v0.1.0"

    def test_outside_git(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(PIPELINE_VERSION_ENV, raising=False)
        plain = tmp_path / "plain"
        plain.mkdir()
        assert get_pipeline_version(plain) == UNKNOWN_VERSION


def test_sha256_file(tmp_path: Path) -> None:
    path = tmp_path / "data.bin"
    payload = b"turkish commons" * 100_000
    path.write_bytes(payload)
    assert sha256_file(path, chunk_size=4096) == hashlib.sha256(payload).hexdigest()
    entry = InputFile.from_path(path)
    assert entry.size == len(payload)


class TestRunManifest:
    def manifest(self, **overrides: object) -> RunManifest:
        fields: dict[str, object] = {
            "run_id": "run-1",
            "stage": "process",
            "config": {"tasks": 4, "filters": [{"step": "a"}]},
            "pipeline_version": "abc123",
            "inputs": (InputFile("shards/000.jsonl.gz", 10, "f" * 64),),
        }
        fields.update(overrides)
        return RunManifest(**fields)  # type: ignore[arg-type]

    def test_new_run_is_recorded(self, tmp_path: Path) -> None:
        path = tmp_path / "manifest.process.json"
        stored = ensure_run_manifest(path, self.manifest())
        on_disk = json.loads(path.read_text())
        assert on_disk == stored
        assert on_disk["config"]["filters"] == [{"step": "a"}]
        assert on_disk["environment"]["datatrove"] == "0.11.0"

    def test_resume_with_same_settings(self, tmp_path: Path) -> None:
        path = tmp_path / "manifest.json"
        first = ensure_run_manifest(path, self.manifest(created_at="2026-12-14T10:00:00+00:00"))
        again = ensure_run_manifest(path, self.manifest(created_at="2026-12-15T10:00:00+00:00"))
        assert again == first

    @pytest.mark.parametrize(
        "change",
        [
            {"config": {"tasks": 8, "filters": [{"step": "a"}]}},
            {"pipeline_version": "def456"},
            {"inputs": ()},
        ],
    )
    def test_resume_with_changes_is_refused(
        self, tmp_path: Path, change: dict[str, object]
    ) -> None:
        path = tmp_path / "manifest.json"
        ensure_run_manifest(path, self.manifest())
        with pytest.raises(ManifestMismatchError):
            ensure_run_manifest(path, self.manifest(**change))
