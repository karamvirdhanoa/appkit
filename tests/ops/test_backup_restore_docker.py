"""Backup and restore against real Docker (NFR2.6, NFR5.5; review R-08; plan Steps 11
and 12).

Opt-in only: tagged `docker`, and skipped unless `KIT_DOCKER_TESTS=1` is set, because
it builds a tiny image (pulling `python:3.14-slim` the first time) and, after each
test, removes its own throwaway Compose project with `docker compose down --volumes`.
That removes only the project this test made: its name is `kittest-opstest-<random>`
and its one volume holds made-up data only. Nothing else on the laptop is touched.

Run it with:

    KIT_DOCKER_TESTS=1 python manage.py test tests.ops.test_backup_restore_docker \
        --settings=kitproject.test_settings --tag docker

What it proves that the Docker-free tests cannot:
- the backup holds a row still in the write-ahead log of a running app;
- the restored file belongs to the app's non-root user, who can write to it;
- a stale write-ahead log left beside the database is not replayed;
- `docker compose cp` works on the stopped app, and the copy-in can be read by the
  app's user.

The image is tests/ops/docker/Dockerfile; its manage.py is a made-up stand-in.
"""

import contextlib
import io
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from unittest import skipIf, skipUnless

from django.test import SimpleTestCase, tag

from appkit.ops import backup, restore
from appkit.ops.common import Compose, passes_integrity_check
from tests.ops.fake_compose import MARKER, MadeUpApp, all_migrations, notes_in

KIT_ROOT = Path(__file__).resolve().parents[2]
APP_USER_ID = "10001"
SWITCH = "KIT_DOCKER_TESTS"


def compose_text(name):
    """The throwaway project's Compose file. JSON is also YAML, so no YAML library."""
    return json.dumps(
        {
            "name": name,
            "services": {
                "app": {
                    "build": {
                        "context": str(KIT_ROOT),
                        "dockerfile": "tests/ops/docker/Dockerfile",
                    },
                    "environment": {
                        "KIT_DB_PATH": "/data/kittest.sqlite3",
                        "TINY_EXPECTED": json.dumps(all_migrations()),
                    },
                    "volumes": ["data:/data"],
                }
            },
            "volumes": {"data": {}},
        },
        indent=2,
    )


@tag("docker")
@skipUnless(os.environ.get(SWITCH) == "1", f"set {SWITCH}=1 to run the real Docker tests")
class RealDockerTests(SimpleTestCase):
    def setUp(self):
        self.app = MadeUpApp()
        self.addCleanup(self.app.cleanup)
        self.project = f"kittest-opstest-{secrets.token_hex(4)}"
        self.app.compose_file.write_text(compose_text(self.project), encoding="utf-8")
        self.addCleanup(self.remove_project)
        self.docker("up", "--build", "--detach", "app")
        self.seed(notes=["Made-up current note"], migrations=all_migrations())

    def docker(self, *args, check=True):
        result = subprocess.run(  # noqa: S603 - an argument list, never a shell
            ["docker", "compose", "-f", str(self.app.compose_file), *args],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        if check:
            self.assertEqual(result.returncode, 0, f"docker compose {args[0]} failed")
        return result

    def remove_project(self):
        # Only this test's own throwaway project and its volume of made-up data.
        self.docker("down", "--volumes", "--rmi", "local", check=False)

    def one_off(self, *args):
        return self.docker(
            "run", "--rm", "--no-deps", "-T", "--entrypoint", "python", "app", "manage.py", *args
        )

    def in_app(self, *args):
        return self.docker("exec", "-T", "app", "python", "manage.py", *args)

    def seed(self, notes, migrations):
        self.docker("stop", "app")
        self.one_off("seed", json.dumps({"notes": notes, "migrations": migrations}))
        self.docker("start", "app")

    def run_backup(self, run=subprocess.run):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = backup.main(
                [],
                environ=self.app.environ,
                compose=Compose(self.app.compose_file, run=run),
                app_root=self.app.root,
            )
        return code, printed.getvalue()

    def run_restore(self, backup_file, answer="yes", run=subprocess.run):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = restore.main(
                [str(backup_file)],
                environ=self.app.environ,
                compose=Compose(self.app.compose_file, run=run),
                app_root=self.app.root,
                ask=lambda question: answer,
                sleep=lambda seconds: None,
            )
        return code, printed.getvalue()

    def made_up_backup(self, notes, migrations=None):
        path = self.app.backups / f"made-up-{secrets.token_hex(3)}.sqlite3"
        return self.app.make_database(path, notes=notes, migrations=migrations)

    def app_is_running(self):
        listed = self.docker("ps", "--status", "running", "--services").stdout
        return "app" in listed.split()

    # Backup --------------------------------------------------------------------

    def test_the_backup_holds_a_row_still_in_the_write_ahead_log(self):
        self.in_app("write", MARKER)
        code, printed = self.run_backup()
        self.assertEqual(code, backup.DONE, printed)
        (saved,) = self.app.backups.glob("kittest-*.sqlite3")
        self.assertTrue(passes_integrity_check(saved))
        self.assertEqual(notes_in(saved), ["Made-up current note", MARKER])
        self.assertNotIn(MARKER, printed)

    @skipIf(sys.platform == "win32", "Windows: the laptop's own account controls access")
    def test_the_backup_is_readable_by_its_owner_only(self):
        self.run_backup()
        (saved,) = self.app.backups.glob("kittest-*.sqlite3")
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)

    def test_a_copy_that_fails_the_integrity_check_is_removed(self):
        def spoil_copies(args, **options):
            result = subprocess.run(args, **options)  # noqa: S603 - the scripts' own list
            if "cp" in args and args[args.index("cp") + 1].startswith("app:"):
                Path(args[-1]).write_bytes(b"made-up bytes, not a database")
            return result

        code, printed = self.run_backup(run=spoil_copies)
        self.assertEqual(code, backup.FAILED)
        self.assertEqual(list(self.app.backups.iterdir()), [])

    # Restore -------------------------------------------------------------------

    def test_a_refusal_or_a_no_leaves_the_app_running_and_unchanged(self):
        newer = self.made_up_backup(
            ["Made-up newer note"], [*all_migrations(), ("access", "0099_made_up_later")]
        )
        self.assertEqual(self.run_restore(newer)[0], restore.REFUSED)
        self.assertTrue(self.app_is_running())
        older = self.made_up_backup(["Made-up older note"])
        self.assertEqual(self.run_restore(older, answer="no")[0], restore.REFUSED)
        self.assertTrue(self.app_is_running())
        self.assertEqual(self.run_backup()[0], backup.DONE)
        (saved,) = self.app.backups.glob("kittest-2*.sqlite3")
        self.assertEqual(notes_in(saved), ["Made-up current note"])

    def test_a_restore_ignores_a_stale_log_and_leaves_a_file_the_app_can_write(self):
        def stale_log_before_install(args, **options):
            if "install" in args:
                self.one_off("plant-stale-log")
            return subprocess.run(args, **options)  # noqa: S603 - the scripts' own list

        older = self.made_up_backup(["Made-up older note"])
        code, printed = self.run_restore(older, run=stale_log_before_install)
        self.assertEqual(code, restore.DONE, printed)

        (safety,) = self.app.backups.glob("kittest-before-restore-*.sqlite3")
        self.assertTrue(passes_integrity_check(safety))
        self.assertEqual(notes_in(safety), ["Made-up current note"])

        self.assertEqual(self.in_app("owner").stdout.strip(), APP_USER_ID)
        self.in_app("write", "Made-up row after restore")
        self.assertEqual(self.in_app("health").returncode, 0)
        self.run_backup()
        (saved,) = self.app.backups.glob("kittest-2*.sqlite3")
        self.assertEqual(notes_in(saved), ["Made-up older note", "Made-up row after restore"])

    def test_a_backup_older_than_the_code_gets_the_needs_updating_message(self):
        older_changes = [pair for pair in all_migrations() if pair != ("kitdemo", "0001_initial")]
        older = self.made_up_backup(["Made-up older note"], older_changes)
        code, printed = self.run_restore(older)
        self.assertEqual(code, restore.FAILED)
        self.assertIn("needs updating before the app will start", printed)
