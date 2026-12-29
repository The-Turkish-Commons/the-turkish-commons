# v0.2.5 source audit

Reviewed: 2026-12-29. The audit of the second list of Zenodo publications, found by the
ttc-policy run of Source Discovery. On 2026-12-29 the project owner asked for the TTC-ready
records of that run to be extracted and published as v0.2.5, an additive release on v0.2.4.

## The list

The ttc-policy run of Source Discovery (profile `turkish-commons/ttc-policy`, workspace
`ttc-policy2`, finished 2026-12-29) follows TTC's content policy: only records whose rights holder
states CC0, CC BY or CC BY-SA on original Turkish text, no corpus or dataset licenses passed on to
the texts inside, no web domains without a review, no DergiPark. It qualified 1,068 sources, all of
them Zenodo publications (1,067 under CC BY 4.0, one under CC BY-SA 4.0), and left 277 for review.
The lists are kept privately with the withheld provenance
(`the-turkish-commons/provenance-withheld`, `ttc-policy/2026-12-29/`, commits
`7a5c6b5c` and `bf92d28a`).

A readiness check on the processing host (2026-12-29) left 1,030 of the 1,068
(`ttc-policy/2026-12-29/ttc-ready-records.txt`, commit
`5d2651330cd0ab21c2ab7e7a43100e3b8b3d2b63`):

| Left out | Records |
|---|---:|
| already in v0.2.4 (`zenodo_tr`) | 13 |
| no text layer, or a very short one | 13 |
| over 300 pages | 8 |
| not a single PDF | 4 |

The 277 records left for review are not in the list. Their PDFs state NC, ND or all rights
reserved (257, mostly "tüm hakları saklıdır" on a publisher's copyright page) or are not in
Turkish (15). The 79 records whose only finding was "all rights reserved" were read again on
2026-12-29: every one carries the statement on the work's own front matter or masthead (Livre de
Lyon 22, Van İlahiyat Dergisi 18, iksad 12, UBAK 7, others 20), none in a reference, so none joins
the list.

## The source

The records are read by the Zenodo source ([zenodo.md](zenodo.md)) as a new source,
`zenodo_tr_2`: an additive release adds only sources its parent does not have
([release.md](release.md)), so the list cannot join v0.2.4's `zenodo_tr`. The record list is
`configs/zenodo-records-v0.2.5.txt`. Every gate of the source applies; listing a record does not
accept it. The reader reads each whole PDF, so a publisher's "all rights reserved" page that the
discovery's sample missed rejects the document (`pdf_license_conflict`).

`zenodo_tr_2` applies the content policy's rule for conflicting license signals: a CC BY 4.0
record whose PDF states CC BY-SA 4.0, and nothing that TTC does not accept, is kept under CC BY-SA
4.0 in the `cc_by_sa` subset.

Zenodo's robots.txt is the one pinned on 2026-12-28 (`56e9fc51...`); the capture checks it again on
the day of the build. Requests go one at a time, at least 10 seconds apart, to the record's JSON
export and its file download address only. No request goes to DergiPark or to a journal site.

## Triage

Before the build, the records' metadata was read through Zenodo's REST API (`/api/records/ID`),
one request at a time, as for the v0.2.4 audit; the capture does not use the API. All 1,030 records
are open access under CC BY 4.0. Most are journal articles (886); the others are book sections,
books, conference papers, theses, reports, preprints and technical notes, and 35 records of types
the source does not take: "other" (15), whole journal issues (11), no subtype (8) and a peer
review (1). Many articles come from journals that deposit their own issues on Zenodo (Theosophia,
MAS Journal of Applied Sciences, ISPEC, Chronicles of Precision Medical Researchers and others); a
few are from journals that are already TTC sources (AHARDE, Nesir, Türk Dünyası ve Türkçe
Öğretimi).

Six records hold two PDFs. One holds a Turkish and an English version, and the list names the
Turkish one. The other five hold two different copies of one article with no sign of which is
final; the list names neither, so the gate leaves them out (`several_pdfs`).

## Build and review

`scripts/prepare-v025.py` built the release on the processing host on 2026-12-29 at pipeline
revision `ffa6927`. The capture kept 978 records in scope and rejected 47 by type and 5 with two
PDFs. The type rejections include the 12 theses on the list: Zenodo's ID for the type it shows as
"Thesis" is `publication-dissertation`, which the source did not list (it does from the next list
on). Of the 978, the reader rejected 84 (36 garbled text layers, 28 PDFs whose text states all
rights reserved or an NC or ND license, 19 without a text layer, 1 too short), the quality and
language steps removed 64, and 25 were already in v0.2.4. The release holds 805 documents and
3,972,747 words, all under CC BY 4.0 ([release notes](releases/v0.2.5.md)).

`scripts/scan-participants.py` read the 805 documents for participant data. Ten had a finding:
six name historical or public figures with their years, or a story signed "Anonim"; three are
published case reports that give only a patient's age and sex; one is a false match. The project
owner decided on 2026-12-29 to keep all ten.
