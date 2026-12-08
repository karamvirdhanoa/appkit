"""The atomic updates: claiming a guess slot and refreshing an unlocked session
(FR3.1, FR3.5, FR2.1, FR2.7, ADR-002, ADR-003).

Lifted from the journal's `tests/u10_passcode_lock/test_data_access.py` at `6ef01aa`,
with import-only changes: it checks only the shared passcode lock.
"""

import threading
from datetime import timedelta
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.models import Passcode, SessionLockState
from tests.access.helpers import PASSCODE, WRONG_PASSCODE, make_account

KEY = "made-up-session-key"


class GuessSlotTests(TestCase):
    def setUp(self):
        self.account = make_account()
        passcode_lock.set_passcode(self.account, PASSCODE, PASSCODE)

    def count(self):
        return Passcode.objects.get(account=self.account).wrong_in_a_row

    def test_a_claim_adds_one(self):
        self.assertTrue(passcode_lock.claim_guess_slot(self.account.pk))
        self.assertEqual(self.count(), 1)

    def test_the_claim_is_refused_at_the_limit(self):
        Passcode.objects.filter(account=self.account).update(
            wrong_in_a_row=passcode_lock.GUESS_LIMIT
        )
        self.assertFalse(passcode_lock.claim_guess_slot(self.account.pk))
        self.assertEqual(self.count(), passcode_lock.GUESS_LIMIT)

    def test_no_claim_without_a_passcode(self):
        self.assertFalse(passcode_lock.claim_guess_slot(make_account("made-up-sam").pk))

    def test_a_right_entry_resets_the_count(self):
        passcode_lock.verify(self.account.pk, WRONG_PASSCODE)
        passcode_lock.verify(self.account.pk, PASSCODE)
        self.assertEqual(self.count(), 0)

    def test_clearing_the_lockout_starts_the_count_again(self):
        Passcode.objects.filter(account=self.account).update(wrong_in_a_row=10)
        passcode_lock.clear_lockout(self.account.pk)
        self.assertEqual(self.count(), 0)


class ParallelGuessTests(TransactionTestCase):
    """FR3.5's pass/fail test: many guesses at once never check more than 10."""

    def test_many_simultaneous_guesses_never_check_more_than_ten(self):
        account = make_account()
        passcode_lock.set_passcode(account, PASSCODE, PASSCODE)
        checked = []
        lock = threading.Lock()
        start = threading.Barrier(25)

        def guess():
            try:
                start.wait()
                verdict = passcode_lock.verify(account.pk, WRONG_PASSCODE)
                with lock:
                    checked.append(verdict.outcome)
            finally:
                connection.close()

        hash_checks = []
        real_check = passcode_lock.check_password

        def counted_check(*args, **kwargs):
            with lock:
                hash_checks.append(1)
            return real_check(*args, **kwargs)

        threads = [threading.Thread(target=guess) for _ in range(25)]
        with patch("appkit.access.passcode.check_password", side_effect=counted_check):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(len(checked), 25)
        self.assertEqual(len(hash_checks), passcode_lock.GUESS_LIMIT)
        self.assertEqual(
            Passcode.objects.get(account=account).wrong_in_a_row, passcode_lock.GUESS_LIMIT
        )
        # The right passcode is refused now, too.
        self.assertIs(
            passcode_lock.verify(account.pk, PASSCODE).outcome, passcode_lock.Outcome.LOCKED_OUT
        )


class SessionRefreshTests(TestCase):
    def setUp(self):
        self.account = make_account()
        self.now = timezone.now()

    def row(self):
        return SessionLockState.objects.get(session_key=KEY)

    def test_an_unlocked_session_within_two_minutes_is_refreshed(self):
        lockgate.mark_unlocked(KEY, self.account)
        moment = self.row().last_request_at + timedelta(seconds=119)
        self.assertTrue(lockgate.touch_if_unlocked(KEY, now=moment))
        self.assertEqual(self.row().last_request_at, moment)

    def test_after_two_minutes_it_is_refused_and_not_refreshed(self):
        lockgate.mark_unlocked(KEY, self.account)
        before = self.row().last_request_at
        self.assertFalse(lockgate.touch_if_unlocked(KEY, now=before + timedelta(seconds=121)))
        self.assertEqual(self.row().last_request_at, before)

    def test_exactly_two_minutes_counts_as_away(self):
        lockgate.mark_unlocked(KEY, self.account)
        before = self.row().last_request_at
        self.assertFalse(lockgate.touch_if_unlocked(KEY, now=before + lockgate.AWAY_LIMIT))

    def test_a_session_with_no_row_is_not_refreshed(self):
        self.assertFalse(lockgate.touch_if_unlocked(KEY))

    def test_a_rechecked_but_not_unlocked_row_is_refused(self):
        lockgate.record_recheck(KEY, self.account)
        self.assertFalse(lockgate.touch_if_unlocked(KEY))

    def test_the_idle_check_does_not_refresh(self):
        lockgate.mark_unlocked(KEY, self.account)
        before = self.row().last_request_at
        self.assertTrue(lockgate.is_unlocked(KEY, now=before + timedelta(seconds=60)))
        self.assertEqual(self.row().last_request_at, before)

    def test_old_rows_are_removed_when_someone_unlocks(self):
        SessionLockState.objects.create(
            session_key="made-up-old",
            account=self.account,
            last_request_at=self.now - lockgate.ROW_LIFETIME - timedelta(minutes=1),
        )
        SessionLockState.objects.create(
            session_key="made-up-recent", account=self.account, last_request_at=self.now
        )
        lockgate.mark_unlocked(KEY, self.account)
        keys = set(SessionLockState.objects.values_list("session_key", flat=True))
        self.assertEqual(keys, {"made-up-recent", KEY})

    def test_unlocking_again_updates_the_same_row(self):
        lockgate.mark_unlocked(KEY, self.account)
        lockgate.mark_unlocked(KEY, self.account)
        self.assertEqual(SessionLockState.objects.count(), 1)
