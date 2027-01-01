# Provenance and license evidence

Every published document says where it comes from (`source_id`, `url`, `snapshot`, `fetch_date`),
under which license (`license`, `license_url`, `rights_basis`), what the license claim rests on
(`license_evidence`) and which code wrote it (`pipeline_version`). This page describes the records
that back those fields up: dated copies of the pages licenses rest on, content digests, and the run
records published with each release (decision F2-13, license policy §6.1).

## Why keep evidence

Creative Commons licenses and the CC0 waiver cannot be revoked: content taken under a license can
still be used under it after the licensor changes the terms or removes the content. What can be
lost is the proof of what the terms were on the day the content was taken. So each run keeps:

- a dated copy of the page the source's license rests on (`license_snapshot_sha256`);
- the SHA-256 of the source content each document was made from (`content_sha256`), which ties the
  license to that content. If the same address is taken again later and its content has changed,
  the new content is judged under the license of the day it was taken.

A copy does not help when the licensor had no right to license the content (for example a Tatoeba
sentence later marked as copied from elsewhere): such documents leave the next version and go on
the block list (`takedown.md`).

## License page copies

```
ttc license-snapshot SOURCE OUTPUT
```

saves the page that the source's `license_evidence` names, exactly as it is served, and writes a
record next to it, `OUTPUT.json`. Existing files are never overwritten, and a partial copy is never
continued: a copy comes from one response.

| Source | `license_evidence` | Page copied |
|---|---|---|
| `wikipedia`, `wiktionary`, `wikibooks` | https://dumps.wikimedia.org/legal.html | the same page |
| `tatoeba` | https://tatoeba.org/en/downloads | the same page |
| `open_web_zemin` | https://zemindergi.com/index.php/pub/openaccesspolicy | the same page |
| `open_web_kilavuzlar` | https://zaryob.github.io/kilavuzlar/about/?lang=tr | the same page |
| `open_web_kadikoy` | https://acikveri.kadikoy.bel.tr/tr/license | the same page |
| `open_web_konya` | https://acikveri.konya.bel.tr/license | the same page |
| `open_web_tuzla` | https://veri.tuzla.bel.tr/pages/license | the same page |
| `openstreetmap_wiki` | https://wiki.openstreetmap.org/wiki/Wiki_content_license | the same page |
| `mevzuat` | the page of Law No. 5846 (FSEK) on mevzuat.gov.tr | the frame that holds the law's text (`/anasayfa/MevzuatFihristDetayIframe?...`), since the page itself only frames it |
| `wikisource` | `docs/wikisource.md#works` | none: the evidence is the reviewed list in this repository, at the commit in `pipeline_version` |
| `zenodo_tr`, `zenodo_tr_2`, `zenodo_tr_3` | each record's page, https://zenodo.org/records/ID | none: the record's JSON export is kept in the capture, and its SHA-256 is `license_snapshot_sha256` (`zenodo.md`) |
| `jsonl` | given in the input | none |

The pages are declared in the code (`SourceSpec.license_page`). The record holds:

| Field | Meaning |
|---|---|
| `evidence` | The address documents carry as `license_evidence` |
| `url` | The address copied |
| `final_url` | The address of the response, after redirects |
| `status` | HTTP status of the response (always 200 for a usable copy) |
| `content_type` | `Content-Type` of the response |
| `retrieved_at` | UTC time the request started |
| `size`, `sha256` | Size and SHA-256 of the copy |

A run of a source that has a license page must name a copy:

```toml
license_snapshot = "dumps-wikimedia-legal-2026-12-18.html"

[[inputs]]
path = "../data/license-pages/dumps-wikimedia-legal-2026-12-18.html"

[[inputs]]
path = "../data/license-pages/dumps-wikimedia-legal-2026-12-18.html.json"
```

The copy and its record are side inputs: they are stored in the raw directory, checked and recorded
in the split manifest like every input, but not read as documents. Before the split stage the run
checks that the record belongs to the source's page, that the response was a 200 and that the copy
matches the record's SHA-256; the copy's file name, SHA-256 and time go into the split manifest
(`reader_config.license_snapshot`). Every kept document then gets the copy's SHA-256 as
`license_snapshot_sha256`. A document whose `license_evidence` is not the copied page stops the
run, since that would be a reader error.

Take the copy close to the date the source's data was taken. One copy can serve several runs and
sources that rest on the same page: the Wikimedia dumps' legal page serves Wikipedia, Wiktionary
and Wikibooks. Open the copy before the run: a page that renders its text with JavaScript may not
show the license in the copy, and then the copy is no evidence.

## Content digests

`content_sha256` is the SHA-256 of the source content a document was made from, taken before any
transformation; `schema.md` lists what is hashed for each source. For mevzuat, `ttc mevzuat-pack`
records the SHA-256 of each downloaded page file (`page_sha256`); a pack made before this field
existed is refused, and has to be made again from the list and the pages.

## Published records

The records of the runs behind a release are published with it, in `provenance/<version>/` of the
Hugging Face repository. After `ttc release`:

```
ttc provenance data/release/<name> data/provenance/<name> \
  --run data/interim/<source>/<run_id> [--run ...] --withheld data/withheld/<name>
```

gives one `--run` per source of the release (the run whose output is in the processed version)
and writes:

```
README.md                          what is here, run and side inputs per source, withheld files
SHA256SUMS                         the SHA-256 of every file here
runs/<source_id>/<run_id>/         run.json, inputs.txt, manifest.<stage>.json, report.<stage>.json
runs/<source_id>/<run_id>/rejections/<step>/*.jsonl.gz
side-inputs/<source_id>/<file>     the run's side inputs, as it used them
```

Before it writes anything it checks that every run is complete, that it wrote into the processed
version the release was built from (`version` in `run.json` and the release's `processed_dir`),
that every source of the release has exactly one run, that each side input still has the SHA-256
recorded in the run's split manifest, and that rejection records hold only `id`, `source_id`,
`step`, `reason` and `detail`. The folder is written to `<output>.partial` and renamed when
complete; nothing is overwritten.

The copies of license pages are withheld: redistributing a site's page may be a copyright question
of its own, so only their records (`<copy>.json`) are published, the README lists the copies with
their SHA-256, and `--withheld` puts the copies (and `withheld.json`) in a directory of their own.
That directory is kept in the organization's private dataset repository
`the-turkish-commons/provenance-withheld`, in a `<name>/` folder like the published one:

```
hf upload the-turkish-commons/provenance-withheld data/withheld/<name> <name> \
  --repo-type dataset --private --commit-message "Add <name> withheld files"
```

`--private` creates the repository as private if it does not exist yet; it has no effect on an
existing one. The published records hold the SHA-256 of every withheld copy, with the time of the
commit that published them, so a copy shown later can be checked against them without the page
itself ever being redistributed. Raw dumps and unmasked text are never published.

Upload the folder with the release (see `release.md`):

```
hf upload the-turkish-commons/the-turkish-commons data/provenance/<name> provenance/<name> \
  --repo-type dataset --commit-message "Add <name> provenance records"
```

## Raw inputs

The raw inputs of the runs behind a release (the files under `data/raw/<source>/<snapshot>/`) are
kept in the same private repository, under `raw/<source_id>/<snapshot>/`: the same path as on
the processing host. Neither the sources nor the hosts keep them for long:

- Wikimedia serves only the last four weekly CirrusSearch dumps.
- Tatoeba replaces its exports every week.
- A collected input, such as the mevzuat pack, cannot be collected again byte for byte.
- The workspaces where runs happen keep files for about 30 days.

Without its inputs a release cannot be built again. Once the runs of a release are final, check
each input against the SHA-256 in its run's split manifest (published as
`provenance/<name>/runs/<source_id>/<run_id>/manifest.split.json`) and upload it:

```
hf upload the-turkish-commons/provenance-withheld data/raw/<source>/<snapshot> \
  raw/<source_id>/<snapshot> --repo-type dataset --private \
  --commit-message "Add the raw inputs of <name>"
```

Raw inputs hold unmasked text and are never published. The inputs of v0.1, v0.1.1 and v0.1.2
(the 2026-12-13 Wikimedia dumps, the 2026-12-15 mevzuat pack and the 2026-12-12 Tatoeba export)
were archived this way on 2026-12-20.

## Limitations

- The copy shows the page as it was served to the pipeline's client, not as a browser renders it.
- No independent archive is made. Where possible, also save the page in the Wayback Machine
  (`web.archive.org`) and note the archive address in the release notes.
- Schema 0.3.0 added these fields. Documents released under schema 0.2.0 (v0.1, v0.1.1, v0.1.2)
  do not have them. Their run records are in `provenance/v0.1/`; the Wikisource runs of v0.1.1
  and v0.1.2 are in `provenance/v0.1.1/` and `provenance/v0.1.2/`. The sources of v0.1 are run
  again from fresh dumps for v0.2, so that every v0.2 document has them (decision F3-12).
