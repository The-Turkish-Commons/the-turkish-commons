"""Open-access Turkish publications on Zenodo, read from their PDF files (``docs/zenodo.md``).

``ttc zenodo-capture RECORDS ROBOTS OUTPUT_DIR --fetch-date DATE`` reads a list of Zenodo record
IDs (one per line; a tab and a file name may follow to name the PDF of a record that has
several) and, for each record, fetches its metadata as JSON (``/records/ID/export/json``) and,
when the record passes its gates (``core.zenodo.record_rejection``), its PDF
(``/records/ID/files/KEY?download=1``). Requests go one at a time, at least the robots.txt
``Crawl-delay`` apart (10 s on zenodo.org), only to paths that the pinned robots.txt allows for TTC
and for every AI-training crawler; Zenodo's robots.txt closes ``/api`` to crawlers, so the REST
API is not used. A 401, 403 or 429 answer, or a bot-check page, stops the capture
(``ZenodoBlocked``); nothing is retried around it.

The capture directory holds ``records.jsonl`` (every listed record with its decision) and
``articles.jsonl.gz``, one gzip member per record::

    {"source_doc_id": "22996341", "url": "https://zenodo.org/records/22996341",
     "fetch_date": "2026-12-28", "record_status": 200, "record_base64": "…",
     "file_key": "….pdf", "pdf_url": "https://zenodo.org/records/…?download=1",
     "pdf_status": 200, "pdf_base64": "…"}

The PDF fields are null when the record failed a gate. ``--resume`` continues an interrupted
capture. ``ZenodoReader`` re-applies every gate and reads the PDF with ``core.pdf``, under the
license of the record itself: each document carries its record's license, the record page as
``license_evidence`` and the SHA-256 of the captured record as ``license_snapshot_sha256``.

Each reviewed record list is a source of its own (``SOURCE_IDS``, chosen with the ``source_id``
option), because an additive release adds only sources its parent does not have
(``incremental.py``): ``zenodo_tr`` holds the v0.2.4 list, ``zenodo_tr_2`` the v0.2.5 list and
``zenodo_tr_3`` the v0.2.6 list.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import json
import re
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import orjson
from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.optout import (
    RobotsTxt,
    blocked_ai_crawlers,
    content_signal_opt_outs,
    is_allowed,
    parse_robots,
)
from the_turkish_commons.core.pdf import (
    GARBLED_MAX,
    PdfRejected,
    ai_generation_statement,
    article_text,
    clean_text,
    full_text,
    garbled_ratio,
    pdf_license_conflicts,
    read_pdf,
    strip_apparatus,
)
from the_turkish_commons.core.zenodo import (
    HOST,
    attribution,
    export_url,
    file_url,
    license_name,
    parse_record,
    pdf_key,
    record_rejection,
    record_url,
)
from the_turkish_commons.download import default_user_agent, file_digest
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.journal import MIN_BODY_CHARS
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec

SOURCE_ID = "zenodo_tr"
"""The source of the first record list (v0.2.4), and the default."""
SOURCE_IDS: Mapping[str, str] = {
    "zenodo_tr": "the v0.2.4 list: the Zenodo publications of the ttc-1000 source list",
    "zenodo_tr_2": "the v0.2.5 list: the TTC-ready Zenodo publications of the ttc-policy list",
    "zenodo_tr_3": "the v0.2.6 list: the TTC-ready Zenodo publications of the ttc-v026 list",
}
"""The Zenodo sources, one per reviewed record list (``docs/zenodo.md``)."""
STRICTER_SOURCES: frozenset[str] = frozenset({"zenodo_tr_2", "zenodo_tr_3"})
"""Sources that apply the content policy's conflicting-signals rule to their documents: a CC BY
4.0 record whose PDF states CC BY-SA 4.0 (and nothing else that TTC does not accept) is kept
under CC BY-SA 4.0. The v0.2.4 source keeps the rule it was built with (such a PDF is rejected)."""
STRICTER_FROM = "CC-BY-4.0"
STRICTER_LICENSE = "CC-BY-SA-4.0"
ROBOTS_SHA256 = "56e9fc51dcc0170c0cea188ef1f8d8906e1123f5a061a68d17d3067b781b04da"
"""zenodo.org/robots.txt as reviewed on 2026-12-28: ``/api``, ``/search`` and record previews
closed to every crawler (``/api/records/*/files`` open), ``Crawl-delay: 10``, no AI opt-out."""
MINIMUM_INTERVAL = 10.0

REVIEWED_OUT: Mapping[str, str] = {}
"""Records left out by review (``docs/source-audit-v0.2.4.md``), with the reason: the reader
rejects them as ``reviewed_out`` whatever the capture holds."""

_MAX_RECORD_BYTES = 4 * 1024 * 1024
_MAX_PDF_BYTES = 50 * 1024 * 1024
_RETRIES = 3
_RETRYABLE = frozenset({500, 502, 503, 504})
_BLOCKING = frozenset({401, 403, 429})
_CHALLENGE = re.compile(
    rb"Just a moment\.\.\.|cf-chl|challenge-platform|captcha|Attention Required|ddos-guard|"
    rb"verify you are human|unusual traffic|One moment, please",
    re.I,
)
_CHALLENGE_MAX_BYTES = 60_000
_RECORD_ID = re.compile(r"[1-9][0-9]{0,11}")


class ZenodoBlocked(RuntimeError):
    """Zenodo answered with a block or a bot check: the capture stops."""


@dataclass(frozen=True, slots=True)
class ListedRecord:
    id: str
    file_key: str | None = None


def read_record_list(path: Path) -> list[ListedRecord]:
    """The records to capture: one ID per line, optionally a tab and the PDF's file name.
    Blank lines and lines starting with ``#`` are skipped; an ID listed twice is an error."""
    records: list[ListedRecord] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        record_id, _, key = line.partition("\t")
        record_id = record_id.strip()
        if not _RECORD_ID.fullmatch(record_id):
            raise ValueError(f"{path}:{number}: not a Zenodo record ID: {record_id!r}")
        if record_id in seen:
            raise ValueError(f"{path}:{number}: record {record_id} listed twice")
        seen.add(record_id)
        records.append(ListedRecord(record_id, key.strip() or None))
    return records


def _allowed(robots: RobotsTxt, url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != HOST:
        return False
    path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
    group = robots.group_for("TTC")
    if group is not None and not is_allowed(group[1], path):
        return False
    return not blocked_ai_crawlers(robots, path)


@dataclass
class _Fetcher:
    robots: RobotsTxt
    interval: float
    timeout: float
    last: float = 0.0

    def get(self, url: str, limit: int) -> tuple[int, str, bytes]:
        if not _allowed(self.robots, url):
            raise ValueError(f"{url}: outside {HOST} or closed by robots.txt")
        for attempt in range(_RETRIES + 1):
            wait = self.interval - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            request = Request(url, headers={"User-Agent": default_user_agent()})
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    status, final = response.status, response.geturl()
                    content_type = str(response.headers.get("Content-Type", ""))
                    body = response.read(limit + 1)
            except HTTPError as error:
                self.last = time.monotonic()
                status, final = error.code, error.geturl() or url
                content_type = str(error.headers.get("Content-Type", ""))
                body = error.read(limit + 1)
                error.close()
                if status in _RETRYABLE and attempt < _RETRIES:
                    time.sleep(max(self.interval, min(30.0, 2.0**attempt)))
                    continue
            except (URLError, TimeoutError) as error:
                self.last = time.monotonic()
                if attempt == _RETRIES:
                    raise ValueError(f"{url}: request failed: {error}") from error
                time.sleep(max(self.interval, min(30.0, 2.0**attempt)))
                continue
            self.last = time.monotonic()
            challenge = (
                "html" in content_type.lower()
                and len(body) < _CHALLENGE_MAX_BYTES
                and _CHALLENGE.search(body) is not None
            )
            if status in _BLOCKING or challenge:
                raise ZenodoBlocked(f"{url}: HTTP {status}, block or bot check")
            if not _allowed(self.robots, final):
                raise ValueError(f"{url}: redirected to {final}, outside the allowed paths")
            if len(body) > limit:
                raise ValueError(f"{url}: response larger than {limit} bytes")
            return status, final, body
        raise ValueError(f"{url}: request failed")


def _crawl_delay(text: str) -> float:
    delays = [
        float(found.group(1))
        for found in re.finditer(r"(?im)^\s*crawl-delay\s*:\s*([0-9.]+)\s*$", text)
    ]
    return max(delays, default=0.0)


def _done_ids(path: Path) -> set[str]:
    """IDs of the records already captured; a last member cut short is dropped and redone."""
    if not path.exists():
        return set()
    rows: list[bytes] = []
    whole = True
    with gzip.open(path, "rb") as handle:
        try:
            for line in handle:
                rows.append(line)
        except (EOFError, OSError):
            whole = False
    complete = [row for row in rows if row.endswith(b"\n")]
    if not whole or len(complete) != len(rows):
        repaired = path.with_name(path.name + ".repair")
        with repaired.open("wb") as raw:
            for row in complete:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as member:
                    member.write(row)
        repaired.replace(path)
    return {orjson.loads(row)["source_doc_id"] for row in complete}


def capture_zenodo(
    records_path: Path,
    robots_path: Path,
    output: Path,
    *,
    fetch_date: str,
    resume: bool = False,
    timeout: float = 120.0,
    limit: int | None = None,
) -> dict[str, Any]:
    """Capture the listed records (see the module description); returns a summary."""
    date.fromisoformat(fetch_date)
    if not robots_path.is_file() or file_digest(robots_path, "sha256") != ROBOTS_SHA256:
        raise ValueError(f"{robots_path}: not the reviewed robots.txt of {HOST}")
    robots_text = robots_path.read_text(encoding="utf-8")
    robots = parse_robots(robots_text)
    if content_signal_opt_outs(robots):
        raise ValueError(f"{HOST}: robots.txt has an AI training opt-out")
    listed = read_record_list(records_path)
    state_path = output / "capture.json"
    identity = {
        "format": "ttc-zenodo-capture/1",
        "fetch_date": fetch_date,
        "robots_sha256": ROBOTS_SHA256,
        "records_sha256": file_digest(records_path, "sha256"),
    }
    if output.exists() and any(output.iterdir()):
        if not resume:
            raise FileExistsError(f"{output} is not empty; pass --resume to continue it")
        if json.loads(state_path.read_text(encoding="utf-8")) != identity:
            raise ValueError("capture identity changed; use a new output directory")
    elif resume:
        raise FileNotFoundError(f"nothing to resume in {output}")
    output.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    fetcher = _Fetcher(robots, max(MINIMUM_INTERVAL, _crawl_delay(robots_text)), timeout)
    articles = output / "articles.jsonl.gz"
    done = _done_ids(articles)
    counts: dict[str, int] = {}
    captured = 0
    try:
        with (output / "records.jsonl").open("a", encoding="utf-8") as decisions:
            for item in listed:
                if item.id in done:
                    continue
                if limit is not None and captured >= limit:
                    break
                row, reason = _capture_record(fetcher, item, fetch_date)
                decisions.write(json.dumps({"id": item.id, "reason": reason}) + "\n")
                decisions.flush()
                counts[reason or "in_scope"] = counts.get(reason or "in_scope", 0) + 1
                with (
                    articles.open("ab") as raw,
                    gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as member,
                ):
                    member.write(orjson.dumps(row) + b"\n")
                done.add(item.id)
                captured += 1
    except ZenodoBlocked as blocked:
        (output / "blocked.json").write_text(
            json.dumps({"source": SOURCE_ID, "reason": str(blocked)}, indent=2) + "\n",
            encoding="utf-8",
        )
        raise
    return {"records": len(listed), "this_run": counts, "captured": len(done)}


def _capture_record(
    fetcher: _Fetcher, item: ListedRecord, fetch_date: str
) -> tuple[dict[str, Any], str | None]:
    status, _final, body = fetcher.get(export_url(item.id), _MAX_RECORD_BYTES)
    row: dict[str, Any] = {
        "source_doc_id": item.id,
        "url": record_url(item.id),
        "fetch_date": fetch_date,
        "record_status": status,
        "record_base64": base64.b64encode(body).decode("ascii"),
        "file_key": item.file_key,
        "pdf_url": None,
        "pdf_status": None,
        "pdf_base64": None,
    }
    if status != 200:
        return row, f"http_status_{status}"
    try:
        record = parse_record(body)
    except ValueError:
        return row, "malformed_record"
    gate = record_rejection(record, item.id, item.file_key)
    if gate is not None:
        return row, gate[0]
    key = pdf_key(record, item.file_key)
    pdf_status, pdf_final, pdf = fetcher.get(file_url(item.id, key), _MAX_PDF_BYTES)
    row.update(
        file_key=key,
        pdf_url=pdf_final,
        pdf_status=pdf_status,
        pdf_base64=base64.b64encode(pdf).decode("ascii"),
    )
    return row, None


# -- reader -----------------------------------------------------------------------------------

_FIELDS = frozenset(
    {
        "source_doc_id",
        "url",
        "fetch_date",
        "record_status",
        "record_base64",
        "file_key",
        "pdf_url",
        "pdf_status",
        "pdf_base64",
    }
)


class ZenodoReader(JsonlReader):
    """Turn captured records into documents when every record and PDF gate passes."""

    name = "ttc:zenodo"

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        robots_file: str,
        snapshot: str,
        source_id: str = SOURCE_ID,
    ) -> None:
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression="infer", add_file_path=False
        )
        if source_id not in SOURCE_IDS:
            raise ValueError(f"source_id must be one of {sorted(SOURCE_IDS)}")
        self.source_id = source_id
        self.stricter = source_id in STRICTER_SOURCES
        self.snapshot = snapshot
        robots_path = Path(raw_dir) / robots_file
        if robots_path.is_symlink() or not robots_path.is_file():
            raise ValueError(f"{robots_file}: expected a regular robots.txt snapshot")
        if file_digest(robots_path, "sha256") != ROBOTS_SHA256:
            raise ValueError(f"{robots_file}: robots.txt changed for {HOST}")
        self.robots = parse_robots(robots_path.read_text(encoding="utf-8"))

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle, start=1):
                try:
                    row = orjson.loads(line)
                except orjson.JSONDecodeError as error:
                    raise ValueError(f"{filepath}:{line_number}: invalid JSON") from error
                if not isinstance(row, dict) or set(row) != _FIELDS:
                    raise ValueError(f"{filepath}:{line_number}: fields must be {sorted(_FIELDS)}")
                yield self._document(row)

    def _document(self, row: Mapping[str, Any]) -> Document:
        source_doc_id = str(row["source_doc_id"])
        try:
            date.fromisoformat(str(row["fetch_date"]))
            payload = base64.b64decode(str(row["record_base64"]), validate=True)
            pdf = (
                base64.b64decode(str(row["pdf_base64"]), validate=True)
                if row["pdf_base64"]
                else b""
            )
        except (ValueError, binascii.Error) as error:
            raise ValueError(f"{source_doc_id}: malformed capture row") from error
        metadata: dict[str, Any] = {
            "source_id": self.source_id,
            "source_doc_id": source_doc_id,
            "url": record_url(source_doc_id),
            "title": None,
            "snapshot": self.snapshot,
            "fetch_date": row["fetch_date"],
            "content_sha256": hashlib.sha256(pdf or payload).hexdigest(),
            "rights_basis": "open_license",
            "license": None,
            "license_evidence": record_url(source_doc_id),
            "license_snapshot_sha256": hashlib.sha256(payload).hexdigest(),
            "attribution": None,
            "doc_type": None,
            "is_translation": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
        }
        document = Document(
            text="", id=document_id(self.source_id, source_doc_id), metadata=metadata
        )
        self.stat_update("records_seen")

        def reject(reason: str, detail: str | None = None) -> Document:
            mark_rejected(document, READER_STEP, reason, detail[:300] if detail else None)
            return document

        if not _RECORD_ID.fullmatch(source_doc_id) or row["url"] != record_url(source_doc_id):
            return reject("source_url_mismatch")
        if source_doc_id in REVIEWED_OUT:
            return reject("reviewed_out", REVIEWED_OUT[source_doc_id])
        if row["record_status"] != 200:
            return reject("http_status", str(row["record_status"]))
        try:
            record = parse_record(payload)
        except ValueError as error:
            return reject("malformed_record", str(error))
        metadata["title"] = record.title or None
        listed_key = row["file_key"] if isinstance(row["file_key"], str) else None
        gate = record_rejection(record, source_doc_id, listed_key)
        if gate is not None:
            return reject(*gate)
        key = pdf_key(record, listed_key)
        assert record.license is not None and record.doc_type is not None  # by the gate
        metadata["license"] = record.license
        metadata["doc_type"] = record.doc_type
        expected_pdf = file_url(source_doc_id, key)
        if (
            not row["pdf_url"]
            or row["pdf_url"] != expected_pdf
            or not _allowed(self.robots, expected_pdf)
        ):
            return reject("pdf_missing")
        if row["pdf_status"] != 200:
            return reject("pdf_http_status", str(row["pdf_status"]))
        try:
            pages = read_pdf(pdf)
        except PdfRejected as error:
            return reject(error.reason, error.detail)
        whole = full_text(pages)
        conflicts, _supporting = pdf_license_conflicts(whole, license_name(record.license))
        if conflicts and self.stricter and record.license == STRICTER_FROM:
            stricter, _ = pdf_license_conflicts(whole, license_name(STRICTER_LICENSE))
            if not set(conflicts) & set(stricter):
                # Every statement is CC BY 4.0 or CC BY-SA 4.0: the stricter license applies.
                conflicts = []
                metadata["license"] = STRICTER_LICENSE
                self.stat_update("stricter_license")
        if conflicts:
            return reject("pdf_license_conflict", ", ".join(conflicts))
        statement = ai_generation_statement(whole)
        if statement:
            return reject("ai_generated", statement)
        body, _removed = strip_apparatus(article_text(pages).text)
        body = clean_text(body)
        ratio = garbled_ratio(body)
        if ratio > GARBLED_MAX:
            return reject("garbled_text", f"{ratio:.4f}")
        if len(body) < MIN_BODY_CHARS:
            return reject("too_short", str(len(body)))
        metadata["attribution"] = attribution(record)
        document.text = body
        return document


def _robots_file(options: Mapping[str, Any]) -> str:
    value = options["robots_file"]
    if not isinstance(value, str) or not value or Path(value).name != value:
        raise ValueError("robots_file must name a file among the run inputs")
    return value


def _source_id(options: Mapping[str, Any]) -> str:
    value = options.get("source_id", SOURCE_ID)
    if value not in SOURCE_IDS:
        raise ValueError(f"source_id must be one of {sorted(SOURCE_IDS)}")
    return str(value)


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> ZenodoReader:
    return ZenodoReader(
        inputs.raw_dir,
        inputs.paths_file,
        _robots_file(options),
        inputs.snapshot,
        source_id=_source_id(options),
    )


def _filters(options: Mapping[str, Any]) -> Sequence[Any]:
    from the_turkish_commons.sources.commoncrawl import _filters as web_filters

    return web_filters(options)


SOURCE = SourceSpec(
    name="zenodo",
    description="Open-access Turkish publications on Zenodo (PDF full text, per-record license)",
    source_id=_source_id,
    build_reader=_build_reader,
    filters=_filters,
    flag_steps=frozenset({"fineweb_quality", "gopher_quality"}),
    side_inputs=lambda options: frozenset({_robots_file(options)}),
    required_options=frozenset({"robots_file"}),
    optional_options=frozenset({"source_id"}),
)
