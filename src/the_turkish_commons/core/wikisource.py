"""Turkish Wikisource (Vikikaynak) rules: which works are kept and how their text is read
(``docs/wikisource.md``).

Only works on the reviewed list are kept (``WORKS`` and ``ALL_WORKS_OF``): Turkish original
works whose author died long enough ago for the work to be in the public domain, and that
were first published in the Latin script (1928 or later), so that the text is not a
transcription from the Ottoman script. The list was reviewed work by work on the
2026-12-13 dump; anything not on it is left out. A listed work whose text was transcribed from
an edition printed after the author's death that is not its first edition is held
(``later_edition``): such an edition can carry an editor's changes, which are not in the
public domain.

A work's page is named ``<work>`` and its chapters ``<work>/<chapter>``. Large works keep
their text on the pages of a scanned book (the ``Sayfa`` namespace) and show them with a
``<pages index=... from=... to=.../>`` tag, or with the same tag written as a parser
function, ``{{#tag:pages||index=...|from=...|to=...}}``; ``expand_pages`` puts those pages'
wikitext in place of the tag so that the A+ extraction
(``the_turkish_commons.core.wiki_extract``) has the structure of the text that the page shows.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import NamedTuple

import mwparserfromhell
from mwparserfromhell.nodes import Tag, Text

from the_turkish_commons.core.wikitext import WikitextOptions, template_key

PAGE_NAMESPACE = 250
"""``Sayfa``: one page of a scanned book, ``<index file>/<page number>``."""

FIRST_LATIN_YEAR = 1928
"""The Turkish Latin alphabet was adopted in November 1928: a work first published before
1928 was published in the Ottoman script, and its text here is a transcription."""

COPYRIGHT_YEARS = 70
"""FSEK article 27: protection lasts 70 years after the end of the year of the author's death."""


@dataclass(frozen=True, slots=True)
class Edition:
    """The printed edition a work's text was transcribed from, as the index page of its scan
    (``Dizin``) names it."""

    year: int
    publisher: str


@dataclass(frozen=True, slots=True)
class Work:
    """A work on the reviewed list, with the evidence that it may be kept."""

    title: str
    """The work's page title; its chapters are ``<title>/<chapter>``."""
    author: str
    born: int
    died: int
    first_published: int
    """The year the work was first published, in the Latin script."""
    evidence: str
    """Where the dates come from."""
    edition: Edition | None = None
    """The edition the text was transcribed from. None where the text is not from a scan or
    the scan's index page names no year."""


WORKS: tuple[Work, ...] = (
    Work(
        "Kürk Mantolu Madonna",
        "Sabahattin Ali",
        1907,
        1948,
        1943,
        "Remzi Kitabevi edition of 1943 (the page's yıl and yayıncı); serialized in Hakikat "
        "in 1940-41",
        Edition(1943, "Remzi Kitabevi"),
    ),
    Work(
        "İstiklâl Harbimizin Esasları",
        "Kâzım Karabekir",
        1882,
        1948,
        1951,
        "The 1933 printing was confiscated at the press; the book was published in 1951",
        Edition(1951, "Sinan Yayınları"),
    ),
    Work(
        "İstanbul'da Semai Kahveleri ve Meydan Şairleri",
        "Osman Cemal Kaygılı",
        1890,
        1945,
        1937,
        "Published in 1937 (Türk Ansiklopedisi, biographies of the author)",
        Edition(2007, "Merkez Kitapçılık"),
    ),
    Work(
        "Aksak Timur'un Devlet Politikası",
        "Mahmut Esat Bozkurt",
        1892,
        1943,
        1943,
        "First edition: Yeni Sabah Neşriyatı, 1943",
    ),
    Work(
        "Mahmut Esat Bozkurt'un Sosyalizmin ve Sosyal Mücadelelerin Tarihi kitabına yazdığı ön söz",
        "Mahmut Esat Bozkurt",
        1892,
        1943,
        1941,
        "The page's yıl: 1941",
    ),
    Work(
        "Kamâlizm",
        "Şeref Aykut",
        1874,
        1939,
        1936,
        "Title page of the scan: İstanbul, Muallim Ahmet Halit Kitap Evi, 1936",
        Edition(1936, "Muallim Ahmet Halit Kitap Evi"),
    ),
    Work(
        "İkinciteşrin ve Mahmut Esat Bozkurt",
        "Cemil Bilsel",
        1879,
        1949,
        1944,
        "The page's yıl: 1944",
        Edition(1944, "Ankara Üniversitesi Hukuk Fakültesi Dergisi"),
    ),
    Work(
        "Birdenbire Sönen Kandilin Hikâyesi",
        "Sabahattin Ali",
        1907,
        1948,
        1931,
        "Printed in Atsız Mecmua, no. 1 (1931), the issue the scan's page headers name; "
        "collected in Değirmen (1935)",
        Edition(1931, "Atsız Mecmua"),
    ),
    Work(
        "Geometri",
        "Mustafa Kemal Atatürk",
        1881,
        1938,
        1937,
        "Kültür Bakanlığı publication, 1936-37 (partial text)",
    ),
)
"""Works listed by title (rows 1-7, 10 and 11 of the review of 2026-12-15). The editions are
the year and publisher of each scan's index page in the 2026-12-13 dump; where the index page
names none (Kamâlizm, Birdenbire Sönen Kandilin Hikâyesi), they are read from the scan itself:
its title page or page headers. İstanbul'da Semai Kahveleri ve Meydan Şairleri is held: its scan
is the Merkez Kitapçılık edition of 2007."""


ALL_WORKS_OF: tuple[Work, ...] = (
    Work(
        "",
        "Orhan Veli Kanık",
        1914,
        1950,
        1936,
        "His first poems were published in 1936; his books in 1941-1949",
    ),
    Work("", "Rüştü Onur", 1920, 1944, 1928, "Born in 1920: nothing of his predates 1928"),
)
"""Authors whose every work on Wikisource is kept, except translations (rows 8 and 9 of the
review): poets whose whole published work is from after 1928. ``title`` is empty. Their pages
that show a scan are held (``scan_not_reviewed``): the entry vouches for the author, not for
the edition a scan shows or for when its work was first published."""


HEADER_TEMPLATES = frozenset({"Eser başlığı", "Eser"})
"""The box at the top of a work's page, with its title, author and notes. Both templates are
in use: ``{{eser|başlık=...|yazar=...}}`` heads 990 pages of the 2026-12-13 dump, Orhan Veli
Kanık's poems among them."""

AUTHOR_PARAMETERS = ("eser sahibi", "esersahibi", "yazar")
TRANSLATOR_PARAMETERS = ("çevirmen", "çeviren", "tercüme", "mütercim", "bağsızçevirmen")

WIKISOURCE_OPTIONS = WikitextOptions(
    layout=MappingProxyType(
        {
            **{
                name: "1"
                for name in (
                    "Orta",
                    "Center",
                    "Block center",
                    "Sola hizala",
                    "Sağa hizala",
                    "Right",
                    "Sağda yüzen metin",
                    "Smaller",
                    "X-smaller",
                    "Larger",
                    "Larger block",
                    "X-larger",
                    "Xx-larger",
                    "Xx-larger block",
                    "Xxx-larger",
                    "Xxxx-larger",
                    "Büyük",
                    "Küçük",
                    "Kısa-büyük harfler",
                    "Paragraf başı büyük harf",
                    "El Yazısı",
                    "Serif",
                )
            },
            "Metin girintisi": "2",
        }
    ),
    cut=frozenset(HEADER_TEMPLATES | {"Eser son"}),
    columns=frozenset({"Rh", "RunningHeader", "Rh/5"}),
    spacers=frozenset({"Gap", "Bb"}),
)
"""Layout templates show their text: the first parameter, or for ``{{metin girintisi|1em|...}}``
the second (the first is the indent). Templates that set out a line in columns (``{{rh}}``:
telegram headers, rows of signatures) show all their columns. Horizontal spacers
(``{{gap|3em}}``, ``{{bb|8em}}``) leave nothing, as in the search text. The header and footer
boxes are cut."""


class Header(NamedTuple):
    author: str | None
    translator: str | None


class Exclusion(NamedTuple):
    reason: str
    detail: str | None


def public_domain_until(year: int) -> int:
    """The last year of death (``term_start``: of publication, for a work published after the
    author's death) whose works are in the public domain in ``year``."""
    return year - COPYRIGHT_YEARS - 1


def term_start(work: Work) -> int:
    """The year from which the work's term is counted, read cautiously: the later of the
    author's death and the first publication. FSEK article 27/2 counts the term of a work
    published after the author's death from the death; article 26 starts no term before the
    work is published."""
    return max(work.died, work.first_published)


def later_edition(work: Work) -> Edition | None:
    """The edition the work was transcribed from, if it was printed after the author's death
    and is not the first edition. A first edition, or one printed in the author's lifetime,
    is the author's text; a later edition can carry an editor's changes (notes, modernized
    spelling or wording), which are not in the public domain."""
    if work.edition is not None and work.edition.year > term_start(work):
        return work.edition
    return None


def work_root(title: str) -> str:
    """The work of a page: its title up to the first ``/``."""
    return title.split("/", 1)[0].strip()


def _plain(value: object) -> str | None:
    """A template parameter as plain text; a link gives its target without the namespace."""
    code = mwparserfromhell.parse(str(value))
    links = code.filter_wikilinks(recursive=False)
    if len(links) == 1 and not str(code).replace(str(links[0]), "").strip():
        target = str(links[0].title).strip()
        text = target.split(":", 1)[1] if ":" in target else target
    else:
        text = str(code.strip_code())
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def header(source_text: str) -> Header:
    """The author and translator named in a page's header box, if it has one."""
    for template in mwparserfromhell.parse(source_text).filter_templates(recursive=False):
        if template_key(template.name) not in HEADER_TEMPLATES:
            continue
        values: dict[str, str | None] = {}
        for parameter in template.params:
            values[str(parameter.name).strip().lower()] = _plain(parameter.value)
        author = next((values[name] for name in AUTHOR_PARAMETERS if values.get(name)), None)
        translator = next(
            (values[name] for name in TRANSLATOR_PARAMETERS if values.get(name)), None
        )
        return Header(author, translator)
    return Header(None, None)


def selected_work(title: str, author: str | None) -> Work | None:
    """The reviewed entry that keeps a page, given its work's header author, if any."""
    root = work_root(title)
    for work in WORKS:
        if root == work.title:
            return work
    for work in ALL_WORKS_OF:
        if author == work.author:
            return work
    return None


def exclusion(
    work: Work | None,
    header_of_work: Header,
    snapshot_year: int,
    scans: Collection[str] = (),
) -> Exclusion | None:
    """Why a page is left out, if it is. ``scans`` are the index files the page shows.

    ``not_selected``: its work is not on the reviewed list. ``translation``: its work's header
    names a translator. ``not_public_domain``: the term has not ended in the year of the dump,
    counted from ``term_start`` (a safeguard; every author on the list died in 1955 or
    earlier). ``later_edition``: the work is held because its text was transcribed from a
    later edition (``later_edition``), until that edition is checked against the author's text.
    ``scan_not_reviewed``: a page of an author listed with all their works shows a scan. The
    scan can be a later edition, or print a work first published after the author's death (the
    magazine scan behind Orhan Veli Kanık's "Bayrak" prints the poem from his handwriting as
    never published before). Such a work needs its own entry in ``WORKS``.
    """
    if work is None:
        return Exclusion("not_selected", None)
    if header_of_work.translator is not None:
        return Exclusion("translation", header_of_work.translator)
    if term_start(work) > public_domain_until(snapshot_year):
        return Exclusion("not_public_domain", work.author)
    edition = later_edition(work)
    if edition is not None:
        return Exclusion("later_edition", f"{edition.publisher}, {edition.year}")
    if scans and not work.title:
        return Exclusion("scan_not_reviewed", ", ".join(sorted(scans)))
    return None


# --- scanned pages ----------------------------------------------------------------------

_NOINCLUDE = re.compile(r"<noinclude\s*>.*?</noinclude\s*>", re.DOTALL | re.IGNORECASE)
_RANGE = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+)\s*)?$")


class TransclusionError(ValueError):
    """A ``<pages>`` tag that cannot be expanded; ``reason`` names the problem."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def page_body(source_text: str) -> str:
    """A scanned page's text without its header and footer (``<noinclude>`` parts)."""
    return _NOINCLUDE.sub("", source_text).strip("\n")


def index_name(value: str) -> str:
    """An index file name as used in page titles: spaces, first letter in upper case."""
    name = re.sub(r"\s+", " ", value.replace("_", " ")).strip()
    return name[:1].upper() + name[1:]


def _numbers(value: str) -> list[int]:
    numbers: list[int] = []
    for part in value.split(","):
        if not part.strip():
            continue
        match = _RANGE.match(part)
        if match is None:
            raise TransclusionError("bad_page_list", value)
        first = int(match.group(1))
        last = int(match.group(2) or first)
        numbers.extend(range(first, last + 1))
    return numbers


def _attribute(tag: Tag, name: str) -> str | None:
    return str(tag.get(name).value).strip() if tag.has(name) else None


def page_titles(tag: Tag, available: Callable[[str], list[int]]) -> list[str]:
    """The titles of the pages a ``<pages>`` tag shows, in order.

    As in ProofreadPage, ``include`` adds pages to the ``from``/``to`` range, or alone
    names the pages shown. ``available(index)`` lists the page numbers of an index found
    in the dump; it is used when the tag gives no ``from``/``to`` or ``include``.
    """
    index = _attribute(tag, "index")
    if not index:
        raise TransclusionError("no_index", str(tag)[:80])
    index = index_name(index)
    start, end = _attribute(tag, "from"), _attribute(tag, "to")
    include, exclude = _attribute(tag, "include"), _attribute(tag, "exclude")
    numbers = available(index) if not (start or end or include) else []
    if start or end:
        available_numbers = available(index)
        if (start and not start.isdigit()) or (end and not end.isdigit()):
            raise TransclusionError("bad_page_list", f"from={start} to={end}")
        low = int(start) if start else min(available_numbers, default=None)
        high = int(end) if end else max(available_numbers, default=None)
        if low is None or high is None:
            raise TransclusionError("missing_page", f"{index}/{start or end}")
        # Scanned pages are numbered from 1, so ``from=0`` (as on Kürk Mantolu Madonna)
        # names no page of its own: the range starts at page 1.
        numbers = list(range(max(low, 1), high + 1))
    if include:
        numbers = sorted(set(numbers) | set(_numbers(include)))
    if exclude:
        removed = set(_numbers(exclude))
        numbers = [number for number in numbers if number not in removed]
    if not numbers:
        raise TransclusionError("missing_page", index)
    return [f"{index}/{number}" for number in numbers]


def _section(text: str, name: str, *, begin: bool, end: bool, title: str) -> str:
    quoted = re.escape(name)
    start_tag = re.compile(rf"<section\s+begin\s*=\s*[\"']?{quoted}[\"']?\s*/?>", re.IGNORECASE)
    end_tag = re.compile(rf"<section\s+end\s*=\s*[\"']?{quoted}[\"']?\s*/?>", re.IGNORECASE)
    if begin:
        match = start_tag.search(text)
        if match is None:
            raise TransclusionError("section_not_found", f"{title}#{name}")
        text = text[match.end() :]
    if end:
        match = end_tag.search(text)
        if match is None:
            raise TransclusionError("section_not_found", f"{title}#{name}")
        text = text[: match.start()]
    return text


_SECTION_TAG = re.compile(r"<section\s+(?:begin|end)\s*=[^>]*>", re.IGNORECASE)


FRONT_MATTER_WORDS = 40
"""A scanned page with at most this many words, none of its lines a sentence of
``SENTENCE_WORDS`` words or more and none a shorter sentence (four words or more that end
with a full stop), is front matter when it comes before the text."""
SENTENCE_WORDS = 10
_SENTENCE_END_WORDS = 4


_CATEGORY_LINK = re.compile(r"\[\[\s*(?:Kategori|Category)\s*:[^\]]*\]\]", re.IGNORECASE)


def is_contents_page(source_text: str, title: str) -> bool:
    """A work's page that only lists links to its chapters (``* [[<title>/<chapter>|...]]``),
    beside its header box: a table of contents, which has no text of its own."""
    code = mwparserfromhell.parse(source_text)
    for template in code.filter_templates(recursive=False):
        code.remove(template)
    lines = [line.strip() for line in _CATEGORY_LINK.sub("", str(code)).split("\n")]
    lines = [line for line in lines if line]
    chapter = re.compile(rf"\[\[\s*(?:{re.escape(title)})?/", re.IGNORECASE)
    return bool(lines) and all(
        line[0] in "*#:" and chapter.search(line) is not None for line in lines
    )


def is_front_matter(body: str) -> bool:
    """A cover, title or imprint page: a few short lines (a title, the author, the
    publisher and the year), or nothing."""
    lines = mwparserfromhell.parse(re.sub(r"<br\s*/?>", "\n", body)).strip_code().split("\n")
    words = [len(line.split()) for line in lines]
    sentences = [
        line
        for line, count in zip(lines, words, strict=True)
        if count >= SENTENCE_WORDS
        or (count >= _SENTENCE_END_WORDS and line.rstrip().endswith((".", "!", "?", "…")))
    ]
    return sum(words) <= FRONT_MATTER_WORDS and not sentences


def transcluded_text(
    tag: Tag,
    pages: Mapping[str, str],
    available: Callable[[str], list[int]],
    *,
    skip_front_matter: bool = False,
) -> str:
    """The wikitext a ``<pages>`` tag shows: its pages' bodies, joined by blank lines
    (or a space where a sentence goes on to the next page, ``_page_joiner``).

    ``fromsection`` cuts the first page before the section's ``<section begin>``,
    ``tosection`` the last page after its ``<section end>``, ``onlysection`` every page to
    the section. A missing page or section raises ``TransclusionError``. With
    ``skip_front_matter``, the cover, title and imprint pages before the first page of
    text are left out (``is_front_matter``).
    """
    titles = page_titles(tag, available)
    from_section = _attribute(tag, "fromsection")
    to_section = _attribute(tag, "tosection")
    only_section = _attribute(tag, "onlysection")
    bodies: list[str] = []
    for position, title in enumerate(titles):
        if title not in pages:
            raise TransclusionError("missing_page", title)
        body = page_body(pages[title])
        if only_section:
            body = _section(body, only_section, begin=True, end=True, title=title)
        if from_section and position == 0:
            body = _section(body, from_section, begin=True, end=False, title=title)
        if to_section and position == len(titles) - 1:
            body = _section(body, to_section, begin=False, end=True, title=title)
        body = _SECTION_TAG.sub("", body).strip("\n")
        if skip_front_matter and not any(part.strip() for part in bodies) and is_front_matter(body):
            continue
        bodies.append(body)
    text = ""
    for body in bodies:
        if not body.strip():
            continue
        text = f"{text}{_page_joiner(text, body)}{body}" if text else body
    return text


_JOINED_LINE_WORDS = 4
# A word hyphenated over two pages: {{ysb|kahra|kahraman}} ends a page and
# {{yss|man|kahraman}} (or the plain rest of the word) starts the next.
_HYPHEN_END = re.compile(r"\{\{\s*(?:ysb|hws)\s*\|[^{}]*\}\}\s*$", re.IGNORECASE)
_HYPHEN_START = re.compile(r"\s*\{\{\s*(?:yss|hwe)\s*\|", re.IGNORECASE)


def _page_joiner(previous: str, body: str) -> str:
    """A page that stops mid-sentence (a lowercase letter or a comma) and a next page
    that goes on in lowercase are one paragraph, as ProofreadPage shows them; other
    pages are separated by a blank line. A short last line (a heading) is never joined.
    A paragraph inside a template that the page closes (``}}``) is not joined: its text
    no longer lines up with the search text."""
    start = body.lstrip()[:1]
    if _HYPHEN_END.search(previous) and (
        _HYPHEN_START.match(body) or (start.isalpha() and start.islower())
    ):
        return " "  # a word split over the two pages
    last_line = previous.rstrip().rsplit("\n", 1)[-1]
    end = last_line[-1:]
    if (
        ((end.isalpha() and end.islower()) or end == ",")
        and len(last_line.split()) >= _JOINED_LINE_WORDS
        and start.isalpha()
        and start.islower()
    ):
        return " "
    return "\n\n"


# A line that starts with the indent of a new paragraph (``{{girinti|2}}``) after a line
# of text, with no blank line between them: scanned books put each paragraph and each
# line of dialogue on such a line.
_INDENTED_LINE = re.compile(r"(?<=[^\s{}|<>=])[ \t]*\n(?=\{\{\s*[Gg]irinti\s*[|}])")


def indented_paragraphs(text: str) -> str:
    """Lines that start with a paragraph indent (``{{girinti}}``) as paragraphs of
    their own: MediaWiki runs single lines together, which loses a book's paragraph
    breaks."""
    if "irinti" not in text:
        return text
    return _INDENTED_LINE.sub("\n\n", text)


def _shows_pages(source_text: str) -> bool:
    lowered = source_text.lower()
    return "<pages" in lowered or "#tag:pages" in lowered


def _attribute_text(value: str) -> str:
    """A parser function argument as a tag attribute value: trimmed, outer quotes dropped."""
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value.replace('"', "&quot;")


def tag_pages_as_tags(source_text: str) -> str:
    """``source_text`` with each ``{{#tag:pages||index=...|...}}`` parser function written as
    the ``<pages index="..." ... />`` tag it stands for (MediaWiki's ``{{#tag:}}``)."""
    if "#tag:pages" not in source_text.lower():
        return source_text
    code = mwparserfromhell.parse(source_text)
    for template in code.filter_templates(recursive=False):
        if re.sub(r"\s+", "", str(template.name)).lower() != "#tag:pages":
            continue
        attributes = [
            f'{str(param.name).strip()}="{_attribute_text(str(param.value))}"'
            for param in template.params
            if param.showkey and str(param.name).strip()
        ]
        code.replace(template, Text("<pages " + " ".join(attributes) + " />"))
    return str(code)


def pages_tags(source_text: str) -> list[Tag]:
    return [
        node
        for node in mwparserfromhell.parse(tag_pages_as_tags(source_text)).filter_tags()
        if str(node.tag).strip().lower() == "pages"
    ]


def referenced_indexes(source_text: str) -> set[str]:
    """The index files whose pages a page shows (empty for most pages)."""
    if not _shows_pages(source_text):
        return set()
    return {
        index_name(str(tag.get("index").value))
        for tag in pages_tags(source_text)
        if tag.has("index") and str(tag.get("index").value).strip()
    }


def expand_pages(
    source_text: str,
    pages: Mapping[str, str],
    available: Callable[[str], list[int]],
    *,
    skip_front_matter: bool = False,
) -> str:
    """The page's wikitext with each ``<pages>`` tag (or ``{{#tag:pages}}`` parser function)
    replaced by the text it shows.

    With ``skip_front_matter`` (a work's main page, which shows the book from its cover),
    the first tag leaves out the cover, title and imprint pages."""
    if not _shows_pages(source_text):
        return source_text
    code = mwparserfromhell.parse(tag_pages_as_tags(source_text))
    tags = [node for node in code.filter_tags() if str(node.tag).strip().lower() == "pages"]
    for position, tag in enumerate(tags):
        text = transcluded_text(
            tag, pages, available, skip_front_matter=skip_front_matter and position == 0
        )
        code.replace(tag, Text(f"\n\n{text}\n\n"))
    return str(code)
