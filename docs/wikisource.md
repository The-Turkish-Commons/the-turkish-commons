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

- **Term.** The term has ended in the snapshot year: 70 years counted from the end of the year
  of the author's death (FSEK article 27), or of the first publication if the work was published
  after the author's death. Article 27/2 counts the term of such a work from the death, and
  article 26 starts no term before publication; the later of the two years is the cautious
  reading (`term_start`). For a 2026 snapshot that year is 1955 or earlier.
- **Latin script.** The work was first published in 1928 or later, so the text is not a
  transliteration of an Ottoman Turkish original made by someone else.
- **No translation.** The work is not a translation. A page whose header names a translator is
  rejected as `translation` even if the work is listed.
- **The author's text.** A work proofread from a scan was transcribed from the edition that the
  scan's index page (`Dizin`) names with its year and publisher, or, where the index page names
  none, that the scan itself shows on its title page or page headers. That edition must be the first
  edition or one printed in the author's lifetime, since a later edition can carry an editor's
  changes (notes, modernized spelling or wording), which are not in the public domain. A work
  transcribed from a later edition is held: its pages are rejected as `later_edition`, with the
  edition in the detail, until the edition is checked against the author's text.

The list is `WORKS` in `the_turkish_commons.core.wikisource`; each entry records the author's
years, the year of first publication, what that year rests on and the edition of the scan. It was
reviewed on the 2026-12-13 dump:

| Work | Author | Died | First published | Edition of the scan |
|---|---|---|---|---|
| Kürk Mantolu Madonna | Sabahattin Ali | 1948 | 1943 | Remzi Kitabevi, 1943 |
| Birdenbire Sönen Kandilin Hikâyesi | Sabahattin Ali | 1948 | 1931 | Atsız Mecmua, no. 1, 1931 (the scan's page headers; the first publication) |
| İstiklâl Harbimizin Esasları | Kâzım Karabekir | 1948 | 1951 | Sinan Yayınları, 1951 (the first edition) |
| İstanbul'da Semai Kahveleri ve Meydan Şairleri | Osman Cemal Kaygılı | 1945 | 1937 | Merkez Kitapçılık, 2007: **held** (`later_edition`) |
| Aksak Timur'un Devlet Politikası | Mahmut Esat Bozkurt | 1943 | 1943 | no scan |
| Mahmut Esat Bozkurt'un Sosyalizmin ve Sosyal Mücadelelerin Tarihi kitabına yazdığı ön söz | Mahmut Esat Bozkurt | 1943 | 1941 | no scan |
| Kamâlizm | Şeref Aykut | 1939 | 1936 | Muallim Ahmet Halit Kitap Evi, 1936 (the scan's title page) |
| İkinciteşrin ve Mahmut Esat Bozkurt | Cemil Bilsel | 1949 | 1944 | Ankara Üniversitesi Hukuk Fakültesi Dergisi, 1944 |
| Geometri | Mustafa Kemal Atatürk | 1938 | 1937 | no scan |

The index pages of Kamâlizm and Birdenbire Sönen Kandilin Hikâyesi name no edition; the scans
do, and both were printed in the author's lifetime. The Kamâlizm scan's title page reads
"İstanbul, Muallim Ahmet Halit Kitap Evi, 1936" (the preface is dated November 1935; the author
died in 1939). The Birdenbire Sönen Kandilin Hikâyesi scan's page headers read "Atsız Mecmua,
Sayı: 1": the story was printed in the first issue of that magazine in 1931, four years before it
was collected in Değirmen (1935). The scan covers a poem by Nihal Atsız (still in copyright)
printed on the same pages; the transcription, and so the text, holds only the story.

Two authors are listed with all their works (`ALL_WORKS_OF`), because every page under their name
meets the rules: Orhan Veli Kanık (1914–1950, first poems 1936) and Rüştü Onur (1920–1944).
Such an entry vouches for the author, not for a scan: a page of theirs that shows a scan is
rejected as `scan_not_reviewed`, with the index files in the detail, until the work has an entry
of its own in `WORKS`. A scan can be a later edition, or print a work first published after the
author's death, which counts its term from that publication. The magazine scan behind Orhan Veli
Kanık's "Bayrak" says the poem was found in his handwriting and, it believes, never published
before. On the 2026-12-13 dump 13 pages are held this way: "Bayrak" and "Orhan Veli" (both
from `Papirüs dergisinden Orhan Veli şiirleri.pdf`) and "İstanbul'u Dinliyorum", whose index
pages name no year, and 10 pages that show a single image with the parser-function form of the
tag (see Text below): 9 of Orhan Veli Kanık's poems and his article Ezan Üstüne.

A page belongs to a work by its title up to the first `/` (`Kürk Mantolu Madonna/Ek` is part of
`Kürk Mantolu Madonna`). The author comes from the work's header template (`Eser başlığı` or
`Eser`, its `yazar`, `eser sahibi` or `esersahibi` parameter); it decides which works belong to
the two authors listed with all their works. Both header templates are in use: `{{eser}}` heads
990 pages of the 2026-12-13 dump, Orhan Veli Kanık's poems among them. A translator is read from
`çevirmen`, `çeviren`, `tercüme`, `mütercim` or `bağsızçevirmen`. A listed work or author that
matches no page is reported in the log ("listed works not found in the files of this task"), so
that a misspelt entry does not go unnoticed.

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

The text is extracted with Wikipedia's A+ method (`wikipedia.md`), with four Wikisource options
(`WIKISOURCE_OPTIONS`):

- **Layout templates.** Templates that only place, size or style text show their text, so a
  centred heading, a right-aligned dateline or signature and an indented passage stay in the
  text: `Orta`, `Center`, `Block center`, `Sola hizala`, `Sağa hizala`, `Right`,
  `Sağda yüzen metin`, the size templates (`Smaller` to `Xxxx-larger`, `Büyük`, `Küçük`),
  `Kısa-büyük harfler`, `Paragraf başı büyük harf`, `El Yazısı` and `Serif` show their first
  parameter; `Metin girintisi` (`{{metin girintisi|1em|...}}`) shows its second, after the
  indent.
- **Columns.** `Rh`, `RunningHeader` and `Rh/5` set out one line in columns (telegram headers,
  rows of signatures); they show all their columns, left to right.
- **Spacers.** `Gap` and `Bb` only add blank space (an empty `<span>`), so the search text runs
  the words on either side together (`Ali{{gap|3em}}Fuat` is `AliFuat` there). They leave
  nothing, so the line is found in the search text; read as a template, they hid such lines
  from it, and the text around them came out twice (once from each text). The run-together
  words stay as the search text has them (`KumandanıKâzım`): 58 gaps in İstiklâl Harbimizin
  Esasları on the 2026-12-13 dump.
- **Header and footer.** `Eser başlığı`, `Eser` and `Eser son` (the work's header and navigation
  footer) are cut out of the text.

Footnotes (`<ref>`) are left out, as in Wikipedia: a transcription's footnote may be the
author's, the edition's editor's or a Wikisource contributor's, and only the author's text is
in the public domain. On the 2026-12-13 dump this leaves out the notes of 3 kept documents
(the two chapters of Aksak Timur'un Devlet Politikası and İstiklâl Harbimizin Esasları).

Poems (`<poem>`) keep their lines; stanzas are paragraphs. A page with no text left is rejected as
`empty_text`; one that cannot be parsed, as `extraction_error`. The scan tag can also be written
as a parser function, `{{#tag:pages||index=...|from=...|to=...}}`; it is read as the
`<pages>` tag it stands for (`tag_pages_as_tags`), both to find the scans a page shows and to put
their text in place. An index that is a single image (`Ahmetler.png`) has one page with no
number, which the reader does not read yet; on the 2026-12-13 dump every listed page that shows
such an image is held as `scan_not_reviewed` (above), so nothing is lost.

On the 2026-12-13 dump the reader keeps 147 pages (734,561 characters): 11 pages of the listed
works (İstanbul'da Semai Kahveleri ve Meydan Şairleri is held), 132 of Orhan Veli Kanık's poems
and 4 of Rüştü Onur's.

## Documents

`source_id = "wikisource_tr"`; `source_doc_id` is the page ID; `title` is the page title; `url`
is the page; `doc_type = "work"`; `snapshot` is the dump name (`trwikisource_content-<YYYYMMDD>`);
`fetch_date` is the date the dump file was last written; `license = "LicenseRef-Public-Domain"`,
`rights_basis = "public_domain"` (subset `pd_official`); `license_evidence` points to the works
list above, so there is no web page to copy and `license_snapshot_sha256` is null
(`provenance.md`); `content_sha256` is the SHA-256 of the wikitext the text was extracted from,
with the scan pages it transcludes put in place; `attribution` is the author and "Wikisource
contributors" with the page address. The interim shards also keep the page revision, the author's
year of death, the year of first publication, the extraction counts and the left-out sections.

## Running

```
uv run ttc run configs/wikisource_tr.toml
```

The dump has no published checksum; the run's manifest records the SHA-256 of the copy used.
