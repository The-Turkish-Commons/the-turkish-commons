"""Unicode and whitespace normalization.

The goal is a canonical form without changing content: no lowercasing, no
quote or punctuation changes, and indentation inside lines is kept (Wikibooks
pages contain code).
"""

from __future__ import annotations

import re
import unicodedata

from the_turkish_commons.core.transform import Transformed

_LINE_BREAKS = re.compile("\r\n|[\r\x0b\x0c\x85\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]")
"""CRLF, CR, vertical tab, form feed, NEL and Unicode line/paragraph separators."""

_INVISIBLE = re.compile(
    "["
    "\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f"  # C0/C1 controls except tab, newline and line breaks
    "\N{SOFT HYPHEN}"
    "\N{ZERO WIDTH SPACE}"
    "\N{LEFT-TO-RIGHT MARK}\N{RIGHT-TO-LEFT MARK}"
    "\N{LEFT-TO-RIGHT EMBEDDING}-\N{RIGHT-TO-LEFT OVERRIDE}"
    "\N{WORD JOINER}"
    "\N{LEFT-TO-RIGHT ISOLATE}-\N{POP DIRECTIONAL ISOLATE}"
    "\N{ZERO WIDTH NO-BREAK SPACE}"  # also the byte order mark
    "\ufdd0-\ufdef"  # noncharacters, never meant to be interchanged
    + "".join(chr(plane * 0x10000 + last) for plane in range(17) for last in (0xFFFE, 0xFFFF))
    + "]"
)
"""Characters that carry no content in Turkish text, and Unicode noncharacters
(U+FDD0..U+FDEF, U+FFFE, U+FFFF and their equivalents in every plane). ZWJ and ZWNJ
are kept because emoji sequences and other scripts need them. U+FFFD (the
replacement character) is kept: where it occurs it is in the source text."""

_SPACES = re.compile(
    "["
    "\N{NO-BREAK SPACE}"
    "\N{OGHAM SPACE MARK}"
    "\N{EN QUAD}-\N{HAIR SPACE}"
    "\N{NARROW NO-BREAK SPACE}"
    "\N{MEDIUM MATHEMATICAL SPACE}"
    "\N{IDEOGRAPHIC SPACE}"
    "]"
)
"""Space separators other than U+0020 (no-break, en/em, thin, ideographic, ...)."""

_TRAILING_SPACE = re.compile(r"[ \t]+(?=\n|\Z)")
_BLANK_LINES = re.compile(r"\n{3,}")


def normalize_text(text: str) -> Transformed:
    """Normalize line breaks, invisible characters, spaces and Unicode form.

    1. Line breaks become ``\\n``.
    2. Invisible characters are removed.
    3. Non-standard spaces become U+0020.
    4. The text is put in Unicode NFC.
    5. Trailing spaces and tabs are removed from each line, runs of three or
       more newlines become two, and the whole text is stripped.

    Spaces inside a line and leading indentation are not changed.
    """
    changes: dict[str, int] = {}

    def apply(pattern: re.Pattern[str], replacement: str, label: str) -> None:
        nonlocal text
        text, count = pattern.subn(replacement, text)
        if count:
            changes[label] = count

    apply(_LINE_BREAKS, "\n", "line_breaks")
    apply(_INVISIBLE, "", "invisible_chars")
    apply(_SPACES, " ", "nonstandard_spaces")

    nfc = unicodedata.normalize("NFC", text)
    if nfc != text:
        changes["nfc"] = 1
        text = nfc

    text, trailing = _TRAILING_SPACE.subn("", text)
    text, blank = _BLANK_LINES.subn("\n\n", text)
    stripped = text.strip()
    whitespace = trailing + blank + (stripped != text)
    if whitespace:
        changes["whitespace"] = whitespace
    return Transformed(stripped, changes)
