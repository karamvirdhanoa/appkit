"""PasscodeLock's rules, the re-check proof, and AccountAccess's password re-check
(FR1.1, FR1.4, FR2.3, FR2.4, FR3.2 to FR3.4, FR4.1, FR5.1 to FR5.3, FR3.3a, ADR-008).

Lifted from the journal's `tests/u10_passcode_lock/test_rules.py` at `6ef01aa`, with
import-only changes.
"""

from axes.models import AccessAttempt
from django.contrib.auth.hashers import identify_hasher
from django.test import RequestFactory, TestCase

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.models import Passcode
from appkit.access.passcode import Outcome, PasscodeRefused
from appkit.access.services import SignInResult, recheck_password
from tests.access.helpers import (
    NEW_PASSCODE,
    OTHER_PASSCODE,
    OWNER_PASSWORD,
    PASSCODE,
    WRONG_PASSCODE,
    make_account,
    owner_with_passcode,
)

KEY = "made-up-session-key"


def wrong_guesses(account, times):
    for _ in range(times):
        passcode_lock.verify(account.pk, WRONG_PASSCODE)


class SettingTests(TestCase):
    def setUp(self):
        self.account = make_account()

    def test_a_six_digit_passcode_entered_twice_is_saved_as_an_argon2_hash(self):
        passcode_lock.set_passcode(self.account, PASSCODE, PASSCODE)
        stored = Passcode.objects.get(account=self.account).passcode_hash
        self.assertNotIn(PASSCODE, stored)
        self.assertEqual(identify_hasher(stored).algorithm, "argon2")

    def test_two_people_with_the_same_passcode_get_different_hashes(self):
        other = make_account("made-up-sam")
        passcode_lock.set_passcode(self.account, PASSCODE, PASSCODE)
        passcode_lock.set_passcode(other, PASSCODE, PASSCODE)
        hashes = set(Passcode.objects.values_list("passcode_hash", flat=True))
        self.assertEqual(len(hashes), 2)

    def test_entries_that_differ_are_refused(self):
        with self.assertRaises(PasscodeRefused) as caught:
            passcode_lock.set_passcode(self.account, PASSCODE, OTHER_PASSCODE)
        self.assertEqual(caught.exception.reason, passcode_lock.MISMATCH)
        self.assertFalse(passcode_lock.has_passcode(self.account.pk))

    def test_anything_but_six_plain_digits_is_refused(self):
        for bad in ("12345", "1234567", "12345a", "", " 12345", "١٢٣٤٥٦", None):
            with self.subTest(bad=bad), self.assertRaises(PasscodeRefused) as caught:
                passcode_lock.set_passcode(self.account, bad, bad)
            self.assertEqual(caught.exception.reason, passcode_lock.BAD_SHAPE)

    def test_setting_twice_is_refused(self):
        passcode_lock.set_passcode(self.account, PASSCODE, PASSCODE)
        with self.assertRaises(PasscodeRefused) as caught:
            passcode_lock.set_passcode(self.account, NEW_PASSCODE, NEW_PASSCODE)
        self.assertEqual(caught.exception.reason, passcode_lock.ALREADY_SET)


class VerifyTests(TestCase):
    def setUp(self):
        self.account = make_account()
        passcode_lock.set_passcode(self.account, PASSCODE, PASSCODE)

    def test_the_right_passcode_is_right(self):
        self.assertIs(passcode_lock.verify(self.account.pk, PASSCODE).outcome, Outcome.RIGHT)

    def test_a_wrong_passcode_says_how_many_are_left_only_near_the_end(self):
        verdict = passcode_lock.verify(self.account.pk, WRONG_PASSCODE)
        self.assertIs(verdict.outcome, Outcome.WRONG)
        self.assertEqual(verdict.guesses_left, 9)
        self.assertFalse(verdict.show_guesses_left)
        wrong_guesses(self.account, 5)
        verdict = passcode_lock.verify(self.account.pk, WRONG_PASSCODE)
        self.assertEqual(verdict.guesses_left, 3)
        self.assertTrue(verdict.show_guesses_left)

    def test_the_tenth_wrong_guess_locks_it_even_for_the_right_passcode(self):
        wrong_guesses(self.account, 9)
        self.assertIs(
            passcode_lock.verify(self.account.pk, WRONG_PASSCODE).outcome, Outcome.LOCKED_OUT
        )
        self.assertTrue(passcode_lock.is_locked_out(self.account.pk))
        self.assertIs(passcode_lock.verify(self.account.pk, PASSCODE).outcome, Outcome.LOCKED_OUT)

    def test_after_clearing_the_lockout_the_old_passcode_works_again(self):
        wrong_guesses(self.account, 10)
        passcode_lock.clear_lockout(self.account.pk)
        self.assertIs(passcode_lock.verify(self.account.pk, PASSCODE).outcome, Outcome.RIGHT)

    def test_a_badly_shaped_guess_is_refused_without_using_a_guess(self):
        verdict = passcode_lock.verify(self.account.pk, "12ab")
        self.assertIs(verdict.outcome, Outcome.WRONG)
        self.assertEqual(Passcode.objects.get(account=self.account).wrong_in_a_row, 0)

    def test_a_person_without_a_passcode_has_nothing_to_verify(self):
        other = make_account("made-up-sam")
        self.assertIs(passcode_lock.verify(other.pk, PASSCODE).outcome, Outcome.NO_PASSCODE)

    def test_one_persons_passcode_never_works_for_another(self):
        other = make_account("made-up-sam")
        passcode_lock.set_passcode(other, OTHER_PASSCODE, OTHER_PASSCODE)
        self.assertIs(passcode_lock.verify(other.pk, PASSCODE).outcome, Outcome.WRONG)
        self.assertIs(passcode_lock.verify(self.account.pk, OTHER_PASSCODE).outcome, Outcome.WRONG)

    def test_each_persons_count_is_their_own(self):
        other = make_account("made-up-sam")
        passcode_lock.set_passcode(other, OTHER_PASSCODE, OTHER_PASSCODE)
        wrong_guesses(self.account, 10)
        self.assertTrue(passcode_lock.is_locked_out(self.account.pk))
        self.assertIs(passcode_lock.verify(other.pk, OTHER_PASSCODE).outcome, Outcome.RIGHT)


class ChangeAndTurnOffTests(TestCase):
    def setUp(self):
        self.account = make_account()
        passcode_lock.set_passcode(self.account, PASSCODE, PASSCODE)

    def test_change_with_the_current_passcode(self):
        passcode_lock.change_passcode(self.account, PASSCODE, NEW_PASSCODE, NEW_PASSCODE)
        self.assertIs(passcode_lock.verify(self.account.pk, NEW_PASSCODE).outcome, Outcome.RIGHT)
        self.assertIs(passcode_lock.verify(self.account.pk, PASSCODE).outcome, Outcome.WRONG)

    def test_a_wrong_current_passcode_counts_as_a_guess(self):
        with self.assertRaises(PasscodeRefused) as caught:
            passcode_lock.change_passcode(self.account, WRONG_PASSCODE, NEW_PASSCODE, NEW_PASSCODE)
        self.assertEqual(caught.exception.reason, passcode_lock.WRONG_CURRENT)
        self.assertEqual(Passcode.objects.get(account=self.account).wrong_in_a_row, 1)

    def test_a_typo_in_the_new_passcode_uses_no_guess(self):
        with self.assertRaises(PasscodeRefused):
            passcode_lock.change_passcode(self.account, WRONG_PASSCODE, NEW_PASSCODE, PASSCODE)
        self.assertEqual(Passcode.objects.get(account=self.account).wrong_in_a_row, 0)

    def test_turn_off_needs_the_current_passcode(self):
        with self.assertRaises(PasscodeRefused):
            passcode_lock.turn_off(self.account, WRONG_PASSCODE)
        self.assertTrue(passcode_lock.has_passcode(self.account.pk))
        passcode_lock.turn_off(self.account, PASSCODE)
        self.assertFalse(passcode_lock.has_passcode(self.account.pk))

    def test_turn_off_is_refused_while_locked_out(self):
        wrong_guesses(self.account, 10)
        with self.assertRaises(PasscodeRefused) as caught:
            passcode_lock.turn_off(self.account, PASSCODE)
        self.assertIs(caught.exception.verdict.outcome, Outcome.LOCKED_OUT)

    def test_replace_without_the_old_one_needs_a_recheck(self):
        with self.assertRaises(PasscodeRefused) as caught:
            passcode_lock.replace_after_recheck(self.account, NEW_PASSCODE, NEW_PASSCODE, False)
        self.assertEqual(caught.exception.reason, passcode_lock.NO_RECHECK)
        passcode_lock.replace_after_recheck(self.account, NEW_PASSCODE, NEW_PASSCODE, True)
        self.assertIs(passcode_lock.verify(self.account.pk, NEW_PASSCODE).outcome, Outcome.RIGHT)

    def test_replacing_clears_a_lockout(self):
        wrong_guesses(self.account, 10)
        passcode_lock.replace_after_recheck(self.account, NEW_PASSCODE, NEW_PASSCODE, True)
        self.assertFalse(passcode_lock.is_locked_out(self.account.pk))


class RecheckProofTests(TestCase):
    def setUp(self):
        self.account = make_account()

    def test_the_proof_works_once(self):
        lockgate.record_recheck(KEY, self.account)
        self.assertTrue(lockgate.has_recent_recheck(KEY))
        self.assertTrue(lockgate.consume_recheck(KEY))
        self.assertFalse(lockgate.consume_recheck(KEY))
        self.assertFalse(lockgate.has_recent_recheck(KEY))

    def test_the_proof_expires_after_five_minutes(self):
        lockgate.record_recheck(KEY, self.account)
        later = lockgate.SessionLockState.objects.get(session_key=KEY).rechecked_at
        later += lockgate.RECHECK_WINDOW
        self.assertFalse(lockgate.consume_recheck(KEY, now=later))

    def test_a_recheck_does_not_unlock_the_session(self):
        lockgate.record_recheck(KEY, self.account)
        self.assertFalse(lockgate.is_unlocked(KEY))

    def test_a_recheck_keeps_an_existing_unlock(self):
        lockgate.mark_unlocked(KEY, self.account)
        lockgate.record_recheck(KEY, self.account)
        self.assertTrue(lockgate.is_unlocked(KEY))

    def test_another_sessions_proof_does_not_count(self):
        lockgate.record_recheck(KEY, self.account)
        self.assertFalse(lockgate.consume_recheck("made-up-other-key"))


class PasswordRecheckTests(TestCase):
    """The re-check goes through sign-in's counted path and never signs in again."""

    def setUp(self):
        self.owner = owner_with_passcode()
        self.factory = RequestFactory()

    def request_as(self, account):
        request = self.factory.post("/passcode/forgot")
        request.user = account
        request.session = {}
        return request

    def test_the_right_password_passes_without_a_new_login(self):
        request = self.request_as(self.owner)
        self.assertIs(recheck_password(request, OWNER_PASSWORD), SignInResult.SIGNED_IN)
        self.assertEqual(request.session, {})

    def test_a_wrong_password_counts_toward_the_password_limit(self):
        recheck_password(self.request_as(self.owner), "made-up-wrong-password")
        self.assertEqual(AccessAttempt.objects.get().failures_since_start, 1)

    def test_the_password_limit_refuses_the_recheck_too(self):
        for _ in range(5):
            recheck_password(self.request_as(self.owner), "made-up-wrong-password")
        result = recheck_password(self.request_as(self.owner), OWNER_PASSWORD)
        self.assertIs(result, SignInResult.LOCKED)

    def test_the_passcode_count_and_the_password_count_stay_separate(self):
        wrong_guesses(self.owner, 3)
        self.assertEqual(AccessAttempt.objects.count(), 0)
        recheck_password(self.request_as(self.owner), "made-up-wrong-password")
        self.assertEqual(Passcode.objects.get(account=self.owner).wrong_in_a_row, 3)

    def test_a_signed_out_request_is_refused(self):
        from django.contrib.auth.models import AnonymousUser

        result = recheck_password(self.request_as(AnonymousUser()), OWNER_PASSWORD)
        self.assertIs(result, SignInResult.WRONG_PASSWORD)

    def test_another_persons_password_does_not_pass(self):
        stranger = make_account("made-up-sam")
        result = recheck_password(self.request_as(stranger), OWNER_PASSWORD)
        self.assertIsNot(result, SignInResult.SIGNED_IN)
