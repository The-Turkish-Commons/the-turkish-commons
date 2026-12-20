"""Inline markup of documentation translations, turned into plain text (``docs/oss-docs.md``).

Translations in ``.po`` files keep the markup of the original: reStructuredText for Godot
(``:ref:`Node <class_Node>```, ``\\`text <url>\\`_``, ``**bold**``), Markdown for mdBook
projects such as Comprehensive Rust (``[text](url)``, ``**bold**``), AsciiDoc for Fedora
(``link:++url++[text]``, ``[command]#dnf#``, ``kbd:[Enter]``). Links keep their text,
roles their text or the last part of their target, emphasis its words; inline code keeps its
backticks (one pair), as in the other TTC sources' Markdown.
"""

from __future__ import annotations

import re

# reStructuredText
_ROLE_WITH_TEXT = re.compile(r":[\w:+.-]+:`([^`<]*?)\s*<[^`>]*>`")
_ROLE = re.compile(r":[\w:+.-]+:`(~?[^`]*)`")
_LINK_WITH_URL = re.compile(r"`([^`<]+?)\s*<[^`>]*>`__?")
_LINK = re.compile(r"`([^`]+)`__?(?!\w)")
_DOUBLE_CODE = re.compile(r"``([^`]+)``")
_STRONG = re.compile(r"\*\*(?=\S)([^*]+?)(?<=\S)\*\*")
_EMPHASIS = re.compile(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])")
_SUBSTITUTION = re.compile(r"\|([\w -]+)\|")
_ESCAPED_SPACE = re.compile(r"\\ ")

# Markdown
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_REF_LINK = re.compile(r"\[([^\]]+)\]\[[^\]]*\]")
_MD_UNDERSCORE = re.compile(r"(?<![\w`])_(?=\S)([^_`]+?)(?<=\S)_(?![\w`])")
_HTML_TAG = re.compile(r"</?[A-Za-z][\w-]*(?:\s[^<>]*)?/?>")


def rst_inline(text: str) -> str:
    """Plain text of a reStructuredText fragment's inline markup."""
    text = _ROLE_WITH_TEXT.sub(lambda m: m.group(1), text)
    text = _ROLE.sub(lambda m: _last_part(m.group(1)), text)
    text = _LINK_WITH_URL.sub(lambda m: m.group(1), text)
    text = _DOUBLE_CODE.sub(lambda m: f"`{m.group(1)}`", text)
    text = _LINK.sub(lambda m: m.group(1), text)
    text = _STRONG.sub(lambda m: m.group(1), text)
    text = _EMPHASIS.sub(lambda m: m.group(1), text)
    text = _SUBSTITUTION.sub(lambda m: m.group(1), text)
    return _ESCAPED_SPACE.sub("", text).strip()


def markdown_inline(text: str) -> str:
    """Plain text of a Markdown fragment's links, images, emphasis and HTML tags; code spans
    and fenced code are kept."""
    text = _MD_IMAGE.sub("", text)
    text = _MD_LINK.sub(lambda m: m.group(1), text)
    text = _MD_REF_LINK.sub(lambda m: m.group(1), text)
    text = _HTML_TAG.sub("", text)
    text = _STRONG.sub(lambda m: m.group(1), text)
    text = _MD_UNDERSCORE.sub(lambda m: m.group(1), text)
    return text.strip()


def _last_part(target: str) -> str:
    target = target.strip()
    if "<" in target:
        return target.split("<", 1)[0].strip()
    return target[1:].rsplit(".", 1)[-1] if target.startswith("~") else target


# AsciiDoc (Asciidoctor's inline syntax, as Fedora's documentation writes it)
_ADOC_MACRO = re.compile(
    r"(?<![\\A-Za-z0-9])(link|xref|image|kbd|btn|menu|footnote|footnoteref|indexterm2?|pass|"
    r"https?|ftp|mailto|irc):(\+\+[^\[]*?\+\+|[^\s\[]*)\["
)
_ADOC_PASS = re.compile(r"(?<!\\)pass:[\w,]*\[([^\]]*)\]")
_ADOC_INDEX = re.compile(r"\(\(\(.*?\)\)\)")
_ADOC_INDEX_VISIBLE = re.compile(r"\(\((.+?)\)\)")
_ADOC_CROSS = re.compile(r"<<([^<>,]+?)(?:,\s*([^<>]+?))?>>")
_ADOC_ROLE = re.compile(r"\[[\w.-]*\](?=[*_`#+])")
_ADOC_PAIRS = [
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"(?<![\w*\\])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])"), r"\1"),
    (re.compile(r"__(.+?)__"), r"\1"),
    (re.compile(r"(?<![\w\\])_(?=\S)(.+?)(?<=\S)_(?!\w)"), r"\1"),
    (re.compile(r"##(.+?)##"), r"\1"),
    (re.compile(r"(?<![\w#\\])#(?=\S)([^#\n]+?)(?<=\S)#(?![\w#])"), r"\1"),
    (re.compile(r"\+\+\+(.+?)\+\+\+"), r"\1"),
    (re.compile(r"\+\+(.+?)\+\+"), r"\1"),
    (re.compile(r"(?<![\w+\\])\+(?=\S)([^+\n]+?)(?<=\S)\+(?![\w+])"), r"\1"),
]
_ADOC_QUOTES = [
    (re.compile(r'"`(.+?)`"'), "\u201c\\1\u201d"),
    (re.compile(r"'`(.+?)`'"), "\u2018\\1\u2019"),
]
_ADOC_HARD_BREAK = re.compile(r" \+$", re.MULTILINE)
_ADOC_ESCAPE = re.compile(r"\\([*_#`+\[{])")
ADOC_BUILTIN_ATTRIBUTES = {
    "blank": "",
    "empty": "",
    "nbsp": " ",
    "zwsp": "",
    "sp": " ",
    "plus": "+",
    "amp": "&",
    "lt": "<",
    "gt": ">",
    "startsb": "[",
    "endsb": "]",
    "vbar": "|",
    "caret": "^",
    "asterisk": "*",
    "tilde": "~",
    "apostrophe": "'",
    "backslash": "\\",
    "backtick": "`",
    "two-colons": "::",
    "two-semicolons": ";;",
    "quot": '"',
    "deg": "\u00b0",
    "ldquo": "\u201c",
    "rdquo": "\u201d",
    "lsquo": "\u2018",
    "rsquo": "\u2019",
}
"""Asciidoctor's built-in attributes. A project's own attributes (``{PRODUCT}``) are defined
outside the translation and stay as written."""
_ADOC_ATTRIBUTE = re.compile(r"\{([\w-]+)\}")


def asciidoc_inline(text: str) -> str:
    """Plain text of an AsciiDoc fragment's inline markup: macros keep their visible text
    (a link its text, or its address when it has none; ``kbd:[Enter]`` "Enter"; a footnote its
    text in parentheses), index terms and images are removed, roles and emphasis keep their
    words, typographic quotes become curly quotes; inline code keeps its backticks."""
    text = _ADOC_ATTRIBUTE.sub(lambda m: ADOC_BUILTIN_ATTRIBUTES.get(m.group(1), m.group(0)), text)
    text = _ADOC_PASS.sub(lambda m: m.group(1), text)
    text = _adoc_macros(text)
    text = _ADOC_INDEX.sub("", text)
    text = _ADOC_INDEX_VISIBLE.sub(lambda m: m.group(1), text)
    text = _ADOC_CROSS.sub(lambda m: (m.group(2) or m.group(1)).strip(), text)
    text = _ADOC_ROLE.sub("", text)
    for pattern, replacement in _ADOC_QUOTES:
        text = pattern.sub(replacement, text)
    for pattern, replacement in _ADOC_PAIRS:
        text = pattern.sub(replacement, text)
    text = _ADOC_HARD_BREAK.sub("", text)
    text = _ADOC_ESCAPE.sub(lambda m: m.group(1), text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _adoc_macros(text: str) -> str:
    out: list[str] = []
    position = 0
    while True:
        match = _ADOC_MACRO.search(text, position)
        if match is None:
            out.append(text[position:])
            return "".join(out)
        end = _closing_bracket(text, match.end())
        if end is None:
            out.append(text[position : match.end()])
            position = match.end()
            continue
        out.append(text[position : match.start()])
        name, target = match.group(1), match.group(2).strip("+")
        content = _adoc_macros(text[match.end() : end])
        out.append(_macro_text(name, target, content))
        position = end + 1


def _closing_bracket(text: str, start: int) -> int | None:
    depth = 1
    for index in range(start, len(text)):
        if text[index] == "\\":
            continue
        if text[index] == "[":
            depth += 1
        elif text[index] == "]":
            depth -= 1
            if depth == 0:
                return index
    return None


def _macro_text(name: str, target: str, content: str) -> str:
    text = content.split(",", 1)[0] if name in ("link", "xref") and "=" in content else content
    text = text.strip().strip('"')
    if name in ("indexterm", "image"):
        return ""
    if name == "indexterm2":
        return text
    if name == "footnote":
        return f" ({text})" if text else ""
    if name == "footnoteref":
        parts = content.split(",", 1)
        return f" ({parts[1].strip()})" if len(parts) == 2 else ""
    if name.startswith("pass") or name in ("kbd", "btn"):
        return content
    if name == "menu":
        return " > ".join(part.strip() for part in [target, *content.split(">")] if part.strip())
    if name == "xref":
        return text or target.split("#")[-1].removesuffix(".adoc")
    if name in ("link", "mailto"):
        return text or target
    return text or f"{name}:{target}"
