"""Verify an immutable parent release and build a resumable private duplicate index.

Published text is indexed verbatim: adding the title heading again would change its
fingerprint. No source downloads, rewriting of parent shards, or publication happens here.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pyarrow.parquet as pq

from the_turkish_commons.core.licenses import Subset, license_rule
from the_turkish_commons.core.minhash import band_hashes, signature
from the_turkish_commons.core.release import text_key
from the_turkish_commons.provenance import sha256_file
from the_turkish_commons.schema import ARROW_SCHEMA, SCHEMA_VERSION

log = logging.getLogger(__name__)
INDEX_VERSION = "1"
BATCH_SIZE = 256
_SHA256 = re.compile(r"[0-9a-f]{64}")
_REVISION = re.compile(r"[0-9a-f]{40}")


class BaselineError(RuntimeError):
    """Parent release or index cannot be trusted."""


@dataclass(frozen=True)
class Shard:
    path: str
    sha256: str
    documents: int


@dataclass(frozen=True)
class Baseline:
    root: Path
    revision: str
    manifest_sha256: str
    name: str
    shards: tuple[Shard, ...]

    @property
    def documents(self) -> int:
        return sum(shard.documents for shard in self.shards)

    def identity(self) -> dict[str, str]:
        return {
            "revision": self.revision,
            "manifest_sha256": self.manifest_sha256,
            "name": self.name,
            "schema": SCHEMA_VERSION,
            "index_version": INDEX_VERSION,
            "documents": str(self.documents),
        }


def verify_baseline(root: Path, *, revision: str, manifest_sha256: str) -> Baseline:
    """Verify a pinned manifest and all corpus shard bytes, schemas and row counts."""
    if not _REVISION.fullmatch(revision) or not _SHA256.fullmatch(manifest_sha256):
        raise BaselineError("expected an immutable commit SHA and manifest SHA-256")
    manifest = root / "release.json"
    if sha256_file(manifest) != manifest_sha256:
        raise BaselineError("parent release.json SHA-256 mismatch")
    try:
        record = json.loads(manifest.read_text(encoding="utf-8"))
        if record["schema_version"] != SCHEMA_VERSION:
            raise BaselineError("parent release uses an incompatible schema")
        name = record["name"]
        if not isinstance(name, str) or not name:
            raise BaselineError("parent release has no name")
        shards = []
        expected_paths: set[str] = set()
        counts: Counter[tuple[str, str]] = Counter()
        for item in record["outputs"]:
            relative = item["path"]
            relpath = PurePosixPath(relative)
            if (
                relpath.is_absolute()
                or len(relpath.parts) != 3
                or ".." in relpath.parts
                or relpath.as_posix() != relative
                or relpath.parts[0] not in {s.value for s in Subset}
                or relpath.suffix != ".parquet"
                or relative in expected_paths
            ):
                raise BaselineError(f"invalid or repeated parent shard: {relative!r}")
            digest, documents = item["sha256"], item["documents"]
            if not _SHA256.fullmatch(digest) or type(documents) is not int or documents <= 0:
                raise BaselineError(f"invalid parent shard record: {relative!r}")
            expected_paths.add(relative)
            counts[(relpath.parts[0], relpath.parts[1])] += documents
            shards.append(Shard(relative, digest, documents))
        if not shards:
            raise BaselineError("parent manifest contains no data shards")
        # Zero-output sources are legitimate.
        source_counts: dict[tuple[str, str], int] = {}
        for entry in record["sources"]:
            key = (entry["subset"], entry["source_id"])
            n = entry["documents"]
            if key in source_counts or type(n) is not int or n < 0:
                raise BaselineError("invalid or repeated parent source count")
            source_counts[key] = n
        if counts != Counter(source_counts):
            raise BaselineError("parent source counts do not match shard counts")
        subset_counts: Counter[str] = Counter()
        for (subset, _), count in counts.items():
            subset_counts[subset] += count
        if subset_counts != Counter(
            {key: entry["documents"] for key, entry in record["subsets"].items()}
        ):
            raise BaselineError("parent subset counts do not match shard counts")
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise BaselineError("invalid parent release manifest") from error

    local = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*.parquet")
        if p.relative_to(root).parts[0] != "provenance"
    }
    if local != expected_paths:
        raise BaselineError("parent data shard paths differ from release.json")
    for shard in sorted(shards, key=lambda s: s.path):
        path = root / shard.path
        if not path.resolve().is_relative_to(root.resolve()):
            raise BaselineError(f"parent shard escapes release directory: {shard.path}")
        if sha256_file(path) != shard.sha256:
            raise BaselineError(f"parent shard SHA-256 mismatch: {shard.path}")
        parquet = pq.ParquetFile(path)
        if (parquet.schema_arrow.metadata or {}).get(
            b"ttc_schema_version"
        ) != SCHEMA_VERSION.encode() or not parquet.schema_arrow.remove_metadata().equals(
            ARROW_SCHEMA.remove_metadata()
        ):
            raise BaselineError(f"parent shard schema mismatch: {shard.path}")
        if parquet.metadata.num_rows != shard.documents:
            raise BaselineError(f"parent shard row count mismatch: {shard.path}")
    return Baseline(
        root, revision, manifest_sha256, name, tuple(sorted(shards, key=lambda s: s.path))
    )


def _metadata(db: sqlite3.Connection) -> dict[str, str]:
    return dict(db.execute("SELECT key, value FROM metadata"))


def _initialize(db: sqlite3.Connection, baseline: Baseline) -> None:
    with db:
        db.execute("BEGIN")
        db.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.executemany("INSERT INTO metadata VALUES (?, ?)", baseline.identity().items())
        db.execute("CREATE TABLE completed(path TEXT PRIMARY KEY, documents INTEGER NOT NULL)")
        db.execute(
            "CREATE TABLE documents(id TEXT PRIMARY KEY, source TEXT NOT NULL, "
            "fingerprint BLOB NOT NULL UNIQUE)"
        )
        db.execute(
            "CREATE TABLE bands(band INTEGER NOT NULL, fingerprint BLOB NOT NULL, "
            "id TEXT NOT NULL, PRIMARY KEY(band, fingerprint, id)) WITHOUT ROWID"
        )


def _band_bytes(value: int) -> bytes:
    return value.to_bytes(8, "little", signed=False)


def _index_shard(db: sqlite3.Connection, root: Path, shard: Shard) -> None:
    """Each shard is an atomic checkpoint; a failed transaction is safe to retry."""
    path = root / shard.path
    subset, source, _ = PurePosixPath(shard.path).parts
    with db:
        seen = 0
        for batch in pq.ParquetFile(path).iter_batches(
            batch_size=BATCH_SIZE, columns=["id", "source_id", "license", "text"]
        ):
            documents: list[tuple[str, str, bytes]] = []
            bands: list[tuple[int, bytes, str]] = []
            for row in batch.to_pylist():
                rule = license_rule(row["license"])
                if row["source_id"] != source or rule is None or rule.subset.value != subset:
                    raise BaselineError(f"parent document out of place in {shard.path}")
                doc_id, text = row["id"], row["text"]
                documents.append((doc_id, source, text_key(text)))
                found = signature(text)
                if found is not None:
                    bands.extend(
                        (i, _band_bytes(int(value)), doc_id)
                        for i, value in enumerate(band_hashes(found))
                    )
            db.executemany("INSERT INTO documents VALUES (?, ?, ?)", documents)
            db.executemany("INSERT INTO bands VALUES (?, ?, ?)", bands)
            seen += len(documents)
        if seen != shard.documents or sha256_file(path) != shard.sha256:
            raise BaselineError(f"parent shard changed while indexing: {shard.path}")
        db.execute("INSERT INTO completed VALUES (?, ?)", (shard.path, seen))
    log.info("indexed parent shard", extra={"path": shard.path, "documents": seen})


def build_baseline_index(baseline: Baseline, output: Path) -> dict[str, str]:
    """Create a SQLite fingerprint index, resuming only against the identical parent.

    The input has already been verified by verify_baseline. The output is private
    working data, not a corpus shard. It contains IDs and fingerprints, never text.
    """
    if output.exists():
        raise BaselineError(f"{output} already exists")
    partial = output.with_name(output.name + ".partial")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(partial)) as db:
            db.execute("PRAGMA cache_size=-16384")
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='metadata'"
            ).fetchone():
                _initialize(db, baseline)
            meta = _metadata(db)
            if {k: v for k, v in meta.items() if k != "complete"} != baseline.identity():
                raise BaselineError("partial index belongs to a different parent or algorithm")
            completed = dict(db.execute("SELECT path, documents FROM completed"))
            expected = {shard.path: shard.documents for shard in baseline.shards}
            if any(expected.get(path) != n for path, n in completed.items()):
                raise BaselineError("partial index has invalid checkpoints")
            if db.execute("SELECT COUNT(*) FROM documents").fetchone()[0] != sum(
                completed.values()
            ):
                raise BaselineError("partial index document count differs from checkpoints")
            for shard in baseline.shards:
                if shard.path not in completed:
                    _index_shard(db, baseline.root, shard)
            with db:
                db.execute("INSERT OR REPLACE INTO metadata VALUES ('complete', 'yes')")
            if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise BaselineError("index integrity check failed")
        # Never overwrite a completed index, even if another builder created it.
        output.hardlink_to(partial)
        partial.unlink()
    except sqlite3.Error as error:
        raise BaselineError(f"cannot build parent index: {error}") from error
    return {**baseline.identity(), "output": str(output), "sha256": sha256_file(output)}


@dataclass(frozen=True)
class BaselineMatch:
    reason: str
    document_id: str


def find_match(
    db: sqlite3.Connection,
    *,
    doc_id: str,
    source: str,
    text: str,
    exempt_sources: frozenset[str] = frozenset(),
) -> BaselineMatch | None:
    """Compare one final titled candidate against a completed, trusted parent index.

    Parent always wins. Near matches are LSH candidates, not measured similarities.
    """
    for column, value, reason in (
        ("id", doc_id, "baseline_id"),
        ("fingerprint", text_key(text), "baseline_exact"),
    ):
        found = db.execute(f"SELECT id FROM documents WHERE {column} = ?", (value,)).fetchone()
        if found is not None:
            return BaselineMatch(reason, str(found[0]))
    signed = signature(text)
    if signed is None:
        return None
    matches = []
    for i, value in enumerate(band_hashes(signed)):
        found = db.execute(
            "SELECT bands.id FROM bands JOIN documents ON documents.id=bands.id "
            "WHERE band=? AND bands.fingerprint=? AND (?=0 OR documents.source!=?) "
            "ORDER BY bands.id LIMIT 1",
            (i, _band_bytes(int(value)), int(source in exempt_sources), source),
        ).fetchone()
        if found is not None:
            matches.append(str(found[0]))
    return BaselineMatch("baseline_near", min(matches)) if matches else None


def open_baseline_index(path: Path, baseline: Baseline) -> sqlite3.Connection:
    """Open read-only, refusing unfinished or mismatched indexes."""
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        if _metadata(db) != {**baseline.identity(), "complete": "yes"}:
            raise BaselineError("index is incomplete or belongs to a different parent")
        if db.execute("SELECT COUNT(*) FROM documents").fetchone()[0] != baseline.documents:
            raise BaselineError("index does not contain all parent documents")
        return db
    except BaseException:
        db.close()
        raise
