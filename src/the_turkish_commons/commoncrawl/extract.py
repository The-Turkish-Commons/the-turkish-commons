"""Main text of a web page with trafilatura (phase 3 plan §7.3, F3-7).

The pilot chose trafilatura with the settings of datatrove's Trafilatura step:
``favor_precision=True``, no comments (their authors' text may fall outside the site's license),
``deduplicate=True``, no images.

trafilatura's plain text separates paragraphs, list items and table rows all with one line
break, which loses the paragraph structure. ``extract_text`` builds the same text from
trafilatura's element tree instead: each top-level block (paragraph, heading, list, table,
quote, code) is converted with trafilatura's own converter and the blocks are joined with a
blank line; inside a block, list items and table rows keep their single line breaks. The words
are the ones trafilatura's plain text has (checked on the pilot's 40 review pages; plan §7.3).
"""

from __future__ import annotations

import trafilatura
from trafilatura.xml import xmltotxt


def extract_text(html: str) -> str:
    """The page's main text, blocks separated by a blank line; empty if nothing was found."""
    result = trafilatura.bare_extraction(
        html, favor_precision=True, include_comments=False, deduplicate=True, include_images=False
    )
    body = getattr(result, "body", None)
    if body is None:
        return ""
    blocks = (xmltotxt(element, False).strip() for element in body)
    return "\n\n".join(block for block in blocks if block)


def plain_text(html: str) -> str:
    """trafilatura's own plain text with the same settings (for comparison)."""
    return (
        trafilatura.extract(
            html,
            favor_precision=True,
            include_comments=False,
            deduplicate=True,
            include_images=False,
        )
        or ""
    )
