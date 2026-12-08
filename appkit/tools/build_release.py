"""Build a release's package and fingerprint from a commit (W6 step 4; BR1.5, BR5.4,
BR6.8, C4, NFR9.8). The release check (`.github/workflows/release.yml`) runs it on
the tag; it can also be run on the laptop to see what a release would hold.

    python appkit/tools/build_release.py <version> [--commit REF] [--out FOLDER]
                                         [--released tests/reference/released-migrations.json]

It reads only what git tracks under `appkit/` at the commit (default: the tag named
by the version), never the working folder, so untracked files never get in:

- `appkit-<version>.tar.gz`: the `appkit/` folder, regular files only, built the same
  way every time (fixed times, owners and order);
- `appkit-<version>.fingerprint.json`: every file's SHA-256 (paths inside `appkit/`,
  forward slashes, sorted), the release commit, the identity schema version, the
  migrations in order, and whether the release changes stored data (it adds
  migrations the previous release didn't have; the first release counts all of its).

Python's cache files are left out (BR6.8). A link or a submodule under `appkit/`
refuses the build. With `--released`, every migration the release carries must be in
that list with the same SHA-256, and every listed one must still be there (BR5.4).

Exits 0 built, 1 refused, 2 git failed. Prints file names and checksums only.
"""

import argparse
import gzip
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

try:
    from appkit.tools import kitrelease
except ImportError:  # run as a script: this file's own folder is on the path
    import kitrelease

REPO_ROOT = Path(__file__).resolve().parents[2]
FOLDER = kitrelease.KIT_FOLDER
LINK_MODE = "120000"
EXECUTABLE_MODE = "100755"
SCHEMA_LINE = re.compile(r"^SCHEMA_VERSION = (\d+)$", re.MULTILINE)
MIGRATION_FILE = re.compile(r"^([a-z_][a-z0-9_]*)/migrations/(\d{4}_[A-Za-z0-9_]+)\.py$")


class GitFailed(Exception):
    pass


def git(repo, *args):
    try:
        result = subprocess.run(  # noqa: S603 - an argument list, never a shell
            ["git", "-C", str(repo), *args],  # noqa: S607 - the laptop's or runner's git
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise GitFailed("git could not be started.") from error
    if result.returncode != 0:
        raise GitFailed(f"git {args[0]} failed.")
    return result.stdout


def resolve_commit(repo, ref):
    return git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").decode().strip()


def tracked_files(repo, commit):
    """(path inside appkit/, mode, blob id) for every file git tracks there."""
    listing = git(repo, "ls-tree", "-r", "-z", "--full-tree", commit, "--", f"{FOLDER}/")
    entries = []
    for record in listing.split(b"\0"):
        if not record:
            continue
        meta, path = record.decode("utf-8").split("\t", 1)
        mode, kind, blob = meta.split()
        if not path.startswith(f"{FOLDER}/"):
            raise kitrelease.Refused(f"A path outside {FOLDER}/ was listed.")
        relative = path[len(FOLDER) + 1 :]
        if kind != "blob":
            raise kitrelease.Refused(f"{path} is a submodule, which a release can't hold.")
        if mode == LINK_MODE:
            raise kitrelease.Refused(f"{path} is a link, which a release can't hold.")
        if kitrelease.is_python_cache(relative.split("/")):
            continue
        entries.append((relative, mode, blob))
    if not entries:
        raise kitrelease.Refused(f"No files are tracked under {FOLDER}/ at that commit.")
    return sorted(entries)


def migrations_in(paths):
    """`label.name` for each migration file, in order: by app label, then number."""
    found = []
    for path in paths:
        match = MIGRATION_FILE.match(path)
        if match:
            found.append((match[1], match[2]))
    return [f"{label}.{name}" for label, name in sorted(found)]


def previous_release(repo, version):
    """The highest release tag lower than `version`, or None."""
    wanted = kitrelease.parse_version(version)
    earlier = []
    for tag in git(repo, "tag", "--list", "v*").decode().split():
        match = kitrelease.VERSION.match(tag)
        if match and tuple(int(part) for part in match.groups()) < wanted:
            earlier.append((tuple(int(part) for part in match.groups()), tag))
    return max(earlier)[1] if earlier else None


def build(repo, version, commit_ref=None):
    """The package bytes and the fingerprint bytes for `version` at the commit."""
    kitrelease.parse_version(version)
    repo = Path(repo)
    commit = resolve_commit(repo, commit_ref or f"refs/tags/{version}")
    entries = tracked_files(repo, commit)
    contents = {path: git(repo, "cat-file", "blob", blob) for path, _, blob in entries}

    schema = SCHEMA_LINE.search(contents.get("core/identity.py", b"").decode("utf-8"))
    if not schema:
        raise kitrelease.Refused("core/identity.py doesn't give SCHEMA_VERSION on one line.")
    migrations = migrations_in(contents)
    earlier = previous_release(repo, version)
    if earlier is None:
        changes_stored_data = bool(migrations)
    else:
        before = migrations_in(
            path[len(FOLDER) + 1 :]
            for path in git(repo, "ls-tree", "-r", "--name-only", "--full-tree", earlier)
            .decode("utf-8")
            .splitlines()
            if path.startswith(f"{FOLDER}/")
        )
        changes_stored_data = bool(set(migrations) - set(before))

    fingerprint = {
        "version": version,
        "release_commit": commit,
        "identity_schema_version": int(schema[1]),
        "changes_stored_data": changes_stored_data,
        "migrations": migrations,
        "files": {path: kitrelease.sha256_bytes(data) for path, data in contents.items()},
    }
    fingerprint_bytes = (json.dumps(fingerprint, indent=2) + "\n").encode("utf-8")
    commit_time = int(git(repo, "show", "-s", "--format=%ct", commit).decode().strip())
    modes = {path: mode for path, mode, _ in entries}
    return package_bytes(contents, modes, commit_time), fingerprint_bytes


def package_bytes(contents, modes, when):
    """The `appkit/` folder as a .tar.gz, the same bytes every time for one commit."""
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as packed:
        with tarfile.open(fileobj=packed, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for path in sorted(contents):
                info = tarfile.TarInfo(f"{FOLDER}/{path}")
                info.size = len(contents[path])
                info.mtime = when
                info.mode = 0o755 if modes[path] == EXECUTABLE_MODE else 0o644
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                archive.addfile(info, io.BytesIO(contents[path]))
    return buffer.getvalue()


def released_problems(fingerprint, released_file):
    """Every way the release's migrations differ from the released list (BR5.4)."""
    listed = json.loads(Path(released_file).read_text(encoding="utf-8"))["migrations"]
    shipped = {}
    for path, checksum in fingerprint["files"].items():
        match = MIGRATION_FILE.match(path)
        if match:
            shipped[f"{match[1]}/{match[2]}.py"] = checksum
    problems = []
    for name, checksum in sorted(shipped.items()):
        if name not in listed:
            problems.append(f"{name} is not in the released-migrations list")
        elif listed[name] != checksum:
            problems.append(f"{name} differs from the released one")
    problems += [
        f"{name} was released but is missing" for name in sorted(set(listed) - set(shipped))
    ]
    return problems


def main(argv=None, repo=REPO_ROOT):
    parser = argparse.ArgumentParser(description="Build a kit release's package and fingerprint.")
    parser.add_argument("version")
    parser.add_argument("--commit", help="the commit to build (default: the version's tag)")
    parser.add_argument("--out", default=".", type=Path, help="where to write the two files")
    parser.add_argument("--released", type=Path, help="the released-migrations list to check")
    args = parser.parse_args(argv)
    try:
        package, fingerprint = build(repo, args.version, args.commit)
        if args.released:
            problems = released_problems(json.loads(fingerprint), args.released)
            if problems:
                for problem in problems:
                    print(f"Problem: {problem}")
                raise kitrelease.Refused("The release's migrations don't match the released list.")
    except kitrelease.Refused as problem:
        print(f"Build refused: {problem}")
        return 1
    except GitFailed as problem:
        print(f"Build failed: {problem}")
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    for name, data in (
        (kitrelease.package_name(args.version), package),
        (kitrelease.fingerprint_name(args.version), fingerprint),
    ):
        (args.out / name).write_bytes(data)
        print(f"{name}: {kitrelease.sha256_bytes(data)}")
    print(kitrelease.notes_line(kitrelease.sha256_bytes(fingerprint)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
