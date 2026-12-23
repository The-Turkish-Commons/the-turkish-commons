# v0.2.2 source audit (stage 1)

Reviewed: 2026-12-23. Draft: the stage 1 audit of the v0.2.2 journal sources. It rechecks each
source's robots.txt, license page, OAI-PMH endpoint (or issue archive) and one article page,
and pins what was served. Group A, group B and Zemin domains were approved by the project owner
for collection; group C domains for audit only. No collection or PDF download happened in this
stage.

## Method

- Requests were sent one at a time from the TTC user agent
  (`TTC/<version> (+https://github.com/The-Turkish-Commons/the-turkish-commons)`), at least 1 s
  apart per host, 2 s for `ulakbilge.com` and `idildergisi.com` (their `Crawl-delay`). Before any
  request other than robots.txt, the saved robots.txt was checked for the exact path. Redirects
  were followed only to approved hosts; no request went to DergiPark.
- Each body was kept as served, privately, with its address, final address, HTTP status, headers,
  retrieval time and SHA-256. The per-source files in `docs/evidence/<source>-2026-12-23.json`
  hold everything but the bodies (`ulakbilge-audit-2026-12-23.json` for Ulakbilge, next to the
  earlier Common Crawl evidence).
- robots.txt was read with `core.optout` (RFC 9309 groups, AI training crawler list
  `2026-12-20`, `Content-Signal: ai-train=no`, `Content-Usage`). Page AI opt-outs (`noai`,
  `tdm-reservation`) were checked on every license and article page with `core.webpage` and
  `core.optout`; none was found.
- License evidence on an article page counts only when it is the article's own: `DC.Rights`
  metadata or a license block that is not part of the site's shared layout (footer, sidebar,
  master page). A text that also appears on the site's issue or policy pages is site-wide and does
  not count.

### Rule recorded in this review: robots.txt 404

A robots.txt that answers HTTP 404 is recorded as evidence (status, body and SHA-256) and read as
"no rules", as RFC 9309 section 2.3.1.3 says for unavailable files. Page-level `noai` and
`tdm-reservation` checks still apply. The project owner approved this rule on 2026-12-23. It
applies to `www.folkloredebiyat.org` (B1). A robots.txt answered with HTTP 200 and an HTML page
(`tea-der.com`, B3) has no groups and is read the same way under the existing parser; it is
recorded as such.

## Results

| Key | Journal | robots / AI opt-out | Journal license page | Article page (sampled) | Decision |
|---|---|---|---|---|---|
| — | Zemin | `/cache/` only; hash unchanged from v0.2.1 | CC BY 4.0 in body | 326: DC.Rights CC BY 4.0 | Pass (full text held for v0.3) |
| A1 | Bilgi Dünyası | `/cache/` only | CC BY (about) | 512: CC BY 4.0 | **Dropped: article PDFs behind a bot check** (below) |
| A2 | Dede Korkut | `/cache/`, `/lib/`, `/plugins/`, `/templates/`, role paths | CC BY 4.0 | 506: CC BY 4.0; 1 (2012): empty DC.Rights | Pass; older articles fail the page gate |
| A3 | Nesir | `/cache/` only | CC BY 4.0 | 434: CC BY 4.0 | Pass |
| A4 | İbn Haldun Çalışmaları | `/cache/`, `/temp/`, `/drafts/` | CC BY 4.0 badge, plus a ShareAlike condition in the text | 299: CC BY 4.0 | **Drop: license unclear** |
| A5 | Language and Awareness | `/cache/` only | CC BY 4.0 | 2597: CC BY 4.0 | Pass |
| A6 | Türk Dünyası ve Türkçe Öğretimi | `/cache/` only | CC BY 4.0 | 112: CC BY 4.0 | Pass |
| A7 | IJESOS | `/cache/` only | CC BY 4.0 | 119 (corrigendum): CC BY 4.0 | Pass |
| A8 | TÜRKAD | `/cache/` only | CC BY 4.0 | 112: CC BY 4.0 | Pass |
| A9 | Sosyal Gelişim | `/cache/` only | CC BY 4.0 | 65: CC BY 4.0 | Pass |
| A10 | Dil ve Kültür Çalışmaları | `/cache/` only | CC BY 4.0 | 90: CC BY 4.0 | Pass |
| A11 | Türk Dili ve Edebiyatı İncelemeleri | `/cache/` only | CC BY 4.0 | 95: CC BY 4.0 | Pass |
| A12 | BURANA | `/cache/` only | CC BY 4.0 | 67: CC BY 4.0 | Pass |
| A13 | TAMGA | `/cache/` only | CC BY 4.0 | 96: CC BY 4.0 | Pass |
| A14 | JOMRA | `/cache/` only | CC BY 4.0 | 59: CC BY 4.0 | Pass |
| A15 | UlakDil | `/cache/` only | CC BY 4.0 | 46: CC BY 4.0 | Pass |
| A16 | Sublime Porte | `/cache/` only | CC BY 4.0 | 33: CC BY 4.0 | Pass |
| A17 | Türkeri | `/cache/` only | CC BY 4.0 | 10 (English): CC BY 4.0 | Pass |
| A18 | Balkan Spectrum | `/cache/` only | CC BY 4.0; publication rights with the journal | 11: CC BY 4.0 | Pass |
| A19 | Ulakbilge | hash unchanged; `Crawl-delay: 2`; issue downloads closed | CC BY 4.0 from issue 98, NC-ND before | 3320: CC BY 4.0; 2100 (2013): CC BY-NC-ND 4.0 | Pass, issue 98+ only |
| B1 | Folklor/Edebiyat | HTTP 404 (no rules, approved rule) | CC BY 4.0 | 4936: only the site-wide master-page text | **Fail: no article-level mark** |
| B2 | Ankara Araştırmaları | comment-only file, no rules, no signal | CC BY 4.0 | JAS-24855: only a site-wide sentence | **Fail: no article-level mark** |
| B3 | TEAD | HTTP 200 HTML page, no groups | CC BY 4.0 | 18948: own LICENSE block, CC BY 4.0 | Pass |
| B4 | idil | `Crawl-delay: 2`; issue downloads closed | CC BY 4.0 from issue 123, NC-ND before | 3267: CC BY 4.0; 60 (2012): CC BY-NC-ND 4.0 | Pass, issue 123+ only |

No source showed an AI training crawler block, `ai-train=no`, `noai` or `tdm-reservation`.

### A4 İbn Haldun Çalışmaları: the license wording

The copyright notice (`/index.php/ihu1/copyrightNotice`) says, in full:

> İbn Haldun Çalışmaları Dergisi Creative Commons Atıf 4.0 Uluslararası lisansı ile
> lisanslanmıştır.

> Makalelerin yayıma kabul edilmesi durumunda ticari amaç da dahil olmak üzere ve aynı lisansı
> kullanılmak şartıyla, çalışmanın başka çalışmalarla birleştirilmesi, çalışmanın üzerine yeni bir
> çalışma yapılması ya da farklı düzenlemeler yapılmasına izin verilir.

The second sentence ("adaptation is allowed, including for commercial purposes, on condition that
the same license is used") is the ShareAlike condition of CC BY-SA, which CC BY 4.0 does not have.
Article pages carry only CC BY 4.0. The journal's own statements conflict, so the license is
unclear and A4 leaves v0.2.2, as the approved plan says. It can return if the journal clarifies
the license.

### B1 and B2: why they fail

- **B1 Folklor/Edebiyat:** the article page's only license text, "Bu eser Creative Commons Atıf
  4.0 Uluslararası Lisansı ile lisanslanmıştır" (`ctl00_lblCC`), is part of the ASP.NET master
  page and appears identically on issue and policy pages. The page has no `DC.Rights`.
- **B2 Ankara Araştırmaları:** the article page's only statement, "All articles published in the
  Journal of Ankara Studies have been licensed to Creative Commons Attribution 4.0 International
  License", appears identically on the archive and issue pages. The page has no `DC.Rights`.

Both journals state CC BY 4.0 at journal level and their PDFs may carry a CC BY line, but the
work order requires a full mark on each article's own page and the PDF line is supporting
evidence only. Both sources are left out of v0.2.2.

### A1 Bilgi Dünyası: bot check on article PDFs

In the stage 2 pilot (2026-12-23), the first request for an article PDF
(`/article/download/772/633`) was answered with HTTP 403 and Cloudflare's "Just a moment..."
check page. Article pages and OAI answer normally. Nothing was retried and no further request
went to the site. On 2026-12-23 the project owner decided to leave A1 out of v0.2.2 and, as a
standing rule, to drop any source whose block, bot check or 403 persists, recording it here.

### Differences from the source guide

- B1: the guide left open whether the article page carries a mark; it does not (above).
- B2: the guide expected per-article marks on new issues; the current article page has none.
- B3: robots.txt is HTTP 200 with an HTML page, not an error status.
- A4: the "same license" condition is a ShareAlike condition; A4 drops (above).
- A1, A2, A3, A7: sampled newest records include opinion pieces, book reviews and a
  corrigendum; article-type filtering is required, as planned.
- A1's OAI endpoint lists 642 records (first page 500); A19 lists 850 and B4 1,735 records in all
  issues, so issue filtering (98+, 123+) is required.

## Collection trial (stages 3 and 4, 2026-12-23)

Each journal that passed was captured once with `ttc journal-capture` (2026-12-23, one request at
a time, at least 1 s apart, 2 s for Ulakbilge and idil) and read with the journal reader. No site
answered with a bot check, CAPTCHA, 401, 403 or 429. The table shows what the reader kept before
language identification, quality filters and deduplication. The release itself is built from a
fresh capture on the processing host (`scripts/prepare-v022.py`); its counts are in the release
notes.

| Journal | Records in scope | Kept | Words | Rejected (reason: count) |
|---|---:|---:|---:|---|
| Dede Korkut | 103 | 87 | 438,969 | article type 11, PDF license 5 |
| Nesir | 99 | 51 | 343,031 | article type 48 |
| Language and Awareness | 42 | 33 | 113,641 | PDF license 5, language 4 |
| Türk Dünyası ve Türkçe Öğretimi | 60 | 50 | 188,835 | article type 8, language 2 |
| IJESOS | 55 | 50 | 194,457 | garbled text 3, language 2 |
| TURKAD | 54 | 50 | 259,487 | language 4 |
| Sosyal Gelişim | 54 | 53 | 184,278 | language 1 |
| Dil ve Kültür Çalışmaları | 25 | 16 | 97,826 | article type 7, language 2 |
| TDEİ | 41 | 40 | 161,422 | garbled text 1 |
| Burana | 35 | 31 | 106,519 | language 4 |
| Tamga | 14 | 13 | 82,692 | language 1 |
| JOMRA | 24 | 24 | 137,180 | |
| Ulakdil | 24 | 23 | 110,507 | language 1 |
| Sublime Porte | 18 | 14 | 78,784 | article type 4 |
| Türkeri | 6 | 6 | 24,877 | |
| Balkan Spectrum | 5 | 5 | 27,261 | |
| Ulakbilge (issue 98+) | 27 | 25 | 142,204 | PDF license 2 |
| idil (issue 123+) | 10 | 10 | 47,467 | |
| TEAD | 18 | 16 | 79,062 | garbled text 2 |
| **Total** | **714** | **597** | **2,818,499** | |

"Records in scope" are the OAI-PMH (TEAD: issue archive) records that passed the scope checks:
CC BY 4.0 in the record, a research article or research note section, Turkish, an article PDF,
and for Ulakbilge and idil the issues from which CC BY 4.0 applies. "Article type" rejections are
book reviews, editorials, interviews, translations and other excluded sections found on the
article page; "language" are pages whose metadata names another language than Turkish.

Zemin was captured the same way (158 in scope, 92 kept, 514,758 words) and is held for the v0.3
refresh: v0.2.1 already carries Zemin's article pages under the source `zemin`, and an additive
release cannot replace a parent source.

### Documents rejected for their license

- **Dede Korkut (5) and Language and Awareness (5).** The PDF carries a CC BY-NC line that the
  article page does not: Dede Korkut articles with a Turkish CC BY 4.0 line and an English
  CC BY-NC 4.0 line, and Language and Awareness articles first published in Homeros under
  CC BY-NC. Each is rejected (`pdf_license_conflict`); the rest of both journals passes.
- **Ulakbilge (2).** The conflicting statements are figure credits ("CC BY-SA 2.0 UK" under one
  picture, "tüm hakları saklıdır" under another), not the article's license. The rule rejects
  any differing statement in the PDF, so both are left out; they can be reconsidered with a rule
  for figure credits in a later release.

### Participant data review

Articles from folklore fieldwork, surveys, interviews and case studies were read in samples (39
articles matched informant, interview or participant wording). Findings and what the reader now
does:

- Two folklore articles named informants with age, schooling, occupation and place of residence,
  one as a "Kaynak Kişiler" list at the end and one as "Kaynak Kişi:" fields in catalogue
  entries. Both forms are removed.
- 55 of the 597 kept bodies still held an author e-mail address, with ORCID and affiliation
  lines around it. These lines are
  now removed, and no kept body holds an address; `mask_pii` would mask any left.
- Survey, interview and case-study participants appear only under codes (K1, Ö7, "danışan G.A.")
  with age and sex. They identify no one and are kept.

See [pdf.md](pdf.md) for the rules.

## Group C (audit only)

| Key | Journal | Finding | Status |
|---|---|---|---|
| C1 | Sportif Bakış | robots `/cache/` only; article 383 (English) DC.Rights CC BY 4.0 | License passes; Turkish share not measured |
| C2 | Nortis | robots `/cache/` only; article 41 (English) DC.Rights CC BY 4.0 | License passes; Turkish share not measured |
| C3 | ATED | robots `/cache/` only; article 334 (English) DC.Rights CC BY-SA 4.0 | License passes; likely mostly English |
| C4 | Senex | robots: WordPress defaults; about page states CC BY 4.0 | Article page not checked |
| C5 | Sağlık ve Hemşirelik Yönetimi | robots: comment-only file; no license on the home page; the copyright notice link answers "page not found" | Fails for now |
| C6 | Acta Natura et Scientia | Redirects to `www.prensipjournals.com`; both hosts refused by this environment's network settings | Not reachable |
| C7 | Trakya SBD | `tujss.org` answered 502 twice | Not reachable |

None of group C enters v0.2.2. Health, sports and education articles carry a high
participant-data risk; case reports are out of scope.

## Pinned robots.txt snapshots

| Host | HTTP | SHA-256 |
|---|---|---|
| `zemindergi.com`, `bd.org.tr`, `journals.gen.tr`, `tdtodergisi.com`, `ijesos.com`, `turkad.org`, `sosyalgelisimdergisi.com`, `dilkulturcalismalari.com`, `tdeidergisi.com`, `buranadergisi.com`, `e-tamga.com`, `jomra.org`, `ulakdil.com`, `sublimeporte.org`, `turkeridergisi.com`, `balkansj.com` | 200 | `6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf` |
| `dedekorkutdergisi.com.tr` | 200 | `f58c1799f9835fda5cae08a0c00ea1bfe2993ec3fc1f434467f8ca1716f39db4` |
| `nesirdergisi.com` | 200 | `555802fe2b1250c9df6952bb1ec1d1ada6b5f241140f76b0adb7ec1e0530edfb` |
| `journal.ihu.edu.tr` | 200 | `96daae1f3b789bdca9f3ee27b8d31e947a5e40537d7cd69821e69c6b28de8c03` |
| `ulakbilge.com` | 200 | `5c0ac80d0f6c2abf337ddc94d17bf9c705e489dbc93c018e83e989a8c93b85de` |
| `idildergisi.com` | 200 | `8d606e102fb03195023b87061f303136a4537b01af226c1965d9c88b022a960b` |
| `www.folkloredebiyat.org` | 404 | `7259ef577917dd1403b1bf2059c66c9ee2a9a2048da7c5da106fa00ae8a8bdd0` (error page) |
| `ankaradergisi.org` | 200 | `8fa3036c68bfcbd32365f6225d24333264093b7cd38d306e106b4dbdc934fd5b` |
| `tea-der.com` | 200 (HTML) | `7cbf612660178f39eff4911ec0d991d6fffd1c389180171b81dfb32ab1f245df` |

The `www.` hosts of A6, A14 and A16 redirect to the hosts above and serve the same file. The
collector must refetch robots.txt at collection time and stop a source whose file changed until
this review is updated.
