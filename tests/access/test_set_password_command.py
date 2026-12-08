"""The owner's password command (W1, BR1.5, BR1.6).

Lifted from the journal's `tests/u1_first_slice/test_commands.py` at `6ef01aa`: its
`SetPasswordTests`, with import-only changes (the command and the services live
under `appkit.access`). The signed-in page the old session reaches is the kit's
example app's list (`/`), as in the journal. The file's seed-command checks stay in
the journal, because the seed command fills in the journal's own made-up entries and
the kit has no seed command (see code-summary).
"""

import io
from unittest.mock import patch

from django.contrib.auth import authenticate
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.test import RequestFactory, TestCase

from appkit.access.models import Account
from appkit.access.services import OWNER_NAME
from appkit.testing.people import TokenClient
from tests.access.helpers import (
    NEW_PASSWORD,
    OWNER_PASSWORD,
    make_account,
    make_owner,
)

GETPASS = "appkit.access.management.commands.set_password.getpass"
SHORT_PASSWORD = "only-11-chr"


def run_set_password(*typed):
    output = io.StringIO()
    with patch(GETPASS, side_effect=list(typed)):
        call_command("set_password", stdout=output, stderr=output)
    return output.getvalue()


def password_works(password):
    # django-axes needs the request, so the check goes through one, as sign-in does.
    request = RequestFactory().post("/sign-in")
    return authenticate(request, username=OWNER_NAME, password=password) is not None


class SetPasswordTests(TestCase):
    client_class = TokenClient

    def test_creates_the_account_the_first_time(self):
        run_set_password(OWNER_PASSWORD, OWNER_PASSWORD)
        self.assertEqual(Account.objects.get().internal_name, OWNER_NAME)
        self.assertTrue(password_works(OWNER_PASSWORD))

    def test_a_short_password_changes_nothing(self):
        make_owner()
        before = Account.objects.get()
        with self.assertRaisesMessage(CommandError, "Nothing changed"):
            run_set_password(SHORT_PASSWORD, SHORT_PASSWORD)
        after = Account.objects.get()
        self.assertEqual(after.password, before.password)
        self.assertEqual(after.password_changed_at, before.password_changed_at)

    def test_a_first_short_password_creates_no_account(self):
        with self.assertRaises(CommandError):
            run_set_password(SHORT_PASSWORD, SHORT_PASSWORD)
        self.assertEqual(Account.objects.count(), 0)

    def test_twelve_characters_is_long_enough(self):
        run_set_password("exactly-12-c", "exactly-12-c")
        self.assertTrue(password_works("exactly-12-c"))

    def test_two_different_entries_change_nothing(self):
        make_owner()
        with self.assertRaisesMessage(CommandError, "didn't match"):
            run_set_password(NEW_PASSWORD, "made-up-password-3")
        self.assertTrue(password_works(OWNER_PASSWORD))

    def test_a_new_password_ends_only_that_accounts_sessions(self):
        owner = make_owner()
        other = make_account()
        for account in (owner, other):
            session = SessionStore()
            session["_auth_user_id"] = str(account.pk)
            session.create()

        run_set_password(NEW_PASSWORD, NEW_PASSWORD)

        remaining = [stored.get_decoded()["_auth_user_id"] for stored in Session.objects.all()]
        self.assertEqual(remaining, [str(other.pk)])

    def test_a_failure_while_ending_sessions_changes_nothing(self):
        make_owner()
        failure = DatabaseError("made-up")
        with patch("appkit.access.services._end_sessions", side_effect=failure):
            with self.assertRaisesMessage(CommandError, "Nothing changed"):
                run_set_password(NEW_PASSWORD, NEW_PASSWORD)
        self.assertTrue(password_works(OWNER_PASSWORD))

    def test_neither_password_nor_hash_is_printed(self):
        output = run_set_password(NEW_PASSWORD, NEW_PASSWORD)
        self.assertNotIn(NEW_PASSWORD, output)
        self.assertNotIn(Account.objects.get().password, output)
        self.assertNotIn("argon2", output)

    def test_the_password_is_stored_only_as_an_argon2_hash(self):
        run_set_password(OWNER_PASSWORD, OWNER_PASSWORD)
        self.assertTrue(Account.objects.get().password.startswith("argon2"))

    def test_a_session_from_before_the_change_is_refused_afterwards(self):
        make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})
        self.assertEqual(self.client.get("/").status_code, 200)

        run_set_password(NEW_PASSWORD, NEW_PASSWORD)

        self.assertEqual(Session.objects.count(), 0)
        self.assertEqual(self.client.get("/").status_code, 302)
