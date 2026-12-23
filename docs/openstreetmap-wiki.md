# OpenStreetMap Wiki (Turkish pages)

The adapter reads `https://wiki.openstreetmap.org/dump/dump.xml.gz`, the site's published wiki
dump. The dump path is allowed by the current robots.txt and is not subject to the rules that close
the MediaWiki API and article-rendering paths. The robots file's SHA-256 is pinned in the reader;
the run also records the robots and license-page copies as private side inputs.

The site licenses wiki text under CC BY-SA 2.0 and says that page authors are listed in each
page's history. The adapter selects only namespace-0 pages whose title starts with `Tr:`, uses the
latest revision, and stores the revision-pinned URL, page and revision IDs, and an attribution
link to the page history. The XML dump is streamed and pages are cleared as they are processed. Wikitext is
converted to plain text; templates, comments, files, images and categories are removed. Lines
containing omitted inline templates or literal wiki examples are dropped rather than leaving
missing terms in prose. References are removed separately; residual wiki syntax is excluded.
Explicit translation declarations set `is_translation=true`; unknown origin stays null. Explicit
machine-translation declarations are rejected. These signals are not a complete translation or
machine-generation classifier. Pages with
explicit nonfree, NC/ND, CC0, GFDL or other CC BY-SA version templates are rejected. The text is
then passed through the standard PII, language, quality and deduplication stages.

Namespace-0 pages under `Tr:User:` and `Tr:User talk:` are excluded. A sampled user profile
contained a personal website and location, so profile and discussion pages are outside the corpus
scope even when they appear beneath the Turkish title prefix.

The wiki license page warns that individual pages may carry other licenses and that media can
have separate rights. The reader therefore rejects common explicit exception templates and does
not extract media. That rule cannot establish the rights of unattributed quotations or copied text
on every page. Standard PII masking finds email, phone, IBAN and Turkish identity-number patterns;
it does not remove names or postal addresses. Those residual risks remain a source-level limitation
and must be checked in the release sample. The raw dump is 6.5 GB at the reviewed snapshot and
stays private. Do not fetch rendered wiki URLs, the API, or any path disallowed by robots.txt.

## Run inputs

Use the pinned dump URL in `configs/openstreetmap_wiki_tr.toml`, save the current robots.txt, and
make the license copy with:

```bash
uv run ttc license-snapshot openstreetmap_wiki data/license-pages/osm-wiki-license.html
uv run ttc run configs/openstreetmap_wiki_tr.toml
```

The dump's response hash is recorded by the run manifest. The processed Parquet contains only
extracted Turkish text, page provenance, CC BY-SA 2.0 attribution and the license snapshot hash.
