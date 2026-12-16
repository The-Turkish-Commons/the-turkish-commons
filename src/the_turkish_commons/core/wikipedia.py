"""Which Turkish Wikipedia pages are left out of the corpus, and why.

Left out (``docs/content-policy.md``):

- disambiguation pages (category "Anlam ayrımı sayfaları");
- biographies of living people:

  1. pages in the category "Yaşayan insanlar", in every case;
  2. pages whose Wikidata item is a human (P31=Q5) without a date of death
     (P570), unless the person was born before 1900 (P569) or the page is in a
     death category ("... ölenler"). Without a birth date, and without a death
     category, the page is left out.

The Wikidata part needs the list of such humans with their birth dates. It is
the result of ``WIKIDATA_HUMANS_QUERY`` (run on a QLever endpoint, saved as TSV)
and a raw input of the run.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from the_turkish_commons.core.wikitext import WikitextOptions

LIVING_PEOPLE_CATEGORY = "Yaşayan insanlar"
DISAMBIGUATION_CATEGORY = "Anlam ayrımı sayfaları"
BIRTH_YEAR_LIMIT = 1900
"""People born before this year are not treated as living without a date of death."""

WIKIDATA_HUMANS_QUERY = """\
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX schema: <http://schema.org/>
SELECT ?item ?birth WHERE {
  ?article schema:about ?item ;
           schema:isPartOf <https://tr.wikipedia.org/> .
  ?item wdt:P31 wd:Q5 .
  FILTER NOT EXISTS { ?item wdt:P570 ?death }
  OPTIONAL { ?item wdt:P569 ?birth }
}
"""
"""Humans with a Turkish Wikipedia article and no date of death, with their dates of birth."""

WIKIDATA_HUMANS_HEADER = "?item\t?birth"

_ITEM = re.compile(r"^<?(?:https?://www\.wikidata\.org/entity/)?(Q[1-9][0-9]*)>?$")
_YEAR = re.compile(r'^"?([+-]?[0-9]{1,6})-[0-9]{2}-[0-9]{2}T')


@dataclass(frozen=True, slots=True)
class Exclusion:
    reason: str
    """``disambiguation`` or ``living_person``."""
    detail: str
    """``category``, ``wikidata_no_birth_date`` or ``wikidata_born_1900_or_later``."""


def parse_wikidata_humans(lines: Iterable[str]) -> dict[str, tuple[int, ...]]:
    """Read the TSV result of ``WIKIDATA_HUMANS_QUERY``: QID -> birth years.

    A human without a (readable) birth date maps to an empty tuple. Raises
    ``ValueError`` on a wrong header or an unreadable item.
    """
    humans: dict[str, list[int]] = {}
    rows = iter(lines)
    header = next(rows, "").rstrip("\r\n")
    if header != WIKIDATA_HUMANS_HEADER:
        raise ValueError(f"expected the header {WIKIDATA_HUMANS_HEADER!r}, got {header[:80]!r}")
    for number, row in enumerate(rows, start=2):
        row = row.rstrip("\r\n")
        if not row:
            continue
        item, _, birth = row.partition("\t")
        match = _ITEM.match(item)
        if match is None:
            raise ValueError(f"line {number}: not a Wikidata item: {item[:80]!r}")
        years = humans.setdefault(match.group(1), [])
        year = _YEAR.match(birth)
        if year is not None:
            years.append(int(year.group(1)))
    return {qid: tuple(years) for qid, years in humans.items()}


def is_death_category(category: str) -> bool:
    """Categories such as "1950'de ölenler" or "İstanbul ilinde ölenler"."""
    words = category.split()
    return len(words) > 1 and words[-1] == "ölenler"


def exclusion(
    categories: Sequence[str],
    wikidata_item: str | None,
    humans: Mapping[str, tuple[int, ...]],
) -> Exclusion | None:
    """Why a page is left out, or None if it is kept."""
    if DISAMBIGUATION_CATEGORY in categories:
        return Exclusion("disambiguation", "category")
    if LIVING_PEOPLE_CATEGORY in categories:
        return Exclusion("living_person", "category")
    if wikidata_item is None or wikidata_item not in humans:
        return None
    if any(is_death_category(category) for category in categories):
        return None
    years = humans[wikidata_item]
    if not years:
        return Exclusion("living_person", "wikidata_no_birth_date")
    if max(years) >= BIRTH_YEAR_LIMIT:
        return Exclusion("living_person", "wikidata_born_1900_or_later")
    return None


MATCH_BOX_TEMPLATES = frozenset(
    {
        "Futbol maçı kutusu",
        "Kapanabilir futbol maçı kutusu",
        "Futbolkutusu",
        "Football box",
        "Footballbox",
        "Football box collapsible",
        "Footballbox collapsible",
        "#invoke:futbol maçı kutusu",
        "#invoke:Futbol maçı kutusu",
        "Basketbol maçı kutusu",
        "Kapanabilir basketbol maçı kutusu",
        "Buz hokeyi maçı kutusu",
    }
)
"""Match boxes. The search text has only the team names of each (``Belçika v
Kazakistan``): the date, score, goals and venue are in a table it leaves out. A page
of results would read as a run of names, so their text is cut."""

LIST_AND_QUOTE_TEMPLATES: Mapping[str, str | tuple[str, ...]] = MappingProxyType(
    {
        **dict.fromkeys(
            (
                "Sütunlu liste",
                "Columns-list",
                "Düz liste",
                "Flat list",
                "Flatlist",
                "Plain list",
                "Plainlist",
            ),
            ("2", "1"),
        ),
        **dict.fromkeys(
            ("Alıntı", "Quote", "Blockquote", "Cquote"), ("text", "metin", "alıntı", "1")
        ),
        "SAlıntı": ("2", "1"),
    }
)
"""Templates around a list in columns or a quotation: their list or quoted text is the
article's own. The search text often leaves a quotation out, and the list templates'
own markup kept a parse from seeing the items. ``{{Sütunlu liste|2|...}}`` gives its
column count first; a quotation's second parameter is its author."""

WIKIPEDIA_OPTIONS = WikitextOptions(
    layout=LIST_AND_QUOTE_TEMPLATES,
    cut=MATCH_BOX_TEMPLATES,
    blocks=frozenset({"Alıntı", "Quote", "Blockquote", "Cquote", "SAlıntı"}),
)
