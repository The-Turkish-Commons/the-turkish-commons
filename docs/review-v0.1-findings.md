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

Status after the third review: items 1, 2, 3, 4, 6 and 9 are done; 7 is done in the review files
sent to the reviewer but not in `ttc review-sample`; 5 and 8 are open; 10 waits for the Mevzuat run.
