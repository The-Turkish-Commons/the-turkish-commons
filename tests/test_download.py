"""Downloads against a local HTTP server: resuming, checksums, robots.txt, retries, spacing."""

from __future__ import annotations

import hashlib
import threading
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from the_turkish_commons.download import (
    CONTACT_ENV,
    PROJECT_URL,
    Checksum,
    ChecksumMismatchError,
    Downloader,
    DownloadError,
    RobotsDisallowedError,
    default_user_agent,
    parse_checksum_file,
)

PAYLOAD = bytes(range(256)) * 400
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()
FILE = "/data/file.bin"


@dataclass
class ServerState:
    files: dict[str, bytes] = field(default_factory=lambda: {FILE: PAYLOAD})
    robots: str | None = None
    """robots.txt body; None answers 404."""
    robots_status: int = 200
    ignore_range: bool = False
    fail_next: int = 0
    """Answer the next N file requests with 503."""
    truncate_next: int = 0
    """Send only half of the body on the next N file requests."""
    requests: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    def file_requests(self) -> list[dict[str, str]]:
        return [headers for path, headers in self.requests if path != "/robots.txt"]


def make_handler(state: ServerState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def send_body(
            self, status: int, body: bytes, headers: dict[str, str] | None = None
        ) -> None:
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            state.requests.append((self.path, dict(self.headers.items())))
            if self.path == "/robots.txt":
                if state.robots is None:
                    self.send_body(404, b"")
                else:
                    self.send_body(state.robots_status, state.robots.encode())
                return
            data = state.files.get(self.path)
            if data is None:
                self.send_body(404, b"")
                return
            if state.fail_next:
                state.fail_next -= 1
                self.send_body(503, b"")
                return
            start, status, headers = 0, 200, {}
            requested = self.headers.get("Range")
            if requested and not state.ignore_range:
                start = int(requested.removeprefix("bytes=").split("-")[0])
                if start >= len(data):
                    self.send_body(416, b"", {"Content-Range": f"bytes */{len(data)}"})
                    return
                status = 206
                headers["Content-Range"] = f"bytes {start}-{len(data) - 1}/{len(data)}"
            body = data[start:]
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if state.truncate_next:
                state.truncate_next -= 1
                self.wfile.write(body[: len(body) // 2])
                return
            self.wfile.write(body)

    return Handler


@pytest.fixture
def server() -> Iterator[tuple[str, ServerState]]:
    state = ServerState()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", state
    finally:
        httpd.shutdown()
        httpd.server_close()


def make_downloader(**kwargs: Any) -> tuple[Downloader, list[float]]:
    """A downloader that never uses a proxy and records its sleeps instead of sleeping."""
    sleeps: list[float] = []
    settings: dict[str, Any] = {"min_interval": 0.0, "backoff": 1.0, **kwargs}
    downloader = Downloader(
        user_agent="TTC/test (+https://example.org/ttc)",
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({})),
        sleep=sleeps.append,
        **settings,
    )
    return downloader, sleeps


def test_download_is_verified_and_renamed(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, state = server
    dest = tmp_path / "raw" / "file.bin"
    downloader, _ = make_downloader()
    result = downloader.fetch(base + FILE, dest, checksum=Checksum("sha256", SHA256))
    assert dest.read_bytes() == PAYLOAD
    assert (result.size, result.sha256, result.downloaded_bytes, result.resumed) == (
        len(PAYLOAD),
        SHA256,
        len(PAYLOAD),
        False,
    )
    assert not dest.with_name("file.bin.part").exists()
    assert state.file_requests()[0]["User-Agent"] == "TTC/test (+https://example.org/ttc)"


def test_resume_uses_a_range_request(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, state = server
    dest = tmp_path / "file.bin"
    dest.with_name("file.bin.part").write_bytes(PAYLOAD[:1000])
    downloader, _ = make_downloader()
    result = downloader.fetch(base + FILE, dest, checksum=Checksum("sha256", SHA256))
    assert dest.read_bytes() == PAYLOAD
    assert result.resumed
    assert result.downloaded_bytes == len(PAYLOAD) - 1000
    assert state.file_requests()[0]["Range"] == "bytes=1000-"


def test_server_ignoring_the_range_restarts(
    server: tuple[str, ServerState], tmp_path: Path
) -> None:
    base, state = server
    state.ignore_range = True
    dest = tmp_path / "file.bin"
    dest.with_name("file.bin.part").write_bytes(b"x" * 1000)
    downloader, _ = make_downloader()
    downloader.fetch(base + FILE, dest, checksum=Checksum("sha256", SHA256))
    assert dest.read_bytes() == PAYLOAD


def test_already_complete_part_is_kept(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, _ = server
    dest = tmp_path / "file.bin"
    dest.with_name("file.bin.part").write_bytes(PAYLOAD)
    downloader, _ = make_downloader()
    result = downloader.fetch(base + FILE, dest, checksum=Checksum("sha256", SHA256))
    assert dest.read_bytes() == PAYLOAD
    assert result.downloaded_bytes == 0


def test_checksum_mismatch_keeps_nothing(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, _ = server
    dest = tmp_path / "file.bin"
    downloader, _ = make_downloader()
    with pytest.raises(ChecksumMismatchError):
        downloader.fetch(base + FILE, dest, checksum=Checksum("sha256", "0" * 64))
    assert not dest.exists()
    assert not dest.with_name("file.bin.part").exists()


def test_existing_file_is_checked_not_downloaded(
    server: tuple[str, ServerState], tmp_path: Path
) -> None:
    base, state = server
    dest = tmp_path / "file.bin"
    dest.write_bytes(PAYLOAD)
    downloader, _ = make_downloader()
    md5 = hashlib.md5(PAYLOAD).hexdigest()
    assert downloader.fetch(base + FILE, dest, checksum=Checksum("md5", md5)).downloaded_bytes == 0
    assert state.requests == []
    with pytest.raises(ChecksumMismatchError):
        downloader.fetch(base + FILE, dest, checksum=Checksum("sha256", "1" * 64))
    assert dest.read_bytes() == PAYLOAD


@pytest.mark.parametrize(
    "robots",
    ["User-agent: TTC\nDisallow: /data/\n", "User-agent: *\nDisallow: /\n"],
)
def test_robots_txt_is_honoured(
    server: tuple[str, ServerState], tmp_path: Path, robots: str
) -> None:
    base, state = server
    state.robots = robots
    downloader, _ = make_downloader()
    with pytest.raises(RobotsDisallowedError):
        downloader.fetch(base + FILE, tmp_path / "file.bin")
    assert state.file_requests() == []
    ignoring, _ = make_downloader(respect_robots=False)
    ignoring.fetch(base + FILE, tmp_path / "file.bin")
    assert (tmp_path / "file.bin").read_bytes() == PAYLOAD


def test_robots_txt_rules_for_other_agents_do_not_apply(
    server: tuple[str, ServerState], tmp_path: Path
) -> None:
    base, state = server
    state.robots = "User-agent: Googlebot\nDisallow: /\n"
    downloader, _ = make_downloader()
    downloader.fetch(base + FILE, tmp_path / "file.bin")
    assert (tmp_path / "file.bin").read_bytes() == PAYLOAD


def test_unreachable_robots_txt_disallows(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, state = server
    state.robots, state.robots_status = "", 503
    downloader, _ = make_downloader()
    with pytest.raises(RobotsDisallowedError):
        downloader.fetch(base + FILE, tmp_path / "file.bin")


def test_transient_errors_are_retried_with_backoff(
    server: tuple[str, ServerState], tmp_path: Path
) -> None:
    base, state = server
    state.fail_next = 2
    downloader, sleeps = make_downloader(retries=3, backoff=1.5)
    downloader.fetch(base + FILE, tmp_path / "file.bin")
    assert sleeps == [1.5, 3.0]
    state.fail_next = 5
    failing, _ = make_downloader(retries=2)
    with pytest.raises(DownloadError, match="giving up after 3 attempts"):
        failing.fetch(base + FILE, tmp_path / "other.bin")


def test_client_errors_are_not_retried(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, state = server
    downloader, sleeps = make_downloader(retries=3)
    with pytest.raises(DownloadError, match="HTTP 404"):
        downloader.fetch(base + "/missing.bin", tmp_path / "missing.bin")
    assert sleeps == []
    assert len(state.file_requests()) == 1


def test_short_read_resumes(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, state = server
    state.truncate_next = 1
    downloader, _ = make_downloader(retries=2)
    downloader.fetch(base + FILE, tmp_path / "file.bin", checksum=Checksum("sha256", SHA256))
    assert (tmp_path / "file.bin").read_bytes() == PAYLOAD
    second = state.file_requests()[1]
    assert second["Range"] == f"bytes={len(PAYLOAD) // 2}-"


def test_requests_to_a_host_are_spaced(server: tuple[str, ServerState], tmp_path: Path) -> None:
    base, state = server
    state.files["/data/second.bin"] = b"second"
    now = [100.0]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    sleeps: list[float] = []
    downloader = Downloader(
        user_agent="TTC/test",
        min_interval=5.0,
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({})),
        sleep=sleep,
        clock=lambda: now[0],
    )
    downloader.fetch(base + FILE, tmp_path / "file.bin")
    now[0] += 2.0
    downloader.fetch(base + "/data/second.bin", tmp_path / "second.bin")
    # robots.txt -> file (5 s apart), then the second file 2 s later (3 s more).
    assert sleeps == [5.0, 3.0]


def test_only_http_urls(tmp_path: Path) -> None:
    downloader, _ = make_downloader()
    with pytest.raises(ValueError, match="http"):
        downloader.fetch("file:///etc/hostname", tmp_path / "x")


def test_user_agent_contact_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CONTACT_ENV, raising=False)
    assert default_user_agent("1.2") == f"TTC/1.2 (+{PROJECT_URL})"
    monkeypatch.setenv(CONTACT_ENV, "ops@example.org")
    assert default_user_agent("1.2") == f"TTC/1.2 (+{PROJECT_URL}; ops@example.org)"


def test_checksums() -> None:
    sums = parse_checksum_file(f"# comment\n{SHA256}  a.bin\n{SHA256.upper()} *b.bin\n\n")
    assert sums == {"a.bin": Checksum("sha256", SHA256), "b.bin": Checksum("sha256", SHA256)}
    with pytest.raises(ValueError, match="line 1"):
        parse_checksum_file(SHA256)
    with pytest.raises(ValueError, match="hex digest"):
        Checksum("sha256", "abc")
    with pytest.raises(ValueError, match="unsupported"):
        Checksum("crc32", "00000000")
