"""DocBook XML pages of the PHP manual's translation (``docs/oss-docs.md``).

The PHP manual is DocBook 5 XML, one file per page. A translation repository holds the
translated files and its own entities (``language-snippets.ent``: Turkish sentences used on
many pages); the rest of the entities are defined in other repositories. ``docbook_page``
turns a file into its title and prose blocks:

- Entities are expanded from the repository's own definitions; ``&true;``, ``&false;``,
  ``&null;`` and ``&php.ini;`` become their names; any other entity is removed
  (``ExpandResult.unknown``): mostly section titles (``&reftitle.description;``), table
  headers and URLs, defined in the English and base repositories.
- Code is removed: program listings, screens, synopses and CDATA sections.
- Each paragraph-like element (``para``, ``simpara``, ``title``, ``term``, ``refpurpose``,
  a table row, ...) is a block, without the blocks nested in it, which follow it in order. Section
  titles become ``## `` headings. Inline code elements (``function``, ``parameter``,
  ``constant``, ...) keep their text in backticks; other inline elements keep their text.
- The title is the reference entry's name and purpose (``strlen — Dizge uzunluğunu
  döndürür``), or the first title.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

_ENTITY_DEF = re.compile(r"<!ENTITY\s+([A-Za-z][\w.-]*)\s+(['\"])(.*?)\2\s*>", re.DOTALL)
_ENTITY_REF = re.compile(r"&([A-Za-z][\w.-]*);")
_XML_ENTITIES = frozenset({"lt", "gt", "amp", "quot", "apos"})
_CONSTANTS = {name: f"<constant>{name}</constant>" for name in ("true", "false", "null")} | {
    "php.ini": "<filename>php.ini</filename>"
}
_DOCTYPE = re.compile(r"<!DOCTYPE[^>\[]*(?:\[.*?\])?\s*>", re.DOTALL)
_SPACE = re.compile(r"\s+")
_MAX_DEPTH = 8

DROPPED = frozenset(
    {
        "programlisting",
        "screen",
        "synopsis",
        "literallayout",
        "methodsynopsis",
        "funcsynopsis",
        "classsynopsis",
        "constructorsynopsis",
        "destructorsynopsis",
        "fieldsynopsis",
        "packagesynopsis",
        "enumsynopsis",
        "cmdsynopsis",
        "oointerface",
        "ooclass",
        "info",
        "refnamediv",
        "titleabbrev",
        "mediaobject",
        "inlinemediaobject",
        "remark",
    }
)
"""Elements dropped with their content: code, synopses, metadata and pictures."""

BLOCKS = frozenset(
    {"para", "simpara", "title", "term", "refpurpose", "member", "glossterm", "row", "entry"}
)
"""Elements whose own text is a block (nested blocks become blocks of their own)."""

CODE = frozenset(
    {
        "function",
        "methodname",
        "classname",
        "interfacename",
        "enumname",
        "exceptionname",
        "constant",
        "literal",
        "parameter",
        "varname",
        "type",
        "filename",
        "code",
        "command",
        "option",
        "property",
        "modifier",
        "computeroutput",
        "userinput",
        "envar",
    }
)
"""Inline elements written in backticks."""

_SECTIONS = frozenset(
    {
        "sect1",
        "sect2",
        "sect3",
        "sect4",
        "section",
        "refsect1",
        "refsect2",
        "refsect3",
        "chapter",
        "appendix",
        "partintro",
        "preface",
        "example",
        "table",
        "note",
        "warning",
        "caution",
        "tip",
        "important",
    }
)
"""Containers whose ``title`` is a heading."""


def parse_entities(text: str) -> dict[str, str]:
    """Entity definitions of a ``.ent`` file: name to replacement text."""
    return {match.group(1): match.group(3) for match in _ENTITY_DEF.finditer(text)}


@dataclass
class ExpandResult:
    text: str
    unknown: dict[str, int] = field(default_factory=dict)


def expand_entities(text: str, entities: dict[str, str]) -> ExpandResult:
    """Replace entity references (module docstring); count the ones without a definition."""
    unknown: dict[str, int] = {}

    def replace(match: re.Match[str], depth: int) -> str:
        name = match.group(1)
        if name in _XML_ENTITIES:
            return match.group(0)
        if name in _CONSTANTS:
            return _CONSTANTS[name]
        value = entities.get(name)
        if value is None or depth >= _MAX_DEPTH:
            unknown[name] = unknown.get(name, 0) + 1
            return ""
        return _ENTITY_REF.sub(lambda inner: replace(inner, depth + 1), value)

    expanded = _ENTITY_REF.sub(lambda match: replace(match, 0), text)
    return ExpandResult(text=expanded, unknown=unknown)


@dataclass(frozen=True, slots=True)
class DocbookPage:
    title: str | None
    blocks: tuple[str, ...]
    unknown_entities: dict[str, int]


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _inline(element: ET.Element) -> str:
    """The element's text, nested blocks and dropped elements left out."""
    parts = [element.text or ""]
    for child in element:
        name = _local(child.tag)
        if name in DROPPED or name in BLOCKS or not name:
            pass
        else:
            inner = _inline(child)
            parts.append(f"`{inner.strip()}`" if name in CODE and inner.strip() else inner)
        parts.append(child.tail or "")
    return "".join(parts)


def _cell(element: ET.Element) -> str:
    """A table cell's text, nested paragraphs included."""
    parts = [element.text or ""]
    for child in element:
        name = _local(child.tag)
        if name and name not in DROPPED:
            inner = _cell(child)
            parts.append(f"`{inner.strip()}`" if name in CODE and inner.strip() else f" {inner} ")
        parts.append(child.tail or "")
    return "".join(parts)


def _walk(element: ET.Element, parent: str, blocks: list[str]) -> None:
    name = _local(element.tag)
    if name in DROPPED or not name:
        return
    if name == "row":
        cells = [_SPACE.sub(" ", _cell(cell)).strip() for cell in element if _local(cell.tag)]
        cells = [cell for cell in cells if cell]
        if cells:
            blocks.append(" | ".join(cells))
        return
    if name in BLOCKS:
        text = _SPACE.sub(" ", _inline(element)).strip()
        if text:
            heading = name == "title" and parent in _SECTIONS
            blocks.append(f"## {text}" if heading else text)
    for child in element:
        _walk(child, name, blocks)


def docbook_page(text: str, entities: dict[str, str]) -> DocbookPage:
    """The title and prose blocks of a DocBook file; raises ``ET.ParseError`` if malformed."""
    expanded = expand_entities(_DOCTYPE.sub("", text), entities)
    root = ET.fromstring(expanded.text)
    title = _title(root)
    blocks: list[str] = []
    for child in root:
        _walk(child, _local(root.tag), blocks)
    if title and blocks and blocks[0] == f"## {title}":
        blocks = blocks[1:]
    return DocbookPage(title=title, blocks=tuple(blocks), unknown_entities=expanded.unknown)


def _title(root: ET.Element) -> str | None:
    names = [
        _SPACE.sub(" ", _inline(e)).strip()
        for e in root.iter()
        if _local(e.tag) == "refname" and e.text
    ]
    purposes = [e for e in root.iter() if _local(e.tag) == "refpurpose"]
    if names:
        title = ", ".join(names)
        if purposes:
            purpose = _SPACE.sub(" ", _inline(purposes[0])).strip()
            if purpose:
                title = f"{title} — {purpose}"
        return title
    for child in root:
        if _local(child.tag) == "title":
            return _SPACE.sub(" ", _inline(child)).strip() or None
        if _local(child.tag) == "info":
            for grandchild in child:
                if _local(grandchild.tag) == "title":
                    return _SPACE.sub(" ", _inline(grandchild)).strip() or None
    return None
