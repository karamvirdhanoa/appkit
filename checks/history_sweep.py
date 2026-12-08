"""The pre-public sweep over the kit repo's whole history (W6 step 2; BR1.2, BR1.8,
NFR8.3). Run it before the repo is made public; the owner reads its result first.

    python checks/history_sweep.py [--repo FOLDER]     (default: this repo)

For every commit reachable from any branch or tag:

- it repeats the nothing-private check (checks/nothing_private.py) on the files the
  commit holds: private file names and folders, and email addresses in text files
  outside the made-up and no-reply ones;
- it reads the commit's author and committer addresses, which must be GitHub no-reply
  addresses (`...@users.noreply.github.com`, or `noreply@github.com` for merges made
  on GitHub) or reserved example addresses.

Each finding names the commit, and for a file the path and the kind of finding. It
never prints an address or anything a file holds. A finding is listed once, at the
first commit that has it. Exits 0 when nothing is found, 1 when something is, 2 when
git fails. Kept at the kit's root and never shipped.
"""

import argparse
import subprocess
import sys
from pathlib import Path, PurePosixPath

try:
    from checks import nothing_private
except ImportError:  # run as a script: this file's own folder is on the path
    import nothing_private

REPO_ROOT = Path(__file__).resolve().parents[1]
GITHUB_MERGE_ADDRESS = nothing_private.GITHUB_MERGE_ADDRESS
ADDRESS_FINDING = "an author or committer address isn't a GitHub no-reply or example one"


class GitFailed(Exception):
    pass


def git(repo, *args, data=None):
    try:
        result = subprocess.run(  # noqa: S603 - an argument list, never a shell
            ["git", "-C", str(repo), *args],  # noqa: S607 - the laptop's own git
            capture_output=True,
            input=data,
            check=False,
        )
    except OSError as error:
        raise GitFailed("git could not be started.") from error
    if result.returncode != 0:
        raise GitFailed(f"git {args[0]} failed.")
    return result.stdout


def address_is_allowed(address):
    address = address.strip().lower()
    if address == GITHUB_MERGE_ADDRESS:
        return True
    local, _, domain = address.rpartition("@")
    return bool(local) and nothing_private.is_allowed_domain(domain)


def commits(repo):
    """(commit, author address, committer address), oldest first."""
    listing = git(repo, "log", "--all", "--reverse", "--topo-order", "--format=%H%x00%ae%x00%ce")
    found = []
    for line in listing.decode("utf-8", "replace").splitlines():
        if line:
            commit, author, committer = line.split("\0")
            found.append((commit, author, committer))
    return found


def tree(repo, commit):
    """(path, blob id) for every file the commit holds."""
    listing = git(repo, "ls-tree", "-r", "-z", "--full-tree", commit)
    entries = []
    for record in listing.split(b"\0"):
        if record:
            meta, path = record.decode("utf-8", "replace").split("\t", 1)
            _, kind, blob = meta.split()
            if kind == "blob":
                entries.append((path, blob))
    return entries


def blobs_with_private_email(repo, blob_ids):
    """The blobs, among `blob_ids`, whose text holds a private email address."""
    if not blob_ids:
        return set()
    ordered = sorted(blob_ids)
    output = git(repo, "cat-file", "--batch", data="".join(f"{b}\n" for b in ordered).encode())
    found, position = set(), 0
    for blob in ordered:
        header_end = output.index(b"\n", position)
        size = int(output[position:header_end].split()[2])
        content = output[header_end + 1 : header_end + 1 + size]
        position = header_end + 1 + size + 1
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if nothing_private.text_has_private_email(text):
            found.add(blob)
    return found


def skipped(path):
    parts = PurePosixPath(path).parts
    return bool(nothing_private.SKIPPED_FOLDERS & set(parts)) or (
        parts[-1] in nothing_private.SKIPPED_FILES
    )


def sweep(repo):
    """The findings, each a line naming a commit, and how many commits were read."""
    history = commits(repo)
    findings, seen = [], set()
    trees = {commit: tree(repo, commit) for commit, _, _ in history}
    all_blobs = {blob for entries in trees.values() for path, blob in entries if not skipped(path)}
    emailed = blobs_with_private_email(repo, all_blobs)
    for commit, author, committer in history:
        if not (address_is_allowed(author) and address_is_allowed(committer)):
            findings.append(f"commit {commit}: {ADDRESS_FINDING}")
        for path, blob in trees[commit]:
            if skipped(path):
                continue
            kind = nothing_private.name_finding(PurePosixPath(path))
            if kind is None and blob in emailed:
                kind = nothing_private.EMAIL_ADDRESS
            if kind is not None and (path, blob, kind) not in seen:
                seen.add((path, blob, kind))
                findings.append(f"commit {commit}: {path}: {kind}")
    return findings, len(history)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Sweep the whole history before going public.")
    parser.add_argument("--repo", default=REPO_ROOT, type=Path)
    args = parser.parse_args(argv)
    try:
        findings, count = sweep(args.repo)
    except GitFailed as problem:
        print(f"History sweep failed: {problem}")
        return 2
    for line in findings:
        print(line)
    if findings:
        print(f"History sweep found {len(findings)} finding(s) in {count} commit(s).")
        return 1
    print(f"History sweep passed: {count} commit(s) checked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
