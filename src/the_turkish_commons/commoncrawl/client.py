"""Polite HTTPS access to Common Crawl's archive (``https://data.commoncrawl.org/``).

Common Crawl serves its data from Amazon S3 through CloudFront and can take only a limited
number of requests per second from all its users together; a ``503 Slow Down`` answer means
"slow down". ``CommonCrawlClient``:

- identifies TTC in the User-Agent (``download.default_user_agent``);
- runs at most ``max_concurrency`` requests at a time (default 4) and starts at most
  ``max_rate`` requests per second (default 10), over all threads together;
- retries ``403``, ``429``, ``5xx`` answers, cut-off transfers and connection failures with
  exponential backoff, honouring ``Retry-After``; after a ``403``, ``429`` or ``503`` every thread
  waits, not only the one that got it. Every file of the archive is public, so a ``403`` is a
  passing refusal of the CDN (seen in bursts during the phase 3 pilot), not a lack of access;
- asks for byte ranges and checks that the answer is the range asked for. A server that sends the
  whole file instead is an error, never a silent download of a file of a gigabyte or more.

``RemoteFile`` gives pyarrow a seekable file whose reads are range requests, so that a Parquet
file's footer and the column chunks a reader needs are all that is transferred.

``opener``, ``sleep`` and ``clock`` exist for tests. The default opener honours the usual proxy
environment variables.
"""

from __future__ import annotations

import http.client
import io
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from email.message import Message
from typing import Any
from urllib.parse import quote

from the_turkish_commons.download import default_user_agent

logger = logging.getLogger(__name__)

DATA_URL = "https://data.commoncrawl.org/"
MAX_CONCURRENCY = 4
MAX_RATE = 10.0
"""Requests started per second, over all threads (phase 3 plan §11)."""

RETRY_STATUSES = frozenset({403, 429, 500, 502, 503, 504})
SLOW_DOWN_STATUSES = frozenset({403, 429, 503})

_CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+|\*)")
_SAFE_PATH = re.compile(r"[A-Za-z0-9._~=/,+:%-]+")


class CommonCrawlError(RuntimeError):
    """A request to Common Crawl failed for good."""


class RangeMismatchError(CommonCrawlError):
    """The server did not answer with the byte range asked for."""


class _Retry(Exception):
    """A failure worth another attempt."""

    def __init__(self, message: str, *, status: int | None = None, retry_after: float = 0.0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class ClientStats:
    requests: int
    bytes: int
    retries: int
    slow_downs: int


def check_path(path: str) -> str:
    """A path relative to the archive's root, such as ``crawl-data/CC-MAIN-2026-51/warc.paths.gz``.

    Absolute URLs, ``..`` segments and characters outside the archive's naming are refused, so
    that a path read from an index can never point the client elsewhere.
    """
    if (
        not path
        or path.startswith("/")
        or "//" in path
        or "\\" in path
        or any(part in ("", ".", "..") for part in path.split("/"))
        or _SAFE_PATH.fullmatch(path) is None
    ):
        raise ValueError(f"not a path in the Common Crawl archive: {path!r}")
    return path


def _retry_after(headers: Message | None) -> float:
    value = None if headers is None else headers.get("Retry-After")
    if value is None:
        return 0.0
    try:
        return max(0.0, float(value))
    except ValueError:
        return 0.0  # an HTTP date: fall back to the backoff


def _parse_content_range(value: str | None) -> tuple[int, int, int | None] | None:
    match = _CONTENT_RANGE.fullmatch((value or "").strip())
    if match is None:
        return None
    total = None if match.group(3) == "*" else int(match.group(3))
    return int(match.group(1)), int(match.group(2)), total


class CommonCrawlClient:
    """Requests to Common Crawl's archive; see the module docstring. Thread-safe."""

    def __init__(
        self,
        *,
        base_url: str = DATA_URL,
        user_agent: str | None = None,
        max_concurrency: int = MAX_CONCURRENCY,
        max_rate: float = MAX_RATE,
        timeout: float = 120.0,
        retries: int = 8,
        backoff: float = 2.0,
        max_backoff: float = 120.0,
        opener: urllib.request.OpenerDirector | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not base_url.startswith("https://") or not base_url.endswith("/"):
            raise ValueError(f"base_url must be an https:// URL ending in '/', got {base_url!r}")
        if max_concurrency < 1 or max_rate <= 0 or timeout <= 0 or retries < 0 or backoff < 0:
            raise ValueError("invalid client settings")
        self.base_url = base_url
        self.user_agent = user_agent or default_user_agent()
        self.max_concurrency = max_concurrency
        self.max_rate = max_rate
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.max_backoff = max_backoff
        self._opener = opener or urllib.request.build_opener()
        self._sleep = sleep
        self._clock = clock
        self._slots = threading.BoundedSemaphore(max_concurrency)
        self._pace = threading.Lock()
        self._next_start = 0.0
        self._paused_until = 0.0
        self._count = threading.Lock()
        self._requests = 0
        self._bytes = 0
        self._retries = 0
        self._slow_downs = 0

    # -- public API -------------------------------------------------------------------------

    def url(self, path: str) -> str:
        return self.base_url + quote(check_path(path), safe="/=,+:%~-._")

    @property
    def stats(self) -> ClientStats:
        with self._count:
            return ClientStats(self._requests, self._bytes, self._retries, self._slow_downs)

    def size(self, path: str) -> int:
        """The size of a file in bytes, from a ``HEAD`` request."""
        _status, headers, _body = self._request(self.url(path), {}, method="HEAD")
        length = headers.get("Content-Length")
        if length is None or not length.isdigit():
            raise CommonCrawlError(f"{path}: no Content-Length in the HEAD answer")
        return int(length)

    def get(self, path: str, *, max_bytes: int = 64 << 20) -> bytes:
        """A whole (small) file, such as a ``*.paths.gz`` list."""
        status, _headers, body = self._request(self.url(path), {})
        if status != 200:
            raise CommonCrawlError(f"{path}: HTTP {status}")
        if len(body) > max_bytes:
            raise CommonCrawlError(f"{path}: larger than {max_bytes} bytes")
        return body

    def get_range(self, path: str, start: int, length: int, *, size: int | None = None) -> bytes:
        """``length`` bytes of ``path`` from ``start`` (fewer only where the file ends first,
        when ``size`` is given)."""
        if start < 0 or length <= 0:
            raise ValueError(f"bad byte range: start={start}, length={length}")
        end = start + length - 1
        if size is not None:
            if start >= size:
                raise ValueError(f"{path}: range starts at {start}, past the end ({size})")
            end = min(end, size - 1)
        url = self.url(path)
        status, headers, body = self._request(url, {"Range": f"bytes={start}-{end}"})
        if status != 206:
            raise RangeMismatchError(f"{path}: asked for bytes {start}-{end}, got HTTP {status}")
        answered = _parse_content_range(headers.get("Content-Range"))
        if answered is None or answered[0] != start or answered[1] > end:
            raise RangeMismatchError(
                f"{path}: asked for bytes {start}-{end}, got {headers.get('Content-Range')!r}"
            )
        expected = answered[1] - answered[0] + 1
        if len(body) != expected or (size is None and answered[1] != end):
            raise RangeMismatchError(
                f"{path}: asked for bytes {start}-{end}, got {len(body)} bytes "
                f"({headers.get('Content-Range')})"
            )
        return body

    def open(self, path: str, *, size: int | None = None) -> RemoteFile:
        """A seekable, read-only file over range requests (for ``pyarrow.parquet``)."""
        return RemoteFile(self, path, self.size(path) if size is None else size)

    # -- internals ----------------------------------------------------------------------------

    def _wait_turn(self) -> None:
        """Block until this thread may start a request: at most ``max_rate`` starts per second,
        and none while a slow-down pause lasts."""
        with self._pace:
            now = self._clock()
            ready = max(self._next_start, self._paused_until)
            if ready > now:
                self._sleep(ready - now)
                now = self._clock()
            self._next_start = max(now, ready) + 1.0 / self.max_rate

    def _pause(self, delay: float) -> None:
        with self._pace:
            self._paused_until = max(self._paused_until, self._clock() + delay)

    def _attempt(
        self, url: str, headers: dict[str, str], method: str
    ) -> tuple[int, Message, bytes]:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "identity", **headers},
            method=method,
        )
        try:
            with self._slots, self._opener.open(request, timeout=self.timeout) as response:
                status: int = response.status
                answer: Message = response.headers
                body: bytes = b"" if method == "HEAD" else response.read()
        except urllib.error.HTTPError as error:
            error.close()
            if error.code in RETRY_STATUSES:
                raise _Retry(
                    f"HTTP {error.code}", status=error.code, retry_after=_retry_after(error.headers)
                ) from error
            raise CommonCrawlError(f"{url}: HTTP {error.code} {error.reason}") from error
        except (
            urllib.error.URLError,
            ConnectionError,
            TimeoutError,
            http.client.HTTPException,
        ) as error:
            raise _Retry(f"{type(error).__name__}: {error}") from error
        expected = answer.get("Content-Length")
        complete = expected is None or not expected.isdigit() or len(body) == int(expected)
        if method != "HEAD" and not complete:
            raise _Retry(f"short read: {len(body)} of {expected} bytes")
        return status, answer, body

    def _request(
        self, url: str, headers: dict[str, str], *, method: str = "GET"
    ) -> tuple[int, Message, bytes]:
        failures = 0
        while True:
            self._wait_turn()
            try:
                status, answer, body = self._attempt(url, headers, method)
            except _Retry as problem:
                failures += 1
                slow_down = problem.status in SLOW_DOWN_STATUSES
                with self._count:
                    self._requests += 1
                    self._retries += 1
                    self._slow_downs += slow_down
                if failures > self.retries:
                    raise CommonCrawlError(
                        f"{url}: giving up after {failures} attempts: {problem}"
                    ) from problem
                delay = max(
                    problem.retry_after, min(self.max_backoff, self.backoff * 2 ** (failures - 1))
                )
                if slow_down:
                    self._pause(delay)
                logger.warning(
                    "Common Crawl request failed, retrying",
                    extra={"url": url, "error": str(problem), "delay_s": delay},
                )
                self._sleep(delay)
                continue
            with self._count:
                self._requests += 1
                self._bytes += len(body)
            return status, answer, body


class RemoteFile(io.RawIOBase):
    """A read-only, seekable file whose reads are range requests to Common Crawl.

    Each ``read`` is one request, so readers should read in large pieces: pyarrow reads a
    Parquet footer and then whole column chunks.
    """

    def __init__(self, client: CommonCrawlClient, path: str, size: int) -> None:
        super().__init__()
        if size < 0:
            raise ValueError("size must not be negative")
        self.client = client
        self.path = check_path(path)
        self.size = size
        self.bytes_read = 0
        self.requests = 0
        self._position = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._position

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            position = offset
        elif whence == io.SEEK_CUR:
            position = self._position + offset
        elif whence == io.SEEK_END:
            position = self.size + offset
        else:
            raise ValueError(f"bad whence {whence}")
        if position < 0:
            raise ValueError("negative seek position")
        self._position = position
        return position

    def read(self, size: int | None = -1) -> bytes:
        if self.closed:
            raise ValueError("read from a closed file")
        remaining = self.size - self._position
        if size is None or size < 0:
            size = remaining
        size = min(size, remaining)
        if size <= 0:
            return b""
        data = self.client.get_range(self.path, self._position, size, size=self.size)
        self._position += len(data)
        self.bytes_read += len(data)
        self.requests += 1
        return data

    def readinto(self, buffer: Any) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def readall(self) -> bytes:
        return self.read(-1)
