"""The pilot's random sample of the Turkish scan (phase 3 plan §5.2, decision F3-1).

``draw_sample`` takes a simple random sample without replacement of the universe rows a finished
``ttc cc-index`` scan kept. The seed is the SHA-256 of the crawl's ID, fixed before any result is
seen; each row's place is the SHA-256 of the seed, the WARC file name and the record's offset
(a record's unique address), and the rows with the smallest values are taken. The same scan and
size always give the same sample, whatever the order of the files.

The sampling unit is the index row (a WARC record): a URL fetched twice in one crawl has two
rows.
"""

from __future__ import annotations

import hashlib
import heapq
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from the_turkish_commons.commoncrawl.index import OUTPUT_SCHEMA, ScanError, part_name
from the_turkish_commons.provenance import get_pipeline_version, sha256_file, write_json_atomic

SAMPLE_SCHEMA = pa.schema(
    [
        pa.field("sample_rank", pa.int32(), nullable=False),
        pa.field("sample_key", pa.string(), nullable=False),
        pa.field("index_part", pa.string(), nullable=False),
        *OUTPUT_SCHEMA,
    ]
)


def sample_seed(crawl: str) -> str:
    """The seed of a crawl's sample: the hex SHA-256 of its ID."""
    return hashlib.sha256(crawl.encode("utf-8")).hexdigest()


def sample_key(seed: str, filename: str, offset: int) -> str:
    """A row's place in the random order: the hex SHA-256 of seed, file name and offset."""
    return hashlib.sha256(f"{seed}\x1f{filename}\x1f{offset}".encode()).hexdigest()


def _keys(scan_dir: Path, parts: list[str], seed: str) -> Iterator[tuple[str, str, int]]:
    for part in parts:
        table = pq.read_table(
            scan_dir / f"{part}.parquet", columns=["warc_filename", "warc_record_offset"]
        )
        names = table["warc_filename"].to_pylist()
        offsets = table["warc_record_offset"].to_pylist()
        for row, (name, offset) in enumerate(zip(names, offsets, strict=True)):
            yield sample_key(seed, name, offset), part, row


def draw_sample(scan_dir: Path, output_dir: Path, size: int) -> dict[str, Any]:
    """Draw ``size`` rows from a finished scan into ``output_dir/sample.parquet`` (ordered by
    their place) with a record, ``sample.json``."""
    if size < 1:
        raise ValueError("size must be at least 1")
    summary_path = scan_dir / "summary.json"
    if not summary_path.exists():
        raise ScanError(f"{scan_dir} is not a finished scan (no summary.json)")
    if (output_dir / "sample.json").exists():
        raise FileExistsError(f"{output_dir} already holds a sample")
    scan = json.loads((scan_dir / "scan.json").read_text(encoding="utf-8"))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    crawl = scan["crawl"]
    parts = [part_name(path) for path in scan["index_files"]]
    universe = summary["counts"]["turkish_primary"]
    seed = sample_seed(crawl)
    chosen = heapq.nsmallest(size, _keys(scan_dir, parts, seed))
    if len(chosen) < min(size, universe):
        raise ScanError(f"read {len(chosen)} rows, but the scan's universe is {universe}")
    by_part: dict[str, list[tuple[int, int, str]]] = {}
    for place, (key, part, row) in enumerate(chosen, 1):
        by_part.setdefault(part, []).append((row, place, key))
    rows: list[dict[str, Any]] = []
    for part, entries in sorted(by_part.items()):
        entries.sort()
        table = pq.read_table(scan_dir / f"{part}.parquet").take(
            pa.array([row for row, _, _ in entries], pa.int64())
        )
        for (_, place, key), values in zip(entries, table.to_pylist(), strict=True):
            rows.append({"sample_rank": place, "sample_key": key, "index_part": part, **values})
    rows.sort(key=lambda entry: entry["sample_rank"])
    output_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SAMPLE_SCHEMA), output_dir / "sample.parquet")
    record = {
        "crawl": crawl,
        "seed": seed,
        "seed_rule": "sha256(crawl ID); row key sha256(seed \\x1f warc_filename \\x1f offset)",
        "size": len(rows),
        "universe": universe,
        "scan_dir": str(scan_dir),
        "scan_summary_sha256": sha256_file(summary_path),
        "sample_sha256": sha256_file(output_dir / "sample.parquet"),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "pipeline_version": get_pipeline_version(),
    }
    write_json_atomic(output_dir / "sample.json", record)
    return record
