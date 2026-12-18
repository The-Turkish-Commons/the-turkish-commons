"""Resumable, verified and polite downloads (standard library only).

A download is written to ``<dest>.part`` and renamed to ``dest`` only after its
length and checksum check out, so an existing ``dest`` is always complete. An
interrupted download resumes with an HTTP ``Range`` request; if the server
ignores the range, the download restarts from the beginning.

Politeness: every request carries a User-Agent that identifies the project,
requests to the same host are spaced by ``min_interval`` seconds, and
``robots.txt`` is honoured (RFC 9309: a 4xx answer allows everything, an
unreachable ``robots.txt`` disallows everything).

Some sites (e.g. Wikimedia) ask for contact details in the User-Agent. Set the
``TTC_CONTACT`` environment variable to append them; contact details are never
written into code or configuration files.
"""

from __future__ import annotations

import dataclasses
import hashlib
import http.client
import logging
import os
import time
import urllib.error
import urllib.request
import urllib.robotparser
from collections.abc import Callable
from dataclasses import dataclass
from email.message import Message
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

PROJECT_URL = "https://github.com/The-Turkish-Commons/the-turkish-commons"
CONTACT_ENV = "TTC_CONTACT"
ROBOTS_AGENT = "TTC"
"""Product token matched against ``User-agent`` lines in robots.txt."""

_DIGEST_LENGTHS = {"md5": 32, "sha1": 40, "sha256": 64}
_HEX = frozenset("0123456789abcdef")


def default_user_agent(version: str | None = None, contact: str | None = None) -> str:
    """``TTC/<version> (+<project URL>[; <contact>])``.

    ``contact`` defaults to the ``TTC_CONTACT`` environment variable.
    """
    if version is None:
        try:
            version = package_version("the-turkish-commons")
        except PackageNotFoundError:
            version = "0"
    if contact is None:
        contact = os.environ.get(CONTACT_ENV, "").strip() or None
    details = f"+{PROJECT_URL}" + (f"; {contact}" if contact else "")
    return f"{ROBOTS_AGENT}/{version} ({details})"


@dataclass(frozen=True)
class Checksum:
    """An expected digest, e.g. ``Checksum("sha256", "9f86...")``."""

    algorithm: str
    value: str

    def __post_init__(self) -> None:
        length = _DIGEST_LENGTHS.get(self.algorithm)
        if length is None:
            raise ValueError(
                f"unsupported checksum algorithm {self.algorithm!r}; "
                f"use one of {sorted(_DIGEST_LENGTHS)}"
            )
        value = self.value.strip().lower()
        if len(value) != length or not set(value) <= _HEX:
            raise ValueError(f"not a {self.algorithm} hex digest: {self.value!r}")
        object.__setattr__(self, "value", value)


def parse_checksum_file(text: str, algorithm: str = "sha256") -> dict[str, Checksum]:
    """Parse ``sha256sum``-style lines, ``<digest>  <file name>``, into a name -> checksum map."""
    sums: dict[str, Checksum] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        digest, _, name = line.partition(" ")
        name = name.strip().lstrip("*")
        if not name:
            raise ValueError(f"line {number}: expected '<digest>  <file name>', got {raw!r}")
        sums[name] = Checksum(algorithm, digest)
    return sums


def file_digest(path: Path, algorithm: str, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.new(algorithm)
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class DownloadError(RuntimeError):
    """A download could not be completed."""


class ChecksumMismatchError(DownloadError):
    """The downloaded (or already present) file does not match its expected checksum."""


class RobotsDisallowedError(DownloadError):
    """robots.txt does not allow the request (or could not be read)."""


class _TransientError(Exception):
    """A failure worth retrying (server error, short read, connection problem)."""


@dataclass(frozen=True)
class DownloadResult:
    url: str
    path: Path
    size: int
    sha256: str
    downloaded_bytes: int
    """Bytes transferred by this call; 0 if ``path`` was already complete."""
    resumed: bool
    """True if an earlier partial download was continued."""
    final_url: str | None = None
    """The address of the last response, after redirects; None if nothing was requested."""
    status: int | None = None
    """HTTP status of the last response (200, or 206 for a resumed download)."""
    content_type: str | None = None
    """``Content-Type`` of the last response, if it had one."""


@dataclass(frozen=True)
class _Transfer:
    """What one request wrote and how the server answered it."""

    written: int
    final_url: str | None = None
    status: int | None = None
    content_type: str | None = None


def _range_start(content_range: str | None) -> int | None:
    """``bytes 100-199/200`` -> 100."""
    if not content_range or not content_range.startswith("bytes "):
        return None
    span = content_range[6:].split("/", 1)[0]
    start, _, _ = span.partition("-")
    return int(start) if start.isdigit() else None


def _range_total(content_range: str | None) -> int | None:
    """``bytes */200`` or ``bytes 0-9/200`` -> 200."""
    if not content_range or "/" not in content_range:
        return None
    total = content_range.rsplit("/", 1)[1].strip()
    return int(total) if total.isdigit() else None


class Downloader:
    """Download files politely and verifiably; see the module docstring.

    ``opener``, ``sleep`` and ``clock`` exist for tests. The default opener
    honours the usual proxy environment variables.
    """

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        min_interval: float = 1.0,
        timeout: float = 60.0,
        retries: int = 3,
        backoff: float = 2.0,
        respect_robots: bool = True,
        chunk_size: int = 1 << 20,
        opener: urllib.request.OpenerDirector | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if min_interval < 0 or timeout <= 0 or retries < 0 or backoff < 0 or chunk_size <= 0:
            raise ValueError("invalid downloader settings")
        self.user_agent = user_agent or default_user_agent()
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.respect_robots = respect_robots
        self.chunk_size = chunk_size
        self._opener = opener or urllib.request.build_opener()
        self._sleep = sleep
        self._clock = clock
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def fetch(self, url: str, dest: Path, *, checksum: Checksum | None = None) -> DownloadResult:
        """Download ``url`` to ``dest`` unless ``dest`` is already there.

        An existing ``dest`` is checked against ``checksum`` (if given) and kept
        as is; a mismatch raises rather than silently replacing raw data.
        """
        dest = Path(dest)
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError(f"only http(s) URLs can be downloaded, got {url!r}")
        if dest.exists():
            sha256 = file_digest(dest, "sha256")
            self._verify(dest, checksum, sha256)
            logger.info("already downloaded", extra={"url": url, "path": str(dest)})
            return DownloadResult(url, dest, dest.stat().st_size, sha256, 0, resumed=False)
        self._check_robots(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        resumed = part.exists() and part.stat().st_size > 0
        transferred = 0
        failures = 0
        while True:
            try:
                last = self._transfer(url, part)
                transferred += last.written
                break
            except urllib.error.HTTPError as error:
                if error.code < 500 and error.code != 429:
                    raise DownloadError(f"{url}: HTTP {error.code} {error.reason}") from error
                problem: Exception = error
            except (
                _TransientError,
                urllib.error.URLError,
                ConnectionError,
                TimeoutError,
                http.client.HTTPException,
            ) as error:
                problem = error
            failures += 1
            if failures > self.retries:
                raise DownloadError(f"{url}: giving up after {failures} attempts: {problem}")
            delay = self.backoff * 2 ** (failures - 1)
            logger.warning(
                "download attempt failed, retrying",
                extra={"url": url, "error": str(problem), "delay_s": delay},
            )
            self._sleep(delay)
        sha256 = file_digest(part, "sha256")
        try:
            self._verify(part, checksum, sha256)
        except ChecksumMismatchError:
            part.unlink()
            raise
        part.replace(dest)
        logger.info(
            "downloaded",
            extra={"url": url, "path": str(dest), "bytes": transferred, "resumed": resumed},
        )
        return DownloadResult(
            url,
            dest,
            dest.stat().st_size,
            sha256,
            transferred,
            resumed,
            final_url=last.final_url,
            status=last.status,
            content_type=last.content_type,
        )

    def _verify(self, path: Path, checksum: Checksum | None, sha256: str) -> None:
        if checksum is None:
            return
        actual = sha256 if checksum.algorithm == "sha256" else file_digest(path, checksum.algorithm)
        if actual != checksum.value:
            raise ChecksumMismatchError(
                f"{path}: {checksum.algorithm} is {actual}, expected {checksum.value}"
            )

    def _throttle(self, url: str) -> None:
        host = urlsplit(url).netloc
        last = self._last_request.get(host)
        if last is not None:
            wait = self.min_interval - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last_request[host] = self._clock()

    def _open(self, url: str, headers: dict[str, str]) -> Any:
        self._throttle(url)
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent, **headers})
        return self._opener.open(request, timeout=self.timeout)

    def _check_robots(self, url: str) -> None:
        if not self.respect_robots:
            return
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        parser = self._robots[origin]
        if parser is not None and not parser.can_fetch(ROBOTS_AGENT, url):
            raise RobotsDisallowedError(f"{url}: disallowed by {origin}/robots.txt")

    def _load_robots(self, origin: str) -> urllib.robotparser.RobotFileParser | None:
        robots_url = f"{origin}/robots.txt"
        try:
            with self._open(robots_url, {}) as response:
                text = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as error:
            if 400 <= error.code < 500:
                return None  # no robots.txt: everything is allowed
            raise RobotsDisallowedError(
                f"{robots_url}: HTTP {error.code}; treating the site as disallowed"
            ) from error
        except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
            raise RobotsDisallowedError(
                f"{robots_url}: unreachable ({error}); treating the site as disallowed"
            ) from error
        parser = urllib.robotparser.RobotFileParser(robots_url)
        parser.parse(text.splitlines())
        return parser

    def _transfer(self, url: str, part: Path) -> _Transfer:
        """Append the rest of ``url`` to ``part``; return the bytes written and the response."""
        offset = part.stat().st_size if part.exists() else 0
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            response = self._open(url, headers)
        except urllib.error.HTTPError as error:
            if error.code == 416 and offset:
                total = _range_total(_header(error.headers, "Content-Range"))
                if total == offset:
                    return _Transfer(0)  # the partial file was already complete
                part.unlink()
                raise _TransientError("range not satisfiable; restarting") from error
            raise
        with response:
            mode = "wb"
            if offset and response.status == 206:
                start = _range_start(_header(response.headers, "Content-Range"))
                if start != offset:
                    raise DownloadError(f"{url}: server resumed at {start}, expected {offset}")
                mode = "ab"
            elif offset:
                logger.info("server ignored the range request; restarting", extra={"url": url})
            expected = _header(response.headers, "Content-Length")
            answer = _Transfer(
                0, response.geturl(), response.status, _header(response.headers, "Content-Type")
            )
            written = 0
            with part.open(mode) as handle:
                while chunk := response.read(self.chunk_size):
                    handle.write(chunk)
                    written += len(chunk)
        if expected is not None and expected.isdigit() and written != int(expected):
            raise _TransientError(f"short read: {written} of {expected} bytes")
        return dataclasses.replace(answer, written=written)


def _header(headers: Message | None, name: str) -> str | None:
    return None if headers is None else headers.get(name)
