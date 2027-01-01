# Content policy

This is the English summary of the TTC content and licensing policy. It is not legal advice.

## Core rule: allow-list

Common Crawl does not claim ownership of the content it crawls, and the license of a corpus does not
transfer to the documents inside it. Under Turkish copyright law (FSEK), protection does not depend
on registration or a © notice, so ordinary web text (blog posts, forum messages, product
descriptions) can be protected just like news.

TTC therefore works from an allow-list: a document is included only if it has an affirmative legal
basis. A document without a demonstrable basis is excluded.

## Inclusion conditions

A document is included only if **all three** hold:

1. It raises no personal-data or anonymization concern.
2. The source's terms allow redistribution without problems.
3. Its license or legal status is certain.

If any condition is doubtful, the document is held back.

The license allow-list is implemented in `src/the_turkish_commons/core/licenses.py` and enforced by
the `SchemaValidator` step before anything is written (see [schema.md](schema.md)).

## Content classes

| Class | Definition | Included? |
|---|---|---|
| Public domain | Term expired. FSEK: life + 70 years, counted from 1 January after the author's death. As of 2026: authors who died in 1955 or earlier | Yes |
| Official text | Officially published texts named in FSEK Art. 31: kanun, tüzük, yönetmelik, tebliğ, genelge | Yes. Court decisions: not for now. Texts not named in Art. 31 (Constitution, decree-laws, presidential decrees, treaties, directives, board decisions): out of scope |
| Open license | CC0, CC BY, CC BY-SA and equivalent Open Definition licenses | Yes. CC BY-SA in a separate subset |
| Software and copyleft licenses | MIT, Apache-2.0, BSD, PSF-2.0; GFDL, MPL, GPL | Not for now (see [Software and copyleft licenses](#software-and-copyleft-licenses)) |
| Restricted license | CC BY-NC\*, CC BY-ND\* | No |
| Unlicensed / unclear | No license statement, or a statement that cannot be verified | No |
| News | Every page of a news publisher, and news-type pages on other sites, whatever the license | No (see [News](#news)) |

## Conflicting license signals

Decision of the project owner, 2026-12-28 (v0.2.4). When a source's own license signals disagree
and every one of them is a license TTC accepts (for example CC BY 4.0 on the article records and
pages, and a CC BY-SA 4.0 link or a "same license" condition in the journal's license text), TTC
takes the stricter one, CC BY-SA, and puts the documents in the `cc_by_sa` subset. Whoever follows
the CC BY-SA terms also meets those of CC BY. The rule does not apply when any of the signals is
NC, ND, "all rights reserved" or any other license that is not accepted: the source, or the
document, is then left out as before. Each source that uses the rule names it in its profile and
on the dataset card (`journals.md`). From v0.2.5 the Zenodo sources of the second and later
record lists (`zenodo_tr_2`, `zenodo_tr_3`) apply it to each document: a CC BY 4.0 record whose PDF
states CC BY-SA 4.0 (`zenodo.md`).

## News

News is content that reports current events, or that is written to be passed on to the press and
the public about them. A *news publisher* is a site whose main business is publishing it.

- **News publishers:** no page of a newspaper, news site, news agency, TV or radio station, sports
  or celebrity news site, local news site, press-release service or news aggregator is included,
  whatever its license. This covers their opinion columns, interviews and supplements too.
- **Other sites:** even where the site's license is verified, these pages are excluded:
  - news-type pages: event reports, match results and match reports, transfer and celebrity news,
    weather and market bulletins;
  - press releases and press statements;
  - the news, announcement and press sections of institutions ("Haberler", "Duyurular", "Basın",
    "Basından");
  - a piece that says it was first published by a news publisher, such as a newspaper column
    copied to a blog.
- **Included**, on a site whose license is verified and that is not a news publisher:
  - opinion pieces and essays (a personal blog, an association, a think tank), even on a current
    topic, if they were first published there;
  - the lasting information pages of institutions: guides, reports, course notes, explanations of
    legislation.
- Openly licensed news is excluded as well, Wikinews included.
- When in doubt, a page counts as news.
- Wikipedia articles about current events are encyclopedic, not news, and are kept.
- Public-domain historical newspapers are outside this rule and will be decided separately.

Why:

- News is among the most contested content in web corpora.
- News sites carry agency copy and material from other outlets, which the site's own open license
  cannot cover. This is also why openly licensed news is excluded.
- News names private people, often with criminal or health details, which are special categories
  of personal data under KVKK.
- Announcements and press releases are short-lived, and announcements often carry lists of names
  (exam results, appointments, grants). Drawing the line between an announcement and a news item
  page by page would be costly and error-prone, and little is lost by leaving them out.

Whether a site is a news publisher is decided during the domain-level manual verification that
every web domain gets anyway. On other sites, page-level signals exclude news-type pages: schema.org
`NewsArticle` markup, section names in the URL path, agency credits and a register classifier.
Any one signal is enough.

## Source-specific rules

- **Turkish Wikipedia:** article namespace only; disambiguation pages are excluded. Articles
  about living people are excluded:
  - articles in the category "Yaşayan insanlar", in every case;
  - articles whose Wikidata item is a human (P31=Q5) with no date of death (P570), unless the
    person was born before 1900 (P569) or the article is in a death category ("… ölenler").
    Without a date of birth, and without a death category, the article is excluded.

  Names of living people that occur in other articles are kept. Reference lists, notes, external
  links, "see also" sections and galleries are removed from the text (see `wikipedia.md`).
- **Legislation:** only Art. 31 types. Signature blocks are removed. Sections of the Official
  Gazette that carry personal data (appointments, judicial section, announcements, individual
  decisions) are excluded. Downloads respect robots.txt and a conservative request rate.
- **Wiktionary:** cited quotations are removed; only definitions and editor-written examples remain.
  Example sentences whose origin cannot be determined are also removed.
- **Wikibooks:** pages with other licenses or quoted third-party content are excluded.
- **Tatoeba:** CC BY 2.0 FR (recorded as `LicenseRef-CC-BY-2.0-FR`, since it is not on the SPDX
  License List); the author and sentence ID are kept for every sentence.
- **Wikisource:** original Turkish works only, by authors who died in 1955 or earlier. No
  translations. No transliterations from Ottoman Turkish.
- **Directly sourced open web pages:** the v0.2.1 review accepts Zemin research articles and notes,
  current Kılavuzlar guides, public-data catalog descriptions from Kadıköy/Konya/Tuzla, and
  Turkish namespace-0 pages from the OpenStreetMap Wiki dump. HTML pages must carry their exact
  source license mark; Zemin pages also need article-author metadata for CC BY attribution. The
  Wiki dump is covered by its verified CC BY-SA 2.0 site license, with marked per-page exceptions
  rejected. Robots rules and page-level AI/TDM opt-outs are checked; individual source limits are
  in [open-web.md](open-web.md) and [openstreetmap-wiki.md](openstreetmap-wiki.md).

Excluded sources: Wikiquote (copyrighted quotations), Wikinews (news), Common Voice sentences
(platform terms and provenance concerns), parliamentary proceedings (FSEK Art. 32 limits reuse to
news reporting).

DergiPark (`dergipark.org.tr`, the Turkish journal platform run by TÜBİTAK ULAKBİM) is excluded too.
Decision of the project owner, 2026-12-29. DergiPark's robots.txt sets out rules for automated
tools: search is for individual queries made on behalf of a user, not for bulk harvesting, crawling
or archiving; requests go one at a time, at most one every two seconds; and full-text PDFs are not
to be bulk downloaded. Building a corpus is bulk harvesting, so TTC sends DergiPark no requests for
corpus work and takes no full text from it, even of articles under an accepted CC license, and
DergiPark is not planned as a direct source. A journal whose articles are only on DergiPark fails
the source audit for that reason.

## Software and copyleft licenses

Text under a software license or a copyleft license is not included for now:

- Permissive software licenses (MIT, Apache-2.0, BSD, PSF-2.0) are not on the Open Definition's
  list of conformant licenses, which sends software to the Open Source Definition instead; TTC's
  definition of an open license is the Open Definition 2.1. The candidate volume is small as well
  (the Python documentation and the Rust book, about 74,000 words in Turkish).
- MPL and GPL are software licenses too. The GFDL conforms only without invariant sections and
  cover texts, and a modified version needs its own title, a list of the people who changed it, an
  unchanged copy of the license and a "History" section; TTC changes every text it takes, so that
  burden would fall on each document.
- Wikimedia content is licensed under both CC BY-SA and the GFDL; TTC takes it under CC BY-SA.

The question will be reopened for a single source of at least one million words, and for the GFDL
only without invariant sections.

## Translations

- A human translation is included under its source's license. If the source says that a document
  is a translation, `is_translation` is `true`; otherwise it is null, which does not mean that the
  document is not one (`schema.md`).
- The Wikisource rule stays as it is: no translations. There the basis is the public domain, and a
  translator's rights are protected separately.
- Text known or marked to be machine-translated or generated by a language model is not included.
  A source whose machine translations cannot be told apart from the rest is held back. On the web,
  machine-translation and generated-content farms are rejected in the domain review.

## Web pages (Common Crawl)

Web pages are taken from Common Crawl's archive, only from domains that were reviewed and
approved one by one, and only if each page carries the approved license itself. No request is sent
to the sites: the crawl is the evidence.

### Domain review

A review file is prepared for each candidate domain from the crawl's own evidence: the pages that
state the license and where on the page they state it, the page that shows who runs the site
(about, contact), sample pages, the site's `robots.txt` as the crawler saw it, possible reasons for
rejection and a recommended decision. The file may be prepared with the help of an AI model; the
project owner decides on every domain, and no domain is accepted without that approval. Evidence is
recorded by WARC record location and SHA-256.

A domain is accepted only if **all** of these hold:

1. The license statement is site-wide and covers all the text, such as a footer saying that the
   site's content is licensed under CC BY 4.0. A statement that covers only an image, a theme or a
   single post is not enough.
2. The statement comes from the site's owner. On a site with many authors, the site's terms say
   that the authors' content is offered under the same license.
3. The license is on the accepted list below.
4. The site falls into none of the rejection classes below.

A site that meets these conditions on one path only (for example `/blog/`) is accepted for that
path.

| Code | Rejected |
|---|---|
| `news_publisher` | News publishers ([News](#news)) |
| `ugc_platform` | Forums, question-and-answer sites, comment and upload platforms: license laundering and personal data |
| `mirror` | Mirrors and copies of Wikipedia and other Wikimedia projects, and content farms that copy other sites. Wikipedia mirrors would bring back the biographies of living people that the Wikipedia source leaves out |
| `covered_elsewhere` | Sites another TTC source takes: Wikimedia domains, open-source documentation (taken from its repository) and academic journal platforms (taken per article) |
| `license_scope` | The license covers only images or a part of the site, or its scope is unclear |
| `license_not_allowed` | NC or ND, or another license that is not accepted |
| `machine_generated` | Machine-translated or generated content farms ([Translations](#translations)) |
| `ai_opt_out` | The site opts out of AI training (below) |
| `personal_data` | Sites whose content is essentially personal data: lists of people, exam results, obituaries, people directories |

Each decision is recorded in the repository with its code, the license and its version, the WARC
locations and SHA-256 of the pages that state it, the site's owner as the site names it, the
attribution line, the `robots.txt` result, the review and approval dates and the crawl.

An approval covers crawls from at most 12 months before to 12 months after the review. A domain
whose approval has run out is reviewed again before newer crawls are taken.

### Page-level gates

On an approved domain, a page is still left out if:

- its WARC record does not match its digest, or the crawler truncated it;
- the page's own copy does not carry the approved license mark (a page with another license is
  left out as a mismatch);
- the page opts out of AI training (below);
- it shows a news signal ([News](#news));
- no text is left after extraction.

Comments are not taken: their authors' text may not fall under the site's license.

### Accepted licenses

- CC0 1.0; CC BY and CC BY-SA 2.0 to 4.0, including their ported versions (such as 3.0 DE). Each
  version is added to the license allow-list (`core/licenses.py`) with the address of its legal
  text, by a pull request, once it is actually seen on approved pages. Version 1.0 licenses are
  judged by hand.
- NC and ND licenses are not accepted.
- The Public Domain Mark alone is not enough: it says that a work is already in the public domain
  and grants no rights, so it needs the work's own status to be checked, as for Wikisource.
- Versions 3.0 and earlier give no time to cure a breach of their terms, so attribution lines are
  checked on a sample before a release.

### AI opt-out

A license is necessary but not sufficient: a site's stated wish not to be used for AI training is
respected as well.

- **Domain:** the domain is left out if the `robots.txt` the crawler saw closes the site, or the
  approved path, to a crawler on a versioned list of AI training crawlers (GPTBot, ClaudeBot,
  anthropic-ai, CCBot, Google-Extended, Applebot-Extended, Bytespider, meta-externalagent,
  cohere-ai, …), or says `Content-Signal: ai-train=no` or `Content-Usage: train-ai=n`. If the
  project owner sees a new opt-out in the live `robots.txt` on the day of approval, the domain is
  left out as well.
- **Page:** a page with `noai` in its robots meta tag, or `tdm-reservation: 1` in a meta tag or an
  HTTP header, is left out.

### Takedown

A site owner can ask for their domain to be removed (see [takedown.md](takedown.md)): the domain
goes on the block list by its SURT prefix and leaves the next version.

## Later sources

- CC-licensed academic articles (CC0, CC BY, CC BY-SA only), licensed per article. Since v0.2.4
  this includes open-access publications deposited on Zenodo, each under its own record's
  license ([zenodo.md](zenodo.md)).
- Public-domain books from other archives, after their terms are checked.

## Personal data

PII masking runs on every subset. An open license does not remove obligations under the Turkish
data protection law (KVKK).

The `mask_pii` step replaces:

- e-mail addresses with `<EMAIL>`,
- ORCID iDs that pass the ISO 7064 MOD 11-2 check, with their `orcid.org` address, with `<ORCID>`,
- IBANs that pass the mod-97 check with `<IBAN>`,
- TC identity numbers that pass the checksum with `<TCKN>`,
- Turkish landline and mobile numbers with `<PHONE>`. Corporate (0850), toll-free (0800) and
  premium (0900) numbers are not personal data and are kept.
  A number in brackets with its country or area code (`(+90 312) 204 77 17`) is masked whole, and
  so is each further number or extension written right after a masked one (`<PHONE> / 212 87 52`,
  `<PHONE>/<PHONE>/212 87 52`, `<PHONE>-26`), so that no part of any is left.

Numbers are only masked when they match these formats and checks, so that law numbers, dates, amounts
and tax numbers are left alone. Names and postal addresses are not masked by this step; sources where
they matter are excluded or filtered at source level (for example, Wikipedia biographies of living
people and the personal-data sections of the Official Gazette, and in journal articles the author
information block and the names, ages and places of fieldwork informants; see [pdf.md](pdf.md)).

## Publication

Datasets are published as separate configurations by rights basis and license (for example
`pd_official`, `cc_by`, `cc_by_sa`), so that the share-alike terms of the documents bind only their
own subset. The compilation layer is CC BY-SA 4.0 as a whole (see
[Compilation license](#compilation-license)).

## Compilation license

Decision of the project owner, 2026-12-30 (policy v0.19 §6.2), for every release.

- **Scope:** the compilation of The Turkish Commons (the selection and arrangement of the
  documents, and any database right under FSEK Additional Art. 8), the dataset card TTC writes and
  the provenance records.
- **License:** [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode).
- **Attribution:** "The Turkish Commons (vX.Y),
  https://huggingface.co/datasets/the-turkish-commons/the-turkish-commons, CC BY-SA 4.0", with
  the release name in place of vX.Y.
- **Documents keep their own licenses:** `cc_by` documents their CC BY license, `cc_by_sa`
  documents their CC BY-SA license, `pd_official` documents the public domain or FSEK Art. 31. The
  compilation license adds no conditions to the documents and claims no rights in public-domain or
  official texts. The code stays under the Apache License 2.0.
- **Why one license:** TTC is not the rights holder of the documents, and CC BY and CC BY-SA forbid
  imposing further restrictions on recipients, so an NC license or a "commercial use only for TTC"
  condition is not possible. A compilation that contains `cc_by_sa` documents can in practice only
  be licensed under CC BY-SA 4.0 (Section 4(b)), and a single license was chosen for the whole
  compilation.
- **Cost:** whoever redistributes `cc_by` or `pd_official` documents as a substantial part of the
  compilation shares that compilation layer under CC BY-SA 4.0. Single documents, and text taken
  from their sources, are not bound by this.
- **Limits (not legal advice):** it is unclear whether TTC holds a right in the compilation under
  FSEK Art. 6 or Additional Art. 8; without one, the license has no basis at this layer. The
  attribution condition arises when the material is shared; it most likely does not reach someone
  who only trains a model on the data without redistributing it.
- **Where it is stated:** `ttc release` writes the compilation license and the attribution line
  into the "Licenses and attribution" section of the dataset card; the card's YAML keeps
  `license: other`, because the documents are mixed-licensed.

## Takedown

See [takedown.md](takedown.md).
