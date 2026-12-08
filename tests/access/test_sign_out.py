"""Signing out (US1.3, W5, BR7.1, BR7.2, NFR5.3).

Lifted from the journal's `tests/u2_secure_access/test_sign_out.py` at `6ef01aa`, with
import-only changes. The journal's pages (`/entries`, `/entries/new`) are the kit's
example app's home page and the shared passcode settings page.
"""

from django.contrib.sessions.models import Session
from django.test import TestCase

from tests.access.helpers import OWNER_PASSWORD, SITE_HOST, SITE_ORIGIN, TokenClient, make_owner

SIGNED_IN_PAGES = ("/", "/passcode/settings")
HOME = "/"


class SignOutTests(TestCase):
    client_class = TokenClient

    def setUp(self):
        make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})

    def test_sign_out_ends_the_session_and_shows_sign_in(self):
        response = self.client.post("/sign-out", follow=True)
        self.assertRedirects(response, "/sign-in")
        self.assertContains(response, 'data-testid="sign-in-form"')
        self.assertEqual(Session.objects.count(), 0)

    def test_a_signed_in_page_afterwards_shows_sign_in(self):
        self.client.post("/sign-out")
        for address in SIGNED_IN_PAGES:
            with self.subTest(address=address):
                response = self.client.get(address)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith("/sign-in"))

    def test_signing_out_twice_shows_sign_in_again(self):
        self.client.post("/sign-out")
        response = self.client.post("/sign-out", follow=True)
        self.assertRedirects(response, "/sign-in")

    def test_other_devices_stay_signed_in(self):
        other_device = TokenClient()
        other_device.post("/sign-in", {"password": OWNER_PASSWORD})
        self.client.post("/sign-out")
        self.assertEqual(other_device.get(HOME).status_code, 200)

    def test_sign_out_must_be_a_form_post(self):
        self.assertEqual(self.client.get("/sign-out").status_code, 405)
        self.assertEqual(self.client.get(HOME).status_code, 200)

    def test_signed_in_pages_are_never_stored_by_the_browser(self):
        for address in SIGNED_IN_PAGES:
            with self.subTest(address=address):
                self.assertEqual(self.client.get(address)["Cache-Control"], "no-store")

    def test_the_start_screen_has_a_protected_sign_out_button(self):
        content = self.client.get(HOME).content.decode()
        self.assertIn('action="/sign-out"', content)
        self.assertIn('data-testid="start-sign-out-button"', content)
        self.assertIn("csrfmiddlewaretoken", content)


class ForgedSignOutTests(TestCase):
    def setUp(self):
        make_owner()
        self.client = TokenClient(
            enforce_csrf_checks=True,
            headers={"host": SITE_HOST, "x-forwarded-proto": "https"},
        )
        self.client.get("/sign-in")
        token = self.client.cookies["csrftoken"].value
        self.client.post(
            "/sign-in",
            {"password": OWNER_PASSWORD, "csrfmiddlewaretoken": token},
            headers={"origin": SITE_ORIGIN},
        )

    def test_a_forged_sign_out_is_refused_and_keeps_the_session(self):
        response = self.client.post("/sign-out", headers={"origin": "https://elsewhere.invalid"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(HOME).status_code, 200)

    def test_a_real_sign_out_form_works(self):
        token = self.client.cookies["csrftoken"].value
        response = self.client.post(
            "/sign-out", {"csrfmiddlewaretoken": token}, headers={"origin": SITE_ORIGIN}
        )
        self.assertRedirects(response, "/sign-in", fetch_redirect_response=False)
        self.assertEqual(Session.objects.count(), 0)
