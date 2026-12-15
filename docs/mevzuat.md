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
   pages (or the text layer of the PDFs) into one file with a record. That file is the input of
   `ttc run` (see `configs/mevzuat.toml`).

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
  paragraph becomes one line of text, and blank lines separate paragraphs. A table row becomes one
  line, with its cells joined by spaces (one or two cells) or ` | `. Some pages wrap their whole
  text in a layout table: a row with a cell of several paragraphs keeps those paragraphs as they
  are, and tables nested in it are converted in place. Scripts and styles are removed. The header (number, dates, Official Gazette) and the amendment footnotes at the end
  are kept.
- PDF-only documents are reduced to their text layer. A PDF whose text, without the Official
  Gazette page header, is shorter than 200 characters is a scan and is rejected as
  `no_text_layer`. On 2026-12-15 this was the case for the presidential circulars that were
  checked. OCR is not part of v0.1.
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
