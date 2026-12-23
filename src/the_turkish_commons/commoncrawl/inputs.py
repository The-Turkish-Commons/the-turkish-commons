"""The ``commoncrawl`` source's inputs: the approved domains' pages of a crawl, and their records.

Phase 3 plan §7.2: the input list is made only from approved domains and paths.

``cc-inputs`` reads the crawl's URL index (``warc`` subset) for every accepted domain review that
is valid for the crawl. Index rows are sorted by ``url_surtkey``, so only the row groups whose
``url_surtkey`` statistics overlap a reviewed host's SURT prefix are read. A row is kept if it is
in the pilot's universe (``index.universe_masks``: status 200, HTML, Turkish first) and the
review's scope covers its URL. When the crawl fetched a URL more than once, the latest fetch is
kept (plan §7.1: one document per URL).

``cc-fetch`` downloads the listed WARC records (each the exact gzip member the index points to)
into one local ``records.warc.gz`` and writes ``fetched.parquet``: the input rows with each
record's place in the local file and the SHA-256 of its member. Both files are inputs of a
``ttc run`` of the ``commoncrawl`` source, checked by their SHA-256 like any other input. The
fetch resumes where it stopped; a time budget ends it early.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import time
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from the_turkish_commons.commoncrawl.client import CommonCrawlClient
from the_turkish_commons.commoncrawl.index import index_files, universe_masks
from the_turkish_commons.core.domains import DomainReview, DomainReviews
from the_turkish_commons.provenance import get_pipeline_version, sha256_file, write_json_atomic

logger = logging.getLogger(__name__)

INPUTS_FILE = "inputs.parquet"
INPUTS_RECORD = "inputs.json"
RECORDS_FILE = "records.warc.gz"
FETCHED_FILE = "fetched.parquet"
FETCH_RECORD = "fetch.json"

READ_COLUMNS = (
    "url_surtkey",
    "url",
    "url_host_registered_domain",
    "fetch_status",
    "content_mime_detected",
    "content_languages",
    "content_truncated",
    "warc_filename",
    "warc_record_offset",
    "warc_record_length",
)
OPTIONAL_COLUMNS = ("fetch_time",)

INPUT_SCHEMA = pa.schema(
    [
        pa.field("url_surtkey", pa.string(), nullable=False),
        pa.field("url", pa.string(), nullable=False),
        pa.field("domain", pa.string(), nullable=False),
        pa.field("content_languages", pa.string()),
        pa.field("content_truncated", pa.string()),
        pa.field("fetch_time", pa.string()),
        pa.field("warc_filename", pa.string(), nullable=False),
        pa.field("warc_record_offset", pa.int64(), nullable=False),
        pa.field("warc_record_length", pa.int64(), nullable=False),
    ]
)
FETCHED_SCHEMA = pa.schema(
    [
        *INPUT_SCHEMA,
        pa.field("local_offset", pa.int64(), nullable=False),
        pa.field("local_length", pa.int64(), nullable=False),
        pa.field("member_sha256", pa.string(), nullable=False),
    ]
)


def surt_host(host: str) -> str:
    """A host as Common Crawl's SURT keys write it: labels reversed, ``www`` dropped."""
    labels = host.lower().strip(".").split(".")
    if labels and labels[0] == "www":
        labels = labels[1:]
    if len(labels) < 2 or not all(labels):
        raise ValueError(f"not a host name: {host!r}")
    return ",".join(reversed(labels))


def scope_prefixes(review: DomainReview) -> list[str]:
    """The SURT key prefixes that hold every URL a review can cover.

    A review limited to hosts gives one prefix per host (``host)``, for the host itself);
    one for the whole domain also takes its subdomains (``domain,``)."""
    if review.hosts:
        return sorted({surt_host(host) + ")" for host in review.hosts})
    base = surt_host(review.domain)
    return [base + ")", base + ","]


def _prefix_end(prefix: str) -> str:
    """The smallest string after every string that starts with ``prefix``."""
    return prefix[:-1] + chr(ord(prefix[-1]) + 1)


def _overlaps(low: str, high: str, prefixes: Sequence[str]) -> bool:
    return any(low < _prefix_end(prefix) and high >= prefix for prefix in prefixes)


def _text(value: Any) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def matching_row_groups(metadata: pq.FileMetaData, prefixes: Sequence[str]) -> list[int]:
    """Row groups whose ``url_surtkey`` range overlaps a prefix (all, if a group has no
    statistics)."""
    column = metadata.schema.to_arrow_schema().get_field_index("url_surtkey")
    groups = []
    for number in range(metadata.num_row_groups):
        statistics = metadata.row_group(number).column(column).statistics
        if (
            statistics is None
            or not statistics.has_min_max
            or _overlaps(_text(statistics.min), _text(statistics.max), prefixes)
        ):
            groups.append(number)
    return groups


def _plain_column(table: pa.Table, name: str) -> pa.Array | pa.ChunkedArray:
    array = table[name]
    if pa.types.is_dictionary(array.type):
        array = array.cast(array.type.value_type)
    return array


def _rows_in(client: CommonCrawlClient, path: str, prefixes: Sequence[str]) -> list[dict[str, Any]]:
    reader = pq.ParquetFile(client.open(path))
    groups = matching_row_groups(reader.metadata, prefixes)
    if not groups:
        return []
    names = set(reader.schema_arrow.names)
    columns = list(READ_COLUMNS) + [name for name in OPTIONAL_COLUMNS if name in names]
    table = reader.read_row_groups(groups, columns=columns)
    keys = _plain_column(table, "url_surtkey")
    # ``pc.or_`` takes exactly two arrays; fold the prefix masks pairwise.
    in_prefix = functools.reduce(pc.or_, [pc.starts_with(keys, prefix) for prefix in prefixes])
    mask = pc.and_(pc.fill_null(universe_masks(table)["turkish_primary"], False), in_prefix)
    kept = table.filter(mask)
    rows = []
    for row in kept.to_pylist():
        fetch_time = row.get("fetch_time")
        row["fetch_time"] = None if fetch_time is None else str(fetch_time)
        rows.append(row)
    return rows


def domain_inputs(
    client: CommonCrawlClient, crawl: str, reviews: DomainReviews, *, workers: int = 4
) -> pa.Table:
    """The input list of a crawl: one row per URL that an accepted review allows."""
    accepted = [review for review in reviews.accepted() if review.valid_for(crawl)]
    if not accepted:
        raise ValueError(f"no accepted domain review is valid for {crawl}")
    prefixes = sorted({prefix for review in accepted for prefix in scope_prefixes(review)})
    files = index_files(client, crawl)
    with ThreadPoolExecutor(max(1, workers)) as pool:
        found = [
            row for rows in pool.map(lambda p: _rows_in(client, p, prefixes), files) for row in rows
        ]
    latest: dict[str, dict[str, Any]] = {}
    for row in found:
        review = reviews.allows(row["url"], crawl)
        if review is None:
            continue
        row["domain"] = review.domain
        key = row["url_surtkey"]
        current = latest.get(key)
        if current is None or _newer(row, current):
            latest[key] = row
    rows = [latest[key] for key in sorted(latest)]
    return pa.Table.from_pylist(
        [{field.name: row.get(field.name) for field in INPUT_SCHEMA} for row in rows],
        schema=INPUT_SCHEMA,
    )


def _newer(row: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether ``row`` is a later fetch of the same URL than ``other`` (ties: index order)."""
    mine, theirs = row.get("fetch_time") or "", other.get("fetch_time") or ""
    if mine != theirs:
        return mine > theirs
    return (row["warc_filename"], row["warc_record_offset"]) > (
        other["warc_filename"],
        other["warc_record_offset"],
    )


def write_inputs(
    client: CommonCrawlClient,
    crawl: str,
    reviews: DomainReviews,
    reviews_path: Path,
    output_dir: Path,
    *,
    workers: int = 4,
) -> dict[str, Any]:
    """Write ``inputs.parquet`` and its record to ``output_dir`` (which must not hold one)."""
    target = output_dir / INPUTS_FILE
    if target.exists():
        raise FileExistsError(f"{target} already exists")
    table = domain_inputs(client, crawl, reviews, workers=workers)
    output_dir.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    pq.write_table(table, partial, compression="zstd")
    partial.replace(target)
    domains: dict[str, int] = {}
    for domain in table["domain"].to_pylist():
        domains[domain] = domains.get(domain, 0) + 1
    record = {
        "crawl": crawl,
        "rows": table.num_rows,
        "domains": domains,
        "reviews_file": str(reviews_path),
        "reviews_sha256": sha256_file(reviews_path),
        "inputs_sha256": sha256_file(target),
        "pipeline_version": get_pipeline_version(),
    }
    write_json_atomic(output_dir / INPUTS_RECORD, record)
    return record


# -- fetching the records ------------------------------------------------------------------


def _fetch_member(client: CommonCrawlClient, row: dict[str, Any]) -> bytes:
    return client.get_range(
        row["warc_filename"], row["warc_record_offset"], row["warc_record_length"]
    )


def fetch_records(
    client: CommonCrawlClient,
    directory: Path,
    *,
    workers: int = 4,
    time_budget: float | None = None,
    limit: int | None = None,
    batch: int = 64,
) -> dict[str, Any]:
    """Fetch the records ``inputs.parquet`` lists into ``records.warc.gz`` (resumable).

    Records are appended in input order. ``fetch.json`` holds how many are done and the local
    file's size after them, so a stopped fetch truncates any partial write and continues;
    ``fetched.parquet`` is written when every record is in. ``limit`` stops after about that
    many more records (whole batches)."""
    rows = pq.read_table(directory / INPUTS_FILE).to_pylist()
    inputs_sha256 = sha256_file(directory / INPUTS_FILE)
    progress_path = directory / FETCH_RECORD
    records_path = directory / RECORDS_FILE
    progress: dict[str, Any] = {
        "inputs_sha256": inputs_sha256,
        "done": 0,
        "bytes": 0,
        "members": [],
    }
    if progress_path.exists():
        progress = json.loads(progress_path.read_text(encoding="utf-8"))
        if progress.get("inputs_sha256") != inputs_sha256:
            raise ValueError(f"{progress_path} belongs to another input list")
    if (directory / FETCHED_FILE).exists():
        return _fetch_summary(directory, progress, len(rows))
    with records_path.open("ab") as handle:
        handle.truncate(progress["bytes"])
    started = time.monotonic()
    stop_at = len(rows) if limit is None else min(len(rows), progress["done"] + limit)
    with ThreadPoolExecutor(max(1, workers)) as pool, records_path.open("ab") as handle:
        while progress["done"] < stop_at:
            if time_budget is not None and time.monotonic() - started > time_budget:
                break
            chunk = rows[progress["done"] : progress["done"] + batch]
            members = list(pool.map(lambda row: _fetch_member(client, row), chunk))
            for member in members:
                handle.write(member)
                progress["members"].append(
                    [progress["bytes"], len(member), hashlib.sha256(member).hexdigest()]
                )
                progress["bytes"] += len(member)
            handle.flush()
            progress["done"] += len(chunk)
            write_json_atomic(progress_path, progress)
    if progress["done"] == len(rows):
        fetched = [
            {
                **row,
                "local_offset": member[0],
                "local_length": member[1],
                "member_sha256": member[2],
            }
            for row, member in zip(rows, progress["members"], strict=True)
        ]
        partial = directory / (FETCHED_FILE + ".partial")
        pq.write_table(pa.Table.from_pylist(fetched, schema=FETCHED_SCHEMA), partial)
        partial.replace(directory / FETCHED_FILE)
        progress["records_sha256"] = sha256_file(records_path)
        progress["fetched_sha256"] = sha256_file(directory / FETCHED_FILE)
        write_json_atomic(progress_path, progress)
    return _fetch_summary(directory, progress, len(rows))


def _fetch_summary(directory: Path, progress: dict[str, Any], total: int) -> dict[str, Any]:
    return {
        "directory": str(directory),
        "done": progress["done"],
        "total": total,
        "bytes": progress["bytes"],
        "records_sha256": progress.get("records_sha256"),
        "fetched_sha256": progress.get("fetched_sha256"),
    }


def iter_members(
    records: bytes, rows: Iterable[dict[str, Any]]
) -> Iterable[tuple[dict[str, Any], bytes]]:
    """The gzip member of each fetched row, checked against its recorded SHA-256."""
    for row in rows:
        member = records[row["local_offset"] : row["local_offset"] + row["local_length"]]
        if hashlib.sha256(member).hexdigest() != row["member_sha256"]:
            raise ValueError(f"record of {row['url']} does not match its recorded SHA-256")
        yield row, member
