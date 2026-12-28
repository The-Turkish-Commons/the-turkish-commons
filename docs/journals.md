# Open-access journals (v0.2.2, v0.2.3, v0.2.4)

Research articles from Turkish open-access journals on Open Journal Systems (OJS), read from each
article's own PDF galley. The sources passed the v0.2.2 and v0.2.3 source audits
(`source-audit-v0.2.2.md`, `source-audit-v0.2.3.md`, `source-audit-v0.2.4.md`); the PDF reading
rules are in `pdf.md`.
Code: `sources.journal` (capture and reader), `core.journal` (OAI records and article page
gates), `core.pdf`.

## Sources

| Source ID | Journal | Scope |
|---|---|---|
| `journal_dede_korkut` | Dede Korkut Türk Dili ve Edebiyatı Araştırmaları Dergisi | articles whose page carries CC BY 4.0 (most older ones do not) |
| `journal_nesir` | Nesir: Journal of Literary Studies | |
| `journal_language_and_awareness` | International Journal of Language and Awareness | |
| `journal_turk_dunyasi_ve_turkce_ogretimi` | Türk Dünyası ve Türkçe Öğretimi | |
| `journal_ijesos` | International Journal of Educational and Social Sciences | |
| `journal_turkad` | Türkiye Araştırmaları Dergisi | |
| `journal_sosyal_gelisim` | Sosyal Gelişim Dergisi | |
| `journal_dil_ve_kultur_calismalari` | Disiplinlerarası Dil ve Kültür Çalışmaları | |
| `journal_tdei` | Türk Dili ve Edebiyatı İncelemeleri Dergisi | |
| `journal_burana` | BURANA - Türkoloji Araştırmaları Dergisi | |
| `journal_tamga` | TAMGA - Türkiye Göstergebilim Araştırmaları Dergisi | |
| `journal_jomra` | Journal of the Music Research Association | |
| `journal_ulakdil` | UlakDil | |
| `journal_sublime_porte` | Sublime Porte | |
| `journal_turkeri` | Türkeri Dil ve Edebiyat Dergisi | |
| `journal_balkan_spectrum` | Balkan Spectrum Journal | |
| `journal_ulakbilge` | Ulakbilge Sosyal Bilimler Dergisi | issue 98 (2026/1) onward; earlier issues are CC BY-NC-ND |
| `journal_idil` | idil Sanat ve Dil Dergisi | issue 123 onward; earlier issues are CC BY-NC-ND |
| `journal_tead` | Türk Edebiyatları Araştırma Dergisi (TEAD) | not OJS: articles from the volume pages, Turkish PDF galley `(tr)` |
| `journal_tarih_tetkikleri` | Tarih Tetkikleri Dergisi | v0.2.3 |
| `journal_sportif_bakis` | Sportif Bakış: Spor ve Eğitim Bilimleri Dergisi | v0.2.3 |
| `journal_nortis` | Nortis Journal of Sports Sciences | v0.2.3; Turkish articles only (most are English) |
| `journal_ated` | Araştırma Temelli Etkinlik Dergisi (ATED) | v0.2.3; **CC BY-SA 4.0**, articles from 2021 on, in the `cc_by_sa` subset |
| `journal_aharde` | Uluslararası Ahıska Araştırmaları Dergisi (AHARDE) | v0.2.4 |
| `journal_atlantis` | ATLANTİS Uluslararası Tarih Dergisi | v0.2.4 |
| `journal_turmr` | Turkish Management Review | v0.2.4 |
| `journal_fsm` | FSM İlmî Araştırmalar İnsan ve Toplum Bilimleri Dergisi | v0.2.4; **CC BY-SA 4.0** by the conflicting-signals rule, `cc_by_sa` subset |
| `journal_ibn_haldun` | İbn Haldun Çalışmaları | prepared for v0.2.4 (**CC BY-SA 4.0** by the conflicting-signals rule) but not in it: the site did not answer on 2026-12-28 |

FSM İlmî Araştırmalar and İbn Haldun Çalışmaları state CC BY 4.0 on their article records and
pages, but their own license text points to CC BY-SA 4.0 (FSM's license block on every page links
the CC BY-SA 4.0 deed under a CC BY badge; İbn Haldun's copyright notice adds a "same license"
condition to its CC BY 4.0 statement). By the conflicting-signals rule of the content policy their
documents carry CC BY-SA 4.0 and go to the `cc_by_sa` subset (`Scope.stricter_license`): records,
pages and PDFs may state either of the two licenses, and any other license, NC or "all rights
reserved" statement still rejects the article. FSM names its research section "Araştırmalar ve
İncelemeler".

Every other journal is CC BY 4.0 except ATED, which licenses its articles under CC BY-SA 4.0 from 2021
on (CC BY 4.0 before, but those records carry no license and stay out). Each gate below checks the
journal's own license: for ATED, CC BY-SA 4.0 in the OAI record and on the page, and no other
license statement in the PDF. ATED names its research sections by field ("Science Education
Research Articles"); its profile lists them (`Scope.research_sections`).

`journal_zemin` reads Zemin's full text (2021 onward, without the "Belgeler" section) under the
existing source ID `zemin`. An additive release cannot refresh an existing source, so it is
prepared and reviewed in v0.2.2 and waits for the next full release.

Left out: Bilgi Dünyası (its article PDFs answer with a bot check; the project owner decided on
2026-12-23 that a persistent block drops a source), Folklor/Edebiyat and Ankara Araştırmaları (no
article-level license mark). İbn Haldun Çalışmaları was left out in v0.2.2 for its conflicting
license signals; it is prepared under the conflicting-signals rule, but its site did not answer the
v0.2.4 build, so it waits for a later release. The v0.2.3 audit
records the candidates that failed its review.

TEAD has no OAI-PMH. Its capture reads the archive page and each volume page (saved in
`archive/`), takes every article listed, and fetches the article's Turkish PDF (`(tr).pdf`). Its
pages tag every article "english", the site's interface language, so the page language gate does
not apply; language identification on the text decides. Its robots.txt address answers HTTP 200
with an HTML page that has no rules; that page is pinned as served.

## Capture

```
uv run ttc journal-capture JOURNAL ROBOTS OUTPUT_DIR --fetch-date YYYY-MM-DD [--resume]
```

1. The pinned robots.txt (its SHA-256 is in the journal's profile) must be the one given;
   otherwise nothing is requested. Every request path is checked against it for TTC and for every
   AI-training crawler; `Crawl-delay` raises the journal's minimum interval (1 s; 2 s for Ulakbilge
   and idil). Requests go one at a time, from the TTC user agent.
2. The OAI-PMH `ListRecords` responses (`oai_dc`) are saved in `oai/` as served. Each record gets a
   scope decision in `candidates.jsonl`: `deleted`, `oai_license` (no URL of the journal's license,
   or of its stricter license, in `dc:rights`), `article_type` (book review, review article, editorial, interview,
   translation, document edition, notice, correction, obituary), `language`, `no_galley`,
   `issue_out_of_scope`, `year_out_of_scope`, or in scope.
3. For each record in scope, the article landing page is fetched. If it passes the page gates
   (below), the article's own PDF galley is fetched (`/article/download/ID/GALLEY`); whole-issue
   files are never requested. Of several galleys, the one the page labels as Turkish ("pdf
   (Türkçe)") is read if exactly one is, and otherwise the first (ATED lists each article's
   English translation first). Both go into `articles.jsonl.gz`, one gzip member per article.
4. A 401, 403 or 429 answer, or a bot-check page, stops the journal (`blocked.json`, exit code 3).
   Nothing is retried around a block. `--resume` continues an interrupted capture.

## Gates

The reader re-applies every gate, so a capture cannot bring in what the rules leave out.

- **Page license:** the article's own license, from `DC.Rights` or a license mark that is not in
  the site's footer, header or sidebar, must be exactly the journal's license (CC BY 4.0; CC BY-SA
  4.0 for ATED) and the only license on the page (`license_signal_missing`, `license_mismatch`,
  `license_conflict`). A site-wide footer is not evidence. For FSM and İbn Haldun the page may
  carry CC BY 4.0, CC BY-SA 4.0 or both, and nothing else; their documents carry CC BY-SA 4.0.
- **Article type:** the page's section (`DC.Type.articleType`) must be a research article or note,
  or one of the journal's reviewed research sections (`article_type`).
- **Language:** the page's language tag must be Turkish when present (`language`); the language
  identification step still runs on the text.
- **Attribution:** the page must name the authors (`author_attribution_missing`). Each document's
  `attribution` is "Authors; Journal, DOI link (or article URL)".
- **AI opt-outs:** page `noai` / `tdm-reservation` signals, robots.txt AI-crawler blocks and
  `ai-train=no` (`ai_opt_out`).
- **PDF:** `pdf.md`: `not_pdf`, `too_large`, `too_many_pages`, `timeout`, `unreadable`,
  `no_text_layer`, `pdf_license_conflict`, `ai_generated`, `garbled_text`, and `too_short`
  (under 1,500 characters of body text).

Each kept document has `doc_type` `research_article`, the PDF's SHA-256 as `content_sha256`, and
the journal's license page as `license_evidence`, with its dated copy's SHA-256. Its title is the
page's `citation_title`, which is in the article's own language, or `DC.Title` if there is none.

## Runs

`configs/journal_<key>.toml` runs one journal. The robots.txt and license page copies go in
`data/robots/` and `data/license-pages/` (`ttc license-snapshot journal_<key> OUTPUT`).
Participant data in survey, interview and fieldwork articles is reviewed in samples (`review.md`);
informant lists and author blocks are removed by the reader ([pdf.md](pdf.md)).

`scripts/prepare-v022.py` builds the v0.2.2 candidate on a processing host: for every journal
except Zemin it fetches robots.txt and checks it against the reviewed copy, saves the license
page, captures the journal, runs it with a dated copy of its config, and then assembles the
additive release on v0.2.1 and runs `scripts/publish-release.sh --check-only`. It uploads
nothing. A journal that blocks the capture stops the script (exit status 3); it is reported and
dropped, never retried another way. `scripts/prepare-v023.py` does the same for the four v0.2.3
journals, on the v0.2.2 parent, and `scripts/prepare-v024.py` the five v0.2.4 journals and the
Zenodo source ([zenodo.md](zenodo.md)) on the v0.2.3 parent. It tries a host that does not
answer (a timeout, a reset connection, a server error) three times, 30 s and 120 s apart, and then
leaves that source out and reports it (`DROPPED KEY: unreachable`) instead of stopping.
