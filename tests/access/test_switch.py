"""The "same person?" check on a shared phone (US3.4; BR1.1-BR1.4; NFR1.1, NFR2.1,
NFR2.2, NFR2.5, NFR3.1, NFR6.1; contract C4).

Two made-up people, sam and alex, on one browser: when Cloudflare's checked email
changes from sam's to alex's, sam's session ends with its passcode lock state,
and the request goes on with no one signed in. Made-up data only.

Lifted from the journal's `tests/mt4_shared_phone/test_switch.py` at `6ef01aa`. Written
again against the kit's example app where it used journal pages: the page a person
reads is one of sam's kitdemo notes (`/notes/<number>`) in place of `/entries`, a
scripted save posts a note to the note list in place of an entry, and the "No journal
yet" page is the kit's general no-account page. The middleware names carry the kit's
`appkit.` paths. Every check itself is unchanged.
"""

from unittest.mock import patch

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import DatabaseError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.middleware import PREVIOUS_PERSON_KEY
from appkit.access.models import SessionLockState
from appkit.access.services import ACCOUNT_SESSION_KEY
from kitdemo.models import Note
from tests.access.helpers import TokenClient, captured_log_lines, signed_in_client
from tests.web.test_shared_phone_screens import (
    NOBODY,
    SCRIPTED,
    WIPE_ALL,
    sam_and_alex,
    switched_device,
)

MADE_UP_PASSCODE = "246810"
NO_ACCOUNT = "No account yet"


class SwitchTestCase(TestCase):
    def setUp(self):
        self.sam, self.alex = sam_and_alex()
        self.page = f"/notes/{Note.objects.create(owner=self.sam, text='Made-up note').pk}"

    def sign_in_after(self, response):
        self.assertRedirects(response, f"/sign-in?next={self.page}", fetch_redirect_response=False)


class SwitchTests(SwitchTestCase):
    def test_alex_s_email_on_sam_s_session_ends_it_and_shows_alex_s_sign_in(self):
        device = signed_in_client(self.sam)
        self.assertEqual(device.get(self.page).status_code, 200)

        device.use_email(self.alex.email)
        self.sign_in_after(device.get(self.page))
        self.assertNotIn(ACCOUNT_SESSION_KEY, device.session)
        self.assertIs(device.session.get(PREVIOUS_PERSON_KEY), True)
        page = device.get("/sign-in")
        self.assertContains(page, self.alex.email)
        self.assertNotContains(page, self.sam.email)

    def test_sam_s_old_session_can_no_longer_read_even_with_sam_s_email(self):
        device = switched_device(self.sam, self.alex.email)
        old_cookie = device.cookies[settings.SESSION_COOKIE_NAME].value
        device.get("/")
        device.use_email(self.sam.email)
        device.cookies[settings.SESSION_COOKIE_NAME] = old_cookie
        self.sign_in_after(device.get(self.page))
        self.assertFalse(Session.objects.filter(session_key=old_cookie).exists())

    def test_the_old_session_s_lock_state_row_is_removed(self):
        passcode_lock.set_passcode(self.sam, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
        device = signed_in_client(self.sam)
        old_key = device.session.session_key
        lockgate.mark_unlocked(old_key, self.sam)
        # alex's own row, on alex's own device, is left alone.
        alex_device = signed_in_client(self.alex)
        lockgate.mark_unlocked(alex_device.session.session_key, self.alex)

        device.use_email(self.alex.email)
        device.get(self.page)
        self.assertFalse(SessionLockState.objects.filter(session_key=old_key).exists())
        self.assertTrue(SessionLockState.objects.filter(account=self.alex).exists())

    def test_a_switch_to_an_email_with_no_account_shows_no_account_and_starts_no_session(self):
        device = switched_device(self.sam, NOBODY)
        response = device.get(self.page)
        self.assertContains(response, NO_ACCOUNT)
        self.assertContains(response, WIPE_ALL)
        self.assertNotIn(ACCOUNT_SESSION_KEY, device.session)
        self.assertNotIn(PREVIOUS_PERSON_KEY, device.session)
        self.assertEqual(Session.objects.count(), 0)

    def test_the_no_account_page_without_a_switch_has_no_wipe_all(self):
        response = TokenClient(email=NOBODY).get("/")
        self.assertContains(response, NO_ACCOUNT)
        self.assertNotContains(response, WIPE_ALL)

    def test_a_scripted_save_during_a_switch_saves_nothing_and_gets_signed_out(self):
        for to_email in (self.alex.email, NOBODY):
            with self.subTest(to_email=to_email):
                device = switched_device(self.sam, to_email)
                response = device.post("/", {"text": "Made-up save"}, headers=SCRIPTED)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json(), {"result": "signed-out"})
                self.assertFalse(Note.objects.filter(text="Made-up save").exists())

    def test_a_second_request_after_the_switch_is_harmless(self):
        passcode_lock.set_passcode(self.sam, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
        first = signed_in_client(self.sam)
        lockgate.mark_unlocked(first.session.session_key, self.sam)
        old_cookie = first.cookies[settings.SESSION_COOKIE_NAME].value
        # A second request from the same browser, sent before the first's reply came back.
        second = TokenClient(email=self.alex.email)
        second.cookies[settings.SESSION_COOKIE_NAME] = old_cookie
        first.use_email(self.alex.email)

        with captured_log_lines() as log:
            self.assertEqual(first.get(self.page).status_code, 302)
            response = second.get(self.page)
        self.sign_in_after(response)
        self.assertEqual(SessionLockState.objects.count(), 0)
        self.assertEqual(log.getvalue().count("event=session_switched"), 1)
        self.assertNotIn("request_failed", log.getvalue())

    def test_a_database_error_in_the_cleanup_still_ends_the_session(self):
        device = switched_device(self.sam, self.alex.email)
        with (
            patch("appkit.access.lockgate.forget_session", side_effect=DatabaseError("made-up")),
            captured_log_lines() as log,
        ):
            response = device.get(self.page)
        self.sign_in_after(response)
        self.assertNotIn(ACCOUNT_SESSION_KEY, device.session)
        self.assertIn("event=session_switch_cleanup_failed kind=DatabaseError", log.getvalue())
        self.assertIn("event=session_switched", log.getvalue())


class OrderTests(SwitchTestCase):
    def test_the_check_sits_before_the_session_end_sign_in_and_passcode_checks(self):
        chain = settings.MIDDLEWARE
        who = chain.index("appkit.access.middleware.WhoIsThisMiddleware")
        self.assertLess(chain.index("django.contrib.auth.middleware.AuthenticationMiddleware"), who)
        for later in (
            "appkit.access.middleware.SessionEndMiddleware",
            "appkit.web.middleware.SignInRequiredMiddleware",
            "appkit.access.lockgate.LockGateMiddleware",
        ):
            with self.subTest(later=later):
                self.assertLess(who, chain.index(later))

    def test_a_switch_is_caught_before_the_passcode_gate(self):
        passcode_lock.set_passcode(self.sam, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
        device = signed_in_client(self.sam)
        # sam's session is locked: sam alone would be sent to the passcode screen.
        self.assertRedirects(
            device.get(self.page),
            f"/passcode?next={self.page.replace('/', '%2F')}",
            fetch_redirect_response=False,
        )
        device.use_email(self.alex.email)
        self.sign_in_after(device.get(self.page))

    def test_a_scripted_request_after_a_switch_gets_signed_out_not_locked(self):
        passcode_lock.set_passcode(self.sam, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
        device = switched_device(self.sam, self.alex.email)
        response = device.post("/", {"text": "Made-up save"}, headers=SCRIPTED)
        self.assertEqual(response.status_code, 401)


class CostAndLogTests(SwitchTestCase):
    def test_an_ordinary_request_adds_no_query(self):
        device = signed_in_client(self.sam)
        device.get(self.page)
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(device.get(self.page).status_code, 200)
        sql = [query["sql"] for query in queries.captured_queries]
        by_email = [s for s in sql if 'FROM "access_account"' in s and '"email" =' in s]
        self.assertEqual(len(by_email), 1)
        self.assertFalse([s for s in sql if "sessionlockstate" in s.lower() and "DELETE" in s])

    def test_log_lines_name_no_one(self):
        device = switched_device(self.sam, self.alex.email)
        with captured_log_lines() as log:
            device.get(self.page)
            device.get("/sign-in")
            switched_device(self.alex, NOBODY).get("/")
        text = log.getvalue()
        self.assertIn("INFO event=session_switched\n", text)
        for secret in (
            self.sam.email,
            self.alex.email,
            NOBODY,
            "made-up-sam",
            "made-up-alex",
            str(self.sam.pk),
            str(self.alex.pk),
        ):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, text)
