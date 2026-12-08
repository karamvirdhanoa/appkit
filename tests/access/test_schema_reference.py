"""The `access` tables stay exactly the journal's, and released migrations never change
(BR2.3, BR5.4, NFR5.6).

- The schema reference test: the tables, indexes and migration names the kit's
  `access` migrations make in the test database equal
  `tests/reference/journal-access-schema.sql`, which was made once from the
  journal's migrations at `6ef01aa` by `checks/make_schema_reference.py`.
- The released-migrations test: every migration listed in
  `tests/reference/released-migrations.json` is still there, byte for byte.
- No pending database change: `makemigrations --check` finds nothing to write for
  any app, so the models and the migrations agree.

New for the kit (no journal source).
"""

import hashlib
import io
import json
from pathlib import Path

from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase

from checks.make_schema_reference import HEADER, schema_text

KIT_ROOT = Path(__file__).resolve().parents[2]
REFERENCE = KIT_ROOT / "tests" / "reference"
SCHEMA_FILE = REFERENCE / "journal-access-schema.sql"
RELEASED_FILE = REFERENCE / "released-migrations.json"
JOURNAL_ACCESS_MIGRATIONS = ("0001_initial", "0002_passcode_lock", "0003_people_and_invites")


def released():
    return json.loads(RELEASED_FILE.read_text(encoding="utf-8"))["migrations"]


class SchemaReferenceTests(TestCase):
    def test_the_access_tables_equal_the_journals(self):
        expected = SCHEMA_FILE.read_text(encoding="utf-8")
        self.assertEqual(schema_text(connection), expected)

    def test_the_reference_holds_definitions_and_names_only(self):
        text = SCHEMA_FILE.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(HEADER))
        self.assertNotIn("INSERT", text.upper())
        for name in JOURNAL_ACCESS_MIGRATIONS:
            self.assertIn(f"-- access {name}\n", text)

    def test_the_app_label_stays_access(self):
        tables = connection.introspection.table_names()
        for table in ("access_account", "access_invite", "access_passcode"):
            self.assertIn(table, tables)


class ReleasedMigrationTests(SimpleTestCase):
    def test_each_released_migration_is_unchanged(self):
        listed = released()
        self.assertTrue(listed)
        for name, digest in listed.items():
            app_label, file_name = name.split("/")
            path = KIT_ROOT / "appkit" / app_label / "migrations" / file_name
            with self.subTest(migration=name):
                self.assertTrue(path.is_file(), f"{name} was removed")
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_the_journals_three_access_migrations_are_listed(self):
        names = {f"access/{name}.py" for name in JOURNAL_ACCESS_MIGRATIONS}
        self.assertLessEqual(names, set(released()))

    def test_the_list_holds_only_shipped_migrations(self):
        for name in released():
            with self.subTest(migration=name):
                self.assertRegex(name, r"^[a-z_]+/\d{4}_[a-z0-9_]+\.py$")
                self.assertNotIn("kitdemo", name)


class NoPendingChangeTests(TestCase):
    def test_makemigrations_finds_nothing_to_write(self):
        out = io.StringIO()
        call_command("makemigrations", "--check", "--dry-run", stdout=out, stderr=out)
        self.assertIn("No changes detected", out.getvalue())
