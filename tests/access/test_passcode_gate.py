"""LockGate on real requests (FR2.7, FR2.8, FR4.2 to FR4.6, FR6.2, FR6.3, ADR-007).

Lifted from the journal's `tests/u10_passcode_lock/test_gate.py` at `6ef01aa`. The
file mixed shared checks with the journal's pages, so the shared checks are written
again against the kit's example app: a made-up note on `/` takes the place of a
made-up entry on `/entries`, the script header is the kit's own (from its identity
file), and the list of views that work while locked is the kit's (the journal's own
scripts stay in the journal).
"""

from unittest.mock import patch

from django.contrib.sessions.models import Session
from django.db import DatabaseError
from django.test import TestCase
from django.urls import get_resolver

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.lockgate import is_exempt
from appkit.access.models import SessionLockState
from appkit.access.services import set_owner_password
from appkit.core.identity import identity
from kitdemo.models import Note
from tests.access.helpers import (
    NEW_PASSWORD,
    OTHER_PASSCODE,
    PASSCODE,
    WRONG_PASSCODE,
    TokenClient,
    clock_at,
    later,
    make_account,
    make_owner,
    owner_with_passcode,
    session_key,
    signed_in_as,
)
from tests.access.helpers import owner_signed_in_client as signed_in_client

SECRET_NOTE = "Made-up secret note"
SCRIPTED = {identity().script_header: "1"}
HOME = "/"

# Allowed while locked: everything public, plus these marked views (ADR-007).
EXPECTED_LOCK_EXEMPT = {
    "sign-in",
    "sign-out",
    "passcode",
    "passcode/forgot",
    "passcode/new",
    "passcode/status",
    "assets/app.css",
    "assets/icon.svg",
    "assets/icon.png",
    "manifest.webmanifest",
    "assets/phone-copy.js",
    "assets/passcode-idle.js",
    "assets/passcode-eye.js",
    # The invite link's set-password page, which needs no session and holds no
    # person's records.
    "join/<str:link>",
}


def _patterns():
    return get_resolver().url_patterns[0].url_patterns


class ExemptListTests(TestCase):
    def test_only_the_known_views_work_while_locked(self):
        exempt = {str(p.pattern) for p in _patterns() if is_exempt(p.callback)}
        self.assertEqual(exempt, EXPECTED_LOCK_EXEMPT)

    def test_the_example_apps_pages_are_not_exempt(self):
        callbacks = {p.name: p.callback for p in _patterns()}
        self.assertFalse(is_exempt(callbacks["note-list"]))
        self.assertFalse(is_exempt(callbacks["note-detail"]))


class LockedRequestTests(TestCase):
    def setUp(self):
        self.owner = owner_with_passcode()
        self.device = signed_in_client()
        self.device.post(HOME, {"text": SECRET_NOTE})

    def test_a_fresh_sign_in_is_unlocked(self):
        self.assertContains(self.device.get(HOME), SECRET_NOTE)

    def test_a_request_after_two_minutes_away_is_refused_with_no_record_text(self):
        """FR2.8's pass/fail test: the screen was never touched."""
        with clock_at(later(minutes=2, seconds=1)):
            response = self.device.get(HOME)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/passcode?next=%2F")
        self.assertNotIn(SECRET_NOTE, response.content.decode())

    def test_a_script_request_gets_423_and_locked(self):
        with clock_at(later(minutes=3)):
            response = self.device.get(HOME, headers=SCRIPTED)
        self.assertEqual(response.status_code, 423)
        self.assertEqual(response.json(), {"result": "locked"})
        self.assertNotIn(SECRET_NOTE, response.content.decode())

    def test_writes_are_refused_too(self):
        with clock_at(later(minutes=3)):
            response = self.device.post(HOME, {"text": "Made-up other note"}, headers=SCRIPTED)
        self.assertEqual(response.status_code, 423)
        self.assertEqual(Note.objects.filter(owner=self.owner).count(), 1)

    def test_a_record_page_is_refused_while_locked(self):
        note = Note.objects.get(owner=self.owner)
        with clock_at(later(minutes=3)):
            response = self.device.get(f"/notes/{note.pk}")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/passcode"))
        self.assertNotIn(SECRET_NOTE, response.content.decode())

    def test_requests_within_two_minutes_keep_it_unlocked(self):
        for minutes in (1, 2, 3, 4):
            with clock_at(later(minutes=minutes, seconds=-10 * minutes)):
                self.assertEqual(self.device.get(HOME).status_code, 200)

    def test_once_locked_it_stays_locked_until_unlocked(self):
        with clock_at(later(minutes=3)):
            self.device.get(HOME)
        with clock_at(later(minutes=3, seconds=10)):
            self.assertEqual(self.device.get(HOME).status_code, 302)

    def test_exempt_screens_still_work_while_locked(self):
        with clock_at(later(minutes=3)):
            self.assertEqual(self.device.get("/passcode").status_code, 200)
            self.assertEqual(self.device.get("/passcode/forgot").status_code, 200)
            self.assertEqual(self.device.get("/passcode/status").json(), {"locked": True})
            for asset in (
                "/assets/app.css",
                "/assets/phone-copy.js",
                "/assets/passcode-idle.js",
                "/manifest.webmanifest",
            ):
                with self.subTest(asset=asset):
                    self.assertEqual(self.device.get(asset).status_code, 200)

    def test_exempt_requests_do_not_refresh_the_clock(self):
        before = SessionLockState.objects.get().last_request_at
        with clock_at(later(minutes=1)):
            self.device.get("/assets/app.css")
            self.device.get("/passcode/status")
        self.assertEqual(SessionLockState.objects.get().last_request_at, before)

    def test_sign_out_still_works_while_locked_and_drops_the_state(self):
        with clock_at(later(minutes=3)):
            response = self.device.post("/sign-out")
        self.assertRedirects(response, "/sign-in", fetch_redirect_response=False)
        self.assertEqual(SessionLockState.objects.count(), 0)

    def test_the_right_passcode_unlocks_and_goes_back(self):
        with clock_at(later(minutes=3)):
            response = self.device.post("/passcode", {"passcode": PASSCODE, "next": HOME})
            self.assertRedirects(response, HOME, fetch_redirect_response=False)
            self.assertContains(self.device.get(HOME), SECRET_NOTE)

    def test_a_wrong_passcode_keeps_it_locked(self):
        with clock_at(later(minutes=3)):
            response = self.device.post("/passcode", {"passcode": WRONG_PASSCODE})
            self.assertContains(response, 'data-testid="passcode-error"')
            self.assertEqual(self.device.get(HOME).status_code, 302)

    def test_the_lock_check_fails_closed(self):
        with patch("appkit.access.lockgate.touch_if_unlocked", side_effect=DatabaseError):
            response = self.device.get(HOME)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/passcode"))

    def test_changing_the_password_locks_every_session(self):
        set_owner_password(NEW_PASSWORD)
        self.assertEqual(Session.objects.count(), 0)
        self.assertEqual(self.device.get(HOME).status_code, 302)
        self.assertTrue(self.device.get(HOME)["Location"].startswith("/sign-in"))


class TokenCheckFirstTests(TestCase):
    def test_the_cloudflare_check_still_refuses_first(self):
        owner_with_passcode()
        signed_in_client()
        no_token = TokenClient(token="made-up-not-a-token")
        for address in ("/passcode", "/passcode/status", HOME):
            with self.subTest(address=address):
                self.assertEqual(no_token.get(address).status_code, 403)

    def test_signed_out_visitors_get_sign_in_not_the_passcode(self):
        owner_with_passcode()
        visitor = TokenClient()
        for address in ("/passcode", "/passcode/forgot", "/passcode/new", HOME):
            with self.subTest(address=address):
                response = visitor.get(address)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith("/sign-in"))


class NoPasscodeTests(TestCase):
    def test_without_a_passcode_the_app_never_locks(self):
        make_owner()
        device = signed_in_client()
        with clock_at(later(minutes=30)):
            self.assertEqual(device.get(HOME).status_code, 200)
            self.assertEqual(device.get("/passcode/status").json(), {"locked": False})

    def test_the_passcode_screen_sends_them_on(self):
        make_owner()
        device = signed_in_client()
        self.assertRedirects(device.get("/passcode"), HOME, fetch_redirect_response=False)


class SessionsAreSeparateTests(TestCase):
    def test_unlocking_one_device_does_not_unlock_another(self):
        owner_with_passcode()
        phone = signed_in_client()
        laptop = signed_in_client()
        with clock_at(later(minutes=3)):
            phone.post("/passcode", {"passcode": PASSCODE})
            self.assertEqual(phone.get(HOME).status_code, 200)
            self.assertEqual(laptop.get(HOME).status_code, 302)

    def test_wrong_guesses_on_one_device_lock_the_passcode_on_all(self):
        owner_with_passcode()
        phone = signed_in_client()
        laptop = signed_in_client()
        with clock_at(later(minutes=3)):
            for _ in range(10):
                phone.post("/passcode", {"passcode": WRONG_PASSCODE})
            response = laptop.post("/passcode", {"passcode": PASSCODE})
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Passcode locked.", status_code=429)

    def test_an_unlocked_session_stays_unlocked_when_the_limit_is_reached(self):
        """ADR-005."""
        owner_with_passcode()
        phone = signed_in_client()
        laptop = signed_in_client()
        with clock_at(later(minutes=1)):
            for _ in range(10):
                phone.post(
                    "/passcode/change",
                    {
                        "current": WRONG_PASSCODE,
                        "new_passcode": OTHER_PASSCODE,
                        "repeated": OTHER_PASSCODE,
                    },
                )
            self.assertEqual(laptop.get(HOME).status_code, 200)


class TwoPeopleTests(TestCase):
    """FR6.2 and FR6.3, with two made-up people side by side."""

    def setUp(self):
        self.alex = make_account("made-up-alex")
        self.sam = make_account("made-up-sam")
        passcode_lock.set_passcode(self.alex, PASSCODE, PASSCODE)
        passcode_lock.set_passcode(self.sam, OTHER_PASSCODE, OTHER_PASSCODE)
        self.alex_device = signed_in_as(self.alex)
        self.sam_device = signed_in_as(self.sam)
        lockgate.mark_unlocked(session_key(self.alex_device), self.alex)
        self.alex_device.post(HOME, {"text": "Made-up Alex note"})

    def test_one_persons_passcode_cannot_unlock_the_others_session(self):
        response = self.sam_device.post("/passcode", {"passcode": PASSCODE})
        self.assertContains(response, 'data-testid="passcode-error"')
        response = self.sam_device.get(HOME)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("Made-up Alex note", response.content.decode())

    def test_each_unlocks_with_their_own_and_sees_only_their_own(self):
        self.sam_device.post("/passcode", {"passcode": OTHER_PASSCODE})
        sam_list = self.sam_device.get(HOME)
        self.assertEqual(sam_list.status_code, 200)
        self.assertNotContains(sam_list, "Made-up Alex note")

    def test_each_fails_and_locks_out_independently(self):
        for _ in range(10):
            self.sam_device.post("/passcode", {"passcode": WRONG_PASSCODE})
        self.assertTrue(passcode_lock.is_locked_out(self.sam.pk))
        self.assertFalse(passcode_lock.is_locked_out(self.alex.pk))
        with clock_at(later(minutes=3)):
            response = self.alex_device.post("/passcode", {"passcode": PASSCODE})
        self.assertEqual(response.status_code, 302)

    def test_turning_off_removes_only_that_persons_lock_rows(self):
        self.sam_device.post("/passcode", {"passcode": OTHER_PASSCODE})
        self.sam_device.post("/passcode/turn-off", {"current": OTHER_PASSCODE})
        self.assertFalse(passcode_lock.has_passcode(self.sam.pk))
        self.assertTrue(SessionLockState.objects.filter(account=self.alex).exists())
        self.assertFalse(SessionLockState.objects.filter(account=self.sam).exists())
