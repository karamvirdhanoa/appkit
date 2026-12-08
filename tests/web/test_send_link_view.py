"""The "Send a new link" endpoint (US1.2, US2.3; BR2.1, BR2.4; NFR2.1, NFR2.2, NFR2.4,
NFR7.3).

Made-up people and links only.

Lifted from the journal's `tests/mt2_invite_management/test_send_link_view.py` at
`6ef01aa`, with import-only changes.
"""

import re
from unittest.mock import patch

from django.db import DatabaseError
from django.test import TestCase

from appkit.access.invites import PEOPLE_LIMIT, invite_for_link
from appkit.access.models import Invite
from tests.access.helpers import (
    JO_EMAIL,
    MADE_UP_EMAIL,
    SAM_EMAIL,
    TokenClient,
    accounts_up_to,
    made_up_invite,
    make_owner,
    person_with_password,
    signed_in_client,
)

ADDRESS = "/invite/new-link"
LINK_IN_PAGE = re.compile(r"https?://[^\s<\"]+/join/([A-Za-z0-9_-]{43})")
NOT_LISTED = "That person isn&#x27;t on the list."
LIMIT_WORDS = "You&#x27;ve reached 10 people. An expired link frees a place."


class SendLinkViewTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.device = signed_in_client(self.owner)

    def test_the_owner_gets_the_new_link_shown_once(self):
        old_link = made_up_invite(SAM_EMAIL, expired=True)
        response = self.device.post(ADDRESS, {"email": SAM_EMAIL})
        self.assertTemplateUsed(response, "web/invite_link.html")
        self.assertContains(response, f"Link for {SAM_EMAIL}")
        self.assertContains(response, "Works once, for 48 hours.")
        self.assertEqual(response["Cache-Control"], "no-store")
        link = LINK_IN_PAGE.search(response.content.decode()).group(1)
        self.assertIsNotNone(invite_for_link(link, SAM_EMAIL))
        self.assertIsNone(invite_for_link(old_link, SAM_EMAIL))
        self.assertNotIn(link, self.device.get("/invite").content.decode())

    def test_anyone_else_gets_the_ordinary_page_not_found(self):
        made_up_invite(SAM_EMAIL)
        sam = person_with_password("made-up-jo", password="made-up-jo-password-3")
        unknown = signed_in_client(sam).get("/made-up-unknown-address")
        for who, device in (
            ("second person", signed_in_client(sam)),
            ("owner signed out", TokenClient()),
            ("second person signed out", TokenClient(email=sam.email)),
        ):
            for method in ("get", "post"):
                with self.subTest(who=who, method=method):
                    response = getattr(device, method)(ADDRESS, {"email": SAM_EMAIL})
                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(response.content, unknown.content)
        self.assertEqual(Invite.objects.count(), 1)

    def test_a_get_from_the_owner_goes_back_to_the_invite_page(self):
        response = self.device.get(ADDRESS)
        self.assertRedirects(response, "/invite")

    def test_a_post_without_the_form_protection_is_refused(self):
        made_up_invite(SAM_EMAIL)
        strict = TokenClient(enforce_csrf_checks=True)
        strict.force_login(self.owner)
        self.assertEqual(strict.post(ADDRESS, {"email": SAM_EMAIL}).status_code, 403)
        self.assertEqual(Invite.objects.count(), 1)

    def test_refusals_are_shown_in_words_and_change_nothing(self):
        made_up_invite(SAM_EMAIL)
        cases = {
            "an unknown email": (JO_EMAIL, NOT_LISTED),
            "the owner's own email": (MADE_UP_EMAIL, NOT_LISTED),
            "no email": ("", NOT_LISTED),
            "a far too long email": ("x" * 300 + "@example.invalid", NOT_LISTED),
        }
        for name, (typed, words) in cases.items():
            with self.subTest(case=name):
                response = self.device.post(ADDRESS, {"email": typed})
                self.assertTemplateUsed(response, "web/invite.html")
                self.assertContains(response, words)
                self.assertContains(response, 'data-testid="invite-new-link-error"')
        self.assertEqual(Invite.objects.count(), 1)

    def test_the_limit_is_shown_in_words(self):
        accounts_up_to(PEOPLE_LIMIT)
        made_up_invite(SAM_EMAIL, expired=True)
        response = self.device.post(ADDRESS, {"email": SAM_EMAIL})
        self.assertContains(response, LIMIT_WORDS)
        self.assertEqual(Invite.objects.count(), 1)

    def test_a_storage_failure_shows_couldnt_save_and_no_link(self):
        made_up_invite(SAM_EMAIL)
        with patch(
            "appkit.access.invites.Invite.objects.create", side_effect=DatabaseError("made-up")
        ):
            response = self.device.post(ADDRESS, {"email": SAM_EMAIL})
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "Couldn't save. Try again.", status_code=503)
        self.assertIsNone(LINK_IN_PAGE.search(response.content.decode()))
        self.assertEqual(Invite.objects.count(), 1)
