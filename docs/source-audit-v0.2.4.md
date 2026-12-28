# v0.2.4 source audit

Reviewed: 2026-12-28. The audit of the sources found by the ttc-1000 run of Source Discovery: which
of them TTC can take under [content-policy.md](content-policy.md), and the checks of those it
takes. On 2026-12-28 the project owner asked for the data of these sources to be extracted with
TTC and added to the dataset, kept the content policy as it is, and asked for what fits now to be
published as an additive release on v0.2.3.

## The list

The ttc-1000 run of Source Discovery (profile `turkish-commons/ttc-1000`, 2026-12-28) qualified
1,500 sources. The list is kept privately with the withheld provenance
(`the-turkish-commons/provenance-withheld`, `ttc-1000/2026-12-28/qualified.csv`, commit
`604b1efadcfc1f56f7296d9ea9eff49a7b2bd3bb`). Source Discovery's profile accepts licenses and
source kinds that TTC does not, so most of the list falls outside the content policy:

| Kind | Listed | Outcome |
|---|---|---|
| Hugging Face datasets | 1,288 | None taken. 691 carry a license TTC does not accept (Apache-2.0 356, MIT 319, GPL, AGPL, EUPL, CDLA or Unlicense 16). The other 597 carry a CC license set by the uploader over text that is not the uploader's: by name and 49 README checks (approximate), machine translations, LLM output and instruction sets (about 156), benchmark, task and retrieval sets (about 153), copies of web, news and book corpora (about 90), tables and listings (about 74), Wikimedia copies (about 60), social media (about 26), copies of legislation (about 21, covered by `mevzuat`) and court decisions (about 16). The policy does not let a corpus license pass to the texts inside it. |
| Zenodo datasets | 110 | Not taken in v0.2.4. Mostly tables, survey and research data; parliament records (out by policy), social media and news. A handful of prose files are left for a later review. |
| Zenodo publications | 56 | Taken as a new source, `zenodo_tr` (below). |
| Websites | 46 | 29 already in TTC, covered by another source or failed earlier reviews; 11 journals audited (below); 6 sites need a domain review that the project owner decides (creativecommons.org.tr, madran.net, cahitcengizhan.com, guvenlik.oyd.org.tr, gokhanay.com, camadan.net), so they are not in v0.2.4. |

Two Hugging Face datasets are copies of public-domain texts (Nutuk, very likely in Wikisource
already, and a 1931 history textbook, the same as a Zenodo record below), and one is a company's
own blog; none is taken in v0.2.4.

## Journals

The 11 journal sites were checked as in the v0.2.2 and v0.2.3 audits, with the production
collector: robots.txt and the license page pinned, the OAI-PMH records sorted with
`core.journal.oai_rejection`, every in-scope article page read with `core.journal.article_page` and
`page_rejection`, and the article PDFs read with the reader's rules (`pdf.md`). Requests went one at
a time from the TTC user agent, at least 1 s apart, after the project owner added the 11 hosts to
the network allowlist. No request went to DergiPark. No site showed an AI training opt-out.

| Journal | robots | License page | Records | Pilot result (kept, words before filtering) | Decision |
|---|---|---|---|---|---|
| Uluslararası Ahıska Araştırmaları Dergisi (`aharde.com`) | `/cache/` only | `/licensing`: CC BY 4.0 | 51, all CC BY 4.0 | 33 kept, about 186,000 words; 15 book reviews and other non-research sections, 3 not Turkish | **Pass** |
| ATLANTİS Uluslararası Tarih Dergisi (`atlantistarih.com`) | `/cache/` only | `/licensing`: CC BY 4.0 | 8; 6 in scope, 2 not Turkish | 6 kept, about 22,000 words | **Pass** |
| Turkish Management Review (`turmr.com`) | `/cache/` only | `/licensing`: CC BY 4.0 | 37; 36 in scope | 22 kept, about 105,000 words; 7 non-research sections, 5 not Turkish, 2 garbled text layers | **Pass** |
| FSM İlmî Araştırmalar İnsan ve Toplum Bilimleri Dergisi (`dergi.fsm.edu.tr`) | OJS defaults (search pages closed) | `/about`: license block links CC BY-SA 4.0 under a CC BY 4.0 badge | 657; 220 in scope (CC BY 4.0 in `dc:rights`, research section "Araştırmalar ve İncelemeler") | 213 of the 220 articles (the pilot stopped on a download cut short): 162 kept, about 898,000 words; 48 outside the research section, 2 without a PDF galley, 1 not Turkish | **Pass** under the conflicting-signals rule, CC BY-SA 4.0 |
| Ulusal Eğitim Dergisi (`uleder.com`) | `/cache/` only | | OAI-PMH answered with a bot-check page ("One moment, please") | | Fail: dropped under the standing rule on persistent blocks |
| Çocuk ve Gençlik Psikolojisi Dergisi (`cgpdergisi.com`) | `/cache/` only | | 13; 2 in scope | the PDF galley downloads answer with HTML | Fail |
| Selçuk Üniversitesi Sosyal Bilimler Enstitüsü Dergisi (`dergisosyalbil.selcuk.edu.tr`) | | | OAI-PMH response is not well-formed XML; newer issues are on DergiPark | | Fail |
| Adli Tıp Bülteni (`www.adlitipbulteni.com`) | | | OAI-PMH answers with HTML | | Fail |
| BRIQ (`briqjournal.com`) | | | not OJS; articles link to DergiPark | | Fail |
| Theosophia (`www.theosophiajournal.com`) | | | a Wix site, no OAI-PMH | | Fail |
| ChronAfrica (`www.chronafrica.com`) | robots.txt 404 | | custom site, no OAI-PMH | | Fail |

The word counts are the pilot reader's output, before language identification, the quality
filters and deduplication; the release counts are smaller.

### İbn Haldun Çalışmaları

İbn Haldun Çalışmaları (`journal.ihu.edu.tr`, A4 in the v0.2.2 audit) passed every check in v0.2.2
but was left out because its copyright notice adds a "same license" condition, the ShareAlike
condition of CC BY-SA, to its CC BY 4.0 statement, while its article pages carry only CC BY 4.0
([source-audit-v0.2.2.md](source-audit-v0.2.2.md), "A4 İbn Haldun Çalışmaları: the license wording").
It goes into v0.2.4 under the conflicting-signals rule, as CC BY-SA 4.0. The site could not be
reached from the audit host on 2026-12-28 (the connection was reset), so its pages were not read
again here. `scripts/prepare-v024.py` checks them on the processing host before the capture: the
robots.txt must be byte for byte the v0.2.2 copy, and the dated copy of the copyright notice must
still carry the "same license" condition and no NC, ND or "all rights reserved" term; otherwise
the script stops and the journal is reviewed again. The site is slow: on 2026-12-28 a page took about
1.5 minutes to open for the project owner, and the first build timed out on its robots.txt. The
script now waits up to 240 s for it, sends at most one request every 5 s, and tries a host that does
not answer three times; if it still does not, the journal is left out of v0.2.4 and reported, and
can go into a later release.

### The conflicting-signals rule

On 2026-12-28 the project owner decided that when a source's own license signals disagree and all
of them are licenses TTC accepts, the stricter one, CC BY-SA, applies; it does not apply when any
signal is NC, ND, "all rights reserved" or another license TTC does not accept
([content-policy.md](content-policy.md#conflicting-license-signals)). Two journals use it:

- **FSM İlmî Araştırmalar:** the OAI records and article pages state CC BY 4.0; the license block
  on every page of the site links the CC BY-SA 4.0 deed under a CC BY 4.0 badge; the PDFs carry no
  license line.
- **İbn Haldun Çalışmaları:** above.

Their profiles set `Scope.stricter_license` (`journals.md`): records, pages and PDFs may state CC
BY 4.0, CC BY-SA 4.0 or both, any other license or an NC term still rejects the article, and every
document carries CC BY-SA 4.0 and goes to the `cc_by_sa` subset. The dataset card names the rule
for both.

## Zenodo publications

The 56 Zenodo publications of the list are open-access records under CC BY 4.0, 53 of them in
Turkish: 26 articles, 19 books, and conference papers, reports and theses. They are read by a new
source, `zenodo_tr` ([zenodo.md](zenodo.md)), from a reviewed record list
(`configs/zenodo-records-v0.2.4.txt`); the list can grow as later discovery runs find more
records.

Zenodo's robots.txt (pinned 2026-12-28) closes `/api`, `/search` and record previews to every
crawler and asks for 10 seconds between requests. The capture uses only the record's JSON export
and its file download address, 10 seconds apart. The triage for this audit read the 166 Zenodo
records' metadata through the REST API (`/api/records/ID`) before the robots.txt was reviewed;
the capture does not.

A prototype run of the reader's rules over the 59 PDF files of the 56 records kept 24 Turkish
documents, about 241,000 words before filtering. Most books failed: they carry a publisher's "all
rights reserved" page despite the record's CC BY, or run over 300 pages. Two PDFs carry a CC BY-NC
or CC BY-NC-ND line and are rejected.

Notes for the sample review (`review.md`):

- Eleven records by one author form a series on quantum physics models. Six have garbled text
  layers and are rejected; five pass. Nothing in them states that they were generated, so the rules
  keep them, but they are to be read before the release (see "Build and review" below).
- Journal articles deposited on Zenodo may also be in a journal source; the release's
  deduplication keeps one copy.

### Left out: the 1931 history textbook

A Zenodo record (and a Hugging Face dataset) holds a 1931 Turkish history textbook, deposited
under CC0. Whether its text is in the public domain rests on the rule for works whose author is
not a natural person (70 years from publication), which TTC's policy does not yet have, and the
text is uncorrected OCR. It is not in v0.2.4.

## Build and review

`scripts/prepare-v024.py` built the release on the processing host on 2026-12-28. İbn Haldun
Çalışmaları's site did not answer (its robots.txt timed out on three tries), so the journal is not
in v0.2.4. The other five sources went in: FSM 165 documents, Zenodo 19, AHARDE 27, Turkish
Management Review 18 and ATLANTİS 6, 235 in all ([release notes](releases/v0.2.4.md)). Five Zenodo
deposits turned out to be near duplicates of articles already in v0.2.3, and the v0.2.3 copies are
kept.

### Participant data review

Every text the pilot reader kept for the five sources (250 texts; the FSM pilot covers 213 of its
220 articles) was searched for e-mail addresses, telephone numbers, ORCID iDs, identity numbers, informant and
interview wording, ages and years of birth, and every match was read. Findings:

- No kept text holds an e-mail address, telephone number, ORCID iD or identity number; the number
  matches were table figures.
- AHARDE's dialect and oral history studies quote informants by age and place only ("49 yaşında ...
  Antalya'da yaşayan bir Ahıskalı") or under codes (G1-G5 in a study of deportation survivors), and
  its education studies describe interviewees as groups. FSM's studies use codes (A1, AA1, Ç1;
  KK-1). They identify no one and are kept, as in v0.2.2 and v0.2.3.
- The other people named with ages are historical figures or public persons in the sources the
  articles study.

### The single-author series

Of the author's thirteen records, seven pass the reader and six of those are in the release (five
on quantum computing, one on computing harmonic series). Three of the five quantum computing texts
were read in samples, from the opening and the middle: they are coherent Turkish technical writing that cites the author's
unpublished technical reports at Gebze Technical University, and nothing in them states that they
were generated. They are kept under the rules; the content policy has no test that tells a human
author from a generated text without such a statement.

## Records

The pinned robots.txt files and license pages of the passing sources:

| Source | robots.txt SHA-256 | License page |
|---|---|---|
| `journal_aharde` | `6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf` | https://aharde.com/index.php/pub/licensing |
| `journal_atlantis` | `6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf` | https://atlantistarih.com/index.php/pub/licensing |
| `journal_turmr` | `6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf` | https://turmr.com/index.php/turmr/licensing |
| `journal_fsm` | `994d2ec745ec4910894b1d6ea92a28b71f44d5929619a2bc4b6df4a18d8a4cd7` | https://dergi.fsm.edu.tr/index.php/ia/tr/about |
| `journal_ibn_haldun` | `96daae1f3b789bdca9f3ee27b8d31e947a5e40537d7cd69821e69c6b28de8c03` (v0.2.2) | https://journal.ihu.edu.tr/index.php/ihu1/copyrightNotice |
| `zenodo_tr` | `56e9fc51dcc0170c0cea188ef1f8d8906e1123f5a061a68d17d3067b781b04da` | each record's page |

This audit kept the response bodies privately but not, as the v0.2.3 audit did, a record of each
request's headers; the build saves the robots.txt and license pages again on the processing host,
each with its record (`ttc license-snapshot`), and those copies are the release's evidence.
