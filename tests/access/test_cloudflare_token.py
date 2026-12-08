"""The Cloudflare token check on every request (US1.1, W3, BR5.1 to BR5.5, NFR1.4 to NFR1.6).

Tokens are signed with a throwaway key made for this test run.

Lifted from the journal's `tests/u2_secure_access/test_cloudflare_token.py` at
`6ef01aa`, with import-only changes. The journal's own pages (`/entries`,
`/entries/new`) are the kit's example app's pages (`/`, `/notes/1`).
"""

import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.test import Client, TestCase, override_settings

from appkit.access.middleware import CloudflareTokenMiddleware
from appkit.testing.cloudflare import make_token, new_signing_key, write_key_file
from tests.access.helpers import OWNER_PASSWORD, TokenClient, captured_log_lines, make_owner

SIGN_IN = "/sign-in"
SIGNED_IN_PAGES = ("/", "/notes/1")


class TokenCheckTestCase(TestCase):
    def get_with(self, token, address=SIGN_IN):
        client = Client() if token is None else TokenClient(token=token)
        with captured_log_lines() as log:
            response = client.get(address)
        return response, log.getvalue()

    def assert_refused(self, token, reason):
        response, log = self.get_with(token)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.content, b"Forbidden")
        self.assertTrue(response["Content-Type"].startswith("text/plain"))
        self.assertIn(f"event=token_refused reason={reason}", log)
        return response


class AcceptedTokenTests(TokenCheckTestCase):
    def test_a_valid_token_reaches_the_sign_in_screen(self):
        make_owner()
        response, _ = self.get_with(make_token())
        self.assertContains(response, 'data-testid="sign-in-form"')

    def test_a_token_expired_within_the_clock_allowance_is_accepted(self):
        response, _ = self.get_with(make_token(exp=int(time.time()) - 30))
        self.assertEqual(response.status_code, 200)

    def test_a_valid_token_alone_never_opens_the_app(self):
        make_owner()
        for address in SIGNED_IN_PAGES:
            with self.subTest(address=address):
                response, _ = self.get_with(make_token(), address)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(SIGN_IN))

    def test_a_valid_token_and_the_app_login_together_open_the_app(self):
        make_owner()
        client = TokenClient()
        client.post(SIGN_IN, {"password": OWNER_PASSWORD})
        self.assertEqual(client.get("/").status_code, 200)


class RefusedTokenTests(TokenCheckTestCase):
    def test_no_token_is_refused_with_nothing_of_the_app(self):
        response = self.assert_refused(None, "missing")
        self.assertNotIn(b"Sign in", response.content)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_a_token_signed_by_another_key_is_refused(self):
        self.assert_refused(make_token(key=new_signing_key()), "bad_signature")

    def test_an_expired_token_is_refused(self):
        self.assert_refused(make_token(exp=int(time.time()) - 120), "expired")

    def test_a_token_for_another_application_is_refused(self):
        self.assert_refused(make_token(aud=["made-up-other-app"]), "wrong_audience")

    def test_a_token_from_another_team_is_refused(self):
        other_team = "https://made-up-other.cloudflareaccess.com"
        self.assert_refused(make_token(iss=other_team), "wrong_issuer")

    def test_an_unknown_or_missing_key_id_is_refused(self):
        for key_id in ("made-up-unknown-key", None):
            with self.subTest(key_id=key_id):
                self.assert_refused(make_token(key_id=key_id), "unknown_key")

    def test_an_unsigned_token_is_refused(self):
        self.assert_refused(make_token(key=None, algorithm="none"), "wrong_algorithm")

    def test_a_token_using_another_algorithm_is_refused(self):
        token = make_token(key="made-up-shared-secret-of-32-bytes!", algorithm="HS256")
        self.assert_refused(token, "wrong_algorithm")

    def test_a_token_missing_a_required_claim_is_refused(self):
        for claim in ("exp", "iat"):
            with self.subTest(claim=claim):
                self.assert_refused(make_token(**{claim: None}), "missing_claim")

    def test_something_that_isnt_a_token_is_refused(self):
        self.assert_refused("made-up.not-a.token", "bad_token")

    def test_a_refused_request_reaches_no_page_even_with_a_session(self):
        make_owner()
        client = TokenClient()
        client.post(SIGN_IN, {"password": OWNER_PASSWORD})
        session_cookie = client.cookies["sessionid"].value
        no_token_client = Client()
        no_token_client.cookies["sessionid"] = session_cookie
        self.assertEqual(no_token_client.get("/").status_code, 403)


class UnusableKeysTests(TokenCheckTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cf-keys.json"

    def assert_keys_unusable(self, reason):
        with override_settings(CF_KEYS_FILE=str(self.path)):
            response, log = self.get_with(make_token())
        self.assertEqual(response.status_code, 403)
        self.assertIn(f"event=keys_unusable reason={reason}", log)

    def test_missing_keys_mean_refusal(self):
        self.assert_keys_unusable("missing")

    def test_keys_14_days_old_mean_refusal(self):
        write_key_file(self.path, fetched_at=datetime.now(UTC) - timedelta(days=14))
        self.assert_keys_unusable("out_of_date")


class RunModeTests(TestCase):
    def test_development_mode_keeps_the_check_too(self):
        """Changed by multi-tenancy (FR9.1, AC7.1.1): there is no development skip."""
        with override_settings(IS_DEVELOPMENT=True):
            self.assertIsNotNone(CloudflareTokenMiddleware(lambda request: None).key_file)
            response = Client().get(SIGN_IN)
        self.assertEqual(response.status_code, 403)

    def test_any_other_mode_keeps_the_check(self):
        self.assertIsNotNone(CloudflareTokenMiddleware(lambda request: None).key_file)
        self.assertEqual(Client().get(SIGN_IN).status_code, 403)
