"""Forged forms, the HTTPS header, security headers and privacy (BR1.8, BR4.3, BR4.4, NFR3.1).

Lifted from the journal's `tests/u1_first_slice/test_protections.py` at `6ef01aa`:
the shared parts only. Written again for the kit: the form behind sign-in is the
made-up `kitdemo` note form in place of the journal's entry form, and the made-up words
go in a note. Kept in the journal: the entry form's failed save and crash (they need
the journal's save service and log events), and the content policy lines for its
manifest and requests on its entry pages, which the header sweep in
`tests/web/test_shared_behaviour.py` already checks on every kit route.
"""

import re

from django.test import TestCase, override_settings

from appkit.testing.people import TokenClient
from kitdemo.models import Note
from tests.access.helpers import (
    OWNER_PASSWORD,
    PAGE_CODE,
    SITE_HOST,
    SITE_ORIGIN,
    captured_log_lines,
    make_owner,
)

PRIVATE_TEXT = "Made-up private words"


def tunnel_client():
    """A client arriving the way the tunnel sends requests, with Cloudflare's token."""
    return TokenClient(
        enforce_csrf_checks=True,
        headers={"host": SITE_HOST, "x-forwarded-proto": "https"},
    )


def page_token(client, address):
    client.get(address)
    return client.cookies["csrftoken"].value


class ForgedFormTests(TestCase):
    def setUp(self):
        make_owner()

    def test_a_form_with_no_token_is_refused_and_changes_nothing(self):
        client = tunnel_client()
        response = client.post(
            "/sign-in", {"password": OWNER_PASSWORD}, headers={"origin": SITE_ORIGIN}
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, "CSRF", status_code=403)
        self.assertNotIn("sessionid", client.cookies)

    def test_a_form_from_a_different_origin_is_refused(self):
        client = tunnel_client()
        token = page_token(client, "/sign-in")
        response = client.post(
            "/sign-in",
            {"password": OWNER_PASSWORD, "csrfmiddlewaretoken": token},
            headers={"origin": "https://elsewhere.example.invalid"},
        )
        self.assertEqual(response.status_code, 403)

    def test_a_forged_save_is_refused_and_saves_nothing(self):
        client = tunnel_client()
        self.sign_in(client)
        response = client.post("/", {"text": PRIVATE_TEXT}, headers={"origin": SITE_ORIGIN})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Note.objects.count(), 0)

    def test_behind_the_tunnel_a_real_form_works_and_cookies_are_https_only(self):
        client = tunnel_client()
        response = self.sign_in(client)
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        session_cookie = client.cookies["sessionid"]
        self.assertTrue(session_cookie["secure"])
        self.assertTrue(session_cookie["httponly"])
        self.assertEqual(session_cookie["samesite"], "Lax")
        self.assertTrue(client.cookies["csrftoken"]["secure"])

        token = page_token(client, "/")
        response = client.post(
            "/",
            {"text": PRIVATE_TEXT, "csrfmiddlewaretoken": token},
            headers={"origin": SITE_ORIGIN},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Note.objects.count(), 1)

    @staticmethod
    def sign_in(client):
        token = page_token(client, "/sign-in")
        return client.post(
            "/sign-in",
            {"password": OWNER_PASSWORD, "csrfmiddlewaretoken": token},
            headers={"origin": SITE_ORIGIN},
        )


class HttpsHeaderTests(TestCase):
    client_class = TokenClient

    def test_the_header_counts_in_laptop_mode(self):
        response = self.client.get("/sign-in", headers={"x-forwarded-proto": "https"})
        self.assertTrue(response.wsgi_request.is_secure())

    @override_settings(SECURE_PROXY_SSL_HEADER=None)
    def test_the_header_is_ignored_in_development_mode(self):
        response = self.client.get("/sign-in", headers={"x-forwarded-proto": "https"})
        self.assertFalse(response.wsgi_request.is_secure())


class SecurityHeaderTests(TestCase):
    client_class = TokenClient

    def setUp(self):
        make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})

    def assert_protected(self, response):
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        policy = response["Content-Security-Policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertIn("connect-src 'self'", policy)
        self.assertIn("manifest-src 'self'", policy)

    def test_every_page_is_protected(self):
        for address in ("/", "/passcode/settings", "/assets/phone-copy.js"):
            with self.subTest(address=address):
                self.assert_protected(self.client.get(address))

    def test_the_sign_in_page_is_protected(self):
        self.assert_protected(self.client_class().get("/sign-in"))

    def test_a_refused_form_is_protected(self):
        self.assert_protected(self.client.post("/", {"text": ""}))

    def test_an_error_page_is_protected(self):
        self.assert_protected(self.client.get("/no-such-page"))

    def test_pages_load_nothing_from_outside(self):
        self.client.post("/", {"text": PRIVATE_TEXT})
        note = Note.objects.get()
        outside_address = re.compile(r"""(?:src|href|action)=["'](?:https?:)?//""")
        for address in ("/", f"/notes/{note.pk}", "/passcode/settings", "/invite"):
            with self.subTest(address=address):
                content = self.client.get(address).content.decode()
                self.assertIsNone(outside_address.search(content))


class PrivacyTests(TestCase):
    client_class = TokenClient

    def setUp(self):
        make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})

    def assert_clean_title_and_address(self, response):
        title = re.search(r"<title>(.*?)</title>", response.content.decode(), re.DOTALL)
        self.assertNotIn(PRIVATE_TEXT, title[1])
        self.assertNotIn("Made-up", response.request["PATH_INFO"])
        self.assertNotIn("Made-up", response.request.get("QUERY_STRING", ""))

    def test_a_saved_note_keeps_its_text_out_of_the_title_and_address(self):
        response = self.client.post("/", {"text": PRIVATE_TEXT}, follow=True)
        self.assertContains(response, PRIVATE_TEXT)
        self.assert_clean_title_and_address(response)

    def test_a_refused_form_keeps_its_text_out_of_the_title(self):
        response = self.client.post("/", {"text": PRIVATE_TEXT * 100})
        self.assert_clean_title_and_address(response)

    def test_a_not_found_page_does_not_repeat_the_address(self):
        response = self.client.get(f"/{PAGE_CODE}")
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "alert", status_code=404)

    def test_a_wrong_password_is_never_logged(self):
        with captured_log_lines() as log:
            self.client_class().post("/sign-in", {"password": "made-up-wrong-guess"})
        self.assertIn("sign_in_failed", log.getvalue())
        self.assertNotIn("made-up-wrong-guess", log.getvalue())
