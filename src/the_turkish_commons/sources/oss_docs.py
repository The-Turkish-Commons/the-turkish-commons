"""Translated open-source documentation from a project's repository (``docs/oss-docs.md``).

Phase 3 plan §9.2: one reader for several projects whose documentation license is on the
allow-list. Each run reads one project's translation file at a pinned commit, downloaded from
``raw.githubusercontent.com`` with its SHA-256, and the project's license file at the same
commit (a side input: the license evidence).

Options (all required):

- ``source_id``: e.g. ``godot_docs_tr``.
- ``format``: ``po`` (a gettext file of the documentation's translation).
- ``markup``: ``rst`` or ``markdown``, the inline markup of the original.
- ``repo``: ``owner/name`` on GitHub; ``commit``: the 40-character commit the inputs come
  from; ``commit_date``: its date (``YYYY-MM-DD``), recorded as the fetch date.
- ``translation_path``: the translation file's path in the repository.
- ``license``: the documentation's license (an SPDX ID on the allow-list, ``core.licenses``);
  ``license_path``: the license file's path in the repository; ``license_file``: the name of
  that file among the run's inputs; ``attribution``: the credit line the project asks for.

Each page of the original with at least one usable translation becomes a document
(``core.po``): ``source_doc_id`` is the original's file, ``title`` too, ``url`` the translation
file at the commit, ``snapshot`` ``<repo>@<commit>``, and ``is_translation`` is true. A page
that is only a table of contents (``SUMMARY.md``) is rejected as ``table_of_contents``; one
whose text is empty after markup removal as ``empty_text``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.decision import is_valid_label
from the_turkish_commons.core.doc_markup import markdown_inline, rst_inline
from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.licenses import RightsBasis, license_rule
from the_turkish_commons.core.po import TOC_FILES, parse_po, translated_pages
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec

DOC_TYPE = "documentation"
FORMATS = ("po",)
MARKUPS = {"rst": rst_inline, "markdown": markdown_inline}
REQUIRED = frozenset(
    {
        "source_id",
        "format",
        "markup",
        "repo",
        "commit",
        "commit_date",
        "translation_path",
        "license",
        "license_path",
        "license_file",
        "attribution",
    }
)
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PATH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$")


class PoDocsReader(JsonlReader):
    """Read a documentation ``.po`` file into one document per page of the original."""

    name = "ttc:oss_docs_po"

    def __init__(self, raw_dir: str | Path, paths_file: str | Path, options: Mapping[str, Any]):
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression=None, add_file_path=False
        )
        self.options = dict(options)

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        options = self.options
        with self.data_folder.open(filepath, "r", encoding="utf-8") as handle:
            text = handle.read()
        skipped: dict[str, int] = {}
        pages = translated_pages(parse_po(text), skipped)
        for reason, count in skipped.items():
            self.stat_update(f"entry_{reason}", value=count)
        clean = MARKUPS[options["markup"]]
        repo, commit = options["repo"], options["commit"]
        url = f"https://github.com/{repo}/blob/{commit}/{options['translation_path']}"
        license_url = f"https://github.com/{repo}/blob/{commit}/{options['license_path']}"
        for page in pages:
            self.stat_update("entries_used", value=len(page.entries))
            paragraphs = [clean(entry.msgstr) for entry in page.entries]
            body = "\n\n".join(p for p in paragraphs if p)
            metadata: dict[str, Any] = {
                "source_id": options["source_id"],
                "source_doc_id": page.source_file,
                "url": url,
                "title": page.source_file,
                "snapshot": f"{repo}@{commit}",
                "fetch_date": options["commit_date"],
                "content_sha256": content_sha256(
                    "\n\n".join(entry.msgstr for entry in page.entries)
                ),
                "rights_basis": "open_license",
                "license": options["license"],
                "license_evidence": license_url,
                "attribution": options["attribution"],
                "doc_type": DOC_TYPE,
                "is_translation": True,
                "rg_section": None,
                "lang": None,
                "lang_score": None,
                "lid_score": None,
            }
            document = Document(
                text=body,
                id=document_id(options["source_id"], page.source_file),
                metadata=metadata,
            )
            if page.source_file.rsplit("/", 1)[-1] in TOC_FILES:
                self.stat_update("table_of_contents")
                mark_rejected(document, READER_STEP, "table_of_contents", None)
            elif not body.strip():
                mark_rejected(document, READER_STEP, "empty_text", None)
            yield document


def check_options(options: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` if an option is missing or malformed."""
    for key in REQUIRED:
        if not isinstance(options.get(key), str) or not options[key]:
            raise ValueError(f"{key} must be a non-empty string")
    if not is_valid_label(options["source_id"]):
        raise ValueError(f"source_id must be a snake_case label, got {options['source_id']!r}")
    if options["format"] not in FORMATS:
        raise ValueError(f"format must be one of {FORMATS}")
    if options["markup"] not in MARKUPS:
        raise ValueError(f"markup must be one of {sorted(MARKUPS)}")
    if not _REPO.match(options["repo"]):
        raise ValueError("repo must be owner/name")
    if not _COMMIT.match(options["commit"]):
        raise ValueError("commit must be a full 40-character commit hash")
    if not _DATE.match(options["commit_date"]):
        raise ValueError("commit_date must be YYYY-MM-DD")
    for key in ("translation_path", "license_path"):
        if not _PATH.match(options[key]) or ".." in options[key]:
            raise ValueError(f"{key} must be a relative path in the repository")
    rule = license_rule(options["license"])
    if rule is None or rule.rights_basis is not RightsBasis.OPEN_LICENSE:
        raise ValueError(f"license {options['license']!r} is not an allowed open license")


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> PoDocsReader:
    check_options(options)
    if len(inputs.files) != 1:
        raise ValueError(f"expected one translation file among the inputs, got {inputs.files}")
    return PoDocsReader(inputs.raw_dir, inputs.paths_file, options)


def _source_id(options: Mapping[str, Any]) -> str:
    source_id = options["source_id"]
    if not isinstance(source_id, str) or not is_valid_label(source_id):
        raise ValueError(f"source_id must be a snake_case label, got {source_id!r}")
    return source_id


def _side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
    return frozenset({str(options["license_file"])})


SOURCE = SourceSpec(
    name="oss_docs",
    description="Translated open-source documentation from a project's repository",
    source_id=_source_id,
    build_reader=_build_reader,
    side_inputs=_side_inputs,
    required_options=REQUIRED,
)
