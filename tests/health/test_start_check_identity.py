"""`start_check` refuses a missing or wrong identity file, naming the field, and is
otherwise unchanged (BR6.3, NFR1.11). Broken files are made-up ones in a temporary
folder; the repo's own file is never touched.

Lifted from the journal's `tests/sp2_untangle_identity/test_start_check_identity.py`
at `6ef01aa`, with import-only changes (the identity reader is `appkit.core.identity`).
Changed in U3b (Step 10): each test runs on a clean made-up app (`ReadyToStartMixin`),
since the start check now also refuses the kit's own test set-up.
"""

import io
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from tests.access.helpers import captured_log_lines
from tests.health.helpers import ReadyToStartMixin
from tests.helpers import LEAVE_OUT, IdentityFolder, identity_values

ROOT_SETTING = "appkit.core.identity.REPO_ROOT"


class StartCheckIdentityTests(ReadyToStartMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.folder = IdentityFolder()
        self.addCleanup(self.folder.cleanup)

    def start_check_with(self, values=None, write=True):
        if write:
            self.folder.write(values)
        with (
            patch(ROOT_SETTING, self.folder.path),
            self.assertRaises(CommandError) as caught,
        ):
            call_command("start_check", stdout=io.StringIO())
        return str(caught.exception)

    def test_a_missing_identity_file_stops_the_start(self):
        message = self.start_check_with(write=False)
        self.assertIn("app-identity.toml: the file is missing", message)

    def test_a_broken_field_stops_the_start_naming_only_the_field(self):
        message = self.start_check_with(identity_values(env_prefix="made_up_"))
        self.assertIn("app-identity.toml: env_prefix", message)
        self.assertNotIn("made_up_", message)

    def test_a_missing_field_stops_the_start(self):
        message = self.start_check_with(identity_values(database_file=LEAVE_OUT))
        self.assertIn("database_file is missing", message)

    def test_the_refusal_logs_an_event_name_only(self):
        with captured_log_lines() as stream:
            self.start_check_with(identity_values(script_header="Made-Up"))
        lines = stream.getvalue().splitlines()
        self.assertIn("ERROR event=identity_invalid", lines)
        self.assertNotIn("Made-Up", stream.getvalue())

    def test_a_good_identity_file_starts_as_before(self):
        self.folder.write(identity_values())
        with patch(ROOT_SETTING, self.folder.path):
            call_command("start_check", stdout=io.StringIO())
