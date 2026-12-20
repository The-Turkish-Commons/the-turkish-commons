"""MDX pages of translated documentation, and keeping their Turkish blocks (``docs/oss-docs.md``).

React's documentation is written in MDX: Markdown with JSX components such as ``<Intro>``,
``<Note>`` or ``<Sandpack>``. ``mdx_page`` turns a page into its title and its prose blocks:

- The front matter gives the title; ``{/* ... */}`` comments (heading anchors) are removed.
- Fenced code blocks are removed, and so are components that hold code, consoles, videos,
  pictures, cards or people (``DROPPED_COMPONENTS``), with everything inside them.
- The tags of the other components are removed and their content is kept.
- Horizontal rules are removed; inline markup is removed with ``doc_markup.markdown_inline``.

Translations are partial: a page can mix translated and English paragraphs. ``turkish_blocks``
keeps the blocks that a language identifier reads as Turkish (phase 3 plan §9.2; source
candidates §5-3). The rule was written before it was run on the pages:

- A block with at least ``MIN_BLOCK_CHARS`` characters of prose (``language.lid_text``) is
  Turkish if its probability of Turkish is at least ``MIN_TURKISH``.
- A shorter block (a heading, a short list) follows the next judged block, or the previous one
  at the end of the page.
- A page with no judged block keeps nothing.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from the_turkish_commons.core.doc_markup import markdown_inline
from the_turkish_commons.core.language import lid_text

MIN_BLOCK_CHARS = 40
MIN_TURKISH = 0.5

DROPPED_COMPONENTS = frozenset(
    {
        "Sandpack",
        "SandpackRSC",
        "SandpackWithHTMLOutput",
        "TerminalBlock",
        "ConsoleBlock",
        "ConsoleBlockMulti",
        "ConsoleLogLine",
        "YouTubeIframe",
        "TeamMember",
        "InlineToc",
        "BlogCard",
        "Illustration",
        "IllustrationBlock",
        "CodeStep",
    }
)
"""Components whose content is code, output, media, links or people, dropped whole."""

_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---[ \t]*\n", re.DOTALL)
_TITLE = re.compile(r"^title:\s*(.+?)\s*$", re.MULTILINE)
_COMMENT = re.compile(r"\{/\*.*?\*/\}", re.DOTALL)
_FENCE = re.compile(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$\n?", re.MULTILINE | re.DOTALL)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_RULE = re.compile(r"^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$", re.MULTILINE)
_TAG = re.compile(r"</?([A-Za-z][A-Za-z0-9.]*)\b(?:[^<>{}]|\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})*?/?>")
_BLANKS = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)*")


@dataclass(frozen=True, slots=True)
class MdxPage:
    title: str | None
    blocks: tuple[str, ...]
    """Prose blocks, in order, with inline markup removed."""


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _drop_components(text: str) -> str:
    """Remove the dropped components with their content; self-closing ones too."""
    names = "|".join(sorted(DROPPED_COMPONENTS, key=len, reverse=True))
    pair = re.compile(rf"<({names})\b[^>]*?(?<!/)>.*?</\1\s*>", re.DOTALL)
    single = re.compile(rf"<(?:{names})\b(?:[^<>]|\{{[^{{}}]*\}})*/>", re.DOTALL)
    previous = None
    while previous != text:
        previous = text
        text = pair.sub("\n\n", text)
    return single.sub("", text)


def _remove_tags(text: str) -> str:
    """Remove JSX and HTML tags; a line left empty becomes a block break."""

    def replace(match: re.Match[str]) -> str:
        return "\n" if "\n" in match.group(0) else ""

    lines = []
    for line in _TAG.sub(replace, text).split("\n"):
        lines.append("" if not line.strip() else line.rstrip())
    return "\n".join(lines)


def mdx_page(text: str) -> MdxPage:
    """The title and prose blocks of an MDX page."""
    text = text.replace("\r\n", "\n")
    title = None
    front = _FRONT_MATTER.match(text)
    if front:
        found = _TITLE.search(front.group(1))
        if found:
            title = _strip_quotes(found.group(1)).strip() or None
        text = text[front.end() :]
    text = _COMMENT.sub("", text)
    text = _HTML_COMMENT.sub("", text)
    text = _FENCE.sub("\n", text)
    text = _drop_components(text)
    text = _RULE.sub("", text)
    text = _remove_tags(text)
    blocks = []
    for raw in _BLANKS.split(text):
        block = "\n".join(markdown_inline(line).rstrip() for line in raw.strip("\n").split("\n"))
        block = _dedent(block).strip()
        if block and any(ch.isalnum() for ch in block):
            blocks.append(block)
    return MdxPage(title=title, blocks=tuple(blocks))


def _dedent(block: str) -> str:
    lines = block.split("\n")
    indents = [len(line) - len(line.lstrip()) for line in lines if line.strip()]
    cut = min(indents, default=0)
    return "\n".join(line[cut:] for line in lines)


@dataclass(frozen=True, slots=True)
class BlockDecisions:
    kept: tuple[str, ...]
    judged: int
    """Blocks long enough to be judged."""
    judged_turkish: int
    dropped: int
    """Blocks dropped, judged or not."""


def turkish_blocks(blocks: Sequence[str], turkish_score: Callable[[str], float]) -> BlockDecisions:
    """Keep the blocks read as Turkish (module docstring); ``turkish_score`` gives P(tur_Latn)."""
    decisions: list[bool | None] = []
    judged = judged_turkish = 0
    for block in blocks:
        prose = lid_text(block)
        if len(prose) < MIN_BLOCK_CHARS:
            decisions.append(None)
            continue
        judged += 1
        turkish = turkish_score(block) >= MIN_TURKISH
        judged_turkish += turkish
        decisions.append(turkish)
    following: bool | None = None
    resolved: list[bool | None] = [None] * len(decisions)
    for index in range(len(decisions) - 1, -1, -1):
        if decisions[index] is not None:
            following = decisions[index]
        resolved[index] = following
    previous: bool | None = None
    for index, decision in enumerate(resolved):
        if decision is None:
            resolved[index] = previous
        else:
            previous = decision
    kept = tuple(block for block, keep in zip(blocks, resolved, strict=True) if keep)
    return BlockDecisions(
        kept=kept, judged=judged, judged_turkish=judged_turkish, dropped=len(blocks) - len(kept)
    )
