"""A made-up stand-in for an app's manage.py, inside the tiny test image only.

    python manage.py serve          keep a connection open, as a running app does
    python manage.py seed <json>    make the database: notes and recorded changes
    python manage.py write <text>   add a note, leaving it in the write-ahead log
    python manage.py plant-stale-log  leave a stale write-ahead log beside the database
    python manage.py owner          print the database file's owner's user number
    python manage.py health         "working", or "not working" and why (exit 1)

`TINY_EXPECTED` (JSON list of [label, name]) is the changes this made-up code has.
Made-up data only; nothing from the database is printed.
"""

import json
import os
import shutil
import sqlite3
import sys
import time

DATABASE = os.environ.get("KIT_DB_PATH", "/data/kittest.sqlite3")


def connect(path=DATABASE):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA wal_autocheckpoint=0")
    return connection


def serve():
    connection = connect() if os.path.exists(DATABASE) else None
    while True:
        if connection is None and os.path.exists(DATABASE):
            connection = connect()
        time.sleep(1)


def seed(spec):
    spec = json.loads(spec)
    connection = connect()
    connection.execute("CREATE TABLE django_migrations (app TEXT, name TEXT)")
    connection.execute("CREATE TABLE note (text TEXT)")
    connection.executemany("INSERT INTO django_migrations VALUES (?, ?)", spec["migrations"])
    connection.executemany("INSERT INTO note VALUES (?)", [(n,) for n in spec["notes"]])
    connection.commit()
    connection.close()


def write(text):
    connection = connect()
    connection.execute("INSERT INTO note VALUES (?)", (text,))
    connection.commit()
    connection.close()


def plant_stale_log():
    """A log written against the current database's pages, left beside it, as a crash
    would leave one. Made in a scratch copy, so the database itself is not changed."""
    scratch = "/tmp/stale.sqlite3"  # noqa: S108 - inside the throwaway test container
    shutil.copyfile(DATABASE, scratch)
    connection = connect(scratch)
    connection.execute("INSERT INTO note VALUES ('Made-up stale row')")
    connection.commit()
    shutil.copyfile(f"{scratch}-wal", f"{DATABASE}-wal")
    connection.close()


def health():
    expected = {tuple(pair) for pair in json.loads(os.environ.get("TINY_EXPECTED", "[]"))}
    try:
        connection = sqlite3.connect(f"file:{DATABASE}?mode=ro", uri=True)
        (result,) = connection.execute("PRAGMA integrity_check").fetchone()
        applied = set(connection.execute("SELECT app, name FROM django_migrations"))
        connection.close()
    except sqlite3.Error:
        print("not working: database\ndatabase: not readable")
        return 1
    missing = sorted(expected - applied)
    if result != "ok":
        print("not working: database\ndatabase: not readable")
        return 1
    if missing:
        names = ", ".join(f"{label}.{name}" for label, name in missing)
        print(f"not working: database not up to date\ndatabase not up to date: {names}")
        return 1
    print("working\ndatabase: readable\ndatabase up to date")
    return 0


def main(argv):
    match argv:
        case ["serve"]:
            serve()
        case ["seed", spec]:
            seed(spec)
        case ["write", text]:
            write(text)
        case ["plant-stale-log"]:
            plant_stale_log()
        case ["owner"]:
            print(os.stat(DATABASE).st_uid)
        case ["health"]:
            return health()
        case _:
            print("tiny manage.py: wrong use", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
