# v0.2.1 source review

Reviewed: 2026-12-22. The review checked each source's current license statement, robots.txt,
AI-specific exclusions, stated bulk-access terms, likely origin of text and personal-data risks.
Only the six sources explicitly marked **accept** are in the code/configuration. No permission
request is part of this review.

| Source | License and bulk access | robots / AI opt-out | Originality and personal-data risk | Decision |
|---|---|---|---|---|
| Zemin | CC BY 4.0 applies to published articles; full-text reading, downloading, copying and distribution are stated as allowed. No bulk ban found. | `Disallow: /cache/`; no AI training block or content signal. Editorial AI policy concerns confidential manuscripts and editorial work, not published content training. | Research articles/notes are stated to be original. Exclude reviews, document editions and notices; public article text may mention participants, so apply PII masking and sample review. | **Accept**: only research articles and notes, per-page license mark required. |
| Kılavuzlar | Guide text CC BY-SA 4.0; source code GPL-3.0-or-later. No bulk ban found. | `Allow: /`; sitemap available; no AI opt-out found. | Author's own Turkish work notes. Archive pages are explicitly old or awaiting verification; exclude them. Remove code and third-party blocks; mask contact details. | **Accept**: current edited guides and overviews only. |
| Kadıköy Open Data | Portal materials are CC BY 4.0; copying, adapting and redistribution are permitted with attribution. Public FAQ says selected records avoid personal, confidential and security data. No bulk ban found. | `Allow: /`; no AI opt-out found. | Dataset records can still be structured or provider-supplied. The adapter takes only human-written catalog descriptions and guidance, not dataset payloads; PII masking and sample review remain. | **Accept**: descriptions/guides only. |
| Konya Open Data | Portal materials are CC BY 4.0 and may be reused commercially with attribution. No bulk ban found. | Disallows `/api/`, `/dataset/rate/`, `/revision/` and history; crawl-delay 10 seconds; no AI opt-out found. | Portal descriptions are likely municipality-authored; downloadable rows can contain sensitive or provider-level data. Only prose descriptions/guides enter the corpus. | **Accept**: static allowed HTML paths only, 10-second interval. |
| Tuzla Open Data | Portal materials are CC BY 4.0. Terms say the municipality retains IP and grants a non-exclusive reuse license; this is not a transfer of ownership and does not itself prohibit bulk access. | Same API/rating/revision/history exclusions and 10-second crawl-delay; no AI opt-out found. | Same catalog-versus-data distinction as Konya; terms prohibit attempts to re-identify anonymized data. Do not ingest dataset payloads; retain attribution. | **Accept**: static allowed HTML paths only, 10-second interval. |
| Ulakbilge | The live open-access, publication-policy, copyright and article pages now consistently say articles from issue 98 (2026/1) onward are CC BY 4.0; a sampled issue 98 article page carries that mark. TDM is permitted under the article license and metadata are available by OAI-PMH. | The earlier same-day robots review reported a 2-second delay, allowed article pages and blocked issue-level PDF paths; no AI-training opt-out was found. Current robots bytes were not available to re-pin during the follow-up. The journal AI policy requires disclosure of generative AI use; it is not a training opt-out. | Research articles may disclose AI-assisted writing/translation and may contain third-party material. Keep only verified article types and per-article CC BY evidence; exclude disclosed AI-generated/translated text, contact/ORCID data and participant PII. | **Defer from v0.2.1**: license is no longer the blocker; the current robots snapshot/hash and a reviewed article URL manifest are missing. No permission request. |
| Daron Yöndem Turkish Blog Archive | Repository README states CC BY-SA 4.0 for the author's 2007–2018 Turkish blog archive. | GitHub's AI crawler group disallows raw, archive, tree, tarball and zipball paths used for bulk retrieval. Do not use a Git clone, API or mirror to bypass that restriction. | Mostly authored blog posts, but the archive includes events, announcements and dated/personal posts; some are obsolete and some mention named people or health. | **Reject**: source hosting path restrictions trigger the project's AI opt-out rule. |
| OpenStreetMap Wiki | Wiki text CC BY-SA 2.0; the license page describes page-history attribution and page-specific rights exceptions. No blanket bulk ban found. | `/dump/dump.xml.gz` is allowed; `/w/`, `/api/`, Special and `/index.php/` are disallowed. No AI training block or content signal observed on the dump path. | Community-written and edited. Pages may include incompatible third-party text or media; select Turkish content namespace only, strip media, reject explicit license exceptions, mask PII and review a stratified sample. | **Accept**: XML dump only, Turkish namespace-0, latest revision. |

## Pinned robots snapshots

The source adapters verify these SHA-256 values against their run inputs:

| Host | SHA-256 | Key handling |
|---|---|---|
| `zemindergi.com` | `6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf` | `/cache/` excluded |
| `zaryob.github.io` | `2144364f9ea10bba86b67275fa46545713f0711f57c4a4d9b854281307c3174d` | public guide pages allowed |
| `acikveri.kadikoy.bel.tr` | `16ceb5ee3e0dc13aa9adf31a3ebbe45a1d965b8c2b9f72eaf84e5911e140ed95` | public pages allowed |
| `acikveri.konya.bel.tr` | `303131eb2304dd489a86493199d7a46b22fad2c98b796bcb2c92968222b891c2` | API/revision/history excluded; 10 s |
| `veri.tuzla.bel.tr` | `6d6055b3c1aec1be2dc478f18250a0d805ba39e2c256b8f63f34a9042fc46533` | API/revision/history excluded; 10 s |
| `wiki.openstreetmap.org` | `66a4e381993281c9d2aa71b57cc037ad2d741b5895adb154245af156dd0bcb75` | dump path allowed; API/article paths excluded |

## Follow-up review (2026-12-22)

The earlier Ulakbilge rejection cited a 2 October 2026 license start date from a stale policy result. The current official open-access, publication-policy and copyright pages, the issue 98 page and a sampled issue 98 article page now agree on CC BY 4.0 from issue 98 (2026/1). This corrects the license finding but does not add Ulakbilge to this release: the current robots.txt bytes/hash and a reviewed article URL manifest still need to be captured before an adapter can be pinned and run. The older same-day robots review is evidence for the reported two-second delay and path distinctions, not a substitute for the current source snapshot.

Primary pages checked: [open-access policy](https://ulakbilge.com/en/acik-erisim-politikasi), [publication policy](https://ulakbilge.com/tr/yayin-politikasi), [copyright and licensing](https://ulakbilge.com/tr/telif-hakki-ve-lisans), [issue 98](https://ulakbilge.com/tr/issue/view/358), and a [sample article](https://ulakbilge.com/tr/article/view/3320). The AI policy requires authors to disclose generative AI use for writing or translation; it is a publication-integrity policy, not an AI training opt-out.

The Tuzla capture contained 92 portal pages. The portal-wide license page says CC BY 4.0, but 91 captured pages marked only generic CC BY without a version and the FAQ had no license mark. The page-level gate requires the same explicit license mark as the reviewed source profile, so all 92 were rejected and no Tuzla document enters v0.2.1. This does not change the site's review status or relax the page-level rule; a later capture can include pages that display CC BY 4.0 explicitly.

The first Konya processing pass showed that its CKAN `#onizleme` blocks contain preview rows, not just descriptions; sampled rows included names and postal addresses. Those rows are out of scope and the first processed Konya Parquet file must not be published. An intermediate adapter removed the whole `#onizleme` block from dataset descriptions. A later sample also found `/tr/showcase/` success stories, which the portal FAQ says users can submit as their own projects. Those user-contributed pages are excluded because the selected corpus scope is municipality-authored dataset descriptions and portal guidance, and the portal-wide CC BY statement alone does not resolve authorship or contribution-specific license provenance for each story. On 2026-12-23, generic extraction after preview removal forwarded only 5 of 253 pages through the repetition filter (248 rejected). Inspection of captured HTML confirmed that dataset descriptions live in the `kv-detail-head__d` field; generic extraction sometimes returned filenames or repeated navigation instead. The updated adapter reads only the unique verified description field, excludes nested previews and tables, and rejects missing or ambiguous fields without fallback. Global quality gates are unchanged. The corrected extraction retained 253 explanations (24,655 characters), but only 3 survived the standard repetition gate. Investigation showed that DataTrove's top-n-gram score includes single occurrences, which can exceed the thresholds in a short catalog description. Konya now applies those thresholds only to actually recurring n-grams, while preserving duplicate-line, longer duplicate-n-gram, language, PII, and release deduplication checks. Konya must be reprocessed and sampled again before release. Kadıköy's `section#dataset-resources` table contains catalog metadata, not resource rows; it remains in scope.

The adapter rechecks robots for the exact requested path and current source profile. Any changed
snapshot fails closed until the review and hash are updated. The files are not included in the
public corpus; their hashes and the run manifests are.

## Primary source pages

- [Zemin open access policy](https://zemindergi.com/index.php/pub/openaccesspolicy) and [submission guidance](https://www.zemindergi.com/index.php/pub/submissionguidelines)
- [Kılavuzlar about and content license](https://zaryob.github.io/kilavuzlar/about/?lang=tr)
- [Kadıköy license](https://acikveri.kadikoy.bel.tr/tr/license) and [FAQ](https://acikveri.kadikoy.bel.tr/en/faq)
- [Konya license](https://acikveri.konya.bel.tr/license)
- [Tuzla license](https://veri.tuzla.bel.tr/pages/license) and [terms](https://veri.tuzla.bel.tr/pages/terms-of-use)
- [Ulakbilge open-access policy](https://ulakbilge.com/en/acik-erisim-politikasi), [copyright and licensing](https://ulakbilge.com/tr/telif-hakki-ve-lisans), and [issue archive](https://ulakbilge.com/tr/issue/archive)
- [Daron archive README](https://github.com/daronyondem/daron-turkce-blog) and [GitHub robots.txt](https://github.com/robots.txt)
- [OpenStreetMap Wiki content license](https://wiki.openstreetmap.org/wiki/Wiki_content_license), [robots.txt](https://wiki.openstreetmap.org/robots.txt), and [dump directory](https://wiki.openstreetmap.org/dump/)

The recurrence-aware Konya rerun retained 251/253 descriptions (two genuinely repetitive texts
were rejected). A 30-document random sample contained relevant Turkish catalog descriptions;
248 processed descriptions were flagged as short. The sample also showed repeated site branding
in browser titles. The title metadata for Konya, Kadıköy, Kılavuzlar and Zemin now removes the
observed trailing branding before release adds the title as a heading. The original response hash
and attribution remain intact. OpenStreetMap Wiki titles did not show this pattern in its sample.

## Further pre-publication sample review (2026-12-23)

The title-cleaned release sample identified three issues: Kadıköy catalog metadata instead
of prose, incomplete Kılavuzlar sentences after inline code removal, and incomplete OSM text
where Wiki templates were stripped. An offline scan showed 119 nonempty CKAN notes fields
among 161 Kadıköy dataset pages; 42 have no notes. Only unique nonempty description fields
are used, with the short-catalog repetition rule shared with Konya. Kılavuzlar drops dependent
prose blocks rather than only the code token. OSM rejects explicit machine-translation notices,
marks explicit translations, and drops lines made incomplete by omitted inline Wiki constructs.
Unmarked translation status remains unknown. Konya and Zemin outputs are unchanged. All three
modified sources require a fresh run and sample review before upload.
