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
#      the upload does not replace for full releases; additive releases use a guarded commit
#      with only new shards and updated metadata, never deleting parent shards;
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
import gzip, hashlib, json, pathlib, re, sys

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
if increment := release.get("incremental"):
    parent = increment["parent"]
    revision = parent["revision"]
    archive = f"provenance/parents/{revision}/release.json"
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or parent["manifest_path"] != archive:
        sys.exit("invalid pinned parent manifest path")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", release["name"]) or release["name"] == "parents":
        sys.exit("invalid additive release name")
    path = root / archive
    if not path.is_file() or sha256(path) != parent["manifest_sha256"]:
        sys.exit("parent manifest archive SHA-256 differs")
    old = json.loads(path.read_text(encoding="utf-8"))
    old_paths = {o["path"] for o in old["outputs"]}
    added_paths = {o["path"] for o in increment["added_outputs"]}
    old_sources = {o["source_id"] for o in old["sources"]}
    new_sources = set(increment["added_sources"])
    if (old_paths & added_paths or old_sources & new_sources
        or sorted(old["outputs"] + increment["added_outputs"], key=lambda o: o["path"])
            != sorted(release["outputs"], key=lambda o: o["path"])
        or {o["source_id"] for o in release["sources"]} != old_sources | new_sources
        or [o for o in release["sources"] if o["source_id"] in old_sources]
            != [o for o in old["sources"]]
        or sum(o["documents"] for o in old["sources"]) != parent["documents"]
        or sum(o["documents"] for o in increment["added_outputs"]) != increment["added_documents"]
        or parent["documents"] + increment["added_documents"] != documents
        or parent["name"] != old["name"]):
        problems.append("additive manifest does not preserve the parent and append disjoint sources")
    if any(p.is_symlink() for p in root.rglob("*")):
        problems.append("symlinks are not allowed in an additive release")
    expected = sum(o.get(k, 0) for o in release["sources"]
                   for k in ("duplicates", "near_duplicates", "excluded", "not_approved"))
    if rejected != expected:
        problems.append("additive rejection history count differs from manifest")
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

ADDITIVE="$(python3 -c 'import json,sys; print(int("incremental" in json.load(open(sys.argv[1]))))' "$DIR/release.json")"
if [ "$ADDITIVE" -eq 1 ] && [ -n "$PREVIOUS" ]; then
  echo "Additive publication uses the pinned parent; tag it separately." >&2; exit 1
fi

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
if [ "$ADDITIVE" -eq 1 ]; then
  "$PY" - "$REPO" "$DIR" <<'EOF'
import hashlib, json, pathlib, sys
from huggingface_hub import HfApi, hf_hub_download, CommitOperationAdd

repo, folder = sys.argv[1:]
root = pathlib.Path(folder)
release = json.loads((root / "release.json").read_text())
increment = release["incremental"]
parent = increment["parent"]
revision = parent["revision"]
api = HfApi()
if api.dataset_info(repo).sha != revision:
    sys.exit("Hub HEAD differs from the pinned parent; refusing additive upload")
remote = pathlib.Path(hf_hub_download(repo, "release.json", revision=revision, repo_type="dataset"))
if hashlib.sha256(remote.read_bytes()).hexdigest() != parent["manifest_sha256"]:
    sys.exit("Hub parent manifest hash differs")
old = json.loads(remote.read_text())
want = {o["path"]: o["sha256"] for o in old["outputs"]}
remote_paths = {f.path for f in api.list_repo_tree(
    repo, repo_type="dataset", revision=revision, recursive=True)}
actual = {p for p in remote_paths if p.endswith(".parquet") and not p.startswith("provenance/")}
if actual != set(want):
    sys.exit("Hub parent shard paths differ")
info = api.get_paths_info(repo, sorted(want), repo_type="dataset", revision=revision)
if {f.path: f.lfs.sha256 if getattr(f, "lfs", None) else None for f in info} != want:
    sys.exit("Hub parent shard hashes differ")
paths = {"release.json", "README.md", parent["manifest_path"]}
paths.update(o["path"] for o in increment["added_outputs"])
paths.update(p.relative_to(root).as_posix() for p in (root / "rejections").glob("*.jsonl.gz"))
new_provenance = root / "provenance" / release["name"]
if not (new_provenance / "SHA256SUMS").is_file():
    sys.exit("new-source provenance must be gathered before publication")
new_paths = {p.relative_to(root).as_posix() for p in new_provenance.rglob("*") if p.is_file()}
if new_paths & remote_paths or parent["manifest_path"] in remote_paths:
    sys.exit("new provenance would overwrite historical provenance")
paths.update(new_paths)
commit = api.create_commit(repo, repo_type="dataset", parent_commit=revision,
    operations=[CommitOperationAdd(path_in_repo=p, path_or_fileobj=str(root / p)) for p in sorted(paths)],
    commit_message=f"Release {release['name']}")
print(f"additive commit: {commit.oid}")
EOF
else
  hf upload "$REPO" "$DIR" . --repo-type dataset --delete "*.parquet" \
    --commit-message "Release $NAME"
fi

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
