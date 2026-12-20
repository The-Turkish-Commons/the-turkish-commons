"""Translated open-source documentation from a project's repository (``docs/oss-docs.md``).

Phase 3 plan §9.2: one reader for several projects whose documentation license is on the
allow-list. Each run reads one project's translation file at a pinned commit, downloaded from
``raw.githubusercontent.com`` with its SHA-256, and the project's license file at the same
commit (a side input: the license evidence).

Options (all required but ``entities`` and ``exclude``):

- ``source_id``: e.g. ``godot_docs_tr``.
- ``format``: ``po`` (a gettext file of the documentation's translation) or ``tree`` (a tar
  of the repository at the commit, as ``git archive --format=tar <commit>`` makes it).
- ``markup``: for ``po``, ``rst`` or ``markdown``, the inline markup of the original; for
  ``tree``, ``mdx`` or ``docbook`` (the pages' format: ``.md`` or ``.xml`` files).
- ``repo``: ``owner/name`` on GitHub; ``commit``: the 40-character commit the inputs come
  from; ``commit_date``: its date (``YYYY-MM-DD``), recorded as the fetch date.
- ``translation_path``: the translation file's path in the repository; for ``tree``, the
  directory whose pages are read (``.`` for the whole repository).
- ``license``: the documentation's license (an SPDX ID on the allow-list, ``core.licenses``);
  ``license_path``: the license file's path in the repository; ``license_file``: the name of
  that file among the run's inputs; ``attribution``: the credit line the project asks for.
- ``entities`` (``tree``, optional): the repository's entity file for DocBook pages
  (``core.docbook``); ``exclude`` (optional): paths in the repository not to read as pages.

Each page of the original with at least one usable translation becomes a document
(``core.po``): ``source_doc_id`` is the original's file, ``title`` too, ``url`` the translation
file at the commit, ``snapshot`` ``<repo>@<commit>``, and ``is_translation`` is true. A page
that is only a table of contents (``SUMMARY.md``) is rejected as ``table_of_contents``; one
whose text is empty after markup removal as ``empty_text``.

A ``tree`` run reads every page file under ``translation_path`` in the tar (``core.mdx``,
``core.docbook``):
``source_doc_id`` is the file's path, ``title`` the page's title, ``url`` the file at the
commit. Translations of this kind are partial, so only the blocks that the run's language model
(its ``[language]`` section, required) reads as Turkish are kept; a page with none is rejected
as ``untranslated``, and a DocBook file that does not parse as ``malformed``.
"""

from __future__ import annotations

import re
import tarfile
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.decision import is_valid_label
from the_turkish_commons.core.doc_markup import markdown_inline, rst_inline
from the_turkish_commons.core.docbook import docbook_page, parse_entities
from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.language import LanguageIdentifier
from the_turkish_commons.core.licenses import RightsBasis, license_rule
from the_turkish_commons.core.mdx import mdx_page, turkish_blocks
from the_turkish_commons.core.po import TOC_FILES, parse_po, translated_pages
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec

DOC_TYPE = "documentation"
FORMATS = ("po", "tree")
MARKUPS = {"rst": rst_inline, "markdown": markdown_inline}
TREE_SUFFIXES = {"mdx": ".md", "docbook": ".xml"}
OPTIONAL = frozenset({"entities", "exclude"})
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
        for page in pages:
            self.stat_update("entries_used", value=len(page.entries))
            paragraphs = [clean(entry.msgstr) for entry in page.entries]
            body = "\n\n".join(p for p in paragraphs if p)
            raw = "\n\n".join(entry.msgstr for entry in page.entries)
            document = _document(options, page.source_file, page.source_file, url, raw, body)
            if page.source_file.rsplit("/", 1)[-1] in TOC_FILES:
                self.stat_update("table_of_contents")
                mark_rejected(document, READER_STEP, "table_of_contents", None)
            elif not body.strip():
                mark_rejected(document, READER_STEP, "empty_text", None)
            yield document


class TreeDocsReader(JsonlReader):
    """Read the pages of a repository tar, keeping their Turkish blocks (module docstring)."""

    name = "ttc:oss_docs_tree"

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        options: Mapping[str, Any],
        identifier: LanguageIdentifier,
    ):
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression=None, add_file_path=False
        )
        self.options = dict(options)
        self.identifier = identifier

    def _turkish_score(self, block: str) -> float:
        return self.identifier.predict(block).turkish_score or 0.0

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        options = self.options
        repo, commit = options["repo"], options["commit"]
        root = options["translation_path"].rstrip("/") + "/"
        if root == "./":
            root = ""
        suffix = TREE_SUFFIXES[options["markup"]]
        excluded = set(options.get("exclude", ()))
        with (
            self.data_folder.open(filepath, "rb") as handle,
            tarfile.open(fileobj=handle, mode="r:") as archive,
        ):
            files = {m.name: m for m in archive if m.isfile()}
            entities: dict[str, str] = {}
            if "entities" in options:
                member = files.get(options["entities"])
                if member is None:
                    raise ValueError(f"entities file {options['entities']!r} is not in {filepath}")
                entities = parse_entities(_read(archive, member))
            names = sorted(
                name for name in files if _in_tree(name, root, suffix) and name not in excluded
            )
            for name in names:
                raw = _read(archive, files[name])
                url = f"https://github.com/{repo}/blob/{commit}/{name}"
                yield self._page(options, name, raw, url, entities)

    def _page(
        self,
        options: Mapping[str, Any],
        path: str,
        raw: str,
        url: str,
        entities: Mapping[str, str],
    ) -> Document:
        title: str | None = None
        blocks: tuple[str, ...] = ()
        malformed = False
        if options["markup"] == "mdx":
            mdx = mdx_page(raw)
            title, blocks = mdx.title, mdx.blocks
        else:
            try:
                page = docbook_page(raw, dict(entities))
            except ET.ParseError:
                malformed = True
            else:
                title, blocks = page.title, page.blocks
                self.stat_update("entities_unknown", value=sum(page.unknown_entities.values()))
        decisions = turkish_blocks(blocks, self._turkish_score)
        self.stat_update("blocks", value=len(blocks))
        self.stat_update("blocks_judged", value=decisions.judged)
        self.stat_update("blocks_judged_turkish", value=decisions.judged_turkish)
        self.stat_update("blocks_dropped", value=decisions.dropped)
        body = "\n\n".join(decisions.kept)
        document = _document(options, path, title or path, url, raw, body)
        if malformed:
            self.stat_update("malformed")
            mark_rejected(document, READER_STEP, "malformed", None)
        elif not blocks:
            mark_rejected(document, READER_STEP, "empty_text", None)
        elif not decisions.kept:
            self.stat_update("untranslated")
            mark_rejected(document, READER_STEP, "untranslated", None)
        return document


def _read(archive: tarfile.TarFile, member: tarfile.TarInfo) -> str:
    extracted = archive.extractfile(member)
    if extracted is None:  # pragma: no cover - regular files always extract
        raise ValueError(f"cannot read {member.name}")
    return extracted.read().decode("utf-8")


def _in_tree(name: str, root: str, suffix: str) -> bool:
    return name.startswith(root) and name.endswith(suffix) and ".." not in name.split("/")


def _document(
    options: Mapping[str, Any], source_doc_id: str, title: str, url: str, raw: str, body: str
) -> Document:
    repo, commit = options["repo"], options["commit"]
    metadata: dict[str, Any] = {
        "source_id": options["source_id"],
        "source_doc_id": source_doc_id,
        "url": url,
        "title": title,
        "snapshot": f"{repo}@{commit}",
        "fetch_date": options["commit_date"],
        "content_sha256": content_sha256(raw),
        "rights_basis": "open_license",
        "license": options["license"],
        "license_evidence": f"https://github.com/{repo}/blob/{commit}/{options['license_path']}",
        "attribution": options["attribution"],
        "doc_type": DOC_TYPE,
        "is_translation": True,
        "rg_section": None,
        "lang": None,
        "lang_score": None,
        "lid_score": None,
    }
    return Document(
        text=body, id=document_id(options["source_id"], source_doc_id), metadata=metadata
    )


def check_options(options: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` if an option is missing or malformed."""
    for key in REQUIRED:
        if not isinstance(options.get(key), str) or not options[key]:
            raise ValueError(f"{key} must be a non-empty string")
    if not is_valid_label(options["source_id"]):
        raise ValueError(f"source_id must be a snake_case label, got {options['source_id']!r}")
    if options["format"] not in FORMATS:
        raise ValueError(f"format must be one of {FORMATS}")
    markups = sorted(MARKUPS) if options["format"] == "po" else sorted(TREE_SUFFIXES)
    if options["markup"] not in markups:
        raise ValueError(f"markup for format {options['format']} must be one of {markups}")
    if not _REPO.match(options["repo"]):
        raise ValueError("repo must be owner/name")
    if not _COMMIT.match(options["commit"]):
        raise ValueError("commit must be a full 40-character commit hash")
    if not _DATE.match(options["commit_date"]):
        raise ValueError("commit_date must be YYYY-MM-DD")
    for key in ("translation_path", "license_path"):
        if key == "translation_path" and options["format"] == "tree" and options[key] == ".":
            continue
        if not _PATH.match(options[key]) or ".." in options[key]:
            raise ValueError(f"{key} must be a relative path in the repository")
    if "entities" in options and options["format"] != "tree":
        raise ValueError("entities is for format tree")
    if "entities" in options and (
        not isinstance(options["entities"], str) or not _PATH.match(options["entities"])
    ):
        raise ValueError("entities must be a relative path in the repository")
    exclude = options.get("exclude", [])
    if not isinstance(exclude, list) or not all(
        isinstance(path, str) and _PATH.match(path) for path in exclude
    ):
        raise ValueError("exclude must be a list of relative paths in the repository")
    rule = license_rule(options["license"])
    if rule is None or rule.rights_basis is not RightsBasis.OPEN_LICENSE:
        raise ValueError(f"license {options['license']!r} is not an allowed open license")


def _build_reader(
    inputs: SourceInputs, options: Mapping[str, Any]
) -> PoDocsReader | TreeDocsReader:
    check_options(options)
    if len(inputs.files) != 1:
        raise ValueError(f"expected one translation file among the inputs, got {inputs.files}")
    if options["format"] == "po":
        return PoDocsReader(inputs.raw_dir, inputs.paths_file, options)
    if inputs.identifier is None:
        raise ValueError("format tree keeps the Turkish blocks: the run needs a [language] model")
    return TreeDocsReader(inputs.raw_dir, inputs.paths_file, options, inputs.identifier)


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
    optional_options=OPTIONAL,
)
