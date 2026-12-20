# Open-source documentation

Turkish translations of open-source projects' documentation whose license is on the
allow-list (phase 3 plan §9.2; source candidates §6-1). The `oss_docs` source
(`the_turkish_commons.sources.oss_docs`) reads one project's translation file at a pinned
commit; each project is a run with its own `source_id` and configuration:

| `source_id` | Project | Repository and file | License | Configuration |
|---|---|---|---|---|
| `godot_docs_tr` | Godot Engine documentation | `godotengine/godot-docs-l10n`, `weblate/tr.po` | CC BY 3.0 | `configs/godot_docs_tr.toml` |
| `comprehensive_rust_tr` | Comprehensive Rust | `google/comprehensive-rust`, `po/tr.po` | CC BY 4.0 | `configs/comprehensive_rust_tr.toml` |
| `react_docs_tr` | React documentation | `reactjs/tr.react.dev`, `src/content/**/*.md` | CC BY 4.0 | `configs/react_docs_tr.toml` |

The PHP manual (DocBook XML) needs its own reader and comes in a later change. Python's documentation (PSF-2.0), The Rust Programming
Language (MIT/Apache-2.0), LibreOffice help, KDE and belgeler.org (copyleft) are left out
(source candidates §6-2, §6-3); Mozilla Support waits (§6-5).

## Inputs and provenance

A `po` run downloads the translation file and the license file from
`raw.githubusercontent.com/<repo>/<commit>/...`, each with the SHA-256 in the configuration.
The license file is a side input: it is the license evidence and goes into the release's
provenance records.

A `tree` run (React) reads the repository at the commit as a tar made with
`git archive --format=tar <commit>` (the command is in the configuration). `git archive` gives
the same bytes for the same commit, so the configuration names the tar's SHA-256; the run copies
it from `data/oss/`. The license file is downloaded as for `po`. Every document carries:

- `snapshot`: `<repo>@<commit>`; `fetch_date`: the commit's date;
- `source_doc_id` and `title`: the original's file the page comes from
  (`../../docs/about/introduction.rst`, `src/pattern-matching/match.md`);
- `url`: the translation file at the commit (for React, the page's own file);
  `license_evidence`: the license file at the commit;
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

## React pages

React's pages are MDX: Markdown with JSX components. `core.mdx` takes the title from the front
matter and turns the page into prose blocks: it removes heading anchors (`{/*...*/}`), fenced
code blocks, horizontal rules, and components that hold code, console output, videos, pictures,
cards or people (`Sandpack`, `TerminalBlock`, `ConsoleBlock`, `YouTubeIframe`, `TeamMember`,
`InlineToc`, `BlogCard`, `Illustration` and a few more) with everything inside them. Other
components (`Intro`, `Note`, `Pitfall`, `DeepDive`, `Recipes`, ...) lose their tags and keep
their content. Inline markup goes as for Comprehensive Rust.

The translation is partial (source candidates §5-3): many pages are still in English, and
translated pages keep English paragraphs. The run's language model (its `[language]` section,
required for `tree` runs) reads each block, and the rule, written before it was run, is:

- A block with at least 40 characters of prose (`language.lid_text`) is Turkish if GlotLID gives
  Turkish a probability of at least 0.5.
- A shorter block (a heading, a short list) follows the next judged block, or the previous one
  at the end of the page.
- Only Turkish blocks are kept. A page with none is rejected as `untranslated`; a page with no
  prose at all as `empty_text`.

## Runs

At the pinned commits (2026-12-20):

| Source | Entries used | Fuzzy | Untranslated | Same as English | Code samples | Documents | Words |
|---|---|---|---|---|---|---|---|
| `godot_docs_tr` (a6c8724) | 5,498 | 2,669 | 18,761 | 2,859 | 1 | 305 | 80,107 |
| `comprehensive_rust_tr` (1d2c86a) | 1,299 | 0 | 2,896 | 218 | 228 | 250 | 16,140 |

Words are whitespace-separated, after the transform steps. Comprehensive Rust also has 361
obsolete entries; one of its pages is only the table of contents.

`react_docs_tr` (1858464, GlotLID v4 `8885cf62…`): 232 pages, 11,119 blocks, of which 8,355
were judged and 4,990 read as Turkish. 115 documents, 131,324 words (median 851); 116 pages had
no Turkish block (`untranslated`) and one had no prose (`empty_text`). No document was flagged
by the language step.

A check of 30 random kept blocks and 30 random dropped blocks of the kept pages (seed 20261220;
4,990 and 259 blocks): every kept block was Turkish. Six of the 30 dropped blocks were Turkish:
three Markdown tables (`lid_text` leaves table rows out, so the model reads what little prose
is left), two Turkish lead-ins followed by a list of English property names, and one sentence
made mostly of method names.

## Known limitations

- Both translations are partial, so many pages hold only a few translated paragraphs or
  headings: 140 of Godot's 305 documents and 128 of Comprehensive Rust's 250 have fewer than 20
  words. They are kept; the release's filters decide.
- Paragraphs come without their heading level: the `.po` file does not say which entries are
  headings.
- React: Turkish tables and lists of API names can be dropped with the English blocks (above);
  a short heading takes the decision of the paragraph after it, so a Turkish heading before an
  English paragraph goes too.
- The code-sample rule recognises comments and string literals by their form; a translated
  code line of another form would pass.
