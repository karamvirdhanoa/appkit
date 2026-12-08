"""S3a and S3b, the owner's people list on the invite page (US1.2; BR1.1-BR1.3, BR2.5;
NFR1.1, NFR4.1).

Made-up people, links and notes only.

Lifted from the journal's `tests/mt2_invite_management/test_screens.py` at `6ef01aa`,
with import-only changes, except `test_nothing_from_anyones_records_is_shown`: the
journal's version saved journal entries; it is written again with the kit's example
app's made-up notes.
"""

import re
from datetime import timedelta

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from appkit.access.models import Account
from appkit.web.views import time_left_words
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
    signed_in_client,
)

ALEX_EMAIL = "made-up-alex@example.invalid"
BUTTON = re.compile(
    r'<button type="submit" class="quiet-button tap-target" '
    r'data-testid="invite-new-link-button">Send a new link'
    r'<span class="visually-hidden"> to ([^<]+)</span></button>'
)


def page_text(response):
    return response.content.decode()


class PeopleScreenTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.device = signed_in_client(self.owner)

    def test_with_nobody_invited_it_says_so(self):
        response = self.device.get("/invite")
        self.assertContains(response, "No one invited yet.")
        self.assertContains(response, 'data-testid="invite-people-empty"')
        self.assertNotContains(response, 'data-testid="invite-person"')
        self.assertNotIn(MADE_UP_EMAIL, page_text(response))

    def test_each_person_shows_email_and_status_in_words_newest_first(self):
        now = timezone.now()
        made_up_invite(JO_EMAIL, now - timedelta(days=5), expired=True)
        alex = make_account("made-up-alex")
        Account.objects.filter(pk=alex.pk).update(created_at=now - timedelta(days=3))
        made_up_invite(SAM_EMAIL, now - timedelta(hours=1))
        with clock_at(now):
            text = page_text(self.device.get("/invite"))
        self.assertIn("Link waiting (1 day left)", text)
        self.assertIn("Password set", text)
        self.assertIn("Link expired", text)
        positions = [text.index(email) for email in (SAM_EMAIL, ALEX_EMAIL, JO_EMAIL)]
        self.assertEqual(positions, sorted(positions))

    def test_a_password_holders_expired_new_link_is_noted(self):
        person_with_password()
        made_up_invite(SAM_EMAIL, expired=True)
        self.assertContains(self.device.get("/invite"), "Password set · new link expired")

    def test_each_button_names_its_person_and_posts_the_new_link_form(self):
        made_up_invite(SAM_EMAIL)
        make_account("made-up-alex")
        text = page_text(self.device.get("/invite"))
        self.assertEqual(sorted(BUTTON.findall(text)), sorted([SAM_EMAIL, ALEX_EMAIL]))
        self.assertEqual(text.count('action="/invite/new-link"'), 2)
        self.assertIn(f'name="email" value="{SAM_EMAIL}"', text)
        self.assertEqual(text.count('name="csrfmiddlewaretoken"'), 3)

    def test_nothing_from_anyones_records_is_shown(self):
        """Written again with kitdemo notes in place of journal entries."""
        sam = person_with_password()
        jo = make_account("made-up-jo")
        Note.objects.create(owner=sam, text="Made-up sam secret place")
        Note.objects.create(owner=jo, text="Made-up jo secret place")
        Note.objects.create(owner=self.owner, text="Made-up owner secret place")
        text = page_text(self.device.get("/invite"))
        self.assertIn(SAM_EMAIL, text)
        self.assertIn(JO_EMAIL, text)
        self.assertNotIn("secret place", text)

    def test_the_refusal_messages_point_at_a_real_button(self):
        make_account("made-up-alex")
        made_up_invite(SAM_EMAIL)
        cases = {
            ALEX_EMAIL: "already has a journal. Use &#x27;Send a new link&#x27; below.",
            SAM_EMAIL: "already has a link waiting. Use &#x27;Send a new link&#x27; below.",
        }
        for typed, words in cases.items():
            with self.subTest(typed=typed):
                response = self.device.post("/invite", {"email": typed})
                self.assertContains(response, f"{typed} {words}")
                self.assertIn(typed, BUTTON.findall(page_text(response)))

    def test_inviting_the_owners_own_email_says_why(self):
        response = self.device.post("/invite", {"email": MADE_UP_EMAIL})
        self.assertContains(response, f"{MADE_UP_EMAIL} is your own email.")
        self.assertNotIn(MADE_UP_EMAIL, BUTTON.findall(page_text(response)))


class TimeLeftWordsTests(SimpleTestCase):
    def test_whole_days_or_whole_hours_never_zero(self):
        cases = {
            timedelta(hours=48): "2 days",
            timedelta(hours=47, minutes=59): "1 day",
            timedelta(hours=24): "1 day",
            timedelta(hours=23, minutes=59): "23 hours",
            timedelta(hours=5): "5 hours",
            timedelta(hours=1): "1 hour",
            timedelta(minutes=10): "1 hour",
        }
        for left, words in cases.items():
            with self.subTest(left=left):
                self.assertEqual(time_left_words(left), words)
