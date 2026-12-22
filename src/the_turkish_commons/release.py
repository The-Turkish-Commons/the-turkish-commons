"""Build a release from the processed documents of one version (``docs/release.md``).

``build_release`` reads every Parquet file under ``<processed>/<subset>/<source_id>/``
(``the_turkish_commons.layout``) twice:

1. It checks that every file has the schema this code writes (``SCHEMA_VERSION``) and that
   each document is in its place, the folder of its ``source_id`` under the subset of its
   license, and stops before writing anything if one is not. It puts
   the ``# <title>`` heading on each text (``core.release.titled_text``) and keeps, for
   each distinct text, the copy that sorts first by ``keep_order``.
2. It computes a MinHash signature of each kept text of at least 50 words
   (``core.minhash``, phase 3 plan §8) and clusters the texts that share an LSH band. In each
   cluster the copy that sorts first by ``near_duplicate_order`` stays; the others are
   ``near_duplicate``. A source named in ``exempt_sources`` keeps its own near-duplicates
   (texts of one template, plan §8.1); against other sources it is still checked. With a
   ``negative_index`` (``build_negative_index``), a web document whose signature shares a band
   with a text v0.1 left out on purpose is ``matches_excluded_text`` (plan §8.3).
3. It writes the kept documents, with their titled texts, to
   ``<output>/<subset>/<source_id>/<same file name>``; a file with no document left is
   not written. Every other document is left out and recorded in
   ``<output>/rejections/<reason>.jsonl.gz`` (ID, source, the kept copy's ID or the excluded
   text's label; never the text).

The release is written to ``<output>.partial`` and renamed when complete. It also
gets ``release.json`` (inputs and outputs with SHA-256, counts per subset and source)
and ``README.md``, the dataset card (``the_turkish_commons.card``). Counts per source include the
documents marked as translations (``is_translation``) and, for web documents, the accepted
domains they come from.
"""

from __future__ import annotations

import contextlib
import gzip
import json
import logging
import sqlite3
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from the_turkish_commons.baseline import BaselineMatch, find_match
from the_turkish_commons.card import dataset_card
from the_turkish_commons.core.domains import DomainReviews
from the_turkish_commons.core.licenses import license_rule
from the_turkish_commons.core.minhash import BANDS, band_hashes, cluster, signature
from the_turkish_commons.core.release import (
    COMMONCRAWL_SOURCES,
    WEB_SOURCES,
    keep_order,
    near_duplicate_order,
    text_key,
    titled_text,
)
from the_turkish_commons.layout import LayoutError, parquet_files, source_of, subset_of
from the_turkish_commons.provenance import get_pipeline_version, sha256_file, write_json_atomic
from the_turkish_commons.schema import ARROW_SCHEMA, SCHEMA_VERSION

log = logging.getLogger(__name__)

BATCH_ROWS = 10_000
RELEASE_STEP = "release"
DUPLICATE_REASON = "exact_duplicate"
NEAR_DUPLICATE_REASON = "near_duplicate"
EXCLUDED_REASON = "matches_excluded_text"
NOT_APPROVED_REASON = "not_approved"
BASELINE_REASONS = ("baseline_id", "baseline_exact", "baseline_near")
REVIEW_SHARE = 0.10
"""A source that loses more than this share of its documents to near-duplicates gets 20 of
its clusters listed for a hand check (plan §8.1)."""
REVIEW_CLUSTERS = 20


class ReleaseError(RuntimeError):
    """The release cannot be built: no input, a file or document out of its place, or an
    existing output."""


@dataclass(frozen=True)
class ReleaseResult:
    output_dir: Path
    record: dict[str, Any]


def build_release(
    processed_dir: Path,
    output_dir: Path,
    *,
    name: str,
    near_duplicates: bool = True,
    exempt_sources: frozenset[str] = frozenset(),
    negative_index: Path | None = None,
    domains: DomainReviews | None = None,
    parent_index: sqlite3.Connection | None = None,
) -> ReleaseResult:
    """Title, deduplicate and copy the processed documents into a release directory."""
    inputs = _inputs(processed_dir)
    partial = output_dir.with_name(output_dir.name + ".partial")
    for path in (output_dir, partial):
        if path.exists():
            raise ReleaseError(f"{path} already exists; remove it or choose another output")

    keepers: dict[bytes, tuple[int, str]] = {}
    withdrawn: dict[str, str] = {}
    """Web documents no accepted review covers any more: ``id -> registered domain``."""
    parent_matches: dict[str, BaselineMatch] = {}
    incoming_ids: set[str] = set()
    for path in inputs:
        columns = ["id", "title", "text", "rights_basis", "source_id", "license", "url", "snapshot"]
        for row in _rows(path, columns):
            _check_place(path, row)
            if parent_index is not None:
                if row["id"] in incoming_ids:
                    raise ReleaseError(f"repeated incoming document ID: {row['id']}")
                incoming_ids.add(row["id"])
            if row["source_id"] in COMMONCRAWL_SOURCES:
                if domains is None:
                    raise ReleaseError(
                        f"{path}: web documents need the domain review records (--domains)"
                    )
                if domains.allows(row["url"], row["snapshot"]) is None:
                    review = domains.for_url(row["url"])
                    withdrawn[row["id"]] = review.domain if review is not None else ""
                    continue
            text = titled_text(row["title"], row["text"])
            if parent_index is not None:
                match = find_match(
                    parent_index,
                    doc_id=row["id"],
                    source=row["source_id"],
                    text=text,
                    exempt_sources=exempt_sources,
                )
                if match is not None:
                    parent_matches[row["id"]] = match
                    continue
            key = text_key(text)
            order = keep_order(row["rights_basis"], row["id"])
            if key not in keepers or order < keepers[key]:
                keepers[key] = order
    log.info(
        "texts read",
        extra={"files": len(inputs), "distinct": len(keepers), "not_approved": len(withdrawn)},
    )
    dropped, clusters = _near_duplicates(
        inputs, keepers, near_duplicates, exempt_sources, negative_index
    )

    baseline_counts: Counter[str] = Counter()
    counts: Counter[tuple[str, str, str]] = Counter()
    characters: Counter[tuple[str, str]] = Counter()
    flags: Counter[tuple[str, str]] = Counter()
    web_domains: Counter[str] = Counter()
    snapshots: dict[tuple[str, str], set[str]] = {}
    written: set[bytes] = set()
    outputs = []
    (partial / "rejections").mkdir(parents=True)
    with contextlib.ExitStack() as stack:
        rejection_files = {
            reason: stack.enter_context(
                gzip.open(partial / "rejections" / f"{reason}.jsonl.gz", "wt")
            )
            for reason in (
                DUPLICATE_REASON,
                NEAR_DUPLICATE_REASON,
                EXCLUDED_REASON,
                NOT_APPROVED_REASON,
                *(BASELINE_REASONS if parent_index is not None else ()),
            )
        }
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
                        if row["id"] in withdrawn:
                            reason, detail = NOT_APPROVED_REASON, withdrawn[row["id"]]
                            counter = "not_approved"
                        elif row["id"] in parent_matches:
                            parent_match = parent_matches[row["id"]]
                            reason, detail = parent_match.reason, parent_match.document_id
                            counter = (
                                "near_duplicates" if reason == "baseline_near" else "duplicates"
                            )
                            baseline_counts[reason] += 1
                            if reason == "baseline_near":
                                sample = clusters.setdefault(source, [])
                                if len(sample) < REVIEW_CLUSTERS:
                                    sample.append([detail, row["id"]])
                        elif key in written or row["id"] != keepers[key][1]:
                            reason, detail = DUPLICATE_REASON, keepers[key][1]
                            counter = "duplicates"
                        elif row["id"] in dropped:
                            reason, detail = dropped[row["id"]]
                            counter = (
                                "near_duplicates" if reason == NEAR_DUPLICATE_REASON else "excluded"
                            )
                        else:
                            reason = ""
                        if reason:
                            counts[(subset, source, counter)] += 1
                            record = {
                                "id": row["id"],
                                "source_id": source,
                                "step": RELEASE_STEP,
                                "reason": reason,
                                "detail": detail,
                            }
                            rejection_files[reason].write(
                                json.dumps(record, ensure_ascii=False) + "\n"
                            )
                            continue
                        written.add(key)
                        row["text"] = text
                        kept.append(row)
                        snapshots.setdefault((subset, source), set()).add(row["snapshot"])
                        counts[(subset, source, "documents")] += 1
                        counts[(subset, source, "lid_scored")] += row["lid_score"] is not None
                        counts[(subset, source, "translations")] += row["is_translation"] is True
                        if source in COMMONCRAWL_SOURCES and domains is not None:
                            review = domains.allows(row["url"], row["snapshot"])
                            if review is not None:
                                web_domains[review.domain] += 1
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
        "web_domains": _web_domains(domains, web_domains),
        "near_duplicates": {
            "enabled": near_duplicates,
            "exempt_sources": sorted(exempt_sources),
            "negative_index": None
            if negative_index is None
            else {"path": str(negative_index), "sha256": sha256_file(negative_index)},
            "review": _review_needed(counts, clusters),
        },
    }
    if parent_index is not None:
        record["baseline_matches"] = dict(sorted(baseline_counts.items()))
    write_json_atomic(partial / "release.json", record)
    (partial / "README.md").write_text(dataset_card(record), encoding="utf-8")
    partial.rename(output_dir)
    return ReleaseResult(output_dir, record)


def _web_domains(domains: DomainReviews | None, documents: Counter[str]) -> list[dict[str, Any]]:
    """The accepted domain reviews the release's web documents come from, for the card."""
    if domains is None:
        return []
    found = []
    for domain, count in sorted(documents.items()):
        review = domains.get(domain)
        assert review is not None and review.approved is not None
        found.append(
            {
                "domain": domain,
                "hosts": list(review.hosts),
                "include_paths": list(review.include_paths),
                "exclude_paths": list(review.exclude_paths),
                "license": review.license,
                "owner": review.owner,
                "attribution": review.attribution,
                "crawl": review.crawl,
                "reviewed": review.reviewed.isoformat(),
                "approved": review.approved.isoformat(),
                "documents": count,
            }
        )
    return found


def _near_duplicates(
    inputs: list[Path],
    keepers: dict[bytes, tuple[int, str]],
    enabled: bool,
    exempt_sources: frozenset[str],
    negative_index: Path | None,
) -> tuple[dict[str, tuple[str, str]], dict[str, list[list[str]]]]:
    """Documents to leave out, ``id -> (reason, detail)``, and each source's near-duplicate
    clusters (lists of IDs, the kept one first)."""
    excluded = load_negative_index(negative_index) if negative_index is not None else None
    if not enabled and excluded is None:
        return {}, {}
    kept_ids = {doc_id for _order, doc_id in keepers.values()}
    ids: list[str] = []
    sources: list[str] = []
    orders: list[tuple[int, int, str]] = []
    rows_of_bands: list[np.ndarray] = []
    dropped: dict[str, tuple[str, str]] = {}
    for path in inputs:
        columns = ["id", "title", "text", "rights_basis", "source_id"]
        for row in _rows(path, columns):
            if row["id"] not in kept_ids:
                continue
            found = signature(titled_text(row["title"], row["text"]))
            if found is None:
                continue
            bands = band_hashes(found)
            if excluded is not None and row["source_id"] in WEB_SOURCES:
                label = _excluded_label(bands, excluded)
                if label is not None:
                    dropped[row["id"]] = (EXCLUDED_REASON, label)
                    continue
            if enabled:
                ids.append(row["id"])
                sources.append(row["source_id"])
                orders.append(
                    near_duplicate_order(row["rights_basis"], row["source_id"], row["id"])
                )
                rows_of_bands.append(bands)
    clusters: dict[str, list[list[str]]] = {}
    if not ids:
        return dropped, clusters
    found_clusters = cluster(np.vstack(rows_of_bands), sources, exempt_sources)
    members: dict[int, list[int]] = {}
    for item in range(len(ids)):
        members.setdefault(found_clusters.find(item), []).append(item)
    for group in members.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda item: orders[item])
        kept = ids[group[0]]
        for item in group[1:]:
            dropped[ids[item]] = (NEAR_DUPLICATE_REASON, kept)
        for source in {sources[item] for item in group[1:]}:
            clusters.setdefault(source, []).append([ids[item] for item in group])
    log.info("near duplicates", extra={"signatures": len(ids), "dropped": len(dropped)})
    return dropped, clusters


def _review_needed(
    counts: Counter[tuple[str, str, str]], clusters: dict[str, list[list[str]]]
) -> list[dict[str, Any]]:
    """Sources that lost more than ``REVIEW_SHARE`` of their documents to near-duplicates,
    with the first ``REVIEW_CLUSTERS`` of their clusters to check by hand (plan §8.1)."""
    review = []
    for source in sorted({source for _subset, source, _name in counts}):
        documents_in = sum(
            v for (_s, src, n), v in counts.items() if src == source and n == "documents_in"
        )
        lost = sum(
            v for (_s, src, n), v in counts.items() if src == source and n == "near_duplicates"
        )
        if documents_in and lost / documents_in > REVIEW_SHARE:
            review.append(
                {
                    "source_id": source,
                    "documents_in": documents_in,
                    "near_duplicates": lost,
                    "clusters": sorted(clusters.get(source, []))[:REVIEW_CLUSTERS],
                }
            )
    return review


# -- negative index (plan §8.3) --------------------------------------------------------------

NEGATIVE_SCHEMA = pa.schema(
    [pa.field("label", pa.string(), nullable=False), pa.field("bands", pa.list_(pa.uint64()))]
)


def build_negative_index(inputs: list[tuple[str, Path]], output: Path) -> dict[str, Any]:
    """Write the band hashes of texts that v0.1 left out on purpose, by label, to ``output``.

    Each input is ``(label, path)``: a Parquet or JSONL(.gz) file with a ``text`` field (and
    ``title`` if any). Only hashes are written, never text; the file is a private working
    file, not published."""
    if output.exists():
        raise ReleaseError(f"{output} already exists")
    rows: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for label, path in inputs:
        for record in _texts(path):
            found = signature(titled_text(record.get("title"), record["text"]))
            counts[f"{label}:read"] += 1
            if found is None:
                continue
            counts[f"{label}:signed"] += 1
            rows.append({"label": label, "bands": band_hashes(found).tolist()})
    output.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=NEGATIVE_SCHEMA), output)
    return {"output": str(output), "sha256": sha256_file(output), "counts": dict(counts)}


def _texts(path: Path) -> Iterator[dict[str, Any]]:
    if path.suffix == ".parquet":
        yield from _rows_any(path)
        return
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _rows_any(path: Path) -> Iterator[dict[str, Any]]:
    names = pq.read_schema(path).names
    columns = [name for name in ("title", "text") if name in names]
    for batch in pq.ParquetFile(path).iter_batches(batch_size=BATCH_ROWS, columns=columns):
        yield from batch.to_pylist()


def load_negative_index(path: Path) -> list[dict[int, str]]:
    """For each band, its hashes in the index and the label of the first text with each."""
    table = pq.read_table(path)
    if not table.schema.equals(NEGATIVE_SCHEMA):
        raise ReleaseError(f"{path} is not a negative index")
    bands: list[dict[int, str]] = [{} for _ in range(BANDS)]
    for row in table.to_pylist():
        for band, value in enumerate(row["bands"]):
            bands[band].setdefault(value, row["label"])
    return bands


def _excluded_label(bands: np.ndarray, excluded: list[dict[int, str]]) -> str | None:
    for band, value in enumerate(bands.tolist()):
        label = excluded[band].get(value)
        if label is not None:
            return label
    return None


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
            "near_duplicates": counts[(subset, source, "near_duplicates")],
            "excluded": counts[(subset, source, "excluded")],
            "not_approved": counts[(subset, source, "not_approved")],
            "documents": counts[(subset, source, "documents")],
            "translations": counts[(subset, source, "translations")],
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
                "near_duplicates": 0,
                "excluded": 0,
                "not_approved": 0,
                "documents": 0,
                "translations": 0,
                "lid_scored": 0,
                "words": 0,
                "characters": 0,
            },
        )
        entry[name] += value
    for (subset, _source), value in characters.items():
        subsets[subset]["characters"] += value
    return subsets
