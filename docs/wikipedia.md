# Turkish Wikipedia

Turkish Wikipedia articles come from the weekly
[CirrusSearch index dumps](https://dumps.wikimedia.org/other/cirrus_search_index/). Each record of
a page has, among other fields:

- `text`: the article text with its templates expanded, so dates, units, names and numbers
  produced by templates are there. It has no paragraph breaks or headings, and the reference
  lists are at its end;
- `source_text`: the page's wikitext, which has the structure but not the template output;
- `category` and `wikibase_item` (the Wikidata item), used for the exclusion rules.

The code is in `the_turkish_commons.core`: `wikitext` (structure), `wiki_extract` (extraction),
`wikitable` (tables) and `wikipedia` (exclusion rules). The `wikipedia` source (`the_turkish_commons.sources.wikipedia`)
runs them on a dump with `ttc run`; reading the dump files is shared with other wikis
(`the_turkish_commons.sources.cirrus`).

## Input contract

The dump format is not under our control. If a field were renamed or its type changed, the reader
would not fail: a renamed `page_type` would make every page a redirect, a renamed `text` every
page empty, a renamed `category` would turn off the living-person rule, and a run could end with
no documents and no error. So every Cirrus reader (`CirrusDumpReader` and the Wikisource reader)
checks each record against the fields it reads before it reads them:

| Records | Fields (type) |
| --- | --- |
| every page record | `page_type` (string) |
| primary pages | `namespace` (integer), `content_model` (string) |
| pages that are read | `title`, `text`, `source_text` (strings), `page_id`, `version` (integers) |
| Wikipedia pages that are read | also `category` (list) |
| Wikibooks pages that are read | also `namespace_text` (string), `template` (list) |

`wikibase_item` is not required: a page with no Wikidata item has none. A record that breaks the
contract is not read; it is counted as `contract_violation` and `contract_violation_<field>`, and
the first five are named (line number, counted from 1 as in an editor or `sed -n`, and fields)
in a warning at the end of the dump file, or in the error. The run stops with an error when:

- more than 0.1% of a dump file's page records break the contract
  (`MAX_CONTRACT_VIOLATION_RATE`);
- the first 100 page records of a file all break it (it stops there, without reading the rest);
- a file has page records but no primary page (`page_type` values changed).

The contract is in `the_turkish_commons.sources.cirrus` (`PAGE_FIELDS`, `PRIMARY_FIELDS`,
`CONTENT_FIELDS` and each reader's `content_fields`). After the check the readers read these
fields directly, not with defaults.

## Extraction ("A+")

The article text is the search text (`text`, "A") cut along the wikitext structure
(`source_text`, "B"). Using A keeps the template output that a wikitext-only extraction loses;
using B gives back paragraphs, list items and headings.

1. **Structure.** The wikitext is split into sections at heading lines before it is parsed, so an
   unclosed `''` cannot swallow the headings after it. Each section is parsed with
   mwparserfromhell into lines: a paragraph (its wrapped lines joined) or a list item. Templates,
   and tags that render to text (`<math>`, `<chem>`, ...), leave a mark in the line's tokens,
   because A has output there that B does not. A template on a line of its own (an infobox, a
   quote or rating box) ends the paragraph. References, comments, files, categories and
   interlanguage links are removed. A `<br>` is a space, and so is an unclosed `<p>` or `</p>`,
   which mwparserfromhell leaves as text (`Erzurum<p>20/6/335`); at the start of a line it is
   left out, since a line that starts with a space is preformatted text. Tables and code blocks
   are converted where they are (see Tables and Code below). Comments and heading lines inside
   code and `<nowiki>` are kept as text.
2. **Left-out sections.** Sections with these headings are left out with their subsections:
   Kaynakça, Kaynaklar, Kaynak, Ek kaynaklar, Genel kaynaklar, Notlar, Not, Not listesi,
   Dipnotlar, Dipnot, Dış bağlantılar, Dış bağlantı, Bağlantılar, Ayrıca bakınız, Ayrıca bakın,
   Ayrıca, Konuyla ilgili yayınlar, Bibliyografya, Bibliyografi, Literatür, Ek okuma,
   İleri okuma, Kaynakça ve notlar, Notlar ve kaynakça, Notlar ve kaynaklar, Galeri,
   Fotoğraf galerisi. Matching ignores case (with Turkish İ/i and I/ı) and punctuation. Content
   sections such as "Eserleri" (works) are kept. Galleries are left out wherever they are.
3. **Locating lines.** Each B line is located in A with anchors of up to four words, starting
   after the previous located line. Anchors never cross a template mark, so a word repeated in
   template output cannot pull the anchor to the wrong place. A line not found within 400 words is
   looked up once more with an anchor that occurs only once in the rest of A, because template
   output (such as a long generated list) can push it further.
4. **A text between located lines:**
   - spanning a left-out section or gallery: cut;
   - at most 12 words: attached to the neighbouring line if there is evidence that it belongs to
     it (no space between them, or the line starts or ends with a template there), otherwise
     dropped. A rating box title, for example, is not glued to the next paragraph;
   - longer: kept as a block of its own, usually template output.

   A gap with no words that closes a bracket the line opened, after a space (`(Benim adım ...)`,
   `[ el barco ]`), stays with the line when the line's own wikitext ends with the same
   characters. The line's words do not reach it, and without this the bracket was lost.
   The same holds for line-end marks after a space (`cd ..`, `(d. ?)`, `!`): kept when the
   line's own wikitext ends with them.
5. **A text after the last located line** (reference and link lists) is cut, after the same
   check for a closing bracket of the last line.
6. **Lines not found in A** keep their own wikitext rendering, so that no content is lost
   silently. The exception is a line all of whose words are in the block kept for the same gap.
7. Tables keep their place in the text. A has no tables, so they are not located there.
8. Code blocks keep their place too, rendered from the wikitext. A has their code flattened into
   running text: it is located like a line (its words as anchors) and replaced by the block. A
   text spanning a code block that is not located is cut.
9. Headings with nothing under them are removed.

The output is Markdown: `##` for top-level section headings (wikitext `==`), `###` below them,
`-` for bullet items, `1.` for numbered items, Markdown tables and blank lines between blocks. The article
title is not part of the text. It is in the `title` field, and `# <title>` is prefixed to the
text when a release is exported.

Outside code blocks, the Markdown output leaves out markup that both texts can carry through:
behaviour switches such as `__NOTOC__` and `__İÇİNDEKİLER__` (a line that held only a switch is
removed), `<noinclude>`, `<includeonly>`, `<onlyinclude>`, `<center>` and `<small>` tags, and
Parsoid tags with an `mw` id (`<i id="mwAB">metin</i>` becomes `metin`, and a `<br id="mw…">` is
removed). Blank lines around code blocks are kept. In the v0.1-dev release
about 3,000 Wikipedia articles and 28 Wikibooks pages had at least one of these.

Wikipedia articles and Wikibooks pages are then cleaned once more (`clean_article_text` in
`the_turkish_commons.core.wikipedia`), outside code blocks:

- inline maintenance tags that templates show in the search text are removed
  (`[kaynak belirtilmeli]`, `[kim?]`, `[ne zaman?]`, `[sayfa belirt]`, ... from a fixed list;
  editorial brackets in quotations such as `[sic]` stay);
- error messages that MediaWiki rendered into the page are removed (`Kaynak hatası: ... (Bkz:
  Kaynak gösterme)`, `Lua hatası ...`), as is a chat tool's citation marker pasted into an article;
- outside tables, a full stop that glues two sentences gets a space (`etmişlerdir.Vokalde` becomes
  `etmişlerdir. Vokalde`) when a lowercase word of three letters or more is followed by a
  capitalised word; domain names, code tokens and a few abbreviations (`Bölg.Lig`) are left alone,
  and so is a capitalised word before the full stop, which is a name space (`System.Data`), an
  abbreviation (`Kdz.Ereğli`) or a name (`India.Arie`), not the end of a sentence. The common
  two-letter and one-letter sentence starts `Bu`, `Şu`, `Ne`, `En` and `O` count as capitalised
  words (`verin.Bu` becomes `verin. Bu`), and a word followed by a bracket that closes on the
  same line and ends with `;` is a method call in code (`sonuc.Yazdir ();`) and stays as it is.
  A bracket that only explains the next word still starts a sentence (`ödemiştir.Galatasaray
  (futbol takımı)` becomes `ödemiştir. Galatasaray (futbol takımı)`). Wikisource gets this rule alone;
- the sort key that the "as of" template hides next to its date is removed (`Ocak 2017 (2017-01)
  itibarıyla` becomes `Ocak 2017 itibarıyla`, about 220 in the release before this step);
- the axis label `Kişi` that a population chart leaves on a line of its own, after the sentence
  that introduces the chart ("... şu gösterimde görülebilir:"), is removed (about 230 lines).

In the release before this step, about 14,300 maintenance tags, 92 error messages and 16,400 glued
sentences were found in 15,974 articles.

The search text writes a superscript as plain digits (`10<sup>−14</sup> bar` is `10−14 bar`,
`km<sup>2</sup>` is `km2`). `restore_superscripts` puts numeric superscripts back
(`10⁻¹⁴ bar`, `km²`) for Wikipedia and Wikibooks: each `<sup>` with a number of up to three
digits and an optional sign is looked for in the text in order, with the word before it and the
start of the word after it, so a number that only reads the same elsewhere (`106 kişi`) is left
alone. Formulas (`$…$`) and code are never touched, and after a number (`10<sup>9</sup>`) the
characters on both sides must also be the ones around the superscript in the wikitext (or a space
or a cell border where the wikitext has markup), so that `\frac{1}{32}` or a score of `63` in a
table does not become `3²` or `6³`. Markup the page does not show counts as markup there: the
start of an external link's label, a named template parameter (`{{math|1=…}}`), the tags of a
superscript inside another, and a tag after a power of ten (`10<sup>−6</sup><ref>`). A number
that goes on after a separator (`268,435,456`) is never raised. Superscripts with letters (`2<sup>XLEN</sup>`) and subscripts
(`H<sub>2</sub>O`) stay as plain text.

Each extraction also reports how many lines were located, how many lines and characters came
from the wikitext alone, how much A text was kept as separate blocks, attached, dropped or cut,
and which sections were left out. Because A has no section boundaries, the cut text is counted
per article, not per section.

### Pilot

The method was chosen after a review of 30 articles in four versions (A alone, B alone, A+ and
FineWiki), and measured on 1,000 articles from the first 30 MB of the first file of the
2026-12-13 index dump. The
code here reproduces the pilot's final version (v3) on those 1,000 articles: the same lines are
located (9,565 of 9,921). Apart from Markdown list and heading markers, 999 articles have the
same words. In the remaining one, two words that the pilot added twice now appear once. On the
same 1,000 articles, extraction took 1.3 ms per article (median) and at most 55 ms on one core.

### Tables

The search text has no tables (CirrusSearch keeps their text, flattened, in a separate field), so
tables are converted from the wikitext (`the_turkish_commons.core.wikitable`):

- The first row is the Markdown header row. A caption (`|+`) is a line of its own above the table.
- A cell that spans rows is repeated in each of them; one that spans columns leaves the other
  columns empty. Spans are capped at 50.
- Cells are rendered from their wikitext: links to their text, tags to their contents; references,
  comments, files, categories and nested tables are removed; `|` in a cell is escaped. A
  template's text is set off by spaces, but not before a following `,` `;` `:` `.` `!` `?` `)` `]`.
- in table cells, a tag the page hides (`style="display:none"`, `class="sortkey"`) is dropped:
  such tags hold sort keys (`<span style="display:none">01.0</span>`) that otherwise read as part of
  the cell's text.
- MediaWiki does not expand templates here, so the visible output of the templates found most
  often in Turkish Wikipedia table cells is reproduced (`TEMPLATES`): dates (`dts`, `stit`), ages in
  years and days (`ayd`), sortable names (`ad sırala`, `sortname`), text wrappers (`küçük`,
  `ortala`, `nowrap`, `kısaltma`, `dil`, ...), flags with a country name (`bayrak`, `bayrakülke`),
  measurements without the conversion (`convert`, `dönüştürme`), fixed texts (`n/a`, `adaylık`,
  `kazandı`, `·`, `!`), transcriptions (`ufa`, its first value), German text in Wikibooks language courses (`de`), and icons or notes without text (`bayraksimge`, `efn`). Other templates
  are removed.
- A table with a single cell is a layout box: its text becomes a paragraph.
- Columns that are empty in every row are dropped, also when they have a header (with at least two
  data rows), and a cell whose text is only attributes
  (`style=...`, often left by a template such as `{{oBoş}}`) is read as attributes with an empty
  cell.
- Some tables are not written as plain `{| ... |}` blocks, and are repaired before parsing:
  `{{!}}` and `{{!!}}` outside templates stand for `|` and `||`; a table indented with `:` loses
  its indent; rows (`|-`, `|`, `!`) with no opening `{|` above them, as when a template such as
  `{{Seçim tablosu}}` opens the table, are wrapped in one; a stray `|}` is dropped; and a section
  heading inside a table does not split it. On the 2026-12-15 review these were the cause of the
  raw table markup left in about 5,400 articles, most of them local election results. Such
  wrapped rows end at a heading, a template line or a blank line, but not inside a template that
  spans several lines in a cell (a blank line inside `{{Daraltılabilir liste}}` used to cut the
  results table of the 2023 provincial election articles after its first row).
- IPA templates (`IPA`, `IPA link`, `IPAslink`, `IPAblink`) show their symbols.
- Percentage templates (`yüzde`, `percentage`) show the percentage in Turkish form (`%36,80`).
- Collapsible lists (`Daraltılabilir liste`, `Collapsible list`) show their items joined with
  semicolons, without the title.
- A cell written with its attributes and no `|` before its text (`|colspan=2 align=center
  {{N/A|...}}`) takes the span and keeps only the text.
- A column whose only text is in cells that span from it into the next columns (a colour column
  beside the party name in election tables) is dropped, and the text moves to the first column it
  spans that is kept; a header row is not counted when the table has three or more rows.
- A table of one row whose cells are lists of two or more items is a layout table: its cells
  become lists, one after another, each after the text that comes before its list in the cell
  (a label such as "Şehirler" or "Beldeler"). That text is kept only when it reads as a label:
  one line of at most 80 characters with no table or template markup left in it and no stub
  notice; otherwise the list stands alone, as before.
- Heading rows (two or three rows of header cells at the top, the first with a span) are one
  header row: "Adaylık" over "Parti" reads "Adaylık Parti", and a cell that spans both rows is
  named once. A one-cell row such as "Dünya Şampiyonası" ends the heading.
- A header cell across the whole table above a header row ("Japonya" over "Yıl | Maç | Gol") is a
  line of its own above the table. Above data rows (village population tables), it stays the
  header row.
- Rows of cells above the heading row (the voter and ballot box counts of election tables) are
  lines before the table; two rows of labels and values read "Toplam seçmen sayısı: 9.525;
  Toplam sandık sayısı: 36", and a one-cell heading row between them and the heading ("Sonuçlar")
  is a line too. Rows at the end with one cell across the table that is a labelled note
  ("Kaynak: YerelNET", "Seçilen Başkan: ...") are lines after it. Empty rows at the top (a colour
  bar) are dropped.
- A row start is `|-` or `|+` not followed by a digit, so a formula such as `|-6|=6` at the start
  of a line is not read as table markup.

**Math.** A `<math>` formula is shown by Wikipedia as MathML symbols followed by its TeX source
(`{\displaystyle ...}`), and both reach the search text. The TeX is kept as `$tex$` and the
spaced-out symbols before it are removed (`latex_math`).

**Other leftovers.** Edit markers (`[edit]`, `[değiştir]`, `[düzenle]`, `[kaynağı değiştir]`),
navigation-box lines with edit addresses, the text of wiki links left in brackets by source typos
(`[[...]]`), links to a Wikibooks shelf (`Kitaplık:`), Wikibooks navigation lines ("Yemek listesine
dön", "Önceki ders -- Sonraki ders", "Önceki 1 2 3 Sonraki"), and empty parentheses left where an
image or a template stood (`Divehi ()`) are removed. Brackets inside `$...$` math are left alone,
and so is a line whose brackets are a list of lists (`[[1, 2], [3, 4]]`, sibling lists with only
separators between them); a link inside brackets (`[[[Arapça]]: ...]`) is not such a list.

**Quotes, HTML cells and boxes.** Bold and italic quotes are removed as MediaWiki reads them
(`strip_quotes`), so an apostrophe among them stays (`''Armada'''nın` → `Armada'nın`), in table cells
and in text, but not inside formulas and code. HTML `<tr>`, `<td>` and `<th>` tags inside a
wikitext table become table rows and cells. `<includeonly>` content is removed before parsing.
Language tags after a name (`[en]`, `[Wikidata]`), the name of a template that does not exist
(left in A as a red link), and the text of match boxes ("X v Y" with no score) are removed. Lines
of a box's parameters (`| altyazı = …`) that reach the text because the box does not parse are
dropped; the text after them on the same line (often the lead sentence) is kept. Lines made only
of `<math>` formulas are kept as `$TeX$` where A has them only as flattened symbols; the
flattened symbols in A between such lines, and after a formula line that goes on with words
("... olarak verilir."), are cut, so the formula is written once. Quotation
and column-list templates keep their text as a paragraph or list of its own. Quotes left in the
text outside `$...$` math stand for an apostrophe inside a word (`Babil''e` → `Babil'e`), for
quotation marks around words (`''The Experts''` → `"The Experts"`) and for nothing alone. HTML
list items become `- ` items, except in a list opened with `<ol start="17">` and never closed
(the seed lists of tennis draws), whose items keep their numbers from 17 on, and items inside a table cell are
joined with semicolons (`| <li>GSM <li>GPRS |` → `| GSM; GPRS |`). Cell attributes between
pipes of a table that did not parse (`|valign="top"|`, `width=35px\|Maçlar`) are removed, a line
left with only pipes or empty parentheses is dropped, and two maintenance
banners that reach the text ("Bu sayfa Vikikitap'a taşınmaya adaydır. ...", "Bu sayfada devam eden
bir çalışma vardır. ...") are removed. Language tags are removed only after a Latin-script word,
so "Д д [d]" and a cell "| [d] |" (sounds) stay.

**Broken templates.** A template whose wikitext is wrong (an unclosed infobox, a parameter
without a value, a stray `}}`) is shown by Wikipedia as text and reaches the search text. Outside
`$...$` math, a closed template with named parameters or none is removed, one with only unnamed
parameters is replaced by their text (`{{küçük|metin}}` → `metin`), an unset parameter
(`{{{3}}}`) is removed, and an unclosed template with named parameters is removed with the rest of
its paragraph (in a table, only its `{{name|`). Stray `[[` and `]]` are removed too.

**Flattened tables.** A table that cannot be parsed from the wikitext (most often a layout table
around other tables, or rows with markup that the parser cannot follow) can reach the text with
its markup run together on one line (`{| class="wikitable"!Ad!Yıl |-...`). Such paragraphs,
starting with table markup, are dropped: they read neither as a table nor as prose. Before that,
quotes are removed from table lines (an unbalanced `''` took the rest of a table into one cell)
and an attribute left open (`width=" |`) is closed.

Measured on the same pilot sample, on the articles whose revision is the same in FineWiki (which
renders tables from HTML): where the tables of an article correspond one to one (86 tables in 79
articles), FineWiki's table words missing from ours are 0.6% per table on average (1.1% without the
template resolvers; median 0). Before counting, cells that FineWiki repeats across spanned columns
are counted once. Most of the rest is one table's math formatting (`\displaystyle`). Over all 88
articles with tables on both sides, the average is 6.7% per article, but 29.4% of FineWiki's
table words: whole tables that templates generate are not in the wikitext at all (election
results, population tables, league standings).

### Code and preformatted text

Code blocks (`<syntaxhighlight>`, `<source>` and `<pre>`) are rendered from the wikitext as fenced
Markdown blocks, with the language of `lang=` (` ```python `); `<pre>` content is wikitext, so its
HTML entities are decoded. Inline code (`inline`, or `enclose="none"` on older pages) stays in
its line. A has the
same code flattened into running text, so a code block is located there by its words, like a line,
and its A text is replaced by the block. The symbols before its first word and after its last one
(`{`, `});`) go with it, and short A gaps next to it are never attached to it. A text spanning a
code block that is not located is cut.

A wikitext line that starts with a space is shown preformatted by MediaWiki (often pseudocode, a
command or a list of words). Such lines are located as part of their paragraph, exactly as other
wrapped lines, and the paragraph's A text is then cut back into lines where each preformatted line
(and the text after it) starts, with the line's indentation after its first space. A line whose
words are not found there stays on the line above; template output at the start of a line stays
there too.

A code block inside a numbered list item ends the list, so the numbering starts again after it.
Measured on the first 20,000 articles of the first file of the 2026-12-13 dump, plus the 96 other
articles of that file with code blocks (20,096 articles), 145 articles changed and 101 now have
code blocks. Their text gained 2,672 words, mostly code that was dropped before. The only 6 words
lost were two markup words left over from a code tag and the numbers of a list restarted this
way.

## Exclusions

Pages are excluded (and recorded as rejections) when they are:

- disambiguation pages: category "Anlam ayrımı sayfaları" (`disambiguation`);
- articles about living people (`living_person`), with the detail:
  - `category`: in the category "Yaşayan insanlar", in every case;
  - `wikidata_no_birth_date` or `wikidata_born_1900_or_later`: the Wikidata item is a human with
    no date of death, and the article is in no death category ("… ölenler"). Born before 1900
    means kept. With several birth dates, the latest one counts.

The Wikidata part needs the humans with a Turkish Wikipedia article and no date of death, with
the years of their dates of birth: the result of `WIKIDATA_HUMANS_QUERY` in
`the_turkish_commons.core.wikipedia`, run on a QLever Wikidata endpoint and saved as TSV
(`?item`, `?birth`) by `ttc wikidata-humans` (below). The query asks for the year alone
(`YEAR(?date)`): the rule needs nothing more, and the list is published with the release's
records (`provenance.md`), so it holds the QID and birth year of people who may be alive, and no
full dates. A birth value that is not a year, such as a full date from the query used for v0.1,
is an error. An unknown date of birth has no year and counts as no date of birth.

## Running

1. Save the Wikidata list, as close to the dump date as possible:

   ```
   ttc wikidata-humans data/wikidata/trwiki-humans-2026-12-15.tsv
   ```

   This writes the TSV and a record next to it (`.tsv.json`): the endpoint, the query, the time it
   was run and the SHA-256 of the result. Existing files are never overwritten. An answer that is
   not the expected TSV (for example QLever's message that a client's query-time budget is used
   up) is an error and leaves no file. Some sites ask for contact details in the User-Agent: set
   `TTC_CONTACT` to send them.
2. Copy the dump license page (`provenance.md`):

   ```
   ttc license-snapshot wikipedia data/license-pages/dumps-wikimedia-legal-2026-12-18.html
   ```

3. Name the dump files, both Wikidata files and both files of the copy as inputs of a run
   configuration, as in `configs/wikipedia_tr.toml`; set `source_options.wikidata_humans` to the
   TSV's file name and `license_snapshot` to the copy's. The dump has no published checksums.
   After the first download, the SHA-256 values in the run's manifest can be pinned in the
   configuration.
4. `ttc run configs/wikipedia_tr.toml`.

The reader checks the TSV against its record and refuses a list made with another query. Then,
for each page of the dump:

- the record is checked against the input contract (see [below](#input-contract)); a record
  that breaks it is not read;
- redirects and pages outside the article namespace are skipped and counted
  (`skipped_redirect`, `skipped_not_article`); they are not documents;
- excluded pages become reader rejections (`disambiguation`, `living_person` with its detail),
  without their text;
- the others are extracted; a page with no text left is rejected as `empty_text`, and a page the
  extraction fails on as `extraction_error` (with the error type), so one bad page does not stop
  a dump file.

Documents get `source_id = "wikipedia_tr"`, the page ID as `source_doc_id`, the article URL,
`license = "CC-BY-SA-4.0"` with the [dump license page](https://dumps.wikimedia.org/legal.html)
as evidence, `attribution = "Wikipedia contributors, <url>"`, the dump name as `snapshot` (e.g.
`trwiki_content-20261213`) and the date the dump file was last written as `fetch_date`. Each run needs a dated copy of that page, made with `ttc license-snapshot wikipedia` (`license_snapshot`
in the configuration; `provenance.md`); documents carry its SHA-256 as `license_snapshot_sha256`
and the SHA-256 of the page's wikitext as `content_sha256`. The interim shards also keep the revision, the Wikidata item, the
left-out sections and the extraction counts. The reader's stats in `report.split.json` sum the extraction counts
(`extraction_*`) and count left-out sections by heading (`dropped_section:<heading>`).

### Smoke test

The pipeline was run end to end (`ttc run`, one worker) on the first 30 MB of the first file of
the 2026-12-13 dump, cut to whole records, with the Wikidata list saved for the pilot on
2026-12-14. Of 8,672 article pages:

- 976 were rejected for the "Yaşayan insanlar" category and 100 by the Wikidata rule (78 born in
  1900 or later, 22 without a date of birth);
- 193 were disambiguation pages, and 3 had no text left;
- 7,400 were written to the `cc_by_sa` subset, with no validation rejections. 25 of them have
  the `non_latin_paragraph` flag.

Both stages took 50 seconds. 95.5% of the wikitext lines were located in the search text.
3,403 redirects were skipped. 1,779 articles have tables (2,868 tables). Tables make up 2.3 of
the 15.9 million characters written.

## Known limitations

- Tables that templates generate (from Wikidata or template data) are not in the wikitext and are
  missing, as are tables built from templates instead of wikitext table markup.
- Cell templates without a resolver are removed, among them country-code flags such as `{{TUR}}`,
  whose country names live in template pages that the dump does not have. `convert` keeps the
  value and unit but not the conversion.
- A page whose wikitext has no text of its own (only templates) gives an empty article, even if
  its search text is not empty.
- Words glued without a full stop between them (`bölgesiAzerbaycan`, about 1,400 in 1,000
  articles) are not split, because the same shape is common in names (`PlayStation`, `YouTube`).
