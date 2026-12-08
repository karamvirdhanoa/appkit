"""Update an app's copy of the kit to a published release (W7; BR6.1 to BR6.5, BR6.7;
NFR7.1, NFR7.2). Run it from the app's folder, on a short-lived branch:

    python appkit/tools/update_kit.py <version>

1. It copies itself to a temporary folder in the app's folder and finishes from there,
   so it can replace the folder it started from (BR6.4).
2. It reads the app's identity file and copy record. An older version is refused
   (exit 1); the same version is "already on it" (exit 0, nothing changed).
3. It runs the copy check on the current copy, and refuses local edits (exit 1).
4. It reads the release's page on GitHub (no page: not a published release, exit 1)
   and downloads the release's fingerprint. The fingerprint's SHA-256 must equal the
   notes line, and its commit the commit the tag points at (exit 2 otherwise).
   Its identity schema version must equal the app's identity file's (exit 1).
5. It downloads the package and unpacks it into a temporary folder beside `appkit/`,
   refusing links, device files and paths outside `appkit/`, and checks every file
   against the fingerprint, with none missing or extra (exit 2).
6. It swaps the folders in one step and writes `appkit.lock.json`. If the swap fails,
   the old folder is put back (exit 2).
7. It lists the migrations the release adds, with a reminder to back up first.

Downloads go over HTTPS to github.com and GitHub's release-file hosts only, with no
key or token, at most 10 MB each, and the unpacked package at most 50 MB. On any
refusal or failure the old copy and copy record stay exactly as they were.

A fresh app with no copy yet uses the bootstrap command in RELEASING.md, which checks
the release before running its update script.

Standard library only; prints versions, file names and migration names only.
"""

import argparse
import io
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

try:
    from appkit.tools import check_kit_copy, kitrelease
except ImportError:  # run as a script or from the temporary copy
    import check_kit_copy
    import kitrelease

UPDATED, REFUSED, FAILED = 0, 1, 2
FROM_COPY = "--running-from-temporary-copy"
# What the temporary copy needs: this file and the two modules it imports.
OWN_FILES = ("update_kit.py", "kitrelease.py", "check_kit_copy.py")


# Step 1: run from a temporary copy -------------------------------------------------


def run_from_copy(version, app_root, run=subprocess.run):
    """Copy the updater into a temporary folder in the app's folder, run it from
    there, and remove the folder afterwards (BR6.4)."""
    here = Path(__file__).resolve().parent
    temporary = Path(app_root) / f".appkit-updater-{secrets.token_hex(4)}"
    temporary.mkdir()
    try:
        for name in OWN_FILES:
            shutil.copyfile(here / name, temporary / name)
        result = run(  # noqa: S603 - this computer's Python and the updater's own copy
            [sys.executable, str(temporary / "update_kit.py"), version, FROM_COPY],
            cwd=app_root,
            check=False,
        )
        return result.returncode
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


# Steps 2 to 7 ---------------------------------------------------------------------


def check_members(archive):
    """The package's members, if every one is a regular file or folder under
    `appkit/` and the whole is no bigger than the unpacked cap (NFR7.1)."""
    members, total = [], 0
    for member in archive:
        path = PurePosixPath(member.name)
        if (
            path.is_absolute()
            or ".." in path.parts
            or "\\" in member.name
            or not path.parts
            or path.parts[0] != kitrelease.KIT_FOLDER
        ):
            raise kitrelease.Failed("The package holds a path outside appkit/.")
        if not (member.isreg() or member.isdir()):
            raise kitrelease.Failed("The package holds a link or a device file.")
        total += member.size
        if total > kitrelease.MAX_UNPACKED:
            raise kitrelease.Failed("The unpacked package would be larger than 50 MB.")
        members.append(member)
    return members


def unpack(package, folder):
    """Unpack the package into `folder` after checking every member."""
    try:
        with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
            members = check_members(archive)
            archive.extractall(folder, members=members, filter="data")
    except (tarfile.TarError, OSError, EOFError) as error:
        raise kitrelease.Failed("The package could not be unpacked.") from error


def fetch_release(version, releases):
    """The release's fingerprint, checked against the notes line and the tag."""
    try:
        page = kitrelease.fetch(releases.page(version), releases.policy).decode("utf-8", "replace")
    except kitrelease.NotFound as error:
        raise kitrelease.Refused(f"{version} is not a published release.") from error
    try:
        data = releases.fetch_fingerprint(version)
    except kitrelease.NotFound as error:
        raise kitrelease.Refused(
            f"{version} has no fingerprint attached, so it can't be used."
        ) from error
    if kitrelease.notes_sha256(page) != kitrelease.sha256_bytes(data):
        raise kitrelease.Failed(
            "The fingerprint does not match the checksum line in the release notes."
        )
    fingerprint = kitrelease.parse_fingerprint(data, version)
    if releases.tag_commit(page) != fingerprint["release_commit"]:
        raise kitrelease.Failed("The fingerprint's commit is not the commit the tag points at.")
    return fingerprint


def current_version(app_root):
    """The current copy's version, or None for a fresh app with neither a copy nor a
    copy record (the bootstrap). A copy without a readable record is refused."""
    folder = app_root / kitrelease.KIT_FOLDER
    if not (app_root / kitrelease.COPY_RECORD).exists() and not folder.exists():
        return None
    try:
        return kitrelease.read_copy_record(app_root)
    except kitrelease.Failed as problem:
        raise kitrelease.Refused(str(problem)) from problem


def update(version, app_root, releases=None, now=None, rename=os.rename):
    """Update the copy in `app_root` to `version`. Returns the exit code."""
    releases = releases or kitrelease.Releases()
    app_root = Path(app_root)
    try:
        wanted = kitrelease.parse_version(version)
        schema = kitrelease.identity_schema_version(app_root)
        current = current_version(app_root)
        if current == version:
            print(f"Already on {version}: nothing changed.")
            return UPDATED
        if current and kitrelease.parse_version(current) > wanted:
            raise kitrelease.Refused(
                f"{version} is older than this copy ({current}); the kit never moves back. "
                "A fix comes as a newer release."
            )
        old_migrations = []
        if current:
            code, lines = check_kit_copy.check(app_root, releases)
            if code == check_kit_copy.DIFFERS:
                raise kitrelease.Refused("The kit copy has local edits:\n" + "\n".join(lines[1:-1]))
            if code != check_kit_copy.PASSED:
                raise kitrelease.Failed(lines[0].removeprefix("Copy check failed: "))
            old = kitrelease.parse_fingerprint(releases.fetch_fingerprint(current), current)
            old_migrations = old["migrations"]
        fingerprint = fetch_release(version, releases)
        if fingerprint["identity_schema_version"] != schema:
            raise kitrelease.Refused(
                f"{version} reads identity files of schema version "
                f"{fingerprint['identity_schema_version']}, and this app's is {schema}."
            )
        package = kitrelease.fetch(
            releases.download(kitrelease.package_name(version), version), releases.policy
        )
    except kitrelease.Refused as problem:
        print(f"Update refused: {problem}")
        return REFUSED
    except kitrelease.Failed as problem:
        print(f"Update failed: {problem} The kit copy was not changed.")
        return FAILED

    incoming = app_root / f".appkit-incoming-{secrets.token_hex(4)}"
    try:
        incoming.mkdir()
        unpack(package, incoming)
        differences = kitrelease.compare(fingerprint["files"], incoming / kitrelease.KIT_FOLDER)
        if differences:
            raise kitrelease.Failed(
                "The package does not match its fingerprint:\n" + "\n".join(differences.lines())
            )
        swap(app_root, incoming, version, now, rename)
    except kitrelease.Failed as problem:
        print(f"Update failed: {problem} The kit copy was not changed.")
        return FAILED
    finally:
        shutil.rmtree(incoming, ignore_errors=True)

    print(f"Updated the kit copy to {version}.")
    added = [name for name in fingerprint["migrations"] if name not in old_migrations]
    if added:
        print("This release adds database changes: " + ", ".join(added) + ".")
        print("Back up the database with appkit/ops/backup.py before restarting the app.")
    return UPDATED


def swap(app_root, incoming, version, now, rename):
    """Put the new folder in place and write the record, or leave the old ones."""
    kit = app_root / kitrelease.KIT_FOLDER
    record = app_root / kitrelease.COPY_RECORD
    new_record = app_root / f"{kitrelease.COPY_RECORD}.new"
    retired = app_root / f".appkit-old-{secrets.token_hex(4)}"
    moved_old = placed_new = False
    try:
        new_record.write_text(kitrelease.copy_record_text(version, now), encoding="utf-8")
        if kit.exists():
            rename(kit, retired)
            moved_old = True
        rename(incoming / kitrelease.KIT_FOLDER, kit)
        placed_new = True
        os.replace(new_record, record)
    except OSError as error:
        if placed_new:
            shutil.rmtree(kit, ignore_errors=True)
        if moved_old:
            os.rename(retired, kit)
        new_record.unlink(missing_ok=True)
        raise kitrelease.Failed(
            "The folders could not be swapped; the old copy was put back."
        ) from error
    shutil.rmtree(retired, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Update this app's copy of the kit.")
    parser.add_argument("version")
    parser.add_argument(FROM_COPY, action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    app_root = Path.cwd()
    if not getattr(args, FROM_COPY.lstrip("-").replace("-", "_")):
        return run_from_copy(args.version, app_root)
    return update(args.version, app_root)


if __name__ == "__main__":
    sys.exit(main())
