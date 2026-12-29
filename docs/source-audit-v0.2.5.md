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
one request at a time, as for the v0.2.4 audit; the capture does not use the API. Of the first 624
records read, all are open access under CC BY 4.0. Most are journal articles (522); the others are
books, book sections, conference papers, theses, preprints and reports, and a few types the source
does not take: whole journal issues (11), "other" (13) and records with no subtype (8), which the
type gate rejects (`resource_type`). Eleven records give English as their language, which the
language gate rejects. Many articles come from journals that deposit their own issues on Zenodo
(Theosophia, MAS Journal of Applied Sciences, ISPEC, Chronicles of Precision Medical Researchers
and others); a few are from journals that are already TTC sources (AHARDE, Nesir, Türk Dünyası ve
Türkçe Öğretimi), and the release's deduplication against v0.2.4 keeps the copies already
published.

Five of these records hold two PDFs. One holds a Turkish and an English version, and the list names the
Turkish one. The other four hold two slightly different copies of the same article with no sign of
which is final; the list names neither, so the gate leaves them out (`several_pdfs`).

## Build and review

`scripts/prepare-v025.py` builds the release on the processing host and stops before anything is
uploaded. Its outcome is recorded here after the build, with the participant data review
(`scripts/scan-participants.py`).
