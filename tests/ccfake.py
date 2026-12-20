"""A fake Common Crawl server for tests: files in memory, range requests, scripted failures.

No network access; the index files are synthetic and hold no real URLs or personal data.
"""

from __future__ import annotations

import gzip
import io
import random
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from email.message import Message
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from the_turkish_commons.commoncrawl.client import DATA_URL, CommonCrawlClient

CRAWL = "CC-MAIN-2099-01"


def _message(headers: dict[str, str]) -> Message:
    message = Message()
    for key, value in headers.items():
        message[key] = value
    return message


class FakeResponse:
    def __init__(self, url: str, status: int, headers: dict[str, str], body: bytes) -> None:
        self.url = url
        self.status = status
        self.headers = _message(headers)
        self._body = body

    def read(self, size: int = -1) -> bytes:
        return self._body

    def geturl(self) -> str:
        return self.url

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


@dataclass
class Seen:
    url: str
    method: str
    range: str | None
    user_agent: str | None


@dataclass
class FakeServer(urllib.request.OpenerDirector):
    """Serves ``files`` (path relative to the archive's root -> bytes).

    ``failures`` are answered first, one per request: an HTTP status code to fail with, an
    exception to raise, or ``"short"`` for a body shorter than its ``Content-Length``.
    """

    files: dict[str, bytes] = field(default_factory=dict)
    failures: list[int | Exception | str] = field(default_factory=list)
    retry_after: str | None = None
    ignore_range: bool = False
    seen: list[Seen] = field(default_factory=list)

    def __post_init__(self) -> None:
        super().__init__()

    def open(self, fullurl: Any, data: Any = None, timeout: Any = None) -> Any:
        request: urllib.request.Request = fullurl
        url = request.full_url
        method = request.get_method()
        byte_range = request.get_header("Range")
        self.seen.append(Seen(url, method, byte_range, request.get_header("User-agent")))
        failure = self.failures.pop(0) if self.failures else None
        if isinstance(failure, int):
            headers = {"Retry-After": self.retry_after} if self.retry_after else {}
            raise urllib.error.HTTPError(url, failure, "failure", _message(headers), io.BytesIO())
        if isinstance(failure, Exception):
            raise failure
        assert url.startswith(DATA_URL)
        path = url.removeprefix(DATA_URL)
        if path not in self.files:
            raise urllib.error.HTTPError(url, 404, "Not Found", _message({}), io.BytesIO())
        content = self.files[path]
        if method == "HEAD":
            return FakeResponse(url, 200, {"Content-Length": str(len(content))}, b"")
        if byte_range and not self.ignore_range:
            match = re.fullmatch(r"bytes=(\d+)-(\d+)", byte_range)
            assert match, byte_range
            start, end = int(match.group(1)), min(int(match.group(2)), len(content) - 1)
            body = content[start : end + 1]
            headers = {
                "Content-Range": f"bytes {start}-{end}/{len(content)}",
                "Content-Length": str(len(body)),
            }
            status = 206
        else:
            body, status = content, 200
            headers = {"Content-Length": str(len(body))}
        if failure == "short":
            body = body[: len(body) // 2]
        return FakeResponse(url, status, headers, body)

    def ranges(self, path: str) -> list[str | None]:
        return [seen.range for seen in self.seen if seen.url == DATA_URL + path]


class FakeTime:
    """A clock that only moves when someone sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(
    server: FakeServer, time: FakeTime | None = None, **settings: Any
) -> CommonCrawlClient:
    time = time or FakeTime()
    return CommonCrawlClient(
        opener=server, sleep=time.sleep, clock=time.clock, user_agent="TTC/test", **settings
    )


# -- synthetic URL index -----------------------------------------------------------------------

INDEX_SCHEMA = pa.schema(
    [
        pa.field("url_surtkey", pa.string(), nullable=False),
        pa.field("url", pa.string(), nullable=False),
        pa.field("url_host_registered_domain", pa.string()),
        pa.field("fetch_status", pa.int16(), nullable=False),
        pa.field("content_digest", pa.string()),
        pa.field("content_mime_detected", pa.string()),
        pa.field("content_languages", pa.string()),
        pa.field("content_truncated", pa.string()),
        pa.field("warc_record_id", pa.binary(), nullable=False),
        pa.field("warc_filename", pa.string(), nullable=False),
        pa.field("warc_record_offset", pa.int32(), nullable=False),
        pa.field("warc_record_length", pa.int32(), nullable=False),
    ]
)


@dataclass(frozen=True)
class Row:
    domain: str
    page: str
    languages: str | None
    mime: str | None = "text/html"
    status: int = 200
    truncated: str | None = None

    @property
    def surtkey(self) -> str:
        return ",".join(reversed(self.domain.split("."))) + ")/" + self.page

    @property
    def url(self) -> str:
        return f"https://{self.domain}/{self.page}"

    @property
    def universe(self) -> bool:
        first = (self.languages or "").split(",")[0]
        return (
            self.status == 200
            and self.mime in ("text/html", "application/xhtml+xml")
            and (first == "tur")
        )


def index_table(
    rows: list[Row],
    warc: str = "crawl-data/x/segments/1/warc/a.warc.gz",
    locations: list[tuple[int, int]] | None = None,
) -> pa.Table:
    """An index file's rows; ``locations`` gives each row's ``(offset, length)`` (default: made
    up)."""
    places = locations or [(1000 * index, 500 + index) for index in range(len(rows))]
    return pa.Table.from_pylist(
        [
            {
                "url_surtkey": row.surtkey,
                "url": row.url,
                "url_host_registered_domain": row.domain,
                "fetch_status": row.status,
                # A large, incompressible column the scan must not read.
                "content_digest": random.Random(index).randbytes(20_000).hex(),
                "content_mime_detected": row.mime,
                "content_languages": row.languages,
                "content_truncated": row.truncated,
                "warc_record_id": bytes(16),
                "warc_filename": warc,
                "warc_record_offset": places[index][0],
                "warc_record_length": places[index][1],
            }
            for index, row in enumerate(rows)
        ],
        schema=INDEX_SCHEMA,
    )


def parquet_bytes(table: pa.Table, row_group_size: int = 4) -> bytes:
    sink = io.BytesIO()
    pq.write_table(table, sink, row_group_size=row_group_size, compression="zstd")
    return sink.getvalue()


def index_path(part: int, subset: str = "warc", crawl: str = CRAWL) -> str:
    return (
        f"cc-index/table/cc-main/warc/crawl={crawl}/subset={subset}/"
        f"part-{part:05d}-0a1b2c3d-0000-4000-8000-000000000000.c000.zstd.parquet"
    )


def index_server(
    parts: list[list[Row]],
    crawl: str = CRAWL,
    warc: str = "crawl-data/x/segments/1/warc/a.warc.gz",
    locations: list[list[tuple[int, int]]] | None = None,
) -> FakeServer:
    """A server with ``cc-index-table.paths.gz`` and one index file per entry of ``parts``,
    plus one ``crawldiagnostics`` file that the scan must leave alone."""
    files: dict[str, bytes] = {}
    paths = []
    for number, rows in enumerate(parts):
        path = index_path(number, crawl=crawl)
        places = locations[number] if locations else None
        files[path] = parquet_bytes(index_table(rows, warc, places))
        paths.append(path)
    other = index_path(0, subset="crawldiagnostics", crawl=crawl)
    files[other] = parquet_bytes(index_table([Row("a.example", "x", "tur")]))
    listing = "\n".join([other, *reversed(paths)]) + "\n"
    files[f"crawl-data/{crawl}/cc-index-table.paths.gz"] = gzip.compress(listing.encode())
    return FakeServer(files)
