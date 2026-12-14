"""Run provenance: which code ran, on which inputs, with which settings.

Every pipeline stage writes a manifest before it starts. Resuming an interrupted
stage is only allowed with the same settings, inputs and code version; otherwise
outputs produced under different conditions would be mixed in one run.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

PIPELINE_VERSION_ENV = "TTC_PIPELINE_VERSION"
UNKNOWN_VERSION = "unknown"

_RESUME_KEYS = ("run_id", "stage", "config", "pipeline_version", "inputs")


def get_pipeline_version(repo_dir: Path | None = None) -> str:
    """Identify the code that is running.

    Order of precedence:

    1. the ``TTC_PIPELINE_VERSION`` environment variable (for containers and CI),
    2. the git commit of ``repo_dir`` (default: this package's directory), with a
       ``-dirty`` suffix if tracked files have uncommitted changes,
    3. ``"unknown"`` if neither is available.
    """
    if env_version := os.environ.get(PIPELINE_VERSION_ENV):
        return env_version
    cwd = repo_dir if repo_dir is not None else Path(__file__).resolve().parent
    try:
        commit = _git(["rev-parse", "HEAD"], cwd)
        changes = _git(["status", "--porcelain", "--untracked-files=no"], cwd)
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN_VERSION
    return f"{commit}-dirty" if changes else commit


def _git(args: list[str], cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=10
    )
    return result.stdout.strip()


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    """Hex SHA-256 digest of a file, read in chunks (bounded memory)."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class InputFile:
    path: str
    size: int
    sha256: str

    @classmethod
    def from_path(cls, path: Path) -> InputFile:
        return cls(path=str(path), size=path.stat().st_size, sha256=sha256_file(path))


def _utc_now() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds")


def _package_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return UNKNOWN_VERSION


def _environment() -> dict[str, str]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "the-turkish-commons": _package_version("the-turkish-commons"),
        "datatrove": _package_version("datatrove"),
        "pyarrow": _package_version("pyarrow"),
        "ftfy": _package_version("ftfy"),
    }


@dataclass(frozen=True)
class RunManifest:
    """What a stage run is: identity, settings, code version and inputs."""

    run_id: str
    stage: str
    config: dict[str, Any]
    pipeline_version: str
    inputs: tuple[InputFile, ...] = ()
    created_at: str = field(default_factory=_utc_now)
    environment: dict[str, str] = field(default_factory=_environment)

    def to_json_dict(self) -> dict[str, Any]:
        # The JSON round trip turns tuples into lists, so comparisons with a
        # manifest read back from disk are like for like.
        data: dict[str, Any] = json.loads(json.dumps(asdict(self)))
        return data


class ManifestMismatchError(RuntimeError):
    """An existing run was started with different settings, inputs or code."""


def write_json_atomic(path: Path, data: Any) -> None:
    """Write JSON via a temporary file and rename, so readers never see a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def ensure_run_manifest(path: Path, manifest: RunManifest) -> dict[str, Any]:
    """Record a new run, or check that a resumed run matches the recorded one.

    Returns the manifest as stored on disk. Raises ``ManifestMismatchError`` if a
    manifest already exists at ``path`` and differs in run ID, stage, config,
    pipeline version or inputs. Start a new run ID in that case.
    """
    current = manifest.to_json_dict()
    if path.exists():
        recorded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        changed = [key for key in _RESUME_KEYS if recorded.get(key) != current[key]]
        if changed:
            raise ManifestMismatchError(
                f"cannot resume run {recorded.get('run_id')!r} stage {recorded.get('stage')!r}: "
                f"{', '.join(changed)} changed since it started; use a new run ID"
            )
        return recorded
    write_json_atomic(path, current)
    return current
