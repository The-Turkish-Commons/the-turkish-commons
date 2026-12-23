# Fedora guides (`fedora_docs_tr`)

The Turkish translations of two Fedora guides, the Installation Guide and the System
Administrator's Guide (phase 3 plan §9.2). They are human translations of the English guides
(`is_translation = true`), in the `cc_by_sa` subset.

## Where the files come from

Fedora translates its documentation on Weblate (`translate.fedoraproject.org`) and keeps the
translations of the two guides in localization repositories on Forgejo:
`forge.fedoraproject.org/localization-docs/fedora-install-guide` and
`.../fedora-system-administrators-guide`. TTC takes the guides' `po/tr/` files at pinned commits
(`sources/fedora_fetch.py`, `GUIDES`): the tree listing comes from the forge's API, each file
from its raw-file address, about one request a second (the forge's robots.txt asks for a
one-second crawl delay and closes nothing else).

```bash
uv run ttc fedora-fetch data/fedora/fetch           # resumable
uv run ttc fedora-pack data/fedora/fetch data/fedora/fedora-guides-tr.tar --fetch-date 2026-12-20
uv run ttc run configs/fedora_docs_tr.toml
```

`fedora-pack` writes one tar: `manifest.json` first (`format = "ttc-fedora-docs/1"`; for each
file its path, guide, version, page, address, SHA-256, license, license evidence and its SHA-256,
attribution and fetch date), then the files, with fixed modes and times, so the same files make
the same tar. Navigation files (`nav.po`) are not packed.

The documentation projects on Weblate itself are not taken. That site's robots.txt allows only
its project pages, exports and sitemaps (`Disallow: /` with a list of `Allow` lines), so its API
and download addresses are closed to crawlers, and the components' licenses (CC BY-SA 3.0 for
most, 4.0 for some, as Weblate gives them) could not be read from the pages it allows. The phase 3
volume measurement first read those projects through the API (19,708 words), which robots.txt
does not allow; that is recorded as a deviation in the phase 3 plan, and those files are not used.

## License

Each guide version has a Legal Notice page (`pages/_partials/Legal_Notice.po`) whose English text
says that "the text of and illustrations in this document are licensed by Red Hat under a
Creative Commons Attribution–Share Alike" license and names the Fedora Project as the
"Attribution Party". `fedora-pack` reads the version from it: the Installation Guide f26–f34 and
every System Administrator's Guide version name CC BY-SA 3.0 Unported, the Installation Guide
f35–f36 CC BY-SA 4.0 International. A version without the page stops the pack. Each document's
`license_evidence` is that page's address at the commit and `license_snapshot_sha256` its SHA-256.
The notice asks that the URL of the original version be given: `attribution` names the original's
repository (from the localization repository's README) and the translators.

The repositories have no license file of their own; docs.fedoraproject.org's footer says "All
Fedora Documentation content available under CC BY-SA 4.0 or, when specifically noted, under
another accepted free and open content license", and the Legal Notice is that note.

## Documents

The reader (`sources/fedora_docs.py`) reads the manifest and checks every file against its
SHA-256. Versions repeat most pages, so each page (a guide and its path under the version) is
read from one version: the one with the most words of usable translation, and of equal ones the
newest (`fNN` by number, `rawhide` after them, `main` or `master` before them). The newest
versions are often barely translated: taking only the newest file of each page gave 41 documents
in a first run, against 90 this way.

Entries are those of `core.po` (not the header, obsolete, fuzzy, untranslated or unchanged), and
po4a's type comments leave out listing and passthrough blocks and image macros (`non_prose`).
Inline AsciiDoc becomes plain text (`core.doc_markup.asciidoc_inline`): links and cross
references keep their text (or the address when they have none), `kbd:`, `btn:` and `menu:` their
labels, footnotes their text in parentheses; index terms and inline images are removed; roles and
emphasis keep their words; `"`…`"` becomes curly quotes; inline code keeps its backticks; and
Asciidoctor's built-in attributes (`{blank}`, `{nbsp}`, …) are replaced. Entries are joined with
blank lines. `title` is the page's level-0 title when it is translated; `source_doc_id` is
`<guide>/<version>/<original file>`. The Legal Notice pages are rejected as `legal_notice`.

A page whose translated text is mostly the headings of untranslated sections is rejected as
`headings_only`: one with no words outside its section and block titles (po4a `type: Title` and
`type: Block title`), or fewer than 10 such words per title (`BODY_WORDS_PER_HEADING`). The rule
was set after the hand check below, from its verdicts.

## First run (2026-12-20)

Forge commits 94fbe37065 (Installation Guide) and 3019d2fd97 (System Administrator's Guide):
1,253 files packed (550 and 703), tar SHA-256 `6f76edf8…`. 95 files were read (one per page),
92 documents: 2 Legal Notice pages and 20 `headings_only` pages rejected, **70 documents, 57,525
words** (47 and 23; 35 under CC BY-SA 3.0, 35 under 4.0). GlotLID ran in flag mode and flagged
none.

The volume measurement counted 67,005 words for the two guides (every translated entry, once
across versions, code blocks included); the reader keeps one version of each page and leaves out
code, so it has fewer.

## Hand check (2026-12-20)

The project owner read 30 documents drawn before the `headings_only` rule (`ttc review-sample`,
seed 0): 19 good, 10 unclear and one without a verdict. All 10 unclear pages were lists of
section headings such as "Ek Kaynaklar / Kurulu Belgeler", left from sections that are not
translated; one of them had a single sentence besides. The rule rejects those 10 and keeps the 19
good pages (the shortest are chapter introductions of one sentence, 18 and 21 words under one
title) and the page without a verdict (666 words). An unresolved project attribute (`{OSORG}`)
was judged acceptable.

## Known limitations

- Project attributes such as `{PRODUCT}`, `{MAJOROS}` or `{PRODVER}` are defined outside the
  translation and stay as written, rather than guessed: 185 of them in 48 documents (`{PRODUCT}`
  132, `{MAJOROS}` 27, `{MAJOROSVER}` 12, `{PRODVER}` 6, `{OSORG}` 3, others 5).
- Tables keep AsciiDoc's cell separators (`|a|b`).
- Markup that the translators broke (one `[` closed by `}`) stays as written.
- 11 documents have fewer than 50 words (short pages, such as chapter introductions).
