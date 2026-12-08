"""The health command's key check (NFR14.4, C10, BR5.5, review finding R-05).

Lifted from the journal's `tests/u2_secure_access/test_health_keys.py` at `6ef01aa`,
with import-only changes.
"""

import io
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.db import OperationalError
from django.test import TestCase, override_settings
from django.utils import timezone

from appkit.testing.cloudflare import write_key_file


class HealthKeyTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cf-keys.json"

    def run_health(self):
        output = io.StringIO()
        code = 0
        with override_settings(CF_KEYS_FILE=str(self.path)):
            try:
                call_command("health", stdout=output)
            except SystemExit as stopped:
                code = stopped.code
        return output.getvalue().strip().splitlines(), code

    def keys_aged(self, days):
        write_key_file(self.path, fetched_at=timezone.now() - timedelta(days=days))

    def test_fresh_keys_say_working(self):
        self.keys_aged(1)
        self.assertEqual(self.run_health(), (["working"], 0))

    def test_keys_8_days_old_still_work_with_a_warning(self):
        self.keys_aged(8)
        lines, code = self.run_health()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "working")
        self.assertIn("warning: keys are 8 days old", lines[1])

    def test_keys_7_days_old_get_the_warning(self):
        self.keys_aged(7)
        self.assertIn("warning", self.run_health()[0][-1])

    def test_keys_14_days_old_say_not_working(self):
        self.keys_aged(14)
        self.assertEqual(self.run_health(), (["not working: keys out of date"], 1))

    def test_missing_keys_say_not_working(self):
        self.assertEqual(self.run_health(), (["not working: keys missing"], 1))

    def test_unreadable_keys_say_not_working(self):
        self.path.write_text("{made-up", encoding="utf-8")
        self.assertEqual(self.run_health(), (["not working: keys unreadable"], 1))

    def test_a_database_problem_still_gives_no_detail(self):
        self.keys_aged(1)
        with patch(
            "appkit.health.services.connection.cursor", side_effect=OperationalError("made-up")
        ):
            self.assertEqual(self.run_health(), (["not working"], 1))

    @override_settings(IS_DEVELOPMENT=True)
    def test_development_mode_has_no_key_check(self):
        self.assertEqual(self.run_health(), (["working"], 0))
