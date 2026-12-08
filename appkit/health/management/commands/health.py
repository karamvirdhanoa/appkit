"""Says working or not working (BR4.1, C10, NFR14.4).

A database problem gets no detail. A key file problem is named: `keys missing`,
`keys unreadable`, `keys empty` or `keys out of date`. From 7 days old the keys
still work, with a warning line.
"""

import sys

from django.conf import settings
from django.core.management.base import BaseCommand

from appkit.health.services import database_is_working, key_file_status


class Command(BaseCommand):
    help = "Check the app can read its database and Cloudflare's keys."
    requires_system_checks = []

    def handle(self, *args, **options):
        if not database_is_working():
            self.not_working("not working")

        # Development mode has no Cloudflare in front of it, so no key file.
        if settings.IS_DEVELOPMENT:
            self.stdout.write("working")
            return

        keys = key_file_status(settings.CF_KEYS_FILE)
        if keys.problem:
            self.not_working(f"not working: {keys.problem}")
        self.stdout.write("working")
        if keys.warning:
            self.stdout.write(f"warning: {keys.warning}")

    def not_working(self, message):
        self.stdout.write(message)
        sys.exit(1)
