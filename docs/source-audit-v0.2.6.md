# v0.2.6 source audit

Reviewed: 2027-01-01. The audit of the third list of Zenodo publications, found by the v0.2.6 run
of Source Discovery. On 2027-01-01 the project owner asked for the list to be built as v0.2.6, an
additive release on v0.2.5.

## The list

The v0.2.6 run of Source Discovery (profile `turkish-commons/ttc-v026`, workspace `ttc-v026`,
finished 2026-12-31) judges sources as the ttc-policy run did (only records whose rights holder
states CC0, CC BY or CC BY-SA on original Turkish text, no corpus or dataset licenses passed on to
the texts inside, no web domains without a review, no DergiPark) and searches more widely: every
open-access Turkish publication on Zenodo under those licenses, split by publication year; records
that name no language but have Turkish words in their titles; and Turkish journals in DOAJ. It left
out the records of v0.2.4 and v0.2.5 and everything an earlier run had verified. It ran until no
candidate was left and qualified 11,837 sources. The lists are kept privately with the withheld
provenance (`the-turkish-commons/provenance-withheld`, `ttc-v026/2026-12-31/`).

| Qualified | Sources |
|---|---:|
| Zenodo, published 2025 or later | 3,496 |
| Zenodo, published 2022 to 2023 | 2,027 |
| Zenodo, published up to 2021 or undated | 1,325 |
| Zenodo, published 2024 | 1,077 |
| Zenodo, no language named, Turkish words in the title | 3,910 |
| DOAJ journals | 2 |

By license, 11,379 are CC BY 4.0, 294 CC BY-SA 4.0, 163 CC0 1.0 and one CC BY 3.0. No record is
qualified twice, and none is on the v0.2.4 or v0.2.5 list.

The two DOAJ journals are not Zenodo records and are not in the list: İbn Haldun Çalışmaları
(`journal.ihu.edu.tr`, left out of v0.2.4 because its site did not answer) and Folklor/Edebiyat
(`www.folkloredebiyat.org`, a domain TTC has not reviewed).

A readiness check on the processing host (2027-01-01; `ttc-v026/2026-12-31/v026-ready/`) left
11,318 of the 11,835 Zenodo records:

| Left out | Records |
|---|---:|
| no PDF | 256 |
| the same title as a record already kept | 107 |
| over 300 pages | 89 |
| no text layer, or a very short one | 65 |

In 251 of the 11,318 records the discovery opened more than one PDF. The list names no file for
any record, so the capture leaves out every record with more than one PDF (`several_pdfs`).

## The source

The records are read by the Zenodo source ([zenodo.md](zenodo.md)) as a new source,
`zenodo_tr_3`: an additive release adds only sources its parent does not have
([release.md](release.md)), so the list cannot join `zenodo_tr` or `zenodo_tr_2`. The record list
is `configs/zenodo-records-v0.2.6.txt`. Every gate of the source applies; listing a record does
not accept it. The reader reads each whole PDF, so a publisher's "all rights reserved" page that
the discovery's sample missed rejects the document (`pdf_license_conflict`), and the language step
reads each document, so a record found by its title words alone is kept only if its text is
Turkish.

`zenodo_tr_3` applies the content policy's rule for conflicting license signals, as `zenodo_tr_2`
does: a CC BY 4.0 record whose PDF states CC BY-SA 4.0, and nothing that TTC does not accept, is
kept under CC BY-SA 4.0 in the `cc_by_sa` subset.

Zenodo's robots.txt is the one pinned on 2026-12-28 (`56e9fc51...`); the capture checks it again on
the day of the build. Requests go one at a time, at least 10 seconds apart, to the record's JSON
export and its file download address only, so the capture of 11,318 records takes about two and a
half days. No request goes to DergiPark or to a journal site.
