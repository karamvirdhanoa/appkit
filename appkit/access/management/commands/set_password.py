"""The only way to set the password. Run it where the app runs (BR1.6)."""

from getpass import getpass

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from appkit.access.services import set_owner_password


class Command(BaseCommand):
    help = "Set or reset the password. This also ends every session and clears any sign-in wait."

    def handle(self, *args, **options):
        password = getpass("New password (at least 12 characters): ")
        if password != getpass("Same password again: "):
            raise CommandError("Those didn't match. Nothing changed.")

        try:
            set_owner_password(password)
        except ValidationError as error:
            raise CommandError(f"{' '.join(error.messages)} Nothing changed.") from error
        except DatabaseError as error:
            raise CommandError("The database couldn't be updated. Nothing changed.") from error

        self.stdout.write("Password set. Every session has ended, and any sign-in wait is cleared.")
