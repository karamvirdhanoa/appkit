"""Two made-up people on one phone-sized browser (US3.4; NFR1.1, NFR1.2; AC3.4.1-
AC3.4.4). Runs in Firefox and Chromium (tagged `browser`).

Made-up sam has an unsaved draft kept on the phone; the Cloudflare email switches to
made-up alex; the next page shows the one-time note, sam's draft and tab item are gone
from the browser's storage, and alex sees only their own email. A second case: a
switch onto an invite-link page leaves sam's draft deleted on the next page that names
the new person.

Lifted from the journal's `tests/mt4_shared_phone/test_browser_switch.py` at
`6ef01aa`. Written again for the kit: the made-up example app has no draft form, so
sam's draft is put in the browser's storage in the shape the phone script writes
(`new_draft`, from `tests/web/test_browser_phone_script.py`), and the pages are the
`kitdemo` notes list. Kept in the journal: My entries' kept search words and filters
(a journal screen) and the journal's draft card.
"""

import json

from playwright.sync_api import expect

from appkit.access.invites import create_invite
from appkit.testing.browser import STORAGE_ITEM, TAB_ITEM, WAIT_MS, BrowserTestCase
from appkit.testing.cloudflare import TOKEN_HEADER, make_token
from kitdemo.models import Note
from tests.access.helpers import ALEX_PASSWORD, SAM_PASSWORD, make_owner, person_with_password
from tests.web.test_browser_phone_script import new_draft
from tests.web.test_shared_phone_screens import NOTE

PHONE = {"width": 320, "height": 640}
JO_EMAIL = "made-up-jo@example.invalid"
JO_PASSWORD = "made-up-jo-password-4"
SAM_SECRET = "Made-up sam secret place"


class SharedPhoneTestCase(BrowserTestCase):
    def setUp(self):
        self.owner = make_owner()
        self.sam = person_with_password("made-up-sam", SAM_PASSWORD)
        self.alex = person_with_password("made-up-alex", ALEX_PASSWORD)
        Note.objects.create(owner=self.sam, text="Made-up sam note")
        super().setUp()
        self.context.close()
        self.context = self.new_context(email=self.sam.email, viewport=PHONE)
        self.page = self.context.new_page()
        self.page.set_default_timeout(WAIT_MS)

    def sign_in(self, password):
        page = self.page
        page.goto(self.url("/sign-in"))
        page.get_by_test_id("sign-in-password-input").fill(password)
        page.get_by_test_id("sign-in-submit-button").click()
        page.wait_for_url(self.url("/"))

    def switch_to(self, email):
        self.context.set_extra_http_headers({TOKEN_HEADER: make_token(email=email)})

    def session_items(self):
        return self.page.evaluate("() => Object.fromEntries(Object.entries(window.sessionStorage))")

    def sam_keeps_a_draft(self):
        draft = new_draft(self.sam)
        draft["fields"]["where"] = SAM_SECRET
        self.page.evaluate(
            "([key, text]) => window.localStorage.setItem(key, text)",
            [STORAGE_ITEM, json.dumps(draft)],
        )
        self.assertIsNotNone(self.stored_copy())

    def nothing_of_sam_stored(self):
        self.assertEqual(self.stored_items(), {})
        self.assertNotIn(TAB_ITEM, self.session_items())


class SwitchTests(SharedPhoneTestCase):
    def test_alex_arriving_on_sam_s_browser_sees_nothing_of_sam(self):
        page = self.page
        self.sign_in(SAM_PASSWORD)
        self.sam_keeps_a_draft()

        self.switch_to(self.alex.email)
        page.goto(self.url("/"))
        page.wait_for_url(self.url("/sign-in?next=/"))
        expect(page.get_by_test_id("sign-in-previous-person")).to_have_text(NOTE)
        expect(page.get_by_test_id("sign-in-email")).to_contain_text(self.alex.email)
        self.assertNotIn(self.sam.email, page.content())
        self.nothing_of_sam_stored()

        # Shown once: a reload shows no note.
        page.reload()
        expect(page.get_by_test_id("sign-in-form")).to_be_visible()
        expect(page.get_by_test_id("sign-in-previous-person")).to_have_count(0)

        page.get_by_test_id("sign-in-password-input").fill(ALEX_PASSWORD)
        page.get_by_test_id("sign-in-submit-button").click()
        page.wait_for_url(self.url("/"))
        page.get_by_test_id("start-menu-button").click()
        expect(page.get_by_test_id("start-signed-in-as")).to_contain_text(self.alex.email)
        expect(page.get_by_test_id("note-list-empty")).to_contain_text("No notes yet.")
        self.assertNotIn("Made-up", page.content())
        self.nothing_of_sam_stored()
        width = page.evaluate("() => document.documentElement.scrollWidth")
        self.assertLessEqual(width, PHONE["width"])

    def test_a_switch_onto_an_invite_link_page_deletes_the_draft_on_the_next_named_page(self):
        page = self.page
        self.sign_in(SAM_PASSWORD)
        self.sam_keeps_a_draft()
        link = create_invite(self.owner, JO_EMAIL).link

        self.switch_to(JO_EMAIL)
        page.goto(self.url(f"/join/{link}"))
        page.get_by_test_id("set-password-new-input").fill(JO_PASSWORD)
        page.get_by_test_id("set-password-repeat-input").fill(JO_PASSWORD)
        page.get_by_test_id("set-password-save-button").click()
        page.wait_for_url(self.url("/sign-in"))
        # A page with no account and no wipe signal shows nothing of the draft.
        self.assertNotIn(SAM_SECRET, page.content())

        page.get_by_test_id("sign-in-password-input").fill(JO_PASSWORD)
        page.get_by_test_id("sign-in-submit-button").click()
        page.wait_for_url(self.url("/"))
        self.assertEqual(self.stored_items(), {})
