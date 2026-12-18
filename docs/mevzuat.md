# Mevzuat (Turkish legislation)

Group A of the license policy: laws (kanun), regulations (tüzük, yönetmelik), communiqués (tebliğ)
and presidential circulars (Cumhurbaşkanlığı genelgesi), whose officially published texts Article 31
of the Turkish Copyright Law (FSEK, Law No. 5846) leaves free to reproduce and use. They go to the
`pd_official` subset with `license = "LicenseRef-TR-FSEK-31"` and `rights_basis = "official_text"`.
The source is [mevzuat.gov.tr](https://www.mevzuat.gov.tr), which has the consolidated texts in
force.

## Collecting the documents

The site has no sitemap, and its robots.txt has no rules for other clients than search engines.
Three commands write the input of a run:

1. `ttc mevzuat-list data/mevzuat/list-<date>.jsonl` lists the documents of each type. It uses the
   listing endpoint of the site's own search page (`/Anasayfa/MevzuatDatatable`) as the browser
   does: it opens the home page once for the session cookie and the form's anti-forgery token, then
   posts one request per page of 100 documents, at least 2 seconds apart. The project owner
   approved this use on 2026-12-15. The list is checked against the totals the site reports and
   saved with a record (`.json`: time, totals, SHA-256); it is never overwritten.
2. `ttc mevzuat-fetch LIST PAGES_DIR` downloads each document's consolidated text: the HTML that
   the document page shows in its frame (`/anasayfa/MevzuatFihristDetayIframe?...`), or, for
   documents the site has only as PDF, that PDF. Requests are at least 1 second apart and follow
   robots.txt. Pages already in the directory are kept, so the command can be stopped and run
   again until everything is there (`--limit N` downloads at most N pages per run).
3. `ttc mevzuat-pack LIST PAGES_DIR data/mevzuat/mevzuat-<date>.jsonl.gz` writes the list and the
   pages (or the text layer of the PDFs) into one file with a record. Each line keeps the SHA-256
   of its downloaded page (`page_sha256`), which documents carry as `content_sha256`; a pack
   without it is refused. That file is the input of `ttc run` (see `configs/mevzuat.toml`):
   `source_options.pack` names it, and its record (`<pack>.json`: list file and hash, counts,
   pack hash) must be an input too. The record is a side input; the reader checks the pack
   against it, and `ttc provenance` publishes it.
4. `ttc license-snapshot mevzuat FILE` copies the text of Law No. 5846, whose article 31 the
   license of these documents rests on: the frame that holds the text, since the law's page only
   frames it. `license_snapshot` names the copy; documents carry its SHA-256 as
   `license_snapshot_sha256` (`provenance.md`).

### Scope

| Site type code | Type | `doc_type` |
|---|---|---|
| 1 | Laws | `kanun` |
| 0 | Ottoman-era laws and regulations still in force (listed with the laws) | `kanun` |
| 2, 6 | Regulations (tüzük) | `tüzük` |
| 3, 21, 7, 8 | Regulations of the Council of Ministers, of the Presidency, of institutions and of universities | `yönetmelik` |
| 9 | Communiqués | `tebliğ` |
| 22 | Presidential circulars | `genelge` |

Out of scope: the Constitution (group B, listed among the laws; left out by number) and the rules of
procedure of parliament and the high courts (type 17, "içtüzük"), which Article 31 does not name.
They become `out_of_scope` rejections.

## Text

- HTML pages are exported from Word: one `<p>` per paragraph with its lines wrapped anywhere. Each
  paragraph becomes one line of text, and blank lines separate paragraphs. Table rows whose cells
  hold one paragraph each are data: two or more consecutive rows of two or more filled cells, one
  of them with three or more, become a markdown table (`| a | b |`, a `|---|` line under the
  first row, empty columns dropped, `|` in cells escaped); other rows become one line, their cells
  joined by spaces (one or two cells) or ` | `. A header row with a `:` cell ("Kanun Numarası |
  : | 3294") reads "Kanun Numarası: 3294". Some pages wrap their whole text in a layout table: a
  row with a cell of several paragraphs keeps those paragraphs as they are, and tables nested in
  it are converted in place. Scripts and styles are removed. A few pages (44) carry quotation marks
  in Shift JIS, read as a control character and a letter (`Türkiye\x81fde`): they become ‘ ’ “ ”
  (`Türkiye’de`). `<sup>` footnote marks become `[n]`
  (`[*]` for an asterisk), m2, cm3 and cm4 become m², cm³ and cm⁴ (and E2PROM E²PROM), a power after a number is written `10^6`,
  and a superscript "o" or "0" after a number is a degree sign. A unit superscript is read as
  one after a unit in either case (`M²`, `CM³`), never as a footnote mark.
  A case suffix after a unit superscript is joined to it ("cm<sup>3 </sup>e kadar" and "m²
  den büyük" become "cm³e kadar" and "m²den büyük"); words after it ("m² ve", "m² de olsa")
  keep their space.
- Tables, further: a cell's paragraphs are joined into one line with `; ` when they are separate
  items, and with a space when a phrase is only wrapped over them: after a line that ends with
  `,`, `;` or a connector word (`ve`, `veya`, `ile`, ...), before a line that starts with an
  ordinal (`5 inci maddesi`), and before a lowercase line that goes on from a line of three
  words or more and is not an item label (`b) ...`). A line next to a `/` is joined to it without a
  separator (`Tuğg./Tuğa.`, `MW/Hz`), and a bare number goes with the line after it (`2. Dönem`). Cells that span rows (`rowspan`) keep their columns and are not
  repeated in the rows they cover, which keep empty cells there; a row whose only filled cell sits
  under such spans (one producer under a country) comes out as a line, which can split a table
  in two (a known limitation: telling it from a caption over an empty column changed more tables
  for the worse than for the better); heading rows with spans
  are merged into one header row; empty rows of a numbered form are dropped; a row of cells that
  each list several items (seed varieties) is a table when it has three or more filled cells of at
  most 3,000 characters. Tables from a word processor, where one column has different grid
  columns in different rows, are put in columns by the cells' widths: cells whose left edges lie
  within 10 points of each other are one column. The rows keep their spans when a filled cell has
  no width or the widths would give the table more columns than its spans do. Two-column rows stay "Label value" lines unless the first row is two short
  labels and every row under it holds only figures, so that a document's identity block (Kurum,
  Sayı, Tarih) is not a table.
- After the checks above, paragraphs that only point to a link ("... için tıklayınız"), lines of
  underscores (signature or form rules) and footnote marks glued to the next word (`[2]Madde` →
  `[2] Madde`) are removed or fixed (`core.mevzuat.tidy_text`). Letter-spaced words in older
  texts ("T O P L A M") are left as they are: the spaces between words are lost there too, and
  formulas such as "k x p x 60" look the same. The header (number, dates, Official
  Gazette) and the amendment footnotes at the end are kept.
- The title lines at the start of a text are removed, because the release writes the title once as
  a `# title` heading. Pages write the title over several lines, with footnote marks, other case
  or a typo, so opening paragraphs (up to 12) are removed when their letters together match the
  title's closely. When the page's title is the listed one with a few more words ("... MERKEZİ"
  listed, "... MERKEZİ YÖNETMELİĞİ" on the page), the page's becomes the document's title. Older
  communiqués open with index lines that the site added ("Bakanlık Adı:", "Tebliğin Adı:",
  "R. Gazete Sayısı:" and the like); two or more of them at the start are removed, so that a
  communiqué listed twice, with and without them, has the same text and the release keeps one.
- PDF-only documents are reduced to their text layer. A PDF whose text, without the Official
  Gazette page header, is shorter than 200 characters is a scan and is rejected as
  `no_text_layer`. A PDF whose text has fewer than half letters among its visible characters
  (a font without a text map yields symbols) is rejected as `garbled_text_layer`, and one that
  holds the gazette's "—— • ——" separator, which means the page also carries other documents'
  text, as `mixed_gazette_page`. OCR is not part of v0.1.
- A text with less than 120 characters of body (`body_length`) is rejected as `no_body`. The body
  leaves out the title, header lines ("Label: value"), footnotes ("[1] ..."), rules, notes that
  the document was annulled by the Council of State, paragraphs that only link to the text
  ("Metni görmek için tıklayınız"), and a circular's letterhead, subject line, date and signature
  and the gazette's page headers. The shortest real bodies, such as a one-sentence communiqué of
  the central bank's discount rates, have about 170 characters.
  On the 2026-12-15 pack, 148 documents were rejected this way. Of the 73 circulars that had a
  text layer, 55 held only their letterhead and signature or page headers, 15 had a garbled
  text layer and 2 had other documents' text; one has its text and is kept. The other 76 were
  pages with only an index header, a link to a PDF or an annulment note.
- Signature blocks (§9-15 of the license policy): paragraphs at the end of a text that are only a
  name such as "Recep Tayyip ERDOĞAN" or a title such as "CUMHURBAŞKANI" or "Adalet Bakanı" are
  removed. Names in the body are left to the PII step. The reader counts the removed blocks
  (`signature_blocks`, `signature_lines`). In the first 655 laws downloaded on 2026-12-15, the
  consolidated HTML texts had no signature blocks.

## Documents

`source_id = "mevzuat"`; `source_doc_id` is `<type>.<tertip>.<number>` (for circulars, which are
numbered per year, `22.<tertip>.<yyyymmdd>-<number>`); `url` is the document page (or the PDF);
`title` is the title on the site; `snapshot` is the run's snapshot (the list date); `fetch_date` is
the date the page was downloaded; `attribution` names the Presidency's legislation information
system. The interim shards also keep the Official Gazette date and number.

## Counts

On 2026-12-15 the site listed 14,705 documents of these types. Without the Constitution, the list
has 14,704: 917 laws (908 of type 1 and the 9 Ottoman-era texts of type 0), 107 tüzük (101 of type
2, 2 of type 6 and the 4 rules of procedure of type 17, which are out of scope), 9,030 yönetmelik
(148 of the Council of Ministers, 180 of the Presidency, 3,665 of institutions, 5,037 of
universities), 4,489 communiqués and 161 presidential circulars. The circulars are the only
documents that the site has as PDF only.
