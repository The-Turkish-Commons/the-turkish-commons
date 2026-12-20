"""What a web page says about itself, from one pass over its HTML.

``scan_page`` walks the HTML with the standard library's parser and returns a ``PageScan``:

- license marks (``core.license_marks``) with their kind and where on the page they are:
  ``rel="license"`` links, links to Creative Commons deeds, CC badges, license metadata
  (``dc.rights`` and ``dcterms.license`` meta tags, schema.org ``license`` in JSON-LD and
  microdata, RDFa ``dct:license`` and ``cc:license``) and license sentences in the text;
- the robots meta tag's directives and the TDM Reservation Protocol meta tags;
- schema.org types (JSON-LD and microdata), the ``html`` element's language, the generator and
  ``og:type`` meta tags;
- the visible text of each part of the page (not stored; detectors read it).

Parts of a page (``REGIONS``, most specific first): ``head`` (also every metadata mark),
``figure`` (figures, captions, credits), ``footer``, ``sidebar``, ``main`` (``main``,
``article`` and the usual content containers) and ``body`` (anything else). An element belongs to
the most specific part among its own and its ancestors'; ``html`` and ``body`` are never
classified by their class names.

The parser keeps a stack of open elements and closes elements left open when an ancestor closes,
as browsers do for most markup; on badly broken markup the parts are approximate.
"""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from the_turkish_commons.core.license_marks import (
    LicenseName,
    is_badge,
    license_from_url,
    licenses_in_text,
)

REGIONS = ("head", "figure", "footer", "sidebar", "main", "body")
_RANK = {name: rank for rank, name in enumerate(REGIONS)}

MARK_KINDS = ("rel_license", "cc_link", "badge", "metadata", "sentence")

VOID_ELEMENTS = frozenset(
    {
        *("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta"),
        *("param", "source", "track", "wbr", "basefont", "bgsound", "frame", "keygen", "command"),
    }
)
_SKIP_TEXT = frozenset({"script", "style", "noscript", "template", "svg", "math", "textarea"})
_BLOCK = frozenset(
    {
        *("address", "article", "aside", "blockquote", "br", "dd", "details", "dialog", "div"),
        *("dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3"),
        *("h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section"),
        *("summary", "table", "td", "th", "tr", "ul"),
    }
)
_LICENSE_PROPERTIES = frozenset(
    {
        "license",
        "dc.rights",
        "dc.license",
        "dcterms.rights",
        "dcterms.license",
        "dc:rights",
        "dc:license",
        "dct:rights",
        "dct:license",
        "dcterms:rights",
        "dcterms:license",
        "cc:license",
        "xhv:license",
        "rights",
        "copyright",
    }
)
_CLASS_REGIONS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "figure",
        re.compile(
            r"(?:wp-)?caption(?:-text)?|(?:image|img|photo|foto)-?(?:credit|caption)s?|"
            r"wp-block-image|gallery-caption"
        ),
    ),
    (
        "footer",
        re.compile(
            r"(?:site-|page-|main-|global-|blog-)?footer(?:[-_].*)?|copyright.*|telif.*|"
            r"colophon|site-info|alt-?bilgi"
        ),
    ),
    (
        "sidebar",
        re.compile(
            r"(?:site-|main-|primary-|secondary-|blog-)?sidebar(?:[-_].*)?|widget-area|widget"
        ),
    ),
    (
        "main",
        re.compile(
            r"(?:entry|post|article|single|main|page|blog)-(?:content|body|text)|content-area"
        ),
    ),
)
_ROLES = {
    "contentinfo": "footer",
    "complementary": "sidebar",
    "main": "main",
    "article": "main",
    "figure": "figure",
}
_TAGS = {
    "head": "head",
    "figure": "figure",
    "figcaption": "figure",
    "footer": "footer",
    "aside": "sidebar",
    "main": "main",
    "article": "main",
}
_MAX_JSON_NODES = 10_000


@dataclass(frozen=True, slots=True)
class LicenseMark:
    """One license mark: what it names, how it is given and where it is on the page."""

    kind: str
    """``rel_license``, ``cc_link``, ``badge``, ``metadata`` or ``sentence``."""
    license: LicenseName
    position: str
    """One of ``REGIONS``."""
    source: str
    """The element or field it came from: ``a``, ``link``, ``img``, ``meta``, ``json-ld``,
    ``microdata``, ``rdfa`` or ``text``."""


@dataclass(frozen=True)
class PageScan:
    marks: tuple[LicenseMark, ...]
    other_license_links: tuple[str, ...]
    """Addresses of ``rel="license"`` links that are not Creative Commons deeds: candidates for
    a site's own license page."""
    robots: tuple[str, ...]
    """Directives of ``<meta name="robots">``, lowercase."""
    tdm_reservation: str | None
    tdm_policy: str | None
    schema_types: tuple[str, ...]
    html_lang: str | None
    generator: str | None
    og_type: str | None
    title: str | None
    texts: Mapping[str, str]
    """Visible text of each part of the page (``REGIONS``)."""
    parse_error: bool = False

    @property
    def text(self) -> str:
        """All visible text, part by part (main, body, figure, sidebar, footer, head)."""
        order = ("main", "body", "figure", "sidebar", "footer", "head")
        return "\n".join(self.texts[name] for name in order if self.texts.get(name))

    def licenses(self, kinds: Sequence[str] = MARK_KINDS) -> list[str]:
        """Distinct license labels of the marks of the given kinds, sorted."""
        return sorted({mark.license.label for mark in self.marks if mark.kind in kinds})


def _tokens(value: str | None) -> list[str]:
    return (value or "").lower().split()


def _own_region(tag: str, attributes: Mapping[str, str | None]) -> str | None:
    if tag in ("html", "body"):
        return None
    if tag in _TAGS:
        return _TAGS[tag]
    role = (attributes.get("role") or "").strip().lower()
    if role in _ROLES:
        return _ROLES[role]
    names = _tokens(attributes.get("class")) + _tokens(attributes.get("id"))
    for region, pattern in _CLASS_REGIONS:
        if any(pattern.fullmatch(name) for name in names):
            return region
    return None


def _schema_type(value: str) -> str:
    """``https://schema.org/NewsArticle`` -> ``NewsArticle``."""
    return value.rstrip("/").rsplit("/", 1)[-1].rsplit("#", 1)[-1].rsplit(":", 1)[-1]


def _json_values(data: Any, depth: int = 0) -> Iterator[tuple[str, Any]]:
    """``(key, value)`` pairs of a JSON-LD document, at every depth (bounded), breadth first."""
    queue: deque[tuple[Any, int]] = deque([(data, depth)])
    seen = 0
    while queue and seen < _MAX_JSON_NODES:
        item, level = queue.popleft()
        seen += 1
        if level > 30:
            continue
        if isinstance(item, dict):
            for key, value in item.items():
                yield str(key), value
                queue.append((value, level + 1))
        elif isinstance(item, list):
            queue.extend((value, level + 1) for value in item)


class _Walker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, str]] = []
        self.marks: list[LicenseMark] = []
        self.other_license_links: list[str] = []
        self.robots: list[str] = []
        self.tdm_reservation: str | None = None
        self.tdm_policy: str | None = None
        self.schema_types: list[str] = []
        self.html_lang: str | None = None
        self.generator: str | None = None
        self.og_type: str | None = None
        self.title_parts: list[str] | None = None
        self.title: str | None = None
        self.texts: dict[str, list[str]] = {name: [] for name in REGIONS}
        self.json_ld: list[str] | None = None
        self.skip_depth = 0

    # -- where we are ---------------------------------------------------------------------------

    def region(self) -> str:
        return self.stack[-1][1] if self.stack else "body"

    def push(self, tag: str, attributes: Mapping[str, str | None]) -> None:
        parent = self.region()
        own = _own_region(tag, attributes)
        if tag == "body":
            region = "body"
        elif own is None or _RANK[parent] <= _RANK[own]:
            region = parent
        else:
            region = own
        self.stack.append((tag, region))
        self.skip_depth += tag in _SKIP_TEXT

    def pop_to(self, depth: int) -> None:
        self.skip_depth -= sum(tag in _SKIP_TEXT for tag, _ in self.stack[depth:])
        del self.stack[depth:]

    # -- marks ------------------------------------------------------------------------------------

    def mark(
        self, kind: str, name: LicenseName | None, source: str, position: str | None = None
    ) -> None:
        if name is not None:
            self.marks.append(LicenseMark(kind, name, position or self.region(), source))

    def license_value(self, value: str, source: str) -> None:
        """A license field's value: a deed address, or a statement in words."""
        named = license_from_url(value)
        if named is not None:
            self.mark("metadata", named, source, "head")
            return
        for name in licenses_in_text(value):
            self.mark("metadata", name, source, "head")

    # -- parser callbacks --------------------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): value for key, value in attrs}
        if tag == "html":
            self.html_lang = (
                attributes.get("lang") or attributes.get("xml:lang") or ""
            ).strip() or None
        if tag == "body":
            # Close whatever the head left open.
            html = [index for index, (name, _) in enumerate(self.stack) if name == "html"]
            self.pop_to(html[0] + 1 if html else 0)
        if self.title_parts is not None and (tag == "body" or tag in _BLOCK):
            self.end_title()  # an unclosed title ends where the body starts
        self.inspect(tag, attributes)
        if tag in _BLOCK:
            self.texts[self.region()].append("\n")
        if tag not in VOID_ELEMENTS:
            if tag == "title" and self.title is None and not self.skip_depth:
                self.title_parts = []
            self.push(tag, attributes)
            if (
                tag == "script"
                and (attributes.get("type") or "").strip().lower() == "application/ld+json"
            ):
                self.json_ld = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): value for key, value in attrs}
        self.inspect(tag, attributes)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.json_ld is not None:
            self.read_json_ld("".join(self.json_ld))
            self.json_ld = None
        if tag == "title" and self.title_parts is not None:
            self.end_title()
        if tag in _BLOCK:
            self.texts[self.region()].append("\n")
        for depth in range(len(self.stack) - 1, -1, -1):
            if self.stack[depth][0] == tag:
                self.pop_to(depth)
                break

    def end_title(self) -> None:
        self.title = " ".join("".join(self.title_parts or []).split()) or None
        self.title_parts = None

    def handle_data(self, data: str) -> None:
        if self.json_ld is not None:
            self.json_ld.append(data)
            return
        if self.title_parts is not None:
            self.title_parts.append(data)
            return
        if not self.skip_depth:
            self.texts[self.region()].append(data)

    def inspect(self, tag: str, attributes: Mapping[str, str | None]) -> None:
        rel = _tokens(attributes.get("rel"))
        href = (attributes.get("href") or "").strip()
        if href and tag in ("a", "area", "link"):
            named = license_from_url(href)
            is_license_rel = bool({"license", "cc:license", "dct:license", "dc:rights"} & set(rel))
            if is_license_rel and named is None:
                self.other_license_links.append(href)
            elif named is not None:
                kind = "rel_license" if is_license_rel else "cc_link"
                position = "head" if tag == "link" else None
                self.mark(kind, named, tag, position)
        if tag == "img":
            for key in ("src", "data-src", "data-lazy-src", "data-original", "srcset"):
                value = (attributes.get(key) or "").strip()
                if value and is_badge(value):
                    self.mark("badge", license_from_url(value), "img")
                    break
        if tag == "meta":
            self.inspect_meta(attributes)
        itemtype = attributes.get("itemtype")
        if itemtype:
            self.schema_types += [_schema_type(value) for value in itemtype.split()]
        if (attributes.get("itemprop") or "").strip().lower() == "license":
            item = attributes.get("href") or attributes.get("content") or attributes.get("src")
            if item:
                self.license_value(item, "microdata")
        prop = (attributes.get("property") or "").strip().lower()
        if prop in _LICENSE_PROPERTIES and tag != "meta":
            resource = (
                attributes.get("href") or attributes.get("resource") or attributes.get("content")
            )
            if resource:
                self.license_value(resource, "rdfa")

    def inspect_meta(self, attributes: Mapping[str, str | None]) -> None:
        name = (attributes.get("name") or attributes.get("property") or "").strip().lower()
        content = (attributes.get("content") or "").strip()
        if not name or not content:
            return
        if name == "robots":
            self.robots += [token.strip() for token in content.lower().split(",") if token.strip()]
        elif name == "tdm-reservation":
            self.tdm_reservation = content
        elif name == "tdm-policy":
            self.tdm_policy = content
        elif name == "generator" and self.generator is None:
            self.generator = content[:200]
        elif name == "og:type" and self.og_type is None:
            self.og_type = content[:100]
        elif name in _LICENSE_PROPERTIES:
            self.license_value(content, "meta")

    def read_json_ld(self, text: str) -> None:
        text = text.strip()
        for wrapper in ("<!--", "-->", "<![CDATA[", "]]>"):
            text = text.replace(wrapper, "")
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return
        for key, value in _json_values(data):
            if key == "@type":
                types = value if isinstance(value, list) else [value]
                self.schema_types += [_schema_type(t) for t in types if isinstance(t, str)]
            elif key.lower() == "license":
                for item in value if isinstance(value, list) else [value]:
                    if isinstance(item, str):
                        self.license_value(item, "json-ld")
                    elif isinstance(item, dict):
                        for field in ("@id", "url", "name"):
                            if isinstance(item.get(field), str):
                                self.license_value(item[field], "json-ld")
                                break


def _clean_text(text: str) -> str:
    text = re.sub(r"[ \t\r\f\v\u00a0]+", " ", text)
    return re.sub(r" ?\n[\s]*", "\n", text).strip()


def scan_page(html: str) -> PageScan:
    """Scan a page's HTML; see the module docstring."""
    walker = _Walker()
    error = False
    try:
        walker.feed(html)
        walker.close()
    except (AssertionError, ValueError, IndexError):
        error = True
    texts = {name: _clean_text("".join(parts)) for name, parts in walker.texts.items()}
    marks = list(walker.marks)
    for region, text in texts.items():
        if region != "head" and text:
            marks += [
                LicenseMark("sentence", name, region, "text") for name in licenses_in_text(text)
            ]
    return PageScan(
        marks=tuple(marks),
        other_license_links=tuple(dict.fromkeys(walker.other_license_links)),
        robots=tuple(dict.fromkeys(walker.robots)),
        tdm_reservation=walker.tdm_reservation,
        tdm_policy=walker.tdm_policy,
        schema_types=tuple(dict.fromkeys(walker.schema_types)),
        html_lang=walker.html_lang,
        generator=walker.generator,
        og_type=walker.og_type,
        title=walker.title,
        texts=texts,
        parse_error=error,
    )


_META_CHARSET = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_:.-]+)""", re.IGNORECASE
)
_HEADER_CHARSET = re.compile(r"charset\s*=\s*[\"']?\s*([A-Za-z0-9_:.-]+)", re.IGNORECASE)
_ALIASES = {
    "iso-8859-1": "windows-1252",
    "latin1": "windows-1252",
    "us-ascii": "windows-1252",
    "iso-8859-9": "windows-1254",
    "latin5": "windows-1254",
}


def declared_charset(payload: bytes, content_type: str | None) -> str | None:
    """The character encoding the HTTP ``Content-Type`` or, failing that, a ``meta`` tag in the
    first 4 KiB declares; None if neither does. As in browsers, ISO-8859-1 is read as
    windows-1252 and ISO-8859-9 as windows-1254."""
    match = _HEADER_CHARSET.search(content_type or "")
    found = match.group(1) if match else None
    if found is None:
        meta = _META_CHARSET.search(payload[:4096])
        found = meta.group(1).decode("ascii", errors="replace") if meta else None
    if found is None:
        return None
    found = found.strip().lower()
    return _ALIASES.get(found, found)


def decode_html(payload: bytes, content_type: str | None = None) -> tuple[str, str]:
    """Decode a page; return the text and the encoding used. A UTF-8 byte order mark wins, then
    the declared encoding, then UTF-8; bytes that do not decode are replaced."""
    if payload.startswith(b"\xef\xbb\xbf"):
        return payload[3:].decode("utf-8", errors="replace"), "utf-8"
    charset = declared_charset(payload, content_type)
    if charset is not None:
        try:
            return payload.decode(charset), charset
        except LookupError:
            pass
        except UnicodeDecodeError:
            if charset in ("utf-8", "utf8"):
                return payload.decode("utf-8", errors="replace"), "utf-8"
            return payload.decode(charset, errors="replace"), charset
    try:
        return payload.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return payload.decode("utf-8", errors="replace"), "utf-8"
