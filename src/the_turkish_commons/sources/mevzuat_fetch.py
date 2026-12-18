"""Collect group A legislation from mevzuat.gov.tr (``docs/mevzuat.md``).

Three steps, each resumable or repeatable, write the inputs of a ``mevzuat`` run:

1. ``fetch_list``: the documents of each type, from the listing endpoint that
   the site's own search page uses (``/Anasayfa/MevzuatDatatable``). Like the
   browser, it first opens the home page for the session cookie and the form's
   anti-forgery token, then posts one request per page of results, at least
   ``LIST_INTERVAL`` seconds apart. The project owner approved this use on
   2026-12-15: the site has no sitemap and robots.txt does not restrict it.
2. ``fetch_pages``: the consolidated text of each listed document, as the HTML
   that the document page shows in its frame. Existing files are kept, so an
   interrupted run continues where it stopped.
3. ``pack``: the list and the pages in one ``.jsonl.gz`` file, the run input.

Group B (the Constitution, decrees, presidential decisions, ...) is not listed;
the Constitution, which the site lists among the laws, is left out by number.
"""

from __future__ import annotations

import gzip
import http.cookiejar
import json
import logging
import re
import time
import urllib.error
import urllib.request
import urllib.robotparser
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from pypdf import PdfReader

from the_turkish_commons.core.mevzuat import DOC_TYPES
from the_turkish_commons.download import (
    ROBOTS_AGENT,
    Downloader,
    DownloadError,
    default_user_agent,
    file_digest,
)

logger = logging.getLogger(__name__)

BASE = "https://www.mevzuat.gov.tr"
LIST_PATH = "/Anasayfa/MevzuatDatatable"
FRAME_PATH = "/anasayfa/MevzuatFihristDetayIframe"
LIST_INTERVAL = 2.0
"""Seconds between listing requests."""
PAGE_SIZE = 100
LIST_ATTEMPTS = 3
CONSTITUTION = ("1", "2709")
"""(type, number) of the Constitution, listed among the laws but in group B."""


@dataclass(frozen=True, slots=True)
class ListQuery:
    name: str
    doc_type: str
    mevzuat_tur: str
    yonetmelik_tur: str


LIST_QUERIES = (
    ListQuery("kanunlar", "kanun", "Kanun", "OsmanliKanunu"),
    ListQuery("tuzukler", "tüzük", "Tuzuk", "OsmanliKanunu"),
    ListQuery("yonetmelikler", "yönetmelik", "TumYonetmelik", "TumYonetmelik"),
    ListQuery("tebligler", "tebliğ", "Teblig", "OsmanliKanunu"),
    ListQuery(
        "cumhurbaskanligi_genelgeleri", "genelge", "CumhurbaskanligiGenelgeleri", "OsmanliKanunu"
    ),
)
"""Group A of the license policy, as the search forms of the site name the types."""

_TOKEN = re.compile(r'name="antiforgerytoken"[^>]*value="([^"]+)"')


GENELGE = "22"
"""Presidential circulars: numbered per year, published as PDF only."""


def document_key(row: dict[str, Any]) -> str:
    """``<type>.<tertip>.<number>``, as the site names its text files.

    Presidential circulars are numbered per year, so their key also has the
    Official Gazette date: ``22.5.<yyyymmdd>-<number>``.
    """
    number = row["mevzuat_no"]
    if row["mevzuat_tur"] == GENELGE and row.get("rg_ymd"):
        number = f"{row['rg_ymd']}-{number}"
    return f"{row['mevzuat_tur']}.{row['mevzuat_tertip']}.{number}"


def _ymd(item: dict[str, Any]) -> str | None:
    parts = (
        item.get("resmiGazeteTarihiYil"),
        item.get("resmiGazeteTarihiAy"),
        item.get("resmiGazeteTarihiGun"),
    )
    if not all(str(part or "").isdigit() for part in parts):
        return None
    year, month, day = (int(str(part)) for part in parts)
    return f"{year:04d}{month:02d}{day:02d}"


def frame_url(row: dict[str, Any], base: str = BASE) -> str:
    query = {
        "MevzuatTur": row["mevzuat_tur"],
        "MevzuatNo": row["mevzuat_no"],
        "MevzuatTertip": row["mevzuat_tertip"],
    }
    return base + FRAME_PATH + "?" + urlencode(query)


def record_path(path: Path) -> Path:
    return path.with_name(path.name + ".json")


class _Session:
    def __init__(self, base: str, opener: urllib.request.OpenerDirector | None) -> None:
        self.base = base
        if opener is None:
            opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
            )
        self.opener = opener
        self.user_agent = default_user_agent()
        self.token = ""

    def open_home(self) -> None:
        request = urllib.request.Request(self.base + "/", headers={"User-Agent": self.user_agent})
        with self.opener.open(request, timeout=60) as response:
            html = response.read().decode("utf-8", errors="replace")
        match = _TOKEN.search(html)
        if match is None:
            raise ValueError("no anti-forgery token on the home page")
        self.token = match.group(1)

    def list_page(self, query: ListQuery, start: int) -> dict[str, Any]:
        parameters = {
            "MevzuatTur": query.mevzuat_tur,
            "YonetmelikMevzuatTur": query.yonetmelik_tur,
            "AranacakIfade": "",
            "TamCumle": "false",
            "AranacakYer": "Baslik",
            "MevzuatNo": "",
            "BaslangicTarihi": "",
            "BitisTarihi": "",
            "antiforgerytoken": self.token,
        }
        body = {
            "draw": 1,
            "columns": [],
            "order": [],
            "start": start,
            "length": PAGE_SIZE,
            "search": {"value": "", "regex": False},
            "parameters": parameters,
        }
        request = urllib.request.Request(
            self.base + LIST_PATH,
            data=json.dumps(body).encode(),
            headers={
                "User-Agent": self.user_agent,
                "Content-Type": "application/json; charset=utf-8",
                "X-Requested-With": "XMLHttpRequest",
            },
            method="POST",
        )
        with self.opener.open(request, timeout=60) as response:
            data = json.loads(response.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("unexpected listing answer")
        return data


def _robots_allow(base: str, path: str, session: _Session) -> bool:
    parser = urllib.robotparser.RobotFileParser()
    request = urllib.request.Request(
        base + "/robots.txt", headers={"User-Agent": session.user_agent}
    )
    try:
        with session.opener.open(request, timeout=60) as response:
            parser.parse(response.read().decode("utf-8", errors="replace").splitlines())
    except urllib.error.HTTPError as error:
        return 400 <= error.code < 500  # no robots.txt: allowed (RFC 9309)
    return parser.can_fetch(ROBOTS_AGENT, base + path)


def fetch_list(
    dest: Path,
    *,
    base: str = BASE,
    opener: urllib.request.OpenerDirector | None = None,
    sleep: Callable[[float], None] = time.sleep,
    queries: Iterable[ListQuery] = LIST_QUERIES,
) -> dict[str, Any]:
    """Save the group A documents listed by the site (JSON Lines) with a record."""
    for path in (dest, record_path(dest)):
        if path.exists():
            raise FileExistsError(f"{path} already exists; lists are never overwritten")
    session = _Session(base, opener)
    if not _robots_allow(base, LIST_PATH, session):
        raise ValueError(f"robots.txt disallows {LIST_PATH}")
    session.open_home()
    listed_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows: dict[str, dict[str, Any]] = {}
    totals: dict[str, int] = {}
    for query in queries:
        start, total = 0, None
        while total is None or start < total:
            page = _list_page_with_retries(session, query, start, sleep)
            total = int(page.get("recordsTotal") or 0)
            items = page.get("data") or []
            if not items and start < total:
                raise ValueError(f"{query.name}: empty page at {start} of {total}")
            for item in items:
                row = {
                    "list": query.name,
                    "doc_type": query.doc_type,
                    "mevzuat_no": str(item["mevzuatNo"]),
                    "mevzuat_tur": str(item["mevzuatTur"]),
                    "mevzuat_tertip": str(item["mevzuatTertip"]),
                    "title": str(item.get("mevAdi") or "").strip(),
                    "rg_date": item.get("resmiGazeteTarihi"),
                    "rg_number": item.get("resmiGazeteSayisi"),
                    "accepted": item.get("kabulTarih"),
                    "rg_ymd": _ymd(item),
                    "plain_text_blank": bool(item.get("isPlainTextBlank")),
                    "file_url": item.get("url"),
                }
                rows[document_key(row)] = row
            start += len(items)
        totals[query.name] = total or 0
        logger.info("mevzuat list", extra={"list": query.name, "total": total})
    listed = {name: sum(1 for row in rows.values() if row["list"] == name) for name in totals}
    for name, total in totals.items():
        if listed[name] != total:
            raise ValueError(f"{name}: the site reported {total} documents, {listed[name]} listed")
    constitution = "{}.5.{}".format(*CONSTITUTION)
    rows.pop(constitution, None)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8") as handle:
        for key in sorted(rows):
            handle.write(json.dumps(rows[key], ensure_ascii=False) + "\n")
    record = {
        "base": base,
        "listed_at": listed_at,
        "queries": [query.name for query in queries],
        "totals": totals,
        "documents": len(rows),
        "sha256": file_digest(dest, "sha256"),
    }
    record_path(dest).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def _list_page_with_retries(
    session: _Session, query: ListQuery, start: int, sleep: Callable[[float], None]
) -> dict[str, Any]:
    """One listing page; on a failure, wait longer, open the home page again and retry."""
    for attempt in range(1, LIST_ATTEMPTS + 1):
        sleep(LIST_INTERVAL * attempt)
        try:
            if attempt > 1:
                session.open_home()  # the session or its token may have expired
                sleep(LIST_INTERVAL)
            return session.list_page(query, start)
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            logger.warning(
                "mevzuat list page failed",
                extra={"list": query.name, "start": start, "attempt": attempt, "error": str(error)},
            )
            if attempt == LIST_ATTEMPTS:
                raise ValueError(f"{query.name}: listing failed at {start}: {error}") from error
    raise AssertionError("unreachable")  # pragma: no cover


def read_list(path: Path) -> list[dict[str, Any]]:
    """A saved list, after checking it against its record."""
    record = json.loads(record_path(path).read_text(encoding="utf-8"))
    if record.get("sha256") != file_digest(path, "sha256"):
        raise ValueError(f"{path.name} does not match the SHA-256 in its record")
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _pdf_only(row: dict[str, Any]) -> bool:
    return bool(row.get("plain_text_blank")) and str(row.get("file_url") or "").lower().endswith(
        ".pdf"
    )


def page_path(row: dict[str, Any], out_dir: Path) -> Path:
    """Where a document's page is saved: its frame HTML, or the PDF if it has no text page."""
    return out_dir / f"{document_key(row)}{'.pdf' if _pdf_only(row) else '.html'}"


def page_source(row: dict[str, Any], out_dir: Path, base: str = BASE) -> tuple[str, Path]:
    """The address of a document's page and where it is saved.

    Documents with a text page are saved as the HTML of their frame; those the
    site has as PDF only (``plain_text_blank``, e.g. presidential circulars) as
    the PDF named in the list, which must be on the same site.
    """
    dest = page_path(row, out_dir)
    if dest.suffix == ".pdf":
        file_url = str(row["file_url"])
        if not file_url.startswith(base + "/"):
            raise ValueError(f"{document_key(row)}: unexpected file address {file_url!r}")
        return file_url, dest
    return frame_url(row, base), dest


def pdf_text(path: Path) -> str:
    """The text layer of a PDF, page by page (no OCR)."""
    reader = PdfReader(path)
    return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()


def fetch_pages(
    list_path: Path,
    out_dir: Path,
    *,
    downloader: Downloader | None = None,
    limit: int | None = None,
    base: str = BASE,
) -> dict[str, int]:
    """Download the text frame of each listed document into ``out_dir`` (resumable)."""
    downloader = downloader or Downloader(min_interval=1.0)
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {"documents": 0, "fetched": 0, "present": 0, "failed": 0, "out_of_scope": 0}
    for row in read_list(list_path):
        counts["documents"] += 1
        if row["mevzuat_tur"] not in DOC_TYPES:
            counts["out_of_scope"] += 1
            continue
        url, dest = page_source(row, out_dir, base)
        if dest.exists():
            counts["present"] += 1
            continue
        if limit is not None and counts["fetched"] + counts["failed"] >= limit:
            continue
        try:
            downloader.fetch(url, dest)
            counts["fetched"] += 1
        except DownloadError as error:
            counts["failed"] += 1
            logger.warning(
                "mevzuat page failed", extra={"key": document_key(row), "error": str(error)}
            )
    return counts


def pack(list_path: Path, pages_dir: Path, dest: Path) -> dict[str, Any]:
    """Write the list and the downloaded pages as one ``.jsonl.gz`` file, with a record.

    Out-of-scope rows (types outside group A) are kept without content, so that
    the run records them as rejections.
    """
    for path in (dest, record_path(dest)):
        if path.exists():
            raise FileExistsError(f"{path} already exists")
    listed_at = json.loads(record_path(list_path).read_text(encoding="utf-8")).get("listed_at")
    rows = read_list(list_path)
    in_scope = [row for row in rows if row["mevzuat_tur"] in DOC_TYPES]
    missing = [
        page.name for page in (page_path(row, pages_dir) for row in in_scope) if not page.exists()
    ]
    if missing:
        raise ValueError(f"{len(missing)} pages are not downloaded yet, e.g. {missing[:3]}")
    with gzip.open(dest, "wt", encoding="utf-8") as handle:
        for row in rows:
            line: dict[str, Any] = {**row, "key": document_key(row), "listed_at": listed_at}
            if row["mevzuat_tur"] in DOC_TYPES:
                page = page_path(row, pages_dir)
                line["fetch_date"] = (
                    datetime.fromtimestamp(page.stat().st_mtime, UTC).date().isoformat()
                )
                line["page_sha256"] = file_digest(page, "sha256")
                if page.suffix == ".pdf":
                    line["pdf_text"] = pdf_text(page)
                else:
                    line["html"] = page.read_text(encoding="utf-8", errors="replace")
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    record: dict[str, Any] = {
        "list": list_path.name,
        "list_sha256": file_digest(list_path, "sha256"),
        "documents": len(rows),
        "out_of_scope": len(rows) - len(in_scope),
        "sha256": file_digest(dest, "sha256"),
    }
    record_path(dest).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record
