"""The owner's people list (US1.2; BR1.1-BR1.3, BR4.4; NFR1.1, NFR6.1).

Made-up people with `@example.invalid` emails and made-up notes only.

Lifted from the journal's `tests/mt2_invite_management/test_people.py` at `6ef01aa`.
The list checks have import-only changes. The "no records read" check sat beside
journal entries; it is written again against the kit's example app: made-up notes
in place of entries, and no `kitdemo_` table read in place of no `journal_` table.
"""

from datetime import timedelta

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from appkit.access.invites import (
    LINK_EXPIRED,
    PASSWORD_SET,
    STATUS_LINK_WAITING,
    NotOwner,
    Person,
    people,
)
from appkit.access.models import Account
from kitdemo.models import Note
from tests.access.helpers import (
    JO_EMAIL,
    MADE_UP_EMAIL,
    SAM_EMAIL,
    clock_at,
    made_up_invite,
    make_account,
    make_owner,
    person_with_password,
)

ALEX_EMAIL = "made-up-alex@example.invalid"


def by_email(rows):
    return {row.email: row for row in rows}


class OwnerOnlyTests(TestCase):
    def test_only_the_owner_mark_can_see_the_list(self):
        make_owner()
        alex = make_account("made-up-alex")
        for who in (alex, None):
            with self.subTest(who=who), self.assertRaises(NotOwner):
                people(who)


class PeopleListTests(TestCase):
    def setUp(self):
        self.owner = make_owner()

    def test_with_nobody_invited_the_list_is_empty(self):
        self.assertEqual(people(self.owner), [])

    def test_the_owner_is_never_on_the_list(self):
        # Even an invite stored for the owner's email doesn't list them (BR4.4).
        made_up_invite(MADE_UP_EMAIL)
        self.assertEqual(people(self.owner), [])

    def test_each_status_in_words_and_time_left_for_a_waiting_link(self):
        now = timezone.now()
        made_up_invite(SAM_EMAIL, now - timedelta(hours=2))
        made_up_invite(JO_EMAIL, expired=True)
        make_account("made-up-alex")
        made_up_invite(ALEX_EMAIL, used=True)
        with clock_at(now):
            rows = by_email(people(self.owner))
        self.assertEqual(rows[SAM_EMAIL].status, STATUS_LINK_WAITING)
        self.assertEqual(rows[SAM_EMAIL].time_left, timedelta(hours=46))
        self.assertEqual(rows[JO_EMAIL].status, LINK_EXPIRED)
        self.assertIsNone(rows[JO_EMAIL].time_left)
        self.assertEqual(rows[ALEX_EMAIL].status, PASSWORD_SET)
        self.assertFalse(rows[ALEX_EMAIL].new_link_expired)
        self.assertIsNone(rows[ALEX_EMAIL].time_left)

    def test_a_replaced_link_leaves_the_newer_one_waiting(self):
        now = timezone.now()
        made_up_invite(SAM_EMAIL, now - timedelta(hours=10), replaced=True)
        made_up_invite(SAM_EMAIL, now - timedelta(hours=1))
        with clock_at(now):
            (row,) = people(self.owner)
        self.assertEqual(row.status, STATUS_LINK_WAITING)
        self.assertEqual(row.time_left, timedelta(hours=47))

    def test_a_password_holders_expired_new_link_is_noted(self):
        person_with_password()
        made_up_invite(SAM_EMAIL, timezone.now() - timedelta(days=10), used=True)
        made_up_invite(SAM_EMAIL, expired=True)
        (row,) = people(self.owner)
        self.assertEqual(row.status, PASSWORD_SET)
        self.assertTrue(row.new_link_expired)

    def test_a_password_holders_waiting_new_link_is_not_noted_as_expired(self):
        person_with_password()
        made_up_invite(SAM_EMAIL)
        (row,) = people(self.owner)
        self.assertEqual(row.status, PASSWORD_SET)
        self.assertFalse(row.new_link_expired)

    def test_newest_first(self):
        now = timezone.now()
        made_up_invite(JO_EMAIL, now - timedelta(hours=3))
        made_up_invite(SAM_EMAIL, now - timedelta(hours=1))
        alex = make_account("made-up-alex")
        Account.objects.filter(pk=alex.pk).update(created_at=now - timedelta(days=30))
        # Alex's newer reset link makes Alex the newest.
        made_up_invite(ALEX_EMAIL, now - timedelta(minutes=5))
        emails = [row.email for row in people(self.owner)]
        self.assertEqual(emails, [ALEX_EMAIL, SAM_EMAIL, JO_EMAIL])


class NoRecordsReadTests(TestCase):
    """Two made-up people with notes: the list shows emails and statuses only, and
    reads no table of the app's records (NFR1.1, AC4.2.2)."""

    def setUp(self):
        self.owner = make_owner()
        self.sam = person_with_password()
        self.jo = make_account("made-up-jo")
        Note.objects.create(owner=self.sam, text="Made-up sam note")
        Note.objects.create(owner=self.jo, text="Made-up jo note")
        Note.objects.create(owner=self.owner, text="Made-up owner note")

    def test_rows_hold_only_email_status_and_timing(self):
        rows = people(self.owner)
        self.assertEqual({row.email for row in rows}, {SAM_EMAIL, JO_EMAIL})
        for row in rows:
            self.assertIsInstance(row, Person)
            self.assertNotIn("Made-up", repr(row))

    def test_two_queries_and_no_record_table_however_many_people(self):
        for number in range(5):
            made_up_invite(f"made-up-invited-{number}@example.invalid")
            made_up_invite(SAM_EMAIL, used=True)
        with CaptureQueriesContext(connection) as queries:
            rows = people(self.owner)
        self.assertEqual(len(rows), 7)
        self.assertEqual(len(queries), 2)
        for query in queries:
            self.assertNotIn('"kitdemo_', query["sql"].lower())
