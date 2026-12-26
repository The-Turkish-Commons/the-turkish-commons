# Research-article PDFs

How TTC reads the full text of journal articles published as PDF galleys (v0.2.2 onward). The
code is `the_turkish_commons.core.pdf` (plain functions) and `core.pdf_worker` (the isolated
reader). Which journals are read, and why, is in `source-audit-v0.2.2.md` and
`source-audit-v0.2.3.md`.

## Reader

The extractor is [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) (Apache-2.0 or
BSD-3-Clause; PDFium is BSD-3-Clause). It was chosen in the v0.2.2 pilot over pdfminer.six:
on 28 PDFs from 20 journals it was about ten times faster (2.1 s against 20.6 s in all), kept the
reading order on a two-column page where pdfminer.six moved a block, read the Turkish dotless
`ı` that pdfminer.six read as `i` in one font, and flags line-end hyphenation itself, so that real
hyphenated words are kept. PyMuPDF is not used (AGPL).

PDFs are untrusted input:

- The file must start with `%PDF-` and be at most 50 MB.
- It is read in a child process (`python -I -m the_turkish_commons.core.pdf_worker`) with a
  1.5 GB address-space limit, a CPU limit and a 120 s wall-clock timeout, and at most 300 pages.
- No form environment is initialised, so JavaScript and other active content are never run;
  only the text layer is read. Embedded files are ignored.
- There is no OCR: a PDF with less than 200 characters of text per page on average is rejected as
  `no_text_layer`.

Rejection reasons: `not_pdf`, `too_large`, `too_many_pages`, `timeout`, `unreadable`,
`no_text_layer`, `garbled_text`.

## From pages to text

The worker returns each page's text lines with the median height of their characters and their
position. `article_text` then, page by page:

1. drops running headers and footers: short lines among the top or bottom four of a page that,
   with digits folded, appear on at least 40% of the pages (odd and even pages often have
   different headers), and bare page numbers;
2. removes footnotes: lines below the page's lowest body-type line that are set smaller than 90%
   of the body type (the most common character height in the document);
3. removes tables and captions: lines starting "Tablo N", "Şekil N", "Table N", "Figure N" and
   similar, and runs of three or more short lines without a sentence end of which at least half
   hold digits;
4. removes author information: short lines (200 characters or fewer) with an e-mail address, an
   ORCID or a contact label ("e-posta:", "E-mail:"), and up to three affiliation lines directly
   above each (university, faculty, department, academic title);
5. joins lines into paragraphs: pdfium's hyphenation flag joins a word's two parts; a section
   heading, a labelled block ("Öz:", "Abstract:"), or a short line ending a sentence ends a
   paragraph; other line breaks become spaces.

`strip_apparatus` then removes, by paragraph:

- the front matter before the Turkish abstract ("Öz", "Özet") when it comes early (title block,
  author names, affiliations); title and authors are kept as metadata from the article page;
- English and French abstracts with their keywords, extended abstracts ("Extended Abstract",
  "Genişletilmiş Özet", "Geniş Özet") and the references ("Kaynakça", "Kaynaklar", "References",
  and pairs such as "Kaynakça ▪ References") to their end;
- declarations (ethics, AI use, copyright and license, conflicts of interest, contributions,
  funding, acknowledgements) and short metadata paragraphs (DOI, ORCID, ISSN, dates, citation
  lines, corresponding author);
- fieldwork informants: a list of the people interviewed ("Kaynak Kişiler", "Görüşülen Kişiler",
  "Informants") in the last 40% of the text, to the end, and informant fields in catalogue
  entries ("Kaynak Kişi: name, age, birthplace", up to the next field or 150 characters);
- a reference list without a recognised heading: from the first entry such as
  `Surname, A. (2020).` in the second half of the text after which at least five entries follow at
  350 characters or less per entry on average, together with the capitalised heading words just
  before it ("LITERATURE"); when such a run starts in the first half, the article is itself a
  bibliography (a literature survey) and is kept whole.

The Turkish abstract and keywords stay. `clean_text` applies NFC, writes `i` + combining dot
above (U+0307) as `i`, and removes control characters. The standard `mask_pii` step masks
e-mail addresses and ORCID iDs among other personal data.

## Checks on the PDF

These run on the whole text of the PDF, before anything is removed:

- **Garbled text.** `garbled_ratio` counts `(cid:N)` codes, control characters, private-use and
  replacement characters, Latin-5 confusion letters (`ý`, `þ`, `ð`) and letters spelled with a
  digit (`Der1isi`) per letter; above 0.5% the document is rejected (`garbled_text`). Text whose
  visible characters are less than half letters (glyphs read as punctuation and digits) counts
  as fully garbled. It runs on the cleaned body, so a broken font in the references alone does
  not reject an article.
- **License.** The license is taken from the article page (its own license block or `DC.Rights`),
  never from the PDF. A license statement in the PDF that differs from it (NonCommercial,
  NoDerivatives, another version) or "tüm hakları saklıdır" / "all rights reserved" rejects the
  document (`pdf_license_conflict`). A bare "© year" is not a conflict. A matching CC BY line is
  kept as supporting evidence.
- **AI-generated or AI-translated articles.** A sentence that refers to the article or its
  authors and says the text was generated, written or translated with an AI tool rejects the
  document (`ai_generated`). Statements that AI was not used, and articles that study AI, do not.

## Pilot findings (2026-12-23)

- Two of 28 pilot PDFs carried a NonCommercial line that the article page did not: one Dede Korkut
  article (Turkish line CC BY 4.0, English line CC BY-NC 4.0) and one Language and Awareness
  article first published in another journal under CC BY-NC. The license check rejects such
  documents one by one.
- One TEAD PDF has an italic font with a broken character map in its references; it is removed
  with the references.
- Article pages can name Turkish while the body is English; language detection removes those.
