"""The health and start-check commands (NFR14.4, C10).

Lifted from the journal's `tests/u1_first_slice/test_commands.py` at `6ef01aa`: its
`HealthCommandTests` and `StartCheckTests`, with import-only changes. The logger name
comes from the identity file (`kittest.health` here, `moodjournal.health` in the
journal). The "database out of date" check named the journal's newest migration; it
names the kit's newest `access` migration instead. The file's password-command checks
are lifted as `tests/access/test_set_password_command.py`. Its seed-command checks stay
in the journal: the seed command fills in the journal's own made-up entries, and the
kit has no seed command.

Changed in U3b (Step 10): each test runs on a clean made-up app (`ready_to_start`),
since the start check now refuses the kit's own test set-up, and the health command
now prints a database-failure verdict followed by its four report lines, so only the
verdict line is compared.
"""

import io
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase

from appkit.core.identity import logger_name
from tests.health.helpers import ReadyToStartMixin

HEALTH_LOGGER = logger_name("health")


class HealthCommandTests(ReadyToStartMixin, TestCase):
    def run_health(self):
        output = io.StringIO()
        try:
            call_command("health", stdout=output)
        except SystemExit as stopped:
            return output.getvalue().strip(), stopped.code
        return output.getvalue().strip(), 0

    def test_says_working_and_exits_cleanly(self):
        self.assertEqual(self.run_health()[1], 0)
        self.assertEqual(self.run_health()[0].splitlines()[0], "working")

    def test_says_not_working_with_no_detail(self):
        failure = OperationalError("made-up detail that must stay hidden")
        with patch("appkit.health.services.connection.cursor", side_effect=failure):
            output, code = self.run_health()
        self.assertEqual((output.splitlines()[0], code), ("not working", 1))
        self.assertNotIn("made-up detail", output)


class StartCheckTests(ReadyToStartMixin, TestCase):
    def test_passes_and_logs_that_the_app_started(self):
        with self.assertLogs(HEALTH_LOGGER, "INFO") as logs:
            call_command("start_check")
        self.assertIn("app_started", logs.output[0])

    def test_stops_with_a_log_line_if_the_database_cannot_be_opened(self):
        failure = OperationalError("made-up detail that must stay hidden")
        with patch("appkit.health.services.MigrationExecutor", side_effect=failure):
            with self.assertLogs(HEALTH_LOGGER, "ERROR") as logs:
                with self.assertRaisesMessage(CommandError, "can't be opened"):
                    call_command("start_check")
        self.assertIn("database_error", logs.output[0])
        self.assertNotIn("made-up detail", logs.output[0])

    def test_names_the_migrate_command_if_the_database_is_out_of_date(self):
        # The newest access migration not run yet, as after an update without migrating.
        MigrationRecorder(connection).record_unapplied("access", "0003_people_and_invites")
        with self.assertLogs(HEALTH_LOGGER, "ERROR"):
            with self.assertRaisesMessage(CommandError, "python manage.py migrate"):
                call_command("start_check")
