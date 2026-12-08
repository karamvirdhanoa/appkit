"""Each person's wrong passwords count against that person only, and sign-in and
the passcode re-check share one count (multi-tenancy U3: US3.3, BR1.1-BR1.3,
BR2.1, BR2.3, NFR2.1, NFR2.7). Made-up people (sam, alex) and passwords only.

Lifted from the journal's `tests/mt3_per_person_limit/test_counting.py` at `6ef01aa`,
with import-only changes.
"""

from datetime import timedelta
from unittest.mock import patch

from axes.models import AccessAttempt
from django.test import TestCase
from django.utils import timezone

from appkit.access import services
from appkit.access.services import SignInResult
from tests.access.helpers import (
    ALEX_PASSWORD,
    SAM_PASSWORD,
    WRONG,
    clock_at,
    count_for,
    make_alex,
    make_owner,
    make_sam,
    try_recheck,
    try_sign_in,
)

SIGNED_IN = SignInResult.SIGNED_IN
LOCKED = SignInResult.LOCKED
WRONG_PASSWORD = SignInResult.WRONG_PASSWORD


class CountingTestCase(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.sam = make_sam()
        self.alex = make_alex()

    def wrong_sign_ins(self, account, count):
        return [try_sign_in(account, WRONG) for _ in range(count)]

    def wrong_rechecks(self, account, count):
        return [try_recheck(account, WRONG) for _ in range(count)]


class PerPersonTests(CountingTestCase):
    def test_sams_five_wrong_sign_ins_leave_alex_free_at_both_pages(self):
        results = self.wrong_sign_ins(self.sam, 5)
        self.assertEqual(results, [WRONG_PASSWORD] * 4 + [LOCKED])
        self.assertIs(try_sign_in(self.sam, SAM_PASSWORD), LOCKED)

        self.assertIs(try_sign_in(self.alex, ALEX_PASSWORD), SIGNED_IN)
        self.assertIs(try_recheck(self.alex, ALEX_PASSWORD), SIGNED_IN)
        self.assertEqual(count_for(self.alex), 0)

    def test_sams_five_wrong_rechecks_leave_alex_free_at_both_pages(self):
        results = self.wrong_rechecks(self.sam, 5)
        self.assertEqual(results, [WRONG_PASSWORD] * 4 + [LOCKED])
        self.assertIs(try_recheck(self.sam, SAM_PASSWORD), LOCKED)

        self.assertIs(try_recheck(self.alex, ALEX_PASSWORD), SIGNED_IN)
        self.assertIs(try_sign_in(self.alex, ALEX_PASSWORD), SIGNED_IN)

    def test_alexs_wrong_tries_never_add_to_sams_count(self):
        self.wrong_sign_ins(self.alex, 3)
        self.wrong_rechecks(self.alex, 1)
        self.wrong_sign_ins(self.sam, 1)
        self.assertEqual((count_for(self.sam), count_for(self.alex)), (1, 4))


class SharedCountTests(CountingTestCase):
    def test_three_wrong_sign_ins_and_two_wrong_rechecks_start_the_wait(self):
        self.wrong_sign_ins(self.sam, 3)
        self.assertEqual(self.wrong_rechecks(self.sam, 2), [WRONG_PASSWORD, LOCKED])
        self.assertEqual(count_for(self.sam), 5)
        self.assertIs(try_sign_in(self.sam, SAM_PASSWORD), LOCKED)

    def test_two_wrong_rechecks_and_three_wrong_sign_ins_start_the_wait(self):
        self.wrong_rechecks(self.sam, 2)
        self.assertEqual(self.wrong_sign_ins(self.sam, 3), [WRONG_PASSWORD, WRONG_PASSWORD, LOCKED])
        self.assertIs(try_recheck(self.sam, SAM_PASSWORD), LOCKED)

    def test_the_wait_still_ends_15_minutes_after_the_latest_wrong_try(self):
        start = timezone.now()
        with clock_at(start):
            self.wrong_sign_ins(self.sam, 3)
            self.wrong_rechecks(self.sam, 2)
        with clock_at(start + timedelta(minutes=14)):
            self.assertIs(try_recheck(self.sam, SAM_PASSWORD), LOCKED)
        with clock_at(start + timedelta(minutes=16)):
            self.assertIs(try_recheck(self.sam, SAM_PASSWORD), SIGNED_IN)


class DuringTheWaitTests(CountingTestCase):
    def setUp(self):
        super().setUp()
        self.wrong_sign_ins(self.sam, 5)
        self.stored = AccessAttempt.objects.get(username=self.sam.internal_name)

    def assert_nothing_changed(self):
        now = AccessAttempt.objects.get(username=self.sam.internal_name)
        self.assertEqual(now.failures_since_start, 5)
        # The wait's end follows the latest counted try, so it is unchanged too.
        self.assertEqual(now.attempt_time, self.stored.attempt_time)

    def test_a_right_sign_in_is_refused_without_checking_the_password(self):
        with patch.object(services, "authenticate", wraps=services.authenticate) as checked:
            self.assertIs(try_sign_in(self.sam, SAM_PASSWORD), LOCKED)
            self.assertIs(try_sign_in(self.sam, WRONG), LOCKED)
        checked.assert_not_called()
        self.assert_nothing_changed()

    def test_a_right_recheck_is_refused_without_checking_the_password(self):
        with patch.object(services, "authenticate", wraps=services.authenticate) as checked:
            self.assertIs(try_recheck(self.sam, SAM_PASSWORD), LOCKED)
            self.assertIs(try_recheck(self.sam, WRONG), LOCKED)
        checked.assert_not_called()
        self.assert_nothing_changed()


class StoredTriesTests(CountingTestCase):
    def test_stored_tries_hold_only_hidden_names(self):
        self.wrong_sign_ins(self.sam, 2)
        self.wrong_rechecks(self.alex, 1)
        stored = AccessAttempt.objects.all()
        self.assertEqual(
            {attempt.username for attempt in stored},
            {self.sam.internal_name, self.alex.internal_name},
        )
        for attempt in stored:
            kept = " ".join(
                str(value)
                for value in (
                    attempt.username,
                    attempt.ip_address,
                    attempt.user_agent,
                    attempt.get_data,
                    attempt.post_data,
                    attempt.http_accept,
                    attempt.path_info,
                )
            )
            for private in (self.sam.email, self.alex.email, WRONG, "@"):
                self.assertNotIn(private, kept)
