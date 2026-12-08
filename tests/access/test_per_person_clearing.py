"""A right password, the laptop command and a password saved from a link each
clear one person's count only (multi-tenancy U3: BR3.2, NFR2.6, NFR7.3).
Made-up people (sam, alex) and passwords only.

Lifted from the journal's `tests/mt3_per_person_limit/test_clearing.py` at `6ef01aa`,
with import-only changes.
"""

from django.test import RequestFactory, TestCase

from appkit.access.invites import SetPasswordResult, send_new_link, set_password_from_link
from appkit.access.services import SignInResult, set_owner_password
from tests.access.helpers import (
    ALEX_PASSWORD,
    SAM_PASSWORD,
    WRONG,
    count_for,
    make_alex,
    make_owner,
    make_sam,
    try_recheck,
    try_sign_in,
)

SIGNED_IN = SignInResult.SIGNED_IN
NEW_SAM_PASSWORD = "made-up-sam-new-password-4"  # noqa: S105 - a made-up test password


class ClearingTestCase(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.sam = make_sam()
        self.alex = make_alex()
        # Everyone has some wrong tries first; each test clears one person.
        for account, count in ((self.owner, 3), (self.alex, 2)):
            for _ in range(count):
                try_sign_in(account, WRONG)
        for _ in range(4):
            try_recheck(self.sam, WRONG)
        self.assertEqual(count_for(self.sam), 4)

    def assert_only_sam_cleared(self):
        self.assertEqual(count_for(self.sam), 0)
        self.assertEqual(count_for(self.owner), 3)
        self.assertEqual(count_for(self.alex), 2)


class RightPasswordTests(ClearingTestCase):
    def test_a_right_recheck_clears_sams_count_only(self):
        self.assertIs(try_recheck(self.sam, SAM_PASSWORD), SIGNED_IN)
        self.assert_only_sam_cleared()

    def test_a_right_sign_in_clears_sams_count_only(self):
        self.assertIs(try_sign_in(self.sam, SAM_PASSWORD), SIGNED_IN)
        self.assert_only_sam_cleared()

    def test_after_a_right_recheck_the_count_starts_again_from_one(self):
        try_recheck(self.sam, SAM_PASSWORD)
        try_recheck(self.sam, WRONG)
        self.assertEqual(count_for(self.sam), 1)
        for _ in range(3):
            self.assertIs(try_sign_in(self.sam, WRONG), SignInResult.WRONG_PASSWORD)
        self.assertEqual(count_for(self.sam), 4)

    def test_alexs_right_recheck_does_not_clear_sams_count(self):
        self.assertIs(try_recheck(self.alex, ALEX_PASSWORD), SIGNED_IN)
        self.assertEqual(count_for(self.alex), 0)
        self.assertEqual(count_for(self.sam), 4)


class OtherClearingTests(ClearingTestCase):
    def test_the_laptop_command_clears_the_owners_count_only(self):
        set_owner_password("made-up-new-owner-pw-3")
        self.assertEqual(count_for(self.owner), 0)
        self.assertEqual(count_for(self.sam), 4)
        self.assertEqual(count_for(self.alex), 2)

    def test_a_password_saved_from_a_link_clears_sams_count_only(self):
        link = send_new_link(self.owner, self.sam.email).link
        request = RequestFactory().post("/join/made-up")
        request.checked_email = self.sam.email
        result = set_password_from_link(request, link, NEW_SAM_PASSWORD)
        self.assertEqual(result, SetPasswordResult.SAVED)
        self.assert_only_sam_cleared()
