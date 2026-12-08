"""Back up an app's database (W3; BR4.1, BR4.3, BR4.5, BR4.6; NFR2.6, NFR2.7).

Run it from the app's folder, with the app running:

    python appkit/ops/backup.py [--compose compose.laptop.yaml]

1. Reads the app's identity file; a bad one stops it (exit 2).
2. Reads `<P>BACKUP_DIR`; refuses it if unset, missing, inside a git repo or inside
   the app's folder (exit 1).
3. Checks the Compose file (project name starts with the short name, an `app`
   service) and reads the database's place in the container from it (exit 1).
4. Refuses if the app isn't running (exit 1): the copy is made inside it.
5. In the running app, SQLite's online backup API writes a temporary file in the
   data volume, with everything the write-ahead log holds folded in.
6. `docker compose cp` brings it out as `<short_name>-<UTC date-time>.sqlite3`;
   the temporary file is removed; the copy is made readable by you only.
7. The copy must open and pass SQLite's integrity check on the laptop, or it is
   removed (exit 2). Otherwise the path is printed (exit 0).

Only paths and outcomes are printed, never anything from the database.
"""

import argparse
import os
import sys
from pathlib import Path

# Run as `python appkit/ops/backup.py`, Python puts only appkit/ops/ on its path: add
# the folder that holds `appkit/`, so the kit's modules (none loads Django) import.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from appkit.core.identity import FILE_NAME, REPO_ROOT, IdentityError, load_identity  # noqa: E402
from appkit.ops.common import (  # noqa: E402
    DEFAULT_COMPOSE,
    Compose,
    DockerFailed,
    Refused,
    backup_folder,
    in_volume,
    keep_private,
    passes_integrity_check,
    stamp,
)

DONE, REFUSED, FAILED = 0, 1, 2


def parse(argv):
    parser = argparse.ArgumentParser(description="Back up the app's database.")
    parser.add_argument("--compose", default=DEFAULT_COMPOSE, help="the app's Compose file")
    return parser.parse_args(argv)


def main(argv=None, *, environ=None, compose=None, app_root=None, now=None):
    args = parse(argv)
    environ = os.environ if environ is None else environ
    app_root = Path(app_root or REPO_ROOT)
    try:
        identity = load_identity(app_root / FILE_NAME)
    except IdentityError as error:
        print(f"Backup stopped: {error}")
        return FAILED

    compose = compose or Compose(args.compose)
    try:
        folder = backup_folder(environ, identity, app_root)
        database = compose.check(identity)
        if not compose.app_is_running():
            raise Refused("The app isn't running. Start it, then back up.")
    except (Refused, DockerFailed) as problem:
        print(f"Backup refused: {problem}")
        return REFUSED

    when = stamp(now)
    temporary = in_volume(database, "backup", identity.short_name, when)
    backup_file = folder / f"{identity.short_name}-{when}.sqlite3"
    try:
        compose.step_in_running_app("backup", database, temporary)
        compose.copy_out(temporary, backup_file)
    except DockerFailed as problem:
        print(f"Backup failed: {problem}")
        backup_file.unlink(missing_ok=True)
        return FAILED
    finally:
        try:
            compose.step_in_running_app("remove", temporary)
        except DockerFailed:
            print("Warning: the temporary copy inside the app's data volume was not removed.")

    keep_private(backup_file)
    if not passes_integrity_check(backup_file):
        backup_file.unlink(missing_ok=True)
        print("Backup failed: the copy did not pass the integrity check, so it was removed.")
        return FAILED

    print(f"Backup saved: {backup_file}")
    return DONE


if __name__ == "__main__":
    sys.exit(main())
