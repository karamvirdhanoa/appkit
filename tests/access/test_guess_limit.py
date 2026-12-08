"""The wrong-password limit (US1.4, W6, BR8.1 to BR8.6, NFR5.4, review findings R-01 and R-02).

Time is moved with a patched clock, never by waiting. Tries are sent one after
another; tries at the very same moment are an accepted gap (security-design.md).

Lifted from the journal's `tests/u2_secure_access/test_guess_limit.py` at `6ef01aa`,
with import-only changes; the no-account message is the kit's general page (C2).
"""

from datetime import timedelta

from axes.models import AccessAttempt
from django.test import TestCase
from django.utils import timezone

from appkit.access.services import set_owner_password
from tests.access.helpers import (
    NEW_PASSWORD,
    OWNER_PASSWORD,
    TokenClient,
    captured_log_lines,
    clock_at,
    make_owner,
)

WRONG_GUESS = "made-up-wrong-guess"
CALM_MESSAGE = "Too many tries for this account. Wait a few minutes."


class GuessLimitTestCase(TestCase):
    client_class = TokenClient

    def setUp(self):
        make_owner()
        self.start = timezone.now()

    def try_password(self, password, minutes=0):
        with clock_at(self.start + timedelta(minutes=minutes)):
            return self.client.post("/sign-in", {"password": password})

    def wrong_tries(self, *minutes):
        for minute in minutes:
            self.try_password(WRONG_GUESS, minute)

    def assert_locked(self, response):
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, CALM_MESSAGE, status_code=429)
        self.assertNotIn("sessionid", self.client.cookies)

    def assert_signed_in(self, response):
        self.assertRedirects(response, "/", fetch_redirect_response=False)


class LockTests(GuessLimitTestCase):
    def test_the_fifth_wrong_try_shows_the_calm_message(self):
        self.wrong_tries(0, 1, 2, 3)
        self.assert_locked(self.try_password(WRONG_GUESS, 4))

    def test_five_wrong_tries_lock_sign_in_even_with_the_right_password(self):
        self.wrong_tries(0, 1, 2, 3, 4)
        self.assert_locked(self.try_password(OWNER_PASSWORD, 5))

    def test_four_wrong_then_right_signs_in_and_starts_the_count_again(self):
        self.wrong_tries(0, 1, 2, 3)
        self.assert_signed_in(self.try_password(OWNER_PASSWORD, 4))
        self.assertEqual(AccessAttempt.objects.count(), 0)

        self.client = self.client_class()
        self.wrong_tries(5, 6, 7, 8)
        self.assert_signed_in(self.try_password(OWNER_PASSWORD, 9))

    def test_tries_each_within_15_minutes_of_the_last_keep_counting(self):
        self.wrong_tries(0, 14, 28, 42)
        self.assert_locked(self.try_password(WRONG_GUESS, 56))

    def test_a_gap_over_15_minutes_starts_the_count_again(self):
        self.wrong_tries(0, 1, 2, 3)
        response = self.try_password(WRONG_GUESS, 20)
        self.assertContains(response, "That password didn't match.")
        self.assertEqual(AccessAttempt.objects.get().failures_since_start, 1)


class WaitTests(GuessLimitTestCase):
    def setUp(self):
        super().setUp()
        self.wrong_tries(0, 1, 2, 3, 4)

    def test_the_wait_ends_15_minutes_after_the_latest_wrong_try(self):
        self.assert_locked(self.try_password(OWNER_PASSWORD, 18.9))
        self.assert_signed_in(self.try_password(OWNER_PASSWORD, 19.1))

    def test_refused_tries_during_the_wait_are_not_counted_and_dont_extend_it(self):
        for minute in (6, 10, 18):
            self.assert_locked(self.try_password(WRONG_GUESS, minute))
        self.assertEqual(AccessAttempt.objects.get().failures_since_start, 5)
        self.assert_signed_in(self.try_password(OWNER_PASSWORD, 19.1))

    def test_the_password_command_clears_the_wait(self):
        with clock_at(self.start + timedelta(minutes=5)):
            set_owner_password(NEW_PASSWORD)
        self.assertEqual(AccessAttempt.objects.count(), 0)
        self.assert_signed_in(self.try_password(NEW_PASSWORD, 6))


class LockLogTests(GuessLimitTestCase):
    def test_signin_locked_is_logged_once_with_nothing_else(self):
        # The line is written when the try commits (multi-tenancy U3, NFR3.1).
        with captured_log_lines() as log, self.captureOnCommitCallbacks(execute=True):
            self.wrong_tries(0, 1, 2, 3, 4, 5, 6)
            self.try_password(OWNER_PASSWORD, 7)
        lines = log.getvalue().splitlines()
        self.assertEqual(
            [line for line in lines if "signin_locked" in line], ["WARNING event=signin_locked"]
        )
        self.assertNotIn(WRONG_GUESS, log.getvalue())
        self.assertNotIn(OWNER_PASSWORD, log.getvalue())


class NoAccountTests(TestCase):
    client_class = TokenClient

    def test_with_no_account_tries_are_never_counted_or_locked(self):
        # Someone with no account gets the no-account page and never reaches a
        # password check (NFR2.7).
        for _ in range(6):
            response = self.client.post("/sign-in", {"password": WRONG_GUESS})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "There's no account for")
        self.assertEqual(AccessAttempt.objects.count(), 0)
