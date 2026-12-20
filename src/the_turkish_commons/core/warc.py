"""WARC records: read one record and check its digests.

Common Crawl writes every WARC record as a gzip member of its own, so a single record can be
fetched with an HTTP range request (the file, offset and length in its URL index; the
``warc_record`` field of the schema). ``read_gzip_record`` reads such a member,
``parse_http_response`` splits the HTTP response a ``response`` record holds, and
``digest_problems`` checks the ``WARC-Block-Digest`` and ``WARC-Payload-Digest`` the record
declares.

Common Crawl stores the payload after undoing transfer and content encodings, and rewrites the
response's ``Content-Length`` to match; the original values are kept as ``X-Crawler-*``
headers. The payload digest is computed over the payload as stored.
"""

from __future__ import annotations

import base64
import hashlib
import zlib
from collections.abc import Sequence
from dataclasses import dataclass

MAX_RECORD_BYTES = 32 << 20
"""Largest uncompressed record accepted. Common Crawl truncates payloads at 5 MiB, so a larger
record is not one of its records."""

_SEPARATOR = b"\r\n\r\n"


class WarcFormatError(ValueError):
    """The bytes are not one well-formed WARC record (or HTTP response)."""


def _header_value(headers: Sequence[tuple[str, str]], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers:
        if key.lower() == wanted:
            return value
    return None


@dataclass(frozen=True, slots=True)
class WarcRecord:
    """One WARC record: its version line, its named fields in order, and its content block."""

    version: str
    headers: tuple[tuple[str, str], ...]
    block: bytes

    def header(self, name: str) -> str | None:
        """The first value of the named field (case-insensitive), or None."""
        return _header_value(self.headers, name)

    def header_values(self, name: str) -> list[str]:
        """Every value of a field that may repeat, such as ``WARC-Protocol``."""
        wanted = name.lower()
        return [value for key, value in self.headers if key.lower() == wanted]

    @property
    def record_id(self) -> str | None:
        return self.header("WARC-Record-ID")

    @property
    def record_type(self) -> str | None:
        return self.header("WARC-Type")

    @property
    def target_uri(self) -> str | None:
        return self.header("WARC-Target-URI")

    @property
    def date(self) -> str | None:
        return self.header("WARC-Date")

    @property
    def is_http_response(self) -> bool:
        content_type = (self.header("Content-Type") or "").replace(" ", "").lower()
        return self.record_type == "response" and content_type.startswith(
            "application/http;msgtype=response"
        )


@dataclass(frozen=True, slots=True)
class HttpResponse:
    """The HTTP response held by a ``response`` record."""

    status: int
    reason: str
    headers: tuple[tuple[str, str], ...]
    payload: bytes

    def header(self, name: str) -> str | None:
        """The first value of the named header (case-insensitive), or None."""
        return _header_value(self.headers, name)

    def header_values(self, name: str) -> list[str]:
        wanted = name.lower()
        return [value for key, value in self.headers if key.lower() == wanted]


def decompress_member(data: bytes, max_size: int = MAX_RECORD_BYTES) -> bytes:
    """Decompress exactly one gzip member.

    Raises ``WarcFormatError`` if the data is not gzip, is cut short, holds more than one member
    or more than ``max_size`` bytes once decompressed.
    """
    decompressor = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
    try:
        output = decompressor.decompress(data, max_size + 1)
    except zlib.error as error:
        raise WarcFormatError(f"not a gzip member: {error}") from error
    if len(output) > max_size or decompressor.unconsumed_tail:
        raise WarcFormatError(f"record is larger than {max_size} bytes")
    if not decompressor.eof:
        raise WarcFormatError("gzip member is cut short")
    if decompressor.unused_data:
        raise WarcFormatError("data after the gzip member: more than one record")
    return output


def _parse_fields(
    lines: list[bytes], encoding: str, *, strict: bool = True
) -> tuple[tuple[str, str], ...]:
    """Named fields; a line that is not ``name: value`` is an error when ``strict``, and is
    skipped otherwise (HTTP headers are written by any server and read leniently, as browsers
    do; WARC headers are written by the crawler and read strictly)."""
    fields: list[tuple[str, str]] = []
    for line in lines:
        if line[:1] in (b" ", b"\t") and fields:
            # A continuation line (obsolete line folding) belongs to the field above it.
            previous, text = fields[-1]
            fields[-1] = (previous, f"{text} {line.strip().decode(encoding)}")
            continue
        key, colon, value = line.partition(b":")
        if not colon or not key.strip():
            if not strict:
                continue
            raise WarcFormatError(f"malformed header line {line[:80]!r}")
        fields.append((key.strip().decode(encoding), value.strip().decode(encoding)))
    return tuple(fields)


def parse_record(raw: bytes) -> WarcRecord:
    """Parse one uncompressed WARC record: version line, fields, content block and the two line
    breaks that end it."""
    head_end = raw.find(_SEPARATOR)
    if head_end < 0:
        raise WarcFormatError("no end of the record's header")
    lines = raw[:head_end].split(b"\r\n")
    version = lines[0].decode("ascii", errors="replace")
    if not version.startswith("WARC/"):
        raise WarcFormatError(f"not a WARC record: {version[:40]!r}")
    try:
        headers = _parse_fields(lines[1:], "utf-8")
    except UnicodeDecodeError as error:
        raise WarcFormatError(f"header is not UTF-8: {error}") from error
    declared = _header_value(headers, "Content-Length")
    if declared is None or not declared.isdigit():
        raise WarcFormatError(f"bad or missing Content-Length: {declared!r}")
    start = head_end + len(_SEPARATOR)
    length = int(declared)
    block = raw[start : start + length]
    if len(block) != length:
        raise WarcFormatError(f"content block is cut short: {len(block)} of {length} bytes")
    if raw[start + length :] != _SEPARATOR:
        raise WarcFormatError("the record does not end with an empty line after its block")
    return WarcRecord(version, headers, block)


def read_gzip_record(data: bytes, max_size: int = MAX_RECORD_BYTES) -> WarcRecord:
    """Read a record stored as one gzip member (Common Crawl's layout)."""
    return parse_record(decompress_member(data, max_size))


def parse_http_response(block: bytes) -> HttpResponse:
    """Split the content block of a ``response`` record into status, headers and payload.

    Header values are decoded as ISO-8859-1, which maps every byte to a character. Header lines
    that are not ``name: value`` are skipped.
    """
    head_end = block.find(_SEPARATOR)
    if head_end < 0:
        raise WarcFormatError("no end of the HTTP header")
    lines = block[:head_end].split(b"\r\n")
    status_line = lines[0].decode("latin-1")
    protocol, _, rest = status_line.partition(" ")
    code, _, reason = rest.partition(" ")
    if not protocol.startswith("HTTP/") or not (len(code) == 3 and code.isdigit()):
        raise WarcFormatError(f"bad HTTP status line {status_line[:80]!r}")
    headers = _parse_fields(lines[1:], "latin-1", strict=False)
    payload = block[head_end + len(_SEPARATOR) :]
    return HttpResponse(int(code), reason.strip(), headers, payload)


def _digest_matches(declared: str, data: bytes) -> bool | None:
    """Whether ``data`` matches a WARC digest such as ``sha1:CEH2...``; None if the algorithm or
    encoding is not one this module knows."""
    algorithm, colon, value = declared.strip().partition(":")
    name = algorithm.lower().replace("-", "")
    if not colon or name not in ("sha1", "sha256"):
        return None
    digest = hashlib.new(name, data).digest()
    value = value.strip()
    if len(value) == len(digest) * 2 and all(c in "0123456789abcdefABCDEF" for c in value):
        return value.lower() == digest.hex()
    return value.upper().rstrip("=") == base64.b32encode(digest).decode("ascii").rstrip("=")


def digest_problems(record: WarcRecord) -> list[str]:
    """Labels of the digests that do not check out: ``block_digest``, ``payload_digest``, or
    ``unknown_digest`` for one this module cannot check. An empty list means every declared
    digest matched. A record that declares no digest has nothing to check."""
    problems: list[str] = []
    block_digest = record.header("WARC-Block-Digest")
    if block_digest is not None:
        matches = _digest_matches(block_digest, record.block)
        if matches is None:
            problems.append("unknown_digest")
        elif not matches:
            problems.append("block_digest")
    payload_digest = record.header("WARC-Payload-Digest")
    if payload_digest is not None and record.is_http_response:
        payload = parse_http_response(record.block).payload
        matches = _digest_matches(payload_digest, payload)
        if matches is None:
            problems.append("unknown_digest")
        elif not matches:
            problems.append("payload_digest")
    return sorted(set(problems))


def sha1_base32(data: bytes) -> str:
    """A WARC digest value for ``data``: ``sha1:`` and the SHA-1 in base 32."""
    return "sha1:" + base64.b32encode(hashlib.sha1(data).digest()).decode("ascii")
