# Turkish Wikibooks

Turkish Wikibooks (Vikikitap) pages come from the weekly
[CirrusSearch index dump](https://dumps.wikimedia.org/other/cirrus_search_index/) of
`trwikibooks` (one file, `trwikibooks_content-<YYYYMMDD>-00000.json.bz2`). Like Wikipedia
(`wikipedia.md`), each page record has the page's wikitext (`source_text`) and the page as
MediaWiki rendered it, with every template expanded, on one line (`text`).

The code is `the_turkish_commons.core.wikibooks` (page rules) and the `wikibooks` source
(`the_turkish_commons.sources.wikibooks`), which runs them on a dump with `ttc run`. The text is
extracted like a Wikipedia article's (`the_turkish_commons.core.wiki_extract`), and the reading of
CirrusSearch dumps is shared with Wikipedia and Wiktionary (`the_turkish_commons.sources.cirrus`). Its
records are checked against the [input contract](wikipedia.md#input-contract) before they are
read.

## Pages

Primary pages of the three content namespaces are read; `doc_type` says which one a page is in:

| Namespace | `doc_type` | Content |
|---|---|---|
| main (0) | `book` | Book pages, named `<book>/<chapter>` (a book's main page is named `<book>`) |
| Yemek (100) | `cookbook` | Recipes of the cookbook (Yemek Kitabı) |
| Vikiçocuk (110) | `wikijunior` | Books for children |

A page's book is its full title, with the namespace prefix outside the main namespace, up to the
first `/` (`C Sharp Programlama Dili`, `Yemek:Köfteler`, `Vikiçocuk:Diller`). Redirects and pages
of other namespaces are not documents and are only counted.

## Books

The license policy keeps out pages whose origin is in doubt, so the books were reviewed one by one
on the 2026-12-13 dump before the first run (2026-12-15). Books are left out by name with the
`excluded_books` option; each of their pages is rejected as `excluded_book`, with the book in the
rejection detail. `configs/wikibooks_tr.toml` leaves out 20 books:

- help and discussion pages;
- books mostly in English that are waiting for translation;
- phrase and sentence lists in other languages;
- single long pages that read like a thesis, an article, an essay, course notes or Wikipedia text
  and may have been copied from elsewhere, which could not be checked;
- a book on handling and using handguns.

Everything else is kept, including the small books, the cookbook and Vikiçocuk. Language courses
stay in: their foreign-language examples are flagged by the later steps (`non_latin_paragraph`,
language identification), not removed here. Programming books stay in with their code.

**Language courses.** The books named in the `language_lesson_books` option (the courses of
other languages, 52 books in the run configuration; the Türkçe book is not among them) are kept,
and each of their pages gets the `language_lesson` quality flag, so that a user can leave out
text that is half in another language. A book cannot be in both lists.

A name in either list that matches no page is reported in the log ("listed books not found in
the files of this task"), so that a misspelt name does not go unnoticed. The reader's stats count the rejected pages of each
excluded book (`excluded_book:<book>`).

**Pages waiting for translation.** A page that carries the `Çeviri` template (`Şablon:Çeviri`,
"this page is to be translated into Turkish") is rejected as `translation_pending`: such pages are
partly in another language, which is why the books above were left out.

**Printable copies.** A page whose title ends in `/Yazdırılabilir sürüm` repeats its book on one
page for printing and is rejected as `print_version`.

## Text

The text is extracted with Wikipedia's A+ method (`wikipedia.md`): the rendered text cut along the
wikitext structure, with the same left-out sections (Kaynakça, Dış bağlantılar, ...) and tables
converted from the wikitext. Two parts of that method matter more for books than for articles:

- **Code blocks.** `<syntaxhighlight>`, `<source>` and `<pre>` blocks are taken from the wikitext
  as fenced Markdown code blocks, with the language of `lang=` (` ```csharp `). The rendered text
  has the same code flattened into running text, so the text around a code block is cut there.
  Inline code (`inline`, or `enclose="none"` on older pages) stays in its line.
- **Preformatted lines.** A wikitext line that starts with a space is shown as preformatted text
  (often code, a word list or numbered steps). Each such line keeps its own line instead of being
  joined into a paragraph.
- **Leftover markup.** Behaviour switches (`__TOC__`, `__İÇİNDEKİLER__`), transclusion tags and
  `<center>`/`<small>` are removed outside code blocks, as for Wikipedia; inside a code block
  (an HTML lesson, for example) they are kept.

- **Navigation.** Progress notes after chapter names ("Gelişim: %20", "Gelişim: %00 (30 Ekim
  2019 itibariyle)"), numbered page bars ("Önceki 1 2 3 … 20 Sonraki"), back links on a line of
  their own ("Gambas geri dön"), breadcrumbs to a list or the shelf ("< Yemek listesine dön",
  "< Kitaplık:...") "Yazdırılabilir HTML Sürümü" lines and lines that only say "Devamını oku" are removed
  (`core.wikibooks.strip_navigation`); lines inside code blocks are left as they are. Page bars
  with arrows ("←Kurulum | Notasyon Kuralları→", "<< A | B | C") are removed when they hold no
  sentence; a line that explains the `<<` and `>>` operators stays.

A page with no text left is rejected as `empty_text`; a page under 600 characters with no
table with a data row, no line of prose (more than six words, or three or more with a sentence
end) and fewer than five glossary lines ("die Uhr: saat", "a = a", "ich -> ben")
is a contents page or a stub and is rejected as `no_prose` (`core.wikibooks.has_prose`). Code
counts only when a line outside it explains it, so a page of code alone ("Python/Koşul
yapıları") is rejected. Web addresses and see-also lines ("Ayrıca bkz. Osmanlıca Vezinler") are
not prose, and a page where at least half of the lines hold a web address is a list of links
and is checked the same way at any length ("Gambas/Bağlantılar"). On a page of a language course
with three or more letter headings ("### Aa", "### Çç"), list items of two to six words are word
pairs ("- kahve kava", "- ben аз"), so a vocabulary with no separator is kept
("Hırvatça/Kelime Bilgisi"). A page whose text is only list items, none of them a sentence, at
most half of them longer than six words and with fewer than five glossary lines, is a list of
names and is rejected at any length (the "Blender 3D: Noob to Pro" contents pages, "SQL/Tüm
Komutlar/A", "Yemek:Çorbalar"), except on a page of a language course. A table
with only a heading row is a book's info box ("Sırpça", "Çağdaş Yunanca") and does not count. On a
contents page (title ending in `/İçerik` or `/İçindekiler`) list items are chapter names, so only
lines outside the list count ("C++/Kod Örnekleri/İçerik" is rejected, "Fince/İçindekiler", which
opens with a paragraph, is kept). One
that cannot be parsed, as
`extraction_error`.

## Documents

`source_id = "wikibooks_tr"`; `source_doc_id` is the page ID; `title` is the full page title,
with its namespace prefix outside the main namespace; `url` is the page; `snapshot` is the dump
name (`trwikibooks_content-<YYYYMMDD>`); `fetch_date` is the date the dump file was last written;
`license = "CC-BY-SA-4.0"`, `rights_basis = "open_license"` (subset `cc_by_sa`); `attribution` is
"Wikibooks contributors" with the page address; `license_evidence` is the
[dump license page](https://dumps.wikimedia.org/legal.html). Each run needs a dated copy of that page, made with `ttc license-snapshot wikibooks` (`license_snapshot`
in the configuration; `provenance.md`); documents carry its SHA-256 as `license_snapshot_sha256`
and the SHA-256 of the page's wikitext as `content_sha256`. The interim shards also keep the page revision, the extraction counts and the left-out
sections.

## Running

```
uv run ttc run configs/wikibooks_tr.toml
```

The dump has no published checksum; the run's manifest records the SHA-256 of the copy used.
