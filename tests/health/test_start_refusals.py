"""The start check's U3b refusals and the health report's four lines (BR5.1 to BR5.3,
NFR1.13; functional-spec W5; plan Step 10).

Each refusal stops the start with exit 1 and names its reason, and the web server
never starts. A clean made-up app (an unmarked made-up key file and a made-up copy
record, `tests/health/helpers.py`) passes. New for the kit (no journal source).
Made-up values only.
"""

import io
import json
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import SimpleTestCase, TestCase, override_settings

from appkit.access import cloudflare as real_cloudflare
from appkit.access import pages
from appkit.core import copy_record
from appkit.core.copy_record import CopyRecordError, kit_version
from appkit.core.identity import logger_name
from appkit.testing import cloudflare as test_cloudflare
from appkit.testing.cloudflare import key_file_text
from tests.health.helpers import MADE_UP_VERSION, ReadyToStartMixin

KIT_ROOT = Path(__file__).resolve().parents[2]
HEALTH_LOGGER = logger_name("health")
NEWEST_ACCESS = "0003_people_and_invites"


class StartRefusalTests(ReadyToStartMixin, TestCase):
    def assert_refused(self, reason_words, event):
        with self.assertLogs(HEALTH_LOGGER, "ERROR") as logs:
            with self.assertRaises(CommandError) as refused:
                call_command("start_check", stdout=io.StringIO())
        self.assertIn(reason_words, str(refused.exception))
        self.assertIn("won't start", str(refused.exception))
        self.assertIn(event, logs.output[0])
        return str(refused.exception)

    def test_a_clean_app_starts(self):
        with self.assertLogs(HEALTH_LOGGER, "INFO") as logs:
            call_command("start_check", stdout=io.StringIO())
        self.assertIn("app_started", logs.output[0])

    def test_the_database_not_up_to_date_is_refused_naming_the_changes(self):
        MigrationRecorder(connection).record_unapplied("access", NEWEST_ACCESS)
        message = self.assert_refused("out of date", "database_out_of_date count=1")
        self.assertIn(f"access.{NEWEST_ACCESS}", message)
        self.assertIn("python manage.py migrate", message)
        # Never applied by the start check (BR5.3).
        applied = MigrationRecorder(connection).applied_migrations()
        self.assertNotIn(("access", NEWEST_ACCESS), applied)

    def test_a_missing_copy_record_is_refused(self):
        self.app.record.unlink()
        self.assert_refused("appkit.lock.json is missing", "copy_record_missing")

    def test_an_unreadable_copy_record_is_refused(self):
        for content in ("{made-up", {"version": "0.1"}, {"version": MADE_UP_VERSION}):
            with self.subTest(content=content):
                self.app.write_record(content)
                self.assert_refused("appkit.lock.json is unreadable", "copy_record_unreadable")

    def test_a_test_marked_key_file_is_refused(self):
        self.app.keys.write_text(key_file_text(), encoding="utf-8")
        self.assert_refused("one the test helpers wrote", "test_key_file_loaded")

    def test_a_test_marked_key_file_is_refused_in_development_too(self):
        self.app.keys.write_text(key_file_text(), encoding="utf-8")
        pages.forget_page_lists()
        self.addCleanup(pages.forget_page_lists)
        with override_settings(IS_DEVELOPMENT=True, ROOT_URLCONF="tests.web.dev_urls"):
            self.assert_refused("one the test helpers wrote", "test_key_file_loaded")

    def test_the_test_switch_on_is_refused(self):
        for value in (True, "yes", 1):
            with self.subTest(value=value), override_settings(APPKIT_TESTING=value):
                self.assert_refused("APPKIT_TESTING is on", "test_switch_on")

    def test_the_test_helpers_folder_in_the_app_is_refused(self):
        self.app.testing.mkdir(parents=True)
        self.assert_refused("appkit/testing/ is in the running app", "test_helpers_present")

    def test_the_kits_own_test_project_is_refused_as_it_is(self):
        """Without the clean set-up the kit's own test project is not an app: its test
        switch is on, so it can never be started for real."""
        with override_settings(APPKIT_TESTING=True):
            self.assert_refused("APPKIT_TESTING is on", "test_switch_on")


class HealthReportTests(ReadyToStartMixin, TestCase):
    def run_health(self):
        output = io.StringIO()
        code = 0
        try:
            call_command("health", stdout=output)
        except SystemExit as stopped:
            code = stopped.code
        return output.getvalue().strip().splitlines(), code

    def test_the_four_lines_of_a_healthy_app(self):
        lines, code = self.run_health()
        self.assertEqual(code, 0)
        self.assertEqual(
            lines,
            [
                "working",
                "database: readable",
                "keys: 0 days old",
                f"kit: {MADE_UP_VERSION}",
                "database up to date",
            ],
        )

    def test_a_missing_copy_record_is_unhealthy(self):
        self.app.record.unlink()
        lines, code = self.run_health()
        self.assertEqual((lines[0], code), ("not working: copy record missing", 1))
        self.assertIn("kit: copy record missing", lines)

    def test_pending_changes_are_named_and_never_applied(self):
        MigrationRecorder(connection).record_unapplied("access", NEWEST_ACCESS)
        lines, code = self.run_health()
        self.assertEqual((lines[0], code), ("not working: database not up to date", 1))
        self.assertIn(f"database not up to date: access.{NEWEST_ACCESS}", lines)
        applied = MigrationRecorder(connection).applied_migrations()
        self.assertNotIn(("access", NEWEST_ACCESS), applied)

    def test_every_problem_is_named_in_the_verdict(self):
        self.app.record.unlink()
        self.app.keys.unlink()
        MigrationRecorder(connection).record_unapplied("access", NEWEST_ACCESS)
        lines, code = self.run_health()
        self.assertEqual(code, 1)
        self.assertEqual(
            lines[0],
            "not working: keys missing; copy record missing; database not up to date",
        )
        self.assertEqual(len(lines), 5)


class CopyRecordTests(SimpleTestCase):
    def test_the_record_sits_beside_the_identity_file(self):
        self.assertEqual(copy_record.record_path(), KIT_ROOT / "appkit.lock.json")

    def test_the_kit_repo_itself_has_no_copy_record(self):
        # The kit is not an app: only an app's update script writes the record (U3c).
        with self.assertRaises(CopyRecordError) as missing:
            kit_version()
        self.assertEqual(missing.exception.reason, "missing")

    def test_the_error_never_holds_the_files_text(self):
        path = KIT_ROOT / "made-up-not-there.json"
        with patch.object(Path, "read_text", return_value='{"version": "made-up-secret"}'):
            with self.assertRaises(CopyRecordError) as unreadable:
                kit_version(path)
        self.assertNotIn("made-up-secret", str(unreadable.exception))

    def test_a_folder_in_place_of_the_record_is_unreadable(self):
        with self.assertRaises(CopyRecordError) as unreadable:
            kit_version(KIT_ROOT / "appkit")
        self.assertEqual(unreadable.exception.reason, "unreadable")

    def test_a_valid_record_gives_its_version(self):
        content = json.dumps({"version": "v1.2.3", "copied_at": "2026-12-01T00:00:00Z"})
        with patch.object(Path, "read_text", return_value=content):
            self.assertEqual(kit_version(KIT_ROOT / "made-up.json"), "v1.2.3")


class TestMarkTests(SimpleTestCase):
    def test_the_running_app_and_the_helpers_spell_the_mark_the_same(self):
        self.assertEqual(real_cloudflare.TEST_MARK_FIELD, test_cloudflare.TEST_MARK_FIELD)

    def test_a_missing_or_broken_file_carries_no_mark(self):
        self.assertFalse(real_cloudflare.carries_test_mark(KIT_ROOT / "made-up-missing.json"))
        with patch("builtins.open", side_effect=UnicodeDecodeError("utf-8", b"", 0, 1, "made")):
            self.assertFalse(real_cloudflare.carries_test_mark("made-up.json"))
