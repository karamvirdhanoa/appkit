"""Sending a new link and forgotten-password resets (US1.2, US2.3; BR2.1-BR2.4,
BR4.1-BR4.4; NFR2.2-NFR2.6, NFR3.1, NFR7.2, NFR7.3).

Made-up people, links, passwords and notes only. Two requests "at the same
moment" run as two transactions in sequence, as the immediate write lock makes them.

Lifted from the journal's `tests/mt2_invite_management/test_new_link.py` at `6ef01aa`.
The link and limit checks have import-only changes. The forgotten-password checks sat
beside journal entries; they are written again against the kit's example app:
made-up notes in place of entries, and its home page (`/`) in place of `/entries`.
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.sessions.models import Session
from django.db import DatabaseError
from django.test import TestCase
from django.utils import timezone

from appkit.access.invites import (
    INVITE_LIFETIME,
    LIMIT,
    NOT_LISTED,
    OWNER,
    PEOPLE_LIMIT,
    NewLink,
    NotOwner,
    Refused,
    SetPasswordResult,
    create_invite,
    invite_for_link,
    link_hash,
    people,
    send_new_link,
    set_password_from_link,
)
from appkit.access.models import Account, Invite
from appkit.core.errors import StorageFailed
from kitdemo.models import Note
from tests.access.helpers import (
    JO_EMAIL,
    MADE_UP_EMAIL,
    SAM_EMAIL,
    SAM_PASSWORD,
    accounts_up_to,
    captured_log_lines,
    clock_at,
    expire_all,
    made_up_invite,
    make_account,
    make_owner,
    person_with_password,
    request_from,
    signed_in_client,
)

NEW_PASSWORD = "made-up-new-sam-pw-42"
HOME = "/"


class OwnerOnlyTests(TestCase):
    def test_only_the_owner_mark_can_send_a_new_link(self):
        make_owner()
        made_up_invite(SAM_EMAIL)
        alex = make_account("made-up-alex")
        for who in (alex, None):
            with self.subTest(who=who), self.assertRaises(NotOwner):
                send_new_link(who, SAM_EMAIL)
        self.assertEqual(Invite.objects.count(), 1)


class SendNewLinkTests(TestCase):
    def setUp(self):
        self.owner = make_owner()

    def test_the_older_link_stops_working_and_the_new_one_works(self):
        old_link = create_invite(self.owner, SAM_EMAIL).link
        result = send_new_link(self.owner, " Made-Up-Sam@Example.INVALID ")
        self.assertIsInstance(result, NewLink)
        self.assertEqual(result.email, SAM_EMAIL)
        self.assertIsNone(invite_for_link(old_link, SAM_EMAIL))
        self.assertIsNotNone(invite_for_link(result.link, SAM_EMAIL))
        new = Invite.objects.get(link_hash=link_hash(result.link))
        self.assertEqual(new.expires_at - new.created_at, INVITE_LIFETIME)
        self.assertIsNotNone(Invite.objects.get(link_hash=link_hash(old_link)).replaced_at)
        self.assertNotIn(result.link, [str(v) for v in new.__dict__.values()])

    def test_of_two_new_links_only_the_last_works(self):
        made_up_invite(SAM_EMAIL)
        first = send_new_link(self.owner, SAM_EMAIL).link
        second = send_new_link(self.owner, SAM_EMAIL).link
        self.assertIsNone(invite_for_link(first, SAM_EMAIL))
        self.assertIsNotNone(invite_for_link(second, SAM_EMAIL))
        working = [invite for invite in Invite.objects.all() if invite.works()]
        self.assertEqual(len(working), 1)
        result = set_password_from_link(request_from(SAM_EMAIL), first, SAM_PASSWORD)
        self.assertEqual(result, SetPasswordResult.UNUSABLE)

    def test_an_expired_link_is_renewed(self):
        old_link = made_up_invite(SAM_EMAIL, expired=True)
        result = send_new_link(self.owner, SAM_EMAIL)
        self.assertIsInstance(result, NewLink)
        self.assertIsNone(invite_for_link(old_link, SAM_EMAIL))
        self.assertIsNotNone(invite_for_link(result.link, SAM_EMAIL))

    def test_the_owners_own_email_is_refused_even_in_a_forged_request(self):
        made_up_invite(MADE_UP_EMAIL)
        for typed in (MADE_UP_EMAIL, MADE_UP_EMAIL.upper()):
            with self.subTest(typed=typed):
                self.assertEqual(
                    send_new_link(self.owner, typed), Refused(email=MADE_UP_EMAIL, reason=OWNER)
                )
        self.assertEqual(create_invite(self.owner, MADE_UP_EMAIL).reason, OWNER)
        self.assertEqual(Invite.objects.count(), 1)

    def test_a_blank_owner_email_never_matches(self):
        """Before the link command runs the owner's email is blank: a blank or
        malformed request is not on the list and never reaches the owner."""
        Account.objects.filter(pk=self.owner.pk).update(email="")
        owner = Account.objects.get(pk=self.owner.pk)
        for typed in ("", "   ", "not an email"):
            with self.subTest(typed=typed):
                self.assertEqual(send_new_link(owner, typed).reason, NOT_LISTED)
        self.assertEqual(Invite.objects.count(), 0)
        self.assertEqual(people(owner), [])

    def test_an_unknown_email_is_refused_and_nothing_changes(self):
        made_up_invite(SAM_EMAIL)
        with captured_log_lines() as log:
            result = send_new_link(self.owner, JO_EMAIL)
        self.assertEqual(result, Refused(email=JO_EMAIL, reason=NOT_LISTED))
        self.assertEqual(Invite.objects.count(), 1)
        self.assertIn("new_link_refused reason=not_listed", log.getvalue())

    def test_logs_name_events_only_never_emails_or_links(self):
        made_up_invite(SAM_EMAIL)
        with captured_log_lines() as log:
            link = send_new_link(self.owner, SAM_EMAIL).link
            send_new_link(self.owner, JO_EMAIL)
            send_new_link(self.owner, MADE_UP_EMAIL)
        text = log.getvalue()
        self.assertIn("event=new_link_sent", text)
        self.assertIn("new_link_refused reason=not_listed", text)
        self.assertIn("new_link_refused reason=owner", text)
        for private in (SAM_EMAIL, JO_EMAIL, MADE_UP_EMAIL, link):
            self.assertNotIn(private, text)

    def test_a_storage_failure_changes_nothing(self):
        old_link = made_up_invite(SAM_EMAIL)
        with (
            captured_log_lines() as log,
            patch(
                "appkit.access.invites.Invite.objects.create",
                side_effect=DatabaseError("made-up"),
            ),
            self.assertRaises(StorageFailed),
        ):
            send_new_link(self.owner, SAM_EMAIL)
        self.assertEqual(Invite.objects.count(), 1)
        self.assertIsNotNone(invite_for_link(old_link, SAM_EMAIL))
        self.assertIn("new_link_failed", log.getvalue())


class LimitTests(TestCase):
    """The 10-person count: each person once (NFR2.5)."""

    def setUp(self):
        self.owner = make_owner()

    def test_at_nine_an_expired_link_is_renewed(self):
        accounts_up_to(PEOPLE_LIMIT - 2)
        made_up_invite(SAM_EMAIL, expired=True)
        self.assertIsInstance(send_new_link(self.owner, SAM_EMAIL), NewLink)

    def test_at_ten_an_expired_link_is_not_renewed(self):
        accounts_up_to(PEOPLE_LIMIT)
        old_link = made_up_invite(SAM_EMAIL, expired=True)
        with captured_log_lines() as log:
            result = send_new_link(self.owner, SAM_EMAIL)
        self.assertEqual(result, Refused(email=SAM_EMAIL, reason=LIMIT))
        self.assertEqual(Invite.objects.count(), 1)
        self.assertIsNone(Invite.objects.get(link_hash=link_hash(old_link)).replaced_at)
        self.assertIn("new_link_refused reason=limit", log.getvalue())

    def test_at_ten_a_waiting_link_is_still_replaced(self):
        accounts_up_to(PEOPLE_LIMIT - 1)
        made_up_invite(SAM_EMAIL)
        self.assertEqual(create_invite(self.owner, JO_EMAIL).reason, LIMIT)
        self.assertIsInstance(send_new_link(self.owner, SAM_EMAIL), NewLink)

    def test_over_ten_a_reset_link_is_still_sent(self):
        accounts_up_to(PEOPLE_LIMIT)
        person = Account.objects.exclude(is_owner=True).first()
        self.assertIsInstance(send_new_link(self.owner, person.email), NewLink)

    def test_a_reset_link_never_adds_to_the_count(self):
        accounts_up_to(PEOPLE_LIMIT - 2)
        sam = person_with_password()  # the ninth person
        send_new_link(self.owner, sam.email)
        self.assertIsInstance(create_invite(self.owner, JO_EMAIL), NewLink)  # the tenth
        self.assertEqual(create_invite(self.owner, "made-up-x@example.invalid").reason, LIMIT)

    def test_several_links_for_one_email_count_once(self):
        accounts_up_to(PEOPLE_LIMIT - 2)
        made_up_invite(SAM_EMAIL)
        made_up_invite(SAM_EMAIL)  # an old pair, as a crash could leave them
        self.assertIsInstance(create_invite(self.owner, JO_EMAIL), NewLink)

    def test_the_owner_counts_while_their_email_is_blank(self):
        Account.objects.filter(pk=self.owner.pk).update(email="")
        owner = Account.objects.get(pk=self.owner.pk)
        accounts_up_to(PEOPLE_LIMIT - 1)  # owner plus eight
        self.assertIsInstance(create_invite(owner, SAM_EMAIL), NewLink)  # ten
        self.assertEqual(create_invite(owner, JO_EMAIL).reason, LIMIT)
        expire_all(SAM_EMAIL)
        self.assertIsInstance(create_invite(owner, JO_EMAIL), NewLink)
        self.assertEqual(send_new_link(owner, SAM_EMAIL).reason, LIMIT)


class ForgottenPasswordTests(TestCase):
    """A reset link for someone who already has a password (US2.3; BR4.1-BR4.3)."""

    def setUp(self):
        self.owner = make_owner()
        self.sam = person_with_password()
        Note.objects.create(owner=self.sam, text="Made-up first note")
        Note.objects.create(owner=self.sam, text="Made-up second note")
        Note.objects.create(owner=self.owner, text="Made-up owner note")

    def test_until_used_the_old_password_and_sessions_keep_working(self):
        device = signed_in_client(self.sam)
        send_new_link(self.owner, SAM_EMAIL)
        self.sam.refresh_from_db()
        self.assertTrue(self.sam.check_password(SAM_PASSWORD))
        self.assertEqual(device.get(HOME).status_code, 200)

    def test_an_expired_reset_link_changes_nothing(self):
        device = signed_in_client(self.sam)
        link = send_new_link(self.owner, SAM_EMAIL).link
        later = timezone.now() + INVITE_LIFETIME + timedelta(minutes=1)
        with clock_at(later):
            result = set_password_from_link(request_from(SAM_EMAIL), link, NEW_PASSWORD)
            (row,) = people(self.owner)
        self.assertEqual(result, SetPasswordResult.UNUSABLE)
        self.assertTrue(row.new_link_expired)
        self.sam.refresh_from_db()
        self.assertTrue(self.sam.check_password(SAM_PASSWORD))
        self.assertEqual(device.get(HOME).status_code, 200)

    def test_saving_keeps_the_account_and_every_record_and_ends_other_sessions(self):
        sam_device = signed_in_client(self.sam)
        owner_device = signed_in_client(self.owner)
        link = send_new_link(self.owner, SAM_EMAIL).link
        result = set_password_from_link(request_from(SAM_EMAIL), link, NEW_PASSWORD)
        self.assertEqual(result, SetPasswordResult.SAVED)
        self.assertEqual(Account.objects.filter(email=SAM_EMAIL).count(), 1)
        sam = Account.objects.get(email=SAM_EMAIL)
        self.assertEqual(sam.pk, self.sam.pk)
        self.assertTrue(sam.check_password(NEW_PASSWORD))
        self.assertFalse(sam.check_password(SAM_PASSWORD))
        self.assertEqual(Note.objects.filter(owner=sam).count(), 2)
        self.assertEqual(Note.objects.filter(owner=self.owner).count(), 1)
        sessions = [s.get_decoded().get("_auth_user_id") for s in Session.objects.all()]
        self.assertNotIn(str(self.sam.pk), sessions)
        self.assertEqual(sam_device.get(HOME).status_code, 302)
        self.assertEqual(owner_device.get(HOME).status_code, 200)
        (row,) = people(self.owner)
        self.assertFalse(row.new_link_expired)
