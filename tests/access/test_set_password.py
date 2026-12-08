"""Setting a password from a one-time link (US2.1; BR3.1-BR3.4; NFR2.4, NFR7.2).

Made-up people, made-up links and made-up passwords only.

Lifted from the journal's `tests/mt1_first_slice/test_set_password.py` at `6ef01aa`,
with import-only changes. The journal's signed-in page (`/entries`) is the kit's
example app's signed-in page (`/`).
"""

import secrets
from unittest.mock import patch

from django.contrib.auth import authenticate
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.test import TestCase
from django.utils import timezone

from appkit.access.guess_limit import is_locked
from appkit.access.invites import (
    INVITE_LIFETIME,
    SetPasswordResult,
    create_invite,
    invite_for_link,
    link_hash,
    set_password_from_link,
)
from appkit.access.models import Account, Invite
from appkit.core.errors import StorageFailed
from tests.access.helpers import (
    MADE_UP_EMAIL,
    SAM_EMAIL,
    SAM_PASSWORD,
    captured_log_lines,
    clock_at,
    make_owner,
    person_with_password,
    request_from,
    signed_in_client,
)

SAVED = SetPasswordResult.SAVED
UNUSABLE = SetPasswordResult.UNUSABLE
# A signed-in page of the kit's example app.
SIGNED_IN_PAGE = "/"


def wrong_tries(name, count):
    """`count` wrong passwords counted against the account named `name`, through
    django-axes's own backend, as sign-in counts them."""
    for _ in range(count):
        authenticate(request_from(SAM_EMAIL), username=name, password="made-up-wrong-pw")


class LinkTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.link = create_invite(self.owner, SAM_EMAIL).link

    def test_a_working_link_opens_for_its_own_email_only(self):
        self.assertIsNotNone(invite_for_link(self.link, SAM_EMAIL))
        self.assertIsNotNone(invite_for_link(self.link, "Made-Up-Sam@Example.INVALID"))
        self.assertIsNone(invite_for_link(self.link, "made-up-jo@example.invalid"))
        self.assertIsNone(invite_for_link(self.link[:-1] + "x", SAM_EMAIL))
        self.assertIsNone(invite_for_link("made-up-not-a-link", SAM_EMAIL))

    def test_an_expired_link_cannot_be_used(self):
        with clock_at(timezone.now() + INVITE_LIFETIME):
            result = set_password_from_link(request_from(SAM_EMAIL), self.link, SAM_PASSWORD)
        self.assertEqual(result, UNUSABLE)
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())

    def test_another_email_cannot_use_the_link(self):
        result = set_password_from_link(request_from(MADE_UP_EMAIL), self.link, SAM_PASSWORD)
        self.assertEqual(result, UNUSABLE)
        self.assertTrue(Invite.objects.get().works())


class SetPasswordTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.link = create_invite(self.owner, SAM_EMAIL).link

    def test_a_good_password_creates_the_account_with_only_a_hash(self):
        with captured_log_lines() as log:
            result = set_password_from_link(request_from(SAM_EMAIL), self.link, SAM_PASSWORD)
        self.assertEqual(result, SAVED)
        sam = Account.objects.get(email=SAM_EMAIL)
        self.assertFalse(sam.is_owner)
        self.assertNotEqual(sam.internal_name, "owner")
        self.assertNotIn(SAM_EMAIL, sam.internal_name)
        self.assertTrue(sam.password.startswith("argon2"))
        self.assertNotIn(SAM_PASSWORD, sam.password)
        self.assertTrue(sam.check_password(SAM_PASSWORD))
        self.assertIsNotNone(Invite.objects.get().used_at)
        text = log.getvalue()
        self.assertIn("event=password_set_from_link", text)
        for private in (SAM_EMAIL, self.link, SAM_PASSWORD):
            self.assertNotIn(private, text)

    def test_a_used_link_cannot_be_used_again_and_one_account_results(self):
        first = set_password_from_link(request_from(SAM_EMAIL), self.link, SAM_PASSWORD)
        with captured_log_lines() as log:
            second = set_password_from_link(
                request_from(SAM_EMAIL), self.link, "made-up-other-pw-9"
            )
        self.assertEqual((first, second), (SAVED, UNUSABLE))
        self.assertEqual(Account.objects.filter(email=SAM_EMAIL).count(), 1)
        self.assertTrue(Account.objects.get(email=SAM_EMAIL).check_password(SAM_PASSWORD))
        self.assertIn("event=link_unusable", log.getvalue())

    def test_a_link_that_stops_working_mid_save_changes_nothing(self):
        """Of two saves at the same moment, the second finds the conditional mark
        already taken (BR3.4): simulated by using the invite up just before."""
        Invite.objects.update(used_at=timezone.now())
        with patch("appkit.access.invites.Invite.works", return_value=True):
            result = set_password_from_link(request_from(SAM_EMAIL), self.link, SAM_PASSWORD)
        self.assertEqual(result, UNUSABLE)
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())

    def test_password_rules_refuse_short_and_common_passwords(self):
        for password in ("short-pw", "password1234"):
            with self.subTest(password=password), self.assertRaises(ValidationError):
                set_password_from_link(request_from(SAM_EMAIL), self.link, password)
        self.assertTrue(Invite.objects.get().works())
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())

    def test_a_storage_failure_saves_nothing(self):
        with (
            patch("appkit.access.invites.end_sessions", side_effect=DatabaseError("made-up")),
            self.assertRaises(StorageFailed),
        ):
            set_password_from_link(request_from(SAM_EMAIL), self.link, SAM_PASSWORD)
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())
        self.assertTrue(Invite.objects.get().works())


class ExistingPersonTests(TestCase):
    """A new link for someone who already has a password (US2.3's shape, used here
    for the wait and the sessions)."""

    def setUp(self):
        self.owner = make_owner()
        self.sam = person_with_password()
        self.link = create_invite_for_existing()

    def test_saving_clears_only_this_accounts_wait_and_ends_only_its_sessions(self):
        # Sessions first: a sign-in clears that account's wrong tries.
        sam_device = signed_in_client(self.sam)
        owner_device = signed_in_client(self.owner)
        wrong_tries(self.sam.internal_name, 5)
        wrong_tries(self.owner.internal_name, 5)
        request = request_from(SAM_EMAIL)
        self.assertTrue(is_locked(request, self.sam.internal_name))

        self.assertEqual(set_password_from_link(request, self.link, "made-up-new-pw-42"), SAVED)

        self.assertFalse(is_locked(request, self.sam.internal_name))
        self.assertTrue(is_locked(request, self.owner.internal_name))
        sessions = [s.get_decoded().get("_auth_user_id") for s in Session.objects.all()]
        self.assertNotIn(str(self.sam.pk), sessions)
        self.assertIn(str(self.owner.pk), sessions)
        self.assertEqual(sam_device.get(SIGNED_IN_PAGE).status_code, 302)
        self.assertEqual(owner_device.get(SIGNED_IN_PAGE).status_code, 200)
        self.assertEqual(Account.objects.filter(email=SAM_EMAIL).count(), 1)


def create_invite_for_existing():
    """A link for a person who already has an account. The waiting invite is made
    directly, as it would leave the database."""
    link = secrets.token_urlsafe(32)
    now = timezone.now()
    Invite.objects.create(
        email=SAM_EMAIL, link_hash=link_hash(link), created_at=now, expires_at=now + INVITE_LIFETIME
    )
    return link
