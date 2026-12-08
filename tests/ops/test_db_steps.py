"""The database steps run inside the app's container (W3 step 5, W4 steps 6 and 7;
BR4.3, BR4.4, NFR5.5). Run here on made-up files in a temporary folder, as the
container would run them.

- A backup holds a row that was still only in the write-ahead log.
- The copy is one self-contained file that opens and passes the integrity check.
- Installing a backup removes a stale `-wal` file, so it is never replayed over it.
- Nothing from the database is printed.

New for the kit (no journal source). Made-up data only.
"""

import contextlib
import io
import sqlite3
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from appkit.ops import db_steps
from appkit.ops.common import passes_integrity_check
from tests.ops.fake_compose import MARKER, notes_in


def run_step(*args):
    errors, printed = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(printed):
        code = db_steps.main(list(args))
    return code, printed.getvalue() + errors.getvalue()


class StepTestCase(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="kittest-steps-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.database = self.folder / "kittest.sqlite3"

    def database_with_a_row_in_the_log(self, text):
        """A WAL database whose newest row sits in the write-ahead log only; the
        connection stays open, as the running app's would."""
        writer = sqlite3.connect(self.database)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE note (text TEXT)")
        writer.execute("INSERT INTO note VALUES ('Made-up first note')")
        writer.commit()
        writer.execute("INSERT INTO note VALUES (?)", (text,))
        writer.commit()
        wal = Path(f"{self.database}-wal")
        self.assertGreater(wal.stat().st_size, 0)
        return writer


class BackupStepTests(StepTestCase):
    def test_the_copy_holds_the_row_still_in_the_write_ahead_log(self):
        self.database_with_a_row_in_the_log(MARKER)
        copy = self.folder / "copy.sqlite3"
        code, output = run_step("backup", str(self.database), str(copy))
        self.assertEqual(code, db_steps.OK)
        self.assertEqual(notes_in(copy), ["Made-up first note", MARKER])
        self.assertNotIn(MARKER, output)

    def test_the_copy_is_one_self_contained_file_that_passes_the_check(self):
        self.database_with_a_row_in_the_log("Made-up note")
        copy = self.folder / "copy.sqlite3"
        run_step("backup", str(self.database), str(copy))
        self.assertFalse(Path(f"{copy}-wal").exists())
        connection = sqlite3.connect(copy)
        try:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        finally:
            connection.close()
        self.assertTrue(passes_integrity_check(copy))

    def test_a_missing_database_is_never_created(self):
        code, output = run_step("backup", str(self.database), str(self.folder / "copy.sqlite3"))
        self.assertEqual(code, db_steps.MISSING)
        self.assertFalse(self.database.exists())
        self.assertIn("database_missing", output)

    def test_an_existing_target_is_never_overwritten(self):
        self.database_with_a_row_in_the_log("Made-up note")
        target = self.folder / "copy.sqlite3"
        target.write_bytes(b"made-up")
        self.assertEqual(run_step("backup", str(self.database), str(target))[0], db_steps.WRONG_USE)
        self.assertEqual(target.read_bytes(), b"made-up")

    def test_a_broken_source_leaves_no_copy(self):
        self.database.write_bytes(b"made-up bytes, not a database" * 200)
        target = self.folder / "copy.sqlite3"
        code, output = run_step("backup", str(self.database), str(target))
        self.assertEqual(code, db_steps.FAILED)
        self.assertFalse(target.exists())
        self.assertIn("DatabaseError", output)


class InstallStepTests(StepTestCase):
    def make_backup(self, text):
        backup = self.folder / "incoming.sqlite3"
        connection = sqlite3.connect(backup)
        connection.execute("CREATE TABLE note (text TEXT)")
        connection.execute("INSERT INTO note VALUES (?)", (text,))
        connection.commit()
        connection.close()
        return backup

    def test_a_stale_write_ahead_log_is_not_replayed(self):
        # The current database, with a newer row only in its write-ahead log.
        writer = self.database_with_a_row_in_the_log("Made-up row from the old log")
        stale = Path(f"{self.database}-wal").read_bytes()
        writer.close()
        # As if the stop had left the log behind: put it back beside the database.
        Path(f"{self.database}-wal").write_bytes(stale)
        incoming = self.make_backup("Made-up restored note")

        code, _ = run_step("install", str(incoming), str(self.database))
        self.assertEqual(code, db_steps.OK)
        self.assertFalse(Path(f"{self.database}-wal").exists())
        self.assertFalse(Path(f"{self.database}-shm").exists())
        self.assertFalse(incoming.exists())
        self.assertFalse(Path(f"{self.database}.restoring").exists())
        self.assertEqual(notes_in(self.database), ["Made-up restored note"])

    def test_the_installed_file_takes_writes(self):
        self.make_backup("Made-up restored note")
        self.database.write_bytes(b"")
        run_step("install", str(self.folder / "incoming.sqlite3"), str(self.database))
        connection = sqlite3.connect(self.database)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("INSERT INTO note VALUES ('Made-up new note')")
        connection.commit()
        connection.close()
        self.assertEqual(notes_in(self.database), ["Made-up restored note", "Made-up new note"])

    def test_a_broken_incoming_file_leaves_the_database_alone(self):
        self.database_with_a_row_in_the_log("Made-up kept note").close()
        incoming = self.folder / "incoming.sqlite3"
        incoming.write_bytes(b"made-up bytes, not a database" * 200)
        code, _ = run_step("install", str(incoming), str(self.database))
        self.assertEqual(code, db_steps.FAILED)
        self.assertIn("Made-up kept note", notes_in(self.database))
        self.assertFalse(Path(f"{self.database}.restoring").exists())

    def test_a_missing_incoming_file_changes_nothing(self):
        self.assertEqual(
            run_step("install", str(self.folder / "none"), str(self.database))[0], db_steps.MISSING
        )
        self.assertFalse(self.database.exists())


class UseTests(StepTestCase):
    def test_wrong_use_is_refused(self):
        for args in ((), ("made-up",), ("backup", "one"), ("remove",)):
            with self.subTest(args=args):
                self.assertEqual(run_step(*args)[0], db_steps.WRONG_USE)

    def test_remove_removes_and_ignores_a_missing_file(self):
        path = self.folder / "made-up.tmp"
        path.write_bytes(b"x")
        self.assertEqual(run_step("remove", str(path))[0], db_steps.OK)
        self.assertFalse(path.exists())
        self.assertEqual(run_step("remove", str(path))[0], db_steps.OK)

    def test_the_steps_use_only_the_standard_library(self):
        source = Path(db_steps.__file__).read_text(encoding="utf-8")
        imports = {
            line.split()[1] for line in source.splitlines() if line.startswith(("import ", "from "))
        }
        self.assertEqual(imports, {"os", "sqlite3", "sys"})
