"""Creating invites (US1.1; BR2.1-BR2.7; NFR2.3, NFR7.2; contract C3).

Made-up people with `@example.invalid` emails only.

Lifted from the journal's `tests/mt1_first_slice/test_invites.py` at `6ef01aa`, with
import-only changes (`StorageFailed` is the kit's shared one, `appkit.core.errors`).
"""

from datetime import timedelta
from unittest.mock import patch

from django.db import DatabaseError
from django.test import TestCase
from django.utils import timezone

from appkit.access.invites import (
    HAS_JOURNAL,
    INVALID,
    INVITE_LIFETIME,
    LIMIT,
    LINK_WAITING,
    PEOPLE_LIMIT,
    NewLink,
    NotOwner,
    Refused,
    create_invite,
    invite_for_link,
    link_hash,
)
from appkit.access.models import Invite
from appkit.core.errors import StorageFailed
from tests.access.helpers import SAM_EMAIL, captured_log_lines, clock_at, make_account, make_owner


class OwnerOnlyTests(TestCase):
    def test_only_the_owner_mark_can_invite(self):
        alex = make_account("made-up-alex")
        for who in (alex, None):
            with self.subTest(who=who), self.assertRaises(NotOwner):
                create_invite(who, SAM_EMAIL)
        self.assertEqual(Invite.objects.count(), 0)


class CreateInviteTests(TestCase):
    def setUp(self):
        self.owner = make_owner()

    def test_a_valid_new_email_makes_a_waiting_invite_not_an_account(self):
        result = create_invite(self.owner, "  Made-Up-Sam@Example.INVALID ")
        self.assertIsInstance(result, NewLink)
        self.assertEqual(result.email, SAM_EMAIL)
        invite = Invite.objects.get()
        self.assertEqual(invite.email, SAM_EMAIL)
        self.assertTrue(invite.works())
        self.assertEqual(invite.expires_at - invite.created_at, INVITE_LIFETIME)
        self.assertFalse(type(self.owner).objects.filter(email=SAM_EMAIL).exists())

    def test_the_link_is_long_and_random_and_only_its_hash_is_stored(self):
        link = create_invite(self.owner, SAM_EMAIL).link
        self.assertGreaterEqual(len(link), 43)  # 32 bytes = 256 bits
        invite = Invite.objects.get()
        self.assertEqual(invite.link_hash, link_hash(link))
        stored = [str(value) for value in Invite.objects.values_list().get()]
        self.assertNotIn(link, stored)
        other = create_invite(self.owner, "made-up-jo@example.invalid").link
        self.assertNotEqual(link, other)

    def test_the_stored_hash_cannot_be_used_as_a_link(self):
        create_invite(self.owner, SAM_EMAIL)
        stored = Invite.objects.get().link_hash
        self.assertIsNone(invite_for_link(stored, SAM_EMAIL))
        self.assertIsNone(invite_for_link(stored[:43], SAM_EMAIL))

    def test_a_bad_email_is_refused(self):
        for typed in ("", "made-up-sam@", "not an email", "a@b", "x" * 250 + "@example.invalid"):
            with self.subTest(typed=typed):
                result = create_invite(self.owner, typed)
                self.assertEqual(result, Refused(email=typed.strip().lower(), reason=INVALID))
        self.assertEqual(Invite.objects.count(), 0)

    def test_an_email_with_a_journal_is_refused_ignoring_capitals(self):
        make_account("made-up-sam")
        result = create_invite(self.owner, "Made-Up-Sam@Example.invalid")
        self.assertEqual(result.reason, HAS_JOURNAL)
        self.assertEqual(Invite.objects.count(), 0)

    def test_an_email_with_a_waiting_link_is_refused(self):
        create_invite(self.owner, SAM_EMAIL)
        self.assertEqual(create_invite(self.owner, SAM_EMAIL.upper()).reason, LINK_WAITING)
        self.assertEqual(Invite.objects.count(), 1)

    def test_an_expired_only_email_gets_a_fresh_link_and_the_old_one_stops(self):
        old_link = create_invite(self.owner, SAM_EMAIL).link
        with clock_at(timezone.now() + INVITE_LIFETIME + timedelta(minutes=1)):
            fresh = create_invite(self.owner, SAM_EMAIL)
            self.assertIsInstance(fresh, NewLink)
            self.assertIsNone(invite_for_link(old_link, SAM_EMAIL))
            self.assertIsNotNone(invite_for_link(fresh.link, SAM_EMAIL))
        old = Invite.objects.get(link_hash=link_hash(old_link))
        self.assertIsNotNone(old.replaced_at)

    def test_ten_people_is_the_limit_and_expired_invites_dont_count(self):
        # The owner is one person; eight more accounts make nine.
        for number in range(PEOPLE_LIMIT - 2):
            make_account(f"made-up-person-{number}")
        expired = create_invite(self.owner, "made-up-expired@example.invalid")
        Invite.objects.filter(link_hash=link_hash(expired.link)).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertIsInstance(create_invite(self.owner, "made-up-tenth@example.invalid"), NewLink)
        with captured_log_lines() as log:
            result = create_invite(self.owner, "made-up-eleventh@example.invalid")
        self.assertEqual(result.reason, LIMIT)
        self.assertIn("invite_refused reason=limit", log.getvalue())

    def test_logs_hold_the_event_name_only(self):
        with captured_log_lines() as log:
            link = create_invite(self.owner, SAM_EMAIL).link
            create_invite(self.owner, SAM_EMAIL)
        text = log.getvalue()
        self.assertIn("event=invite_created", text)
        self.assertIn("invite_refused reason=link_waiting", text)
        self.assertNotIn(SAM_EMAIL, text)
        self.assertNotIn(link, text)

    def test_a_storage_failure_changes_nothing(self):
        with (
            patch(
                "appkit.access.invites.Invite.objects.create",
                side_effect=DatabaseError("made-up"),
            ),
            self.assertRaises(StorageFailed),
        ):
            create_invite(self.owner, SAM_EMAIL)
        self.assertEqual(Invite.objects.count(), 0)
