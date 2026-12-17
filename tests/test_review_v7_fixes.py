"""Fixes for the seventh review of the v0.1 release (Grok, 2026-12-17)."""

from __future__ import annotations

import pytest

from the_turkish_commons.core.wikibooks import has_prose, strip_navigation

GERMAN = "- ich -> ben\n- du -> sen\n- er -> o\n- wir -> biz\n- ihr -> siz"
TURKMEN = "- Alfabe\n- Zamirler\n- İsmin haller\n- Ses değişimleri\n- Dilek kipi"
PYTHON = '```python\nif emir == "emir":\n    print("hello")\n```'
SQL = "SQL'de şöyle değişken tanımlamaları mümkündür:\n\n```sql\ndeclare @ad varchar(20)\n```"
CROATIAN = (
    "### Aa\n\n- arasında između\n- ay mjesec\n\n### Çç\n\n- çay čaj\n- çikolata čokolada\n\n"
    "### Dd\n\n- diş zub\n- doğum günü rođendan\n\n### Ee\n\n- ev kuća"
)


@pytest.mark.parametrize(
    ("text", "title", "lesson", "prose"),
    [
        # Word lists of language courses are kept.
        (CROATIAN, "Hırvatça/Kelime Bilgisi", True, True),
        (GERMAN, "Almanca/Z", True, True),
        (GERMAN.replace("->", "→"), "Almanca/Z", False, True),
        # Letter headings alone make no word list outside a language course, and a
        # course's contents with no letter headings is still a contents page.
        (CROATIAN, "Kitap/Sözlük", False, False),
        (TURKMEN, "Türkmence", True, False),
        # A see-also line is not a sentence.
        ("- Fiiller\n\nAyrıca bkz. Osmanlıca Vezinler", "Arapça/Dilbilgisi", True, False),
        # Code needs a line that explains it.
        (PYTHON, "Python/Koşul yapıları", False, False),
        (SQL, "SQL/Degişken Tanımlama", False, True),
    ],
)
def test_wikibooks_prose_v7(text: str, title: str, lesson: bool, prose: bool) -> None:
    assert has_prose(text, title, lesson) is prose


def test_link_list_is_not_prose_even_when_long() -> None:
    links = "\n".join(f"- http://example{n}.org/sayfa/{n}\n  - Site {n}" for n in range(30))
    assert len(links) > 600
    assert not has_prose("## Gambas\n\n" + links, "Gambas/Bağlantılar")
    # A long page with a few links in its text stays.
    text = "Bu kitap Gambas dilini anlatır ve örnekler verir.\n\n" * 20 + "- http://gambas.org"
    assert has_prose(text, "Gambas")


def test_read_more_link_is_navigation() -> None:
    text = (
        "Giriş paragrafı.\n\nDevamını oku\n\n### Örnek Program\n\nDevamını oku diyen cümle kalır."
    )
    assert strip_navigation(text) == (
        "Giriş paragrafı.\n\n### Örnek Program\n\nDevamını oku diyen cümle kalır."
    )
