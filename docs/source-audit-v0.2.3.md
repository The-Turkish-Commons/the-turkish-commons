# v0.2.3 source audit (stage 1)

Reviewed: 2026-12-26. The stage 1 audit of the v0.2.3 journal candidates, done as for v0.2.2
([source-audit-v0.2.2.md](source-audit-v0.2.2.md)): each candidate's robots.txt, license page,
OAI-PMH endpoint and one article page were checked and pinned. On 2026-12-26 the project owner
asked for the candidates that pass to be collected and added in v0.2.3.

## Candidates

The candidates come from a scan with Source Discovery 0.2.0 of DOAJ's journals that publish in
Turkish under CC BY, CC BY-SA or CC0. DOAJ lists 57: four are already in the dataset (JOMRA,
Nesir, TAMGA, Zemin), 32 are on DergiPark, whose robots.txt and terms forbid bulk harvesting, and
21 have their own sites. These 21 were reviewed: four pass, ten fail, four stay out for the
reasons recorded in the v0.2.2 audit, and three were not taken up because Turkish is only one of
several languages in Russian and Arabic journals (crimeanreview.ru, iknsp-journal.ru,
radab.uomosul.edu.iq).

The scan also named two sources of official texts, which are not taken up: the Official Gazette
(its legislation largely overlaps the `mevzuat` source, and its notice sections hold personal
data, which [content-policy.md](content-policy.md) excludes) and the Grand National Assembly's
proceedings (excluded by the content policy, FSEK Art. 32).

## Method

- Requests were sent one at a time from the TTC user agent
  (`TTC/<version> (+https://github.com/The-Turkish-Commons/the-turkish-commons)`), at least 1 s
  apart per host. Before any request other than robots.txt, the saved robots.txt was checked for
  the exact path. No request went to DergiPark.
- Each body was kept as served, privately, with its address, final address, HTTP status, headers,
  retrieval time and SHA-256. The per-source files in `docs/evidence/<source>-2026-12-26.json`
  hold everything but the bodies.
- robots.txt was read with `core.optout` (AI training crawler list `2026-12-20`,
  `Content-Signal`). Page AI opt-outs were checked on every license and article page; none was
  found. No source showed an AI training crawler block or `ai-train=no`.
- OAI-PMH records were sorted with `core.journal.oai_rejection` and article pages read with
  `core.journal.article_page` and `page_rejection`, the code the collector uses. As before, only
  the article's own license counts: `DC.Rights` or a license block outside the site's shared
  layout.

## Results

| Key | Journal | robots / AI opt-out | License page | OAI-PMH (first page) | Article page (sampled) | Decision |
|---|---|---|---|---|---|---|
| D1 | Tarih Tetkikleri Dergisi (`tarihtetkikleri.com`) | `/cache/` only | `/licensing`: CC BY 4.0 | 35 records, all CC BY 4.0, all Turkish, all in scope (2023-2026) | 74: DC.Rights CC BY 4.0, "Makaleler" | **Pass** |
| D2 | Sportif Bakış (`sportifbakis.com`) | `/cache/` only | `/licensing`: CC BY 4.0 | 332 records, all CC BY 4.0; first page 86 in scope, 14 not Turkish | 68: DC.Rights CC BY 4.0, "Research Article" | **Pass**; participant data review |
| D3 | Nortis Journal of Sports Sciences (`nortisjournal.com`) | `/cache/` only | `/licensing`: CC BY 4.0, "the only license used" | 29 records, all CC BY 4.0; 20 English, 8 Turkish in scope | 33: DC.Rights CC BY 4.0, "Articles" | **Pass**, Turkish articles only; participant data review |
| D4 | Araştırma Temelli Etkinlik Dergisi (ATED; `www.ated.info.tr`) | `/cache/` only | `/policies`: CC BY-SA 4.0; "before 2021" CC BY 4.0 | 169 records; 2011-2020 no license in the record, 2021 on CC BY-SA 4.0 | 104: DC.Rights CC BY-SA 4.0, "Science Education Research Articles" | **Pass**: CC BY-SA 4.0 articles from 2021, `cc_by_sa` |
| E1 | Wah Academia Journal of Health and Nutrition (`wajhn.com`) | `/cache/` only | | 84 records, all CC BY 4.0, all English | | Fail: no Turkish articles |
| E2 | Journal of International Advanced Otology (`advancedotology.org`) | `/cache/` only | | first page: 100 records, all English, no license address in `dc:rights` | | Fail |
| E3 | Cappadocia Journal of Area Studies (`cjas.kapadokya.edu.tr`) | `/cache/` only | home page HTTP 400 | HTTP 404 | | Fail: not reachable as OJS |
| E4 | Trakya University Journal of Social Sciences (`tujss.org`) | 502 | | 502 | | Fail: not reachable (as on 2026-12-23, C7) |
| E5 | Acta Natura et Scientia (`www.prensipjournals.com`) | WordPress defaults | | 130 records, 99 English, 1 Turkish in scope | | Fail: almost no Turkish articles |
| E6 | EPF Journal (`www.epfjournal.com`) | HTTP 404 | site-wide CC BY (since March 2022) | none: custom CMS | article PDFs on DergiPark | Fail |
| E7 | Senex (`www.senexjournal.org.tr`) | WordPress defaults, a bot-check path | | none | whole-issue PDFs only | Fail: no article pages (C4) |
| E8 | Toplum ve Kültür Araştırmaları Dergisi (`www.toplumvekultur.com`) | WordPress defaults | | none: Joomla | archive on DergiPark | Fail |
| E9 | Spor Tarihi Araştırmaları Dergisi (`sportarihi.org`) | allows all | | none | JavaScript application | Fail: not readable by the collector |
| E10 | Sağlık ve Hemşirelik Yönetimi Dergisi (`shydergisi.org`) | comment-only file | no license on the pages | none: ASP.NET | | Fail (C5) |

Left out as recorded in the v0.2.2 audit: Bilgi Dünyası (bot check on its PDFs; the standing
rule drops a persistent block), İbn Haldun Çalışmaları (license unclear), Folklor/Edebiyat and
Ankara Araştırmaları (no article-level license mark).

### D4 ATED: CC BY-SA 4.0, and its section names

ATED's policies page says: "All articles published in JIBA are licensed with a 'Creative Commons
Attribution-ShareAlike 4.0 International Public License' ... The articles published before 2021
were licensed with 'Creative Commons Attribution 4.0 International Public License (CC BY 4.0)'."
Its OAI records agree with that split: records dated 2011-2020 carry only a copyright line and no
license address, and records from 2021 carry the CC BY-SA 4.0 address. The source therefore takes
CC BY-SA 4.0 records from 2021 on (`Scope(license="CC-BY-SA-4.0", min_year=2021)`); the older
articles have no license mark of their own and stay out. Every gate checks CC BY-SA 4.0 instead of
CC BY 4.0: the record, the page's `DC.Rights`, and the PDF, where any other license statement,
CC BY 4.0 included, rejects the article. ATED is the first journal in the `cc_by_sa` subset.

ATED names its research sections by field ("Science Education Research Articles", "Mathematics
Education Research Articles", and four more), which the generic section pattern does not match,
so the trial capture rejected its 27 research articles in those sections as `article_type`. The
profile now lists the six sections seen in its CC BY-SA 4.0 articles (`Scope.research_sections`,
matched exactly); its editorials stay out.

### Differences from the scan

- Nortis: the scan sampled no Turkish text and called it an English journal; its OAI-PMH lists 9
  Turkish records, 8 in scope.
- Sportif Bakış was missed by the scan (a DOAJ paging error in Source Discovery) and was reviewed
  here from the v0.2.2 group C list.
- ATED: the scan sampled English pages only; 34 records from 2021 on are Turkish or bilingual.

## Collection (stages 3 and 4, 2026-12-26)

The four journals were captured with `ttc journal-capture` on 2026-12-26 (one request at a time,
at least 1 s apart) and built into the v0.2.3 candidate with `scripts/prepare-v023.py`. No site
answered with a bot check, CAPTCHA, 401, 403 or 429. "Records" are the OAI-PMH records; "in scope"
those that passed the scope checks; "reader" the articles whose page and PDF passed every gate;
"quality" and "language" the documents the standard steps then removed. No incoming document was
an exact or near duplicate, inside the release or against v0.2.2. The release itself is built from
a fresh capture on the processing host with the same script, as in v0.2.2; its counts are in the
release notes.

| Source ID | Journal | Records | In scope | Reader | Quality | Language | Released | Words |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `journal_sportif_bakis` | Sportif Bakış | 332 | 265 | 86 | 10 | 3 | 73 | 193,077 |
| `journal_tarih_tetkikleri` | Tarih Tetkikleri Dergisi | 35 | 35 | 33 | 0 | 0 | 33 | 187,272 |
| `journal_ated` | ATED | 169 | 34 | 27 | 0 | 0 | 27 | 104,047 |
| `journal_nortis` | Nortis | 29 | 8 | 8 | 1 | 0 | 7 | 17,141 |
| **Total** | | **565** | **342** | **154** | **11** | **3** | **140** | **501,537** |

Out of scope: 126 records in another language (Sportif Bakış 64, ATED 42, Nortis 20), 93 ATED
records from 2011-2020 without a license in the record, 3 deleted records and 1 without a PDF
galley. Reader rejections (188): 174 PDFs whose license line conflicts with the page (below),
9 excluded sections (6 ATED editorials, 3 Sportif Bakış reviews), 3 pages in another language and
2 PDFs with garbled text. The 11 quality rejections are Gopher repetition (duplicated 5-grams);
the 3 language rejections are Sportif Bakış articles whose bodies are in English.

### Documents rejected for their license

- **Sportif Bakış (174).** Every research article PDF from 2020 on (volume 7 onward) says "Bu eser
  Creative Commons Atıf-GayriTicari 4.0 Uluslararası Lisansı ile lisanslanmıştır"
  (Attribution-NonCommercial), with a link to the CC BY 4.0 deed or the label "(CC BY 4.0)", while
  the article page and the license page say CC BY 4.0. The line contradicts itself and names a
  non-commercial license, so each of these articles is rejected (`pdf_license_conflict`). The
  2014-2019 PDFs carry no license line at all; their pages carry CC BY 4.0, and they are kept. As
  in v0.2.2 the decision is by document, not by journal; if the journal corrects the line, its
  later articles can be reconsidered.

### Collector changes made during the collection

The first capture showed three problems, each fixed in the collector with tests:

- **ATED's Turkish PDF.** ATED publishes each research article with two PDF galleys: the English
  translation, listed first in the OAI record and labelled "pdf" on the page, and the Turkish
  text, labelled "pdf (Türkçe)". The collector read the first galley, so all 27 in-scope research
  articles came out in English and language identification removed them. It now reads the galley
  the article page labels as Turkish when exactly one is (`core.journal.turkish_galley`), and the
  first galley otherwise. ATED was captured again with this rule.
- **Titles in the article's language.** ATED's pages give `DC.Title` in the site's English
  interface language before the Turkish `citation_title`, and the reader took the first, so the
  27 articles had English titles and English headings. The title now comes from `citation_title`,
  which is in the article's own language like `citation_language`, and from `DC.Title` only when
  there is no `citation_title`. Of the four journals, only ATED's titles change.
- **Four-line running headers.** Sportif Bakış prints a four-line header block on every page
  (DOI and URL, E-ISSN, web address, citation). The reader looked for running headers among the
  top and bottom three lines of a page, so the DOI line stayed in 16 articles, 130 times. It now
  looks at four ([pdf.md](pdf.md)). On the four journals the fourth line adds nothing else but
  page numbers, which were already removed.

### Text left in

- 22 of the 27 ATED bodies start with the first page's journal header ("Araştırma Temelli Etkinlik
  Dergisi (ATED) / Journal of Inquiry Based Activities (JIBA) Cilt 11, Sayı 1, 30-50, 2021") and the
  title in capitals, run into the abstract's paragraph. ATED's abstracts have no "Öz" heading, so
  the front matter rule ([pdf.md](pdf.md)) does not find where they start. It is about 25 words
  per article; a narrower rule can follow in a later release.
- One Nortis article filed under "Articles" is a literature review by its title ("Contemporary
  Trends in Sport Psychology: A Review on ..."). The article-type rule reads the record's type and
  the page's section, which both say article, so it is kept.

### Participant data review

Health, sports and education articles carry a high participant-data risk (v0.2.2 group C). Every
kept body was searched for contact details, identifiers, named participants, diagnoses and
school names, and the 81 of 140 that mention participants, interviews or ages were read where
they matched. Findings:

- No kept body holds an e-mail address, telephone number, ORCID iD or identity number, and
  `mask_pii` found nothing to mask. The author lines with addresses and ORCID iDs on the first
  pages are removed by the reader, as in v0.2.2.
- Survey, experiment and interview participants appear as groups or under codes (GK 1-15, Ö8,
  E9), several with the authors' statement that identities were withheld ("kişilerin kimlik
  bilgileri etik kaygılarla gizli tutulmuştur", "öğrencilere takma isim verilmiştir"). They
  identify no one and are kept, as in v0.2.2.
- One Sportif Bakış interview study quotes nine women runners by first name and age. Their running
  groups carry pseudonyms (Doğu, Batı, Kuzey, Güney, Rüzgar), and no surname or other identifying
  detail is given. Kept.
- Studies with children with disabilities (ATED: three pupils with mild intellectual disability;
  Nortis: two children with learning difficulties; Sportif Bakış: groups of children with
  intellectual disabilities) describe groups or anonymous cases, with no names, schools or
  individual records. Kept.
- Some articles name the schools where a survey was run, for example the same two high schools in
  Kütahya in two surveys of 185 and 210 pupils; no pupil is named. Kept.
- Tarih Tetkikleri is history: the people it names are historical figures in archival sources.

## Pinned robots.txt snapshots

| Host | HTTP | SHA-256 |
|---|---|---|
| `tarihtetkikleri.com`, `sportifbakis.com`, `nortisjournal.com`, `www.ated.info.tr` | 200 | `6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf` |

The collector refetches robots.txt at collection time and stops a source whose file changed until
this review is updated.
