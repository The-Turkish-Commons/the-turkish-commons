"""Prepare the v0.2.4 candidate on a network-enabled processing host.

v0.2.4 is an additive release on v0.2.3: it adds the five open-access journals and the Zenodo
publications that passed docs/source-audit-v0.2.4.md (JOURNALS and ZENODO below). For each
journal the script

1. fetches robots.txt and stops unless it is byte for byte the reviewed file (pinned SHA-256);
2. saves a dated copy of the journal's license page (``ttc license-snapshot``) and stops unless
   the copy still carries the license the audit recorded (``LICENSE_MARKS``);
3. captures the journal (``ttc journal-capture``: OAI-PMH, article pages and article PDFs, one
   request at a time; resumable);
4. runs it (``ttc run``) with a dated copy of its config in configs/.

For Zenodo it fetches and checks robots.txt the same way, captures the listed records
(``ttc zenodo-capture``: record JSON and PDF, at least 10 s apart; resumable) and runs the source.

It then draws review samples, assembles the release on the pinned v0.2.3 parent, gathers the
provenance and runs ``scripts/publish-release.sh --check-only``. Nothing is uploaded. Every step
is skipped when its output already exists, so the script can be run again after a failure.

    uv run --locked python scripts/prepare-v024.py [--date YYYY-MM-DD] [--drop KEY ...]

A source that blocks the capture (HTTP 401/403/429 or a bot check) stops the script with exit
status 3 and is not retried or worked around: report it, and run the script again with
``--drop KEY`` (a journal key, or ``zenodo``). A license page that no longer reads as audited stops
it with exit status 4: the source is reviewed again before it goes in. A host that does not answer
(a timeout, a refused or reset connection, a server error) is tried twice more, 30 s and 120 s
later; a source whose host still does not answer is left out (``DROPPED KEY: unreachable``) and
named in the summary, and the script goes on with the others.

No source is a web source, so no negative index is needed: an additive release needs the
parent's negative index only for new web sources (``incremental.py``), and the parent's stays
recorded in the release.
"""

from __future__ import annotations

import argparse
import gzip
import html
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
from the_turkish_commons.sources.journal import PROFILES

ROOT = Path(__file__).resolve().parents[1]
NAME = "v0.2.4"
PARENT_NAME = "v0.2.3"
PARENT_REV = "5f01060fddc9a68f0b144ad7f7560264aa98e926"
PARENT_HASH = "b542fa95b106add0884a6c99bee73be9142b62d0a29934e933085bddcbc7ca38"
MODEL_HASH = "8885cf6216d3da75aa684fd9f829737f54dc6f26ad865fd1eca85cdbc1358e3c"
MODEL_URL = (
    "https://huggingface.co/cis-lmu/glotlid/resolve/"
    "3895306d5b941d8847d61ab162f68be3aac1964e/model_v4.bin"
)
REPO = "the-turkish-commons/the-turkish-commons"
CONFIG_DATE = "2026-12-28"
"""The date in the reviewed configs/journal_<key>.toml and zenodo_tr.toml paths, replaced by the
run date."""
JOURNALS = ("aharde", "atlantis", "turmr", "fsm", "ibn_haldun")
"""The journals that passed the v0.2.4 source audit."""
ZENODO = "zenodo"
ZENODO_RECORDS = "configs/zenodo-records-v0.2.4.txt"
LICENSE_MARKS = {
    "aharde": ("creativecommons.org/licenses/by/4.0",),
    "atlantis": ("creativecommons.org/licenses/by/4.0",),
    "turmr": ("creativecommons.org/licenses/by/4.0",),
    "fsm": ("creativecommons.org/licenses/by-sa/4.0",),
    "ibn_haldun": ("aynı lisans",),
}
"""What each license page said at the audit (docs/source-audit-v0.2.4.md): every mark must still
be in the dated copy. FSM and İbn Haldun go in under the conflicting-signals rule because of
these marks (a CC BY-SA 4.0 link; a "same license" condition)."""
NOT_ACCEPTED = re.compile(r"licenses/by-nc|licenses/by-nd|tüm hakları saklıdır", re.I)
"""Terms that must not appear on a license page: NC, ND or all rights reserved."""
BLOCKED_EXIT = 3
CHANGED_EXIT = 4
TIMEOUTS = {"ibn_haldun": 240.0}
"""Seconds to wait on a slow host (the commands' defaults otherwise: 60 s, 120 s for Zenodo).
İbn Haldun's site took about 1.5 minutes to answer on 2026-12-28."""
RETRY_DELAYS = (30, 120)
"""Seconds to wait before the second and third try of a step whose host did not answer."""
NETWORK_FAILURE = re.compile(
    r"request failed|giving up after|unreachable|timed out|URLError|connection (?:reset|refused)|"
    r"name or service not known|temporary failure in name resolution|HTTP 5\d\d",
    re.I,
)
"""What a failed ttc step prints when the source's host did not answer."""


class Unreachable(RuntimeError):
    """A source's host did not answer after every try: the source is left out and reported."""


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
    """A robots.txt, tried three times when the host does not answer (``Unreachable``)."""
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
    raise Unreachable(f"{url}: {problem}")


def network_step(name: str, args: Sequence[str], output: Path | None = None) -> int:
    """Run a ttc step that talks to a source's host and return its exit status (0 or 3).

    A failure that reads as the host not answering is tried again after a pause, with
    ``--resume`` when ``output`` already holds a partial capture; if every try fails so,
    ``Unreachable``. Any other failure stops the script."""
    tail: deque[str] = deque(maxlen=40)
    for delay in (0, *RETRY_DELAYS):
        if delay:
            pause(delay, name)
        resume = ("--resume",) if output and output.exists() and any(output.iterdir()) else ()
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
    raise Unreachable(f"{name}: {last}")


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


def check_license_page(key: str, path: Path) -> None:
    """Stop (exit 4) unless the dated license page copy still reads as audited."""
    text = html.unescape(path.read_text(encoding="utf-8", errors="replace"))
    missing = [mark for mark in LICENSE_MARKS[key] if mark.casefold() not in text.casefold()]
    found = NOT_ACCEPTED.search(text)
    if missing or found:
        print(f"LICENSE_CHANGED {key}: missing {missing}, found {found and found.group(0)!r}")
        print(f"Review {path} before the source goes in, or run again with --drop {key}.")
        sys.exit(CHANGED_EXIT)


def capture(name: str, args: tuple[str, ...], output: Path, day: str) -> None:
    """Run a capture command to completion (resuming), stopping the script on a block."""
    done = output / "done"
    if done.exists():
        return
    if network_step(f"capture {name}", args, output) == BLOCKED_EXIT:
        print(f"BLOCKED {name}: see {output / 'blocked.json'}", flush=True)
        sys.exit(BLOCKED_EXIT)
    store(done, f"{day}\n".encode())


def run_config(template: str, name: str, source: str, run_id: str, day: str) -> Path:
    """Write the dated run config and run it; returns the run directory."""
    text = (ROOT / f"configs/{template}.toml").read_text(encoding="utf-8")
    text = text.replace(CONFIG_DATE, day)
    text = re.sub(r'^run_id = ".*"$', f'run_id = "{run_id}"', text, flags=re.M)
    config = ROOT / f"configs/v024-{name}-{day}.toml"
    if config.exists() and config.read_text(encoding="utf-8") != text:
        raise RuntimeError(f"Run configuration changed: {config}")
    store(config, text.encode())
    run = ROOT / f"data/interim/{source}/{run_id}"
    if not (run / "run.json").exists():
        ttc("run", str(config), *(("--resume",) if run.exists() else ()))
    return run


def zenodo_source(day: str) -> Path:
    """Capture and run the Zenodo publications; returns the run directory."""
    robots = ROOT / f"data/robots/zenodo-robots-{day}.txt"
    if not robots.exists():
        store(robots, fetch("https://zenodo.org/robots.txt"))
    verify(robots, zenodo.ROBOTS_SHA256)
    output = ROOT / f"data/zenodo/zenodo-{day}"
    args = ("zenodo-capture", ZENODO_RECORDS, str(robots), str(output), "--fetch-date", day)
    capture(ZENODO, args, output, day)
    return run_config("zenodo_tr", "zenodo_tr", "zenodo", f"zenodo-{day}-v024", day)


def journal(key: str, day: str) -> Path:
    """Capture and run one journal; returns its run directory."""
    profile = PROFILES[key]
    timeout = TIMEOUTS.get(key, 60.0)
    wait = ("--timeout", str(timeout))
    robots = ROOT / f"data/robots/{key}-robots-{day}.txt"
    if not robots.exists():
        store(robots, fetch(f"https://{profile.host}/robots.txt", timeout))
    verify(robots, profile.robots_sha256)
    license_page = ROOT / f"data/license-pages/{key}-license-{day}.html"
    if not license_page.exists():
        snapshot = ("license-snapshot", f"journal_{key}", str(license_page), *wait)
        network_step(f"license page {key}", snapshot)
    check_license_page(key, license_page)
    output = ROOT / f"data/journals/{key}-{day}"
    args = ("journal-capture", key, str(robots), str(output), "--fetch-date", day, *wait)
    capture(key, args, output, day)
    return run_config(
        f"journal_{key}", f"journal_{key}", f"journal_{key}", f"{key}-{day}-v024", day
    )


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
    parser.add_argument(
        "--drop", action="append", default=[], choices=(*JOURNALS, ZENODO),
        help="leave out a source that blocked the capture or failed its review",
    )  # fmt: skip
    args = parser.parse_args()
    day = date.fromisoformat(args.date).isoformat()
    dropped = set(args.drop)
    os.chdir(ROOT)
    os.umask(0o077)
    model()
    parent_dir = parent()
    index = ROOT / f"data/private/{PARENT_NAME}-index.sqlite"
    if not index.exists():
        ttc(
            "baseline-index", str(parent_dir), str(index),
            "--revision", PARENT_REV, "--manifest-sha256", PARENT_HASH,
        )  # fmt: skip
    runs = {}
    unreachable: dict[str, str] = {}
    for key in (*JOURNALS, ZENODO):
        if key in dropped:
            print("DROPPED", key, flush=True)
            continue
        try:
            if key == ZENODO:
                runs[zenodo.SOURCE_ID] = zenodo_source(day)
            else:
                runs[PROFILES[key].source_id] = journal(key, day)
        except Unreachable as error:
            unreachable[key] = str(error)
            print(f"DROPPED {key}: unreachable: {error}", flush=True)
            continue
        print("DONE", key, flush=True)
    processed = ROOT / f"data/processed/{NAME}-dev"
    review = ROOT / f"data/review/{NAME}"
    release = ROOT / f"data/release/{NAME}"
    if not review.exists():
        ttc("review-sample", str(processed), str(review), "--size", "30", "--seed", "20261228")
    if not release.exists():
        ttc(
            "release", str(processed), str(release), "--name", NAME,
            "--parent", str(parent_dir), "--parent-revision", PARENT_REV,
            "--parent-manifest-sha256", PARENT_HASH, "--baseline-index", str(index),
            "--domains", "configs/commoncrawl_domains.toml",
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
        "dropped": sorted(dropped),
        "unreachable": unreachable,
        "sources": [s for s in manifest["sources"] if s["source_id"] in added],
        "rejections": {sid: rejections(run) for sid, run in runs.items()},
    }
    store(ROOT / f"data/review/{NAME}-summary.json", json.dumps(summary, indent=1).encode())
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
    print("READY_FOR_REVIEW", review, flush=True)


if __name__ == "__main__":
    main()
