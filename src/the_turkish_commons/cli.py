"""Command line interface: ``ttc``.

``ttc run CONFIG [--resume] [--workers N]`` downloads a source's inputs and runs
its split and process stages (see ``docs/pipeline.md``). ``ttc sources`` lists
the sources that can be run. ``ttc wikidata-humans OUTPUT`` saves the Wikidata
list that the Wikipedia source needs (see ``docs/wikipedia.md``), and
``ttc tatoeba-licenses OUTPUT`` the license exceptions that the Tatoeba source
needs (see ``docs/tatoeba.md``). ``ttc license-snapshot SOURCE OUTPUT`` saves a dated
copy of the page a source's license rests on (see ``docs/provenance.md``).
``ttc release PROCESSED OUTPUT --name NAME`` builds a release from a processed version
(see ``docs/release.md``), and ``ttc provenance RELEASE OUTPUT --run DIR ...`` gathers the
records of the runs behind it (see ``docs/provenance.md``). ``ttc cc-footers``, ``ttc cc-index``
and ``ttc cc-record`` read Common Crawl's URL index and WARC records; ``ttc cc-sample`` and
``ttc cc-measure`` draw and measure the phase 3 pilot's sample, ``ttc cc-domains`` checks the
domain review records, and ``ttc cc-inputs`` and ``ttc cc-fetch`` make the inputs of the
``commoncrawl`` source (see ``docs/commoncrawl.md``).

Exit codes: 0 success, 1 run error, 2 invalid configuration or usage.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from the_turkish_commons.baseline import BaselineError, build_baseline_index, verify_baseline
from the_turkish_commons.commoncrawl.client import CommonCrawlClient, CommonCrawlError
from the_turkish_commons.commoncrawl.index import ScanError, measure_footers, scan_turkish
from the_turkish_commons.commoncrawl.inputs import fetch_records, write_inputs
from the_turkish_commons.commoncrawl.measure import measure_sample, retry_errors
from the_turkish_commons.commoncrawl.records import WarcLocation, describe, fetch_record
from the_turkish_commons.commoncrawl.sample import draw_sample
from the_turkish_commons.config import ConfigError, load_config
from the_turkish_commons.core.domains import DomainReviewError
from the_turkish_commons.core.warc import WarcFormatError
from the_turkish_commons.domain_reviews import DEFAULT_PATH as DOMAIN_REVIEWS_PATH
from the_turkish_commons.domain_reviews import export_reviews, load_domain_reviews
from the_turkish_commons.domain_reviews import summary as domain_summary
from the_turkish_commons.download import Downloader, DownloadError
from the_turkish_commons.incremental import build_incremental_release
from the_turkish_commons.license_snapshot import fetch_license_snapshot
from the_turkish_commons.log import configure_logging
from the_turkish_commons.provenance import ManifestMismatchError, write_json_atomic
from the_turkish_commons.provenance_records import ProvenanceError, build_provenance
from the_turkish_commons.release import ReleaseError, build_negative_index, build_release
from the_turkish_commons.review import DEFAULT_SIZE, ReviewError, build_review_sample
from the_turkish_commons.runner import InputError, ModelError, OutputExistsError, run_source
from the_turkish_commons.sources.fedora_fetch import FedoraFetchError, downloader_get
from the_turkish_commons.sources.fedora_fetch import fetch as fedora_fetch
from the_turkish_commons.sources.fedora_fetch import pack as fedora_pack
from the_turkish_commons.sources.journal import PROFILES as JOURNAL_PROFILES
from the_turkish_commons.sources.journal import JournalBlocked, capture_journal
from the_turkish_commons.sources.mevzuat_fetch import fetch_list, fetch_pages, pack
from the_turkish_commons.sources.open_web import PROFILES as OPEN_WEB_PROFILES
from the_turkish_commons.sources.open_web import capture_pages
from the_turkish_commons.sources.registry import available_sources, get_source
from the_turkish_commons.sources.tatoeba import fetch_license_exceptions
from the_turkish_commons.sources.wikipedia import QLEVER_ENDPOINT, fetch_wikidata_humans
from the_turkish_commons.sources.zenodo import ZenodoBlocked, capture_zenodo


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ttc", description="The Turkish Commons pipelines.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="prepare a source's inputs and run its stages")
    run.add_argument("config", type=Path, help="TOML run configuration")
    run.add_argument(
        "--resume", action="store_true", help="continue an interrupted run (same run_id)"
    )
    run.add_argument(
        "--workers", type=int, default=None, help="worker processes (default: the config's)"
    )
    commands.add_parser("sources", help="list the sources that can be run")
    humans = commands.add_parser(
        "wikidata-humans",
        help="save the Wikidata humans without a date of death (Wikipedia source input)",
    )
    humans.add_argument("output", type=Path, help="TSV file to write (with OUTPUT.json)")
    humans.add_argument("--endpoint", default=QLEVER_ENDPOINT, help="QLever Wikidata API")
    licenses = commands.add_parser(
        "tatoeba-licenses",
        help="save the Turkish Tatoeba sentences that are not CC BY 2.0 FR (Tatoeba input)",
    )
    licenses.add_argument("output", type=Path, help="TSV file to write (with OUTPUT.json)")
    snapshot = commands.add_parser(
        "license-snapshot", help="save a dated copy of the page a source's license rests on"
    )
    snapshot.add_argument("source", help="source name, e.g. wikipedia (see 'ttc sources')")
    snapshot.add_argument("output", type=Path, help="file to write (with OUTPUT.json)")
    snapshot.add_argument(
        "--timeout", type=float, default=60.0, help="seconds to wait on the server (default 60)"
    )
    mevzuat_list = commands.add_parser(
        "mevzuat-list", help="save the group A documents listed on mevzuat.gov.tr"
    )
    mevzuat_list.add_argument("output", type=Path, help="JSON Lines file to write (with .json)")
    mevzuat_fetch = commands.add_parser(
        "mevzuat-fetch", help="download the text of each listed document (resumable)"
    )
    mevzuat_fetch.add_argument("list", type=Path, help="list written by mevzuat-list")
    mevzuat_fetch.add_argument("pages", type=Path, help="directory for the pages")
    mevzuat_fetch.add_argument("--limit", type=int, help="download at most this many pages")
    mevzuat_pack = commands.add_parser(
        "mevzuat-pack", help="pack the list and the pages into one run input"
    )
    mevzuat_pack.add_argument("list", type=Path)
    mevzuat_pack.add_argument("pages", type=Path)
    mevzuat_pack.add_argument("output", type=Path, help=".jsonl.gz file to write (with .json)")
    fedora_fetch = commands.add_parser(
        "fedora-fetch",
        help="download the Turkish translations of Fedora's documentation (resumable)",
    )
    fedora_fetch.add_argument("output", type=Path, help="directory for the listings and files")
    fedora_fetch.add_argument("--limit", type=int, help="download at most this many files")
    fedora_pack = commands.add_parser(
        "fedora-pack", help="pack the downloaded Fedora translations into one run input (tar)"
    )
    fedora_pack.add_argument("output", type=Path, help="directory written by fedora-fetch")
    fedora_pack.add_argument("target", type=Path, help="tar file to write")
    fedora_pack.add_argument(
        "--fetch-date",
        type=_iso_date,
        required=True,
        help="date the files were downloaded (YYYY-MM-DD), recorded as each document's fetch_date",
    )
    open_web = commands.add_parser(
        "open-web-capture",
        help="capture an approved, source-specific URL list under the reviewed robots policy",
    )
    open_web.add_argument("source", choices=sorted(OPEN_WEB_PROFILES))
    open_web.add_argument("urls", type=Path, help="JSONL with URL, source_doc_id and content_kind")
    open_web.add_argument("robots", type=Path, help="the pinned robots.txt snapshot")
    open_web.add_argument("output", type=Path, help=".jsonl.gz raw input to create")
    open_web.add_argument("--fetch-date", type=_iso_date, required=True)
    open_web.add_argument("--timeout", type=float, default=30.0)
    open_web.add_argument("--resume", action="store_true", help="resume a matching checkpoint")
    journal = commands.add_parser(
        "journal-capture",
        help="harvest a reviewed OJS journal and capture its in-scope article pages and PDFs",
    )
    journal.add_argument("journal", choices=sorted(JOURNAL_PROFILES))
    journal.add_argument("robots", type=Path, help="the pinned robots.txt snapshot")
    journal.add_argument("output", type=Path, help="capture directory to create or resume")
    journal.add_argument("--fetch-date", type=_iso_date, required=True)
    journal.add_argument("--timeout", type=float, default=60.0)
    journal.add_argument("--resume", action="store_true", help="continue an interrupted capture")
    journal.add_argument("--limit", type=int, help="capture at most this many articles (pilot)")
    zenodo = commands.add_parser(
        "zenodo-capture",
        help="capture listed Zenodo records (metadata and PDF) under the reviewed robots policy",
    )
    zenodo.add_argument("records", type=Path, help="record IDs, one per line (docs/zenodo.md)")
    zenodo.add_argument("robots", type=Path, help="the pinned zenodo.org robots.txt snapshot")
    zenodo.add_argument("output", type=Path, help="capture directory to create or resume")
    zenodo.add_argument("--fetch-date", type=_iso_date, required=True)
    zenodo.add_argument("--timeout", type=float, default=120.0)
    zenodo.add_argument("--resume", action="store_true", help="continue an interrupted capture")
    zenodo.add_argument("--limit", type=int, help="capture at most this many records (pilot)")
    release = commands.add_parser(
        "release", help="title and deduplicate a processed version into a release directory"
    )
    release.add_argument("processed", type=Path, help="processed version, data/processed/<version>")
    release.add_argument("output", type=Path, help="release directory to create")
    release.add_argument("--name", required=True, help="release name, e.g. v0.1")
    release.add_argument(
        "--no-near-duplicates",
        action="store_true",
        help="skip MinHash near-duplicate removal (exact duplicates are still removed)",
    )
    release.add_argument(
        "--exempt",
        action="append",
        default=[],
        metavar="SOURCE_ID",
        help="a source whose near-duplicates within itself are kept (repeatable)",
    )
    release.add_argument(
        "--negative-index",
        type=Path,
        help="band hashes of excluded texts (ttc negative-index); matching web pages are dropped",
    )
    release.add_argument(
        "--domains",
        type=Path,
        help="domain review records (configs/commoncrawl_domains.toml); needed for web documents, "
        "which are kept only while an accepted review covers them",
    )
    release.add_argument("--parent", type=Path, help="local pinned parent release")
    release.add_argument("--parent-revision", help="immutable parent dataset commit SHA")
    release.add_argument("--parent-manifest-sha256", help="trusted parent manifest SHA-256")
    release.add_argument("--baseline-index", type=Path, help="completed private parent index")
    baseline = commands.add_parser(
        "baseline-index",
        help="verify a pinned parent release and build a private duplicate index",
    )
    baseline.add_argument("parent", type=Path, help="local published release directory")
    baseline.add_argument("output", type=Path, help="private SQLite index to create")
    baseline.add_argument("--revision", required=True, help="immutable parent dataset commit SHA")
    baseline.add_argument("--manifest-sha256", required=True, help="trusted release.json SHA-256")
    negative = commands.add_parser(
        "negative-index",
        help="hash texts that v0.1 left out on purpose, for the release's negative index",
    )
    negative.add_argument("output", type=Path, help="Parquet file to write (hashes only)")
    negative.add_argument(
        "inputs",
        nargs="+",
        metavar="LABEL=PATH",
        help="a label and a Parquet or JSONL(.gz) file of texts (field text, optional title)",
    )
    records = commands.add_parser(
        "provenance", help="gather the records of the runs behind a release, for publishing"
    )
    records.add_argument("release", type=Path, help="release directory, with release.json")
    records.add_argument("output", type=Path, help="directory to create, e.g. provenance/v0.2")
    records.add_argument(
        "--run",
        dest="runs",
        type=Path,
        action="append",
        required=True,
        help="a run directory, data/interim/<source>/<run_id>; one per source of the release",
    )
    records.add_argument(
        "--withheld", type=Path, help="directory to create for the files that are not published"
    )
    review = commands.add_parser(
        "review-sample", help="pick documents of each source to read by hand before a release"
    )
    review.add_argument(
        "processed", type=Path, help="processed version or release directory (<dir>/<subset>/)"
    )
    review.add_argument("output", type=Path, help="directory to create for the samples")
    review.add_argument(
        "--size", type=int, default=DEFAULT_SIZE, help="documents per sample (default 30)"
    )
    review.add_argument("--seed", default="0", help="a different seed gives a different sample")
    footers = commands.add_parser(
        "cc-footers", help="measure a Common Crawl URL index from its Parquet footers"
    )
    footers.add_argument("crawl", help="crawl ID, e.g. CC-MAIN-2026-51")
    footers.add_argument("output", type=Path, help="JSON file to write")
    footers.add_argument("--subset", default="warc", help="index subset (default: warc)")
    footers.add_argument("--limit", type=int, help="measure only the first N files")
    index = commands.add_parser(
        "cc-index", help="scan a crawl's URL index for Turkish HTML pages (resumable)"
    )
    index.add_argument("crawl", help="crawl ID, e.g. CC-MAIN-2026-51")
    index.add_argument("output", type=Path, help="directory for the scan (resumed if present)")
    index.add_argument("--workers", type=int, default=4, help="index files scanned at a time")
    index.add_argument("--limit", type=int, help="scan at most N more files")
    index.add_argument(
        "--time-budget", type=float, help="start no new file after this many seconds"
    )
    sample = commands.add_parser(
        "cc-sample", help="draw the pilot's random sample from a finished cc-index scan"
    )
    sample.add_argument("scan", type=Path, help="directory of a finished cc-index scan")
    sample.add_argument("output", type=Path, help="directory to write the sample to")
    sample.add_argument("--size", type=int, default=100_000, help="rows to draw (default 100000)")
    measure = commands.add_parser(
        "cc-measure", help="fetch the sampled records and measure them (resumable, no text kept)"
    )
    measure.add_argument("sample", type=Path, help="directory written by cc-sample")
    measure.add_argument("output", type=Path, help="directory for the measurements")
    measure.add_argument("--workers", type=int, default=4, help="records fetched at a time")
    measure.add_argument("--limit", type=int, help="measure at most N more chunks")
    measure.add_argument(
        "--time-budget", type=float, help="start no new chunk after this many seconds"
    )
    measure.add_argument(
        "--retry-errors",
        action="store_true",
        help="only measure again the rows of finished chunks that failed",
    )
    record = commands.add_parser(
        "cc-record", help="fetch one Common Crawl WARC record; print its headers and checks"
    )
    record.add_argument("filename", help="WARC file, relative to https://data.commoncrawl.org/")
    record.add_argument("offset", type=int, help="byte offset of the record")
    record.add_argument("length", type=int, help="length of the record in bytes")
    inputs = commands.add_parser(
        "cc-inputs",
        help="list a crawl's pages of the accepted domains (input of the commoncrawl source)",
    )
    inputs.add_argument("crawl", help="crawl ID, e.g. CC-MAIN-2026-51")
    inputs.add_argument("output", type=Path, help="directory to write inputs.parquet to")
    inputs.add_argument(
        "--domains",
        type=Path,
        default=DOMAIN_REVIEWS_PATH,
        help=f"domain review records (default: {DOMAIN_REVIEWS_PATH})",
    )
    inputs.add_argument("--workers", type=int, default=4, help="index files read at a time")
    fetch = commands.add_parser(
        "cc-fetch", help="fetch the WARC records a cc-inputs list names (resumable)"
    )
    fetch.add_argument("directory", type=Path, help="directory written by cc-inputs")
    fetch.add_argument("--workers", type=int, default=4, help="records fetched at a time")
    fetch.add_argument(
        "--time-budget", type=float, help="start no new batch after this many seconds"
    )
    domains = commands.add_parser(
        "cc-domains", help="check the Common Crawl domain review records; optionally export them"
    )
    domains.add_argument(
        "path",
        type=Path,
        nargs="?",
        default=DOMAIN_REVIEWS_PATH,
        help=f"review records (default: {DOMAIN_REVIEWS_PATH})",
    )
    domains.add_argument(
        "--export", type=Path, default=None, help="write the records as JSON for provenance"
    )
    return parser


def _cc_domains(args: argparse.Namespace) -> int:
    try:
        reviews = load_domain_reviews(args.path)
        if args.export is not None:
            report = export_reviews(reviews, args.export)
        else:
            report = domain_summary(reviews)
    except DomainReviewError as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 2
    except FileExistsError as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def _commoncrawl(args: argparse.Namespace) -> int:
    configure_logging()
    client = CommonCrawlClient()
    try:
        if args.command == "cc-footers":
            if args.output.exists():
                raise FileExistsError(f"{args.output} already exists")
            report = measure_footers(client, args.crawl, subset=args.subset, limit=args.limit)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(args.output, report)
            summary = {key: value for key, value in report.items() if key != "per_file"}
        elif args.command == "cc-index":
            if args.workers < 1:
                raise ValueError("--workers must be at least 1")
            result = scan_turkish(
                client,
                args.crawl,
                args.output,
                workers=args.workers,
                limit=args.limit,
                time_budget=args.time_budget,
            )
            summary = {
                "output": str(result.output_dir),
                "files_done": result.done,
                "files": result.total,
                "summary": result.record,
            }
        elif args.command == "cc-sample":
            summary = draw_sample(args.scan, args.output, args.size)
        elif args.command == "cc-measure" and args.retry_errors:
            summary = retry_errors(client, args.sample, args.output, workers=args.workers)
        elif args.command == "cc-measure":
            if args.workers < 1:
                raise ValueError("--workers must be at least 1")
            summary = measure_sample(
                client,
                args.sample,
                args.output,
                workers=args.workers,
                limit=args.limit,
                time_budget=args.time_budget,
            )
        elif args.command == "cc-inputs":
            if args.workers < 1:
                raise ValueError("--workers must be at least 1")
            reviews = load_domain_reviews(args.domains)
            summary = write_inputs(
                client, args.crawl, reviews, args.domains, args.output, workers=args.workers
            )
        elif args.command == "cc-fetch":
            if args.workers < 1:
                raise ValueError("--workers must be at least 1")
            summary = fetch_records(
                client, args.directory, workers=args.workers, time_budget=args.time_budget
            )
        else:
            location = WarcLocation(args.filename, args.offset, args.length)
            summary = describe(fetch_record(client, location))
    except (
        CommonCrawlError,
        ScanError,
        WarcFormatError,
        DomainReviewError,
        ValueError,
        FileExistsError,
        OSError,
    ) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    stats = client.stats
    summary["transfer"] = {
        "requests": stats.requests,
        "bytes": stats.bytes,
        "retries": stats.retries,
        "slow_downs": stats.slow_downs,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def _release(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        domains = load_domain_reviews(args.domains) if args.domains is not None else None
        parent_args = (
            args.parent,
            args.parent_revision,
            args.parent_manifest_sha256,
            args.baseline_index,
        )
        if any(value is not None for value in parent_args):
            if any(value is None for value in parent_args) or args.no_near_duplicates:
                raise ReleaseError(
                    "additive releases require all four parent options and near dedup"
                )
            result = build_incremental_release(
                args.processed,
                args.output,
                name=args.name,
                parent_dir=args.parent,
                parent_revision=args.parent_revision,
                parent_manifest_sha256=args.parent_manifest_sha256,
                index=args.baseline_index,
                exempt_sources=frozenset(args.exempt),
                negative_index=args.negative_index,
                domains=domains,
            )
        else:
            result = build_release(
                args.processed,
                args.output,
                name=args.name,
                near_duplicates=not args.no_near_duplicates,
                exempt_sources=frozenset(args.exempt),
                negative_index=args.negative_index,
                domains=domains,
            )
    except (
        ReleaseError,
        BaselineError,
        DomainReviewError,
        OSError,
        ValueError,
        sqlite3.Error,
    ) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    summary = {"output": str(result.output_dir), "subsets": result.record["subsets"]}
    print(json.dumps(summary, indent=2))
    return 0


def _baseline_index(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        baseline = verify_baseline(
            args.parent, revision=args.revision, manifest_sha256=args.manifest_sha256
        )
        summary = build_baseline_index(baseline, args.output)
    except (BaselineError, OSError, ValueError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


def _negative_index(args: argparse.Namespace) -> int:
    configure_logging()
    inputs = []
    for item in args.inputs:
        label, sep, path = item.partition("=")
        if not sep or not label or not path:
            print(f"ttc: error: expected LABEL=PATH, got {item!r}", file=sys.stderr)
            return 2
        inputs.append((label, Path(path)))
    try:
        summary = build_negative_index(inputs, args.output)
    except (ReleaseError, OSError, ValueError, KeyError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


def _provenance(args: argparse.Namespace) -> int:
    try:
        result = build_provenance(args.release, args.output, args.runs, withheld_dir=args.withheld)
    except (ProvenanceError, OSError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(result.output_dir), **result.record}, indent=2))
    return 0


def _review_sample(args: argparse.Namespace) -> int:
    try:
        result = build_review_sample(args.processed, args.output, size=args.size, seed=args.seed)
    except (ReviewError, OSError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    files = [entry["file"] for entry in result.record["samples"]]
    print(json.dumps({"output": str(result.output_dir), "files": files}, indent=2))
    return 0


def _mevzuat(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        if args.command == "mevzuat-list":
            result: dict[str, Any] = fetch_list(args.output)
        elif args.command == "mevzuat-fetch":
            result = dict(fetch_pages(args.list, args.pages, limit=args.limit))
        else:
            result = pack(args.list, args.pages, args.output)
    except (FileExistsError, ValueError, DownloadError, OSError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


def _iso_date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from None


def _fedora(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        if args.command == "fedora-fetch":
            result: dict[str, Any] = dict(
                fedora_fetch(args.output, downloader_get(), limit=args.limit)
            )
        else:
            result = fedora_pack(args.output, args.target, args.fetch_date)
    except (FedoraFetchError, DownloadError, OSError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


def _open_web_capture(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        result = capture_pages(
            args.source,
            args.urls,
            args.robots,
            args.output,
            fetch_date=args.fetch_date.isoformat(),
            timeout=args.timeout,
            resume=args.resume,
        )
    except (FileExistsError, OSError, ValueError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(args.output), **result}, indent=2, ensure_ascii=False))
    return 0


def _journal_capture(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        result = capture_journal(
            args.journal,
            args.robots,
            args.output,
            fetch_date=args.fetch_date.isoformat(),
            resume=args.resume,
            timeout=args.timeout,
            limit=args.limit,
        )
    except JournalBlocked as error:
        print(f"ttc: blocked, journal stopped: {error}", file=sys.stderr)
        return 3
    except (FileExistsError, OSError, ValueError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(args.output), **result}, indent=2, ensure_ascii=False))
    return 0


def _zenodo_capture(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        result = capture_zenodo(
            args.records,
            args.robots,
            args.output,
            fetch_date=args.fetch_date.isoformat(),
            resume=args.resume,
            timeout=args.timeout,
            limit=args.limit,
        )
    except ZenodoBlocked as error:
        print(f"ttc: blocked, Zenodo capture stopped: {error}", file=sys.stderr)
        return 3
    except (FileExistsError, OSError, ValueError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(args.output), **result}, indent=2, ensure_ascii=False))
    return 0


def _tatoeba_licenses(output: Path) -> int:
    configure_logging()
    try:
        record = fetch_license_exceptions(output)
    except (FileExistsError, ValueError, DownloadError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(output), **record}, indent=2))
    return 0


def _license_snapshot(source: str, output: Path, timeout: float = 60.0) -> int:
    configure_logging()
    try:
        page = get_source(source).license_page
        if page is None:
            raise ValueError(f"the license of source {source!r} does not rest on a web page")
        record = fetch_license_snapshot(page, output, downloader=Downloader(timeout=timeout))
    except (FileExistsError, ValueError, DownloadError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(output), **record}, indent=2))
    return 0


def _wikidata_humans(output: Path, endpoint: str) -> int:
    configure_logging()
    try:
        record = fetch_wikidata_humans(output, endpoint=endpoint)
    except (FileExistsError, ValueError, DownloadError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    summary = {key: value for key, value in record.items() if key != "query"}
    print(json.dumps({"output": str(output), **summary}, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "sources":
        for name in available_sources():
            print(f"{name}\t{get_source(name).description}")
        return 0
    if args.command == "wikidata-humans":
        return _wikidata_humans(args.output, args.endpoint)
    if args.command == "tatoeba-licenses":
        return _tatoeba_licenses(args.output)
    if args.command == "license-snapshot":
        return _license_snapshot(args.source, args.output, args.timeout)
    if args.command in ("mevzuat-list", "mevzuat-fetch", "mevzuat-pack"):
        return _mevzuat(args)
    if args.command in ("fedora-fetch", "fedora-pack"):
        return _fedora(args)
    if args.command == "open-web-capture":
        return _open_web_capture(args)
    if args.command == "journal-capture":
        return _journal_capture(args)
    if args.command == "zenodo-capture":
        return _zenodo_capture(args)
    if args.command == "release":
        return _release(args)
    if args.command == "baseline-index":
        return _baseline_index(args)
    if args.command == "negative-index":
        return _negative_index(args)
    if args.command == "review-sample":
        return _review_sample(args)
    if args.command == "provenance":
        return _provenance(args)
    if args.command == "cc-domains":
        return _cc_domains(args)
    if args.command in (
        "cc-footers",
        "cc-index",
        "cc-sample",
        "cc-measure",
        "cc-record",
        "cc-inputs",
        "cc-fetch",
    ):
        return _commoncrawl(args)
    if args.workers is not None and args.workers < 1:
        parser.error("--workers must be at least 1")
    configure_logging()
    try:
        config = load_config(args.config)
        result = run_source(config, resume=args.resume, workers=args.workers)
    except ConfigError as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 2
    except (
        OutputExistsError,
        InputError,
        ModelError,
        DownloadError,
        ManifestMismatchError,
    ) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    summary = {
        "raw_files": [str(path) for path in result.raw_files],
        "interim_dir": str(result.interim_dir),
        "processed_dir": str(result.processed_dir),
        "reports": {stage: str(path) for stage, path in result.reports.items()},
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
