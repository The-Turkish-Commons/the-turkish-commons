"""Run configuration for ``ttc run``, read from a TOML file.

Example (see ``docs/pipeline.md``)::

    source = "jsonl"
    snapshot = "2026-12-01"
    run_id = "2026-12-14-a"
    version = "v0.1-dev"
    data_dir = "data"            # relative to this file; default "data"
    license_snapshot = "license.html"  # required by sources whose license rests on a web page

    [run]
    tasks = 4
    workers = 2

    [download]
    min_interval = 1.0           # seconds between requests to one host
    respect_robots = true

    [[inputs]]
    url = "https://example.org/docs.jsonl.gz"
    sha256 = "..."

    [[inputs]]
    path = "local/more.jsonl.gz" # a local file, copied into the raw directory

    [[inputs]]
    path = "local/license.html"  # from ttc license-snapshot, with license.html.json

    [source_options]
    source_id = "example_docs"

    [language]                   # optional; see docs/language.md
    model = "models/glotlid/model_v4.bin"   # relative to this file
    sha256 = "..."
    languages = ["tur_Latn"]     # default
    min_score = 0.5              # default 0.0
    mode = "flag"                # "flag" (default) or "drop"
    min_chars = 40               # default 40; shorter prose is not judged
    min_turkish = 0.01           # optional; judge by the probability of Turkish alone

Unknown keys are errors, so that a typo cannot silently fall back to a default.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any
from urllib.parse import unquote, urlsplit

from the_turkish_commons.core.language import TURKISH, is_valid_lang_code
from the_turkish_commons.download import Checksum
from the_turkish_commons.license_snapshot import snapshot_files
from the_turkish_commons.sources.registry import SourceSpec, get_source

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
"""Allowed snapshot, run_id, version and input file names: one safe path segment."""

_TOP_KEYS = {
    "source",
    "snapshot",
    "run_id",
    "version",
    "data_dir",
    "run",
    "download",
    "inputs",
    "source_options",
    "language",
    "license_snapshot",
}
_REQUIRED_TOP_KEYS = {"source", "snapshot", "run_id", "version", "inputs"}
_RUN_KEYS = {"tasks", "workers"}
_DOWNLOAD_KEYS = {"min_interval", "timeout", "retries", "respect_robots"}
_INPUT_KEYS = {"url", "path", "sha256", "md5", "filename"}
_LANGUAGE_KEYS = {"model", "sha256", "languages", "min_score", "mode", "min_chars", "min_turkish"}
_LANGUAGE_MODES = ("flag", "drop")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class ConfigError(ValueError):
    """The configuration file is missing, unreadable or invalid."""


@dataclass(frozen=True)
class InputSpec:
    """One raw input: downloaded from ``url`` or copied from ``path``, stored as ``filename``."""

    filename: str
    url: str | None = None
    path: Path | None = None
    checksum: Checksum | None = None


@dataclass(frozen=True)
class DownloadSettings:
    min_interval: float = 1.0
    timeout: float = 60.0
    retries: int = 3
    respect_robots: bool = True


@dataclass(frozen=True)
class LanguageConfig:
    """Language identification in the process stage (``docs/language.md``)."""

    model: Path
    sha256: str
    languages: frozenset[str] = frozenset({TURKISH})
    min_score: float = 0.0
    mode: str = "flag"
    """``flag`` adds ``wrong_language``/``low_language_score`` to ``quality_flags``;
    ``drop`` rejects those documents."""
    min_chars: int = 40
    """Documents whose prose is shorter than this are identified but never flagged or
    dropped, because the model is unreliable on a few words."""
    min_turkish: float | None = None
    """When set, a document is judged by its probability of Turkish alone: below this it
    is ``wrong_language``, otherwise it passes, whatever the most likely language."""


@dataclass(frozen=True)
class RunConfig:
    source: str
    snapshot: str
    run_id: str
    version: str
    data_dir: Path
    inputs: tuple[InputSpec, ...]
    source_options: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    tasks: int = 1
    workers: int = 1
    download: DownloadSettings = field(default_factory=DownloadSettings)
    language: LanguageConfig | None = None
    license_snapshot: str | None = None
    """File name of the copy of the source's license page (``docs/provenance.md``)."""

    @property
    def raw_dir(self) -> Path:
        """``<data_dir>/raw/<source>/<snapshot>/``: inputs, never modified once complete."""
        return self.data_dir / "raw" / self.source / self.snapshot

    @property
    def interim_dir(self) -> Path:
        """``<data_dir>/interim/<source>/<run_id>/``: shards, rejections, logs, manifests."""
        return self.data_dir / "interim" / self.source / self.run_id

    @property
    def processed_dir(self) -> Path:
        """``<data_dir>/processed/<version>/``: Parquet files by subset."""
        return self.data_dir / "processed" / self.version


def run_side_inputs(
    spec: SourceSpec, options: Mapping[str, Any], snapshot: str | None
) -> frozenset[str]:
    """The inputs of a run that are side data, not documents: the source's own side
    inputs and the copy of its license page with its record."""
    return spec.side_inputs(options) | (snapshot_files(snapshot) if snapshot else frozenset())


def load_config(path: Path) -> RunConfig:
    """Read and validate a TOML run configuration; relative paths are relative to its directory."""
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as error:
        raise ConfigError(f"{path}: {error.strerror or error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path}: {error}") from error
    try:
        return parse_config(data, base_dir=path.parent)
    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from None


def parse_config(data: Mapping[str, Any], base_dir: Path) -> RunConfig:
    _check_keys("configuration", data, _TOP_KEYS, _REQUIRED_TOP_KEYS)
    source = _string(data, "source")
    try:
        spec = get_source(source)
    except ValueError as error:
        raise ConfigError(str(error)) from None
    options = _table(data, "source_options")
    for key, value in options.items():
        if not _plain_value(value):
            raise ConfigError(f"source_options.{key}: only strings, numbers, booleans and lists")
    try:
        spec.check_options(options)
        spec.source_id(options)
        snapshot = _license_snapshot(data, spec)
        side_inputs = run_side_inputs(spec, options, snapshot)
    except ValueError as error:
        raise ConfigError(str(error)) from None
    inputs = _inputs(data.get("inputs"), base_dir)
    names = {item.filename for item in inputs}
    missing = sorted(side_inputs - names)
    if missing:
        raise ConfigError(f"source_options name side inputs that are not inputs: {missing}")
    if not names - side_inputs:
        raise ConfigError("inputs: no document inputs besides the side inputs")

    run = _table(data, "run")
    _check_keys("[run]", run, _RUN_KEYS)
    download = _table(data, "download")
    _check_keys("[download]", download, _DOWNLOAD_KEYS)
    data_dir = Path(_string(data, "data_dir", default="data"))
    return RunConfig(
        source=source,
        snapshot=_name(data, "snapshot"),
        run_id=_name(data, "run_id"),
        version=_name(data, "version"),
        data_dir=data_dir if data_dir.is_absolute() else base_dir / data_dir,
        inputs=inputs,
        source_options=MappingProxyType(dict(options)),
        tasks=_int(run, "tasks", default=1, minimum=1),
        workers=_int(run, "workers", default=1, minimum=1),
        download=DownloadSettings(
            min_interval=_float(download, "min_interval", default=1.0, minimum=0.0),
            timeout=_float(download, "timeout", default=60.0, minimum=0.001),
            retries=_int(download, "retries", default=3, minimum=0),
            respect_robots=_bool(download, "respect_robots", default=True),
        ),
        language=_language(data, base_dir),
        license_snapshot=snapshot,
    )


def _license_snapshot(data: Mapping[str, Any], spec: SourceSpec) -> str | None:
    """The configured copy of the source's license page: required if the source has one."""
    page = spec.license_page
    if page is None:
        if "license_snapshot" in data:
            raise ConfigError(
                f"license_snapshot: the license of source {spec.name!r} does not rest on a "
                "web page; remove the key"
            )
        return None
    if "license_snapshot" not in data:
        raise ConfigError(
            f"license_snapshot: source {spec.name!r} needs a copy of the page its license "
            f"rests on ({page.url}); make one with 'ttc license-snapshot {spec.name} FILE' "
            "and give FILE and FILE.json as inputs"
        )
    return _name(data, "license_snapshot")


def _language(data: Mapping[str, Any], base_dir: Path) -> LanguageConfig | None:
    if "language" not in data:
        return None
    table = _table(data, "language")
    _check_keys("[language]", table, _LANGUAGE_KEYS, {"model", "sha256"})
    model = Path(_string(table, "model"))
    sha256 = _string(table, "sha256").lower()
    if not _SHA256.fullmatch(sha256):
        raise ConfigError("[language] sha256: expected 64 hexadecimal digits")
    languages = table.get("languages", [TURKISH])
    if (
        not isinstance(languages, list)
        or not languages
        or not all(isinstance(code, str) and is_valid_lang_code(code) for code in languages)
    ):
        raise ConfigError("[language] languages: expected a list of codes such as 'tur_Latn'")
    min_score = _float(table, "min_score", default=0.0, minimum=0.0)
    if min_score > 1.0:
        raise ConfigError("[language] min_score: expected a number between 0 and 1")
    mode = _string(table, "mode", default="flag")
    if mode not in _LANGUAGE_MODES:
        raise ConfigError(f"[language] mode: expected one of {list(_LANGUAGE_MODES)}")
    min_chars = _int(table, "min_chars", default=40, minimum=0)
    min_turkish = None
    if "min_turkish" in table:
        min_turkish = _float(table, "min_turkish", default=0.0, minimum=0.0)
        if min_turkish > 1.0:
            raise ConfigError("[language] min_turkish: expected a number between 0 and 1")
    return LanguageConfig(
        model=model if model.is_absolute() else base_dir / model,
        sha256=sha256,
        languages=frozenset(languages),
        min_score=min_score,
        mode=mode,
        min_chars=min_chars,
        min_turkish=min_turkish,
    )


def _check_keys(
    where: str,
    table: Mapping[str, Any],
    allowed: set[str],
    required: set[str] | frozenset[str] = frozenset(),
) -> None:
    unknown = sorted(table.keys() - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown keys {unknown}")
    missing = sorted(required - table.keys())
    if missing:
        raise ConfigError(f"{where}: missing keys {missing}")


def _string(table: Mapping[str, Any], key: str, default: str | None = None) -> str:
    value = table.get(key, default)
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{key}: expected a non-empty string")
    return value


def _name(table: Mapping[str, Any], key: str) -> str:
    value = _string(table, key)
    if not _NAME.fullmatch(value):
        raise ConfigError(f"{key}: use letters, digits, '.', '_' and '-' only, got {value!r}")
    return value


def _table(table: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = table.get(key, {})
    if not isinstance(value, Mapping):
        raise ConfigError(f"{key}: expected a table")
    return value


def _int(table: Mapping[str, Any], key: str, *, default: int, minimum: int) -> int:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"{key}: expected an integer >= {minimum}")
    return value


def _float(table: Mapping[str, Any], key: str, *, default: float, minimum: float) -> float:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or value < minimum:
        raise ConfigError(f"{key}: expected a number >= {minimum}")
    return float(value)


def _bool(table: Mapping[str, Any], key: str, *, default: bool) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{key}: expected true or false")
    return value


def _plain_value(value: object) -> bool:
    if isinstance(value, list):
        return all(_plain_value(item) for item in value)
    return isinstance(value, str | int | float | bool)


def _inputs(value: object, base_dir: Path) -> tuple[InputSpec, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError("inputs: expected at least one [[inputs]] table")
    inputs: list[InputSpec] = []
    for number, item in enumerate(value, 1):
        where = f"inputs #{number}"
        if not isinstance(item, Mapping):
            raise ConfigError(f"{where}: expected a table")
        _check_keys(where, item, _INPUT_KEYS)
        if ("url" in item) == ("path" in item):
            raise ConfigError(f"{where}: give exactly one of 'url' and 'path'")
        if "sha256" in item and "md5" in item:
            raise ConfigError(f"{where}: give at most one of 'sha256' and 'md5'")
        checksum = None
        for algorithm in ("sha256", "md5"):
            if algorithm in item:
                try:
                    checksum = Checksum(algorithm, _string(item, algorithm))
                except ValueError as error:
                    raise ConfigError(f"{where}: {error}") from None
        url = path = None
        if "url" in item:
            url = _string(item, "url")
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise ConfigError(f"{where}: url must be http(s), got {url!r}")
            default_name = unquote(PurePosixPath(parts.path).name)
        else:
            raw_path = Path(_string(item, "path"))
            path = raw_path if raw_path.is_absolute() else base_dir / raw_path
            default_name = path.name
        filename = _string(item, "filename", default=default_name or "")
        if not _NAME.fullmatch(filename) or filename.endswith(".part"):
            raise ConfigError(f"{where}: invalid file name {filename!r}; set 'filename'")
        inputs.append(InputSpec(filename=filename, url=url, path=path, checksum=checksum))
    names = [spec.filename for spec in inputs]
    if len(set(names)) != len(names):
        raise ConfigError(f"inputs: file names must be unique, got {names}")
    return tuple(inputs)
