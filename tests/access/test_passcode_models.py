"""The two passcode records: Passcode and SessionLockState (FR6.1, FR2.7, NFR1).

Lifted from the journal's `tests/u10_passcode_lock/test_models.py` at `6ef01aa`, with
import-only changes.
"""

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from appkit.access.models import Account, Passcode, SessionLockState
from tests.access.helpers import PASSCODE, make_account


def _passcode(account, **values):
    now = timezone.now()
    return Passcode.objects.create(
        account=account, passcode_hash="made-up-hash", set_at=now, changed_at=now, **values
    )


class PasscodeRecordTests(TestCase):
    def test_a_new_passcode_starts_with_no_wrong_guesses(self):
        record = _passcode(make_account())
        self.assertEqual(record.wrong_in_a_row, 0)

    def test_an_account_has_at_most_one_passcode(self):
        account = make_account()
        _passcode(account)
        with self.assertRaises(IntegrityError), transaction.atomic():
            _passcode(account)

    def test_the_passcode_goes_with_its_account(self):
        account = make_account()
        _passcode(account)
        account.delete()
        self.assertEqual(Passcode.objects.count(), 0)

    def test_two_people_each_have_their_own(self):
        _passcode(make_account("made-up-alex"))
        _passcode(make_account("made-up-sam"))
        self.assertEqual(Passcode.objects.count(), 2)

    def test_only_a_hash_column_exists_for_the_passcode(self):
        columns = {field.column for field in Passcode._meta.fields}
        self.assertEqual(
            columns, {"accountId", "passcodeHash", "setAt", "changedAt", "wrongInARow"}
        )
        self.assertNotIn(PASSCODE, str(Passcode._meta.fields))


class SessionLockStateRecordTests(TestCase):
    def test_one_row_per_session_key(self):
        account = make_account()
        now = timezone.now()
        SessionLockState.objects.create(
            session_key="made-up-key", account=account, last_request_at=now
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            SessionLockState.objects.create(
                session_key="made-up-key", account=account, last_request_at=now
            )

    def test_a_new_row_is_locked_and_has_no_recheck(self):
        row = SessionLockState.objects.create(
            session_key="made-up-key", account=make_account(), last_request_at=timezone.now()
        )
        self.assertIsNone(row.unlocked_at)
        self.assertIsNone(row.rechecked_at)

    def test_rows_go_with_their_account(self):
        account = make_account()
        SessionLockState.objects.create(
            session_key="made-up-key", account=account, last_request_at=timezone.now()
        )
        Account.objects.filter(pk=account.pk).delete()
        self.assertEqual(SessionLockState.objects.count(), 0)
