"""Build a release from the processed documents of one version (``docs/release.md``).

``build_release`` reads every Parquet file under ``<processed>/<subset>/<source_id>/``
(``the_turkish_commons.layout``) twice:

1. It checks that every file has the schema this code writes (``SCHEMA_VERSION``) and that
   each document is in its place, the folder of its ``source_id`` under the subset of its
   license, and stops before writing anything if one is not. It puts
   the ``# <title>`` heading on each text (``core.release.titled_text``) and keeps, for
   each distinct text, the copy that sorts first by ``keep_order``.
2. It writes the kept documents, with their titled texts, to
   ``<output>/<subset>/<source_id>/<same file name>``; a file with no document left is
   not written. Every other copy is left out and recorded in
   ``<output>/rejections/exact_duplicate.jsonl.gz`` (ID, source, the kept copy's ID;
   never the text).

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
from the_turkish_commons.core.licenses import license_rule
from the_turkish_commons.core.release import keep_order, text_key, titled_text
from the_turkish_commons.layout import LayoutError, parquet_files, source_of, subset_of
from the_turkish_commons.provenance import get_pipeline_version, sha256_file, write_json_atomic
from the_turkish_commons.schema import ARROW_SCHEMA, SCHEMA_VERSION

log = logging.getLogger(__name__)

BATCH_ROWS = 10_000
RELEASE_STEP = "release"
DUPLICATE_REASON = "exact_duplicate"


class ReleaseError(RuntimeError):
    """The release cannot be built: no input, a file or document out of its place, or an
    existing output."""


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
        columns = ["id", "title", "text", "rights_basis", "source_id", "license"]
        for row in _rows(path, columns):
            _check_place(path, row)
            key = text_key(titled_text(row["title"], row["text"]))
            order = keep_order(row["rights_basis"], row["id"])
            if key not in keepers or order < keepers[key]:
                keepers[key] = order
    log.info("texts read", extra={"files": len(inputs), "distinct": len(keepers)})

    counts: Counter[tuple[str, str, str]] = Counter()
    characters: Counter[tuple[str, str]] = Counter()
    flags: Counter[tuple[str, str]] = Counter()
    snapshots: dict[tuple[str, str], set[str]] = {}
    written: set[bytes] = set()
    outputs = []
    (partial / "rejections").mkdir(parents=True)
    with gzip.open(partial / "rejections" / f"{DUPLICATE_REASON}.jsonl.gz", "wt") as rejections:
        for path in inputs:
            subset = subset_of(path)
            target = partial / subset / source_of(path) / path.name
            schema = pq.ParquetFile(path).schema_arrow
            kept_rows = 0
            writer: pq.ParquetWriter | None = None
            try:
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
                        snapshots.setdefault((subset, source), set()).add(row["snapshot"])
                        counts[(subset, source, "documents")] += 1
                        counts[(subset, source, "lid_scored")] += row["lid_score"] is not None
                        for flag in row["quality_flags"] or []:
                            flags[(source, flag)] += 1
                        characters[(subset, source)] += len(text)
                        counts[(subset, source, "words")] += len(text.split())
                    if kept:
                        if writer is None:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            writer = pq.ParquetWriter(target, schema)
                        writer.write_table(pa.Table.from_pylist(kept, schema=schema))
                    kept_rows += len(kept)
            finally:
                if writer is not None:
                    writer.close()
            if writer is None:
                # Every document of the file was a copy: an empty file is not written.
                log.info("no documents left", extra={"input": str(path.relative_to(processed_dir))})
                continue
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
        "sources": _source_counts(counts, characters, snapshots),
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
    try:
        inputs = parquet_files(processed_dir)
    except LayoutError as error:
        raise ReleaseError(str(error)) from error
    if not inputs:
        raise ReleaseError(f"no Parquet files under {processed_dir}/<subset>/<source_id>/")
    for path in inputs:
        _check_schema(path)
    return inputs


def _check_schema(path: Path) -> None:
    """A release holds documents of the schema version this code writes, and no other."""
    schema = pq.read_schema(path)
    found = (schema.metadata or {}).get(b"ttc_schema_version", b"").decode() or "unknown"
    if found != SCHEMA_VERSION:
        raise ReleaseError(
            f"{path}: schema {found}, but this code releases schema {SCHEMA_VERSION}; "
            "build the release with the code that wrote the processed files"
        )
    if not schema.remove_metadata().equals(ARROW_SCHEMA.remove_metadata()):
        raise ReleaseError(f"{path}: its columns are not those of schema {SCHEMA_VERSION}")


def _check_place(path: Path, row: dict[str, Any]) -> None:
    """A document must be in the folder of its source, under the subset of its license."""
    folder = source_of(path)
    if row["source_id"] != folder:
        raise ReleaseError(
            f"{path}: document {row['id']} has source_id {row['source_id']!r}, "
            f"but is in the folder of {folder!r}"
        )
    rule = license_rule(row["license"])
    subset = subset_of(path)
    if rule is None or rule.subset.value != subset:
        belongs = f"belongs in {rule.subset.value!r}" if rule else "is not allowed"
        raise ReleaseError(
            f"{path}: document {row['id']} has license {row['license']!r}, which {belongs}, "
            f"but is in {subset!r}"
        )


def _rows(path: Path, columns: list[str]) -> Iterator[dict[str, Any]]:
    for batch in pq.ParquetFile(path).iter_batches(batch_size=BATCH_ROWS, columns=columns):
        yield from batch.to_pylist()


def _source_counts(
    counts: Counter[tuple[str, str, str]],
    characters: Counter[tuple[str, str]],
    snapshots: dict[tuple[str, str], set[str]],
) -> list[dict[str, Any]]:
    """One entry per source and subset, with the snapshots its kept documents come from."""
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
            "snapshots": sorted(snapshots.get((subset, source), set())),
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
