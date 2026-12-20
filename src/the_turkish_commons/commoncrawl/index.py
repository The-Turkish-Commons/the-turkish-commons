"""Common Crawl's URL index: path lists, footer measurement and the scan for Turkish pages.

The URL index (formerly the columnar index) of a crawl is a set of Parquet files under
``cc-index/table/cc-main/warc/crawl=<crawl>/subset=<subset>/``; the ``warc`` subset holds one row
per WARC record of the crawl's successful fetches. Its file list is
``crawl-data/<crawl>/cc-index-table.paths.gz``.

``measure_footers`` reads only the Parquet footers, to learn how many rows there are and how many
bytes each column takes before anything larger is read (phase 3 plan §5.3).

``scan_turkish`` reads, for every file of the ``warc`` subset, the columns that decide whether a
row belongs to the pilot's universe (``fetch_status``, ``content_mime_detected``,
``content_languages``) and, for row groups that have such rows, the columns that locate them. It
writes one Parquet file per index file, so the scan resumes file by file (``docs/commoncrawl.md``).

The universe: ``fetch_status`` 200, a detected MIME type of ``text/html`` or
``application/xhtml+xml``, and Turkish (``tur``) as the first of ``content_languages`` (CLD2's
languages, most of the page first). Rows of such pages with Turkish as their second or third
language are counted, not kept.

``warc_record_id`` is not read: it is the index's second largest column (16 bytes a row, about
a sixth of a file), and the record's own ``WARC-Record-ID`` is read, and so checked, when the
record is fetched.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from the_turkish_commons.commoncrawl.client import CommonCrawlClient
from the_turkish_commons.provenance import get_pipeline_version, sha256_file, write_json_atomic

logger = logging.getLogger(__name__)

CRAWL_PATTERN = re.compile(r"CC-MAIN-\d{4}-\d{2}")
INDEX_TABLE_PATHS = "cc-index-table"
HTML_TYPES = ("text/html", "application/xhtml+xml")
LANGUAGE = "tur"
FILTER_COLUMNS = ("fetch_status", "content_mime_detected", "content_languages")
LOCATION_COLUMNS = (
    "url_surtkey",
    "url",
    "url_host_registered_domain",
    "content_truncated",
    "warc_filename",
    "warc_record_offset",
    "warc_record_length",
)
SCAN_VERSION = 1
"""Changes whenever the definition of the scan or of its output changes; a scan directory made
with another version is not resumed."""

OUTPUT_SCHEMA = pa.schema(
    [
        pa.field("url_surtkey", pa.string(), nullable=False),
        pa.field("url", pa.string(), nullable=False),
        pa.field("url_host_registered_domain", pa.string()),
        pa.field("content_languages", pa.string(), nullable=False),
        pa.field("content_truncated", pa.string()),
        pa.field("warc_filename", pa.string(), nullable=False),
        pa.field("warc_record_offset", pa.int64(), nullable=False),
        pa.field("warc_record_length", pa.int64(), nullable=False),
        pa.field("index_row", pa.int64(), nullable=False),
    ]
)
"""One row per page of the universe. ``index_row`` is the row's position in its index file."""

COUNT_NAMES = (
    "rows",
    "html_ok",
    "turkish_primary",
    "turkish_secondary",
    "turkish_primary_not_html_ok",
    "turkish_primary_truncated",
)
"""Per-file counts: all rows; rows with status 200 and an HTML type; of those, Turkish first
(the universe) and Turkish second or third; Turkish-first rows outside ``html_ok``; and universe
rows the crawler truncated."""

_PRIMARY = f"^{LANGUAGE}(,|$)"
_SECONDARY = f",{LANGUAGE}(,|$)"


class ScanError(RuntimeError):
    """The scan cannot start or continue (another scan's directory, a changed file list...)."""


def check_crawl(crawl: str) -> str:
    """A crawl ID such as ``CC-MAIN-2026-51``."""
    if CRAWL_PATTERN.fullmatch(crawl) is None:
        raise ValueError(f"not a Common Crawl crawl ID: {crawl!r}")
    return crawl


def path_list(client: CommonCrawlClient, crawl: str, name: str) -> list[str]:
    """The paths in ``crawl-data/<crawl>/<name>.paths.gz`` (``warc``, ``cc-index-table``, ...)."""
    if not re.fullmatch(r"[a-z][a-z-]*", name):
        raise ValueError(f"bad path list name {name!r}")
    data = client.get(f"crawl-data/{check_crawl(crawl)}/{name}.paths.gz")
    return gzip.decompress(data).decode("utf-8").split()


def index_prefix(crawl: str, subset: str) -> str:
    return f"cc-index/table/cc-main/warc/crawl={check_crawl(crawl)}/subset={subset}/"


def index_files(client: CommonCrawlClient, crawl: str, subset: str = "warc") -> list[str]:
    """The URL index files of one subset of a crawl, sorted."""
    prefix = index_prefix(crawl, subset)
    paths = sorted(p for p in path_list(client, crawl, INDEX_TABLE_PATHS) if p.startswith(prefix))
    if not paths:
        raise ScanError(f"no index files for subset {subset!r} of {crawl}")
    return paths


def part_name(path: str) -> str:
    """``.../part-00042-<uuid>.c000.zstd.parquet`` -> ``part-00042``."""
    match = re.search(r"/(part-\d{5})-[^/]*\.parquet$", path)
    if match is None:
        raise ValueError(f"not a URL index file name: {path!r}")
    return match.group(1)


# -- footers -----------------------------------------------------------------------------------


def footer_summary(metadata: pq.FileMetaData) -> dict[str, Any]:
    """Rows, row groups and compressed and uncompressed bytes per column of one Parquet file."""
    compressed: Counter[str] = Counter()
    uncompressed: Counter[str] = Counter()
    for group in range(metadata.num_row_groups):
        row_group = metadata.row_group(group)
        for index in range(row_group.num_columns):
            column = row_group.column(index)
            compressed[column.path_in_schema] += column.total_compressed_size
            uncompressed[column.path_in_schema] += column.total_uncompressed_size
    return {
        "rows": metadata.num_rows,
        "row_groups": metadata.num_row_groups,
        "columns": {
            name: {"compressed": compressed[name], "uncompressed": uncompressed[name]}
            for name in sorted(compressed)
        },
    }


def measure_footers(
    client: CommonCrawlClient,
    crawl: str,
    *,
    subset: str = "warc",
    limit: int | None = None,
    workers: int = 4,
) -> dict[str, Any]:
    """Read the footers of a subset's index files and add up what each column takes.

    ``scan_bytes`` is what ``scan_turkish`` has to transfer at most: the filter columns of every
    row group and the location columns of row groups with universe rows.
    """
    paths = index_files(client, crawl, subset)[:limit]

    def one(path: str) -> dict[str, Any]:
        source = client.open(path)
        summary = footer_summary(pq.ParquetFile(source).metadata)
        return {"path": path, "size": source.size, **summary}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        files = list(pool.map(one, paths))
    totals: Counter[str] = Counter()
    raw: Counter[str] = Counter()
    for entry in files:
        for name, sizes in entry["columns"].items():
            totals[name] += sizes["compressed"]
            raw[name] += sizes["uncompressed"]
    columns = {
        name: {"compressed": totals[name], "uncompressed": raw[name]}
        for name in sorted(totals, key=lambda name: -totals[name])
    }
    return {
        "crawl": crawl,
        "subset": subset,
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "files": len(files),
        "bytes": sum(entry["size"] for entry in files),
        "rows": sum(entry["rows"] for entry in files),
        "row_groups": sum(entry["row_groups"] for entry in files),
        "columns": columns,
        "filter_bytes": sum(totals[name] for name in FILTER_COLUMNS),
        "scan_bytes": sum(totals[name] for name in (*FILTER_COLUMNS, *LOCATION_COLUMNS)),
        "per_file": [
            {"path": entry["path"], "size": entry["size"], "rows": entry["rows"]} for entry in files
        ],
    }


# -- the Turkish scan ------------------------------------------------------------------------


def universe_masks(table: pa.Table) -> dict[str, pa.ChunkedArray]:
    """Boolean masks over the filter columns of a row group (see the module docstring)."""
    languages = pc.fill_null(table["content_languages"], "")
    mime = table["content_mime_detected"]
    html_ok = pc.and_(
        pc.equal(table["fetch_status"], 200),
        pc.fill_null(pc.is_in(mime, value_set=pa.array(HTML_TYPES)), False),
    )
    primary = pc.match_substring_regex(languages, _PRIMARY)
    secondary = pc.and_(pc.match_substring_regex(languages, _SECONDARY), pc.invert(primary))
    return {
        "html_ok": html_ok,
        "turkish_primary": pc.and_(html_ok, primary),
        "turkish_secondary": pc.and_(html_ok, secondary),
        "turkish_primary_not_html_ok": pc.and_(primary, pc.invert(html_ok)),
    }


def _count(mask: pa.ChunkedArray) -> int:
    value = pc.sum(pc.cast(mask, pa.int64())).as_py()
    return int(value or 0)


def _plain(array: pa.ChunkedArray | pa.Array, target: pa.DataType) -> pa.ChunkedArray | pa.Array:
    if pa.types.is_dictionary(array.type):
        array = array.cast(array.type.value_type)
    return array.cast(target)


def _universe_rows(
    reader: pq.ParquetFile, group: int, filters: pa.Table, positions: pa.Array, first_row: int
) -> pa.Table:
    """The output rows of one row group: its location columns at ``positions``."""
    located = reader.read_row_group(group, columns=list(LOCATION_COLUMNS))
    taken = located.take(positions)
    languages = filters["content_languages"].take(positions)
    index_row = pc.add(pc.cast(positions, pa.int64()), first_row)
    columns = {
        **{name: taken[name] for name in LOCATION_COLUMNS},
        "content_languages": languages,
        "index_row": index_row,
    }
    return pa.Table.from_arrays(
        [_plain(columns[field.name], field.type) for field in OUTPUT_SCHEMA],
        schema=OUTPUT_SCHEMA,
    )


def scan_file(
    client: CommonCrawlClient, path: str, output: Path, *, pipeline_version: str | None = None
) -> dict[str, Any]:
    """Scan one index file; write its universe rows to ``output`` (via ``output.partial``) and
    return its record: counts, transfer and the output's SHA-256.

    ``pipeline_version`` names the code that runs: a scan takes it once, when it starts, since
    the working tree may change while a long scan runs (default: the version now)."""
    started = time.monotonic()
    source = client.open(path)
    # Low-cardinality location columns stay dictionary-encoded until rows are taken from them.
    reader = pq.ParquetFile(
        source, read_dictionary=["content_truncated", "url_host_registered_domain", "warc_filename"]
    )
    counts: Counter[str] = Counter()
    partial = output.with_name(output.name + ".partial")
    first_row = 0
    with pq.ParquetWriter(partial, OUTPUT_SCHEMA, compression="zstd") as writer:
        for group in range(reader.num_row_groups):
            rows = reader.metadata.row_group(group).num_rows
            filters = reader.read_row_group(group, columns=list(FILTER_COLUMNS))
            if filters.num_rows != rows:
                raise ScanError(
                    f"{path}: row group {group} has {filters.num_rows} rows, not {rows}"
                )
            masks = universe_masks(filters)
            counts["rows"] += rows
            for name, mask in masks.items():
                counts[name] += _count(mask)
            positions = pc.indices_nonzero(pc.fill_null(masks["turkish_primary"], False))
            if len(positions):
                kept = _universe_rows(reader, group, filters, positions, first_row)
                counts["turkish_primary_truncated"] += (
                    kept.num_rows - kept["content_truncated"].null_count
                )
                writer.write_table(kept)
            first_row += rows
    if counts["rows"] != reader.metadata.num_rows:
        raise ScanError(
            f"{path}: read {counts['rows']} rows, footer says {reader.metadata.num_rows}"
        )
    partial.replace(output)
    return {
        "path": path,
        "size": source.size,
        "row_groups": reader.num_row_groups,
        "counts": {name: counts[name] for name in COUNT_NAMES},
        "bytes_read": source.bytes_read,
        "requests": source.requests,
        "seconds": round(time.monotonic() - started, 2),
        "output": output.name,
        "output_sha256": sha256_file(output),
        "pipeline_version": pipeline_version or get_pipeline_version(),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


@dataclass(frozen=True)
class ScanResult:
    output_dir: Path
    done: int
    total: int
    record: dict[str, Any] | None
    """The summary (``summary.json``) once every file is done; None before."""


def _definition(crawl: str, subset: str, paths: Sequence[str]) -> dict[str, Any]:
    return {
        "crawl": crawl,
        "subset": subset,
        "scan_version": SCAN_VERSION,
        "universe": {
            "fetch_status": 200,
            "content_mime_detected": list(HTML_TYPES),
            "first_language": LANGUAGE,
        },
        "filter_columns": list(FILTER_COLUMNS),
        "location_columns": list(LOCATION_COLUMNS),
        "index_files": list(paths),
    }


def _check_manifest(output_dir: Path, definition: dict[str, Any], pipeline_version: str) -> None:
    manifest = output_dir / "scan.json"
    if manifest.exists():
        recorded = json.loads(manifest.read_text(encoding="utf-8"))
        found = {key: recorded.get(key) for key in definition}
        if found != definition:
            changed = sorted(key for key in definition if found[key] != definition[key])
            raise ScanError(
                f"{output_dir} holds another scan (changed: {', '.join(changed)}); "
                "use a new output directory"
            )
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json_atomic(
        manifest,
        {
            **definition,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "pipeline_version": pipeline_version,
        },
    )


def _done(output_dir: Path, part: str) -> bool:
    record = output_dir / f"{part}.json"
    data = output_dir / f"{part}.parquet"
    if not record.exists():
        return False
    entry = json.loads(record.read_text(encoding="utf-8"))
    if not data.exists() or sha256_file(data) != entry.get("output_sha256"):
        raise ScanError(f"{data} does not match its record {record}; remove both to redo the file")
    return True


def scan_turkish(
    client: CommonCrawlClient,
    crawl: str,
    output_dir: Path,
    *,
    subset: str = "warc",
    workers: int = 4,
    limit: int | None = None,
    time_budget: float | None = None,
) -> ScanResult:
    """Scan a crawl's URL index for the pilot's universe, resuming where an earlier call stopped.

    ``limit`` scans at most that many more files in this call; ``time_budget`` (seconds) starts no
    new file after it has run out, so that long scans can be split into parts of bounded length.
    When every file is done, ``summary.json`` and ``domains.parquet`` are written.
    """
    if workers < 1:
        raise ValueError("workers must be at least 1")
    version = get_pipeline_version()
    paths = index_files(client, crawl, subset)
    _check_manifest(output_dir, _definition(crawl, subset, paths), version)
    for stale in output_dir.glob("*.partial"):
        stale.unlink()
    todo = [path for path in paths if not _done(output_dir, part_name(path))]
    if limit is not None:
        todo = todo[:limit]
    deadline = None if time_budget is None else time.monotonic() + time_budget

    def one(path: str) -> None:
        if deadline is not None and time.monotonic() > deadline:
            return
        part = part_name(path)
        record = scan_file(client, path, output_dir / f"{part}.parquet", pipeline_version=version)
        write_json_atomic(output_dir / f"{part}.json", record)
        logger.info(
            "index file scanned",
            extra={"part": part, **record["counts"], "seconds": record["seconds"]},
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for _ in pool.map(one, todo):
            pass
    done = sum(1 for path in paths if (output_dir / f"{part_name(path)}.json").exists())
    record = None
    if done == len(paths):
        record = summarize(output_dir, crawl, subset, paths, pipeline_version=version)
    return ScanResult(output_dir, done, len(paths), record)


def summarize(
    output_dir: Path,
    crawl: str,
    subset: str,
    paths: Iterable[str],
    *,
    pipeline_version: str | None = None,
) -> dict[str, Any]:
    """Add up the per-file records into ``summary.json`` and count pages and bytes per
    registered domain into ``domains.parquet``. The summary lists the code versions the files'
    records name (``part_versions``)."""
    totals: Counter[str] = Counter()
    transfer: Counter[str] = Counter()
    versions: Counter[str] = Counter()
    parts = [part_name(path) for path in paths]
    tables = []
    for part in parts:
        entry = json.loads((output_dir / f"{part}.json").read_text(encoding="utf-8"))
        totals.update(entry["counts"])
        versions[entry["pipeline_version"]] += 1
        transfer.update({"bytes_read": entry["bytes_read"], "requests": entry["requests"]})
        table = pq.read_table(
            output_dir / f"{part}.parquet",
            columns=["url_host_registered_domain", "warc_record_length", "content_truncated"],
        )
        truncated = pc.invert(pc.is_null(table["content_truncated"]))
        table = table.append_column("truncated", pc.cast(truncated, pa.int64()))
        tables.append(
            table.group_by("url_host_registered_domain").aggregate(
                [
                    ("warc_record_length", "count"),
                    ("warc_record_length", "sum"),
                    ("truncated", "sum"),
                ]
            )
        )
    merged = pa.concat_tables(tables).group_by("url_host_registered_domain")
    domains = merged.aggregate(
        [
            ("warc_record_length_count", "sum"),
            ("warc_record_length_sum", "sum"),
            ("truncated_sum", "sum"),
        ]
    ).rename_columns(["url_host_registered_domain", "pages", "warc_bytes", "truncated"])
    domains = domains.sort_by(
        [("pages", "descending"), ("url_host_registered_domain", "ascending")]
    )
    pq.write_table(domains, output_dir / "domains.parquet", compression="zstd")
    record = {
        "crawl": crawl,
        "subset": subset,
        "files": len(parts),
        "counts": {name: totals[name] for name in COUNT_NAMES},
        "domains": domains.num_rows,
        "bytes_read": transfer["bytes_read"],
        "requests": transfer["requests"],
        "part_versions": dict(sorted(versions.items())),
        "summarized_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "pipeline_version": pipeline_version or get_pipeline_version(),
    }
    write_json_atomic(output_dir / "summary.json", record)
    return record
