"""The first slice, end to end (US8.1, US7.3; BR4.1, BR5.1, BR5.3; NFR1.1).

Two made-up people: the owner invites person B; B sets a password from the link,
signs in through Cloudflare's (made-up) note and the app's password, and writes one
note. Neither sees the other's note. Made-up notes, keys and data only.

Lifted from the journal's `tests/mt1_first_slice/test_slice.py` at `6ef01aa`. Written
again for the kit: each person writes a made-up `kitdemo` note in place of a journal
entry, and before setting a password B sees the kit's general no-account page.
"""

import re

from django.test import TestCase

from appkit.access.models import Account
from appkit.testing.cloudflare import MADE_UP_EMAIL, TOKEN_HEADER, make_token, new_signing_key
from appkit.testing.people import TokenClient
from kitdemo.models import Note
from tests.access.helpers import (
    OWNER_PASSWORD,
    SAM_EMAIL,
    SAM_PASSWORD,
    captured_log_lines,
    make_owner,
)

LINK_IN_PAGE = re.compile(r"/join/([A-Za-z0-9_-]{43})")
OWNER_NOTE = "Made-up owner note"
SAM_NOTE = "Made-up Sam note"


class FirstSliceTests(TestCase):
    def test_a_second_person_goes_from_invite_to_a_private_note(self):
        with captured_log_lines() as log:
            self.run_the_slice()
        text = log.getvalue()
        for private in (SAM_EMAIL, MADE_UP_EMAIL, self.link, SAM_PASSWORD, SAM_NOTE):
            self.assertNotIn(private, text)

    def run_the_slice(self):
        make_owner()
        owner = TokenClient()
        self.assertRedirects(
            owner.post("/sign-in", {"password": OWNER_PASSWORD}), "/", fetch_redirect_response=False
        )
        owner.post("/", {"text": OWNER_NOTE})

        # W3: the owner invites B.
        page = owner.post("/invite", {"email": SAM_EMAIL}).content.decode()
        self.link = LINK_IN_PAGE.search(page).group(1)
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())

        # Before setting a password, B sees only the no-account page.
        sam = TokenClient(email=SAM_EMAIL)
        self.assertTemplateUsed(sam.get("/"), "web/no_account.html")

        # W4: B sets a password from the link.
        self.assertContains(sam.get(f"/join/{self.link}"), "Set a password for")
        saved = sam.post(
            f"/join/{self.link}", {"new_password": SAM_PASSWORD, "repeated": SAM_PASSWORD}
        )
        self.assertRedirects(saved, "/sign-in", fetch_redirect_response=False)

        # W2: B signs in as their own checked email.
        self.assertContains(sam.get("/sign-in"), "Signing in as")
        signed_in = sam.post("/sign-in", {"password": SAM_PASSWORD})
        self.assertRedirects(signed_in, "/", fetch_redirect_response=False)
        self.assertContains(sam.get("/"), "No notes yet.")

        # W5: B writes one note; it is B's alone.
        sam.post("/", {"text": SAM_NOTE})
        sam_account = Account.objects.get(email=SAM_EMAIL)
        self.assertEqual(Note.objects.get(text=SAM_NOTE).owner, sam_account)

        owner_list = owner.get("/").content.decode()
        sam_list = sam.get("/").content.decode()
        self.assertIn(OWNER_NOTE, owner_list)
        self.assertNotIn(SAM_NOTE, owner_list)
        self.assertIn(SAM_NOTE, sam_list)
        self.assertNotIn(OWNER_NOTE, sam_list)

    def test_a_note_with_a_bad_signature_is_refused(self):
        make_owner()
        forged = TokenClient(token=make_token(key=new_signing_key(), email=SAM_EMAIL))
        self.assertEqual(forged.get("/sign-in").status_code, 403)
        refused = TokenClient().get("/", headers={TOKEN_HEADER: make_token(key=new_signing_key())})
        self.assertEqual(refused.status_code, 403)

    def test_neither_persons_note_opens_for_the_other(self):
        self.run_the_slice()
        owner_note = Note.objects.get(text=OWNER_NOTE)
        sam_note = Note.objects.get(text=SAM_NOTE)
        sam = TokenClient(email=SAM_EMAIL)
        sam.post("/sign-in", {"password": SAM_PASSWORD})
        owner = TokenClient()
        owner.post("/sign-in", {"password": OWNER_PASSWORD})
        self.assertEqual(sam.get(f"/notes/{owner_note.pk}").status_code, 404)
        self.assertEqual(owner.get(f"/notes/{sam_note.pk}").status_code, 404)
