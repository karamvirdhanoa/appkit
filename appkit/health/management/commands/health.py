"""Says working or not working, then the four lines of the health report (BR5.1, C6,
C10, NFR14.4).

The first line is the verdict, as before: `working`, or `not working` with each named
problem. A database problem gets no detail. A key file problem is named: `keys
missing`, `keys unreadable`, `keys empty` or `keys out of date`; from 7 days old the
keys still work, with a warning line at the end. A missing or unreadable kit copy
record, and a database that is not up to date, are problems too.

The four report lines:
    database: readable | not readable
    keys: <n> days old | keys missing ... | not checked in development
    kit: <version> | copy record missing | copy record unreadable
    database up to date | database not up to date: <pending migration names>

Only names, counts and versions are printed; nothing from anyone's records. The
command never applies a migration (BR5.3).
"""

import sys

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import DatabaseError

from appkit.core.copy_record import CopyRecordError, kit_version
from appkit.health.services import database_is_working, key_file_status, pending_migrations


class Command(BaseCommand):
    help = "Check the database, Cloudflare's keys, the kit copy and pending database changes."
    requires_system_checks = []

    def handle(self, *args, **options):
        problems = []
        report = []
        warning = ""

        readable = database_is_working()
        report.append("database: readable" if readable else "database: not readable")

        # Development mode needs no key file check here (as before U3b).
        if settings.IS_DEVELOPMENT:
            report.append("keys: not checked in development")
        else:
            keys = key_file_status(settings.CF_KEYS_FILE)
            if keys.problem:
                problems.append(keys.problem)
                report.append(keys.problem)
            else:
                report.append(f"keys: {keys.age_days} days old")
                warning = keys.warning

        try:
            report.append(f"kit: {kit_version()}")
        except CopyRecordError as error:
            problems.append(f"copy record {error.reason}")
            report.append(f"kit: copy record {error.reason}")

        report.append(self.database_changes(readable, problems))

        if not readable or problems:
            verdict = "not working"
            if problems:
                verdict += ": " + "; ".join(problems)
        else:
            verdict = "working"
        self.stdout.write(verdict)
        for line in report:
            self.stdout.write(line)
        if warning:
            self.stdout.write(f"warning: {warning}")
        if verdict != "working":
            sys.exit(1)

    @staticmethod
    def database_changes(readable, problems):
        if not readable:
            return "database changes: not checked"
        try:
            pending = pending_migrations()
        except DatabaseError:
            return "database changes: not checked"
        if pending:
            problems.append("database not up to date")
            return "database not up to date: " + ", ".join(pending)
        return "database up to date"
