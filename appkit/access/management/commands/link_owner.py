"""Link the owner's account to their Cloudflare email, once, at the laptop (US6.1, C6).

Run it where the app runs, at an interactive prompt (never with `-T` or piped
input). It takes no arguments, so the email never lands in shell history. The
owner is found by the owner mark, never by email (BR1.3). The email is typed
twice, shown back, and saved only on `yes` (BR1.1, BR1.2). If an email is
already linked (a typo to fix), it shows it, asks before replacing it, and ends
the owner's sessions and passcode lock rows in the same step, so a session made
under the wrong email can't carry on (NFR2.5).

The save is one all-or-nothing step that changes only the owner's email
(BR1.5). Every outcome is one plain line; logs carry only the event name and a
reason word, never the email (BR1.6, NFR3.1).
"""

import logging
import re
import sys

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, IntegrityError, transaction

from appkit.access.lockgate import forget_account
from appkit.access.models import EMAIL_MAX, Account
from appkit.access.services import end_sessions
from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("access"))

# One @, something on both sides, no spaces (BR1.2). A marked, changeable default.
EMAIL_SHAPE = re.compile(r"[^@\s]+@[^@\s]+")

REFUSALS = {
    "no_answer": "No answer given. Nothing was changed.",
    "no_owner": "No owner account found.",
    "declined": "Not linked. Nothing was changed.",
    "mismatch": "The two emails don't match. Nothing was changed.",
    "shape": "That doesn't look like an email address. Nothing was changed.",
    "taken": "That email belongs to another account. Nothing was changed.",
    "storage": "Couldn't save. Nothing was changed. Try again.",
}


class Refused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def stdin_is_terminal():
    """True when someone is typing at a prompt (not `-T`, not piped input)."""
    try:
        return sys.stdin.isatty()
    except AttributeError, ValueError:
        return False


def is_email_shape(email):
    return len(email) <= EMAIL_MAX and EMAIL_SHAPE.fullmatch(email) is not None


def normalise(text):
    return text.strip().lower()


class Command(BaseCommand):
    help = (
        "Link your journal to the email you sign in to Cloudflare with. "
        "Asks for the email twice; takes no arguments."
    )

    def handle(self, *args, **options):
        try:
            relinked = self._link()
        except Refused as refusal:
            logger.info(f"owner_link_refused reason={refusal.reason}")
            raise CommandError(REFUSALS[refusal.reason]) from None
        logger.info("owner_relinked" if relinked else "owner_linked")
        self.stdout.write("Linked.")

    def _ask(self, prompt):
        """One visible prompt. End of input or Ctrl-C stops with nothing changed."""
        self.stdout.flush()
        try:
            return input(prompt)
        except EOFError, KeyboardInterrupt:
            raise Refused("no_answer") from None

    def _confirmed(self, prompt):
        return self._ask(prompt).strip().lower() == "yes"

    def _link(self):
        if not stdin_is_terminal():
            raise Refused("no_answer")
        owner = self._the_owner()
        relinking = bool(owner.email)
        if relinking:
            self.stdout.write(f"Your journal is linked to this email now: {owner.email}")
            if not self._confirmed("Replace it? (yes/no) "):
                raise Refused("declined")

        email = normalise(self._ask("Your Cloudflare email: "))
        if email != normalise(self._ask("The same email again: ")):
            raise Refused("mismatch")
        if not is_email_shape(email):
            raise Refused("shape")

        self.stdout.write(f"You typed: {email}")
        if not self._confirmed("Link this email to your journal? (yes/no) "):
            raise Refused("declined")

        try:
            return self._save(owner.pk, email)
        except IntegrityError:
            raise Refused("taken") from None
        except DatabaseError:
            raise Refused("storage") from None

    @staticmethod
    def _the_owner():
        owners = list(Account.objects.filter(is_owner=True)[:2])
        if len(owners) != 1:
            raise Refused("no_owner")
        return owners[0]

    @staticmethod
    def _save(owner_id, email):
        """One transaction: re-read the owner, refuse a taken email, set it, and on
        a re-link end the owner's sessions and lock rows. Returns True on a re-link."""
        with transaction.atomic():
            owner = Account.objects.filter(pk=owner_id, is_owner=True).first()
            if owner is None:
                raise Refused("no_owner")
            if Account.objects.filter(email=email).exclude(pk=owner.pk).exists():
                raise Refused("taken")
            relinked = bool(owner.email)
            owner.email = email
            owner.save(update_fields=["email"])
            if relinked:
                end_sessions(owner)
                forget_account(owner.pk)
        return relinked
