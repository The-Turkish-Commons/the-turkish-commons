"""Review samples: documents to read by hand before a release (``docs/review.md``).

``build_review_sample`` reads every Parquet file under ``<processed>/<subset>/<source_id>/``
(a processed version or a release) and picks, for each source:

- a random sample of ``size`` documents, for the hand check of the phase 2 plan
  (about 30 documents per source);
- for each quality flag (``non_latin_paragraph``, ``ascii_turkish``, ...), up to
  ``size`` of the documents that carry it, to set the flag thresholds.

The choice is deterministic and does not depend on file order or worker count: a
document's place is the SHA-256 of the seed and its ID, and the documents with the
smallest values are taken. A different seed gives a different sample.

Each sample is written as one Markdown file to read and annotate, and
``sample.json`` lists the chosen IDs with the counts they were drawn from.
"""

from __future__ import annotations

import hashlib
import heapq
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from the_turkish_commons.layout import LayoutError, parquet_files
from the_turkish_commons.provenance import write_json_atomic

BATCH_ROWS = 10_000
DEFAULT_SIZE = 30
DEFAULT_MAX_CHARS = 4_000
COLUMNS = [
    "id",
    "source_id",
    "title",
    "url",
    "doc_type",
    "license",
    "lid_score",
    "non_latin_ratio",
    "quality_flags",
    "text",
]
_SUMMARY_COLUMNS = ["id", "source_id", "quality_flags"]


class ReviewError(RuntimeError):
    """No input, a bad size, or an existing output directory."""


@dataclass(frozen=True)
class ReviewResult:
    output_dir: Path
    record: dict[str, Any]


def sample_key(seed: str, doc_id: str) -> bytes:
    """A document's place in the sample for ``seed``: smaller values are taken first."""
    return hashlib.sha256(f"{seed}\0{doc_id}".encode()).digest()


class _Smallest:
    """The ``size`` IDs with the smallest sample keys seen so far."""

    def __init__(self, size: int) -> None:
        self.size = size
        self._heap: list[tuple[bytes, str]] = []  # negated keys: a max-heap

    def offer(self, key: bytes, doc_id: str) -> None:
        item = (bytes(255 - byte for byte in key), doc_id)
        if len(self._heap) < self.size:
            heapq.heappush(self._heap, item)
        elif item > self._heap[0]:
            heapq.heapreplace(self._heap, item)

    def ids(self) -> list[str]:
        """The chosen IDs, in sample order."""
        return [doc_id for _key, doc_id in sorted(self._heap, reverse=True)]


def build_review_sample(
    processed_dir: Path,
    output_dir: Path,
    *,
    size: int = DEFAULT_SIZE,
    seed: str = "0",
    max_chars: int = DEFAULT_MAX_CHARS,
) -> ReviewResult:
    """Pick and write the review samples of every source in ``processed_dir``."""
    if size < 1:
        raise ReviewError("the sample size must be at least 1")
    inputs = _inputs(processed_dir)
    if output_dir.exists():
        raise ReviewError(f"{output_dir} already exists; remove it or choose another output")

    documents: Counter[str] = Counter()
    flagged: Counter[tuple[str, str]] = Counter()
    random: dict[str, _Smallest] = defaultdict(lambda: _Smallest(size))
    by_flag: dict[tuple[str, str], _Smallest] = defaultdict(lambda: _Smallest(size))
    for row in _rows(inputs, _SUMMARY_COLUMNS):
        source, doc_id = row["source_id"], row["id"]
        key = sample_key(seed, doc_id)
        documents[source] += 1
        random[source].offer(key, doc_id)
        for flag in sorted(set(row["quality_flags"] or [])):
            flagged[(source, flag)] += 1
            by_flag[(source, flag)].offer(key, doc_id)

    samples: list[tuple[str, str | None, list[str]]] = [
        (source, None, random[source].ids()) for source in sorted(random)
    ]
    samples += [(source, flag, by_flag[(source, flag)].ids()) for source, flag in sorted(by_flag)]
    wanted = {doc_id for _source, _flag, ids in samples for doc_id in ids}
    rows = {row["id"]: row for row in _rows(inputs, COLUMNS) if row["id"] in wanted}

    partial = output_dir.with_name(output_dir.name + ".partial")
    if partial.exists():
        raise ReviewError(f"{partial} already exists; remove it or choose another output")
    partial.mkdir(parents=True)
    entries = []
    for source, flag, ids in samples:
        name = f"{source}.md" if flag is None else f"{source}.{flag}.md"
        total = documents[source] if flag is None else flagged[(source, flag)]
        heading = f"{source}: random sample" if flag is None else f"{source}: flagged {flag}"
        lines = _markdown(heading, total, [rows[doc_id] for doc_id in ids], max_chars)
        (partial / name).write_text("\n".join(lines), encoding="utf-8")
        entries.append(
            {"source_id": source, "flag": flag, "file": name, "drawn_from": total, "ids": ids}
        )
    record = {
        "input": str(processed_dir),
        "seed": seed,
        "size": size,
        "documents": dict(sorted(documents.items())),
        "samples": entries,
    }
    write_json_atomic(partial / "sample.json", record)
    partial.rename(output_dir)
    return ReviewResult(output_dir, record)


def _markdown(heading: str, total: int, rows: list[dict[str, Any]], max_chars: int) -> list[str]:
    lines = [f"# {heading}", "", f"{len(rows)} of {total} documents.", ""]
    for number, row in enumerate(rows, 1):
        lines += [f"## {number}. {row['title'] or row['id']}", ""]
        lines += [f"- {name}: {value}" for name, value in _fields(row)]
        text = row["text"]
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n[... {len(row['text']) - max_chars} more characters]"
        fence = "~" * max(4, _longest_run(text, "~") + 1)
        lines += ["", fence, text, fence, ""]
    return lines


def _fields(row: dict[str, Any]) -> Iterator[tuple[str, str]]:
    yield "id", row["id"]
    yield "url", row["url"]
    if row["doc_type"]:
        yield "doc_type", row["doc_type"]
    yield "license", row["license"]
    if row["lid_score"] is not None:
        yield "lid_score", f"{row['lid_score']:.3f}"
    yield "non_latin_ratio", f"{row['non_latin_ratio']:.3f}"
    if row["quality_flags"]:
        yield "quality_flags", ", ".join(row["quality_flags"])
    yield "verdict", ""


def _longest_run(text: str, char: str) -> int:
    longest = current = 0
    for letter in text:
        current = current + 1 if letter == char else 0
        longest = max(longest, current)
    return longest


def _inputs(processed_dir: Path) -> list[Path]:
    if not processed_dir.is_dir():
        raise ReviewError(f"{processed_dir} is not a directory")
    try:
        inputs = parquet_files(processed_dir)
    except LayoutError as error:
        raise ReviewError(str(error)) from error
    if not inputs:
        raise ReviewError(f"no Parquet files under {processed_dir}/<subset>/<source_id>/")
    return inputs


def _rows(paths: Iterable[Path], columns: list[str]) -> Iterator[dict[str, Any]]:
    for path in paths:
        for batch in pq.ParquetFile(path).iter_batches(batch_size=BATCH_ROWS, columns=columns):
            yield from batch.to_pylist()
