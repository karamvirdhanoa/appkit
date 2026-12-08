"""Writes a plain-text description of the `access` tables a project's migrations make
(BR2.3): the migration names, then each table's and each index's definition, sorted
by name. No rows are ever read or written, so the file holds no data.

Made once, against the journal at `6ef01aa`, to produce
`tests/reference/journal-access-schema.sql`; the kit's schema reference test then
compares the kit's own migrations with it. It never writes a database file: the
database it builds lives in memory and is gone when the script ends.

Run it from the kit's folder, naming the project whose migrations to read:

    python checks/make_schema_reference.py --source <project folder> --app access \
        --out tests/reference/journal-access-schema.sql
"""

import argparse
import sys
from pathlib import Path

HEADER = (
    "-- The access tables made by the journal's migrations at 6ef01aa (BR2.3).\n"
    "-- Made by checks/make_schema_reference.py. Table and index definitions and\n"
    "-- migration names only; no rows.\n"
)
APP_LABEL = "access"


def schema_text(connection, app_label=APP_LABEL):
    """The description of `app_label`'s tables in an open database connection."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT name FROM django_migrations WHERE app = %s ORDER BY name", [app_label]
        )
        migrations = [row[0] for row in cursor.fetchall()]
        cursor.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE sql IS NOT NULL ORDER BY type DESC, name"
        )
        definitions = [
            (kind, name, sql)
            for kind, name, table, sql in cursor.fetchall()
            if table.startswith(f"{app_label}_")
        ]
    lines = ["-- migrations"]
    lines += [f"-- {app_label} {name}" for name in migrations]
    for kind, name, sql in definitions:
        lines.append(f"-- {kind} {name}")
        lines.append(f"{sql};")
    return HEADER + "\n".join(lines) + "\n"


def _set_up_django(source, app_module):
    """A bare Django set-up over the project at `source`, with an in-memory database."""
    sys.path.insert(0, str(source))
    import django
    from django.conf import settings

    settings.configure(
        INSTALLED_APPS=[
            "django.contrib.contenttypes",
            "django.contrib.auth",
            "django.contrib.sessions",
            app_module,
            "axes",
        ],
        AUTH_USER_MODEL=f"{APP_LABEL}.Account",
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
    )
    django.setup()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--app", default=APP_LABEL, help="the app's module, such as access")
    parser.add_argument("--out", required=True, type=Path)
    arguments = parser.parse_args(argv)

    _set_up_django(arguments.source.resolve(), arguments.app)
    from django.core.management import call_command
    from django.db import connection

    call_command("migrate", APP_LABEL, verbosity=0, interactive=False)
    arguments.out.write_text(schema_text(connection), encoding="utf-8", newline="\n")
    print(f"Wrote {arguments.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
