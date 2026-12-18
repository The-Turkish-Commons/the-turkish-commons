# Turkish Wikisource

Turkish Wikisource (Vikikaynak) pages come from the weekly
[CirrusSearch index dump](https://dumps.wikimedia.org/other/cirrus_search_index/) of
`trwikisource` (one file, `trwikisource_content-<YYYYMMDD>-00000.json.bz2`). Like Wikipedia
(`wikipedia.md`), each page record has the page's wikitext (`source_text`) and the page as
MediaWiki rendered it, with every template expanded, on one line (`text`).

The code is `the_turkish_commons.core.wikisource` (the works list, the copyright rules and the
expansion of scanned pages) and the `wikisource` source (`the_turkish_commons.sources.wikisource`),
which runs them on a dump with `ttc run`. The text is extracted like a Wikipedia article's
(`the_turkish_commons.core.wiki_extract`), and the reading of CirrusSearch dumps is shared with the
other wikis (`the_turkish_commons.sources.cirrus`). Its records are checked against the
[input contract](wikipedia.md#input-contract) before they are read.

## Works

Wikisource holds texts whose copyright status has to be settled one work at a time: an author's
date of death, the date of first publication and whether the page is a translation all matter, and
the wiki's own templates do not always say. So nothing is kept by default. Only the works on a
reviewed list are read, and every other page of the main namespace is rejected as `not_selected`.

A listed work is kept only if all of these hold:

- **Author.** The author died in or before the last year whose works are out of copyright in the
  snapshot year: 70 years after the author's death, counted from the end of that year (FSEK
  article 27). For a 2026 snapshot that is 1955.
- **Latin script.** The work was first published in 1928 or later, so the text is not a
  transliteration of an Ottoman Turkish original made by someone else.
- **No translation.** The work is not a translation. A page whose header names a translator is
  rejected as `translation` even if the work is listed.

The list is `WORKS` in `the_turkish_commons.core.wikisource`; each entry records the author's
years, the year of first publication and what that year rests on. It was reviewed on the
2026-12-13 dump:

| Work | Author | Died | First published |
|---|---|---|---|
| Kürk Mantolu Madonna | Sabahattin Ali | 1948 | 1943 |
| Birdenbire Sönen Kandilin Hikâyesi | Sabahattin Ali | 1948 | 1935 |
| İstiklâl Harbimizin Esasları | Kâzım Karabekir | 1948 | 1951 |
| İstanbul'da Semai Kahveleri ve Meydan Şairleri | Osman Cemal Kaygılı | 1945 | 1937 |
| Aksak Timur'un Devlet Politikası | Mahmut Esat Bozkurt | 1943 | 1943 |
| Mahmut Esat Bozkurt'un Sosyalizmin ve Sosyal Mücadelelerin Tarihi kitabına yazdığı ön söz | Mahmut Esat Bozkurt | 1943 | 1941 |
| Kamâlizm | Şeref Aykut | 1939 | 1936 |
| İkinciteşrin ve Mahmut Esat Bozkurt | Cemil Bilsel | 1949 | 1944 |
| Geometri | Mustafa Kemal Atatürk | 1938 | 1937 |

Two authors are listed with all their works (`ALL_WORKS_OF`), because every page under their name
meets the rules: Orhan Veli Kanık (1914–1950, first poems 1936) and Rüştü Onur (1920–1944).

A page belongs to a work by its title up to the first `/` (`Kürk Mantolu Madonna/Ek` is part of
`Kürk Mantolu Madonna`). The author comes from the work's header template (`Eser başlığı`, its
`yazar`, `eser sahibi` or `esersahibi` parameter); it decides which works belong to the two
authors listed with all their works. A listed work or author that matches no page is reported in the log ("listed works not
found in the files of this task"), so that a misspelt entry does not go unnoticed.

Redirects and pages of other namespaces (author pages, index pages, ...) are not documents and are
only counted (`skipped_not_article`).

## Scanned pages

Many works are proofread from scans: the main page holds only a `<pages index="Kitap.pdf" ...>`
tag, and the text is on the pages of the `Sayfa` namespace (250), named `<index>/<page number>`.
For a kept work, the reader expands each `<pages>` tag with the pages of that index found in the
same dump, as ProofreadPage does:

- `from` and `to` give a range of pages; without either, all pages of the index in the dump;
- `include` adds pages (`1,3,5-7`), and alone names the pages shown; `exclude` removes pages;
- `fromsection`, `tosection` and `onlysection` cut the first, last or every page at the named
  `<section>` marks.

The header and footer of a scanned page (its `<noinclude>` parts) are dropped, and pages are
joined as paragraphs, except where a sentence goes on to the next page: a page whose last line has
four words or more and ends with a lowercase letter or a comma, followed by a page that starts in
lowercase, is joined with a space, as is a word hyphenated over the page turn with
`{{ysb}}`/`{{yss}}`. A paragraph inside a template that the page closes (`{{metin girintisi|...}}`)
is not joined, because its text would no longer line up with the search text; such page turns stay
paragraph breaks (most of the 117 left in the release are in one work). A line that starts with a
paragraph indent (`{{girinti|2}}`) right after a line of text becomes a paragraph of its own:
scanned books put each paragraph and each line of dialogue on such a line, and MediaWiki would run
them together. A tag that cannot be expanded rejects the whole work's page, with the reason
and the page or section in the rejection detail: `missing_page`, `section_not_found`,
`bad_page_list` or `no_index`. The stats count the expanded tags (`pages_expanded`).

On a work's main page (no `/` in its title), which shows the book from its first page, the cover,
title and imprint pages before the first page of text are left out (`is_front_matter`): pages of
at most 40 words with no line of 10 words or more and no shorter sentence (four words or more
ending with a full stop), such as "KÜRK MANTOLU MADONNA / Sabahattin Ali / GÜVEN BASIMEVİ —
İSTANBUL, 1943" or an empty or image-only page. A main page that shows only such pages has no
text left and is rejected as `empty_text`. A work's page that is only a list of links to its
chapters, beside its header box, is a table of contents and is rejected as `contents_page`
(`is_contents_page`); the chapters are documents of their own.

## Text

The text is extracted with Wikipedia's A+ method (`wikipedia.md`), with two Wikisource options
(`WIKISOURCE_OPTIONS`):

- **Layout templates.** Templates that only place or size text (`Orta`, `Center`, `Block center`,
  `Sola hizala`, `Smaller`, `Larger`, `Büyük`, `Küçük`, `Serif`, ...) show their text, so a
  centred heading or verse stays in the text.
- **Header and footer.** `Eser başlığı` and `Eser son` (the work's header and navigation footer)
  are cut out of the text.

Poems (`<poem>`) keep their lines; stanzas are paragraphs. A page with no text left is rejected as
`empty_text`; one that cannot be parsed, as `extraction_error`.

## Documents

`source_id = "wikisource_tr"`; `source_doc_id` is the page ID; `title` is the page title; `url`
is the page; `doc_type = "work"`; `snapshot` is the dump name (`trwikisource_content-<YYYYMMDD>`);
`fetch_date` is the date the dump file was last written; `license = "LicenseRef-Public-Domain"`,
`rights_basis = "public_domain"` (subset `pd_official`); `license_evidence` points to the works
list above; `attribution` is the author and "Wikisource contributors" with the page address. The
interim shards also keep the page revision, the author's year of death, the year of first
publication, the extraction counts and the left-out sections.

## Running

```
uv run ttc run configs/wikisource_tr.toml
```

The dump has no published checksum; the run's manifest records the SHA-256 of the copy used.
