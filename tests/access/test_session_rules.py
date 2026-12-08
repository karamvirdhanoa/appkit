"""Signing in and session rules (BR1.1 to BR1.4). `sign_in` is tested through a small page.

Lifted from the journal's `tests/u1_first_slice/test_access.py` at `6ef01aa`, with
import-only changes: the code is `appkit.access`, the helpers are
`tests/access/helpers.py` and `appkit.testing`, and the log name is the kit's
`logger_name("access")` in place of `moodjournal.access`.
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.decorators import login_not_required
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import path
from django.utils import timezone

from appkit.access.models import Account
from appkit.access.services import SESSION_END_KEY, sign_in
from appkit.core.identity import logger_name
from appkit.testing.cloudflare import MADE_UP_EMAIL
from appkit.testing.people import TokenClient
from tests.access.helpers import OWNER_PASSWORD, make_account, make_owner

ACCESS_LOG = logger_name("access")


@login_not_required
def probe_sign_in(request):
    return HttpResponse("yes" if sign_in(request, request.POST["password"]) else "no")


def probe_page(request):
    return HttpResponse("signed in")


urlpatterns = [
    path("probe-sign-in", probe_sign_in),
    path("probe-page", probe_page),
]


@override_settings(ROOT_URLCONF=__name__)
class AccessTestCase(TestCase):
    client_class = TokenClient

    def try_password(self, password):
        return self.client.post("/probe-sign-in", {"password": password}).content.decode()


class SignInTests(AccessTestCase):
    def test_the_right_password_starts_a_session(self):
        make_owner()
        with self.assertLogs(ACCESS_LOG, "INFO") as logs:
            self.assertEqual(self.try_password(OWNER_PASSWORD), "yes")
        self.assertEqual(self.client.get("/probe-page").status_code, 200)
        self.assertIn("sign_in_succeeded", logs.output[0])

    def test_a_wrong_password_starts_no_session(self):
        make_owner()
        with self.assertLogs(ACCESS_LOG, "INFO") as logs:
            self.assertEqual(self.try_password("not-the-password"), "no")
        self.assertEqual(self.client.get("/probe-page").status_code, 302)
        self.assertEqual(Session.objects.count(), 0)
        self.assertIn("sign_in_failed", logs.output[0])

    def test_with_no_password_set_sign_in_fails_the_same_way(self):
        # The person's account exists but no password was ever set for it.
        make_account("owner", email=MADE_UP_EMAIL)
        with self.assertLogs(ACCESS_LOG, "WARNING") as logs:
            self.assertEqual(self.try_password(OWNER_PASSWORD), "no")
        self.assertEqual(self.client.get("/probe-page").status_code, 302)
        self.assertIn("sign_in_failed_no_password_set", logs.output[0])

    def test_a_blank_password_stops_at_the_same_failure(self):
        make_owner()
        self.assertEqual(self.try_password(""), "no")

    def test_a_page_with_no_session_goes_to_sign_in(self):
        make_owner()
        response = self.client.get("/probe-page")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/sign-in"))


class SessionEndTests(AccessTestCase):
    def setUp(self):
        self.start = timezone.now()
        self.account = make_owner()
        with patch("django.utils.timezone.now", return_value=self.start):
            self.try_password(OWNER_PASSWORD)

    def status_after(self, elapsed):
        with patch("django.utils.timezone.now", return_value=self.start + elapsed):
            return self.client.get("/probe-page").status_code

    def test_a_session_stored_end_is_seven_days_after_sign_in(self):
        end = self.client.session[SESSION_END_KEY]
        self.assertEqual(end, (self.start + timedelta(days=7)).isoformat())

    def test_a_session_works_until_just_before_seven_days(self):
        self.assertEqual(self.status_after(timedelta(days=7, seconds=-1)), 200)

    def test_a_session_ends_at_seven_days_and_goes_at_the_next_sign_in(self):
        self.assertEqual(self.status_after(timedelta(days=7)), 302)
        later = self.start + timedelta(days=7, seconds=1)
        with patch("django.utils.timezone.now", return_value=later):
            self.client = self.client_class()
            self.try_password(OWNER_PASSWORD)
        self.assertEqual(Session.objects.count(), 1)
        self.assertGreater(Session.objects.get().expire_date, later)

    def test_using_and_saving_the_session_does_not_extend_it(self):
        with patch("django.utils.timezone.now", return_value=self.start + timedelta(days=6)):
            self.assertEqual(self.client.get("/probe-page").status_code, 200)
            # Saving moves Django's own expiry on, so only the fixed end can stop this.
            session = self.client.session
            session["touched"] = True
            session.save()
        stored_expiry = Session.objects.get().expire_date
        self.assertGreater(stored_expiry, self.start + timedelta(days=12))
        self.assertEqual(self.status_after(timedelta(days=7)), 302)
        # A session seen after its end is removed then and there.
        self.assertEqual(Session.objects.count(), 0)

    def test_a_session_with_no_end_time_counts_as_ended(self):
        fresh_client = self.client_class()
        fresh_client.force_login(Account.objects.get())
        self.assertEqual(fresh_client.get("/probe-page").status_code, 302)
