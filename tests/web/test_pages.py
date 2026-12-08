"""Signing in, saving and listing through the real pages (W2 to W5, BR1.1 to BR1.3).

Built on the journal's `tests/u1_first_slice/test_pages.py` at `6ef01aa`:

- `RefusedWithoutSessionTests` is written again against the kit's example app: its
  pages and a note save in place of the journal's entry pages and entry save;
- `SignInPageTests` is lifted with import-only changes, except that the start page a
  right password leads to is the example app's note list, checked by its note form;
- `SavingTests` and `ListTests` are written again with kitdemo notes for their shared
  checks (a save belongs to the signed-in account whatever the form says; the list
  shows only that account's records, newest first; an empty list says so). Their
  journal-only checks (the entry screen's wording, time display, the failed-save and
  failed-load messages and the entry form page) stay in the journal: the example app
  has no such screens.

Made-up people and notes only.
"""

from django.test import TestCase

from appkit.access.models import Account
from kitdemo.models import Note
from tests.access.helpers import (
    MADE_UP_EMAIL,
    OWNER_PASSWORD,
    TokenClient,
    make_account,
    make_owner,
)

SIGN_IN_FAILED = "That password didn't match. Try again."


class SignedInTestCase(TestCase):
    client_class = TokenClient

    def setUp(self):
        self.owner = make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})


class RefusedWithoutSessionTests(TestCase):
    """Written again against the example app's pages."""

    client_class = TokenClient

    def setUp(self):
        # The device's checked email has an account, but no session yet.
        self.owner = make_owner()

    def test_every_page_goes_to_sign_in(self):
        note = Note.objects.create(owner=self.owner, text="Made-up note")
        for address in ("/", f"/notes/{note.pk}", "/passcode/settings"):
            with self.subTest(address=address):
                response = self.client.get(address)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith("/sign-in"))

    def test_a_save_without_a_session_saves_nothing(self):
        response = self.client.post("/", {"text": "Made-up note"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/sign-in"))
        self.assertEqual(Note.objects.count(), 0)


class SignInPageTests(TestCase):
    client_class = TokenClient

    def test_the_page_asks_only_for_a_password(self):
        make_owner()
        response = self.client.get("/sign-in")
        self.assertContains(response, 'name="password"')
        self.assertNotContains(response, 'name="username"')

    def test_the_right_password_shows_the_start_page(self):
        make_owner()
        response = self.client.post("/sign-in", {"password": OWNER_PASSWORD}, follow=True)
        self.assertRedirects(response, "/")
        self.assertContains(response, 'data-testid="note-form"')

    def test_a_wrong_password_shows_only_the_failure_message(self):
        make_owner()
        response = self.client.post("/sign-in", {"password": "not-the-password"})
        self.assertContains(response, SIGN_IN_FAILED)

    def test_no_password_set_shows_the_identical_page(self):
        # The person's account exists, with no password ever set for it.
        owner = make_account("owner", email=MADE_UP_EMAIL)
        Account.objects.filter(pk=owner.pk).update(is_owner=True)
        no_password = self.client.post("/sign-in", {"password": "not-the-password"})
        make_owner()
        wrong_password = self.client_class().post("/sign-in", {"password": "not-the-password"})
        self.assertEqual(
            self.strip_token(no_password.content), self.strip_token(wrong_password.content)
        )

    def test_a_blank_password_shows_the_same_message(self):
        make_owner()
        response = self.client.post("/sign-in", {"password": ""})
        self.assertContains(response, SIGN_IN_FAILED)

    def test_a_signed_in_visit_goes_to_the_start_page(self):
        make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})
        self.assertRedirects(self.client.get("/sign-in"), "/")

    @staticmethod
    def strip_token(content):
        lines = content.decode().splitlines()
        return [line for line in lines if "csrfmiddlewaretoken" not in line]


class SavingTests(SignedInTestCase):
    """Written again with kitdemo notes."""

    def test_a_saved_note_shows_in_the_list(self):
        response = self.client.post("/", {"text": "Made-up cafe"}, follow=True)
        self.assertRedirects(response, "/")
        self.assertContains(response, "Made-up cafe")
        self.assertEqual(Note.objects.get().owner_id, self.owner.pk)

    def test_the_note_belongs_to_the_session_account(self):
        other = make_account("made-up-sam")
        self.client.post(
            "/", {"text": "Made-up cafe", "owner": str(other.pk), "owner_id": str(other.pk)}
        )
        self.assertEqual(Note.objects.get().owner_id, self.owner.pk)


class ListTests(SignedInTestCase):
    """Written again with kitdemo notes."""

    def test_the_empty_list_says_so_and_offers_the_form(self):
        response = self.client.get("/")
        self.assertContains(response, "No notes yet.")
        self.assertContains(response, 'data-testid="note-form"')

    def test_the_list_shows_newest_first(self):
        Note.objects.create(owner=self.owner, text="Older")
        Note.objects.create(owner=self.owner, text="Newer")
        content = self.client.get("/").content.decode()
        self.assertLess(content.index("Newer"), content.index("Older"))

    def test_the_list_shows_only_this_accounts_notes(self):
        other = make_account("made-up-sam")
        Note.objects.create(owner=other, text="Sam's secret place")
        self.assertNotContains(self.client.get("/"), "secret place")
