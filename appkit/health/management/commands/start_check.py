"""Runs before the app starts, so it never runs half-working (BR4.6).

Migrations are never run here: they're their own step, so a backup can come first.
"""

import logging

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from appkit.access.pages import check_page_names
from appkit.core.identity import IdentityError, load_identity, logger_name
from appkit.health.services import database_is_up_to_date

logger = logging.getLogger(logger_name("health"))


class Command(BaseCommand):
    help = "Stop if the database can't be opened or is out of date."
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

        try:
            is_up_to_date = database_is_up_to_date()
        except DatabaseError as error:
            logger.error("database_error", extra={"error_kind": type(error).__name__})
            raise CommandError("The database can't be opened, so the app won't start.") from error

        if not is_up_to_date:
            logger.error("database_out_of_date")
            raise CommandError(
                "The database is out of date. Back it up, then run: python manage.py migrate"
            )

        logger.info("app_started")
