# Open-source documentation

Turkish translations of open-source projects' documentation whose license is on the
allow-list (phase 3 plan §9.2; source candidates §6-1). The `oss_docs` source
(`the_turkish_commons.sources.oss_docs`) reads one project's translation file at a pinned
commit; each project is a run with its own `source_id` and configuration:

| `source_id` | Project | Repository and file | License | Configuration |
|---|---|---|---|---|
| `godot_docs_tr` | Godot Engine documentation | `godotengine/godot-docs-l10n`, `weblate/tr.po` | CC BY 3.0 | `configs/godot_docs_tr.toml` |
| `comprehensive_rust_tr` | Comprehensive Rust | `google/comprehensive-rust`, `po/tr.po` | CC BY 4.0 | `configs/comprehensive_rust_tr.toml` |

The React documentation (Markdown/MDX) and the PHP manual (DocBook XML) need their own
readers and come in a later change. Python's documentation (PSF-2.0), The Rust Programming
Language (MIT/Apache-2.0), LibreOffice help, KDE and belgeler.org (copyleft) are left out
(source candidates §6-2, §6-3); Mozilla Support waits (§6-5).

## Inputs and provenance

A run downloads the translation file and the license file from
`raw.githubusercontent.com/<repo>/<commit>/...`, each with the SHA-256 in the configuration.
The license file is a side input: it is the license evidence and goes into the release's
provenance records. Every document carries:

- `snapshot`: `<repo>@<commit>`; `fetch_date`: the commit's date;
- `source_doc_id` and `title`: the original's file the page comes from
  (`../../docs/about/introduction.rst`, `src/pattern-matching/match.md`);
- `url`: the translation file at the commit; `license_evidence`: the license file at the
  commit;
- `attribution`: the credit line the project asks for (Godot: "Juan Linietsky, Ariel Manzur and
  the Godot community");
- `is_translation`: true. All of these are human translations of English originals (license
  policy §9-21); `doc_type` is `documentation`.

## Pages

`core.po` parses the gettext file. An entry is used unless it is the file's header (which holds
the translators' names and e-mail addresses), obsolete, `fuzzy` (the translation no longer
matches the original), untranslated, identical to the English (code, names, untranslated
text), or taken out of a code sample (a comment, a string literal or a fenced block:
`code_sample`). Comprehensive Rust licenses its code examples, comments and strings included,
under Apache-2.0, which TTC does not accept (license policy §9-20). Used entries are grouped into pages by the first file they come from, skipping mdBook's
table of contents (`SUMMARY.md`) when another file is named, and ordered by their line in the
original or, without line numbers, by their order in the `.po` file. A page's text is its
translations, one paragraph each.

`core.doc_markup` removes the original's inline markup: reStructuredText roles, links,
substitutions and emphasis for Godot; Markdown links, images, emphasis and HTML tags for
Comprehensive Rust. Inline code keeps one pair of backticks.

The reader rejects a page that is only a table of contents (`table_of_contents`) or whose text
is empty after markup removal (`empty_text`).

## Runs

At the pinned commits (2026-12-20):

| Source | Entries used | Fuzzy | Untranslated | Same as English | Code samples | Documents | Words |
|---|---|---|---|---|---|---|---|
| `godot_docs_tr` (a6c8724) | 5,498 | 2,669 | 18,761 | 2,859 | 1 | 305 | 80,107 |
| `comprehensive_rust_tr` (1d2c86a) | 1,299 | 0 | 2,896 | 218 | 228 | 250 | 16,140 |

Words are whitespace-separated, after the transform steps. Comprehensive Rust also has 361
obsolete entries; one of its pages is only the table of contents.

## Known limitations

- Both translations are partial, so many pages hold only a few translated paragraphs or
  headings: 140 of Godot's 305 documents and 128 of Comprehensive Rust's 250 have fewer than 20
  words. They are kept; the release's filters decide.
- Paragraphs come without their heading level: the `.po` file does not say which entries are
  headings.
- The code-sample rule recognises comments and string literals by their form; a translated
  code line of another form would pass.
