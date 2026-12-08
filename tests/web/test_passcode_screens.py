"""The passcode screens (FR1, FR2.4 to FR2.6, FR3.2, FR3.3a, FR5, NFR2, NFR6, NFR7).

Lifted from the journal's `tests/u10_passcode_lock/test_screens.py` at `6ef01aa`, with
import-only changes, except that the journal's signed-in pages (`/entries` and the
start page `/`) are the kit's example app's note list (`/`), which carries the shared
Start menu. `test_journal_pages_without_a_passcode_load_no_idle_cover` is written
again as `test_app_pages_without_a_passcode_load_no_idle_cover`, on the note list.
"""

from django.test import TestCase

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.models import Passcode, SessionLockState
from tests.access.helpers import (
    NEW_PASSCODE,
    OTHER_PASSCODE,
    OWNER_PASSWORD,
    PASSCODE,
    WRONG_PASSCODE,
    captured_log_lines,
    clock_at,
    later,
    make_owner,
    owner_signed_in_client,
    owner_with_passcode,
    session_key,
)

HOME = "/"
WRONG_PASSWORD = "made-up-wrong-password"


def signed_in_client(client=None):
    """The owner's device, signed in with the password (the journal helper's name)."""
    return owner_signed_in_client(client)


def locked_device():
    """The owner's device, with a passcode and the session locked."""
    owner = owner_with_passcode()
    device = signed_in_client()
    SessionLockState.objects.filter(session_key=session_key(device)).update(unlocked_at=None)
    return owner, device


class PasscodeScreenTests(TestCase):
    def test_the_field_is_labelled_and_opens_the_number_keyboard(self):
        _, device = locked_device()
        response = device.get("/passcode")
        self.assertContains(
            response, '<label for="id_passcode">Enter your passcode</label>', html=True
        )
        self.assertContains(response, 'inputmode="numeric"')
        self.assertContains(response, 'type="password"')
        self.assertContains(response, 'maxlength="6"')
        self.assertContains(response, 'aria-describedby="passcode-hint"')
        self.assertContains(response, "Forgot it? Sign in with your password")

    def test_every_passcode_screen_loads_the_show_hide_eye_script(self):
        owner, device = locked_device()
        self.assertContains(device.get("/passcode"), "/assets/passcode-eye.js")
        script = device.get("/assets/passcode-eye.js")
        self.assertEqual(script.status_code, 200)
        self.assertIn("text/javascript", script["Content-Type"])
        # It only flips dots and digits: no network calls, no storage.
        body = script.content.decode()
        for banned in ("fetch(", "XMLHttpRequest", "localStorage", "sessionStorage", "sendBeacon"):
            self.assertNotIn(banned, body)
        owner_unlocked = signed_in_client()
        for address in ("/passcode/change", "/passcode/turn-off"):
            self.assertContains(owner_unlocked.get(address), "/assets/passcode-eye.js")

    def test_the_eye_is_in_the_page_as_sent_so_the_script_never_moves_the_box(self):
        # Moving the box when the script loads drops the cursor in Firefox (a browser test
        # caught it), so the box and its hidden eye must arrive together.
        _, device = locked_device()
        html = device.get("/passcode").content.decode()
        box = html.index('id="id_passcode"')
        eye = html.index("data-passcode-eye")
        self.assertLess(box, eye)
        self.assertIn('class="passcode-wrap"', html)
        self.assertIn('aria-controls="id_passcode"', html)
        self.assertIn(" hidden data-passcode-eye", html)
        self.assertIn('data-testid="passcode-input-eye-button"', html)

    def test_errors_are_announced_and_guesses_left_show_near_the_end(self):
        _, device = locked_device()
        for _ in range(6):
            response = device.post("/passcode", {"passcode": WRONG_PASSCODE})
        self.assertContains(response, 'role="alert"')
        self.assertNotContains(response, "guesses left")
        response = device.post("/passcode", {"passcode": WRONG_PASSCODE})
        self.assertContains(response, "3 guesses left.")
        device.post("/passcode", {"passcode": WRONG_PASSCODE})
        response = device.post("/passcode", {"passcode": WRONG_PASSCODE})
        self.assertContains(response, "1 guess left.")

    def test_after_ten_wrong_guesses_the_screen_offers_the_password(self):
        _, device = locked_device()
        for _ in range(10):
            response = device.post("/passcode", {"passcode": WRONG_PASSCODE})
        self.assertContains(response, "Passcode locked.", status_code=429)
        self.assertContains(response, 'href="/passcode/forgot"', status_code=429)
        self.assertEqual(device.get("/passcode").status_code, 429)

    def test_an_empty_entry_is_refused_without_using_a_guess(self):
        owner, device = locked_device()
        response = device.post("/passcode", {"passcode": ""})
        self.assertContains(response, "Enter your 6-digit passcode.")
        self.assertEqual(Passcode.objects.get(account=owner).wrong_in_a_row, 0)

    def test_the_screen_carries_no_idle_cover_and_no_draft_card(self):
        _, device = locked_device()
        response = device.get("/passcode")
        self.assertNotContains(response, "passcode-idle.js")
        self.assertNotContains(response, 'data-passcode-lock="on"')
        self.assertNotContains(response, "draft-card")

    def test_next_never_leaves_the_site(self):
        _, device = locked_device()
        for wanted in (
            "https://elsewhere.example.invalid/",
            "//elsewhere.example.invalid/",
            "javascript:alert(1)",
        ):
            with self.subTest(wanted=wanted):
                SessionLockState.objects.update(unlocked_at=None)
                response = device.post("/passcode", {"passcode": PASSCODE, "next": wanted})
                self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_an_unlocked_session_is_sent_on(self):
        owner_with_passcode()
        device = signed_in_client()
        response = device.get("/passcode?next=/notes/1")
        self.assertRedirects(response, "/notes/1", fetch_redirect_response=False)

    def test_nothing_typed_reaches_the_logs(self):
        _, device = locked_device()
        with captured_log_lines() as lines:
            device.post("/passcode", {"passcode": WRONG_PASSCODE})
            device.post("/passcode", {"passcode": PASSCODE})
            device.post("/passcode/forgot", {"password": WRONG_PASSWORD})
        written = lines.getvalue()
        for secret in (WRONG_PASSCODE, PASSCODE, WRONG_PASSWORD, OWNER_PASSWORD):
            self.assertNotIn(secret, written)
        self.assertIn("passcode_wrong", written)
        self.assertIn("passcode_right", written)


class ForgotItTests(TestCase):
    def test_the_password_field_asks_to_be_typed_by_hand(self):
        _, device = locked_device()
        response = device.get("/passcode/forgot")
        self.assertContains(response, 'autocomplete="off"')
        self.assertContains(response, '<label for="id_password">Password</label>', html=True)

    def test_a_recheck_clears_the_lockout_and_offers_a_new_passcode(self):
        owner, device = locked_device()
        for _ in range(10):
            device.post("/passcode", {"passcode": WRONG_PASSCODE})
        response = device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        self.assertRedirects(response, "/passcode/new", fetch_redirect_response=False)
        self.assertFalse(passcode_lock.is_locked_out(owner.pk))
        # The old passcode works again (FR3.3).
        response = device.post("/passcode", {"passcode": PASSCODE})
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_a_recheck_alone_does_not_unlock(self):
        _, device = locked_device()
        device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        self.assertEqual(device.get(HOME).status_code, 302)

    def test_a_new_passcode_after_the_recheck_unlocks(self):
        owner, device = locked_device()
        device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        response = device.post(
            "/passcode/new", {"new_passcode": NEW_PASSCODE, "repeated": NEW_PASSCODE}
        )
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertEqual(device.get(HOME).status_code, 200)
        self.assertIs(
            passcode_lock.verify(owner.pk, NEW_PASSCODE).outcome, passcode_lock.Outcome.RIGHT
        )

    def test_the_recheck_proof_works_once(self):
        _, device = locked_device()
        device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        device.post("/passcode/new", {"new_passcode": NEW_PASSCODE, "repeated": NEW_PASSCODE})
        SessionLockState.objects.update(unlocked_at=None)
        response = device.post(
            "/passcode/new", {"new_passcode": OTHER_PASSCODE, "repeated": OTHER_PASSCODE}
        )
        self.assertRedirects(response, "/passcode/forgot", fetch_redirect_response=False)

    def test_a_typo_does_not_use_up_the_proof(self):
        _, device = locked_device()
        device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        response = device.post(
            "/passcode/new", {"new_passcode": NEW_PASSCODE, "repeated": OTHER_PASSCODE}
        )
        self.assertContains(response, 'data-testid="passcode-form-error"')
        self.assertTrue(lockgate.has_recent_recheck(session_key(device)))

    def test_the_proof_expires_after_five_minutes(self):
        _, device = locked_device()
        device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        with clock_at(later(minutes=5, seconds=1)):
            response = device.get("/passcode/new")
        self.assertRedirects(response, "/passcode/forgot", fetch_redirect_response=False)

    def test_without_a_recheck_there_is_no_new_passcode_screen(self):
        _, device = locked_device()
        self.assertRedirects(
            device.get("/passcode/new"), "/passcode/forgot", fetch_redirect_response=False
        )

    def test_the_lock_cannot_be_turned_off_after_only_a_recheck(self):
        owner, device = locked_device()
        device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        response = device.post("/passcode/turn-off", {"current": ""})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/passcode"))
        self.assertTrue(passcode_lock.has_passcode(owner.pk))

    def test_a_wrong_password_is_refused(self):
        _, device = locked_device()
        response = device.post("/passcode/forgot", {"password": WRONG_PASSWORD})
        self.assertContains(response, 'data-testid="recheck-error"')

    def test_the_password_limit_applies_to_the_recheck(self):
        _, device = locked_device()
        for _ in range(5):
            response = device.post("/passcode/forgot", {"password": WRONG_PASSWORD})
        self.assertEqual(response.status_code, 429)
        self.assertContains(
            response, "Too many tries for this account. Wait a few minutes.", status_code=429
        )
        self.assertContains(response, 'data-testid="recheck-form"', status_code=429)
        response = device.post("/passcode/forgot", {"password": OWNER_PASSWORD})
        self.assertEqual(response.status_code, 429)

    def test_without_a_passcode_there_is_nothing_to_recheck(self):
        make_owner()
        device = signed_in_client()
        self.assertRedirects(device.get("/passcode/forgot"), "/", fetch_redirect_response=False)


class MenuTests(TestCase):
    def test_the_menu_says_when_the_lock_is_off(self):
        make_owner()
        device = signed_in_client()
        self.assertContains(device.get(HOME), "Passcode lock: off")

    def test_the_menu_says_nothing_extra_when_it_is_on(self):
        owner_with_passcode()
        device = signed_in_client()
        response = device.get(HOME)
        self.assertNotContains(response, "Passcode lock: off")
        self.assertContains(response, 'data-testid="start-passcode-link"')
        self.assertContains(response, 'data-passcode-lock="on"')
        self.assertContains(response, "/assets/passcode-idle.js")

    def test_app_pages_without_a_passcode_load_no_idle_cover(self):
        """Written again on the example app's note list."""
        make_owner()
        device = signed_in_client()
        self.assertNotContains(device.get(HOME), "passcode-idle.js")


class SetChangeTurnOffTests(TestCase):
    def test_set_a_passcode_from_the_menu(self):
        owner = make_owner()
        device = signed_in_client()
        self.assertContains(device.get("/passcode/settings"), "Passcode lock: off")
        response = device.post(
            "/passcode/set", {"new_passcode": PASSCODE, "repeated": PASSCODE}, follow=True
        )
        self.assertContains(response, "Passcode lock is on.")
        self.assertTrue(passcode_lock.has_passcode(owner.pk))
        # Setting it leaves this session unlocked.
        self.assertEqual(device.get(HOME).status_code, 200)

    def test_set_refuses_entries_that_differ_or_are_not_six_digits(self):
        owner = make_owner()
        device = signed_in_client()
        for new, repeated in ((PASSCODE, OTHER_PASSCODE), ("12345", "12345"), ("abcdef", "abcdef")):
            with self.subTest(new=new):
                response = device.post("/passcode/set", {"new_passcode": new, "repeated": repeated})
                self.assertContains(response, 'role="alert"')
        self.assertFalse(passcode_lock.has_passcode(owner.pk))

    def test_set_screen_markup(self):
        make_owner()
        device = signed_in_client()
        response = device.get("/passcode/set")
        self.assertContains(
            response, '<label for="id_new_passcode">New passcode</label>', html=True
        )
        self.assertContains(
            response, '<label for="id_repeated">New passcode again</label>', html=True
        )
        self.assertContains(response, 'inputmode="numeric"', count=2)
        self.assertContains(response, 'class="back-link"')

    def test_set_sends_someone_with_a_passcode_to_change(self):
        owner_with_passcode()
        device = signed_in_client()
        self.assertRedirects(
            device.get("/passcode/set"), "/passcode/change", fetch_redirect_response=False
        )

    def test_change_with_the_current_passcode(self):
        owner = owner_with_passcode()
        device = signed_in_client()
        response = device.post(
            "/passcode/change",
            {"current": PASSCODE, "new_passcode": NEW_PASSCODE, "repeated": NEW_PASSCODE},
            follow=True,
        )
        self.assertContains(response, "Passcode changed.")
        self.assertIs(
            passcode_lock.verify(owner.pk, NEW_PASSCODE).outcome, passcode_lock.Outcome.RIGHT
        )

    def test_change_with_a_wrong_current_passcode_counts(self):
        owner = owner_with_passcode()
        device = signed_in_client()
        response = device.post(
            "/passcode/change",
            {"current": WRONG_PASSCODE, "new_passcode": NEW_PASSCODE, "repeated": NEW_PASSCODE},
        )
        self.assertContains(response, 'data-testid="passcode-form-error"')
        self.assertEqual(Passcode.objects.get(account=owner).wrong_in_a_row, 1)

    def test_change_screen_shows_the_lockout(self):
        owner_with_passcode()
        device = signed_in_client()
        for _ in range(10):
            response = device.post(
                "/passcode/change",
                {"current": WRONG_PASSCODE, "new_passcode": NEW_PASSCODE, "repeated": NEW_PASSCODE},
            )
        self.assertContains(response, "Passcode locked.", status_code=429)

    def test_turn_off_with_the_current_passcode(self):
        owner = owner_with_passcode()
        device = signed_in_client()
        self.assertContains(device.get("/passcode/turn-off"), "Turn off passcode")
        response = device.post("/passcode/turn-off", {"current": PASSCODE}, follow=True)
        self.assertContains(response, "Passcode lock is off.")
        self.assertFalse(passcode_lock.has_passcode(owner.pk))
        self.assertEqual(SessionLockState.objects.count(), 0)

    def test_turn_off_with_a_wrong_passcode_is_refused(self):
        owner = owner_with_passcode()
        device = signed_in_client()
        response = device.post("/passcode/turn-off", {"current": WRONG_PASSCODE})
        self.assertContains(response, 'data-testid="passcode-form-error"')
        response = device.post("/passcode/turn-off", {"current": ""})
        self.assertContains(response, "Enter your 6-digit passcode.")
        self.assertTrue(passcode_lock.has_passcode(owner.pk))

    def test_change_and_turn_off_need_an_unlocked_session(self):
        owner_with_passcode()
        device = signed_in_client()
        with clock_at(later(minutes=3)):
            for address in ("/passcode/settings", "/passcode/change", "/passcode/turn-off"):
                with self.subTest(address=address):
                    self.assertEqual(device.get(address).status_code, 302)

    def test_screens_without_a_passcode_send_you_to_set(self):
        make_owner()
        device = signed_in_client()
        self.assertRedirects(
            device.get("/passcode/change"), "/passcode/set", fetch_redirect_response=False
        )
        self.assertRedirects(
            device.get("/passcode/turn-off"), "/passcode/settings", fetch_redirect_response=False
        )

    def test_sign_in_clears_the_count(self):
        owner = owner_with_passcode()
        passcode_lock.verify(owner.pk, WRONG_PASSCODE)
        signed_in_client()
        self.assertEqual(Passcode.objects.get(account=owner).wrong_in_a_row, 0)
