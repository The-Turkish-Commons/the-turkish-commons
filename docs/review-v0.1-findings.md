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
