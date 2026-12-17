"""Build a release from the processed documents of one version (``docs/release.md``).

``build_release`` reads every Parquet file under ``<processed>/<subset>/`` twice:

1. It puts the ``# <title>`` heading on each text (``core.release.titled_text``) and
   keeps, for each distinct text, the copy that sorts first by ``keep_order``.
2. It writes the kept documents, with their titled texts, to
   ``<output>/<subset>/<same file name>``. Every other copy is left out and
   recorded in ``<output>/rejections/exact_duplicate.jsonl.gz`` (ID, source, the kept
   copy's ID; never the text).

The release is written to ``<output>.partial`` and renamed when complete. It also
gets ``release.json`` (inputs and outputs with SHA-256, counts per subset and source)
and ``README.md``, the dataset card (``the_turkish_commons.card``).
"""

from __future__ import annotations

import gzip
import json
import logging
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from the_turkish_commons.card import dataset_card
from the_turkish_commons.core.licenses import Subset
from the_turkish_commons.core.release import keep_order, text_key, titled_text
from the_turkish_commons.provenance import get_pipeline_version, sha256_file, write_json_atomic
from the_turkish_commons.schema import SCHEMA_VERSION

log = logging.getLogger(__name__)

BATCH_ROWS = 10_000
RELEASE_STEP = "release"
DUPLICATE_REASON = "exact_duplicate"


class ReleaseError(RuntimeError):
    """The release cannot be built: no input, an unknown subset, or an existing output."""


@dataclass(frozen=True)
class ReleaseResult:
    output_dir: Path
    record: dict[str, Any]


def build_release(processed_dir: Path, output_dir: Path, *, name: str) -> ReleaseResult:
    """Title, deduplicate and copy the processed documents into a release directory."""
    inputs = _inputs(processed_dir)
    partial = output_dir.with_name(output_dir.name + ".partial")
    for path in (output_dir, partial):
        if path.exists():
            raise ReleaseError(f"{path} already exists; remove it or choose another output")

    keepers: dict[bytes, tuple[int, str]] = {}
    for path in inputs:
        for row in _rows(path, ["id", "title", "text", "rights_basis"]):
            key = text_key(titled_text(row["title"], row["text"]))
            order = keep_order(row["rights_basis"], row["id"])
            if key not in keepers or order < keepers[key]:
                keepers[key] = order
    log.info("texts read", extra={"files": len(inputs), "distinct": len(keepers)})

    counts: Counter[tuple[str, str, str]] = Counter()
    characters: Counter[tuple[str, str]] = Counter()
    flags: Counter[tuple[str, str]] = Counter()
    written: set[bytes] = set()
    outputs = []
    (partial / "rejections").mkdir(parents=True)
    with gzip.open(partial / "rejections" / f"{DUPLICATE_REASON}.jsonl.gz", "wt") as rejections:
        for path in inputs:
            subset = path.parent.name
            target = partial / subset / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            schema = pq.ParquetFile(path).schema_arrow
            kept_rows = 0
            with pq.ParquetWriter(target, schema) as writer:
                for batch in pq.ParquetFile(path).iter_batches(batch_size=BATCH_ROWS):
                    kept = []
                    for row in batch.to_pylist():
                        source = row["source_id"]
                        counts[(subset, source, "documents_in")] += 1
                        text = titled_text(row["title"], row["text"])
                        key = text_key(text)
                        kept_id = keepers[key][1]
                        if key in written or row["id"] != kept_id:
                            counts[(subset, source, "duplicates")] += 1
                            record = {
                                "id": row["id"],
                                "source_id": source,
                                "step": RELEASE_STEP,
                                "reason": DUPLICATE_REASON,
                                "detail": kept_id,
                            }
                            rejections.write(json.dumps(record, ensure_ascii=False) + "\n")
                            continue
                        written.add(key)
                        row["text"] = text
                        kept.append(row)
                        counts[(subset, source, "documents")] += 1
                        counts[(subset, source, "lid_scored")] += row["lid_score"] is not None
                        for flag in row["quality_flags"] or []:
                            flags[(source, flag)] += 1
                        characters[(subset, source)] += len(text)
                        counts[(subset, source, "words")] += len(text.split())
                    if kept:
                        writer.write_table(pa.Table.from_pylist(kept, schema=schema))
                    kept_rows += len(kept)
            outputs.append(
                {
                    "path": str(target.relative_to(partial)),
                    "documents": kept_rows,
                    "sha256": sha256_file(target),
                }
            )

    record = {
        "name": name,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "pipeline_version": get_pipeline_version(),
        "schema_version": SCHEMA_VERSION,
        "processed_dir": str(processed_dir),
        "inputs": [
            {"path": str(path.relative_to(processed_dir)), "sha256": sha256_file(path)}
            for path in inputs
        ],
        "outputs": outputs,
        "sources": _source_counts(counts, characters),
        "subsets": _subset_counts(counts, characters),
        "quality_flags": [
            {"source_id": source, "flag": flag, "documents": value}
            for (source, flag), value in sorted(flags.items())
        ],
    }
    write_json_atomic(partial / "release.json", record)
    (partial / "README.md").write_text(dataset_card(record), encoding="utf-8")
    partial.rename(output_dir)
    return ReleaseResult(output_dir, record)


def _inputs(processed_dir: Path) -> list[Path]:
    if not processed_dir.is_dir():
        raise ReleaseError(f"{processed_dir} is not a directory")
    inputs = sorted(processed_dir.glob("*/*.parquet"))
    if not inputs:
        raise ReleaseError(f"no Parquet files under {processed_dir}/<subset>/")
    known = {subset.value for subset in Subset}
    unknown = sorted({path.parent.name for path in inputs} - known)
    if unknown:
        raise ReleaseError(f"unknown subsets under {processed_dir}: {', '.join(unknown)}")
    return inputs


def _rows(path: Path, columns: list[str]) -> Iterator[dict[str, Any]]:
    for batch in pq.ParquetFile(path).iter_batches(batch_size=BATCH_ROWS, columns=columns):
        yield from batch.to_pylist()


def _source_counts(
    counts: Counter[tuple[str, str, str]], characters: Counter[tuple[str, str]]
) -> list[dict[str, Any]]:
    """One entry per source and subset."""
    pairs = sorted({(subset, source) for subset, source, _name in counts})
    return [
        {
            "source_id": source,
            "subset": subset,
            "documents_in": counts[(subset, source, "documents_in")],
            "duplicates": counts[(subset, source, "duplicates")],
            "documents": counts[(subset, source, "documents")],
            "lid_scored": counts[(subset, source, "lid_scored")],
            "characters": characters[(subset, source)],
            "words": counts[(subset, source, "words")],
        }
        for subset, source in pairs
    ]


def _subset_counts(
    counts: Counter[tuple[str, str, str]], characters: Counter[tuple[str, str]]
) -> dict[str, dict[str, int]]:
    subsets: dict[str, dict[str, int]] = {}
    for (subset, _source, name), value in sorted(counts.items()):
        entry = subsets.setdefault(
            subset,
            {
                "documents_in": 0,
                "duplicates": 0,
                "documents": 0,
                "lid_scored": 0,
                "words": 0,
                "characters": 0,
            },
        )
        entry[name] += value
    for (subset, _source), value in characters.items():
        subsets[subset]["characters"] += value
    return subsets
