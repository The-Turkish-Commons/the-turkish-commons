"""Build an additive release while preserving every parent corpus shard byte-for-byte."""

from __future__ import annotations

import gzip
import json
import shutil
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any

from the_turkish_commons.baseline import Baseline, open_baseline_index, verify_baseline
from the_turkish_commons.card import dataset_card
from the_turkish_commons.core.domains import DomainReviews
from the_turkish_commons.core.release import COMMONCRAWL_SOURCES, WEB_SOURCES
from the_turkish_commons.layout import source_of
from the_turkish_commons.provenance import sha256_file, write_json_atomic
from the_turkish_commons.provenance_records import REJECTION_FIELDS
from the_turkish_commons.release import ReleaseError, ReleaseResult, _inputs, _rows, build_release


def _check_parent_web(baseline: Baseline, domains: DomainReviews | None) -> None:
    """An additive release is not a takedown mechanism. Refuse revoked parent content."""
    for shard in baseline.shards:
        path = baseline.root / shard.path
        if source_of(path) not in COMMONCRAWL_SOURCES:
            continue
        if domains is None:
            raise ReleaseError("parent web documents require current --domains records")
        for row in _rows(path, ["id", "url", "snapshot"]):
            if domains.allows(row["url"], row["snapshot"]) is None:
                raise ReleaseError(
                    f"parent web document {row['id']} is no longer approved; "
                    "use a corrective release, not an additive one"
                )


def _copy_tree(source: Path, target: Path) -> None:
    """Copy only ordinary public provenance files; never follow a symlink."""
    if not source.exists():
        return
    if source.is_symlink() or not source.is_dir():
        raise ReleaseError(f"invalid public provenance directory: {source}")
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ReleaseError(f"symlink in public provenance: {path}")
        if path.is_file():
            dest = target / path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)


def _rejections(record: dict[str, Any]) -> int:
    return sum(
        entry.get(key, 0)
        for entry in record["sources"]
        for key in ("duplicates", "near_duplicates", "excluded", "not_approved")
    )


def _collect_rejections(source: Path, target: Path, record: dict[str, Any]) -> None:
    """Append gzip members, retaining old rejection history without document text."""
    rows = 0
    for path in sorted((source / "rejections").glob("*.jsonl.gz")):
        if path.is_symlink():
            raise ReleaseError(f"symlink in rejection history: {path}")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                entry = json.loads(line)
                if not isinstance(entry, dict) or set(entry) != REJECTION_FIELDS:
                    raise ReleaseError(f"invalid rejection record in {path}")
                rows += 1
        with path.open("rb") as src, (target / path.name).open("ab") as dest:
            shutil.copyfileobj(src, dest)
    if rows != _rejections(record):
        raise ReleaseError(f"rejection history count differs from manifest: {source}")


def _combine(parent: dict[str, Any], delta: dict[str, Any], baseline: Baseline) -> dict[str, Any]:
    subsets: dict[str, dict[str, int]] = {}
    for record in (parent, delta):
        for subset, counts in record["subsets"].items():
            combined = Counter(subsets.get(subset, {}))
            combined.update(counts)
            subsets[subset] = dict(combined)
    parent_info = {
        "name": baseline.name,
        "revision": baseline.revision,
        "manifest_sha256": baseline.manifest_sha256,
        "manifest_path": f"provenance/parents/{baseline.revision}/release.json",
        "documents": baseline.documents,
    }
    return {
        **delta,
        "outputs": sorted(parent["outputs"] + delta["outputs"], key=lambda item: item["path"]),
        "sources": sorted(
            parent["sources"] + delta["sources"],
            key=lambda item: (item["subset"], item["source_id"]),
        ),
        "subsets": subsets,
        "quality_flags": sorted(
            parent.get("quality_flags", []) + delta.get("quality_flags", []),
            key=lambda item: (item["source_id"], item["flag"]),
        ),
        "web_domains": parent.get("web_domains", []) + delta.get("web_domains", []),
        "near_duplicates": {
            **delta["near_duplicates"],
            "negative_index": delta["near_duplicates"]["negative_index"]
            or parent["near_duplicates"].get("negative_index"),
            "review": parent["near_duplicates"].get("review", [])
            + delta["near_duplicates"]["review"],
        },
        "incremental": {
            "parent": parent_info,
            "added_sources": sorted({entry["source_id"] for entry in delta["sources"]}),
            "added_outputs": delta["outputs"],
            "added_documents": sum(entry["documents"] for entry in delta["sources"]),
            "baseline_matches": delta.get("baseline_matches", {}),
            "delta_near_duplicates": delta["near_duplicates"],
        },
    }


def build_incremental_release(
    processed_dir: Path,
    output_dir: Path,
    *,
    name: str,
    parent_dir: Path,
    parent_revision: str,
    parent_manifest_sha256: str,
    index: Path,
    exempt_sources: frozenset[str] = frozenset(),
    negative_index: Path | None = None,
    domains: DomainReviews | None = None,
) -> ReleaseResult:
    """Append disjoint sources to a pinned parent; never reprocess or replace its shards."""
    if output_dir.exists() or output_dir.with_name(output_dir.name + ".partial").exists():
        raise ReleaseError(f"output already exists: {output_dir}")
    if not name or name in {".", "..", "parents"} or Path(name).name != name:
        raise ReleaseError("invalid additive release name")
    if output_dir.resolve().is_relative_to(parent_dir.resolve()):
        raise ReleaseError("additive output must be outside the parent directory")
    baseline = verify_baseline(
        parent_dir, revision=parent_revision, manifest_sha256=parent_manifest_sha256
    )
    parent = json.loads((parent_dir / "release.json").read_text(encoding="utf-8"))
    if name == baseline.name:
        raise ReleaseError("additive release must have a new name")
    if not parent.get("near_duplicates", {}).get("enabled"):
        raise ReleaseError("parent was not near-deduplicated; build a corrective release first")
    parents = {entry["source_id"] for entry in parent["sources"]}
    incoming = {source_of(path) for path in _inputs(processed_dir)}
    if parents & incoming:
        raise ReleaseError(f"additive releases require new sources: {sorted(parents & incoming)}")
    previous_negative = parent["near_duplicates"].get("negative_index")
    if (
        incoming & WEB_SOURCES
        and previous_negative
        and (negative_index is None or sha256_file(negative_index) != previous_negative["sha256"])
    ):
        raise ReleaseError("new web sources require the same negative index as the parent")
    _check_parent_web(baseline, domains)
    exemptions = frozenset(parent["near_duplicates"]["exempt_sources"]) | exempt_sources
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    # Temporary staging is on the destination filesystem. Failure leaves the parent untouched
    # and the verified index reusable; it never exposes a partially assembled release.
    with tempfile.TemporaryDirectory(prefix=".ttc-add-", dir=output_dir.parent) as directory:
        staging = Path(directory)
        delta_dir = staging / "delta"
        with closing(open_baseline_index(index, baseline)) as db:
            delta = build_release(
                processed_dir,
                delta_dir,
                name=name,
                domains=domains,
                exempt_sources=exemptions,
                negative_index=negative_index,
                parent_index=db,
            ).record
        if not delta["outputs"]:
            raise ReleaseError("no new documents survived; no additive release created")
        combined = _combine(parent, delta, baseline)
        target = staging / "combined"
        target.mkdir()
        for shard in baseline.shards:
            dest = target / shard.path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(parent_dir / shard.path, dest)
            if sha256_file(dest) != shard.sha256:
                raise ReleaseError(f"parent shard changed while copying: {shard.path}")
        for item in delta["outputs"]:
            dest = target / item["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(delta_dir / item["path"], dest)
            if sha256_file(dest) != item["sha256"]:
                raise ReleaseError(f"new shard changed while assembling: {item['path']}")
        (target / "rejections").mkdir()
        _collect_rejections(parent_dir, target / "rejections", parent)
        _collect_rejections(delta_dir, target / "rejections", delta)
        _copy_tree(parent_dir / "provenance", target / "provenance")
        parent_manifest = target / combined["incremental"]["parent"]["manifest_path"]
        parent_manifest.parent.mkdir(parents=True, exist_ok=True)
        if parent_manifest.exists():
            raise ReleaseError("parent manifest history path already exists")
        shutil.copyfile(parent_dir / "release.json", parent_manifest)
        if sha256_file(parent_manifest) != baseline.manifest_sha256:
            raise ReleaseError("parent manifest changed during assembly")
        write_json_atomic(target / "release.json", combined)
        (target / "README.md").write_text(dataset_card(combined), encoding="utf-8")
        if output_dir.exists():
            raise ReleaseError(f"output already exists: {output_dir}")
        target.rename(output_dir)
    return ReleaseResult(output_dir, combined)
