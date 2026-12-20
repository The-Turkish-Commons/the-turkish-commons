"""Gettext ``.po`` files of translated documentation (``docs/oss-docs.md``).

A ``.po`` file holds one entry per translatable unit of the original documentation: the
English text (``msgid``), its translation (``msgstr``), flags such as ``fuzzy`` and the
places in the original it comes from (``#:`` references, ``path`` or ``path:line``).
``parse_po`` reads the entries; ``translated_pages`` keeps the usable translations and groups
them into pages by the first source file each entry names, in the order of the original.

An entry is left out when it is the file's header (empty ``msgid``, which holds the
translators' names and addresses), obsolete (``#~``), marked ``fuzzy`` (a translation that no
longer matches the original), untranslated (empty ``msgstr``) or copied unchanged from the
original (``msgstr`` equal to ``msgid``: code, names, untranslated text). An entry taken out of
a code sample (a comment, a string literal or a fenced block) is left out as ``code_sample``:
projects such as Comprehensive Rust license their code, comments and strings included, under a
software license that TTC does not accept (license policy §9-20). An entry whose po4a type
comment (``#. type: ...``, written for AsciiDoc originals such as Fedora's) names a listing or
passthrough block, or an image macro's target or arguments, is left out as ``non_prose``: code,
commands and file names.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "r": "\r", "a": "\a", "b": "\b", "f": "\f"}
_ESCAPE = re.compile(r"\\(.)")
_REFERENCE_LINE = re.compile(r":(\d+)$")
# Text that mdBook's gettext tools take out of code samples: a comment ("// The base case."),
# a string literal ('"Hello 🌍!"') or a whole fenced block.
_CODE_SAMPLE = re.compile(r'\s*(?://|/\*|```)|"[^"\n]*"\s*$', re.DOTALL)
_NON_PROSE_TYPES = re.compile(
    r"type: (?:delimited block [-+]|Target for macro image|.*AttributeList argument for macro "
    r"'image')"
)


class PoFormatError(ValueError):
    """The file is not a ``.po`` file this module can read."""


@dataclass
class PoEntry:
    msgid: str = ""
    msgstr: str = ""
    msgctxt: str | None = None
    flags: frozenset[str] = frozenset()
    references: tuple[str, ...] = ()
    comments: tuple[str, ...] = ()
    """Extracted comments (``#.``), such as po4a's ``type: Plain text``."""
    obsolete: bool = False
    plural: bool = False


@dataclass
class TranslatedPage:
    source_file: str
    """The original's file, from the first reference of the page's entries."""
    entries: list[PoEntry] = field(default_factory=list)


def _unquote(text: str, line_number: int) -> str:
    text = text.strip()
    if len(text) < 2 or not text.startswith('"') or not text.endswith('"'):
        raise PoFormatError(f"line {line_number}: expected a quoted string")
    return _ESCAPE.sub(lambda m: _ESCAPES.get(m.group(1), m.group(1)), text[1:-1])


def parse_po(text: str) -> list[PoEntry]:
    """Parse the entries of a ``.po`` file (header and obsolete entries included)."""
    entries: list[PoEntry] = []
    entry = PoEntry()
    flags: set[str] = set()
    references: list[str] = []
    comments: list[str] = []
    current: str | None = None
    started = False

    def finish() -> None:
        nonlocal entry, flags, references, comments, current, started
        if started:
            entry.flags = frozenset(flags)
            entry.references = tuple(references)
            entry.comments = tuple(comments)
            entries.append(entry)
        entry, flags, references, comments, current, started = (
            PoEntry(),
            set(),
            [],
            [],
            None,
            False,
        )

    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        obsolete = line.startswith("#~")
        if obsolete:
            line = line[2:].strip()
            if line.startswith("|"):  # an obsolete entry's previous msgid ("#~| msgid ...")
                continue
        if not line:
            finish()
            continue
        if line.startswith("#,"):
            if started and current in ("msgstr", "msgstr[0]", "msgstr[n]"):
                finish()
            flags.update(flag.strip() for flag in line[2:].split(",") if flag.strip())
            continue
        if line.startswith("#:"):
            if started and current is not None and current.startswith("msgstr"):
                finish()
            references.extend(line[2:].split())
            continue
        if line.startswith("#."):
            if started and current is not None and current.startswith("msgstr"):
                finish()
            comments.append(line[2:].strip())
            continue
        if line.startswith("#"):
            continue
        if line.startswith('"'):
            if current is None:
                raise PoFormatError(f"line {number}: string outside an entry")
            value = _unquote(line, number)
            if current == "msgid":
                entry.msgid += value
            elif current == "msgctxt":
                entry.msgctxt = (entry.msgctxt or "") + value
            elif current in ("msgstr", "msgstr[0]"):
                entry.msgstr += value
            continue
        keyword, _, rest = line.partition(" ")
        if (
            keyword in ("msgctxt", "msgid")
            and started
            and current is not None
            and current.startswith("msgstr")
        ):
            finish()
        if keyword == "msgctxt":
            started, current = True, "msgctxt"
            entry.msgctxt = _unquote(rest, number)
        elif keyword == "msgid":
            started, current = True, "msgid"
            entry.msgid = _unquote(rest, number)
        elif keyword == "msgid_plural":
            current, entry.plural = "msgid_plural", True
        elif keyword == "msgstr":
            current = "msgstr"
            entry.msgstr = _unquote(rest, number)
        elif keyword.startswith("msgstr["):
            index = keyword[len("msgstr[") : -1]
            current = "msgstr[0]" if index == "0" else "msgstr[n]"
            if index == "0":
                entry.msgstr = _unquote(rest, number)
        else:
            raise PoFormatError(f"line {number}: unexpected {keyword!r}")
        entry.obsolete = entry.obsolete or obsolete
    finish()
    return entries


def skip_reason(entry: PoEntry) -> str | None:
    """Why an entry is not used, or None."""
    if entry.obsolete:
        return "obsolete"
    if entry.msgid == "":
        return "header"
    if "fuzzy" in entry.flags:
        return "fuzzy"
    if not entry.msgstr.strip():
        return "untranslated"
    if entry.msgstr.strip() == entry.msgid.strip():
        return "unchanged"
    if _CODE_SAMPLE.match(entry.msgid):
        return "code_sample"
    if any(_NON_PROSE_TYPES.match(comment) for comment in entry.comments):
        return "non_prose"
    return None


TOC_FILES = frozenset({"SUMMARY.md"})
"""Tables of contents (mdBook's ``SUMMARY.md``): an entry that also comes from another file is
grouped there, so that a page's title stays with the page."""


def _page_reference(references: tuple[str, ...]) -> str:
    for reference in references:
        if _reference_key(reference)[0].rsplit("/", 1)[-1] not in TOC_FILES:
            return reference
    return references[0]


def _reference_key(reference: str) -> tuple[str, int]:
    match = _REFERENCE_LINE.search(reference)
    if match is None:
        return reference, 0
    return reference[: match.start()], int(match.group(1))


def translated_pages(entries: Iterable[PoEntry], skipped: dict[str, int]) -> list[TranslatedPage]:
    """Group the usable entries into pages by the first file they come from, ordered by
    their line there (or, without line numbers, by their order in the ``.po`` file).
    ``skipped`` counts the entries left out, by ``skip_reason``."""
    pages: dict[str, list[tuple[int, int, PoEntry]]] = {}
    for position, entry in enumerate(entries):
        reason = skip_reason(entry)
        if reason is not None:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        if not entry.references:
            skipped["no_reference"] = skipped.get("no_reference", 0) + 1
            continue
        source_file, line = _reference_key(_page_reference(entry.references))
        pages.setdefault(source_file, []).append((line, position, entry))
    return [
        TranslatedPage(source_file, [entry for _, _, entry in sorted(items, key=_order)])
        for source_file, items in pages.items()
    ]


def _order(item: tuple[int, int, PoEntry]) -> tuple[int, int]:
    return item[0], item[1]
