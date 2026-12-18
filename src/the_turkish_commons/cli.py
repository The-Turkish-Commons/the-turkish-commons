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
records of the runs behind it (see ``docs/provenance.md``).

Exit codes: 0 success, 1 run error, 2 invalid configuration or usage.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from the_turkish_commons.config import ConfigError, load_config
from the_turkish_commons.download import DownloadError
from the_turkish_commons.license_snapshot import fetch_license_snapshot
from the_turkish_commons.log import configure_logging
from the_turkish_commons.provenance import ManifestMismatchError
from the_turkish_commons.provenance_records import ProvenanceError, build_provenance
from the_turkish_commons.release import ReleaseError, build_release
from the_turkish_commons.review import DEFAULT_SIZE, ReviewError, build_review_sample
from the_turkish_commons.runner import InputError, ModelError, OutputExistsError, run_source
from the_turkish_commons.sources.mevzuat_fetch import fetch_list, fetch_pages, pack
from the_turkish_commons.sources.registry import available_sources, get_source
from the_turkish_commons.sources.tatoeba import fetch_license_exceptions
from the_turkish_commons.sources.wikipedia import QLEVER_ENDPOINT, fetch_wikidata_humans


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
    release = commands.add_parser(
        "release", help="title and deduplicate a processed version into a release directory"
    )
    release.add_argument("processed", type=Path, help="processed version, data/processed/<version>")
    release.add_argument("output", type=Path, help="release directory to create")
    release.add_argument("--name", required=True, help="release name, e.g. v0.1")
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
    return parser


def _release(args: argparse.Namespace) -> int:
    configure_logging()
    try:
        result = build_release(args.processed, args.output, name=args.name)
    except (ReleaseError, OSError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    summary = {"output": str(result.output_dir), "subsets": result.record["subsets"]}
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


def _tatoeba_licenses(output: Path) -> int:
    configure_logging()
    try:
        record = fetch_license_exceptions(output)
    except (FileExistsError, ValueError, DownloadError) as error:
        print(f"ttc: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(output), **record}, indent=2))
    return 0


def _license_snapshot(source: str, output: Path) -> int:
    configure_logging()
    try:
        page = get_source(source).license_page
        if page is None:
            raise ValueError(f"the license of source {source!r} does not rest on a web page")
        record = fetch_license_snapshot(page, output)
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
        return _license_snapshot(args.source, args.output)
    if args.command in ("mevzuat-list", "mevzuat-fetch", "mevzuat-pack"):
        return _mevzuat(args)
    if args.command == "release":
        return _release(args)
    if args.command == "review-sample":
        return _review_sample(args)
    if args.command == "provenance":
        return _provenance(args)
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
