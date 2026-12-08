"""The wait pages (multi-tenancy U3: S1d, BR2.2, NFR2.3, NFR4.1).

Both the sign-in page and the passcode lock's password re-check show the same
sentence, in the existing alert paragraph, with status 429. Nothing on them says who
is waiting or for how long. Made-up people and passwords only.

Lifted from the journal's `tests/mt3_per_person_limit/test_screens.py` at `6ef01aa`,
with import-only changes: the code is `appkit.access`, and the helpers are
`tests/access/helpers.py` and `appkit.testing`.
"""

import re

from django.test import TestCase

from appkit.access import passcode as passcode_lock
from appkit.testing.people import TokenClient
from tests.access.helpers import (
    OLD_SENTENCE,
    SAM_PASSWORD,
    WAIT_SENTENCE,
    WRONG,
    make_alex,
    make_owner,
    make_sam,
    signed_in_client,
)

MADE_UP_PASSCODE = "246810"
WAIT_STATUS = 429
ALERT = re.compile(r'<p role="alert" class="message-error" data-testid="([^"]+)">([^<]*)</p>')
SIGNING_IN_AS = re.compile(r'<p class="signing-in-as" data-testid="sign-in-email">.*?</p>', re.S)
A_TIME = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d+\s*minutes?\b")


class WaitPageTestCase(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.sam = make_sam()
        self.alex = make_alex()

    def assert_wait_page(self, response, testid):
        self.assertEqual(response.status_code, WAIT_STATUS)
        page = response.content.decode()
        self.assertEqual(ALERT.findall(page), [(testid, WAIT_SENTENCE)])
        self.assertNotIn(OLD_SENTENCE, page)
        # The sign-in page's existing "Signing in as <checked email>" line stays;
        # nothing else on the page names anyone or says how long the wait is.
        body = SIGNING_IN_AS.sub("", page.split("<body", 1)[-1])
        for private in (self.sam.internal_name, self.sam.email, self.alex.email, "@"):
            self.assertNotIn(private, body)
        self.assertIsNone(A_TIME.search(body))


class SignInWaitTests(WaitPageTestCase):
    def setUp(self):
        super().setUp()
        self.device = TokenClient(email=self.sam.email)
        for _ in range(4):
            self.device.post("/sign-in", {"password": WRONG})

    def test_the_fifth_wrong_try_shows_the_sentence_as_an_alert(self):
        response = self.device.post("/sign-in", {"password": WRONG})
        self.assert_wait_page(response, "sign-in-locked")

    def test_a_right_password_during_the_wait_shows_the_same_sentence(self):
        self.device.post("/sign-in", {"password": WRONG})
        response = self.device.post("/sign-in", {"password": SAM_PASSWORD})
        self.assert_wait_page(response, "sign-in-locked")
        self.assertContains(response, 'data-testid="sign-in-form"', status_code=WAIT_STATUS)

    def test_alex_still_sees_the_ordinary_sign_in_page(self):
        self.device.post("/sign-in", {"password": WRONG})
        response = TokenClient(email=self.alex.email).get("/sign-in")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, WAIT_SENTENCE)


class RecheckWaitTests(WaitPageTestCase):
    def setUp(self):
        super().setUp()
        passcode_lock.set_passcode(self.sam, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
        self.device = signed_in_client(self.sam)
        for _ in range(4):
            self.device.post("/passcode/forgot", {"password": WRONG})

    def test_the_fifth_wrong_recheck_shows_the_sentence_as_an_alert(self):
        response = self.device.post("/passcode/forgot", {"password": WRONG})
        self.assert_wait_page(response, "recheck-error")
        self.assertContains(response, 'data-testid="recheck-form"', status_code=WAIT_STATUS)

    def test_a_right_password_during_the_wait_shows_the_same_sentence(self):
        self.device.post("/passcode/forgot", {"password": WRONG})
        response = self.device.post("/passcode/forgot", {"password": SAM_PASSWORD})
        self.assert_wait_page(response, "recheck-error")
