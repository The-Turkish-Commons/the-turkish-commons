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
| Restricted license | CC BY-NC\*, CC BY-ND\* | No |
| Unlicensed / unclear | No license statement, or a statement that cannot be verified | No |
| News | News sites or news-type content, whatever the license | No |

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

Excluded sources: Wikiquote (copyrighted quotations), Wikinews (news), Common Voice sentences
(platform terms and provenance concerns), parliamentary proceedings (FSEK Art. 32 limits reuse to
news reporting).

## Later sources

- CC-licensed web pages from Common Crawl, after domain-level manual verification of the license.
- CC-licensed academic articles (CC0, CC BY, CC BY-SA only), licensed per article.
- Public-domain books from other archives, after their terms are checked.

## Personal data

PII masking runs on every subset. An open license does not remove obligations under the Turkish
data protection law (KVKK).

The `mask_pii` step replaces:

- e-mail addresses with `<EMAIL>`,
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
people and the personal-data sections of the Official Gazette).

## Publication

Datasets are published as separate configurations by rights basis and license (for example
`pd_official`, `cc_by`, `cc_by_sa`), so that share-alike terms bind only their own subset.

## Takedown

See [takedown.md](takedown.md).
