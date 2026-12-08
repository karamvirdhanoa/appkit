"""The restore script (W4; BR4.4, BR4.5, BR4.6; NFR5.5; plan Step 12).

These tests need no Docker: `FakeDocker` (tests/ops/fake_compose.py) answers the
`docker compose` commands and runs the real database steps on a made-up volume
folder. What only real Docker can show (the restored file belongs to the app's
non-root user, who can write to it) is in `tests/ops/test_backup_restore_docker.py`
(tagged `docker`).

New for the kit (no journal source). Made-up data only.
"""

import contextlib
import io
import json
import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest import skipIf

from django.test import SimpleTestCase

from appkit.ops import restore
from appkit.ops.common import Compose, passes_integrity_check
from tests.ops.fake_compose import (
    LIBRARY_MIGRATIONS,
    MARKER,
    FakeDocker,
    MadeUpApp,
    all_migrations,
    notes_in,
    safe_config,
)

WHEN = datetime(2026, 12, 8, 9, 30, tzinfo=UTC)
SAFETY_NAME = "kittest-before-restore-20261208T093000Z.sqlite3"
CURRENT_NOTES = ["Made-up current note"]
BACKUP_NOTES = ["Made-up older note one", "Made-up older note two"]


class RestoreTestCase(SimpleTestCase):
    def setUp(self):
        self.app = MadeUpApp()
        self.addCleanup(self.app.cleanup)
        self.app.make_database(notes=CURRENT_NOTES)
        self.backup = self.app.make_database(
            self.app.backups / "kittest-20261201T080000Z.sqlite3", notes=BACKUP_NOTES
        )
        self.docker = FakeDocker(self.app)
        self.questions = []
        self.waits = []

    def run_restore(self, answer="yes", backup=None, environ=None):
        def ask(question):
            self.questions.append(question)
            return answer

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = restore.main(
                [str(backup or self.backup)],
                environ=self.app.environ if environ is None else environ,
                compose=Compose(self.app.compose_file, run=self.docker),
                app_root=self.app.root,
                now=WHEN,
                ask=ask,
                sleep=self.waits.append,
            )
        return code, printed.getvalue()

    def assert_nothing_changed(self):
        self.assertEqual(notes_in(self.app.database), CURRENT_NOTES)
        changing = ("stop", "start", "run", "cp", "exec")
        self.assertFalse([c for c in self.docker.commands() if c.startswith(changing)])
        self.assertFalse(list(self.app.backups.glob("*before-restore*")))

    def assert_refused(self, words, **options):
        code, printed = self.run_restore(**options)
        self.assertEqual(code, restore.REFUSED, printed)
        self.assertIn("Restore refused", printed)
        self.assertIn(words, printed)
        self.assertEqual(self.questions, [], "refusals come before the question")
        self.assert_nothing_changed()
        return printed


class RefusalTests(RestoreTestCase):
    def test_a_missing_backup_file_is_refused_before_anything_stops(self):
        self.assert_refused("doesn't exist", backup=self.app.backups / "made-up-missing.sqlite3")

    def test_a_file_that_is_not_a_database_is_refused(self):
        junk = self.app.backups / "made-up-junk.sqlite3"
        junk.write_bytes(b"made-up bytes, not a database")
        self.assert_refused("doesn't open as a sound database", backup=junk)

    def test_a_backup_with_no_record_of_changes_is_refused(self):
        bare = self.app.backups / "made-up-bare.sqlite3"
        connection = sqlite3.connect(bare)
        connection.execute("CREATE TABLE note (text TEXT)")
        connection.commit()
        connection.close()
        self.assert_refused("no readable record of database changes", backup=bare)

    def test_a_backup_newer_than_the_kit_copy_is_refused_naming_the_changes(self):
        (self.app.root / "appkit.lock.json").write_text(
            json.dumps({"version": "v0.0.7", "copied_at": "2026-12-01T08:00:00+00:00"}),
            encoding="utf-8",
        )
        newer = self.app.make_database(
            self.app.backups / "made-up-newer.sqlite3",
            migrations=[*all_migrations(), ("access", "0004_made_up_later")],
        )
        printed = self.assert_refused("access.0004_made_up_later", backup=newer)
        self.assertIn("this copy of the kit is v0.0.7", printed)
        self.assertIn("take a newer kit release first", printed)

    def test_a_backup_newer_than_the_apps_own_code_is_refused_without_kit_advice(self):
        newer = self.app.make_database(
            self.app.backups / "made-up-newer.sqlite3",
            migrations=[*all_migrations(), ("kitdemo", "0002_made_up_later")],
        )
        printed = self.assert_refused("kitdemo.0002_made_up_later", backup=newer)
        self.assertNotIn("kit release", printed)

    def test_a_newer_kit_change_with_no_copy_record_says_the_version_is_unknown(self):
        newer = self.app.make_database(
            self.app.backups / "made-up-newer.sqlite3",
            migrations=[*all_migrations(), ("access", "0004_made_up_later")],
        )
        printed = self.assert_refused("access.0004_made_up_later", backup=newer)
        self.assertIn("unknown version", printed)

    def test_changes_kept_by_libraries_in_the_image_are_not_compared(self):
        # The made-up backup records `sessions` and `auth` changes no file here knows.
        self.assertTrue(LIBRARY_MIGRATIONS)
        code, printed = self.run_restore()
        self.assertEqual(code, restore.DONE, printed)

    def test_an_unset_backup_folder_is_refused(self):
        self.assert_refused("KIT_BACKUP_DIR is not set", environ={})

    def test_a_compose_name_without_the_short_name_is_refused(self):
        self.docker.config = safe_config(name="made-up-laptop")
        self.assert_refused("project name must start with 'kittest'")

    def test_a_compose_file_with_no_app_service_is_refused(self):
        self.docker.config = safe_config(services={"web": {}})
        self.assert_refused("no 'app' service")

    def test_a_bad_identity_file_stops_with_exit_2(self):
        (self.app.root / "app-identity.toml").write_text('short_name = "Made Up"\n', "utf-8")
        code, printed = self.run_restore()
        self.assertEqual(code, restore.FAILED)
        self.assertIn("app-identity.toml", printed)
        self.assertEqual(self.docker.calls, [])

    def test_anything_but_yes_changes_nothing(self):
        for answer in ("no", "", "YES", "y", "yes please"):
            with self.subTest(answer=answer):
                self.docker.calls.clear()
                code, printed = self.run_restore(answer=answer)
                self.assertEqual(code, restore.REFUSED)
                self.assertIn("nothing was changed", printed)
                self.assert_nothing_changed()

    def test_the_question_names_the_app_and_the_file(self):
        self.run_restore(answer="no")
        (question,) = self.questions
        self.assertIn("Restore Kit Test App from", question)
        self.assertIn(str(self.backup.resolve()), question)
        self.assertIn("Type yes to go on", question)


class RestoreRunTests(RestoreTestCase):
    def test_a_restore_puts_the_backup_in_place_and_keeps_a_safety_copy(self):
        code, printed = self.run_restore()
        self.assertEqual(code, restore.DONE, printed)
        self.assertEqual(notes_in(self.app.database), BACKUP_NOTES)
        safety = self.app.backups / SAFETY_NAME
        self.assertTrue(passes_integrity_check(safety))
        self.assertEqual(notes_in(safety), CURRENT_NOTES)
        self.assertIn(f"Safety copy of the database it replaced: {safety}", printed)
        self.assertIn("The app is working.", printed)

    def test_the_steps_run_in_order_in_a_one_off_container(self):
        self.run_restore()
        commands = self.docker.commands()
        one_off = "run --rm --no-deps -T --entrypoint python app -m appkit.ops.db_steps"
        self.assertEqual(commands[0], "config --format json")
        self.assertEqual(commands[1], "stop app")
        self.assertTrue(commands[2].startswith(f"{one_off} backup /data/kittest.sqlite3 "))
        self.assertTrue(commands[3].startswith("cp app:/data/.kittest-before-restore-"))
        self.assertTrue(commands[4].startswith("cp "))
        self.assertTrue(commands[4].endswith(":/data/.kittest-incoming-20261208T093000Z.sqlite3"))
        self.assertTrue(commands[5].startswith(f"{one_off} install "))
        self.assertTrue(commands[6].startswith(f"{one_off} remove "))
        self.assertTrue(commands[7].startswith(f"{one_off} remove "))
        self.assertEqual(commands[8:], ["start app", "exec -T app python manage.py health"])

    def test_no_temporary_file_is_left_in_the_volume(self):
        self.run_restore()
        self.assertEqual([path.name for path in self.app.volume.iterdir()], ["kittest.sqlite3"])

    def test_a_stale_write_ahead_log_is_not_replayed(self):
        # A write-ahead log holding a made-up row is left beside the stopped database.
        writer = sqlite3.connect(self.app.database)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO note VALUES ('Made-up stale row')")
        writer.commit()
        wal = Path(f"{self.app.database}-wal")
        stale = wal.read_bytes()
        writer.close()
        # Making the safety copy folds a log into the database, so the stale log is put
        # back just before the install step, as a log left over from a crash would be.
        real = self.docker.db_step

        def stale_log_then(step):
            if step[0] == "install":
                wal.write_bytes(stale)
            return real(step)

        self.docker.db_step = stale_log_then

        code, printed = self.run_restore()
        self.assertEqual(code, restore.DONE, printed)
        self.assertFalse(wal.exists())
        self.assertFalse(Path(f"{self.app.database}-shm").exists())
        self.assertEqual(notes_in(self.app.database), BACKUP_NOTES)

    def test_the_restored_database_takes_a_new_row(self):
        self.run_restore()
        connection = sqlite3.connect(self.app.database)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("INSERT INTO note VALUES ('Made-up row after restore')")
        connection.commit()
        connection.close()
        self.assertEqual(notes_in(self.app.database)[-1], "Made-up row after restore")
        self.assertTrue(passes_integrity_check(self.app.database))

    def test_the_backup_file_itself_is_left_as_it_was(self):
        before = self.backup.read_bytes()
        self.run_restore()
        self.assertEqual(self.backup.read_bytes(), before)

    def test_the_marker_phrase_is_in_no_output_question_or_command(self):
        marked = self.app.make_database(
            self.app.backups / "made-up-marked.sqlite3", notes=(MARKER,)
        )
        code, printed = self.run_restore(backup=marked)
        self.assertEqual(code, restore.DONE)
        self.assertNotIn(MARKER, printed)
        self.assertNotIn(MARKER, " ".join(self.questions))
        self.assertNotIn(MARKER, " ".join(self.docker.commands()))

    @skipIf(sys.platform == "win32", "Windows: the laptop's own account controls access")
    def test_the_safety_copy_is_readable_by_its_owner_only(self):
        self.run_restore()
        mode = os.stat(self.app.backups / SAFETY_NAME).st_mode & 0o777
        self.assertEqual(mode, 0o600)


class OlderBackupTests(RestoreTestCase):
    def setUp(self):
        super().setUp()
        older = [pair for pair in all_migrations() if pair != ("kitdemo", "0001_initial")]
        self.backup = self.app.make_database(
            self.app.backups / "made-up-older.sqlite3", notes=BACKUP_NOTES, migrations=older
        )

    def test_the_question_comes_after_a_warning_naming_the_missing_changes(self):
        code, printed = self.run_restore(answer="no")
        self.assertEqual(code, restore.REFUSED)
        self.assertIn("Warning: the backup is older than this code", printed)
        self.assertIn("kitdemo.0001_initial", printed)
        self.assertEqual(len(self.questions), 1)

    def test_an_app_that_then_will_not_start_gets_the_needs_updating_message(self):
        self.docker.health_code = 1
        self.docker.health_lines = [
            "not working: database not up to date",
            "database not up to date: kitdemo.0001_initial",
        ]
        code, printed = self.run_restore()
        self.assertEqual(code, restore.FAILED)
        self.assertIn("the restored database needs updating before the app will start", printed)
        self.assertIn("run --rm app python manage.py migrate", printed)
        self.assertIn(SAFETY_NAME, printed)


class AfterwardsTests(RestoreTestCase):
    def test_an_app_that_stays_unhealthy_gives_the_safety_copy_and_how_to_put_it_back(self):
        self.docker.health_code = 1
        code, printed = self.run_restore()
        self.assertEqual(code, restore.FAILED)
        safety = self.app.backups / SAFETY_NAME
        self.assertIn("health check is not passing", printed)
        self.assertIn(f"Safety copy of the database it replaced: {safety}", printed)
        self.assertIn(f"python appkit/ops/restore.py {safety} --compose", printed)
        self.assertEqual(self.docker.health_asked, restore.HEALTH_TRIES)
        self.assertEqual(self.waits, [restore.HEALTH_WAIT_SECONDS] * (restore.HEALTH_TRIES - 1))

    def test_health_is_asked_again_while_the_app_starts(self):
        self.docker.health_code = 1
        self.waits = WaitThenHealthy(self.docker)
        code, printed = self.run_restore()
        self.assertEqual(code, restore.DONE, printed)
        self.assertEqual(self.docker.health_asked, 2)

    def test_a_safety_copy_that_fails_its_check_stops_before_anything_is_replaced(self):
        self.docker.corrupt_copies = True
        code, printed = self.run_restore()
        self.assertEqual(code, restore.FAILED)
        self.assertIn("The safety copy did not pass the integrity check", printed)
        self.assertIn("The current database was not replaced", printed)
        self.assertEqual(notes_in(self.app.database), CURRENT_NOTES)
        self.assertFalse((self.app.backups / SAFETY_NAME).exists())
        self.assertIn("start app", self.docker.commands())
        self.assertFalse([c for c in self.docker.commands() if " install " in c])

    def test_a_failed_install_leaves_the_current_database_and_starts_the_app(self):
        self.docker.fail_step = ["run", "--rm", "--no-deps", "-T", "--entrypoint", "python",
                                 "app", "-m", "appkit.ops.db_steps", "install"]  # fmt: skip
        code, printed = self.run_restore()
        self.assertEqual(code, restore.FAILED)
        self.assertIn("The current database was not replaced", printed)
        self.assertIn("The app was started again.", printed)
        self.assertEqual(notes_in(self.app.database), CURRENT_NOTES)

    def test_an_app_that_will_not_stop_changes_nothing(self):
        self.docker.fail_step = ["stop", "app"]
        code, printed = self.run_restore()
        self.assertEqual(code, restore.FAILED)
        self.assertIn("Nothing was changed", printed)
        self.assertEqual(notes_in(self.app.database), CURRENT_NOTES)

    def test_an_app_that_will_not_start_afterwards_gives_the_safety_copy(self):
        self.docker.fail_step = ["start", "app"]
        code, printed = self.run_restore()
        self.assertEqual(code, restore.FAILED)
        self.assertIn("after the database was replaced", printed)
        self.assertIn(SAFETY_NAME, printed)


class WaitThenHealthy(list):
    """A stand-in for sleep: after the first wait, the app answers healthy."""

    def __init__(self, docker):
        super().__init__()
        self.docker = docker

    def append(self, seconds):
        super().append(seconds)
        self.docker.health_code = 0
