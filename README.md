# The Turkish Commons

The Turkish Commons (TTC) is an open-source initiative to build a high-quality Turkish text corpus
**only from public-domain and openly licensed sources**, with reproducible pipelines and full
provenance for every document.

The goal is to give the community a Turkish corpus that can be used for language model pretraining,
tokenizer research and NLP research without uncertainty about where the text came from or under
which terms it can be reused.

> **Status:** releases are published on Hugging Face as
> [the-turkish-commons/the-turkish-commons](https://huggingface.co/datasets/the-turkish-commons/the-turkish-commons);
> **v0.2.5 (2026-12-29)** contains 2,079,938 documents and 223,639,329 words from 47 sources.
> It adds 805 open-access Turkish publications from Zenodo (about 4 million words) to v0.2.4, and
> leaves the v0.2.4 documents unchanged.
> See the release notes ([v0.2.5](docs/releases/v0.2.5.md), [v0.2.4](docs/releases/v0.2.4.md),
> [v0.2.3](docs/releases/v0.2.3.md),
> [v0.2.2](docs/releases/v0.2.2.md),
> [v0.2.1](docs/releases/v0.2.1.md), [v0.2](docs/releases/v0.2.md)) and
> the dataset card for details and limitations.
> The pipelines are under active development.

## Principles

- **Allow-list, not block-list.** A document is included only if it has an affirmative legal basis:
  public domain, an official text covered by Article 31 of the Turkish Copyright Law (FSEK), or an
  open license (CC0, CC BY, CC BY-SA). Anything else is left out.
- **No news content**, regardless of license. **No NC or ND licensed content.**
- **Provenance for every document:** source, URL, snapshot date, license, license evidence and
  attribution where required.
- **Personal data is masked** in every subset; some sources are excluded entirely to avoid personal
  data (for example, Wikipedia biographies of living people).
- **Subsets by license.** CC BY-SA content is published as its own subset so that its share-alike
  terms only bind that subset.

See [docs/content-policy.md](docs/content-policy.md) for the full inclusion rules,
[docs/schema.md](docs/schema.md) for the document schema, [docs/pipeline.md](docs/pipeline.md)
for how pipelines run and resume, and [docs/wikipedia.md](docs/wikipedia.md) for how Wikipedia
articles are extracted.

## Sources

The sources of the current release:

| Source | Basis | Subset |
|---|---|---|
| Turkish Wikipedia (articles only, excluding living-person biographies) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode) | `cc_by_sa` |
| Turkish legislation named in FSEK Art. 31 (kanun, tüzük, yönetmelik, tebliğ, genelge) | Official text | `pd_official` |
| Turkish Wiktionary (definitions and editor examples; quotations removed) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode) | `cc_by_sa` |
| Turkish Wikibooks | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode) | `cc_by_sa` |
| Tatoeba Turkish sentences (per-sentence attribution) | [CC BY 2.0 FR](https://creativecommons.org/licenses/by/2.0/fr/legalcode) | `cc_by` |
| Turkish Wikisource (original Turkish works by authors who died in 1955 or earlier) | Public domain | `pd_official` |
| Turkish Wikivoyage | CC BY-SA 4.0 | `cc_by_sa` |
| PHP manual (Turkish translation) | CC BY 3.0 or later | `cc_by` |
| Godot documentation (Turkish translation) | CC BY 3.0 | `cc_by` |
| Comprehensive Rust (Turkish translation) | CC BY 4.0 | `cc_by` |
| React documentation (Turkish translation) | CC BY 4.0 | `cc_by` |
| Fedora guides (Turkish translation) | CC BY-SA 3.0 or 4.0 | `cc_by_sa` |
| Common Crawl (reviewed, allow-listed pilot) | Open license verified per document | By license |
| Zemin journal (research articles and notes only) | CC BY 4.0 | `cc_by` |
| Kadıköy Open Data Portal (catalog descriptions and guides only) | CC BY 4.0 | `cc_by` |
| Konya Open Data Portal (catalog descriptions and guides only) | CC BY 4.0 | `cc_by` |
| Kılavuzlar by Süleyman Poyraz (current guides only) | CC BY-SA 4.0 | `cc_by_sa` |
| OpenStreetMap Wiki, Turkish pages (XML dump) | CC BY-SA 2.0 | `cc_by_sa` |
| 25 open-access Turkish academic journals (research articles and notes, full text from the article PDFs) | CC BY 4.0 | `cc_by` |
| Araştırma Temelli Etkinlik Dergisi (ATED), an open-access education journal (research articles from 2021 on, full text from the article PDFs) | CC BY-SA 4.0 | `cc_by_sa` |
| FSM İlmî Araştırmalar İnsan ve Toplum Bilimleri Dergisi (research articles, full text from the article PDFs; the stricter of its two license signals) | CC BY-SA 4.0 | `cc_by_sa` |
| Zenodo, open-access Turkish publications (articles, books, reports and theses from their PDFs; two reviewed lists, `zenodo_tr` and `zenodo_tr_2`) | Each record's own license (CC0, CC BY or CC BY-SA) | By license |

See [OSS documentation](docs/oss-docs.md), [Fedora guides](docs/fedora-docs.md),
[Wikivoyage](docs/wikivoyage.md), [Common Crawl](docs/commoncrawl.md),
[open web sources](docs/open-web.md), [OpenStreetMap Wiki](docs/openstreetmap-wiki.md) and
[open-access journals](docs/journals.md) and [Zenodo](docs/zenodo.md) for source-specific rules,
and the source reviews for [v0.2.1](docs/source-audit-v0.2.1.md),
[v0.2.2](docs/source-audit-v0.2.2.md), [v0.2.3](docs/source-audit-v0.2.3.md),
[v0.2.4](docs/source-audit-v0.2.4.md) and [v0.2.5](docs/source-audit-v0.2.5.md) for the sources
added in those releases.

## Repository layout

```
src/the_turkish_commons/
├── core/      # framework-independent processing logic (no datatrove imports)
├── dt/        # thin datatrove adapters around the_turkish_commons.core
├── sources/   # one reader per source, listed in sources/registry.py
├── cli.py                 # the `ttc` command
├── config.py              # TOML run configuration
├── download.py
├── license_snapshot.py    # dated copies of the pages licenses rest on
├── runner.py              # inputs -> split -> process for one source
├── release.py, card.py    # releases and their dataset cards
└── provenance_records.py  # the run records published with a release
tests/         # unit and architecture tests
docs/          # content policy, schema, provenance, pipeline, sources, takedown process
configs/       # run configurations (e.g. wikipedia_tr.toml)
```

Data never lives in this repository. On processing hosts it is kept under `data/raw/`,
`data/interim/` and `data/processed/`, kept strictly separate. The raw inputs behind each release
are archived in a private Hugging Face repository (`docs/provenance.md`); the v0.2 release notes
and dataset provenance describe the two reconstructed archives and their verification limits.

## Development

Requirements: Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                    # create the environment and install dev tools
uv run ruff check          # lint
uv run ruff format --check # formatting
uv run mypy                # type check (strict)
uv run pytest              # tests
```

Run a source with `uv run ttc run path/to/config.toml`; see
[docs/pipeline.md](docs/pipeline.md#running-a-source-ttc-run) for the configuration format.
Sources whose license rests on a web page (all but Wikisource) need a dated copy of that page
first (`uv run ttc license-snapshot SOURCE OUTPUT`); see [docs/provenance.md](docs/provenance.md).
Turkish Wikipedia also needs a Wikidata list first (`uv run ttc wikidata-humans OUTPUT.tsv`); see
[docs/wikipedia.md](docs/wikipedia.md#running) and `configs/wikipedia_tr.toml`. Tatoeba needs its
license exceptions (`uv run ttc tatoeba-licenses OUTPUT.tsv`); see [docs/tatoeba.md](docs/tatoeba.md).
Legislation is collected with `ttc mevzuat-list`, `mevzuat-fetch` and `mevzuat-pack`; see
[docs/mevzuat.md](docs/mevzuat.md). Turkish Wiktionary needs its dump; see
[docs/wiktionary.md](docs/wiktionary.md) and `configs/wiktionary_tr.toml`. Turkish Wikibooks needs
its dump and the list of excluded books; see [docs/wikibooks.md](docs/wikibooks.md) and
`configs/wikibooks_tr.toml`. Turkish Wikisource needs only its dump and keeps a reviewed list of
works; see [docs/wikisource.md](docs/wikisource.md) and `configs/wikisource_tr.toml`. Language
identification uses the GlotLID model, downloaded separately; see [docs/language.md](docs/language.md).
Common Crawl's URL index and WARC records are read with `ttc cc-footers`, `cc-index` and
`cc-record`, and the phase 3 pilot's sample is drawn and measured with `ttc cc-sample` and
`cc-measure`; see [docs/commoncrawl.md](docs/commoncrawl.md) and
[docs/web-signals.md](docs/web-signals.md).
Before a release, `uv run ttc review-sample` picks documents of each source to read by hand; see
[docs/review.md](docs/review.md). After it, `uv run ttc provenance` gathers the records of the runs
behind it for publishing; see [docs/provenance.md](docs/provenance.md#published-records).

See [CONTRIBUTING.md](CONTRIBUTING.md) for conventions.

## License

- **Code:** [Apache License 2.0](LICENSE). Redistributions must keep the [NOTICE](NOTICE) file.
- **Compilation:** the compilation of The Turkish Commons (the selection and arrangement of the
  documents, and any database right in them), the dataset card and the provenance records are
  licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode), in
  every release. Attribute it as: "The Turkish Commons (vX.Y),
  https://huggingface.co/datasets/the-turkish-commons/the-turkish-commons, CC BY-SA 4.0", with the
  release name in place of vX.Y.
- **Documents:** each document keeps its own license or legal status, and each subset carries the
  license of its sources (CC BY for `cc_by`, CC BY-SA for `cc_by_sa`, public domain or FSEK Art. 31
  for `pd_official`). The compilation license adds no conditions to the documents and claims no
  rights in public-domain or official texts. Dataset licenses are documented on each dataset card,
  which `ttc release` writes with the release (see [docs/release.md](docs/release.md)).

See [Compilation license](docs/content-policy.md#compilation-license) in the content policy for the
scope, the reasons and the limits.

## Takedown requests

If you believe content in a TTC dataset should not be there, email **sefa1cem@gmail.com**. Valid
requests are handled within 30 days. See [docs/takedown.md](docs/takedown.md).
