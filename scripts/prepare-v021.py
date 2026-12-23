"""Prepare a fresh v0.2.1 candidate on a network-enabled processing host."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from lxml import html

from the_turkish_commons.core.optout import (
    blocked_ai_crawlers,
    content_signal_opt_outs,
    is_allowed,
    parse_robots,
)
from the_turkish_commons.download import default_user_agent, file_digest
from the_turkish_commons.sources.open_web import PROFILES, capture_pages
from the_turkish_commons.sources.openstreetmap_wiki import ROBOTS_SHA256

ROOT = Path(__file__).resolve().parents[1]
PARENT_REV = "888ac1e090f7aec22a48d6793daed9ff20750d97"
PARENT_HASH = "c97e01e17ede21268c1a33d6bc41c313e83417ff1fe9f643f31388ff7380a880"
MODEL_HASH = "8885cf6216d3da75aa684fd9f829737f54dc6f26ad865fd1eca85cdbc1358e3c"
MODEL_URL = (
    "https://huggingface.co/cis-lmu/glotlid/resolve/"
    "3895306d5b941d8847d61ab162f68be3aac1964e/model_v4.bin"
)
NEGATIVE_HASH = "61db78d2ce1bc19c6d7a71e58bef5be09656aa1d5ecb03ebf82feeac53093b4c"
REPO = "the-turkish-commons/the-turkish-commons"
WITHHELD = "the-turkish-commons/provenance-withheld"
SOURCES = ("kilavuzlar", "zemin", "kadikoy", "konya", "osm-wiki")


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
        data = response.read(24 * 1024 * 1024 + 1)
        if len(data) > 24 * 1024 * 1024:
            raise RuntimeError(f"Discovery response too large: {url}")
        return data


class Discovery:
    def __init__(self, name: str, robots_path: Path) -> None:
        self.profile = PROFILES[name]
        self.robots = parse_robots(robots_path.read_text(encoding="utf-8"))
        self.last = time.monotonic()

    def page(self, url: str) -> html.HtmlElement:
        parts = urlsplit(url)
        route = parts.path + (f"?{parts.query}" if parts.query else "")
        group = self.robots.group_for("TTC")
        if (
            parts.scheme != "https"
            or parts.hostname != self.profile.host
            or (group and not is_allowed(group[1], route))
            or blocked_ai_crawlers(self.robots, route)
            or content_signal_opt_outs(self.robots)
        ):
            raise RuntimeError(f"Discovery blocked: {url}")
        time.sleep(max(0.0, self.profile.minimum_interval - (time.monotonic() - self.last)))
        data = fetch(url)
        self.last = time.monotonic()
        return html.fromstring(data)

    def links(self, page: html.HtmlElement, base: str) -> list[str]:
        results = []
        for href in page.xpath("//a/@href"):
            url = urljoin(base, href)
            parts = urlsplit(url)
            if parts.scheme == "https" and parts.hostname == self.profile.host:
                results.append(url.split("#", 1)[0])
        return results

    def manifest(self, name: str) -> list[dict[str, str]]:
        entries: dict[str, str] = {}
        home = self.profile.home.rstrip("/")
        if name == "kilavuzlar":
            base = home + "/"
            scope = re.compile(r"^/kilavuzlar/(docker|linux|cpp|emacs|sanallastirma|vim)(/.*)?$")
            for url in self.links(self.page(base), base):
                parts = urlsplit(url)
                if scope.fullmatch(parts.path) and "lang=en" not in parts.query:
                    canonical = f"https://{parts.hostname}{parts.path}"
                    kind = "overview" if parts.path.rstrip("/").count("/") == 2 else "guide"
                    entries[canonical] = kind
            entries[base] = "overview"
            minimum = 20
        elif name == "zemin":
            base = home + "/index.php/pub/issue/archive"
            issue_pattern = re.compile(r"^/index.php/pub/issue/view/\d+/?$")
            article_pattern = re.compile(r"^/index.php/pub/article/view/\d+/?$")
            issues = sorted(
                {
                    url
                    for url in self.links(self.page(base), base)
                    if issue_pattern.fullmatch(urlsplit(url).path)
                }
            )
            if len(issues) < 10:
                raise RuntimeError(f"Unexpected Zemin issue count: {len(issues)}")
            sections = {
                "Makaleler": "research_article",
                "Araştırma Makaleleri": "research_article",
                "Araştırma Notları": "research_note",
            }
            for issue in issues:
                kind = None
                for elem in self.page(issue).xpath("//h2 | //a[@href]"):
                    if elem.tag == "h2":
                        kind = sections.get(" ".join(elem.text_content().split()))
                    elif kind:
                        url = urljoin(issue, elem.get("href"))
                        parts = urlsplit(url)
                        if parts.hostname == self.profile.host and article_pattern.fullmatch(
                            parts.path
                        ):
                            entries[f"https://{parts.hostname}{parts.path.rstrip('/')}"] = kind
            minimum = 70
        else:
            base = home + "/tr/dataset/"
            pattern = re.compile(r"^/tr/dataset/[^/]+/?$")
            for page_number in range(1, 61):
                count = len(entries)
                for url in self.links(self.page(f"{base}?page={page_number}"), base):
                    parts = urlsplit(url)
                    if pattern.fullmatch(parts.path) and self.profile.allows_path(parts.path):
                        canonical = f"https://{parts.hostname}{parts.path.rstrip('/')}"
                        entries[canonical] = "dataset_description"
                if len(entries) == count:
                    break
            else:
                raise RuntimeError(f"Catalog pagination did not terminate: {name}")
            for suffix in ("/tr/faq", "/tr/user-guide"):
                entries[home + suffix] = "portal_guide"
            minimum = 130 if name == "kadikoy" else 200
        if len(entries) < minimum:
            raise RuntimeError(f"Incomplete {name} discovery: {len(entries)} < {minimum}")
        return [
            {
                "url": url,
                "source_doc_id": hashlib.sha256(url.encode()).hexdigest(),
                "content_kind": kind,
            }
            for url, kind in sorted(entries.items())
            if self.profile.allows_path(urlsplit(url).path)
        ]


def verify(path: Path, expected: str) -> None:
    if not path.is_file() or file_digest(path, "sha256") != expected:
        raise RuntimeError(f"Missing or mismatched pinned file: {path}")


def locate(filename: str, digest: str) -> Path | None:
    base = Path.home() / "ttc" / "phase3"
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



def archive_superseded_quality(day: str) -> None:
    """Move the superseded candidate aside once, retaining captures and run evidence."""
    archive = ROOT / "data/private" / f"v021-before-quality-cleanup-{day}"
    marker = archive / "migration-complete"
    if marker.exists():
        return
    paths = (
        "data/processed/v0.2.1-dev/cc_by/opendata_kadikoy",
        "data/processed/v0.2.1-dev/cc_by_sa/kilavuzlar",
        "data/processed/v0.2.1-dev/cc_by_sa/openstreetmap_wiki_tr",
        "data/review/v0.2.1-recovery",
        "data/release/v0.2.1",
        "data/withheld/v0.2.1",
    )
    for relative in paths:
        current = ROOT / relative
        previous = archive / relative
        if current.exists():
            if previous.exists():
                raise RuntimeError(f"Ambiguous recovery state: {current} and {previous}")
            previous.parent.mkdir(parents=True, exist_ok=True)
            current.rename(previous)
            print("ARCHIVED", relative, flush=True)
    store(marker, b"quality-cleanup-v4\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=date.today().isoformat())
    args = parser.parse_args()
    day = date.fromisoformat(args.date).isoformat()
    os.chdir(ROOT)
    os.umask(0o077)
    model = ROOT / "models/glotlid/model_v4.bin"
    if not model.exists():
        model.parent.mkdir(parents=True, exist_ok=True)
        previous = locate(model.name, MODEL_HASH)
        if previous:
            shutil.copyfile(previous, model)
        else:
            partial = model.with_suffix(".partial")
            cmd("curl", "-fL", "--retry", "3", "-C", "-", "-o", str(partial), MODEL_URL)
            verify(partial, MODEL_HASH)
            partial.replace(model)
    verify(model, MODEL_HASH)
    parent_manifest = locate("release.json", PARENT_HASH)
    parent = parent_manifest.parent if parent_manifest else ROOT / "data/parent/v0.2"
    if not (parent / "release.json").exists():
        hf(
            "download",
            REPO,
            "--repo-type",
            "dataset",
            "--revision",
            PARENT_REV,
            "--local-dir",
            str(parent),
        )
    verify(parent / "release.json", PARENT_HASH)
    negative = locate("exclusions.parquet", NEGATIVE_HASH)
    if negative is None:
        private = ROOT / "data/private"
        hf(
            "download",
            WITHHELD,
            "v0.2/exclusions.parquet",
            "--repo-type",
            "dataset",
            "--revision",
            "26b7bc78f54ad0f63febd508586ccddc345970a7",
            "--local-dir",
            str(private),
        )
        negative = private / "v0.2/exclusions.parquet"
    verify(negative, NEGATIVE_HASH)
    index = ROOT / "data/private/v0.2-index.sqlite"
    if not index.exists():
        ttc(
            "baseline-index",
            str(parent),
            str(index),
            "--revision",
            PARENT_REV,
            "--manifest-sha256",
            PARENT_HASH,
        )
    archive_superseded_quality(day)
    runs = {}
    for name in SOURCES:
        osm = name == "osm-wiki"
        source = "openstreetmap_wiki" if osm else PROFILES[name].source
        sid = "openstreetmap_wiki_tr" if osm else PROFILES[name].source_id
        cfg_name = "openstreetmap_wiki_tr" if osm else source
        base_cfg = ROOT / f"configs/{cfg_name}.toml"
        robots = ROOT / f"data/robots/{name}-robots-{day}.txt"
        pinned = ROBOTS_SHA256 if osm else PROFILES[name].robots_sha256
        host = "wiki.openstreetmap.org" if osm else PROFILES[name].host
        if not robots.exists():
            store(robots, fetch(f"https://{host}/robots.txt"))
        verify(robots, pinned)
        license_path = ROOT / f"data/license-pages/{name}-license-{day}.html"
        license_path.parent.mkdir(parents=True, exist_ok=True)
        if not license_path.exists():
            ttc("license-snapshot", source, str(license_path))
        if not osm:
            url_list = ROOT / f"data/urls/{name}-{day}.jsonl"
            capture = ROOT / f"data/open-web/{name}-{day}.jsonl.gz"
            if not url_list.exists():
                rows = Discovery(name, robots).manifest(name)
                print("MANIFEST", name, len(rows), flush=True)
                store(url_list, ("".join(json.dumps(r) + "\n" for r in rows)).encode())
            if not capture.exists():
                # Respect the same delay after discovery or the evidence request.
                time.sleep(PROFILES[name].minimum_interval)
                result = capture_pages(
                    name,
                    url_list,
                    robots,
                    capture,
                    fetch_date=day,
                    resume=capture.with_name(capture.name + ".partial").exists(),
                )
                print("CAPTURE", name, result, flush=True)
        suffix = (
            "titles" if name in ("konya", "zemin")
            else "quality-v2" if name == "kilavuzlar" else "quality"
        )
        run_id = f"{source}-{day}-v021-{suffix}"
        cfg_suffix = f"-{suffix}"
        cfg = ROOT / f"configs/recovery-{name}-{day}{cfg_suffix}.toml"
        cfg_text = base_cfg.read_text(encoding="utf-8").replace("2026-12-22", day)
        cfg_text = re.sub(r'^run_id = ".*"$', f'run_id = "{run_id}"', cfg_text, flags=re.M)
        cfg_text = re.sub(r'^snapshot = ".*"$', f'snapshot = "{day}"', cfg_text, flags=re.M)
        if cfg.exists() and cfg.read_text(encoding="utf-8") != cfg_text:
            raise RuntimeError(f"Run configuration changed: {cfg}")
        store(cfg, cfg_text.encode())
        run = ROOT / f"data/interim/{source}/{run_id}"
        if not (run / "run.json").exists():
            extra = ("--resume",) if run.exists() else ()
            ttc("run", str(cfg), *extra)
        runs[sid] = run
        print("DONE", name, flush=True)

    processed = ROOT / "data/processed/v0.2.1-dev"
    review = ROOT / "data/review/v0.2.1-recovery"
    release = ROOT / "data/release/v0.2.1"
    if not review.exists():
        ttc("review-sample", str(processed), str(review), "--size", "30", "--seed", "20261222")
    if not release.exists():
        ttc(
            "release",
            str(processed),
            str(release),
            "--name",
            "v0.2.1",
            "--parent",
            str(parent),
            "--parent-revision",
            PARENT_REV,
            "--parent-manifest-sha256",
            PARENT_HASH,
            "--baseline-index",
            str(index),
            "--negative-index",
            str(negative),
            "--domains",
            "configs/commoncrawl_domains.toml",
        )
    manifest = json.loads((release / "release.json").read_text())
    new = manifest["incremental"]["added_sources"]
    provenance = release / "provenance/v0.2.1"
    if not provenance.exists():
        run_args = tuple(value for sid in new for value in ("--run", str(runs[sid])))
        ttc(
            "provenance",
            str(release),
            str(provenance),
            *run_args,
            "--withheld",
            str(ROOT / "data/withheld/v0.2.1"),
        )
    cmd("bash", "scripts/publish-release.sh", str(release), "--check-only")
    print(
        "ADDED", json.dumps([s for s in manifest["sources"] if s["source_id"] in new]), flush=True
    )
    print("READY_FOR_REVIEW", review, flush=True)


if __name__ == "__main__":
    main()
