"""Collect the Turkish translations of Fedora's guides (``docs/fedora-docs.md``).

Phase 3 plan §9.2. The Installation Guide and the System Administrator's Guide are translated in
localization repositories on Forgejo (``forge.fedoraproject.org/localization-docs``; ``GUIDES``).
Their ``po/tr/`` files are taken at a pinned commit through the forge's API and raw-file
addresses, about one request a second (the site's robots.txt asks for a one-second crawl delay;
``download.Downloader`` reads it). ``fetch`` saves the tree listing the API returns
(``forge/<guide>-tree-<page>.json``) and each Turkish file (``forge/<guide>/<version>/...po``).
Each guide version's license is the one its own Legal Notice page names
(``pages/_partials/Legal_Notice.po``).

The documentation projects on Fedora's Weblate (``translate.fedoraproject.org``) are not
collected: that site's robots.txt closes its API and download addresses to crawlers, and their
per-component licenses could not be read from the pages it allows (``docs/fedora-docs.md``).

Files already there are kept, so an interrupted ``fetch`` continues. ``pack`` writes the run
input: one tar with ``manifest.json`` first (one record per translation file: where it came
from, its version and page, its SHA-256 and its license with the evidence) and then the files.
Navigation files (``nav.po``) and Antora metadata (``antora.yml.po``) are not packed.
"""

from __future__ import annotations

import io
import json
import logging
import re
import tarfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

from the_turkish_commons.download import Downloader, file_digest

logger = logging.getLogger(__name__)

FORGE = "https://forge.fedoraproject.org"
FORGE_OWNER = "localization-docs"
GUIDES = {
    "fedora-install-guide": "94fbe370653bea620343d5422f88757c6f0f412e",
    "fedora-system-administrators-guide": "3019d2fd978e47dd286e0bba288e0ddae32cc36a",
}
"""Guide repositories and the commits their files are taken at."""
GUIDE_ORIGINALS = {
    "fedora-install-guide": "https://pagure.io/fedora-docs/install-guide",
    "fedora-system-administrators-guide": "https://pagure.io/fedora-docs/system-administrators-guide",
}
"""Where each guide's README says its original is; its Legal Notice asks for this URL."""
SKIPPED_FILES = frozenset({"nav.po", "antora.yml.po"})
LEGAL_NOTICE = "pages/_partials/Legal_Notice.po"
_SHARE_ALIKE = re.compile(r"Attribution\W+Share\W+Alike\s+(3\.0|4\.0)")
MANIFEST = "manifest.json"
MANIFEST_FORMAT = "ttc-fedora-docs/1"

Get = Callable[[str, Path], None]
"""Download a URL to a path, unless the path exists."""


class FedoraFetchError(RuntimeError):
    """A listing or a file could not be read, or a guide version has no license notice."""


def downloader_get(downloader: Downloader | None = None) -> Get:
    client = downloader or Downloader(min_interval=1.0)

    def get(url: str, dest: Path) -> None:
        client.fetch(url, dest)

    return get


def fetch(output: Path, get: Get, *, limit: int | None = None) -> dict[str, int]:
    """Download the listings and the Turkish files into ``output``; returns counts."""
    counts = {"forge_files": 0, "downloaded": 0}
    budget = [limit]

    def take(url: str, dest: Path) -> bool:
        if dest.exists():
            return True
        if budget[0] is not None:
            if budget[0] <= 0:
                return False
            budget[0] -= 1
        get(url, dest)
        counts["downloaded"] += 1
        return True

    for guide, commit in GUIDES.items():
        for path in guide_files(output, guide, get):
            if not take(forge_file_url(guide, commit, path), output / "forge" / guide / path):
                return counts
            counts["forge_files"] += 1
    return counts


def forge_tree_url(guide: str, page: int) -> str:
    return (
        f"{FORGE}/api/v1/repos/{FORGE_OWNER}/{guide}/git/trees/{GUIDES[guide]}"
        f"?recursive=true&per_page=1000&page={page}"
    )


def forge_file_url(guide: str, commit: str, path: str) -> str:
    return f"{FORGE}/{FORGE_OWNER}/{guide}/raw/commit/{commit}/po/tr/{quote(path)}"


def guide_files(output: Path, guide: str, get: Get) -> list[str]:
    """The guide's Turkish ``.po`` files at its commit, as paths under ``po/tr/``."""
    files: list[str] = []
    page = 1
    while True:
        listing = output / "forge" / f"{guide}-tree-{page}.json"
        get(forge_tree_url(guide, page), listing)
        data = _json(listing)
        tree = data.get("tree") or []
        for item in tree:
            path = item.get("path", "")
            if item.get("type") == "blob" and path.startswith("po/tr/") and path.endswith(".po"):
                relative = path.removeprefix("po/tr/")
                if relative.rsplit("/", 1)[-1] not in SKIPPED_FILES:
                    files.append(relative)
        if not data.get("truncated") or not tree:
            return sorted(files)
        page += 1


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise FedoraFetchError(f"cannot read {path}: {error}") from None
    if not isinstance(data, dict):
        raise FedoraFetchError(f"{path}: expected a JSON object")
    return data


def notice_license(text: str) -> str | None:
    """The CC BY-SA version a Legal Notice page names, as an SPDX ID."""
    match = _SHARE_ALIKE.search(text.replace("\n", " ").replace('"', ""))
    return f"CC-BY-SA-{match.group(1)}" if match else None


def build_manifest(output: Path, fetched: date) -> list[dict[str, Any]]:
    """One record per downloaded translation file (``pack`` writes them first in the tar)."""
    records: list[dict[str, Any]] = []
    for guide, commit in GUIDES.items():
        root = output / "forge" / guide
        if not root.exists():
            continue
        licenses: dict[str, tuple[str, Path]] = {}
        for notice in sorted(root.glob(f"*/{LEGAL_NOTICE}")):
            found = notice_license(notice.read_text(encoding="utf-8"))
            if found is None:
                raise FedoraFetchError(f"{notice}: no CC BY-SA version found")
            licenses[notice.relative_to(root).parts[0]] = (found, notice)
        for path in sorted(root.rglob("*.po")):
            relative = path.relative_to(root).as_posix()
            version, _, page = relative.partition("/")
            if version not in licenses:
                raise FedoraFetchError(f"{guide} {version}: no Legal Notice page")
            license_id, notice = licenses[version]
            records.append(
                {
                    "path": f"forge/{guide}/{relative}",
                    "origin": "forge",
                    "project": guide,
                    "version": version,
                    "page": page,
                    "url": forge_file_url(guide, commit, relative),
                    "snapshot": f"{FORGE_OWNER}/{guide}@{commit}",
                    "fetch_date": fetched.isoformat(),
                    "sha256": file_digest(path, "sha256"),
                    "license": license_id,
                    "license_evidence": forge_file_url(
                        guide, commit, notice.relative_to(root).as_posix()
                    ),
                    "license_snapshot_sha256": file_digest(notice, "sha256"),
                    "attribution": "Fedora Project (Attribution Party; licensed by Red Hat); "
                    "Turkish translation by Fedora Localization Project contributors; original: "
                    f"{GUIDE_ORIGINALS[guide]}",
                }
            )
    return records


def pack(output: Path, target: Path, fetched: date) -> dict[str, Any]:
    """Write ``manifest.json`` and the files it lists into ``target`` (a tar)."""
    records = build_manifest(output, fetched)
    if not records:
        raise FedoraFetchError(f"no translation files under {output}")
    manifest = json.dumps(
        {"format": MANIFEST_FORMAT, "files": records}, ensure_ascii=False, indent=1
    ).encode("utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    with tarfile.open(partial, "w", format=tarfile.PAX_FORMAT) as archive:
        _add(archive, MANIFEST, manifest)
        for record in records:
            _add(archive, record["path"], (output / record["path"]).read_bytes())
    partial.replace(target)
    return {
        "output": str(target),
        "sha256": file_digest(target, "sha256"),
        "files": len(records),
        "by_guide": {guide: sum(1 for r in records if r["project"] == guide) for guide in GUIDES},
    }


def _add(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o644
    archive.addfile(info, io.BytesIO(data))
