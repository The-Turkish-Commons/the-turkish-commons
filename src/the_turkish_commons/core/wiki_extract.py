"""A+ extraction of a Wikipedia article: the search text, cut along the wikitext structure.

The inputs are two fields of a CirrusSearch index record:

- ``text`` ("A"): the article text with its templates expanded, so dates, units,
  names and numbers produced by templates are there, but without paragraph
  breaks or headings, and with reference lists at the end;
- ``source_text``: the wikitext, read by ``the_turkish_commons.core.wikitext``
  into headings and lines ("B").

Each B line is located in A with word anchors, and the A span becomes the line's
text. Anchors never cross a template mark, and a line not found within the
search window is looked up once more with a unique anchor in the rest of A
(template output, such as a long generated list, can push it far). Then:

- A text between located lines (or before the first one):
  - spanning a left-out section or gallery: cut;
  - at most ``SMALL_GAP`` words: attached to the neighbouring line if there is
    evidence that it belongs to it (no space between them, or the line starts
    or ends with template output there), otherwise dropped;
  - longer: kept as a block of its own (``a_only``), usually template output.
- A text after the last located line (reference and link lists): cut.
- Tables come from the wikitext (A has none) and keep their place.
- Code blocks come from the wikitext too. A has their code flattened: it is
  located like a line and replaced by the code block (A text spanning a code
  block that is not located is cut).
- A paragraph with preformatted lines is located as a whole, and its A text is
  cut back into those lines.
- A B line that cannot be located keeps its own wikitext rendering
  (``origin="b"``), so that its content is not lost silently, unless every one
  of its words is in the ``a_only`` block kept for the same gap.

``to_markdown`` also removes markup that the search text and the wikitext rendering
leave behind outside code blocks: behaviour switches (``__NOTOC__``,
``__İÇİNDEKİLER__``), transclusion tags (``<noinclude>``, ``<onlyinclude>``),
layout tags (``<center>``, ``<small>``) and Parsoid tags with an ``mw`` id
(``<i id="mwAB">x</i>`` becomes ``x``).
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from the_turkish_commons.core.wikitext import (
    DEFAULT_OPTIONS,
    TEMPLATE_MARK,
    Boundary,
    Code,
    Line,
    PageStructure,
    Piece,
    SectionHeading,
    Table,
    WikitextOptions,
    page_structure,
)

SMALL_GAP = 12
"""Unlocated A text of at most this many words is attached to a neighbouring line or dropped."""

_WINDOW = 400  # words after the previous line that are searched for a line's start
_SHORT_ANCHOR_WINDOW = 30  # the same, for anchors of fewer than 3 words
_ANCHOR = 4  # anchor length in words
_TRIES = 6  # anchor positions tried per segment
_WORD = re.compile(r"\w+")
_SPACES = re.compile(r"\s+")
_STRIPPED_MARKUP = re.compile(
    r"( ?)(?:__[A-ZÇĞİÖŞÜ]{3,}__"  # behaviour switch
    r"|(?i:</?(?:noinclude|includeonly|onlyinclude|center|small)\b[^>]*>)"
    r'|<br id="mw[^"]*"[^>]*>)'
    r"( ?)"
)
_PARSOID_TAG = re.compile(r'<(\w+) id="mw[^"]*"[^>]*>(.*?)</\1>', re.DOTALL)


@dataclass(frozen=True, slots=True)
class OutputLine:
    text: str
    marker: str = ""
    """List markup of the wikitext line (``*``, ``#*``, ...); empty for paragraph text."""
    origin: Literal["a", "b"] = "a"
    """``a``: text located in the search text; ``b``: the wikitext's own rendering."""


@dataclass(frozen=True, slots=True)
class Block:
    kind: Literal["heading", "text", "a_only", "table", "code"]
    lines: tuple[OutputLine, ...]
    level: int = 0
    """Heading level (number of ``=`` signs); 0 for other blocks."""


@dataclass(frozen=True, slots=True)
class ExtractionStats:
    lines: int
    """Wikitext lines with words."""
    lines_located: int
    fallback_lines: int
    """Lines kept with their wikitext rendering because they were not found in A."""
    fallback_chars: int
    a_only_chars: int
    """A text kept as blocks of its own."""
    gaps_attached: int
    gaps_dropped: int
    """Small A gaps dropped for lack of evidence."""
    gap_chars_dropped: int
    cut_chars: int
    """A text cut: with left-out sections, galleries and code blocks not located, and
    after the last located line."""
    tables: int = 0
    table_chars: int = 0
    code_blocks: int = 0
    code_located: int = 0
    """Code blocks whose flattened code was located in A."""
    code_chars: int = 0


@dataclass(frozen=True, slots=True)
class Extraction:
    blocks: tuple[Block, ...]
    dropped_sections: tuple[str, ...]
    """Titles of the sections left out."""
    stats: ExtractionStats


def extract_article(
    text: str, source_text: str, options: WikitextOptions = DEFAULT_OPTIONS
) -> Extraction:
    """Extract an article from a CirrusSearch record's ``text`` and ``source_text``."""
    return align(text, page_structure(source_text, options))


def to_markdown(blocks: Sequence[Block]) -> str:
    """Render blocks as Markdown: ``##`` headings, ``-`` and ``1.`` list items, tables.

    Blocks are separated by blank lines. The article title is not added here (it
    is prefixed on export).
    """
    parts: list[str] = []
    for block in blocks:
        if block.kind == "code":
            parts.append(block.lines[0].text)
        elif block.kind == "heading":
            title = strip_leftover_markup(block.lines[0].text)
            if title:
                parts.append(f"{'#' * max(block.level, 2)} {title}")
        elif block.kind == "table":
            parts.append(strip_leftover_markup(block.lines[0].text))
        else:
            parts.append(strip_leftover_markup("\n".join(_render_lines(block.lines))))
    return "\n\n".join(part for part in parts if part)


def strip_leftover_markup(text: str) -> str:
    """Remove behaviour switches and leftover tags; drop lines that only held them."""
    previous = None
    while previous != text:  # nested Parsoid tags
        previous, text = text, _PARSOID_TAG.sub(r"\2", text)
    lines = []
    for line in text.split("\n"):
        cleaned = _STRIPPED_MARKUP.sub(_one_space, line).rstrip()
        if cleaned.strip() or not line.strip():
            lines.append(cleaned)
    return "\n".join(lines).strip("\n")


def _one_space(match: re.Match[str]) -> str:
    """Keep one of the spaces around removed markup, so words stay apart, but none at a line's
    start or end."""
    if match.start() == 0 or match.end() == len(match.string):
        return ""
    return " " if match.group(1) or match.group(2) else ""


@dataclass(frozen=True, slots=True)
class _Span:
    start: int
    end: int
    """Word indices in A, inclusive."""
    start_evidence: bool
    """The line starts with template output or words not found in A."""
    end_evidence: bool


class _Words:
    """The words of A, with their positions."""

    def __init__(self, text: str) -> None:
        self.starts: list[int] = []
        self.ends: list[int] = []
        self.words: list[str] = []
        self.positions: dict[str, list[int]] = {}
        for index, match in enumerate(_WORD.finditer(text)):
            self.starts.append(match.start())
            self.ends.append(match.end())
            self.words.append(match.group())
            self.positions.setdefault(match.group(), []).append(index)

    def _matches(self, position: int, anchor: Sequence[str]) -> bool:
        return position + len(anchor) <= len(self.words) and all(
            self.words[position + offset] == anchor[offset] for offset in range(1, len(anchor))
        )

    def find(self, anchor: Sequence[str], low: int, high: int) -> int | None:
        """First position in ``[low, high]`` where ``anchor`` starts."""
        candidates = self.positions.get(anchor[0], [])
        for position in candidates[bisect_left(candidates, low) :]:
            if position > high:
                return None
            if self._matches(position, anchor):
                return position
        return None

    def find_unique(self, anchor: Sequence[str], low: int) -> int | None:
        """The position at or after ``low`` where ``anchor`` starts, if there is exactly one."""
        found: int | None = None
        candidates = self.positions.get(anchor[0], [])
        for position in candidates[bisect_left(candidates, low) :]:
            if self._matches(position, anchor):
                if found is not None:
                    return None
                found = position
        return found


def _segments(tokens: Sequence[str]) -> list[list[str]]:
    """Split a line's tokens at template marks."""
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token == TEMPLATE_MARK:
            segments.append([])
        else:
            segments[-1].append(token)
    return segments


def _find_start(words: _Words, segments: list[list[str]], cursor: int) -> tuple[int, bool] | None:
    skipped = False
    for number, segment in enumerate(segments):
        if not segment:
            continue
        for offset in range(min(_TRIES, len(segment))):
            anchor = segment[offset : offset + _ANCHOR]
            window = _WINDOW if len(anchor) >= 3 else _SHORT_ANCHOR_WINDOW
            position = words.find(anchor, cursor, cursor + window)
            if position is not None:
                return position, skipped or number > 0 or offset > 0
        skipped = True
    # Template output (e.g. a long generated list) can push the line past the window.
    for number, segment in enumerate(segments):
        if len(segment) >= _ANCHOR:
            position = words.find_unique(segment[:_ANCHOR], cursor)
            if position is not None:
                return position, number > 0
    return None


def _find_end(
    words: _Words, segments: list[list[str]], low: int, high: int
) -> tuple[int, bool] | None:
    skipped = False
    last = len(segments) - 1
    for number in range(last, -1, -1):
        segment = segments[number]
        if not segment:
            continue
        for offset in range(min(_TRIES, len(segment))):
            anchor = segment[max(0, len(segment) - offset - _ANCHOR) : len(segment) - offset]
            position = words.find(anchor, low, high)
            if position is not None:
                return position + len(anchor) - 1, skipped or number < last or offset > 0
        skipped = True
    return None


def _locate(words: _Words, tokens: Sequence[str], cursor: int) -> _Span | None:
    segments = _segments(tokens)
    line_words = sum(len(segment) for segment in segments)
    start = _find_start(words, segments, cursor)
    if start is None:
        return None
    position, start_evidence = start
    # A's span is rarely shorter than the line (A only adds template output), so an end
    # that would make it much shorter is an earlier repeat of the line's last words.
    low = position + max(0, int(line_words * 0.6) - 4)
    high = position + 2 * line_words + 80 + 60 * (len(segments) - 1)
    end = _find_end(words, segments, low, high)
    if end is None or end[0] < position:
        return None
    return _Span(position, end[0], start_evidence, end[1])


def _normalize(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def _all_words_in(words: Sequence[str], text: str) -> bool:
    """Whether ``text`` has each of ``words`` (as often as it occurs in ``words``)."""
    return not Counter(words) - Counter(_WORD.findall(text))


def _is_cut(element: object) -> bool:
    """Search text spanning this element is cut: left out on purpose, or kept from wikitext."""
    if isinstance(element, Code):
        return True
    return isinstance(element, Boundary) and element.kind in ("section", "gallery", "cut")


@dataclass
class _Counts:
    gaps_attached: int = 0
    gaps_dropped: int = 0
    gap_chars_dropped: int = 0
    a_only_chars: int = 0
    cut_chars: int = 0
    fallback_lines: int = 0
    fallback_chars: int = 0
    inserted: dict[int, list[str]] = field(default_factory=dict)
    """A-only text to insert before an element."""
    kept_gaps: dict[int, str] = field(default_factory=dict)
    """A-only text kept for the gap that ends at a located line (key)."""


def align(a_text: str, page: PageStructure) -> Extraction:
    """Locate the page's lines in ``a_text`` and build the article's blocks."""
    words = _Words(a_text)
    elements = page.elements
    located: dict[int, _Span] = {}
    cursor = 0
    lines = 0
    for index, element in enumerate(elements):
        if isinstance(element, Line):
            lines += 1
        elif not isinstance(element, Code) or not element.tokens:
            continue
        span = _locate(words, element.tokens, cursor)
        if span is not None:
            located[index] = span
            cursor = span.end + 1

    order = sorted(located)
    spans = {index: _char_span(a_text, words, located[index]) for index in order}
    for index in order:
        element = elements[index]
        if isinstance(element, Code):
            spans[index] = _code_chars(a_text, words, located[index], spans[index], element)
    counts = _Counts()
    previous = -1
    for current in order:
        start = spans[previous][1] if previous >= 0 else 0
        end = spans[current][0]
        if end > start:
            _handle_gap(a_text[start:end], previous, current, elements, located, spans, counts)
        previous = current
    tail_start = spans[order[-1]][1] if order else 0
    counts.cut_chars += len(a_text[tail_start:].strip())

    blocks = _build_blocks(a_text, words, elements, order, located, spans, counts)
    code_located = sum(isinstance(elements[index], Code) for index in order)
    stats = ExtractionStats(
        lines=lines,
        lines_located=len(order) - code_located,
        fallback_lines=counts.fallback_lines,
        fallback_chars=counts.fallback_chars,
        a_only_chars=counts.a_only_chars,
        gaps_attached=counts.gaps_attached,
        gaps_dropped=counts.gaps_dropped,
        gap_chars_dropped=counts.gap_chars_dropped,
        cut_chars=counts.cut_chars,
        tables=sum(isinstance(element, Table) for element in elements),
        table_chars=sum(
            len(element.markdown) for element in elements if isinstance(element, Table)
        ),
        code_blocks=sum(isinstance(element, Code) for element in elements),
        code_located=code_located,
        code_chars=sum(len(element.markdown) for element in elements if isinstance(element, Code)),
    )
    return Extraction(tuple(_drop_empty_headings(blocks)), page.dropped_sections, stats)


def _split_pieces(
    a_text: str, words: _Words, span: _Span, chars: list[int], pieces: Sequence[Piece]
) -> str:
    """The A text of a located paragraph, cut into the lines of its pieces.

    Each piece after the first starts where its first words are found, after the
    previous piece; a piece whose words are not found stays on the previous line.
    """
    start, end = chars
    cuts = [(start, pieces[0].indent)]
    previous, previous_words = span.start, _word_count(pieces[0])
    for piece in pieces[1:]:
        anchor = next((segment[:_ANCHOR] for segment in _segments(piece.tokens) if segment), [])
        low = previous + max(1, int(previous_words * 0.6))
        position = words.find(anchor, low, span.end) if anchor else None
        if position is None:
            previous_words += _word_count(piece)
            continue
        offset = words.starts[position]
        while offset > cuts[-1][0] and not a_text[offset - 1].isspace():
            offset -= 1  # punctuation before the first word, such as "//" or "("
        cuts.append((offset, piece.indent))
        previous, previous_words = position, _word_count(piece)
    lines = []
    for (offset, indent), (next_offset, _) in zip(cuts, [*cuts[1:], (end, 0)], strict=True):
        text = _normalize(a_text[offset:next_offset])
        if text:
            lines.append(" " * indent + text)
    return "\n".join(lines)


def _code_chars(a_text: str, words: _Words, span: _Span, chars: list[int], code: Code) -> list[int]:
    """Widen a located code block's span over the symbols before its first word and
    after its last one (``{``, ``});``), so that they are not taken for text."""
    body = code.markdown.split("\n", 1)[1].rsplit("\n", 1)[0]
    pieces = _WORD.split(body)
    lead = sum(not char.isspace() for char in pieces[0])
    trail = sum(not char.isspace() for char in pieces[-1])
    start = _over_symbols(a_text, words.starts[span.start], -1, lead)
    end = _over_symbols(a_text, words.ends[span.end], 1, trail)
    return [min(start, chars[0]), max(end, chars[1])]


def _over_symbols(text: str, position: int, step: int, count: int) -> int:
    """Move from ``position`` over spaces and up to ``count`` other non-word characters."""
    while count > 0:
        index = position - 1 if step < 0 else position
        if not 0 <= index < len(text) or _WORD.match(text, index):
            break
        if not text[index].isspace():
            count -= 1
        position += step
    return position


def _word_count(piece: Piece) -> int:
    return sum(token != TEMPLATE_MARK for token in piece.tokens)


def _char_span(text: str, words: _Words, span: _Span) -> list[int]:
    """Character range of a word span, widened to punctuation attached to it."""
    start, end = words.starts[span.start], words.ends[span.end]
    while start > 0 and not text[start - 1].isspace() and not text[start - 1].isalnum():
        start -= 1
    while end < len(text) and not text[end].isspace() and not text[end].isalnum():
        end += 1
    return [start, end]


def _handle_gap(
    gap: str,
    previous: int,
    current: int,
    elements: Sequence[object],
    located: dict[int, _Span],
    spans: dict[int, list[int]],
    counts: _Counts,
) -> None:
    """Handle the A text between the located lines ``previous`` (-1: none) and ``current``."""
    size = len(_WORD.findall(gap))
    if size == 0:
        return
    # A code block keeps its wikitext rendering, so A text attached to it would be lost.
    current_is_line = isinstance(elements[current], Line)
    previous_is_line = previous >= 0 and isinstance(elements[previous], Line)
    if any(_is_cut(elements[index]) for index in range(previous + 1, current)):
        counts.cut_chars += len(gap.strip())
    elif (
        size <= SMALL_GAP
        and current_is_line
        and (not gap[-1].isspace() or located[current].start_evidence)
    ):
        spans[current][0] -= len(gap)
        counts.gaps_attached += 1
    elif (
        size <= SMALL_GAP
        and previous_is_line
        and (not gap[0].isspace() or located[previous].end_evidence)
    ):
        spans[previous][1] += len(gap)
        counts.gaps_attached += 1
    elif size <= SMALL_GAP:
        counts.gaps_dropped += 1
        counts.gap_chars_dropped += len(gap.strip())
    else:
        between = range(previous + 1, current)
        target = next((i for i in between if isinstance(elements[i], Line)), None)
        if target is None:
            target = next((i for i in between if not isinstance(elements[i], Line)), current)
        counts.inserted.setdefault(target, []).append(_normalize(gap))
        counts.a_only_chars += len(gap.strip())
        counts.kept_gaps[current] = gap


def _build_blocks(
    a_text: str,
    words: _Words,
    elements: Sequence[object],
    order: list[int],
    located: dict[int, _Span],
    spans: dict[int, list[int]],
    counts: _Counts,
) -> list[Block]:
    blocks: list[Block] = []
    open_lines: list[OutputLine] = []
    open_block = 0

    def close() -> None:
        nonlocal open_block
        if open_lines:
            blocks.append(Block("text", tuple(open_lines)))
            open_lines.clear()
        open_block = 0

    def add(line: OutputLine, block: int) -> None:
        nonlocal open_block
        if open_block != block:
            close()
            open_block = block
        open_lines.append(line)

    for index, element in enumerate(elements):
        if isinstance(element, Boundary) and element.kind == "box":
            close()
        for extra in counts.inserted.get(index, ()):
            close()
            blocks.append(Block("a_only", (OutputLine(extra),)))
        if isinstance(element, SectionHeading):
            close()
            blocks.append(Block("heading", (OutputLine(element.title),), element.level))
        elif isinstance(element, Table):
            close()
            blocks.append(Block("table", (OutputLine(element.markdown),)))
        elif isinstance(element, Code):
            close()
            blocks.append(Block("code", (OutputLine(element.markdown),)))
        elif isinstance(element, Boundary):
            close()
        elif isinstance(element, Line) and index in spans and element.pieces:
            text = _split_pieces(a_text, words, located[index], spans[index], element.pieces)
            add(OutputLine(text, element.marker), element.block)
        elif isinstance(element, Line) and index in spans:
            start, end = spans[index]
            add(OutputLine(_normalize(a_text[start:end]), element.marker), element.block)
        elif isinstance(element, Line):
            following = bisect_right(order, index)
            kept = counts.kept_gaps.get(order[following]) if following < len(order) else None
            line_words = [token for token in element.tokens if token != TEMPLATE_MARK]
            if kept is not None and _all_words_in(line_words, kept):
                close()  # its words are all in the A-only block kept for this gap
                continue
            text = (
                "\n".join(" " * piece.indent + piece.text for piece in element.pieces)
                or element.text
            )
            add(OutputLine(text, element.marker, "b"), element.block)
            counts.fallback_lines += 1
            counts.fallback_chars += len(element.text)
    close()
    return blocks


def _drop_empty_headings(blocks: list[Block]) -> list[Block]:
    """Drop headings with no content before the next heading of the same or a higher level."""
    kept: list[Block] = []
    for index, block in enumerate(blocks):
        if block.kind == "heading":
            following = next(
                (
                    other
                    for other in blocks[index + 1 :]
                    if other.kind != "heading" or other.level <= block.level
                ),
                None,
            )
            if following is None or following.kind == "heading":
                continue
        kept.append(block)
    return kept


def _render_lines(lines: Sequence[OutputLine]) -> list[str]:
    rendered: list[str] = []
    numbers: dict[int, int] = {}
    for line in lines:
        depth = len(line.marker)
        for deeper in [level for level in numbers if level > depth]:
            del numbers[deeper]  # a nested numbered list restarts
        if not line.marker:
            numbers.clear()
            rendered.append(line.text)
            continue
        indent = "  " * (depth - 1)
        if line.marker[-1] == "#":
            numbers[depth] = numbers.get(depth, 0) + 1
            rendered.append(f"{indent}{numbers[depth]}. {line.text}")
        else:
            numbers.pop(depth, None)
            bullet = "- " if line.marker[-1] == "*" else ""
            rendered.append(f"{indent}{bullet}{line.text}")
    return rendered
