"""Measure the pilot's sample: fetch each sampled record and record what the detectors find.

``measure_sample`` fetches the WARC record of each row of ``sample.parquet`` (``records``),
checks its digests, decodes the page (``core.webpage.decode_html``) and runs the detectors:
license marks and their positions (``core.webpage``, ``core.license_marks``), AI opt-outs
(``core.optout``) and news signals (``core.news``). The result is a table without page text
(phase 3 plan §5.4, §5.8): addresses, WARC locations, record IDs, marks, signals and counts.

The sample is measured in chunks of ``CHUNK_SIZE`` rows, each written as
``measure-NNNNN.parquet`` with a record ``measure-NNNNN.json``, so that the work resumes chunk by
chunk; ``time_budget`` starts no new chunk once it has run out.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from the_turkish_commons.commoncrawl.client import CommonCrawlClient, CommonCrawlError
from the_turkish_commons.commoncrawl.records import WarcLocation, fetch_record
from the_turkish_commons.commoncrawl.sample import SAMPLE_SCHEMA
from the_turkish_commons.core.license_marks import broad_license_terms
from the_turkish_commons.core.news import agency_credit, news_sections, news_signals
from the_turkish_commons.core.optout import AI_TRAINING_CRAWLERS_VERSION, page_opt_outs
from the_turkish_commons.core.warc import HttpResponse, WarcFormatError, parse_http_response
from the_turkish_commons.core.webpage import decode_html, scan_page
from the_turkish_commons.provenance import get_pipeline_version, sha256_file, write_json_atomic

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1000
MEASURE_VERSION = 1
"""Changes whenever what is measured changes; chunks of another version are not mixed."""

MARK = pa.struct(
    [
        pa.field("kind", pa.string(), nullable=False),
        pa.field("license", pa.string(), nullable=False),
        pa.field("family", pa.string(), nullable=False),
        pa.field("version", pa.string()),
        pa.field("jurisdiction", pa.string()),
        pa.field("position", pa.string(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
    ]
)
STRINGS = pa.list_(pa.string())

MEASURE_SCHEMA = pa.schema(
    [
        pa.field("sample_rank", pa.int32(), nullable=False),
        pa.field("url", pa.string(), nullable=False),
        pa.field("url_surtkey", pa.string(), nullable=False),
        pa.field("url_host_registered_domain", pa.string()),
        pa.field("warc_filename", pa.string(), nullable=False),
        pa.field("warc_record_offset", pa.int64(), nullable=False),
        pa.field("warc_record_length", pa.int64(), nullable=False),
        pa.field("content_truncated", pa.string()),
        pa.field("error", pa.string()),
        pa.field("record_id", pa.string()),
        pa.field("warc_date", pa.string()),
        pa.field("digest_problems", STRINGS),
        pa.field("http_status", pa.int32()),
        pa.field("content_type", pa.string()),
        pa.field("payload_bytes", pa.int64()),
        pa.field("payload_sha256", pa.string()),
        pa.field("charset", pa.string()),
        pa.field("parse_error", pa.bool_()),
        pa.field("html_lang", pa.string()),
        pa.field("generator", pa.string()),
        pa.field("og_type", pa.string()),
        pa.field("has_title", pa.bool_()),
        pa.field("text_chars", pa.int64()),
        pa.field("main_chars", pa.int64()),
        pa.field("marks", pa.list_(MARK)),
        pa.field("licenses", STRINGS),
        pa.field("link_licenses", STRINGS),
        pa.field("positions", STRINGS),
        pa.field("other_license_links", STRINGS),
        pa.field("robots_meta", STRINGS),
        pa.field("opt_outs", STRINGS),
        pa.field("tdm_policy", pa.string()),
        pa.field("schema_types", STRINGS),
        pa.field("news_signals", STRINGS),
        pa.field("news_sections", STRINGS),
        pa.field("agency_credit", pa.string()),
        pa.field("broad_terms", STRINGS),
    ]
)
"""One row per sampled record. ``licenses``: every license a mark names; ``link_licenses``:
those named by links, badges and metadata (not by sentences alone); ``positions``: where the
marks are. No page text."""


def measure_record(client: CommonCrawlClient, row: dict[str, Any]) -> dict[str, Any]:
    """Fetch and measure one sampled record; failures are recorded in ``error``."""
    result: dict[str, Any] = {name: row.get(name) for name in MEASURE_SCHEMA.names if name in row}
    location = WarcLocation(
        row["warc_filename"], row["warc_record_offset"], row["warc_record_length"]
    )
    try:
        fetched = fetch_record(client, location)
        record = fetched.record
        result.update(
            record_id=record.record_id,
            warc_date=record.date,
            digest_problems=list(fetched.problems),
        )
        response = parse_http_response(record.block)
    except (CommonCrawlError, WarcFormatError) as error:
        result["error"] = f"{type(error).__name__}: {error}"[:500]
        return result
    try:
        _detect(result, row, response)
    except Exception as error:  # one odd page must not stop the measurement
        result["error"] = f"detection failed: {type(error).__name__}: {error}"[:500]
    return result


def _detect(result: dict[str, Any], row: dict[str, Any], response: HttpResponse) -> None:
    content_type = response.header("Content-Type")
    html, charset = decode_html(response.payload, content_type)
    scan = scan_page(html)
    main = scan.texts.get("main", "")
    lead = main or scan.texts.get("body", "")
    marks = [
        {
            "kind": mark.kind,
            "license": mark.license.label,
            "family": mark.license.family,
            "version": mark.license.version,
            "jurisdiction": mark.license.jurisdiction,
            "position": mark.position,
            "source": mark.source,
        }
        for mark in scan.marks
    ]
    result.update(
        http_status=response.status,
        content_type=(content_type or "")[:200] or None,
        payload_bytes=len(response.payload),
        payload_sha256=hashlib.sha256(response.payload).hexdigest(),
        charset=charset,
        parse_error=scan.parse_error,
        html_lang=(scan.html_lang or "")[:40] or None,
        generator=scan.generator,
        og_type=scan.og_type,
        has_title=scan.title is not None,
        text_chars=len(scan.text),
        main_chars=len(main),
        marks=marks,
        licenses=scan.licenses(),
        link_licenses=scan.licenses(("rel_license", "cc_link", "badge", "metadata")),
        positions=sorted({mark.position for mark in scan.marks}),
        other_license_links=[link[:500] for link in scan.other_license_links[:20]],
        robots_meta=list(scan.robots[:20]),
        opt_outs=page_opt_outs(scan.robots, scan.tdm_reservation, response.headers),
        tdm_policy=(scan.tdm_policy or "")[:500] or None,
        schema_types=list(scan.schema_types[:50]),
        news_signals=news_signals(row["url"], scan.schema_types, lead),
        news_sections=news_sections(row["url"]),
        agency_credit=agency_credit(lead),
        broad_terms=broad_license_terms(scan.text),
    )


def _chunks(total: int, size: int) -> list[tuple[int, int, int]]:
    return [
        (number, start, min(start + size, total))
        for number, start in enumerate(range(0, total, size))
    ]


def _check_manifest(output_dir: Path, sample_dir: Path, pipeline_version: str) -> None:
    definition = {
        "measure_version": MEASURE_VERSION,
        "chunk_size": CHUNK_SIZE,
        "sample_sha256": json.loads((sample_dir / "sample.json").read_text(encoding="utf-8"))[
            "sample_sha256"
        ],
        "ai_training_crawlers": AI_TRAINING_CRAWLERS_VERSION,
    }
    manifest = output_dir / "measure.json"
    if manifest.exists():
        recorded = json.loads(manifest.read_text(encoding="utf-8"))
        changed = sorted(key for key in definition if recorded.get(key) != definition[key])
        if changed:
            raise ValueError(
                f"{output_dir} holds another measurement (changed: {', '.join(changed)})"
            )
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json_atomic(
        manifest,
        {
            **definition,
            "sample_dir": str(sample_dir),
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "pipeline_version": pipeline_version,
        },
    )


def measure_sample(
    client: CommonCrawlClient,
    sample_dir: Path,
    output_dir: Path,
    *,
    workers: int = 4,
    limit: int | None = None,
    time_budget: float | None = None,
) -> dict[str, Any]:
    """Measure the chunks of the sample not yet done; see the module docstring.

    ``limit`` measures at most that many more chunks. Returns the chunks done and to do.
    """
    sample_path = sample_dir / "sample.parquet"
    if (
        sha256_file(sample_path)
        != json.loads((sample_dir / "sample.json").read_text())["sample_sha256"]
    ):
        raise ValueError(f"{sample_path} does not match its record")
    version = get_pipeline_version()  # once: the working tree may change during a long run
    _check_manifest(output_dir, sample_dir, version)
    sample = pq.read_table(sample_path)
    if not sample.schema.equals(SAMPLE_SCHEMA):
        raise ValueError(f"{sample_path} is not a sample written by this code")
    chunks = _chunks(sample.num_rows, CHUNK_SIZE)
    todo = [chunk for chunk in chunks if not (output_dir / f"measure-{chunk[0]:05d}.json").exists()]
    if limit is not None:
        todo = todo[:limit]
    deadline = None if time_budget is None else time.monotonic() + time_budget
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for number, start, end in todo:
            if deadline is not None and time.monotonic() > deadline:
                break
            began = time.monotonic()
            rows = sample.slice(start, end - start).to_pylist()
            results = list(pool.map(lambda row: measure_record(client, row), rows))
            seconds = time.monotonic() - began
            _write_chunk(output_dir, number, (start, end), results, seconds, version)
    done = sum(1 for chunk in chunks if (output_dir / f"measure-{chunk[0]:05d}.json").exists())
    return {"output": str(output_dir), "chunks_done": done, "chunks": len(chunks)}


def _write_chunk(
    output_dir: Path,
    number: int,
    rows: tuple[int, int],
    results: list[dict[str, Any]],
    seconds: float,
    pipeline_version: str,
) -> None:
    name = f"measure-{number:05d}"
    partial = output_dir / f"{name}.parquet.partial"
    pq.write_table(
        pa.Table.from_pylist(results, schema=MEASURE_SCHEMA), partial, compression="zstd"
    )
    partial.replace(output_dir / f"{name}.parquet")
    errors = sum(1 for result in results if result.get("error"))
    write_json_atomic(
        output_dir / f"{name}.json",
        {
            "chunk": number,
            "rows": list(rows),
            "records": len(results),
            "errors": errors,
            "seconds": round(seconds, 1),
            "sha256": sha256_file(output_dir / f"{name}.parquet"),
            "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "pipeline_version": pipeline_version,
        },
    )
    logger.info(
        "sample chunk measured", extra={"chunk": number, "records": len(results), "errors": errors}
    )


def retry_errors(
    client: CommonCrawlClient, sample_dir: Path, output_dir: Path, *, workers: int = 4
) -> dict[str, Any]:
    """Measure again the rows of finished chunks whose measurement failed (``error`` set, such as
    a refused request), and rewrite those chunks. Each chunk's record counts the rows retried
    (``retried``) and names the code that retried them (``retry_pipeline_version``)."""
    version = get_pipeline_version()
    _check_manifest(output_dir, sample_dir, version)
    sample = pq.read_table(sample_dir / "sample.parquet")
    retried = fixed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for record_path in sorted(output_dir.glob("measure-*.json")):
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if not record["errors"]:
                continue
            path = record_path.with_name(record_path.stem + ".parquet")
            if sha256_file(path) != record["sha256"]:
                raise ValueError(f"{path} does not match its record {record_path}")
            rows = pq.read_table(path).to_pylist()
            failed = [index for index, row in enumerate(rows) if row["error"]]
            again = [
                sample.slice(rows[index]["sample_rank"] - 1, 1).to_pylist()[0] for index in failed
            ]
            results = list(pool.map(lambda row: measure_record(client, row), again))
            for index, result in zip(failed, results, strict=True):
                if result["sample_rank"] != rows[index]["sample_rank"]:
                    raise ValueError(f"{path}: sample rows out of order")
                rows[index] = result
            partial = path.with_name(path.name + ".partial")
            pq.write_table(
                pa.Table.from_pylist(rows, schema=MEASURE_SCHEMA), partial, compression="zstd"
            )
            partial.replace(path)
            errors = sum(1 for row in rows if row.get("error"))
            retried += len(failed)
            fixed += record["errors"] - errors
            record.update(
                errors=errors,
                retried=record.get("retried", 0) + len(failed),
                retried_at=datetime.now(UTC).isoformat(timespec="seconds"),
                retry_pipeline_version=version,
                sha256=sha256_file(path),
            )
            write_json_atomic(record_path, record)
    return {"output": str(output_dir), "retried": retried, "fixed": fixed}


def read_measurements(output_dir: Path) -> Iterable[dict[str, Any]]:
    """The rows of every measured chunk, in sample order."""
    for path in sorted(output_dir.glob("measure-*.parquet")):
        yield from pq.read_table(path).to_pylist()
