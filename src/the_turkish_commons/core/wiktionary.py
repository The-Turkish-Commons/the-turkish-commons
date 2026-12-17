"""Turkish Wiktionary entries: the definitions and editor examples of a page's Türkçe section.

The inputs are two fields of a CirrusSearch index record (``docs/wiktionary.md``):

- ``source_text``: the page's wikitext. Its ``==Türkçe==`` section gives the structure:
  part-of-speech headings (``===Ad===``, ``===Eylem===``, ...), definition lines (``#``)
  and the lines under them (``#:``, ``#*``);
- ``text``: the page as MediaWiki rendered it, with every template expanded, on one line.

Each definition line is rendered from its wikitext: links become their text and the
templates found most often in definitions are reproduced (``_RESOLVERS``). Inflection
templates (``tr-çekim`` and others) cannot be reproduced, because a Lua module computes
their output from the page title, so their output is read from ``text``, where it has
the form ``<lemma> sözcüğünün <analysis>``. A definition is kept only if its rendering is
found in ``text``. One with a template that has no resolver, or with nothing but labels,
is dropped and counted.

The license policy keeps definitions and editor examples only. An example line is kept
only if an example template without an author marks it (``{{örnek|dil=tr|...}}``,
``{{ux|tr|...}}``). Quotation templates, examples with an author and unmarked example
lines are dropped, as are synonym lines and every section that is not a part of speech
(etymology, pronunciation, translations, idioms, derived terms, references, ...).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import mwparserfromhell
from mwparserfromhell.nodes import (
    Comment,
    ExternalLink,
    HTMLEntity,
    Tag,
    Template,
    Text,
    Wikilink,
)
from mwparserfromhell.wikicode import Wikicode

from the_turkish_commons.core.wikitable import Args, template_key

INFLECTED_FORM = "inflected_form"
"""``doc_type`` of a page whose kept definitions all come from inflection templates."""
ENTRY = "entry"
"""``doc_type`` of the other pages."""

PARTS_OF_SPEECH = frozenset(
    {
        "ad",
        "adıl",
        "atasözü",
        "bağlaç",
        "belirteç",
        "birleşik eylem",
        "birleşik eylemler",
        "deyim",
        "edat",
        "ek",
        "ek eylem",
        "eylem",
        "fiil",
        "harf",
        "ifade",
        "isim",
        "kısaltma",
        "ortaç",
        "ön ad",
        "ön ek",
        "önad",
        "özel ad",
        "sayı adı",
        "sembol",
        "sıfat",
        "sıral sayı",
        "son ek",
        "ünlem",
        "yardımcı eylem",
        "zamir",
        "zarf",
    }
)
"""Headings (``heading_key``) whose definition lines are kept."""

_LANGUAGE_HEADING = re.compile(r"^==[ \t]*([^=].*?)[ \t]*==[ \t]*$", re.MULTILINE)
_SUBHEADING = re.compile(r"^(={3,6})[ \t]*(.+?)[ \t]*\1[ \t]*$")
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_MARKER = re.compile(r"^[#*:;]+")
_TRAILING_NUMBER = re.compile(r"\s+\d+$")
_SPACES = re.compile(r"\s+")
_INVISIBLE = re.compile("[\u00ad\u200b\u200e\u200f\u2060\ufeff]")
_SPACE_BEFORE = re.compile(r" ([,.;:!?)\]])")
_SPACE_AFTER = re.compile(r"([(\[]) ")
_QUOTE_MARKUP = re.compile(r"'{2,}")
_WORD = re.compile(r"\w")
_BROKEN_MARKUP = re.compile(r"\[\[|\]\]|\{\{|\}\}")
_PARENTHESES = re.compile(r"\([^()]*\)")
_MEDIA_OR_CATEGORY = re.compile(
    r"^\s*:?\s*(dosya|file|resim|image|kategori|category|ortam|media)\s*:", re.IGNORECASE
)
_REMOVED_TAGS = frozenset({"ref", "references", "templatestyles", "gallery", "math", "nowiki"})

_INFLECTIONS: dict[str, bool] = {
    "tr-çekim": True,
    "çekim": True,
    "hâl": True,
    "ad-hâl": True,
    "tr-çekim:m1": True,
    "tr-ünlü-çekimi": False,
    "tr-ma/me-çekim": False,
}
"""Inflection templates -> whether the lemma is their first positional argument."""

_ANALYSIS = frozenset(
    {
        "birinci",
        "ikinci",
        "üçüncü",
        "tekil",
        "çoğul",
        "şahıs",
        "şahıs/üçüncü",
        "iyelik",
        "yalın",
        "belirtme",
        "yönelme",
        "bulunma",
        "ayrılma",
        "tamlayan",
        "bildirme",
        "kipi",
        "dilek-emir",
        "dilek-istek",
        "dilek-şart",
        "dilek-gereklilik",
        "emir",
        "şart",
        "istek",
        "gereklilik",
        "geniş",
        "şimdiki",
        "gelecek",
        "geçmiş",
        "zaman",
        "hikâye",
        "rivayet",
        "basit",
        "olumlu",
        "olumsuz",
        "belirli",
        "belirsiz",
        "belirtilmemiş",
        "tamamlanmamış",
        "tamamlanmış",
        "ortaç",
        "eylemsi",
        "ulaç",
        "mastar",
        "tamlama",
        "duyulan",
        "edilgen",
        "etken",
        "dönüşlü",
        "şahıssız",
        "seslenme",
    }
)
"""Words of the analyses that inflection templates write after ``sözcüğünün``."""

_INFLECTION_TEXT = re.compile(r"\S+ (?:fiilinin|eyleminin|sözcüğünün|kelimesinin) .*\bçekimi\.?")
"""A definition written out by hand as an inflection: ``aktarılmak fiilinin bildirme
kipi geniş zaman 1. çokluk şahıs olumlu çekimi``."""

_NEGATED_ABILITY = re.compile(r"\wy?[ae]bilm(?:ez|iyor|edi|emiş|ese|eyece|eyiz|eyin)")

_LABELS = frozenset({"t", "terim", "bağlam", "mecaz", "ağız", "a", "mânâ", "adıl"})
"""Templates that write a parenthesized label before a definition."""

_PLURALS = frozenset({"çoğul ad", "çoğul isim", "çoğulu"})
"""``Çoğul ad çekimi.``, or ``<lemma> sözcüğünün çoğul çekimi`` (an inflection) with a lemma."""

_QUOTATIONS = frozenset(
    {
        "tanıklık",
        "kt",
        "mt",
        "kitaptan tanıklık",
        "mecmuadan tanıklık",
        "şarkıdan tanıklık",
        "gazeteden tanıklık",
        "web kaynağı",
        "kitap kaynağı",
        "dergi kaynağı",
        "haber kaynağı",
        "tez kaynağı",
        "kaynak",
    }
)
"""Templates that cite a published work: a line with one of them is a quotation."""

_AUTHOR_PARAMETERS = frozenset({"yazar", "eser", "başlık", "kaynak", "yıl", "yayıncı"})


def is_negated_ability(title: str) -> bool:
    """Whether a word is a finite verb form that negates ``-(y)Abil-`` after it
    (``atabilmeyeceksin``, ``görebilmezlermiş``), which inflection tables generate but
    Turkish writes as ``-(y)AmA-`` (``atamayacaksın``). The verbal noun
    (``abanabilmelerimiz``) is not one."""
    return bool(_NEGATED_ABILITY.search(title))


def heading_key(heading: str) -> str:
    """``özel ad`` for ``Özel Ad``, ``son ek`` for ``Son ek 2``: Turkish lower case, no number."""
    text = heading.replace("İ", "i").replace("I", "ı").lower()
    return _TRAILING_NUMBER.sub("", _SPACES.sub(" ", text).strip())


def turkish_section(source_text: str) -> str | None:
    """The wikitext under the page's first ``==Türkçe==`` heading, up to the next language."""
    found = _turkish_section(source_text)
    return found[0] if found is not None else None


def _turkish_section(source_text: str) -> tuple[str, bool] | None:
    """The Türkçe section and whether it is the page's first language section."""
    headings = list(_LANGUAGE_HEADING.finditer(source_text))
    for index, heading in enumerate(headings):
        if heading.group(1).strip() == "Türkçe":
            end = headings[index + 1].start() if index + 1 < len(headings) else len(source_text)
            return source_text[heading.end() : end], index == 0
    return None


def normalize(text: str) -> str:
    """Text as compared with the search text: one space between words, none before ``.,;:``."""
    text = _INVISIBLE.sub("", text)
    text = _SPACES.sub(" ", text).strip()
    return _SPACE_AFTER.sub(r"\1", _SPACE_BEFORE.sub(r"\1", text))


@dataclass(frozen=True, slots=True)
class Definition:
    text: str
    examples: tuple[str, ...] = ()
    inflection: bool = False
    """The text comes from an inflection template."""


@dataclass(frozen=True, slots=True)
class PartOfSpeech:
    heading: str
    definitions: tuple[Definition, ...]


@dataclass(slots=True)
class EntryStats:
    definition_lines: int = 0
    """Definition lines in part-of-speech sections."""
    definitions: int = 0
    """Definitions kept."""
    inflections: int = 0
    """Definitions kept whose text comes from an inflection template."""
    unknown_template: int = 0
    """Definitions dropped: a template without a resolver."""
    no_text: int = 0
    """Definitions dropped: nothing besides labels (e.g. etymology templates only)."""
    not_found: int = 0
    """Definitions dropped: the rendering is not in the search text."""
    labels_from_text: int = 0
    """Definitions kept with their labels as the search text shows them (see
    ``_Extractor._with_labels_from_text``)."""
    broken_markup: int = 0
    """Definitions dropped: wiki markup left in the rendering (unbalanced brackets or braces)."""
    inflection_skipped: int = 0
    """Definitions dropped: an inflection template on a page where Türkçe is not the first
    language, so that its output cannot be told apart from the other languages' in the text."""
    examples: int = 0
    """Examples kept."""
    quotations: int = 0
    """Example lines dropped: a quotation template or an example with an author."""
    unmarked_examples: int = 0
    """Example lines dropped: no example template."""
    examples_not_found: int = 0
    """Examples dropped: the rendering is not in the search text."""
    other_lines: int = 0
    """Lines under a definition dropped: synonyms, antonyms and other templates."""
    lines_of_dropped_definitions: int = 0
    """Lines under a dropped definition."""


@dataclass(frozen=True, slots=True)
class Entry:
    parts: tuple[PartOfSpeech, ...]
    stats: EntryStats
    unknown_templates: tuple[str, ...] = ()
    """Templates without a resolver in the dropped definitions, for reports."""

    @property
    def doc_type(self) -> str:
        definitions = [d for part in self.parts for d in part.definitions]
        if definitions and all(d.inflection for d in definitions):
            return INFLECTED_FORM
        return ENTRY


def extract_entry(source_text: str, text: str, title: str) -> Entry | None:
    """The Türkçe entry of a page, or ``None`` if the page has no Türkçe section."""
    found = _turkish_section(source_text)
    if found is None:
        return None
    section, first = found
    return _Extractor(normalize(text), title, inflections=first).run(_COMMENT.sub("", section))


_READINGS = re.compile(r"(?<= sözcüğünün çekimi: )[^\n]+")


def _separated_readings(text: str) -> str:
    """``... çekimi: <tags>`` with its readings separated by ``;``."""
    match = _READINGS.search(text)
    if match is None:
        return text
    words = match.group().split(" ")
    count = 0
    while count < len(words) and words[count].rstrip(".,;") in _ANALYSIS:
        count += 1
    if count < 2:
        return text
    tail = words[count - 1][len(words[count - 1].rstrip(".,;")) :]
    tags = [*words[: count - 1], words[count - 1].rstrip(".,;")]
    rest = " ".join(words[count:])
    joined = "; ".join(_split_readings(tags)) + tail
    return text[: match.start()] + joined + (" " + rest if rest else "")


def entry_markdown(entry: Entry) -> str:
    """Parts of speech as ``##`` headings, numbered definitions, examples as nested items."""
    blocks: list[str] = []
    for part in entry.parts:
        lines = [f"## {part.heading}", ""]
        for number, definition in enumerate(part.definitions, start=1):
            lines.append(f"{number}. {_separated_readings(definition.text)}")
            lines.extend(f"   - {example}" for example in definition.examples)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


# --- rendering ---------------------------------------------------------------------------


def _args(template: Template) -> Args:
    positional: list[str] = []
    named: dict[str, str] = {}
    for param in template.params:
        if param.showkey:
            named[str(param.name).strip()] = str(param.value)
        else:
            positional.append(str(param.value))
    return Args(tuple(positional), named)


def _labels(args: Args) -> str:
    labels = [value.strip() for value in args.positional if value.strip()]
    return f"({', '.join(labels)})" if labels else ""


def _term(args: Args) -> str:
    """Link templates whose first argument is a language code: the alternative text or term."""
    return args.get(3, 2)


def _of(phrase: str, *, skip_language: bool = False) -> Callable[[Args], str]:
    """``<term> <phrase>`` for templates such as ``{{kısaltma|dil=tr|<term>}}``."""

    def resolve(args: Args) -> str:
        term = args.get(2, 1) if skip_language else args.get(1)
        return f"{term} {phrase}" if term else ""

    return resolve


def _synonym(args: Args) -> str:
    terms = [value.strip() for value in args.positional if value.strip()]
    if not terms:
        return ""
    term = terms[-1]
    of = "kavramının" if args.named.get("kavram", "").strip() else "kelimesinin"
    return f"{term} {of} eş anlamlısı"


def _dialect(args: Args) -> str:
    places = [value.strip() for value in args.positional if value.strip()]
    return f"({', '.join(places)} ağzı)" if places else ""


def _in_parentheses(args: Args) -> str:
    return f"({args.get(1)})" if args.get(1) else ""


def _inflected_phrase(args: Args) -> str:
    """``{{mçekim|tr|<lemma>|<case>|<number>}}``: ``<case> <number> çekimi: <lemma>``."""
    return f"{args.get(3)} {args.get(4)} çekimi: {args.get(2)}" if args.get(2) else ""


def _proper_noun(args: Args) -> str:
    """``Bir erkek adı.``; ``Hem erkek adı hem de kız adı.`` for two kinds."""
    kinds = [value.strip() for value in args.positional if value.strip()]
    if len(kinds) == 2:
        return f"Hem {kinds[0]} hem de {kinds[1]}."
    if len(kinds) == 1:
        return f"Bir {_NAME_KINDS.get(kinds[0], kinds[0])}."
    return ""


_NAME_KINDS = {"erkek ismi": "erkek adı", "kız ismi": "kız adı"}


def _variant(args: Args) -> str:
    term = args.get(1)
    of = "sözcüğünün" if args.named.get("k", "").strip() else "kavramının"
    return f"{term} {of} farklı yazılışı" if term else ""


def _split_labels(wikitext: str) -> tuple[Wikicode, str, Wikicode]:
    """The label templates that open a definition line, the space after them, and the rest."""
    code = mwparserfromhell.parse(wikitext)
    nodes = list(code.nodes)
    split = 0
    for index, node in enumerate(nodes):
        if isinstance(node, Template) and template_key(str(node.name)) in _LABELS:
            split = index + 1
        elif not (isinstance(node, Text) and not str(node).strip()):
            break
    rest = "".join(map(str, nodes[split:]))
    return (
        mwparserfromhell.parse("".join(map(str, nodes[:split]))),
        " " if rest[:1].isspace() else "",
        mwparserfromhell.parse(rest),
    )


def _count_labels(label_text: str) -> int:
    return len(_PARENTHESES.findall(label_text))


def _nothing(args: Args) -> str:
    return ""


_RESOLVERS: dict[str, Callable[[Args], str]] = {
    # labels
    "t": _labels,
    "terim": _labels,
    "bağlam": _labels,
    "mecaz": lambda args: "(mecaz)",
    "ağız": _dialect,
    "a": _dialect,
    "şerh": _in_parentheses,
    "belirtici": _in_parentheses,
    "mânâ": lambda args: f"({args.get(1)}):" if args.get(1) else "",
    "adıl": lambda args: f"({args.get(1)} adıl):" if args.get(1) else "",
    # definitions written by a template
    "eş anlamlı": _synonym,
    "kısaltma": _of("kavramının kısaltması"),
    "kısa": _of("kavramının kısa şekli", skip_language=True),
    "küçültme": _of("sözcüğünün küçültmesi", skip_language=True),
    "mçekim": _inflected_phrase,
    "farklı": _variant,
    "alternatif": _of("kavramının farklı yazılışı"),
    "yanlış yazım": _of("kavramının yanlış kullanımı", skip_language=True),
    "imla hatası": _of("kavramının yanlış kullanımı", skip_language=True),
    "mastarı": _of("eyleminin mastarı"),
    "özel ad": _proper_noun,
    "şot": lambda args: args.get(1),
    # links
    "b": _term,
    "bağlantı": _term,
    "l": _term,
    "z": _term,
    "w": lambda args: args.get(2, 1),
    # no visible text in a definition
    "renk": _nothing,
    "k": _nothing,
    "köken": _nothing,
    "ç": _nothing,
    "devralınan": _nothing,
    "nakledilen": _nothing,
    "örnek": _nothing,
}
"""Template name (``template_key``) -> visible output as wikitext."""


@dataclass(slots=True)
class _Line:
    """What was met while rendering one line."""

    unknown: list[str] = field(default_factory=list)
    inflection: bool = False
    inflection_missing: bool = False


class _Extractor:
    def __init__(self, search_text: str, title: str, *, inflections: bool) -> None:
        self.search_text = search_text
        self.inflections = inflections
        self.title_words = max(1, len(title.split()))
        self.cursor = 0
        self.stats = EntryStats()
        self.unknown: list[str] = []

    def run(self, section: str) -> Entry:
        parts: list[PartOfSpeech] = []
        heading: str | None = None
        definitions: list[Definition] = []
        current: Definition | None = None
        dropped = False

        def close() -> None:
            nonlocal current
            if current is not None:
                definitions.append(current)
                current = None

        def close_part() -> None:
            close()
            if heading is not None and definitions:
                parts.append(PartOfSpeech(heading, tuple(definitions)))
            definitions.clear()

        for raw in section.splitlines():
            line = raw.strip()
            match = _SUBHEADING.match(line)
            if match:
                close_part()
                name = _TRAILING_NUMBER.sub("", _SPACES.sub(" ", match.group(2)).strip())
                heading = name if heading_key(name) in PARTS_OF_SPEECH else None
                continue
            marker_match = _MARKER.match(line)
            if heading is None or marker_match is None or not marker_match.group(0).startswith("#"):
                continue
            marker = marker_match.group(0)
            body = line[len(marker) :]
            if set(marker) == {"#"}:
                close()
                self.stats.definition_lines += 1
                current = self._definition(body)
                dropped = current is None
            elif current is not None:
                example = self._example(body)
                if example is not None:
                    current = Definition(
                        current.text, (*current.examples, example), current.inflection
                    )
            elif dropped:
                self.stats.lines_of_dropped_definitions += 1
        close_part()
        return Entry(tuple(parts), self.stats, tuple(self.unknown))

    def _definition(self, wikitext: str) -> Definition | None:
        labels, separator, body = _split_labels(wikitext)
        line = _Line()
        label_text = normalize(_QUOTE_MARKUP.sub("", self._render(labels, line)))
        body_text = normalize(_QUOTE_MARKUP.sub("", self._render(body, line)))
        if line.unknown:
            self.stats.unknown_template += 1
            self.unknown.extend(line.unknown)
            return None
        if line.inflection_missing:
            if self.inflections:
                self.stats.not_found += 1
            else:
                self.stats.inflection_skipped += 1
            return None
        text = normalize(f"{label_text}{separator if label_text else ''}{body_text}")
        if _BROKEN_MARKUP.search(text):
            self.stats.broken_markup += 1
            return None
        if not _WORD.search(_PARENTHESES.sub("", body_text).replace(":", "")):
            self.stats.no_text += 1
            return None
        if not self._find(text):
            located = self._with_labels_from_text(body_text, _count_labels(label_text), separator)
            if located is None:
                self.stats.not_found += 1
                return None
            text = located
            self.stats.labels_from_text += 1
        inflection = line.inflection or bool(_INFLECTION_TEXT.fullmatch(text))
        self.stats.definitions += 1
        self.stats.inflections += inflection
        return Definition(text, inflection=inflection)

    def _with_labels_from_text(self, body: str, labels: int, separator: str) -> str | None:
        """``body`` with the labels that precede it in the search text, as rendered there.

        The label templates map some labels to other words ("alay" is shown as "alay
        ifadeli sözcükler"), so a definition with labels may not be found as rendered.
        Then its body is looked up, and the ``labels`` parenthesized groups just before
        it in the search text are taken as its labels.
        """
        if labels == 0:
            return None
        group = r"\([^()]*\):?"
        pattern = rf"{group}(?: {group}){{{labels - 1}}}{re.escape(separator + body)}"
        found = re.compile(pattern).search(self.search_text, self.cursor)
        return found.group(0) if found is not None else None

    def _example(self, wikitext: str) -> str | None:
        code = mwparserfromhell.parse(wikitext)
        templates = code.filter_templates(recursive=False)
        keys = [template_key(str(template.name)) for template in templates]
        if any(key in _QUOTATIONS for key in keys):
            self.stats.quotations += 1
            return None
        for template, key in zip(templates, keys, strict=True):
            if key not in ("örnek", "ux"):
                continue
            args = _args(template)
            if key == "örnek":  # {{örnek|dil=tr|<sentence>|<author>}}
                sentence, author = args.get(1), args.get(2)
            else:  # {{ux|tr|<sentence>|<translation>|<author>}}
                sentence, author = args.get(2), args.get(4)
            if author or any(args.named.get(name, "").strip() for name in _AUTHOR_PARAMETERS):
                self.stats.quotations += 1
                return None
            line = _Line()
            text = normalize(
                _QUOTE_MARKUP.sub("", self._render(mwparserfromhell.parse(sentence), line))
            )
            if line.unknown or not _WORD.search(text) or not self._find(text, advance=False):
                self.stats.examples_not_found += 1
                return None
            self.stats.examples += 1
            return text
        if templates:
            self.stats.other_lines += 1
        else:
            self.stats.unmarked_examples += 1
        return None

    def _find(self, text: str, *, advance: bool = True) -> bool:
        position = self.search_text.find(text, self.cursor)
        if position < 0:
            return text in self.search_text
        if advance:
            self.cursor = position + len(text)
        return True

    def _render(self, code: Wikicode, line: _Line, depth: int = 0) -> str:
        parts: list[str] = []
        for node in code.nodes:
            if isinstance(node, Text):
                parts.append(str(node))
            elif isinstance(node, Template):
                parts.append(self._template(node, line, depth))
            elif isinstance(node, Wikilink):
                if _MEDIA_OR_CATEGORY.match(str(node.title)):
                    continue
                if node.text is not None:
                    parts.append(self._render(node.text, line, depth))
                else:
                    parts.append(str(node.title).strip().lstrip(":"))
            elif isinstance(node, ExternalLink):
                if node.title is not None:
                    parts.append(self._render(node.title, line, depth))
            elif isinstance(node, Tag):
                tag = str(node.tag).strip().lower()
                if tag in _REMOVED_TAGS:
                    continue
                if tag == "br":
                    parts.append(" ")
                elif node.contents is not None:
                    parts.append(self._render(node.contents, line, depth))
            elif isinstance(node, HTMLEntity):
                parts.append(node.normalize())
            elif isinstance(node, Comment):
                continue
            else:
                parts.append(str(node))
        return "".join(parts)

    def _template(self, node: Template, line: _Line, depth: int) -> str:
        key = template_key(str(node.name))
        args = _args(node)
        if key in _INFLECTIONS:
            return self._inflection(args.get(1) if _INFLECTIONS[key] else None, line)
        if key in _PLURALS:
            lemma = args.get(1)
            return self._inflection(lemma, line) if lemma else "Çoğul ad çekimi."
        resolver = _RESOLVERS.get(key)
        if resolver is None or depth > 3:
            line.unknown.append(key)
            return ""
        return self._render(mwparserfromhell.parse(resolver(args)), line, depth + 1)

    def _inflection(self, lemma: str | None, line: _Line) -> str:
        """``<lemma> sözcüğünün <analysis>`` read from the search text after the cursor.

        Without a lemma argument, the lemma is taken to have as many words as the title.
        The module may also write another lemma than its argument (``susmamak`` for
        ``{{tr-çekim|susma}}``): one with the same first three letters is accepted.
        """
        if not self.inflections:
            line.inflection_missing = True
            return ""
        words = r"[^ ]+" + r" [^ ]+" * (self.title_words - 1)
        any_lemma = re.compile(rf"(?:^|(?<= ))({words}) sözcüğünün ")
        match = None
        if lemma:
            lemma = normalize(lemma)
            match = re.compile(rf"(?:^|(?<= )){re.escape(lemma)} sözcüğünün ").search(
                self.search_text, self.cursor
            )
            if match is None:
                match = any_lemma.search(self.search_text, self.cursor)
                if match is not None and not _same_start(match.group(1), lemma):
                    match = None
        else:
            match = any_lemma.search(self.search_text, self.cursor)
        analysis = _analysis(self.search_text, match.end()) if match else None
        if match is None or analysis is None:
            line.inflection_missing = True
            return ""
        line.inflection = True
        return self.search_text[match.start() : match.end()] + analysis


def _same_start(found: str, lemma: str) -> bool:
    return found.casefold()[:3] == lemma.casefold()[:3]


_CASES = frozenset(
    {"yalın", "belirtme", "yönelme", "bulunma", "ayrılma", "tamlayan", "iyelik", "vasıta"}
)
_NUMBERS = frozenset({"tekil", "çoğul"})
_PERSONS = frozenset({"birinci", "ikinci", "üçüncü"})
_POLARITIES = frozenset({"olumlu", "olumsuz"})


def _split_readings(tags: list[str]) -> list[str]:
    """The readings in the module's list of tags, which the search text runs together:
    ``ikinci tekil şahıs belirtme çoğul üçüncü tekil şahıs belirtme çoğul`` is two.
    A reading ends with its case (and number), or is a bare number, before a person or
    another case; or it ends with its polarity before the next mood
    (``... olumlu dilek-emir kipi ...``)."""
    readings: list[list[str]] = [[]]
    for index, tag in enumerate(tags):
        current = readings[-1]
        end = len(current)
        while end and current[end - 1] in _NUMBERS:
            end -= 1
        # A bare number (``çoğul``: the plural in the nominative) is a reading too.
        ends_case = (end > 0 and current[end - 1] in _CASES) or (bool(current) and end == 0)
        new_reading = (ends_case and (tag in _PERSONS or tag in _CASES)) or (
            bool(current)
            and current[-1] in _POLARITIES
            and index + 1 < len(tags)
            and tags[index + 1] == "kipi"
        )
        if new_reading:
            readings.append([])
        readings[-1].append(tag)
    return [" ".join(reading) for reading in readings]


def _analysis(text: str, start: int) -> str | None:
    """The analysis after ``sözcüğünün``: up to ``çekimi``, or the tags after ``çekimi:``."""
    words = [word.rstrip(".,;") for word in text[start:].split(" ", 40)[:40]]
    if words and words[0] == "çekimi:":
        tags: list[str] = []
        for word in words[1:]:
            if word not in _ANALYSIS:
                break
            tags.append(word)
        return "çekimi: " + " ".join(tags) if tags else None
    taken: list[str] = []
    for word in words:
        if word == "çekimi":
            return " ".join([*taken, word]) if taken else None
        if word not in _ANALYSIS:
            return None
        taken.append(word)
    return None
