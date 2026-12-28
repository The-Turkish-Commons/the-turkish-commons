# Commit history rewrite of 2026-12-28

On 2026-12-28, at the project owner's request, the commit messages of every branch were rewritten
to remove assistant attribution lines (`Co-Authored-By:` trailers naming the assistant, session
links and "Generated with" lines). Only messages changed: every commit keeps its tree, author,
committer and dates, so the code at each commit is byte for byte the same. Because a commit's
identifier covers its message, every commit has a new identifier.

The old identifiers are still the ones recorded outside this repository: the `pipeline_version` of
each release on the Hugging Face Hub (`release.json`), the run records in `provenance/`, and the
release notes in `docs/releases/`. [`history-rewrite-2026-12-28.map`](history-rewrite-2026-12-28.map)
gives the new identifier of every old commit, one pair per line (`old new`), for all 225 commits.

## Releases

| Release | `pipeline_version` on the Hub (old) | Commit now | Git tag |
|---|---|---|---|
| v0.1 | `8db58bfb969bf5ef1fe30e87e84b95bf6ca9090c` | `baad3e40945aa539cadcdbb1d10a9a612b5f3d21` | `v0.1` |
| v0.1.1 | `306a8991232f6a72a90d8f57503de2bb5866eabd` | `0dc407d16dad1d0bd55d59bcd850054b5430e2b3` | `v0.1.1` |
| v0.1.2 | `ff5546b58dad6e3997ee5e3a812b952477caa11d` | `2593ae0a0ea684aeee494ddb8d2952469e2841ac` | `v0.1.2` (branch `archive/v0.1.2`) |
| v0.2 | `69bec126830384aafc07113d216445ad29b2aea1` | `072297f7285d7a45cf225ef12e29171b210f4ec6` | `v0.2` |
| v0.2.1 | `1ce6030650d86ba2d57cd82913ebe3565bc3be7a` | `0843510bd3077a4d6849f265f89c5888da78ce6f` | `v0.2.1` |
| v0.2.2 | `64d50f3ba485aea7b4e001e948af22816d9c08fb` | `ec3d04a1baaee8b6179b92190b54825db1bd1dcb` | `v0.2.2` |
| v0.2.3 | `5e30cd3b16e33c599bd617371be6597c1960e178` | `93113dffcce5f0c8a6a83811163e3fdbc5e615bb` | `v0.2.3` |
| v0.2.4 | `f169a4b14594ee3b5e5e8bdbd5541a85c0c7b179` | `99464e186585ee34683d5335869f52c21147292d` | `v0.2.4` |

The tags were moved to the new commits. v0.1.2's commit is not on `main`; the branch
`archive/v0.1.2` keeps it.

The tree of every new commit (`git rev-parse NEW^{tree}`) is the tree of its old commit, so the
code behind each release is unchanged. Pull requests opened before the rewrite still show their old
commits on GitHub.
