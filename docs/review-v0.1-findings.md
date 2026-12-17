# v0.1-dev review findings and plan

An external review of the v0.1-dev review samples (`review.md`) raised seven points. Each was
checked against the local v0.1-dev release (1,886,723 documents) on 2026-12-15. Counts are
documents in that release.

| Point | Holds? | What the release shows |
|---|---|---|
| Texts cut at 4,000 characters | No | The cut is in the review files only (`review.md`). The release has no cut markers; 61,263 Wikipedia articles and 297 Wikibooks pages are longer than 4,000 characters and complete. |
| Raw wikitable markup | Yes | `{\|` tables left in 1,681 Wikipedia articles (mostly local election pages) and 16 Wikibooks pages; `colspan`/`rowspan`/`style` left in table cells in about 5,600 Wikipedia articles. |
| Leftover markup | Yes | `{\displaystyle ...}` after the spaced-out formula in 1,270 Wikipedia articles; raw `{{...}}` templates (infobox leftovers) in 1,421; behaviour switches, transclusion, layout and Parsoid tags in about 3,000 Wikipedia articles and 28 Wikibooks pages; Wikibooks pagers ("Önceki 1 2 3") on 20 pages. `[değiştir]` and U+FFFD are rare (under 15 documents). |
| Duplicates | No | The repeated ids are the same document shown in two review sections (random and flagged). Release deduplication removed 16 exact copies. |
| `wrong_language` false positives | Yes | All 30 sampled flagged Tatoeba sentences and 30 sampled flagged Wiktionary entries are Turkish; the prose of 1,389 of 1,406 and 2,635 of 2,760 flagged documents is under 40 characters. On Wikipedia, 1,056 taxonomy pages with Latin name lists are flagged as `war_Latn`. |
| No personal data | Yes | Masks applied: Wikipedia 120 email, 47 phone, 4 IBAN, 1 national id; Wikibooks 11 email; Tatoeba 2 email. |
| No author field | Partly | The `attribution` field is filled for CC BY and CC BY-SA documents, but the review samples do not print it. The empty `verdict` field is meant to be filled in by the reviewer. |

## Fixed

- `min_chars` for language identification (default 40): shorter prose is identified but not
  flagged or dropped (`language.md`).
- Behaviour switches, transclusion tags, `<center>`/`<small>` and Parsoid tags are removed from
  Wikipedia and Wikibooks Markdown outside code blocks (`wikipedia.md`).

## Second review (2026-12-15)

The reviewer read the v2 review files.

- **Blank lines around code blocks lost (Wikibooks):** true in the v2 review files, but the cause was
  the script that built them, not the dataset or the extraction. All 2,394 Wikibooks pages
  re-extracted with the current code keep a blank line on both sides of every code block (205 pages
  with code). A test now covers this.
- **A short foreign text lost its flag (Tatoeba, Tatar in Cyrillic):** true. The `min_chars`
  exemption now covers Latin-script text only.
- **Remaining flags:** 6 of the 15 Tatoeba `wrong_language` samples and nearly all remaining
  Wiktionary flags are Turkish. These are flags, not drops; Wiktionary is in the plan.
- **Skip short texts only when Turkish is likely:** not adopted. Many short Turkish sentences get
  almost no Turkish probability (309 flagged Tatoeba sentences under 1%), so the script test is used
  instead.

## Third review (2026-12-15)

The reviewer read the v3 review files and listed ten points. Each was checked against the data and
the release was rebuilt as v0.1-dev3. Counts are documents with the pattern in the whole release,
outside code blocks and `$...$` math, before (v0.1-dev) and after (v0.1-dev3).

| Pattern | Wikipedia | Wikibooks |
|---|---|---|
| Raw table markup (`{\|`, `\|-`, `\|}`, `colspan=`) | 5,423 → 252 | 23 → 6 |
| `{\displaystyle` | 1,274 → 2 | 2 → 0 |
| `{{` or `}}` | 2,565 → 1 | 10 → 0 |
| `[[` or `]]` | 1,451 → 0 | 4 → 0 |
| Empty parentheses | 915 → 225 | 193 → 122 |
| `[edit]`-style links | 6 → 3 | 13 → 0 |
| Lines with `←`, `→`, "listesine dön" or a pager | 1,267 → 1,154 | 170 → 60 |
| U+FFFD | 2 → 2 | 1 → 1 |

Math is now kept once, as LaTeX in `$...$`; counted inside math, `{{` appears in 987 Wikipedia
articles and `\displaystyle` in 20, all as TeX. Of the remaining raw table markup, 168 articles have
a nested table flattened into a Markdown table cell. Of the empty parentheses, 115 are function
calls such as `wait()` and about 80 are empty cells in road lists. The U+FFFD characters are in the
source text. The remaining arrow lines are content (station lists, sound changes such as
`*el → *elig`), apart from 4 Origami pages.

- **Tables and math:** repaired as above (`wikipedia.md`). Paragraphs that are only a flattened
  table are dropped; their content is lost, not rebuilt.
- **Wiktionary conjugation pages:** 362,543 of 522,116 entries are generated inflected forms. They
  already carry `doc_type: inflected_form` and are kept, so users can filter them. Some forms are
  unusual ("atabilmeyeceksin"), but others the reviewer called wrong are valid colloquial Turkish
  ("kalmıyordular"). Language flags fell from 103 to 5 (`language.md`).
- **Language ID on prose only:** code blocks, math, table rows, and lists and headings when enough
  prose is left, are left out of the scored text. This also covers the Wikipedia taxonomy pages.
- **Tatoeba:** `min_turkish = 0.01` drops 13 sentences; all are foreign or a formula. Shorter
  sentences are still not judged.
- **Wikibooks:** 52 language-course books are tagged `language_lesson`; English pages stay flagged
  `wrong_language` instead of removed. The release has 1,711 pages: of 2,394 records in the dump, 441
  are redirects, 1 is not an article, 153 are in excluded books and 87 are empty after extraction.
- **Wikisource:** the 19 documents are the reviewed list in `core.wikisource`; the other 9,584 pages
  are left out on purpose.
- **Noncharacters** are removed in normalisation, and Wikibooks navigation lines are dropped.

Not done: Wikisource cover and imprint lines (plan item 5), the dataset card (item 8), a minimum
prose filter for Wikibooks, and OCR or NSFW checks.

## Fourth review (2026-12-16)

The reviewer read the v4 review files (both seeds and 23 tracked documents) and listed nine
priorities. Each was checked against the data. Counts are documents in the whole release with the
pattern, before (the third-review build) and after (rebuilt v0.1-dev3).

| Pattern | Wikipedia | Wikibooks |
|---|---|---|
| A table column at least 90% empty | 18,373 → 2,695 | 28 → 4 |
| HTML tags (`<font>`, `</tr>`, `<td>` ...) | 1,663 → 263 | 16 → 10 |
| Box parameter lines (`\| ad = ...`) | 227 → 137 | 1 → 1 |
| Language tags (`[en]`, `[ru]`, `[Wikidata]`) | 4,016 → 61 | 1 → 0 |
| Three or more "X v Y" match lines | 1,019 → 74 | 0 → 0 |
| `∑ ∫ √ ∞` outside `$...$` | 623 → 372 | 0 → 0 |
| A quote inside a word in a table cell (`Na'ch't`) | 244 → 207 | 18 → 3 |
| Raw table markup | 83 → 51 | 4 → 4 |
| Progress and pager lines | 67 → 67 | 27 → 2 |
| `[[` or `]]` | 0 → 1 | 0 → 2 |
| `{\displaystyle` | 20 → 27 | 0 → 0 |

- **Regressions:** bold and italic quotes are read as MediaWiki reads them, so a bold run inside a
  cell is no longer cut to `Na'ch't`; a list of lists in code (`[[Object "Camera"], [Object
  "Cube"]]`) keeps its brackets. The remaining Wikibooks `[[` are such lists (the Blender export
  script, the `InputBox` syntax); the Wikipedia one is a broken link written as `[[a][b]]`. All
  `{\displaystyle` but 4 are inside `$...$` TeX; those 4 pages have broken `<math>` in the source
  and were the same before. Brackets inside `$...$` are no longer touched (`$[[x]]$`, `$D[x[n]]$`).
- **Lost content:** a box whose template does not parse no longer takes the lead sentence on the
  same line with it; quotation and column-list templates keep their text; lines made only of
  `<math>` keep it as `$TeX$`.
- **Wikipedia leftovers:** match boxes, HTML table tags, `<includeonly>` content, language tags and
  the names of missing templates are removed, and empty columns are dropped also when they have a
  header.
- **Language flags:** Wikipedia uses `min_chars = 150`; flagged short pages were Turkish stubs.
  Wikipedia `wrong_language` went from 1,513 to 1,188 in the review sample. The two short Tatoeba
  sentences are explained in `language.md`.
- **Wiktionary:** hand-written inflection definitions count as `inflected_form` (388,665
  inflected forms, 132,666 entries), and 785 negated `-(y)Abil-` forms are rejected
  (`negated_ability_form`).
- **Wikibooks:** printable copies are excluded and progress lines, pagers and back links removed.

Not done: the Hittite and Ottoman paradigm tables that are flattened, Thaana script in the Maldivian
book, empty cells in Esperanto lessons, Wikisource cover lines (plan item 5) and the dataset card
(item 8). Declined: a flag for Tatoeba sentences under 40 characters (they are judged by score),
removing `#include` lines shown as a numbered list (MediaWiki shows them the same way), a minimum
prose filter for Wikibooks (short pages are legitimate), and `</td>` in Wikibooks HTML lessons,
which are about tags.

## Fifth review (2026-12-16)

The reviewer read the v5 review files (both seeds, 9 tracked files) and the first Mevzuat sample,
and listed eight priorities. Each was checked against the data. Counts are documents in the whole
release with the pattern, before (the fourth-review build) and after (rebuilt v0.1-dev3), outside
code blocks and `$...$` TeX.

| Pattern | Wikipedia | Wikibooks |
|---|---|---|
| Unbalanced `''` quote markup | 1,872 → 30 | 8 → 2 |
| Cell attributes as text (`colspan=2 align=center`) | 1,552 → 123 | 11 → 5 |
| HTML list items (`<li>`, `<ol start=...>`) | 100 → 1 | 2 → 0 |
| Raw table markup in a paragraph | 51 → 51 | 4 → 4 |
| Breadcrumb lines (`< ... listesine dön`) | 3 → 3 | 95 → 0 |
| Lines that are only `()` | | 57 → 0 |

- **Regressions:** the "< Yemek listesine dön" lines and the "()" line are gone. Language tags
  are removed only after a Latin-script word, so the `[d]` and `[ja]` sounds in the Indonesian and
  Abkhaz alphabet tables stay, and the Korean letter names (Giyôg, Niın, ...) are back.
- **Election pages:** colour columns are dropped and their header moved to the next column,
  `yüzde`/`percentage` show the share, attributes written before a cell's text are read as
  attributes, and collapsible lists show their items. Rows opened by a template now survive a
  blank line inside a cell's template: the 81 "...'da 2023 Türkiye cumhurbaşkanlığı ve genel
  seçimleri" articles all have their results tables (46 before; the others stopped after the first
  row, in every earlier build).
- **Formulas:** the flattened copy left between and after formula lines is cut (Matematiksel
  seriler listesi, Poligama fonksiyonu once).
- **Leftovers:** unbalanced quotes are read as MediaWiki reads them in body text too, HTML list
  items become list lines (in a table cell they are joined with `; `), maintenance banners and
  cell-attribute lines are removed, `|-6|` is no longer read as a table row, and layout tables
  that hold lists become lists.
- **Mevzuat:** see `mevzuat.md`. Tables are markdown tables, footnote marks are `[n]`, the title is
  written once as a heading, index lines of older communiqués are removed, and PDFs with a garbled
  text layer (15), with other documents' text (2) or with no body (no_body, 89) are rejected. The
  release has 14,458 Mevzuat documents (14,602 before); titles are on one line.
- **Wikisource (plan item 5):** cover, title and imprint pages before the text are left out, and
  pages that only list their chapters are rejected as `contents_page` (19 → 17 documents).
- **Dataset card (plan item 8):** rows for Wikibooks and Wikisource, and word counts per subset
  and source. Token counts wait for the tokenizer.

Not done: the Hittite and Ottoman paradigm tables, Thaana script in the Maldivian book, empty
cells in Esperanto lessons, the "Dinle" column in English/Alphabet, the Behemoth list cell, the
Origami pager, the Korean Hangul list and Kanlıkça. Declined: keeping match boxes without scores
as "Home – Away" lines (2008 Avrupa Futbol Şampiyonası elemeleri A Grubu), which say nothing the
standings table does not. The 51 raw tables are opened in the middle of
a paragraph (`... metin {| class=...`), which MediaWiki also shows as text. The 30 unbalanced
quotes are in the source.

## Sixth review (2026-12-16)

The reviewer read the v6 review files and listed findings for each source. Each was checked
against the data. Mevzuat counts are documents among the 14,539 downloaded, before and after
(converted with the old and the new code).

| Pattern (Mevzuat) | Before | After |
|---|---|---|
| Unit superscript read as a footnote (`m[2]`, `cm[3]`, `cm[4]`, `E[2]PROM`) | 160 | 7 (real footnotes) |
| Link-only lines ("... tıklayınız") | 2,578 | 6 (with text after the link) |
| Lines of underscores | 1,240 | 0 |
| Footnote mark glued to the next word (`[2]Madde`) | 620 | 0 |
| Degree read as a footnote (`[0]C`) | 12 | 0 |
| Documents with a markdown table | 5,414 | 5,614 |

- **Mevzuat tables:** cells that span rows keep their columns (the Official Gazette history
  table, the Sosyal Yardımlaşma table), heading rows with spans become one header row (Motorlu
  Taşıtlar table I), empty numbered form rows are dropped, and rows of cells that list varieties
  become tables (Tohumculuk). Identity blocks (Kurum | value) stay lines.
- **Wikibooks:** arrow page bars are removed, and 214 pages with no prose (contents pages such as
  ASP.NET Core 5, SQL/Tüm Komutlar/B, Kanlıkça/Giriş) are rejected as `no_prose`. Ingredient-only
  recipes go with them. Short glossaries with five or more word pairs stay. Book front pages
  whose only table is an info box (Sırpça, Çağdaş Yunanca) and short contents pages named
  `…/İçerik` or `…/İçindekiler` (the C++ chapter lists) are rejected too, 13 more pages.
- **Wikipedia election tables:** the voter and ballot box counts are one line before the table,
  "Sonuçlar" a line, the two heading rows one header row, and "Kaynak: YerelNET", "Seçilen
  Başkan: ..." lines after it. On 6,000 articles with tables, 991 changed, nearly all in their
  header rows or in title rows that became lines.
- **Wikipedia numbered lists:** an `<ol start=N>` list that is never closed keeps its numbers
  (2006 Wimbledon seeds 17 to 32). On 461 pages with HTML lists, 37 changed, all such lists, with
  no word lost.

Not done: letter-spaced words in older Mevzuat texts (52 documents; see `mevzuat.md`); Python
examples written as preformatted lines rather than a code block (Python değişkenleri), whose
`>>>` lines are cut at word boundaries; "'The `burbs" (Rick Ducommun), which is in the source.

## Eighth review (2026-12-17)

The reviewer read the v8 review files: 217 of 227 randomly drawn records were fine, and no
finding blocks v0.1. Each finding was checked against the data.

- **Wikibooks lists of names:** a page that is only list items, none a sentence, at most half
  longer than six words and with fewer than five glossary lines, is rejected as `no_prose` at
  any length, except in language courses. 23 of 1,486 pages go: the Blender 3D: Noob to Pro
  contents pages (İleri seviye modelleme, İleri seviye örnekler, Karışık örnekler, Diğerleri,
  Başlangıç örnekleri), SQL command lists, Yemek:Çorbalar, the book front pages of Gambas,
  Biyokimya and ASP.NET Core 6, and eight empty Perl PDG chapter pages.
- **Mevzuat unit suffixes:** "cm³ e kadar" was not made by the footnote spacing rule, as the
  reviewer thought: the pages write "cm<sup>3 </sup>e kadar", with the space inside the
  superscript, which the parser keeps since the sixth fixes ("cm<sup>3 </sup>ve"). A case suffix
  after a unit is now joined to it: 278 places in 51 documents ("cm³e kadar" 232, "m²den" 19,
  "m²ye" 8, "km²lik" 8, ...). "m² ve", "m² veya" and "m² de olsa" keep their space.
- **Preformatted lines:** the "*" of a preformatted list line (" * Fiil kökü") ended the line
  above (Korece/Saygı Seviyeleri/.../Saygılı Düzey: "-아요 *"). A line now starts at its own lead
  symbols. 35 Wikibooks pages change, mostly code written as preformatted lines (Ruby and MATLAB
  `>>` prompts, C and Perl comments, HTML tags) whose lines now start where the source starts them.
  110 Wikipedia articles change the same way: tree drawings (Kangurugiller), arrow chains
  (Eğitim) and bullets (François de Sales) now start their own lines; no article is added or lost.

The release now has 1,900,128 documents (Wikibooks 1,463).

Not done, as agreed: the 2023 election tables and the match box (template rules), LaTeX pages,
Ön-Türkçe/Söz dağarcığı tablosu, Azerice/Dil bilgisi headers, annex tables, C++/B2 and other
code outside fences, Hititçe/-hi çekimi.

## Plan, in order

1. Convert or drop raw `{|` tables, and remove `colspan`/`rowspan`/`style` attributes left in
   table cells.
2. Keep one form of math: drop the `{\displaystyle ...}` copy after the spaced-out formula, or
   keep the LaTeX and drop the spaced-out form.
3. Remove raw template leftovers (`{{... bilgi kutusu`) that reach the text.
4. Decide on Wikipedia taxonomy pages flagged `war_Latn`: keep with the flag, or score only the
   Turkish prose around the name lists.
5. Wikisource: separate the scan header and cover or imprint lines from the text, and leave out
   pages that are only a title or a table of contents.
6. Wikibooks: remove pagers and `[değiştir]` edit links.
7. Print `attribution` in the review samples.
8. Dataset card: name, link and license rows for Wikibooks and Wikisource, and token counts.
9. Wiktionary: identify the language from definition lines only, or turn language flags off for
   this source (54 entries are still flagged, mostly Turkish).
10. Rebuild the release after these fixes and the Mevzuat run, and redo the review samples.

Status after the fifth review: items 1 to 6, 9 and 10 are done; 7 is done in the review files
sent to the reviewer but not in `ttc review-sample`; 8 is done except token counts, which wait for
the tokenizer. The release has 1,900,372 documents and about 212 million words.
