"""The database steps backup and restore run inside the app's container (W3, W4;
BR4.3, BR4.4, NFR5.5).

They run as the app's own non-root user, in the running app container
(`docker compose exec`) or in a one-off container on the same data volume
(`docker compose run`), started as:

    python -m appkit.ops.db_steps backup <database> <new file>
    python -m appkit.ops.db_steps install <incoming file> <database>
    python -m appkit.ops.db_steps remove <file>

Each copy uses SQLite's online backup API, so everything the write-ahead log holds is
folded in and the result is one self-contained file, never a plain file copy. The
copies are left in rollback-journal mode, so they open on their own; the app turns
write-ahead logging back on when it next opens the database.

Standard library only. Nothing from the database is ever printed: a failure prints
only the kind of error, and the exit code says which step failed.
"""

import os
import sqlite3
import sys

OK = 0
FAILED = 1
WRONG_USE = 2
MISSING = 3


class StepFailed(Exception):
    def __init__(self, code, kind):
        super().__init__(kind)
        self.code = code
        self.kind = kind


def _copy(source_path, target_path):
    """Write `target_path` from `source_path` with the online backup API."""
    source = sqlite3.connect(source_path)
    try:
        target = sqlite3.connect(target_path)
        try:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            (result,) = target.execute("PRAGMA integrity_check").fetchone()
        finally:
            target.close()
    finally:
        source.close()
    if result != "ok":
        raise StepFailed(FAILED, "integrity_check_failed")


def backup(database, new_file):
    """A consistent copy of `database` at `new_file`, which must not exist yet."""
    if not os.path.isfile(database):
        raise StepFailed(MISSING, "database_missing")
    if os.path.exists(new_file):
        raise StepFailed(WRONG_USE, "target_exists")
    try:
        _copy(database, new_file)
    except BaseException:
        _remove_quietly(new_file)
        raise


def install(incoming, database):
    """Put `incoming` in place as `database`, written afresh by this (the app's) user.

    The new file is written beside the database, the incoming file and any `-wal` and
    `-shm` files beside the database are removed, then the new file is renamed over
    the database in one step. So a stale write-ahead log is never paired with the
    restored file.
    """
    if not os.path.isfile(incoming):
        raise StepFailed(MISSING, "incoming_missing")
    new_file = f"{database}.restoring"
    _remove_quietly(new_file)
    try:
        _copy(incoming, new_file)
    except BaseException:
        _remove_quietly(new_file)
        raise
    os.remove(incoming)
    for leftover in (f"{database}-wal", f"{database}-shm"):
        _remove_quietly(leftover)
    os.replace(new_file, database)


def remove(path):
    _remove_quietly(path)


def _remove_quietly(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


STEPS = {"backup": (backup, 2), "install": (install, 2), "remove": (remove, 1)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in STEPS or len(argv) - 1 != STEPS[argv[0]][1]:
        print("db_steps: wrong use", file=sys.stderr)
        return WRONG_USE
    step, _ = STEPS[argv[0]]
    try:
        step(*argv[1:])
    except StepFailed as failed:
        print(f"db_steps: {failed.kind}", file=sys.stderr)
        return failed.code
    except (sqlite3.Error, OSError) as error:
        print(f"db_steps: {type(error).__name__}", file=sys.stderr)
        return FAILED
    return OK


if __name__ == "__main__":
    sys.exit(main())
