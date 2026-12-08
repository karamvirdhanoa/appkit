"""The backup script (W3; BR4.1, BR4.3, BR4.5, BR4.6; NFR2.6, NFR2.7; plan Step 11).

These tests need no Docker: `FakeDocker` (tests/ops/fake_compose.py) answers the
`docker compose` commands and runs the real database steps on a made-up volume
folder. The same checks against a real throwaway Compose project are in
`tests/ops/test_backup_restore_docker.py` (tagged `docker`).

New for the kit (no journal source). Made-up data only.
"""

import contextlib
import io
import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest import skipIf

from django.test import SimpleTestCase

from appkit.ops import backup
from appkit.ops.common import Compose
from tests.ops.fake_compose import DATABASE, MARKER, FakeDocker, MadeUpApp, notes_in, safe_config

WHEN = datetime(2026, 12, 8, 9, 30, tzinfo=UTC)
BACKUP_NAME = "kittest-20261208T093000Z.sqlite3"


class BackupTestCase(SimpleTestCase):
    def setUp(self):
        self.app = MadeUpApp()
        self.addCleanup(self.app.cleanup)
        self.app.make_database(notes=("Made-up first note",))
        self.docker = FakeDocker(self.app)

    def run_backup(self, environ=None, argv=()):
        printed = io.StringIO()
        compose = Compose(self.app.compose_file, run=self.docker)
        with contextlib.redirect_stdout(printed):
            code = backup.main(
                list(argv),
                environ=self.app.environ if environ is None else environ,
                compose=compose,
                app_root=self.app.root,
                now=WHEN,
            )
        return code, printed.getvalue()

    def assert_refused(self, words, **options):
        before = sorted(self.app.backups.rglob("*"))
        code, printed = self.run_backup(**options)
        self.assertEqual(code, backup.REFUSED, printed)
        self.assertIn("Backup refused", printed)
        self.assertIn(words, printed)
        # Nothing was run inside the app and nothing was copied.
        self.assertFalse([c for c in self.docker.commands() if c.startswith(("exec", "cp"))])
        self.assertEqual(sorted(self.app.backups.rglob("*")), before)
        return printed


class RefusalTests(BackupTestCase):
    def test_an_unset_folder_is_refused(self):
        for value in (None, "", "   "):
            with self.subTest(value=value):
                environ = {} if value is None else {"KIT_BACKUP_DIR": value}
                self.assert_refused("KIT_BACKUP_DIR is not set", environ=environ)

    def test_a_folder_that_does_not_exist_is_refused(self):
        missing = str(self.app.backups / "made-up-missing")
        self.assert_refused("not a folder that exists", environ={"KIT_BACKUP_DIR": missing})

    def test_a_folder_inside_a_git_repo_is_refused(self):
        (self.app.backups / ".git").mkdir()
        inside = self.app.backups / "made-up-inside"
        inside.mkdir()
        self.assert_refused("inside a git repo", environ={"KIT_BACKUP_DIR": str(inside)})

    def test_a_folder_inside_the_apps_own_folder_is_refused(self):
        inside = self.app.root / "made-up-backups"
        inside.mkdir()
        self.assert_refused("inside the app's own folder", environ={"KIT_BACKUP_DIR": str(inside)})

    def test_a_compose_name_without_the_short_name_is_refused(self):
        self.docker.config = safe_config(name="made-up-laptop")
        self.assert_refused("project name must start with 'kittest'")

    def test_a_compose_file_with_no_app_service_is_refused(self):
        self.docker.config = safe_config(services={"web": {}})
        self.assert_refused("no 'app' service")

    def test_a_missing_compose_file_is_refused(self):
        self.app.compose_file.unlink()
        self.assert_refused("The Compose file is missing")

    def test_a_compose_file_docker_cannot_read_is_refused(self):
        self.docker.fail_step = ["config"]
        self.assert_refused("Docker couldn't read the Compose file")

    def test_an_app_that_is_not_running_is_refused(self):
        self.docker.running = False
        self.assert_refused("The app isn't running")

    def test_a_bad_identity_file_stops_with_exit_2(self):
        (self.app.root / "app-identity.toml").write_text('short_name = "Made Up"\n', "utf-8")
        code, printed = self.run_backup()
        self.assertEqual(code, backup.FAILED)
        self.assertIn("app-identity.toml", printed)
        self.assertEqual(self.docker.calls, [])


class BackupRunTests(BackupTestCase):
    def test_the_backup_holds_a_row_still_in_the_write_ahead_log(self):
        writer = sqlite3.connect(self.app.database)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO note VALUES (?)", (MARKER,))
        writer.commit()
        self.assertGreater(Path(f"{self.app.database}-wal").stat().st_size, 0)

        code, printed = self.run_backup()
        self.assertEqual(code, backup.DONE, printed)
        saved = self.app.backups / BACKUP_NAME
        self.assertEqual(printed.strip(), f"Backup saved: {saved}")
        self.assertEqual(notes_in(saved), ["Made-up first note", MARKER])

    def test_the_marker_phrase_is_in_no_output_or_command(self):
        writer = sqlite3.connect(self.app.database)
        writer.execute("INSERT INTO note VALUES (?)", (MARKER,))
        writer.commit()
        writer.close()
        code, printed = self.run_backup()
        self.assertEqual(code, backup.DONE)
        self.assertNotIn(MARKER, printed)
        self.assertNotIn(MARKER, " ".join(self.docker.commands()))

    def test_the_copy_is_made_in_the_running_app_and_the_temporary_file_removed(self):
        self.run_backup()
        temporary = "/data/.kittest-backup-20261208T093000Z.sqlite3"
        self.assertEqual(
            self.docker.commands(),
            [
                "config --format json",
                "ps --status running --services",
                f"exec -T app python -m appkit.ops.db_steps backup {DATABASE} {temporary}",
                f"cp app:{temporary} {self.app.backups / BACKUP_NAME}",
                f"exec -T app python -m appkit.ops.db_steps remove {temporary}",
            ],
        )
        self.assertEqual(
            sorted(path.name for path in self.app.volume.iterdir()), ["kittest.sqlite3"]
        )

    def test_the_database_place_is_read_from_the_compose_file(self):
        self.app.make_database(self.app.volume / "made-up-other.sqlite3")
        environment = {"KIT_RUN_MODE": "laptop", "KIT_DB_PATH": "/data/made-up-other.sqlite3"}
        self.docker.config = safe_config(services={"app": {"environment": environment}})
        self.run_backup()
        self.assertIn("backup /data/made-up-other.sqlite3", " ".join(self.docker.commands()[2:3]))

    def test_a_laptop_variable_never_sets_the_database_place(self):
        environ = self.app.environ | {"KIT_DB_PATH": "/data/made-up-laptop-value.sqlite3"}
        self.assertEqual(self.run_backup(environ=environ)[0], backup.DONE)
        self.assertIn(f"backup {DATABASE}", self.docker.commands()[2])

    def test_another_compose_file_can_be_named(self):
        other = self.app.root / "compose.made-up.yaml"
        other.write_text("# made-up\n", encoding="utf-8")
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = backup.main(
                ["--compose", str(other)],
                environ=self.app.environ,
                compose=Compose(other, run=self.docker),
                app_root=self.app.root,
                now=WHEN,
            )
        self.assertEqual(code, backup.DONE)
        self.assertEqual(self.docker.calls[0][:4], ["docker", "compose", "-f", str(other)])

    def test_a_copy_that_fails_the_integrity_check_is_removed(self):
        self.docker.corrupt_copies = True
        code, printed = self.run_backup()
        self.assertEqual(code, backup.FAILED)
        self.assertIn("did not pass the integrity check, so it was removed", printed)
        self.assertEqual(list(self.app.backups.iterdir()), [])

    def test_a_failed_docker_step_leaves_no_backup_and_still_cleans_up(self):
        self.docker.fail_step = ["cp"]
        code, printed = self.run_backup()
        self.assertEqual(code, backup.FAILED)
        self.assertIn("Docker could not copy the file out", printed)
        self.assertEqual(list(self.app.backups.iterdir()), [])
        self.assertTrue(self.docker.commands()[-1].startswith("exec -T app python -m"))
        self.assertIn(" remove ", self.docker.commands()[-1])

    def test_a_cleanup_that_fails_is_said_but_the_backup_is_kept(self):
        self.docker.fail_step = [
            "exec",
            "-T",
            "app",
            "python",
            "-m",
            "appkit.ops.db_steps",
            "remove",
        ]
        code, printed = self.run_backup()
        self.assertEqual(code, backup.DONE)
        self.assertIn("temporary copy inside the app's data volume was not removed", printed)

    @skipIf(sys.platform == "win32", "Windows: the laptop's own account controls access")
    def test_the_backup_is_readable_by_its_owner_only(self):
        self.run_backup()
        mode = os.stat(self.app.backups / BACKUP_NAME).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_docker_not_installed_is_a_refusal_naming_the_step(self):
        def no_docker(args, **options):
            raise FileNotFoundError("made-up")

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = backup.main(
                [],
                environ=self.app.environ,
                compose=Compose(self.app.compose_file, run=no_docker),
                app_root=self.app.root,
            )
        self.assertEqual(code, backup.REFUSED)
        self.assertIn("Docker couldn't read the Compose file", printed.getvalue())
