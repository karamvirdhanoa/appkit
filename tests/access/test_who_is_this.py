"""Who is this: Cloudflare's checked email, in every mode, and the account it names
(BR1.1-BR1.3, BR1.5, NFR2.1, NFR2.2, NFR6.1, contract C4).

Made-up notes signed with made-up keys, and made-up people only.

Lifted from the journal's `tests/mt1_first_slice/test_identity.py` at `6ef01aa`.
Written again for the kit: the pages walked are the shared ones and the made-up
`kitdemo` notes in place of the journal's entry pages, the no-account page is the
kit's general `web/no_account.html` (an app may name its own, as the journal does with
its no-journal page), and the script header is the kit's test identity's.
"""

from datetime import timedelta

from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from appkit.access.models import Account, Invite
from appkit.access.services import ACCOUNT_SESSION_KEY
from appkit.core.identity import identity
from appkit.testing.cloudflare import MADE_UP_EMAIL, TOKEN_HEADER, make_token, new_signing_key
from appkit.testing.people import TokenClient
from tests.access.helpers import (
    SAM_EMAIL,
    captured_log_lines,
    make_account,
    make_owner,
    signed_in_client,
)

SCRIPTED = {identity().script_header: "1"}
NOBODY = "made-up-nobody@example.invalid"
NO_ACCOUNT_PAGE = "web/no_account.html"


def client_with_token(token):
    return TokenClient(token=token)


class CheckedEmailTests(TestCase):
    def setUp(self):
        self.owner = make_owner()

    def test_a_good_note_hands_on_its_email(self):
        response = TokenClient().get("/sign-in")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.checked_email, MADE_UP_EMAIL)
        self.assertEqual(response.wsgi_request.checked_account, self.owner)

    def test_capital_letters_and_spaces_are_ignored(self):
        response = TokenClient(email="  Made-Up-Person@Example.INVALID ").get("/sign-in")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.checked_email, MADE_UP_EMAIL)
        self.assertTemplateUsed(response, "web/sign_in.html")

    def test_every_bad_note_is_refused_before_any_page(self):
        now = int(timezone.now().timestamp())
        bad_notes = {
            "missing": "",
            "expired": make_token(iat=now - 7200, nbf=now - 7200, exp=now - 3600),
            "wrong_audience": make_token(aud=["made-up-other-audience"]),
            "wrong_issuer": make_token(iss="https://made-up-other.cloudflareaccess.com"),
            "bad_signature": make_token(key=new_signing_key()),
            "unknown_key": make_token(key_id="made-up-unknown-key"),
        }
        for reason, token in bad_notes.items():
            with self.subTest(reason=reason):
                client = TokenClient()
                client.defaults.pop("HTTP_" + TOKEN_HEADER.upper().replace("-", "_"))
                headers = {TOKEN_HEADER: token} if token else {}
                with captured_log_lines() as log:
                    response = client.get("/sign-in", headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.content, b"Forbidden")
                self.assertIn(f"token_refused reason={reason}", log.getvalue())

    def test_a_note_without_an_email_is_refused_and_logged_by_reason_only(self):
        for email in (None, "", "   ", 42):
            with self.subTest(email=email):
                with captured_log_lines() as log:
                    response = client_with_token(make_token(email=email)).get("/sign-in")
                self.assertEqual(response.status_code, 403)
                self.assertIn("token_refused reason=no_email", log.getvalue())

    @override_settings(IS_DEVELOPMENT=True)
    def test_development_mode_checks_the_note_too(self):
        self.assertEqual(Client().get("/sign-in").status_code, 403)
        refused = client_with_token(make_token(key=new_signing_key())).get("/sign-in")
        self.assertEqual(refused.status_code, 403)
        good = TokenClient().get("/sign-in")
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.wsgi_request.checked_email, MADE_UP_EMAIL)


class TypedEmailIgnoredTests(TestCase):
    def test_a_form_field_cookie_or_header_naming_another_email_is_ignored(self):
        make_owner()
        sam = make_account("made-up-sam")
        device = TokenClient(email=NOBODY, headers={"X-Email": SAM_EMAIL})
        device.cookies["email"] = SAM_EMAIL
        response = device.post(f"/sign-in?email={SAM_EMAIL}", {"password": "x", "email": SAM_EMAIL})
        self.assertContains(response, "There's no account for")
        self.assertIsNone(response.wsgi_request.checked_account)
        self.assertNotIn(ACCOUNT_SESSION_KEY, device.session)
        self.assertFalse(Account.objects.get(pk=sam.pk).has_usable_password())


class NoAccountTests(TestCase):
    def test_someone_without_an_account_sees_only_the_no_account_page(self):
        make_owner()
        device = TokenClient(email=NOBODY)
        for address in ("/", "/sign-in", "/notes/1", "/passcode/settings", "/invite"):
            with self.subTest(address=address):
                response = device.get(address)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, NO_ACCOUNT_PAGE)
                self.assertContains(response, NOBODY)
                self.assertNotContains(response, "<form")
        self.assertNotIn("sessionid", device.cookies)

    def test_a_person_with_a_waiting_invite_still_sees_the_no_account_page(self):
        now = timezone.now()
        Invite.objects.create(email=NOBODY, link_hash="b" * 64, expires_at=now + timedelta(hours=1))
        response = TokenClient(email=NOBODY).get("/")
        self.assertTemplateUsed(response, NO_ACCOUNT_PAGE)

    def test_a_blank_email_account_can_never_be_reached(self):
        make_account("owner-before-update", email="")
        response = TokenClient(email=NOBODY).post("/sign-in", {"password": "x"})
        self.assertTemplateUsed(response, NO_ACCOUNT_PAGE)

    def test_a_save_from_the_phone_script_gets_the_signed_out_reply(self):
        response = TokenClient(email=NOBODY).post("/", {"text": "x"}, headers=SCRIPTED)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"result": "signed-out"})

    def test_the_open_files_need_no_account(self):
        device = TokenClient(email=NOBODY)
        for address in ("/assets/app.css", "/assets/phone-copy.js", "/manifest.webmanifest"):
            with self.subTest(address=address):
                self.assertEqual(device.get(address).status_code, 200)

    def test_the_no_account_event_is_logged_without_the_email(self):
        with captured_log_lines() as log:
            TokenClient(email=NOBODY).get("/")
        self.assertIn("event=no_journal_for_email", log.getvalue())
        self.assertNotIn(NOBODY, log.getvalue())


class SessionMatchTests(TestCase):
    def test_a_session_for_a_different_account_is_ended(self):
        alex = make_account("made-up-alex")
        sam = make_account("made-up-sam")
        device = signed_in_client(alex)
        self.assertEqual(device.get("/").status_code, 200)

        device.use_email(sam.email)
        response = device.get("/notes/1")
        self.assertRedirects(response, "/sign-in?next=/notes/1", fetch_redirect_response=False)
        self.assertNotIn(ACCOUNT_SESSION_KEY, device.session)

    def test_working_out_who_someone_is_costs_one_lookup(self):
        device = signed_in_client(make_account("made-up-alex"))
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(device.get("/").status_code, 200)
        by_email = [
            query["sql"]
            for query in queries.captured_queries
            if 'FROM "access_account"' in query["sql"] and '"email" =' in query["sql"]
        ]
        self.assertEqual(len(by_email), 1)
