"""What django-axes stores for a try (entities.md LoginAttempt, BR8.4, BR8.6, NFR review R-04).

Lifted from the journal's `tests/u2_secure_access/test_guess_limit_storage.py` at
`6ef01aa`, with import-only changes; the no-account message is the kit's general page.
"""

from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from django.test import TestCase

from appkit.access.services import OWNER_NAME
from tests.access.helpers import OWNER_PASSWORD, TokenClient, make_owner

WRONG_GUESS = "made-up-wrong-guess"
BROWSER_NAME = "Made-up Browser 1.0"


def stored_text(attempt):
    """Everything a stored try holds, as text, to search for leaks."""
    return " ".join(str(value) for value in attempt.__dict__.values())


class GuessLimitStorageTests(TestCase):
    client_class = TokenClient

    def setUp(self):
        make_owner()

    def wrong_try(self, address="/sign-in", **extra_fields):
        return self.client.post(
            address,
            {"password": WRONG_GUESS} | extra_fields,
            headers={"user-agent": BROWSER_NAME},
        )

    def test_a_wrong_try_stores_only_the_account_a_count_and_a_time(self):
        self.wrong_try()
        attempt = AccessAttempt.objects.get()
        self.assertEqual(attempt.username, OWNER_NAME)
        self.assertEqual(attempt.failures_since_start, 1)
        self.assertIsNotNone(attempt.attempt_time)
        for field in ("get_data", "post_data", "user_agent", "http_accept", "path_info"):
            with self.subTest(field=field):
                self.assertEqual(getattr(attempt, field), "")
        self.assertIsNone(attempt.ip_address)

    def test_no_password_form_field_or_browser_detail_is_kept(self):
        self.wrong_try("/sign-in?note=made-up-query", note="made-up-form-text")
        self.wrong_try()
        text = stored_text(AccessAttempt.objects.get())
        for leaked in (WRONG_GUESS, "made-up-query", "made-up-form-text", BROWSER_NAME, "csrf"):
            with self.subTest(leaked=leaked):
                self.assertNotIn(leaked, text)
        self.assertEqual(AccessAttempt.objects.get().failures_since_start, 2)

    def test_a_correct_sign_in_writes_no_row(self):
        response = self.client.post("/sign-in", {"password": OWNER_PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AccessAttempt.objects.count(), 0)
        self.assertEqual(AccessLog.objects.count(), 0)

    def test_no_failure_history_is_kept(self):
        self.wrong_try()
        self.assertEqual(AccessFailureLog.objects.count(), 0)
        self.assertEqual(AccessLog.objects.count(), 0)


class NoAccountYetTests(TestCase):
    client_class = TokenClient

    def test_with_no_account_nothing_is_counted(self):
        # The no-account page, and no password check (NFR2.7).
        response = self.client.post("/sign-in", {"password": WRONG_GUESS})
        self.assertContains(response, "There's no account for")
        self.assertEqual(AccessAttempt.objects.count(), 0)
