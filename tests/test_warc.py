"""WARC record reading and digest checks (``core.warc``), on synthetic records."""

from __future__ import annotations

import gzip
import hashlib

import pytest

from the_turkish_commons.core.warc import (
    WarcFormatError,
    decompress_member,
    digest_problems,
    parse_http_response,
    parse_record,
    read_gzip_record,
    sha1_base32,
)

RECORD_ID = "<urn:uuid:01a23381-2a36-7607-8a3d-29ef69ad47c4>"
PAYLOAD = '<html lang="tr"><body><p>Örnek sayfa.</p></body></html>'.encode()


def http_block(payload: bytes = PAYLOAD, status_line: bytes = b"HTTP/1.1 200 ") -> bytes:
    head = [
        status_line,
        b"X-Crawler-Content-Encoding: gzip",
        b"Content-Type: text/html; charset=utf-8",
        b"Content-Length: " + str(len(payload)).encode(),
        b"Set-Cookie: a=1",
        b"Set-Cookie: b=2",
    ]
    return b"\r\n".join(head) + b"\r\n\r\n" + payload


def record_bytes(
    block: bytes | None = None,
    *,
    record_type: str = "response",
    content_type: str = "application/http; msgtype=response",
    payload_digest: str | None = "auto",
    block_digest: str | None = "auto",
    extra: list[str] | None = None,
    trailer: bytes = b"\r\n\r\n",
    length: int | None = None,
) -> bytes:
    block = http_block() if block is None else block
    fields = [
        "WARC/1.0",
        f"WARC-Type: {record_type}",
        "WARC-Date: 2099-01-01T00:00:00Z",
        f"WARC-Record-ID: {RECORD_ID}",
        f"Content-Length: {len(block) if length is None else length}",
        f"Content-Type: {content_type}",
        "WARC-Target-URI: https://example.org/sayfa",
        "WARC-Protocol: h2",
        "WARC-Protocol: tls/1.3",
    ]
    if payload_digest == "auto":
        payload_digest = sha1_base32(block.partition(b"\r\n\r\n")[2])
    if block_digest == "auto":
        block_digest = sha1_base32(block)
    if payload_digest is not None:
        fields.append(f"WARC-Payload-Digest: {payload_digest}")
    if block_digest is not None:
        fields.append(f"WARC-Block-Digest: {block_digest}")
    fields += extra or []
    return "\r\n".join(fields).encode() + b"\r\n\r\n" + block + trailer


def member(data: bytes) -> bytes:
    return gzip.compress(data, mtime=0)


class TestReading:
    def test_response_record(self) -> None:
        record = read_gzip_record(member(record_bytes()))
        assert record.version == "WARC/1.0"
        assert record.record_id == RECORD_ID
        assert record.record_type == "response"
        assert record.target_uri == "https://example.org/sayfa"
        assert record.date == "2099-01-01T00:00:00Z"
        assert record.header("content-length") == str(len(http_block()))
        assert record.header_values("WARC-Protocol") == ["h2", "tls/1.3"]
        assert record.is_http_response
        assert digest_problems(record) == []

    def test_http_response(self) -> None:
        response = parse_http_response(read_gzip_record(member(record_bytes())).block)
        assert (response.status, response.reason) == (200, "")
        assert response.payload == PAYLOAD
        assert response.header("content-type") == "text/html; charset=utf-8"
        assert response.header_values("Set-Cookie") == ["a=1", "b=2"]

    def test_reason_phrase_and_latin1_headers(self) -> None:
        block = b"HTTP/1.1 404 Not Found\r\nX-Name: caf\xe9\r\n\r\nbody"
        response = parse_http_response(block)
        assert (response.status, response.reason, response.header("x-name")) == (
            404,
            "Not Found",
            "café",
        )

    def test_malformed_http_header_lines_are_skipped(self) -> None:
        # Seen on a real page: a header line with no name.
        block = b"HTTP/1.1 200 OK\r\n: default-src 'self';\r\nno colon\r\nX-A: 1\r\n\r\nbody"
        response = parse_http_response(block)
        assert response.headers == (("X-A", "1"),) and response.payload == b"body"

    def test_folded_header_line(self) -> None:
        record = parse_record(record_bytes(extra=["X-Long: first", " second"]))
        assert record.header("X-Long") == "first second"

    def test_record_without_http(self) -> None:
        data = record_bytes(
            b"software: test\r\n",
            record_type="warcinfo",
            content_type="application/warc-fields",
            payload_digest=None,
        )
        record = parse_record(data)
        assert not record.is_http_response
        assert digest_problems(record) == []

    @pytest.mark.parametrize(
        ("data", "message"),
        [
            (b"not a record", "no end of the record's header"),
            (b"HTTP/1.1 200 OK\r\n\r\n", "not a WARC record"),
            (record_bytes(length=10**6), "cut short"),
            (record_bytes(trailer=b""), "does not end with an empty line"),
            (record_bytes(trailer=b"\r\n\r\nWARC/1.0"), "does not end with an empty line"),
            (record_bytes(extra=["no colon here"]), "malformed header line"),
            (
                record_bytes().replace(b"Content-Length: ", b"Content-Length: x", 1),
                "Content-Length",
            ),
        ],
    )
    def test_malformed_records(self, data: bytes, message: str) -> None:
        with pytest.raises(WarcFormatError, match=message):
            parse_record(data)

    def test_malformed_http(self) -> None:
        with pytest.raises(WarcFormatError, match="status line"):
            parse_http_response(b"HTTP/1.1 OK\r\n\r\n")
        with pytest.raises(WarcFormatError, match="end of the HTTP header"):
            parse_http_response(b"HTTP/1.1 200 OK\r\n")


class TestGzipMembers:
    def test_one_member(self) -> None:
        assert decompress_member(member(b"abc")) == b"abc"

    def test_two_members(self) -> None:
        with pytest.raises(WarcFormatError, match="more than one record"):
            decompress_member(member(b"abc") + member(b"def"))

    def test_cut_short(self) -> None:
        with pytest.raises(WarcFormatError, match="cut short"):
            decompress_member(member(b"abc" * 100)[:-10])

    def test_not_gzip(self) -> None:
        with pytest.raises(WarcFormatError, match="not a gzip member"):
            decompress_member(b"plain text")

    def test_size_limit(self) -> None:
        with pytest.raises(WarcFormatError, match="larger than 100 bytes"):
            decompress_member(member(b"x" * 101), max_size=100)
        assert len(decompress_member(member(b"x" * 100), max_size=100)) == 100


class TestDigests:
    def test_changed_payload(self) -> None:
        good = record_bytes()
        bad = good.replace("Örnek".encode(), b"Ornek ")  # same length: "Ö" is two bytes
        assert len(bad) == len(good)
        assert digest_problems(parse_record(bad)) == ["block_digest", "payload_digest"]

    def test_wrong_declared_digest(self) -> None:
        data = record_bytes(payload_digest=sha1_base32(b"something else"))
        assert digest_problems(parse_record(data)) == ["payload_digest"]

    def test_hex_and_sha256_digests(self) -> None:
        payload = http_block().partition(b"\r\n\r\n")[2]
        hex_digest = "sha256:" + hashlib.sha256(payload).hexdigest()
        data = record_bytes(payload_digest=hex_digest, block_digest=None)
        assert digest_problems(parse_record(data)) == []

    def test_unknown_algorithm(self) -> None:
        data = record_bytes(payload_digest="md5:0123", block_digest=None)
        assert digest_problems(parse_record(data)) == ["unknown_digest"]

    def test_lowercase_base32(self) -> None:
        data = record_bytes(block_digest=sha1_base32(http_block()).lower().replace("sha1", "SHA1"))
        assert digest_problems(parse_record(data)) == []
