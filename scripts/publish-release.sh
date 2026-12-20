#!/usr/bin/env bash
# Publish a release directory made by `ttc release` to the Hugging Face Hub (docs/release.md).
#
#   bash scripts/publish-release.sh RELEASE_DIR --check-only
#   bash scripts/publish-release.sh RELEASE_DIR [--tag-previous TAG]
#
# Steps, each stopping the script on failure:
#   1. check the directory on its own (plain python3, no TTC install needed): every Parquet file
#      is listed in release.json with the same SHA-256 and every listed file is there; README.md
#      exists; rejection records carry no text; provenance/*/SHA256SUMS files match;
#   2. with --tag-previous TAG, tag the Hub's current main commit as TAG (the release being
#      replaced), unless TAG already exists;
#   3. upload the directory in one commit, deleting every Parquet file of the repository that
#      the upload does not replace (`--delete "*.parquet"`, docs/release.md "Publishing");
#   4. compare the SHA-256 of the data files on the Hub with release.json.
# --check-only stops after step 1. Steps 2-4 need the `hf` command, signed in with write access.
set -euo pipefail

REPO="${TTC_HUB_REPO:-the-turkish-commons/the-turkish-commons}"
DIR="${1:?usage: publish-release.sh RELEASE_DIR [--check-only | --tag-previous TAG]}"
shift
CHECK_ONLY=0
PREVIOUS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --check-only) CHECK_ONLY=1 ;;
    --tag-previous) PREVIOUS="${2:?--tag-previous needs a tag}"; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
test -f "$DIR/release.json" || { echo "$DIR/release.json is missing" >&2; exit 1; }

echo "== 1. Checking $DIR"
python3 - "$DIR" <<'EOF'
import gzip, hashlib, json, pathlib, sys

root = pathlib.Path(sys.argv[1])
release = json.loads((root / "release.json").read_text(encoding="utf-8"))
problems = []

def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()

want = {o["path"]: o["sha256"] for o in release["outputs"]}
local = sorted(
    p.relative_to(root).as_posix()
    for p in root.rglob("*.parquet")
    if not p.relative_to(root).as_posix().startswith("provenance/")
)
if local != sorted(want):
    problems.append(f"Parquet files {local} differ from release.json {sorted(want)}")
for path in sorted(set(local) & set(want)):
    if sha256(root / path) != want[path]:
        problems.append(f"{path}: SHA-256 differs from release.json")
if not (root / "README.md").is_file():
    problems.append("README.md is missing")
rejected = 0
for path in sorted((root / "rejections").glob("*.jsonl.gz")):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            rejected += 1
            if "text" in json.loads(line):
                problems.append(f"{path.name}: a rejection record holds text")
                break
for sums in sorted(root.glob("provenance/*/SHA256SUMS")):
    for line in sums.read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        target = sums.parent / name
        if not target.is_file() or sha256(target) != digest:
            problems.append(f"{sums.parent.name}/{name}: missing or SHA-256 differs")
documents = sum(entry["documents"] for entry in release["sources"])
if problems:
    sys.exit("\n".join(problems))
print(
    f"{release['name']}: {len(want)} data files match release.json; {documents:,} documents; "
    f"{rejected:,} rejection records without text"
)
EOF
if [ "$CHECK_ONLY" -eq 1 ]; then echo "== Checked only; nothing was uploaded."; exit 0; fi

command -v hf >/dev/null || { echo "The hf command is missing." >&2; exit 1; }
HF_BIN="$(readlink -f "$(command -v hf)")"
PY="$(dirname "$HF_BIN")/python"
if ! "$PY" -c "import huggingface_hub" 2>/dev/null; then PY=python3; fi
"$PY" -c "import huggingface_hub" || { echo "huggingface_hub cannot be imported." >&2; exit 1; }
NAME="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$DIR/release.json")"

if [ -n "$PREVIOUS" ]; then
  echo "== 2. Tagging the Hub's current release as $PREVIOUS"
  "$PY" - "$REPO" "$PREVIOUS" <<'EOF'
import sys
from huggingface_hub import HfApi
repo, tag = sys.argv[1], sys.argv[2]
api = HfApi()
tags = {t.name: t.target_commit for t in api.list_repo_refs(repo, repo_type="dataset").tags}
if tag in tags:
    print(f"tag {tag} already exists at {tags[tag]}; not moved")
    sys.exit(0)
head = api.dataset_info(repo).sha
api.create_tag(repo, tag=tag, revision=head, repo_type="dataset")
print(f"tagged {head} as {tag}")
EOF
fi

echo "== 3. Uploading $NAME"
hf upload "$REPO" "$DIR" . --repo-type dataset --delete "*.parquet" \
  --commit-message "Release $NAME"

echo "== 4. Checking the data files on the Hub"
"$PY" - "$REPO" "$DIR/release.json" <<'EOF'
import json, sys
from huggingface_hub import HfApi
repo, release_path = sys.argv[1], sys.argv[2]
want = {o["path"]: o["sha256"] for o in json.load(open(release_path))["outputs"]}
api = HfApi()
on_hub = sorted(
    f.path for f in api.list_repo_tree(repo, repo_type="dataset", recursive=True)
    if f.path.endswith(".parquet") and not f.path.startswith("provenance/")
)
bad = []
if on_hub != sorted(want):
    bad.append(f"data files on the Hub {on_hub} != release.json {sorted(want)}")
for info in api.get_paths_info(repo, sorted(want), repo_type="dataset"):
    sha = info.lfs.sha256 if getattr(info, "lfs", None) else None
    if sha != want[info.path]:
        bad.append(f"{info.path}: {sha} != {want[info.path]}")
if bad:
    sys.exit("\n".join(bad))
print(f"all {len(want)} data files on the Hub match release.json")
EOF
echo "== Done: $NAME is on the Hub."
