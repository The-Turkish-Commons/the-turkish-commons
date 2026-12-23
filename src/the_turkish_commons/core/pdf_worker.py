"""Child process that reads one PDF with pdfium (``python -m the_turkish_commons.core.pdf_worker``).

PDFs are untrusted input, so ``core.pdf.read_pdf`` runs this module in its own process with an
address-space and CPU limit and a wall-clock timeout. It reads the PDF bytes from standard input
and writes one JSON object to standard output: the pages with their text lines, each line with
its text, the median height of its characters and its lowest baseline. pdfium's line-end
hyphenation flag (U+0002) is kept in the text for ``core.pdf`` to join.

No form environment is initialised, so JavaScript and other active content in the PDF are never
run; only the text layer is read.
"""

from __future__ import annotations

import json
import statistics
import sys
from typing import Any

HYPHEN_FLAG = "\x02"


def _limit(memory_mb: int, cpu_seconds: int) -> None:
    try:
        import resource
    except ImportError:  # not POSIX: the parent's timeout still applies
        return
    limit = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))


def _page_lines(page: Any) -> list[dict[str, Any]]:
    import pypdfium2.raw as pdfium_c

    textpage = page.get_textpage()
    try:
        lines: list[dict[str, Any]] = []
        chars: list[str] = []
        heights: list[float] = []
        bottoms: list[float] = []

        def close() -> None:
            text = "".join(chars)
            if text.strip():
                lines.append(
                    {
                        "text": text,
                        "height": round(statistics.median(heights), 2) if heights else 0.0,
                        "y": round(min(bottoms), 2) if bottoms else 0.0,
                    }
                )
            chars.clear()
            heights.clear()
            bottoms.clear()

        for index in range(textpage.count_chars()):
            code = pdfium_c.FPDFText_GetUnicode(textpage.raw, index)
            # lone surrogates and out-of-range codes cannot be encoded: they count as broken
            char = chr(code) if 0 < code < 0x110000 and not 0xD800 <= code <= 0xDFFF else "\ufffd"
            if char == "\n":
                close()
                continue
            if char == "\r":
                continue
            chars.append(char)
            if (
                char.strip()
                and char != HYPHEN_FLAG
                and not pdfium_c.FPDFText_IsGenerated(textpage.raw, index)
            ):
                _, bottom, _, top = textpage.get_charbox(index, loose=True)
                heights.append(top - bottom)
                bottoms.append(bottom)
        close()
        return lines
    finally:
        textpage.close()


def read(data: bytes, max_pages: int) -> dict[str, Any]:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    try:
        count = len(document)
        if count > max_pages:
            return {"error": "too_many_pages", "pages": count}
        pages = []
        for number in range(count):
            page = document[number]
            try:
                width, height = page.get_size()
                pages.append(
                    {
                        "number": number + 1,
                        "width": round(width, 2),
                        "height": round(height, 2),
                        "lines": _page_lines(page),
                    }
                )
            finally:
                page.close()
        return {"pages": pages}
    finally:
        document.close()


def main() -> int:
    max_pages, memory_mb, cpu_seconds = (int(value) for value in sys.argv[1:4])
    _limit(memory_mb, cpu_seconds)
    data = sys.stdin.buffer.read()
    try:
        result = read(data, max_pages)
    except Exception as error:
        result = {"error": "unreadable", "detail": f"{type(error).__name__}: {error}"[:300]}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
