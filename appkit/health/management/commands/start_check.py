"""Runs before the app starts, so it never runs half-working (BR4.6, BR5.2, NFR1.13).

It refuses, naming the reason (exit 1), when:
- the identity file is wrong, or a page name in the settings is unknown;
- the test switch `APPKIT_TESTING` is on: only the kit's and an app's test settings
  turn it on, and they never start a real app;
- the test helpers' folder `appkit/testing/` is in the running app;
- the kit copy record `appkit.lock.json` is missing or unreadable;
- the loaded Cloudflare key file carries the test helpers' mark;
- the database can't be opened, or is not up to date.

Migrations are never run here (BR5.3): they're their own step, so a backup can come
first. Only reasons and migration names are printed or logged.
"""

import logging

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from appkit.access.cloudflare import carries_test_mark
from appkit.access.pages import check_page_names
from appkit.core.copy_record import FILE_NAME as COPY_RECORD
from appkit.core.copy_record import CopyRecordError, kit_version
from appkit.core.identity import IdentityError, load_identity, logger_name
from appkit.health.services import pending_migrations, test_helpers_present

logger = logging.getLogger(logger_name("health"))


class Command(BaseCommand):
    help = "Stop if the app isn't safe to start: test parts present, or the database out of date."
    requires_system_checks = []

    def handle(self, *args, **options):
        # The identity file is read again here, so this command's own output names
        # the bad field (U2's BR6.3). The settings already stop on a bad file.
        try:
            load_identity()
        except IdentityError as error:
            logger.error("identity_invalid")
            raise CommandError(
                f"The identity file is wrong, so the app won't start: {error}"
            ) from error

        # A wrong page name in the settings stops the start, naming each bad entry on
        # its own line (BR3.6). Page names only; nothing about a person is logged.
        problems = check_page_names()
        if problems:
            logger.error(f"page_names_unknown count={len(problems)}")
            raise CommandError(
                "Unknown page names in the settings, so the app won't start:\n"
                + "\n".join(problems)
            )

        self.refuse_test_parts()
        self.refuse_without_copy_record()

        try:
            pending = pending_migrations()
        except DatabaseError as error:
            logger.error("database_error", extra={"error_kind": type(error).__name__})
            raise CommandError("The database can't be opened, so the app won't start.") from error

        if pending:
            logger.error(f"database_out_of_date count={len(pending)}")
            raise CommandError(
                "The database is out of date, so the app won't start (not yet applied: "
                + ", ".join(pending)
                + "). Back it up, then run: python manage.py migrate"
            )

        logger.info("app_started")

    @staticmethod
    def refuse_test_parts():
        if getattr(settings, "APPKIT_TESTING", False) is not False:
            logger.error("test_switch_on")
            raise CommandError(
                "APPKIT_TESTING is on, which only the test settings may do, so the app won't start."
            )
        if test_helpers_present():
            logger.error("test_helpers_present")
            raise CommandError(
                "The test helpers' folder appkit/testing/ is in the running app, "
                "so the app won't start. Leave it out of the image."
            )
        if carries_test_mark(settings.CF_KEYS_FILE):
            logger.error("test_key_file_loaded")
            raise CommandError(
                "The Cloudflare key file is one the test helpers wrote, so the app won't start."
            )

    @staticmethod
    def refuse_without_copy_record():
        try:
            kit_version()
        except CopyRecordError as error:
            logger.error(f"copy_record_{error.reason}")
            raise CommandError(
                f"The kit copy record {COPY_RECORD} is {error.reason}, so the app won't start."
            ) from error
