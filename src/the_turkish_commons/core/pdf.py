"""Text of research-article PDFs: safe reading, layout cleanup, license and AI-use checks.

The rules were set in the v0.2.2 PDF pilot (``docs/pdf.md``) and apply to every journal source
alike:

- ``read_pdf`` checks the file signature and size and reads the text layer with pdfium in a
  child process with memory, CPU and time limits (``core.pdf_worker``). Active content is never
  run. No OCR: a PDF without a text layer is rejected (``no_text_layer``).
- ``article_text`` turns the pages into running text: lines that repeat on at least half of the
  pages (running headers and footers) and bare page numbers are dropped; footnotes (lines below
  the body in a smaller type than the body text) and tables (runs of short, mostly numeric lines)
  are removed with figure and table captions; line-end hyphenation flagged by pdfium is joined
  while real hyphens stay; lines are joined into paragraphs.
- ``strip_apparatus`` removes the front matter before the Turkish abstract (title block, author
  details), article metadata lines, English and French abstracts, extended abstracts and the
  references.
- ``clean_text`` applies NFC and repairs a dotted ``i`` written as ``i`` plus a combining dot.
- ``garbled_ratio`` measures broken character maps; above ``GARBLED_MAX`` a document is rejected
  (``garbled_text``).
- ``pdf_license_conflicts`` finds license statements in the PDF that differ from the article
  page's license (NonCommercial, NoDerivatives, another version, "all rights reserved"); any
  conflict rejects the document. A matching CC BY line is kept as supporting evidence only.
- ``ai_generation_statement`` finds a statement that the article was generated or translated with
  AI; such articles are rejected.
"""

from __future__ import annotations

import json
import math
import re
import statistics
import subprocess
import sys
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from the_turkish_commons.core.license_marks import LicenseName, licenses_in_text

PDF_SIGNATURE = b"%PDF-"
HYPHEN_FLAG = "\x02"
GARBLED_MAX = 0.005
"""Share of broken characters above which a document's text is rejected (``garbled_text``)."""
LETTER_SHARE_MIN = 0.5
"""Text whose non-space characters are less than half letters is a broken character map (glyphs
read as punctuation and digits) and counts as fully garbled."""
MIN_TEXT_CHARS = 200
"""Fewer extracted characters than this per page, on average, means no usable text layer."""
REPEATED_SHARE = 0.4
EDGE_LINES = 3
EDGE_MAX_CHARS = 160
"""Share of pages a line must repeat on to count as a running header or footer."""
FOOTNOTE_HEIGHT_RATIO = 0.9
"""A line is in a smaller type than the body when its character height is below this share of
the document's body height."""


class PdfRejected(Exception):
    """A PDF that cannot be used; ``reason`` is the rejection reason recorded for it."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True, slots=True)
class PdfLimits:
    max_bytes: int = 50 * 1024 * 1024
    max_pages: int = 300
    timeout_seconds: float = 120.0
    memory_mb: int = 1536


@dataclass(frozen=True, slots=True)
class PdfLine:
    text: str
    height: float
    """Median height of the line's characters, in points."""
    y: float
    """Lowest character bottom of the line, in points from the page's bottom edge."""


@dataclass(frozen=True, slots=True)
class PdfPage:
    number: int
    width: float
    height: float
    lines: tuple[PdfLine, ...]


@dataclass(slots=True)
class ArticleText:
    """Running text of a PDF and what was removed on the way, by kind (line counts)."""

    text: str
    pages: int
    removed: dict[str, int] = field(default_factory=dict)


# -- reading ----------------------------------------------------------------------------------


def check_pdf_bytes(data: bytes, limits: PdfLimits = PdfLimits()) -> None:
    """Reject anything that is not a PDF by its signature, or is larger than the limit."""
    if len(data) > limits.max_bytes:
        raise PdfRejected("too_large", f"{len(data)} bytes")
    if not data.startswith(PDF_SIGNATURE):
        raise PdfRejected("not_pdf", repr(data[:8]))


def read_pdf(data: bytes, limits: PdfLimits = PdfLimits()) -> list[PdfPage]:
    """Read the text lines of a PDF in a limited child process.

    Raises ``PdfRejected`` with ``not_pdf``, ``too_large``, ``too_many_pages``, ``timeout``,
    ``unreadable`` or ``no_text_layer``.
    """
    check_pdf_bytes(data, limits)
    command = [
        sys.executable,
        "-I",
        "-m",
        "the_turkish_commons.core.pdf_worker",
        str(limits.max_pages),
        str(limits.memory_mb),
        str(math.ceil(limits.timeout_seconds)),
    ]
    try:
        done = subprocess.run(
            command, input=data, capture_output=True, timeout=limits.timeout_seconds, check=False
        )
    except subprocess.TimeoutExpired:
        raise PdfRejected("timeout", f"over {limits.timeout_seconds} s") from None
    try:
        result = json.loads(done.stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        detail = done.stderr.decode("utf-8", "replace")[-300:]
        raise PdfRejected("unreadable", f"exit {done.returncode}: {detail}") from None
    if "error" in result:
        raise PdfRejected(str(result["error"]), str(result.get("detail", result.get("pages", ""))))
    pages = [
        PdfPage(
            int(page["number"]),
            float(page["width"]),
            float(page["height"]),
            tuple(
                PdfLine(str(line["text"]), float(line["height"]), float(line["y"]))
                for line in page["lines"]
            ),
        )
        for page in result["pages"]
    ]
    if not pages or sum(len(line.text) for page in pages for line in page.lines) < (
        MIN_TEXT_CHARS * len(pages)
    ):
        raise PdfRejected("no_text_layer")
    return pages


# -- layout -----------------------------------------------------------------------------------

_DIGITS = re.compile(r"\d+")
_DASHES = "-\u2013\u2014"
_PAGE_NUMBER = re.compile(
    rf"^\s*(?:[{_DASHES}]\s*)?(?:\d{{1,4}}|[ivxlcdm]{{1,6}})(?:\s*[{_DASHES}])?\s*$", re.I
)
_CAPTION = re.compile(
    r"^\s*(?:Tablo|Table|Şekil|Sekil|Figure|Fig\.|Görsel|Resim|Grafik|Harita|Fotoğraf)\s*"
    r"\d+[.:]?(?:\s|$)",
    re.I,
)
_SENTENCE_END = re.compile(r"[.!?:;…»”\"')]\s*$")


def _line_key(text: str) -> str:
    return _DIGITS.sub("#", re.sub(r"\s+", " ", text.replace(HYPHEN_FLAG, ""))).strip().casefold()


def _edge_lines(page: PdfPage) -> list[PdfLine]:
    """The lines a running header or footer can be: the top and bottom ``EDGE_LINES`` by
    position, short ones only."""
    ordered = sorted(page.lines, key=lambda line: line.y)
    edges = ordered[:EDGE_LINES] + ordered[-EDGE_LINES:]
    return [line for line in edges if len(line.text) <= EDGE_MAX_CHARS]


def repeated_lines(pages: Sequence[PdfPage]) -> set[str]:
    """Keys of top or bottom lines (digits folded) found on at least ``REPEATED_SHARE`` of the
    pages, and on three or more: running headers and footers (odd and even pages often differ,
    so a header is on about half of them)."""
    if len(pages) < 3:
        return set()
    counts = Counter(
        key for page in pages for key in {_line_key(line.text) for line in _edge_lines(page)}
    )
    needed = max(3, math.ceil(len(pages) * REPEATED_SHARE))
    return {key for key, count in counts.items() if count >= needed and key}


def body_height(pages: Sequence[PdfPage]) -> float:
    """The character height that most of the document's text has: its body type."""
    weights: Counter[float] = Counter()
    for page in pages:
        for line in page.lines:
            if line.height > 0:
                weights[round(line.height, 1)] += len(line.text)
    return weights.most_common(1)[0][0] if weights else 0.0


def split_footnotes(page: PdfPage, body: float) -> tuple[list[PdfLine], list[PdfLine]]:
    """``(body lines, footnote lines)``: footnotes are the lines below the page's lowest
    body-type line that are set smaller than the body."""
    if body <= 0:
        return list(page.lines), []
    small = body * FOOTNOTE_HEIGHT_RATIO
    body_lines = [line for line in page.lines if line.height >= small]
    if not body_lines:
        return list(page.lines), []
    floor = min(line.y for line in body_lines)
    notes = [line for line in page.lines if line.height < small and line.y < floor]
    kept = [line for line in page.lines if line not in notes]
    return kept, notes


def _is_table_line(text: str) -> bool:
    stripped = text.replace(HYPHEN_FLAG, "").strip()
    if not stripped:
        return False
    digits = sum(char.isdigit() for char in stripped)
    short = len(stripped) <= 40 and not _SENTENCE_END.search(stripped)
    return short and (digits > 0 or len(stripped.split()) <= 3)


def remove_tables(lines: Sequence[PdfLine]) -> tuple[list[PdfLine], int]:
    """Drop runs of three or more short lines without sentence ends of which at least half hold
    digits (table cells), and figure and table captions. Returns the kept lines and the number
    removed."""
    kept: list[PdfLine] = []
    removed = 0
    run: list[PdfLine] = []

    def flush() -> None:
        nonlocal removed
        with_digits = sum(any(char.isdigit() for char in line.text) for line in run)
        if len(run) >= 3 and with_digits * 2 >= len(run):
            removed += len(run)
        else:
            kept.extend(run)
        run.clear()

    for line in lines:
        if _CAPTION.match(line.text):
            flush()
            removed += 1
            continue
        if _is_table_line(line.text):
            run.append(line)
        else:
            flush()
            kept.append(line)
    flush()
    return kept, removed


_CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\bORC[İI]D\b|orcid\.org|"
    r"\b(?:e-?mail|e-?posta|elmek)\s*:",
    re.I,
)
_AFFILIATION = re.compile(
    r"Üniversite|University|Universit[äé]t?|Fakülte|Faculty|Enstitü|Institut|Bölümü|Department|"
    r"Anabilim|Yüksekokul|School\s+of|College|Lisansüstü|\b(?:Prof|Doç|Dr|Arş\.?\s*Gör|"
    r"Öğr\.?\s*(?:Gör|Üyesi)|Assoc|Asst|Lecturer|Research\s+Assistant|Öğrencisi|Student)\b",
    re.I,
)
AUTHOR_LINE_MAX = 200
"""Longer lines are body text even when they mention an address or an affiliation."""
_AUTHOR_CONTEXT = 3
"""Affiliation lines up to this many lines above a contact line belong to its block."""


def remove_author_lines(lines: Sequence[PdfLine]) -> tuple[list[PdfLine], int]:
    """Drop author information: short lines with an e-mail address, an ORCID or a contact label,
    and the affiliation lines (university, faculty, title) directly above them."""
    short = [len(line.text) <= AUTHOR_LINE_MAX for line in lines]
    drop = {i for i, line in enumerate(lines) if short[i] and _CONTACT.search(line.text)}
    for index in sorted(drop):
        for offset in range(1, _AUTHOR_CONTEXT + 1):
            other = index - offset
            if other < 0 or other in drop:
                continue
            if not (short[other] and _AFFILIATION.search(lines[other].text)):
                break
            drop.add(other)
    return [line for i, line in enumerate(lines) if i not in drop], len(drop)


def _is_heading(text: str) -> bool:
    stripped = text.replace(HYPHEN_FLAG, "").strip()
    return len(stripped) <= 60 and bool(
        _REFERENCES.match(stripped)
        or _EXTENDED.match(stripped)
        or _SECTION_START.fullmatch(stripped.rstrip(":"))
        or _FOREIGN_ABSTRACT.fullmatch(stripped.rstrip(":"))
        or _TURKISH_ABSTRACT.fullmatch(stripped)
    )


_LABELLED_START = re.compile(
    r"^(?:Öz|ÖZ|Özet|ÖZET|Abstract|ABSTRACT|Résumé|Anahtar\s+(?:Kelimeler|Sözcükler)|"
    r"Key\s*words|Keywords|KEYWORDS|Mots[- ]clés)\s*:"
)
"""A line that starts a labelled block ("Öz: ...", "Abstract: ...") starts a paragraph."""


def join_lines(lines: Sequence[str]) -> str:
    """Join text lines into paragraphs. A pdfium hyphenation flag joins the two parts of a
    word; a line that ends a sentence and is clearly shorter than the typical line ends a
    paragraph, and so does a section heading (abstract, introduction, references); other line
    breaks become spaces."""
    texts = [line.rstrip() for line in lines if line.strip()]
    if not texts:
        return ""
    lengths = [len(text) for text in texts if len(text) > 20]
    typical = statistics.median(lengths) if lengths else 60
    out: list[str] = []
    for index, text in enumerate(texts):
        hyphenated = text.endswith(HYPHEN_FLAG)
        # a flag inside a line joins the word to its continuation (pdfium may not break there)
        text = re.sub("\x02\\s*", "", text)
        out.append(text)
        if index == len(texts) - 1:
            break
        if hyphenated:
            continue
        following = texts[index + 1]
        breaks = _is_heading(text) or _is_heading(following) or _LABELLED_START.match(following)
        if breaks or (_SENTENCE_END.search(text) and len(text) < 0.85 * typical):
            out.append("\n\n")
        else:
            out.append(" ")
    return re.sub(r"[ \t]+", " ", "".join(out)).strip()


def article_text(pages: Sequence[PdfPage]) -> ArticleText:
    """Running text of the pages with headers, footers, page numbers, footnotes, tables and
    captions removed (see the module description)."""
    removed: Counter[str] = Counter()
    repeated = repeated_lines(pages)
    body = body_height(pages)
    paragraphs: list[str] = []
    for page in pages:
        lines: list[PdfLine] = []
        edges = _edge_lines(page)
        for line in page.lines:
            if line in edges and _line_key(line.text) in repeated:
                removed["header_footer"] += 1
            elif _PAGE_NUMBER.match(line.text.replace(HYPHEN_FLAG, "")):
                removed["page_number"] += 1
            else:
                lines.append(line)
        lines, notes = split_footnotes(
            PdfPage(page.number, page.width, page.height, tuple(lines)), body
        )
        removed["footnote"] += len(notes)
        lines, tables = remove_tables(lines)
        removed["table_or_caption"] += tables
        lines, authors = remove_author_lines(lines)
        removed["author_info"] += authors
        paragraphs.append(join_lines([line.text for line in lines]))
    text = _join_pages(paragraphs)
    return ArticleText(text, len(pages), {key: value for key, value in removed.items() if value})


def full_text(pages: Sequence[PdfPage]) -> str:
    """All text of the PDF, nothing removed (for the license and AI-use checks)."""
    return "\n".join(re.sub("\x02\\s*", "", line.text) for page in pages for line in page.lines)


def _join_pages(pages: Iterable[str]) -> str:
    out = ""
    for text in pages:
        if not text:
            continue
        if out and not _SENTENCE_END.search(out) and text[:1].islower():
            out += " " + text  # a paragraph running on across the page break
        elif out:
            out += "\n\n" + text
        else:
            out = text
    return out


# -- apparatus --------------------------------------------------------------------------------

_HEADING_WORDS = r"(?:\d+\.?\s*)?"
_REFERENCE_WORDS = (
    r"(?:Kaynakça|KAYNAKÇA|Kaynaklar|KAYNAKLAR|Yararlanılan\s+Kaynaklar|References|REFERENCES|"
    r"Bibliography|BIBLIOGRAPHY|Bibliyografya|Works\s+Cited|Kaynak\s+Listesi)"
)
_REFERENCES = re.compile(
    rf"^{_HEADING_WORDS}{_REFERENCE_WORDS}(?:\s*[{_DASHES}\u25aa\u2022|/]\s*{_REFERENCE_WORDS})?\s*:?\s*$"
)
_FOREIGN_ABSTRACT = re.compile(r"^(?:Abstract|ABSTRACT|Résumé|RÉSUMÉ|Resume|Summary)\b")
_FOREIGN_KEYWORDS = re.compile(
    r"^(?:Key\s*words|Keywords|KEYWORDS|Mots[- ]clés|Mots[- ]cles)\b", re.I
)
_EXTENDED = re.compile(
    r"^(?:Extended\s+(?:Abstract|Summary)|EXTENDED\s+ABSTRACT|Genişletilmiş\s+Özet|Geniş\s+Özet|"
    r"GENİŞLETİLMİŞ\s+ÖZET|GENİŞ\s+ÖZET)\b",
)
_TURKISH_ABSTRACT = re.compile(r"^(?:Öz|ÖZ|Özet|ÖZET)\b\s*:?")
_SECTION_START = re.compile(
    r"^(?:\d+\.?\s*)?(?:Giriş|GİRİŞ|Introduction|INTRODUCTION|Öz|ÖZ|Özet|ÖZET)\b"
)
_METADATA = re.compile(
    r"(?:\bDOI\b|doi\.org/|\bORCID\b|orcid\.org|\bISSN\b|e-?ISSN|"
    r"Geliş\s+Tarihi|Kabul\s+Tarihi|Yayın\s+Tarihi|Received\b|Accepted\b|Published\b|"
    r"Sorumlu\s+Yazar|Corresponding\s+Author|Atıf\s*(?:için)?\s*[:/]|Citation\s*[:/]|"
    r"Cite\s+this|Makale\s+Bilgi|Article\s+Info|Makale\s+Türü|Article\s+Type|"
    r"Creative\s+Commons|©|\(c\)\s*\d{4}|Telif\s+Hakkı|Copyright|"
    r"Benzerlik\s+Taraması|Similarity|Etik\s+Kurul|Ethics\s+Committee|Çıkar\s+Çatışması|"
    r"Conflict\s+of\s+Interest|Finansman|Funding|Yazar\s+Katkı|Author\s+Contribution)",
    re.I,
)
_FOREIGN_ABSTRACT_MAX = 3
"""Paragraphs after an "Abstract" heading that are removed when no keywords line ends it."""
_DECLARATION = re.compile(
    r"^(?:Etik\s+Beyan|Etik\s+Kurul|Ethics?\s+Statement|Ethical\s+(?:Statement|Approval)|"
    r"Yapay\s+Zek[aâ]\s+(?:Kullanım\s+)?Beyan|Statement\s+on\s+the\s+Use\s+of\s+Artificial|"
    r"(?:Use\s+of\s+)?(?:Generative\s+)?AI\s+(?:Use\s+)?(?:Statement|Declaration|Disclosure)|"
    r"Copyright\s*(?:&|and)\s*License|Telif\s+Hakkı\s+(?:ve|&)\s+Lisans|"
    r"Çıkar\s+Çatışması|Conflicts?\s+of\s+Interests?|Yazar\s+Katkı|Author(?:s\u2019|s'|s)?\s+Contributions?|"
    r"Finansman|Destek\s+Bilgisi|Funding|Teşekkür|Acknowledge?ments?|Veri\s+Erişilebilirliği|"
    r"Data\s+Availability|Beyan(?:lar)?\b|Declarations?\b)",
    re.I,
)
"""Declarations at the end of an article (ethics, AI use, license, conflicts, contributions,
funding, thanks): article apparatus, removed whatever their length."""
_METADATA_MAX = 400
"""Longer paragraphs are body text even if they mention one of the metadata words."""
_INFORMANTS = re.compile(
    r"^(?:\d+\.?\s*)?(?:Kaynak\s+Ki[şs]iler|KAYNAK\s+Kİ[ŞS]İLER|Kaynak\s+Ki[şs]i\s+Listesi|"
    r"Görüşülen\s+Ki[şs]iler|GÖRÜŞÜLEN\s+Kİ[ŞS]İLER|Derleme\s+Yapılan\s+Ki[şs]iler|Informants|"
    r"INFORMANTS)\b"
)
"""A list of the people interviewed in fieldwork (names, ages, places): removed like the
references when it comes in the last part of the article."""
_INFORMANTS_FROM = 0.6
"""Share of the text that must come before an informant list for it to count as one."""
_INFORMANT_FIELD = re.compile(
    r"Kaynak\s+Ki[şs]i(?:si)?\s*:\s*.{0,150}?"
    r"(?=\s*(?:Görüşme\s+Tarihi|Derleme\s+Tarihi|Derleyen|Tarih\s*:)|\n|$)"
)
"""An informant named in a catalogue entry (``Kaynak Kişi: name, age, birthplace``)."""
_REFERENCE_ENTRY = re.compile(
    r"[A-ZÇĞİÖŞÜÂÎÛ][^\s,()]{1,30}, (?:[A-ZÇĞİÖŞÜÂÎÛ]\.\s?)+"
    r"(?:,? (?:&|ve|and|cana) [^()]{1,60})?\s?\((?:\d{4}[a-z]?|t\.y\.|n\.d\.)\)[.:]"
)
_TAIL_REFERENCES_MIN = 5
_TAIL_REFERENCES_SPACING = 350
"""A reference list without a heading: from some entry ``Surname, A. (2020).`` to the end of the
text, at least this many entries and at most this many characters per entry on average. When
such a run starts in the first half of the text, the article is itself a bibliography (a
literature survey) and nothing is cut."""
_TAIL_REFERENCES_FROM = 0.5


def _drop_trailing_heading(text: str) -> str:
    """Remove the capitalised words (``KAYNAKÇA``, ``LITERATURE``) at the end of ``text``."""
    words = text.rstrip().split(" ")
    while words and len(words[-1].strip(".:")) >= 2 and words[-1].strip(".:").isupper():
        words.pop()
    return " ".join(words).rstrip()


def _cut_tail_references(text: str) -> tuple[str, bool]:
    """Cut a reference list that has no recognised heading from the end of the text, with the
    capitalised heading words just before it."""
    starts = [match.start() for match in _REFERENCE_ENTRY.finditer(text)]
    for number, start in enumerate(starts):
        count = len(starts) - number
        spacing = (len(text) - start) / count
        if count >= _TAIL_REFERENCES_MIN and spacing <= _TAIL_REFERENCES_SPACING:
            if start < len(text) * _TAIL_REFERENCES_FROM:
                return text, False  # the article itself is a bibliography: kept whole
            return _drop_trailing_heading(text[:start]), True
    return text, False


def strip_apparatus(text: str) -> tuple[str, dict[str, int]]:
    """Remove the front matter before the Turkish abstract, metadata paragraphs, declarations,
    English and French abstracts with their keywords, extended abstracts and the references.
    Returns the
    text and paragraph counts removed by kind."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    removed: Counter[str] = Counter()
    # Front matter: everything before the Turkish abstract, if it comes early.
    for index, paragraph in enumerate(paragraphs[:40]):
        if _TURKISH_ABSTRACT.match(paragraph):
            removed["front_matter"] += index
            paragraphs = paragraphs[index:]
            break
    kept: list[str] = []
    skipping: str | None = None
    skipped = 0
    total = sum(len(paragraph) for paragraph in paragraphs)
    seen = 0
    for paragraph in paragraphs:
        seen += len(paragraph)
        if _INFORMANTS.match(paragraph) and seen - len(paragraph) >= total * _INFORMANTS_FROM:
            skipping = "informants"
            removed["informants"] += 1
            continue
        if _REFERENCES.match(paragraph) or _REFERENCES.match(paragraph.split("\n")[0]):
            skipping = "references"
            removed["references"] += 1
            continue
        if _EXTENDED.match(paragraph):
            skipping = "extended_abstract"
            removed["extended_abstract"] += 1
            continue
        if _FOREIGN_ABSTRACT.match(paragraph):
            skipping = "foreign_abstract"
            skipped = 0
            removed["foreign_abstract"] += 1
            if _FOREIGN_KEYWORDS.search(paragraph.split("\n")[-1]) or re.search(
                r"\b(?:Key\s*words|Keywords|Mots[- ]clés)\s*:", paragraph, re.I
            ):
                skipping = None
            continue
        if skipping == "foreign_abstract":
            if _SECTION_START.match(paragraph) or skipped >= _FOREIGN_ABSTRACT_MAX:
                skipping = None  # no keywords line: the abstract ended at the last paragraph
            else:
                skipped += 1
                removed["foreign_abstract"] += 1
                if _FOREIGN_KEYWORDS.match(paragraph) or re.search(
                    r"\b(?:Key\s*words|Keywords|Mots[- ]clés)\s*:", paragraph, re.I
                ):
                    skipping = None
                continue
        if skipping in ("references", "extended_abstract", "informants"):
            if skipping == "extended_abstract" and _SECTION_START.match(paragraph):
                skipping = None
            elif skipping in ("references", "informants") and _EXTENDED.match(paragraph):
                skipping = "extended_abstract"
                removed["extended_abstract"] += 1
                continue
            else:
                removed[skipping] += 1
                continue
        if _DECLARATION.match(paragraph):
            removed["declaration"] += 1
            continue
        if len(paragraph) <= _METADATA_MAX and _METADATA.search(paragraph):
            removed["metadata"] += 1
            continue
        fields = len(_INFORMANT_FIELD.findall(paragraph))
        if fields:
            removed["informant_field"] += fields
            paragraph = _INFORMANT_FIELD.sub("", paragraph)
        kept.append(paragraph)
    text, cut = _cut_tail_references("\n\n".join(kept))
    if cut:
        removed["references"] += 1
    return text, {key: value for key, value in removed.items() if value}


# -- characters -------------------------------------------------------------------------------

_DOTTED_I = re.compile("i\u0307")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CID = re.compile(r"\(cid:\d+\)")
_LETTER_DIGIT_LETTER = re.compile(r"(?<!\w)[^\W\d_]{2,}\d[^\W\d_]{2,}(?!\w)")
_LATIN5_CONFUSED = re.compile("[ýþðÝÞÐ]")
_PRIVATE_USE = re.compile("[\ue000-\uf8ff]")


def garbled_ratio(text: str) -> float:
    """Share of broken characters: ``(cid:N)`` codes, control characters, private-use and
    replacement characters, Latin-5 confusion letters and letters spelled with a digit
    (``Der1isi``), per letter of the text; 1.0 when less than half of the visible characters
    are letters."""
    letters = sum(char.isalpha() for char in text)
    visible = sum(not char.isspace() for char in text)
    if not letters or letters < visible * LETTER_SHARE_MIN:
        return 1.0
    bad = (
        len(_CID.findall(text)) * 3
        + len(_CONTROL.findall(text.replace(HYPHEN_FLAG, "")))
        + len(_PRIVATE_USE.findall(text))
        + text.count("\ufffd")
        + len(_LATIN5_CONFUSED.findall(text))
        + sum(len(word) for word in _LETTER_DIGIT_LETTER.findall(text))
    )
    return bad / letters


def clean_text(text: str) -> str:
    """NFC, ``i`` + combining dot above as ``i``, no control characters."""
    text = _DOTTED_I.sub("i", unicodedata.normalize("NFC", text))
    return _CONTROL.sub("", text.replace(HYPHEN_FLAG, ""))


# -- license and AI statements ----------------------------------------------------------------

_ALL_RIGHTS = re.compile(
    r"(?:tüm|bütün|her)\s+hak(?:k)?ları\s+(?:saklıdır|mahfuzdur)|all\s+rights\s+reserved", re.I
)


def pdf_license_conflicts(text: str, page_license: LicenseName) -> tuple[list[str], list[str]]:
    """``(conflicts, supporting)``: license statements in the PDF text that differ from the
    article page's license, and those that match it. A bare "© year" is neither."""
    conflicts: list[str] = []
    supporting: list[str] = []
    for found in licenses_in_text(text):
        same_family = found.family == page_license.family
        same_version = (
            found.version is None
            or page_license.version is None
            or (found.version == page_license.version)
        )
        (supporting if same_family and same_version else conflicts).append(found.label)
    if _ALL_RIGHTS.search(text):
        conflicts.append("all_rights_reserved")
    return sorted(set(conflicts)), sorted(set(supporting))


_AI_TOOL = (
    r"(?:yapay\s+zek[aâ]|üretken\s+yapay\s+zek[aâ]|artificial\s+intelligence|\bAI\b|"
    r"ChatGPT|GPT-?\d|Gemini|Claude|Copilot|DeepL|Bard|LLM|büyük\s+dil\s+model|"
    r"large\s+language\s+model|language\s+model)"
)
_TR_SELF = r"(?:\bbu|işbu)\s+(?:makale|çalışma|araştırma|metin|yazı|eser|çeviri)\w*"
_TR_DONE = (
    r"(?:yazılmış|çevrilmiş|tercüme\s+edilmiş|üretilmiş|oluşturulmuş|hazırlanmış|kaleme\s+alınmış)"
    r"(?:tır|tir|tur|tür|dır|dir|dur|dür)\b"
)
_AI_MADE_TR = re.compile(
    rf"{_TR_SELF}[^.]{{0,160}}?{_AI_TOOL}[^.]{{0,80}}?"
    r"(?:ile|kullanılarak|yardımıyla|aracılığıyla|tarafından)[^.]{0,60}?" + _TR_DONE,
    re.I,
)
"""The article says of itself, with a finite verb, that its text was written, translated or
produced with an AI tool ("Bu makale ChatGPT kullanılarak çevrilmiştir"). A participle
("yapay zekâ ile oluşturulan metinler") is about other texts and does not count."""
_AI_MADE_EN = re.compile(
    rf"\b(?:this|the)\s+(?:article|paper|manuscript|text|translation|study)\b[^.]{{0,60}}?"
    r"\b(?:was|were|has\s+been|have\s+been|is)\s+(?:\w+\s+){0,2}?"
    rf"(?:generated|written|translated|produced|drafted)\s+(?:by|with|using|through)\s+"
    rf"[^.]{{0,40}}?{_AI_TOOL}"
    rf"|\b(?:we|the\s+authors?)\s+(?:used|employed|utili[sz]ed)\s+[^.]{{0,40}}?{_AI_TOOL}"
    r"[^.]{0,40}?\bto\s+(?:write|translate|generate|draft|produce)\b",
    re.I,
)
_ABOUT_IMAGES = re.compile(r"görsel|resim|fotoğraf|şekil|image|figure|illustration|picture", re.I)
_NEGATION = re.compile(
    r"kullanılmamış|kullanılmadı|kullanılmamaktadır|yararlanılmamış|başvurulmamış|"
    r"bulunmamaktadır|yoktur|\bnot\b|\bno\b|\bnever\b|\bwithout\b|\bnone\b",
    re.I,
)


def ai_generation_statement(text: str) -> str | None:
    """The sentence in which the article states that its own text was generated, written or
    translated with AI, or None. The statement must be about the article itself (a study about
    AI-generated texts, or AI-made images in an article, does not count), and statements that AI
    was not used do not count."""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        made = _AI_MADE_TR.search(sentence) or _AI_MADE_EN.search(sentence)
        if made and not _NEGATION.search(sentence) and not _ABOUT_IMAGES.search(made.group()):
            return sentence.strip()[:300]
    return None
