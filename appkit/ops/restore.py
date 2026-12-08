"""Restore an app's database from a backup (W4; BR4.4, BR4.5, BR4.6; NFR5.5).

Run it from the app's folder:

    python appkit/ops/restore.py <backup file> [--compose compose.laptop.yaml]

Nothing is stopped until every check has passed and you have typed `yes`:

1. Reads the app's identity file; a bad one stops it (exit 2).
2. The backup file must exist, open and pass SQLite's integrity check (exit 1).
3. The backup must not record database changes this code doesn't know (it would be
   newer than the code): those are named and it stops (exit 1). Changes the code
   has that the backup lacks (an older backup) are warned about at the question.
   The backup folder and the Compose file are checked as for a backup (exit 1).
4. Asks: "Restore <app> from <file>? ..."; anything but `yes` stops (exit 1).
5. Stops the app.
6. A one-off container on the same data volume makes the safety copy with SQLite's
   online backup API, and it is brought out to the backup folder as
   `<short_name>-before-restore-<UTC date-time>.sqlite3`.
7. The backup goes into the volume under a temporary name; the one-off container,
   running as the app's own non-root user, writes a new file from it with the
   backup API, removes any `-wal` and `-shm` files beside the database, and renames
   the new file over the database in one step.
8. Starts the app and runs its health command, a few times while it starts up.
9. Healthy: exit 0. Not healthy: the safety copy's path and how to put it back
   (exit 2); a backup older than the code gets its own message.

Only paths, names and outcomes are printed, never anything from the database.
"""

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# Run as `python appkit/ops/restore.py`, Python puts only appkit/ops/ on its path:
# add the folder that holds `appkit/`, so the kit's modules (none loads Django) import.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from appkit.core import copy_record  # noqa: E402
from appkit.core.identity import FILE_NAME, REPO_ROOT, IdentityError, load_identity  # noqa: E402
from appkit.ops.common import (  # noqa: E402
    DEFAULT_COMPOSE,
    Compose,
    DockerFailed,
    Refused,
    applied_migrations,
    backup_folder,
    change_names,
    in_volume,
    keep_private,
    known_migrations,
    passes_integrity_check,
    stamp,
)

DONE, REFUSED, FAILED = 0, 1, 2
# How often, and how far apart, health is asked while the app starts.
HEALTH_TRIES = 6
HEALTH_WAIT_SECONDS = 5


def parse(argv):
    parser = argparse.ArgumentParser(description="Restore the app's database from a backup.")
    parser.add_argument("backup", help="the backup file to restore")
    parser.add_argument("--compose", default=DEFAULT_COMPOSE, help="the app's Compose file")
    return parser.parse_args(argv)


def check_backup_file(path):
    """Step 2: the file exists, opens and passes the integrity check."""
    if not path.is_file():
        raise Refused(f"The backup file doesn't exist: {path}")
    if not passes_integrity_check(path):
        raise Refused(f"The backup file doesn't open as a sound database: {path}")


def check_changes(path, app_root):
    """Step 3: refuse a backup newer than the code; return the changes an older
    backup lacks, for the warning."""
    applied = applied_migrations(path)
    known = known_migrations(app_root)
    unknown = known.unknown(applied)
    if unknown:
        message = (
            "The backup records database changes this code doesn't have, so it was made "
            f"by a newer version: {change_names(unknown)}."
        )
        if any(label in known.kit_labels for label, _ in unknown):
            message += (
                f" Some are the kit's: this copy of the kit is {copy_version(app_root)}, "
                "so take a newer kit release first."
            )
        raise Refused(message)
    return known.missing(applied)


def copy_version(app_root):
    try:
        return copy_record.kit_version(Path(app_root) / copy_record.FILE_NAME)
    except copy_record.CopyRecordError:
        return "of an unknown version (its copy record is missing or unreadable)"


def readable_staging_copy(backup, folder):
    """A copy of the backup the app's user can read once Docker puts it in the volume
    owned by root: Docker keeps the file's permissions, and a backup is made readable
    by its owner only."""
    staged = Path(folder) / "incoming.sqlite3"
    shutil.copyfile(backup, staged)
    os.chmod(staged, 0o644)
    return staged


def wait_for_health(compose, sleep):
    code, lines = 1, []
    for attempt in range(HEALTH_TRIES):
        code, lines = compose.health()
        if code == 0:
            break
        if attempt < HEALTH_TRIES - 1:
            sleep(HEALTH_WAIT_SECONDS)
    return code, lines


def main(argv=None, *, environ=None, compose=None, app_root=None, now=None, ask=input, sleep=None):
    args = parse(argv)
    environ = os.environ if environ is None else environ
    app_root = Path(app_root or REPO_ROOT)
    sleep = sleep or time.sleep
    try:
        identity = load_identity(app_root / FILE_NAME)
    except IdentityError as error:
        print(f"Restore stopped: {error}")
        return FAILED

    backup = Path(args.backup).expanduser().resolve()
    compose = compose or Compose(args.compose)
    try:
        check_backup_file(backup)
        lacking = check_changes(backup, app_root)
        folder = backup_folder(environ, identity, app_root)
        database = compose.check(identity)
    except (Refused, DockerFailed) as problem:
        print(f"Restore refused: {problem}")
        return REFUSED

    if lacking:
        print(
            "Warning: the backup is older than this code. It lacks these database "
            f"changes, which will need applying after the restore: {change_names(lacking)}."
        )
    answer = ask(
        f"Restore {identity.app_name} from {backup}? "
        "This replaces its current database. Type yes to go on: "
    )
    if answer.strip() != "yes":
        print("Restore stopped: nothing was changed.")
        return REFUSED

    when = stamp(now)
    safety_in_volume = in_volume(database, "before-restore", identity.short_name, when)
    incoming = in_volume(database, "incoming", identity.short_name, when)
    safety_copy = folder / f"{identity.short_name}-before-restore-{when}.sqlite3"
    try:
        compose.stop_app()
    except DockerFailed as problem:
        print(f"Restore failed: {problem} Nothing was changed.")
        return FAILED

    try:
        compose.step_in_one_off_container("backup", database, safety_in_volume)
        compose.copy_out(safety_in_volume, safety_copy)
        keep_private(safety_copy)
        if not passes_integrity_check(safety_copy):
            safety_copy.unlink(missing_ok=True)
            raise DockerFailed("The safety copy did not pass the integrity check.")
        with tempfile.TemporaryDirectory(prefix=f"{identity.short_name}-restore-") as staging:
            compose.copy_in(readable_staging_copy(backup, staging), incoming)
        compose.step_in_one_off_container("install", incoming, database)
    except DockerFailed as problem:
        print(f"Restore failed: {problem} The current database was not replaced.")
        print(start_again(compose))
        return FAILED
    finally:
        for leftover in (safety_in_volume, incoming):
            try:
                compose.step_in_one_off_container("remove", leftover)
            except DockerFailed:
                print("Warning: a temporary file inside the app's data volume was not removed.")

    try:
        compose.start_app()
    except DockerFailed as problem:
        print(f"Restore failed after the database was replaced: {problem}")
        print(put_back(safety_copy, args.compose))
        return FAILED

    code, lines = wait_for_health(compose, sleep)
    if code == 0:
        print(f"Restored {identity.app_name} from {backup}. The app is working.")
        print(f"Safety copy of the database it replaced: {safety_copy}")
        return DONE

    if lacking or any(line.startswith("database not up to date") for line in lines):
        print(
            "Restore done, but the restored database needs updating before the app will "
            "start. Check this is the backup you meant, then run: "
            f"docker compose -f {args.compose} run --rm app python manage.py migrate"
        )
        print(f"Safety copy of the database it replaced: {safety_copy}")
        return FAILED

    print("Restore done, but the app's health check is not passing.")
    print(put_back(safety_copy, args.compose))
    return FAILED


def start_again(compose):
    try:
        compose.start_app()
    except DockerFailed:
        return "The app could not be started again: start it with docker compose start app."
    return "The app was started again."


def put_back(safety_copy, compose_file):
    return (
        f"Safety copy of the database it replaced: {safety_copy}\n"
        "To put it back, run: python appkit/ops/restore.py "
        f"{safety_copy} --compose {compose_file}"
    )


if __name__ == "__main__":
    sys.exit(main())
