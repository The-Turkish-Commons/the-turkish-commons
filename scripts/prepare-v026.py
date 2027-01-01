"""Prepare the v0.2.6 candidate on a network-enabled processing host.

v0.2.6 is an additive release on v0.2.5: it adds the third reviewed list of open-access Turkish
publications on Zenodo (``configs/zenodo-records-v0.2.6.txt``, docs/source-audit-v0.2.6.md) as a
new source, ``zenodo_tr_3``; an additive release adds only sources its parent does not have, so
the list cannot join ``zenodo_tr`` or ``zenodo_tr_2``. The script

1. fetches zenodo.org/robots.txt and stops unless it is byte for byte the reviewed file;
2. captures the listed records (``ttc zenodo-capture``: record JSON and PDF, one request at a
   time and at least 10 s apart; resumable; about 20 s a record, so the 11,318 records take
   about two and a half days);
3. runs the source (``ttc run``) with a dated copy of ``configs/zenodo_tr_3.toml``;
4. draws review samples, assembles the release on the pinned v0.2.5 parent, gathers the
   provenance and runs ``scripts/publish-release.sh --check-only``;
5. scans the new documents for participant data (``scripts/scan-participants.py``) for the
   review before publication.

Nothing is uploaded. Every step is skipped when its output already exists, so the script can be
run again after a failure, with the same ``--date``.

    uv run --locked python scripts/prepare-v026.py --date YYYY-MM-DD

A block (HTTP 401/403/429 or a bot check) stops the script with exit status 3 and is not retried
or worked around: report it. The capture runs for days, so a host that does not answer is tried
again for about four hours (``RETRY_DELAYS``), resuming the capture each time; if it still does
not answer, the script stops. A second copy of the script refuses to start while one runs.

The source is not a web source, so no negative index is needed (``incremental.py``).
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, deque
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from the_turkish_commons.download import default_user_agent, file_digest
from the_turkish_commons.sources import zenodo

ROOT = Path(__file__).resolve().parents[1]
NAME = "v0.2.6"
PARENT_NAME = "v0.2.5"
PARENT_REV = "ddd64f181ee310b73a65e39e27311c4917a26e5c"
PARENT_HASH = "6d850b59b6bc275cdb6a38c4580362032fe05a0a47b9df6ce3e1a5cf28e60ac5"
MODEL_HASH = "8885cf6216d3da75aa684fd9f829737f54dc6f26ad865fd1eca85cdbc1358e3c"
MODEL_URL = (
    "https://huggingface.co/cis-lmu/glotlid/resolve/"
    "3895306d5b941d8847d61ab162f68be3aac1964e/model_v4.bin"
)
REPO = "the-turkish-commons/the-turkish-commons"
SOURCE_ID = "zenodo_tr_3"
CONFIG = "zenodo_tr_3"
CONFIG_DATE = "2027-01-01"
"""The date in the reviewed configs/zenodo_tr_3.toml paths, replaced by the run date."""
RECORDS = "configs/zenodo-records-v0.2.6.txt"
RECORDS_SHA256 = "9c183c32a119f9981bd0eddd2535a48fc05b9d7497b058c1e37b9f60be843ffd"
"""The reviewed record list; the capture refuses a list that changed."""
BLOCKED_EXIT = 3
RETRY_DELAYS = (30, 120, 600, 1800, 1800, 3600, 3600, 3600)
"""Seconds to wait before each further try of a step whose host did not answer: the capture runs
for days, so an outage of a few hours does not stop it."""
NETWORK_FAILURE = re.compile(
    r"request failed|giving up after|unreachable|timed out|URLError|connection (?:reset|refused)|"
    r"name or service not known|temporary failure in name resolution|HTTP 5\d\d",
    re.I,
)
"""What a failed ttc step prints when the source's host did not answer."""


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


def pause(delay: int, what: str) -> None:
    print(f"RETRY {what} in {delay} s", flush=True)
    time.sleep(delay)


def fetch(url: str, timeout: float = 60.0) -> bytes:
    """A robots.txt, tried three times when the host does not answer."""
    problem: Exception | None = None
    for delay in (0, *RETRY_DELAYS):
        if delay:
            pause(delay, url)
        request = Request(url, headers={"User-Agent": default_user_agent()})
        try:
            with urlopen(request, timeout=timeout) as response:
                if urlsplit(response.geturl()).hostname != urlsplit(url).hostname:
                    raise RuntimeError(f"Cross-host redirect: {url}")
                data: bytes = response.read(1024 * 1024 + 1)
        except HTTPError as error:
            if error.code < 500:
                raise
            problem = error
            continue
        except (URLError, TimeoutError, ConnectionError) as error:
            problem = error
            continue
        if len(data) > 1024 * 1024:
            raise RuntimeError(f"robots.txt too large: {url}")
        return data
    raise RuntimeError(f"{url} did not answer: {problem}")


def network_step(name: str, args: Sequence[str], output: Path) -> int:
    """Run a ttc capture and return its exit status (0 or 3); retried with ``--resume`` when the
    host did not answer. Any other failure, or the last failure, stops the script."""
    tail: deque[str] = deque(maxlen=40)
    for delay in (0, *RETRY_DELAYS):
        if delay:
            pause(delay, name)
        resume = ("--resume",) if output.exists() and any(output.iterdir()) else ()
        command = ["uv", "run", "--locked", "ttc", *args, *resume]
        print("RUN ttc", " ".join(command[4:]), flush=True)
        tail.clear()
        with subprocess.Popen(
            command, cwd=ROOT, stderr=subprocess.PIPE, text=True, errors="replace"
        ) as process:
            assert process.stderr is not None
            for line in process.stderr:
                sys.stderr.write(line)
                tail.append(line)
        sys.stderr.flush()
        if process.returncode in (0, BLOCKED_EXIT):
            return process.returncode
        if not NETWORK_FAILURE.search("".join(tail)):
            raise RuntimeError(f"{name} failed with status {process.returncode}")
    last = next((line.strip() for line in reversed(tail) if line.strip()), "")
    raise RuntimeError(f"{name}: the host did not answer: {last}")


def verify(path: Path, expected: str) -> None:
    if not path.is_file() or file_digest(path, "sha256") != expected:
        raise RuntimeError(f"Missing or mismatched pinned file: {path}")


def locate(filename: str, digest: str) -> Path | None:
    """An earlier copy of a pinned file under ~/ttc (for example the v0.2.5 build)."""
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


def run_config(day: str) -> Path:
    """Write the dated run config and run it; returns the run directory."""
    run_id = f"zenodo-{day}-v026"
    text = (ROOT / f"configs/{CONFIG}.toml").read_text(encoding="utf-8")
    text = text.replace(CONFIG_DATE, day)
    text = re.sub(r'^run_id = ".*"$', f'run_id = "{run_id}"', text, flags=re.M)
    config = ROOT / f"configs/v026-{CONFIG}-{day}.toml"
    if config.exists() and config.read_text(encoding="utf-8") != text:
        raise RuntimeError(f"Run configuration changed: {config}")
    store(config, text.encode())
    run = ROOT / f"data/interim/zenodo/{run_id}"
    if not (run / "run.json").exists():
        ttc("run", str(config), *(("--resume",) if run.exists() else ()))
    return run


def zenodo_source(day: str) -> Path:
    """Capture and run the listed records; returns the run directory."""
    verify(ROOT / RECORDS, RECORDS_SHA256)
    robots = ROOT / f"data/robots/zenodo-robots-{day}.txt"
    if not robots.exists():
        store(robots, fetch("https://zenodo.org/robots.txt"))
    verify(robots, zenodo.ROBOTS_SHA256)
    output = ROOT / f"data/zenodo/zenodo-{day}"
    done = output / "done"
    if not done.exists():
        args = ("zenodo-capture", RECORDS, str(robots), str(output), "--fetch-date", day)
        if network_step("capture zenodo", args, output) == BLOCKED_EXIT:
            print(f"BLOCKED zenodo: see {output / 'blocked.json'}", flush=True)
            sys.exit(BLOCKED_EXIT)
        store(done, f"{day}\n".encode())
    decisions = Counter(
        json.loads(line)["reason"] or "in_scope"
        for line in (output / "records.jsonl").read_text(encoding="utf-8").splitlines()
    )
    print("CAPTURED", json.dumps(dict(decisions.most_common())), flush=True)
    return run_config(day)


def rejections(run: Path) -> dict[str, int]:
    """Rejected documents of a run by reason (the records hold no text)."""
    counts: Counter[str] = Counter()
    for path in sorted((run / "rejections").rglob("*.jsonl.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                record = json.loads(line)
                step = record.get("step") or path.parent.name
                counts[f"{step}:{record.get('reason')}"] += 1
    return dict(counts.most_common())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=date.today().isoformat())
    args = parser.parse_args()
    day = date.fromisoformat(args.date).isoformat()
    os.chdir(ROOT)
    os.umask(0o077)
    lock_path = ROOT / f"data/private/prepare-{NAME}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = lock_path.open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f"Another prepare-{NAME} run holds {lock_path}")
    model()
    parent_dir = parent()
    index = ROOT / f"data/private/{PARENT_NAME}-index.sqlite"
    if not index.exists():
        ttc(
            "baseline-index", str(parent_dir), str(index),
            "--revision", PARENT_REV, "--manifest-sha256", PARENT_HASH,
        )  # fmt: skip
    run = zenodo_source(day)
    print("DONE zenodo", flush=True)
    processed = ROOT / f"data/processed/{NAME}-dev"
    review = ROOT / f"data/review/{NAME}"
    release = ROOT / f"data/release/{NAME}"
    if not review.exists():
        ttc("review-sample", str(processed), str(review), "--size", "30", "--seed", "20270101")
    if not release.exists():
        ttc(
            "release", str(processed), str(release), "--name", NAME,
            "--parent", str(parent_dir), "--parent-revision", PARENT_REV,
            "--parent-manifest-sha256", PARENT_HASH, "--baseline-index", str(index),
            "--domains", "configs/commoncrawl_domains.toml",
        )  # fmt: skip
    manifest = json.loads((release / "release.json").read_text(encoding="utf-8"))
    added = manifest["incremental"]["added_sources"]
    if added != [SOURCE_ID]:
        raise RuntimeError(f"Unexpected added sources: {added}")
    provenance = release / f"provenance/{NAME}"
    if not provenance.exists():
        ttc(
            "provenance", str(release), str(provenance), "--run", str(run),
            "--withheld", str(ROOT / f"data/withheld/{NAME}"),
        )  # fmt: skip
    cmd("bash", "scripts/publish-release.sh", str(release), "--check-only")
    participants = ROOT / f"data/review/{NAME}-participants.json"
    if not participants.exists():
        cmd(
            "uv", "run", "--locked", "python", "scripts/scan-participants.py", str(release),
            str(participants),
        )  # fmt: skip
    scan = json.loads(participants.read_text(encoding="utf-8"))
    summary = {
        "pipeline_version": manifest.get("pipeline_version"),
        "sources": [s for s in manifest["sources"] if s["source_id"] in added],
        "added_documents": manifest["incremental"]["added_documents"],
        "baseline_matches": manifest["incremental"].get("baseline_matches"),
        "rejections": rejections(run),
        "participants": scan["totals"],
    }
    store(ROOT / f"data/review/{NAME}-summary.json", json.dumps(summary, indent=1).encode())
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
    print("READY_FOR_REVIEW", review, flush=True)


if __name__ == "__main__":
    main()
