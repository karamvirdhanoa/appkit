"""Given the journal's names, the kit's shared sign-in, invite and passcode-settings
pages render exactly the HTML the journal's did before the split, for a made-up
person, with the lock on and off (BR1.6, BR2.7, BR3.7, BR3.8, NFR4.3, NFR4.18,
functional-spec W4, W4a, W4b).

Built on the journal's `tests/sp1_untangle_screens/test_shared_pages_html.py` and
`capture.py` at `6ef01aa`. Written again for the kit:

- the pages are filled with the journal's identity values (from `tests/helpers.py`),
  the journal's page heading ("Mood Journal") and its signed-out script, through the
  kit's own settings, instead of being the journal's own project;
- the reference is `tests/web/journal_pages_baseline.py`, the shared pages copied from
  the journal's baseline;
- the journal's start page and no-journal page stay in the journal: they are the
  journal's own screens (contract C2). The kit's general no-account page and the
  example app's list are checked in `test_first_slice_screens.py` and `test_pages.py`.

Made-up people only.
"""

import re
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from appkit.access import passcode as passcode_lock
from appkit.core.identity import AppIdentity
from tests.access.helpers import OWNER_PASSWORD, TokenClient, make_owner
from tests.helpers import JOURNAL_VALUES
from tests.web import journal_pages_baseline as baseline

JOURNAL = AppIdentity(**JOURNAL_VALUES, web_address=None)
MADE_UP_PASSCODE = "246810"

CSRF_VALUE = re.compile(r'(name="csrfmiddlewaretoken" value=")[^"]*(")')
ACCOUNT_VALUE = re.compile(r'(data-account=")[^"]+(")')


def normalised(html):
    """The page's HTML with the per-run values replaced by fixed placeholders."""
    html = CSRF_VALUE.sub(r"\1CSRF-TOKEN\2", html)
    return ACCOUNT_VALUE.sub(r"\1ACCOUNT\2", html)


def signed_in_owner(lock_on=False):
    """The made-up owner, signed in through the real sign-in page."""
    owner = make_owner()
    if lock_on:
        passcode_lock.set_passcode(owner, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
    device = TokenClient()
    signed_in = device.post("/sign-in", {"password": OWNER_PASSWORD})
    if signed_in.status_code != 302:
        raise AssertionError("the made-up owner wasn't signed in")
    return owner, device


@override_settings(
    ROOT_URLCONF="tests.web.journal_like_urls",
    APPKIT_PAGE_HEADING="Mood Journal",
    APPKIT_SIGNED_OUT_SCRIPTS=["entries-script"],
)
class JournalPagesTestCase(TestCase):
    def setUp(self):
        named = patch("appkit.web.templatetags.appkit_tags.identity", return_value=JOURNAL)
        named.start()
        self.addCleanup(named.stop)

    def shared_pages_html(self, lock_on):
        _, device = signed_in_owner(lock_on=lock_on)
        return {
            "invite": normalised(device.get(reverse("invite")).content.decode()),
            "passcode-settings": normalised(
                device.get(reverse("passcode-settings")).content.decode()
            ),
        }


class SignedOutPagesTests(JournalPagesTestCase):
    def test_the_sign_in_page_is_the_journals(self):
        make_owner()
        page = normalised(TokenClient().get(reverse("sign-in")).content.decode())
        self.assertEqual(page, baseline.SIGN_IN_PAGE)


class SignedInPagesLockOffTests(JournalPagesTestCase):
    def test_invite_and_passcode_settings_are_the_journals_with_the_lock_off(self):
        found = self.shared_pages_html(lock_on=False)
        for page, html in baseline.PAGES_LOCK_OFF.items():
            with self.subTest(page=page):
                self.assertEqual(found[page], html)


class SignedInPagesLockOnTests(JournalPagesTestCase):
    def test_invite_and_passcode_settings_are_the_journals_with_the_lock_on(self):
        found = self.shared_pages_html(lock_on=True)
        for page, html in baseline.PAGES_LOCK_ON.items():
            with self.subTest(page=page):
                self.assertEqual(found[page], html)
