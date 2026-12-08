"""Sign-out wipes the phone copy (security-design.md, Phone Copy).

The reply tells the browser to clear the app's stored data, and leaves a one-minute
marker cookie with no content for browsers that ignore that header. Only the sign-in
page straight after a sign-out carries the wipe signal.

Lifted from the journal's `tests/u3_mood_log/test_sign_out_wipe.py` at `6ef01aa`, with
import-only changes (`appkit.testing`, `tests/access/helpers.py`).
"""

from django.test import TestCase

from appkit.testing.people import TokenClient
from tests.access.helpers import OWNER_PASSWORD, make_owner

WIPE_SIGNAL = 'data-wipe="all"'


class SignOutWipeTests(TestCase):
    client_class = TokenClient

    def setUp(self):
        make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})

    def test_the_sign_out_reply_clears_storage_and_leaves_the_marker(self):
        response = self.client.post("/sign-out")
        self.assertEqual(response["Clear-Site-Data"], '"storage"')
        marker = response.cookies["signed_out_wipe"]
        self.assertEqual(marker.value, "1")
        self.assertEqual(marker["max-age"], 60)
        self.assertTrue(marker["httponly"])
        self.assertEqual(marker["samesite"], "Strict")
        self.assertTrue(marker["secure"])

    def test_the_next_sign_in_page_carries_the_wipe_signal_once(self):
        self.client.post("/sign-out")
        first = self.client.get("/sign-in")
        self.assertContains(first, WIPE_SIGNAL)
        self.assertEqual(first.cookies["signed_out_wipe"]["max-age"], 0)
        second = self.client.get("/sign-in")
        self.assertNotContains(second, WIPE_SIGNAL)

    def test_a_sign_in_page_without_the_marker_does_not_wipe(self):
        # Such as an expired session: a copy kept after a failed save must survive.
        self.assertNotContains(TokenClient().get("/sign-in"), WIPE_SIGNAL)

    def test_a_marker_with_any_other_value_does_not_wipe(self):
        device = TokenClient()
        device.cookies["signed_out_wipe"] = "made-up"
        self.assertNotContains(device.get("/sign-in"), WIPE_SIGNAL)

    def test_the_sign_in_page_tells_the_phone_script_nobody_is_signed_in(self):
        self.client.post("/sign-out")
        self.assertContains(self.client.get("/sign-in"), 'data-account=""')
