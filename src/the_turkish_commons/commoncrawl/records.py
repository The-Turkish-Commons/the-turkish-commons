"""Fetch single WARC records from Common Crawl with range requests and check them.

A record is located by the WARC file it is in, the byte offset of its gzip member and the
member's length, as the URL index gives them. ``fetch_record`` asks for exactly those bytes,
reads the record (``core.warc``) and reports, without raising, whether its digests check out:
a record whose digests do not match is rejected by its reader as ``digest_mismatch``, not
retried.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from the_turkish_commons.commoncrawl.client import CommonCrawlClient, check_path
from the_turkish_commons.core.warc import (
    HttpResponse,
    WarcRecord,
    digest_problems,
    parse_http_response,
    read_gzip_record,
)


@dataclass(frozen=True, slots=True)
class WarcLocation:
    """Where a record is: ``filename`` relative to the archive's root, ``offset`` and ``length``
    of its gzip member."""

    filename: str
    offset: int
    length: int

    def __post_init__(self) -> None:
        check_path(self.filename)
        if self.offset < 0 or self.length <= 0:
            raise ValueError(f"bad record location: offset={self.offset}, length={self.length}")


@dataclass(frozen=True, slots=True)
class FetchedRecord:
    location: WarcLocation
    record: WarcRecord
    problems: tuple[str, ...]
    """Digest problems (``core.warc.digest_problems``); empty when every digest matched."""

    @property
    def ok(self) -> bool:
        return not self.problems

    def http(self) -> HttpResponse:
        """The HTTP response the record holds (``response`` records only)."""
        if not self.record.is_http_response:
            raise ValueError(f"{self.record.record_type} record holds no HTTP response")
        return parse_http_response(self.record.block)

    def warc_record_field(self) -> dict[str, Any]:
        """The value of the schema's ``warc_record`` field for a document made from it."""
        return {
            "filename": self.location.filename,
            "offset": self.location.offset,
            "length": self.location.length,
            "record_id": self.record.record_id,
        }


def fetch_record(client: CommonCrawlClient, location: WarcLocation) -> FetchedRecord:
    """Fetch and read one record; raises ``core.warc.WarcFormatError`` if it is malformed."""
    data = client.get_range(location.filename, location.offset, location.length)
    record = read_gzip_record(data)
    return FetchedRecord(location, record, tuple(digest_problems(record)))


def describe(fetched: FetchedRecord) -> dict[str, Any]:
    """The record's headers and checks, without its content: what ``ttc cc-record`` prints."""
    record = fetched.record
    summary: dict[str, Any] = {
        "location": fetched.warc_record_field(),
        "warc_version": record.version,
        "warc_headers": [list(field) for field in record.headers],
        "digest_problems": list(fetched.problems),
    }
    if record.is_http_response:
        response = fetched.http()
        summary["http_status"] = response.status
        summary["http_headers"] = [list(field) for field in response.headers]
        summary["payload_bytes"] = len(response.payload)
        summary["payload_sha256"] = hashlib.sha256(response.payload).hexdigest()
    return summary
