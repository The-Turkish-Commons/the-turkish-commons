"""Inline markup of documentation translations, turned into plain text (``docs/oss-docs.md``).

Translations in ``.po`` files keep the markup of the original: reStructuredText for Godot
(``:ref:`Node <class_Node>```, ``\\`text <url>\\`_``, ``**bold**``), Markdown for mdBook
projects such as Comprehensive Rust (``[text](url)``, ``**bold**``). Links keep their text,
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
