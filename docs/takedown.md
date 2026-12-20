# Takedown process

TTC only includes public-domain, official and openly licensed text, but mistakes are possible:
a license may have been misread, a page may have been mislabeled, or a document may contain personal
data that our filters missed.

## How to request removal

Email **sefa1cem@gmail.com** with:

- the dataset name and version,
- the document ID(s) or URL(s),
- why the content should be removed (for example: you hold the rights and did not license it, or
  it contains your personal data).

## What happens next

- Valid requests are handled within **30 days**.
- Removal ships as a new dataset version, noted in the dataset changelog.
- Removed document IDs and URL hashes go on a block list so they do not return in later versions.

## Web pages and site owners

Web pages come only from domains that were reviewed and approved (`commoncrawl.md`). A site owner
who does not want their site in the dataset can write to the same address with the domain (and,
for part of a site, the paths). The domain's review in `configs/commoncrawl_domains.toml` then
becomes a rejection with the reason `owner_request` (for part of a site, the paths go into
`exclude_paths`). Every release checks its web pages against the review records again
(`release.md`), so the site's pages leave with the next release, and later runs do not take them.
