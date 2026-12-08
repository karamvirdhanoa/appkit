"""The database settings a confirmed save relies on, read back from a live connection
to a real database file (NFR9.9, NFR9.13).

Lifted from the journal's `tests/u3_mood_log/test_database_settings.py` at `6ef01aa`,
with its `file_database` helper from `tests/u3_mood_log/helpers.py` written again for
the kit: the made-up file holds the account table and the example app's note table in
place of the journal's tables.
"""

import contextlib
import copy
import tempfile
from pathlib import Path

from django.db import DEFAULT_DB_ALIAS, connection, connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.test import SimpleTestCase

from appkit.access.models import Account
from kitdemo.models import Note

FILE_DB_ALIAS = "made_up_file"


@contextlib.contextmanager
def file_database():
    """Swap the app's database for a made-up SQLite file in a throwaway folder, with
    the real settings. Use it in a SimpleTestCase, so the test database is left alone,
    and put the real connection back before anything else touches it."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        settings_dict = copy.deepcopy(connections[DEFAULT_DB_ALIAS].settings_dict)
        settings_dict["NAME"] = str(Path(folder) / "made-up-kittest.sqlite3")
        settings_dict["TEST"] = {}
        made_up = DatabaseWrapper(settings_dict, alias=FILE_DB_ALIAS)
        real = connections[DEFAULT_DB_ALIAS]
        connections[FILE_DB_ALIAS] = made_up
        connections[DEFAULT_DB_ALIAS] = made_up
        try:
            with made_up.schema_editor() as editor:
                for model in (Account, Note):
                    editor.create_model(model)
            yield settings_dict["NAME"]
        finally:
            connections[DEFAULT_DB_ALIAS] = real
            del connections[FILE_DB_ALIAS]
            made_up.close()


class LiveDatabaseSettingsTests(SimpleTestCase):
    def read(self, pragma):
        with connection.cursor() as cursor:
            return cursor.execute(f"PRAGMA {pragma}").fetchone()[0]

    def test_write_ahead_log_full_syncing_and_the_5_second_wait(self):
        with file_database():
            self.assertEqual(self.read("journal_mode"), "wal")
            self.assertEqual(self.read("synchronous"), 2)
            self.assertEqual(self.read("busy_timeout"), 5000)

    def test_writes_reserve_the_database_at_the_start_of_each_transaction(self):
        with file_database():
            self.assertEqual(connection.transaction_mode, "IMMEDIATE")
