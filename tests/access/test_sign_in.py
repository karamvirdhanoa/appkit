"""Signing in as the checked email, with wrong passwords counted per person
(US3.1; BR1.6; NFR2.7). Made-up people and passwords only.

Lifted from the journal's `tests/mt1_first_slice/test_sign_in.py` at `6ef01aa`, with
import-only changes; the no-account message is the kit's general page (contract C2).
"""

from datetime import timedelta

from axes.models import AccessAttempt
from django.test import RequestFactory, TestCase
from django.utils import timezone

from appkit.access.services import (
    ACCOUNT_SESSION_KEY,
    SignInResult,
    recheck_password,
    set_owner_password,
)
from tests.access.helpers import (
    OWNER_PASSWORD,
    SAM_PASSWORD,
    WRONG,
    TokenClient,
    clock_at,
    make_owner,
    person_with_password,
)

NOBODY = "made-up-nobody@example.invalid"


class SignInTestCase(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.sam = person_with_password()
        self.start = timezone.now()

    def device_for(self, account):
        return TokenClient(email=account.email)

    def try_password(self, account, password, minutes=0, device=None):
        device = device or self.device_for(account)
        with clock_at(self.start + timedelta(minutes=minutes)):
            return device.post("/sign-in", {"password": password})

    def wrong_tries(self, account, count):
        for minute in range(count):
            self.try_password(account, WRONG, minute)


class SignInAsCheckedEmailTests(SignInTestCase):
    def test_the_right_password_starts_a_session_for_that_account_only(self):
        device = self.device_for(self.sam)
        response = self.try_password(self.sam, SAM_PASSWORD, device=device)
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertEqual(device.session[ACCOUNT_SESSION_KEY], str(self.sam.pk))

    def test_another_persons_password_does_not_work(self):
        response = self.try_password(self.sam, OWNER_PASSWORD)
        self.assertContains(response, "That password didn't match. Try again.")

    def test_a_wrong_password_shows_the_message(self):
        response = self.try_password(self.sam, WRONG)
        self.assertContains(response, "That password didn't match. Try again.")
        self.assertEqual(AccessAttempt.objects.get().username, self.sam.internal_name)


class PerPersonCountingTests(SignInTestCase):
    def test_five_wrong_tries_for_sam_leave_the_owner_free(self):
        self.wrong_tries(self.sam, 5)
        self.assertEqual(self.try_password(self.sam, SAM_PASSWORD, 5).status_code, 429)
        response = self.try_password(self.owner, OWNER_PASSWORD, 5)
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_five_wrong_tries_for_the_owner_leave_sam_free(self):
        self.wrong_tries(self.owner, 5)
        self.assertEqual(self.try_password(self.owner, OWNER_PASSWORD, 5).status_code, 429)
        response = self.try_password(self.sam, SAM_PASSWORD, 5)
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_the_wait_still_lasts_15_minutes(self):
        self.wrong_tries(self.sam, 5)
        self.assertEqual(self.try_password(self.sam, SAM_PASSWORD, 14).status_code, 429)
        response = self.try_password(self.sam, SAM_PASSWORD, 21)
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_tries_are_counted_under_the_hidden_name_never_the_email(self):
        self.wrong_tries(self.sam, 2)
        self.wrong_tries(self.owner, 1)
        counted = dict(AccessAttempt.objects.values_list("username", "failures_since_start"))
        self.assertEqual(counted, {self.sam.internal_name: 2, self.owner.internal_name: 1})

    def test_someone_with_no_account_is_never_counted(self):
        device = TokenClient(email=NOBODY)
        for _ in range(6):
            response = device.post("/sign-in", {"password": WRONG})
        self.assertContains(response, "There's no account for")
        self.assertEqual(AccessAttempt.objects.count(), 0)


class RecheckCountingTests(SignInTestCase):
    def request_as(self, account):
        request = RequestFactory().post("/passcode/forgot")
        request.user = account
        request.session = {}
        return request

    def test_a_wrong_recheck_by_sam_counts_for_sam_only(self):
        for _ in range(5):
            recheck_password(self.request_as(self.sam), WRONG)
        self.assertIs(
            recheck_password(self.request_as(self.sam), SAM_PASSWORD), SignInResult.LOCKED
        )
        owner_result = recheck_password(self.request_as(self.owner), OWNER_PASSWORD)
        self.assertIs(owner_result, SignInResult.SIGNED_IN)


class OwnerPasswordCommandTests(SignInTestCase):
    def test_the_laptop_command_clears_only_the_owners_wait(self):
        self.wrong_tries(self.owner, 5)
        self.wrong_tries(self.sam, 5)
        set_owner_password("made-up-new-owner-pw-3")
        self.assertEqual(
            set(AccessAttempt.objects.values_list("username", flat=True)),
            {self.sam.internal_name},
        )

    def test_the_laptop_command_finds_the_owner_by_the_owner_mark(self):
        set_owner_password("made-up-new-owner-pw-3")
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password("made-up-new-owner-pw-3"))
        self.sam.refresh_from_db()
        self.assertTrue(self.sam.check_password(SAM_PASSWORD))
