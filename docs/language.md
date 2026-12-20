# Language identification

The process stage can identify the language of each document with a fastText model. TTC uses
GlotLID (decision F2-5 of the phase 2 plan). The step records the prediction and the probability of
Turkish (`lid_score`). It can flag documents in other languages or with low scores, or drop them.
The thresholds for v0.1 are not decided yet.

## Model

- **Model:** [GlotLID](https://huggingface.co/cis-lmu/glotlid) v4 (`model_v4.bin`, December 2026
  release). It has 2,580 labels such as `tur_Latn` (ISO 639-3 code and ISO 15924 script).
- **File:** 781 MB, SHA-256 `c964997a5e23b495f19412fa3236dcd35840a1f72184e7fe19eda9445adfec32`.
- **License:** Apache-2.0 with notices; see the model's LICENSE file.
- **Package:** It runs with `fasttext-turbo`, a build of fastText with prebuilt wheels (same
  `import fasttext` and API).

The model file is not in the repository. The revision measured here
(`4f3ae7047429cd39a273cd98a64e96b26a3402d7`) is no longer on the Hub (checked 2026-12-20). The
repository's history now has one v4 commit, `3895306d5b941d8847d61ab162f68be3aac1964e`
("Add GlotLID v4", 2026-12-17), and its `model_v4.bin` is a different file: 781,300,773 bytes,
SHA-256 `8885cf6216d3da75aa684fd9f829737f54dc6f26ad865fd1eca85cdbc1358e3c`, with 2,581 labels.
The new label is `zxx_Url` (URLs), which `lid.py` records as `zxx_Zyyy` so that it fits the
schema's `<ISO 639-3>_<ISO 15924>` form. The measurements below were made with the earlier file;
runs from phase 3 on (e.g. `configs/react_docs_tr.toml`) name the new one:

```
mkdir -p models/glotlid
curl -L -o models/glotlid/model_v4.bin \
  https://huggingface.co/cis-lmu/glotlid/resolve/3895306d5b941d8847d61ab162f68be3aac1964e/model_v4.bin
sha256sum models/glotlid/model_v4.bin
```

A run names the file and its SHA-256. The runner checks both before the run starts, and the
process stage manifest records them.

## What the model reads and what is recorded

The model reads the prose of the document on one line (`core.language.lid_text`):

- Fenced code blocks, Markdown table rows (lines starting with `|`) and inline math (`$...$`) are
  left out.
- Lists and headings are left out when the paragraphs add up to at least 100 characters
  (`MIN_PROSE`); otherwise they are kept with their markers removed. Name lists (filmographies,
  species, players) read as another language, while the paragraphs around them are Turkish: on
  the 6,881 Wikipedia articles flagged in v0.1-dev, leaving the lists out cut the flags by about
  three fifths, with no change on a control sample of unflagged articles.
- If nothing is left, the whole text is used.

Models trained on running text misread the markup. On the Wikipedia sample below, the share of
articles scored below 0.5 for Turkish was 5.8% when the whole Markdown text was read, and 1.1% with
`lid_text`. With the whole text, 4.4% of the articles came out as other languages, mostly
`crk_Latn` and `crh_Latn` with low confidence; the lowest-scoring ones were articles with tables.

- `lang`, `lang_score`: the most likely language and its probability.
- `lid_score`: the probability of `tur_Latn`, whatever the most likely language is. When Turkish is
  not among the ten most likely labels, it is read from the full distribution.

## Configuration

```toml
[language]
model = "../models/glotlid/model_v4.bin"   # relative to the configuration file
sha256 = "c964997a5e23b495f19412fa3236dcd35840a1f72184e7fe19eda9445adfec32"
languages = ["tur_Latn"]                  # default
min_score = 0.5                           # default 0.0
mode = "flag"                             # default
min_chars = 40                            # default
# min_turkish = 0.01                      # optional, see below
```

Documents whose most likely language is not in `languages` get `wrong_language`; the others,
whose `lang_score` is below `min_score`, get `low_language_score`. In `flag` mode (the default) the
reason is added to `quality_flags` and nothing is dropped. In `drop` mode these documents are
rejected and the reason is recorded in the language step's rejection records.

Documents whose prose (`lid_text`) is shorter than `min_chars` characters are identified and get
`lang`, `lang_score` and `lid_score`, but are neither flagged nor dropped; the step counts them as
`too_short`. On a few words the model often prefers a related language. In the v0.1-dev release,
built without this limit, every one of 30 sampled flagged Tatoeba sentences and 30 sampled flagged
Wiktionary entries was Turkish (mostly scored as `azj_Latn`, `tuk_Latn`, `crh_Latn`, `uzn_Latn` or
`gag_Latn`), and the prose of 1,389 of the 1,406 flagged Tatoeba documents and 2,635 of the 2,760
flagged Wiktionary documents was under 40 characters. Set `min_chars = 0` to judge every document.

The exemption covers Latin-script text only. When the predicted label is not `_Latn`, or most of
the prose's letters are not Latin, a short document is judged as usual: the second review found a
37-character Tatar sentence in Cyrillic that had lost its `wrong_language` flag. The probability of
Turkish is not used for this: in v0.1-dev, 309 short flagged Tatoeba sentences such as "Kuyu kuru."
gave Turkish less than 1%. Run on the v0.1-dev release with GlotLID, the step flags 22 Tatoeba
documents (1,981 without `min_chars`), 54 Wiktionary entries (3,487), 140 Wikibooks pages (148) and
6,862 Wikipedia articles (6,881).

The Wikipedia run configuration sets `min_chars = 150`. In v0.1-dev3, 472 of the 2,171 flagged
articles had less than 150 characters of prose, and the sampled ones were short Turkish stubs
(species, villages) whose few words are mostly names; the longer flagged articles are mostly
Turkish pages full of foreign names and stay flagged.

Two short Tatoeba sentences that the fourth review found dropped are judged on purpose: "2 . 7 .
11 . 13 + 4 = 2006" is labelled `zxx_Zmth` (not `_Latn`) and the Tatar sentence is in Cyrillic.

**`min_turkish`.** With this option set, documents at or above `min_chars` are judged by the
probability of Turkish alone (`lid_score`): below `min_turkish` they get `wrong_language`,
otherwise they pass, whatever the most likely language is and however low its score. It suits
sources whose texts are short and Turkish unless shown otherwise. On the v0.1-dev release with
the current code, every one of the 12 flagged Tatoeba sentences with a Turkish probability below
0.01 was in another language (English, German, Italian, Dutch, Turkmen, Tatar in Cyrillic, and a
formula), and every flagged sentence above it was Turkish; on Wiktionary, the same rule leaves 2
of 103 flagged entries flagged (German examples). The run configurations set `min_turkish = 0.01`
for Tatoeba, with `mode = "drop"`, and for Wiktionary, with `mode = "flag"`. This does not
contradict the second review below: the short sentences that give Turkish under 1% are under
`min_chars` and are not judged at all.

## Measurements (2026-12-15)

Random samples of the v0.1 test outputs in the workspace, scored with this code:

| Source | Documents | Median `lid_score` | Below 0.5 | Below 0.9 | Most likely not `tur_Latn` |
|---|---|---|---|---|---|
| Wikipedia | 21,000 | 0.998 | 1.1% | 10.1% | 0.7% |
| Wiktionary | 7,000 | 0.999 | 0.6% | 1.8% | 0.5% |
| Tatoeba | 7,000 | 1.000 | 0.2% | 1.1% | 0.2% |

- The lowest-scoring Wikipedia articles in the sample are lists of names (species, places,
  players).
- On Wiktionary and Tatoeba, low scores come with very short texts.
- Scoring took about 0.5 ms per Wikipedia article on one core.
