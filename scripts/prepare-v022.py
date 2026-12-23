"""Prepare the v0.2.2 candidate on a network-enabled processing host.

v0.2.2 is an additive release on v0.2.1: it adds the open-access journals reviewed in
docs/source-audit-v0.2.2.md (every profile in sources/journal.py except Zemin, whose full text is
held for v0.3). For each journal the script

1. fetches robots.txt and stops unless it is byte for byte the reviewed file (pinned SHA-256);
2. saves a dated copy of the journal's license page (``ttc license-snapshot``);
3. captures the journal (``ttc journal-capture``: OAI-PMH or issue archive, article pages and
   article PDFs, one request at a time; resumable);
4. runs it (``ttc run``) with a dated copy of its config in configs/.

It then draws review samples, assembles the release on the pinned v0.2.1 parent, gathers the
provenance and runs ``scripts/publish-release.sh --check-only``. Nothing is uploaded. Every step
is skipped when its output already exists, so the script can be run again after a failure.

    uv run --locked python scripts/prepare-v022.py [--date YYYY-MM-DD]

A journal that blocks the capture (HTTP 401/403/429 or a bot check) stops the script with exit
status 3 and is not retried or worked around: report it, drop the journal from JOURNALS and run
the script again.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from the_turkish_commons.download import default_user_agent, file_digest
from the_turkish_commons.sources.journal import PROFILES

ROOT = Path(__file__).resolve().parents[1]
NAME = "v0.2.2"
PARENT_NAME = "v0.2.1"
PARENT_REV = "6df94980be74fe063b00dbcf8f756dcef122fe40"
PARENT_HASH = "a2f4c6a2c586bb99cdf1afd421f650167d225b5db5db716ace5fc777f677e32c"
MODEL_HASH = "8885cf6216d3da75aa684fd9f829737f54dc6f26ad865fd1eca85cdbc1358e3c"
MODEL_URL = (
    "https://huggingface.co/cis-lmu/glotlid/resolve/"
    "3895306d5b941d8847d61ab162f68be3aac1964e/model_v4.bin"
)
NEGATIVE_HASH = "61db78d2ce1bc19c6d7a71e58bef5be09656aa1d5ecb03ebf82feeac53093b4c"
NEGATIVE_REV = "26b7bc78f54ad0f63febd508586ccddc345970a7"
REPO = "the-turkish-commons/the-turkish-commons"
WITHHELD = "the-turkish-commons/provenance-withheld"
CONFIG_DATE = "2026-12-23"
"""The date in the reviewed configs/journal_<key>.toml paths, replaced by the run date."""
JOURNALS = tuple(key for key in PROFILES if key != "zemin")
"""Zemin is in v0.2.1 already (source ``zemin``); its full text waits for the v0.3 refresh."""
BLOCKED_EXIT = 3


def cmd(*args: str) -> None:
    print("RUN", " ".join(args), flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def ttc(*args: str) -> None:
    cmd("uv", "run", "--locked", "ttc", *args)


def store(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def fetch(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": default_user_agent()})
    with urlopen(request, timeout=60) as response:
        if urlsplit(response.geturl()).hostname != urlsplit(url).hostname:
            raise RuntimeError(f"Cross-host redirect: {url}")
        data: bytes = response.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise RuntimeError(f"robots.txt too large: {url}")
    return data


def verify(path: Path, expected: str) -> None:
    if not path.is_file() or file_digest(path, "sha256") != expected:
        raise RuntimeError(f"Missing or mismatched pinned file: {path}")


def locate(filename: str, digest: str) -> Path | None:
    """An earlier copy of a pinned file under ~/ttc (for example the v0.2.1 build)."""
    base = Path.home() / "ttc"
    if base.exists():
        for candidate in base.rglob(filename):
            if candidate.is_file() and file_digest(candidate, "sha256") == digest:
                return candidate
    return None


def hf(*args: str) -> None:
    if shutil.which("hf"):
        cmd("hf", *args)
    else:
        cmd("uvx", "--from", "huggingface_hub", "hf", *args)


def model() -> None:
    path = ROOT / "models/glotlid/model_v4.bin"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        previous = locate(path.name, MODEL_HASH)
        if previous:
            shutil.copyfile(previous, path)
        else:
            partial = path.with_suffix(".partial")
            cmd("curl", "-fL", "--retry", "3", "-C", "-", "-o", str(partial), MODEL_URL)
            verify(partial, MODEL_HASH)
            partial.replace(path)
    verify(path, MODEL_HASH)


def parent() -> Path:
    manifest = locate("release.json", PARENT_HASH)
    folder = manifest.parent if manifest else ROOT / f"data/parent/{PARENT_NAME}"
    if not (folder / "release.json").exists():
        hf(
            "download", REPO, "--repo-type", "dataset", "--revision", PARENT_REV,
            "--local-dir", str(folder),
        )  # fmt: skip
    verify(folder / "release.json", PARENT_HASH)
    return folder


def negative_index() -> Path:
    found = locate("exclusions.parquet", NEGATIVE_HASH)
    if found is None:
        private = ROOT / "data/private"
        hf(
            "download", WITHHELD, "v0.2/exclusions.parquet", "--repo-type", "dataset",
            "--revision", NEGATIVE_REV, "--local-dir", str(private),
        )  # fmt: skip
        found = private / "v0.2/exclusions.parquet"
    verify(found, NEGATIVE_HASH)
    return found


def journal(key: str, day: str) -> Path:
    """Capture and run one journal; returns its run directory."""
    profile = PROFILES[key]
    robots = ROOT / f"data/robots/{key}-robots-{day}.txt"
    if not robots.exists():
        store(robots, fetch(f"https://{profile.host}/robots.txt"))
    verify(robots, profile.robots_sha256)
    license_page = ROOT / f"data/license-pages/{key}-license-{day}.html"
    if not license_page.exists():
        ttc("license-snapshot", f"journal_{key}", str(license_page))
    capture = ROOT / f"data/journals/{key}-{day}"
    done = capture / "done"
    if not done.exists():
        resume = ("--resume",) if capture.exists() and any(capture.iterdir()) else ()
        args = ("journal-capture", key, str(robots), str(capture), "--fetch-date", day)
        print("RUN ttc", " ".join(args + resume), flush=True)
        status = subprocess.run(
            ["uv", "run", "--locked", "ttc", *args, *resume], cwd=ROOT, check=False
        ).returncode
        if status == BLOCKED_EXIT:
            print(f"BLOCKED {key}: see {capture / 'blocked.json'}", flush=True)
            sys.exit(BLOCKED_EXIT)
        if status:
            raise RuntimeError(f"journal-capture {key} failed with status {status}")
        store(done, f"{day}\n".encode())
    run_id = f"{key}-{day}-v022"
    text = (ROOT / f"configs/journal_{key}.toml").read_text(encoding="utf-8")
    text = text.replace(CONFIG_DATE, day)
    text = re.sub(r'^run_id = ".*"$', f'run_id = "{run_id}"', text, flags=re.M)
    config = ROOT / f"configs/v022-journal_{key}-{day}.toml"
    if config.exists() and config.read_text(encoding="utf-8") != text:
        raise RuntimeError(f"Run configuration changed: {config}")
    store(config, text.encode())
    run = ROOT / f"data/interim/journal_{key}/{run_id}"
    if not (run / "run.json").exists():
        ttc("run", str(config), *(("--resume",) if run.exists() else ()))
    return run


def rejections(run: Path) -> dict[str, int]:
    """Rejected documents of a run by reason (the records hold no text)."""
    counts: Counter[str] = Counter()
    for path in sorted((run / "rejections").rglob("*.jsonl.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                metadata = json.loads(line).get("metadata", {})
                info = metadata.get("ttc_rejection") or {}
                counts[str(info.get("reason") or path.parent.name)] += 1
    return dict(counts.most_common())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=date.today().isoformat())
    args = parser.parse_args()
    day = date.fromisoformat(args.date).isoformat()
    os.chdir(ROOT)
    os.umask(0o077)
    model()
    parent_dir = parent()
    negative = negative_index()
    index = ROOT / f"data/private/{PARENT_NAME}-index.sqlite"
    if not index.exists():
        ttc(
            "baseline-index", str(parent_dir), str(index),
            "--revision", PARENT_REV, "--manifest-sha256", PARENT_HASH,
        )  # fmt: skip
    runs = {}
    for key in JOURNALS:
        runs[PROFILES[key].source_id] = journal(key, day)
        print("DONE", key, flush=True)
    processed = ROOT / f"data/processed/{NAME}-dev"
    review = ROOT / f"data/review/{NAME}"
    release = ROOT / f"data/release/{NAME}"
    if not review.exists():
        ttc("review-sample", str(processed), str(review), "--size", "30", "--seed", "20261223")
    if not release.exists():
        ttc(
            "release", str(processed), str(release), "--name", NAME,
            "--parent", str(parent_dir), "--parent-revision", PARENT_REV,
            "--parent-manifest-sha256", PARENT_HASH, "--baseline-index", str(index),
            "--negative-index", str(negative), "--domains", "configs/commoncrawl_domains.toml",
        )  # fmt: skip
    manifest = json.loads((release / "release.json").read_text(encoding="utf-8"))
    added = manifest["incremental"]["added_sources"]
    provenance = release / f"provenance/{NAME}"
    if not provenance.exists():
        run_args = tuple(value for sid in added for value in ("--run", str(runs[sid])))
        ttc(
            "provenance", str(release), str(provenance), *run_args,
            "--withheld", str(ROOT / f"data/withheld/{NAME}"),
        )  # fmt: skip
    cmd("bash", "scripts/publish-release.sh", str(release), "--check-only")
    summary = {
        "pipeline_version": manifest.get("pipeline_version"),
        "sources": [s for s in manifest["sources"] if s["source_id"] in added],
        "rejections": {sid: rejections(run) for sid, run in runs.items()},
    }
    store(ROOT / f"data/review/{NAME}-summary.json", json.dumps(summary, indent=1).encode())
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
    print("READY_FOR_REVIEW", review, flush=True)


if __name__ == "__main__":
    main()
