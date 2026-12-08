"""The idle cover and the passcode screen in a real browser (ADR-004, FR2.9, FR8.2, NFR6).

Tagged `browser` through the shared base. The page's clock is moved forward with
Playwright; the server's lock is set directly, since the server's own 2-minute rule is
tested in `tests/access/test_passcode_gate.py`.

Lifted from the journal's `tests/u10_passcode_lock/test_browser_idle_cover.py` at
`6ef01aa`. Written again for the kit: the page covered is the made-up `kitdemo` note
page in place of the journal's new entry form, and the owner's sign-in and the
stored-items reader are written here (the journal's are in its drafts helpers). Kept
in the journal: the check that an unsaved journal draft stays hidden on the phone under
the cover (the example app has no drafts).
"""

from urllib.parse import quote

from playwright.sync_api import expect

from appkit.access import passcode as passcode_lock
from appkit.access.models import SessionLockState
from appkit.testing.browser import BrowserTestCase
from kitdemo.models import Note
from tests.access.helpers import OWNER_PASSWORD, PASSCODE, make_owner

MADE_UP_TEXT = "Made-up idle words"


class PasscodeBrowserTestCase(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.owner = make_owner()

    def sign_in_owner(self):
        """Sign in on the sign-in page, as a person does, so a set passcode starts
        unlocked for this session."""
        page = self.page
        page.goto(self.url("/sign-in"))
        page.get_by_test_id("sign-in-password-input").fill(OWNER_PASSWORD)
        page.get_by_test_id("sign-in-submit-button").click()
        page.wait_for_url(self.url("/"))

    def every_stored_item(self):
        """Local storage, session storage, IndexedDB names and cookies, together."""
        page = self.page
        databases = page.evaluate(
            "async () => (indexedDB.databases ? (await indexedDB.databases()).map(d => d.name)"
            " : [])"
        )
        session = page.evaluate("() => Object.fromEntries(Object.entries(window.sessionStorage))")
        return {
            "local": self.stored_items(),
            "session": session,
            "databases": databases,
            "cookies": {cookie["name"] for cookie in page.context.cookies()},
        }


class IdleCoverTests(PasscodeBrowserTestCase):
    def setUp(self):
        super().setUp()
        passcode_lock.set_passcode(self.owner, PASSCODE, PASSCODE)
        self.note = Note.objects.create(owner=self.owner, text="Made-up covered note")
        self.page.clock.install()
        self.sign_in_owner()

    def test_after_two_minutes_without_use_the_page_is_replaced_by_the_passcode(self):
        page = self.page
        address = f"/notes/{self.note.pk}"
        page.goto(self.url(address))
        expect(page.get_by_test_id("tag-label-input")).to_be_visible()
        page.get_by_test_id("tag-label-input").fill(MADE_UP_TEXT)
        SessionLockState.objects.update(unlocked_at=None)  # the server has locked too

        page.clock.fast_forward("02:01")
        page.wait_for_url(self.url(f"/passcode?next={quote(address, safe='')}"))
        self.assertNotIn(MADE_UP_TEXT, page.content())
        self.assertNotIn("Made-up covered note", page.content())
        expect(page.get_by_test_id("passcode-input")).to_be_visible()

        page.get_by_test_id("passcode-input").fill(PASSCODE)
        page.get_by_test_id("passcode-submit-button").click()
        page.wait_for_url(self.url(address))

    def test_the_passcode_screen_fits_320_pixels_with_44_point_targets(self):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 640})
        SessionLockState.objects.update(unlocked_at=None)
        page.goto(self.url("/passcode"))
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        self.assertFalse(overflow)
        for test_id in ("passcode-input", "passcode-submit-button", "passcode-forgot-link"):
            with self.subTest(test_id=test_id):
                box = page.get_by_test_id(test_id).bounding_box()
                self.assertGreaterEqual(box["height"], 44)
        page.get_by_test_id("passcode-forgot-link").click()
        # Measure only once the new page and its style sheet have loaded.
        page.wait_for_url(self.url("/passcode/forgot"))
        page.wait_for_load_state("load")
        box = page.get_by_test_id("passcode-forgot-back-link").bounding_box()
        self.assertGreaterEqual(box["height"], 44)


class EveryScreenTests(PasscodeBrowserTestCase):
    """Build and Test's checks of NFR2, NFR6 and NFR7 on every passcode screen."""

    def setUp(self):
        super().setUp()
        self.sign_in_owner()

    def fits_320(self, address, targets):
        page = self.page
        page.set_viewport_size({"width": 320, "height": 640})
        page.goto(self.url(address))
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        self.assertFalse(overflow, address)
        for test_id in targets:
            with self.subTest(address=address, test_id=test_id):
                self.assertGreaterEqual(page.get_by_test_id(test_id).bounding_box()["height"], 44)

    def test_every_screen_fits_320_pixels_with_44_point_targets(self):
        self.fits_320(
            "/passcode/settings", ["passcode-settings-start-link", "passcode-settings-set-link"]
        )
        self.fits_320(
            "/passcode/set",
            [
                "passcode-form-back-link",
                "passcode-new-input",
                "passcode-repeat-input",
                "passcode-form-submit-button",
            ],
        )
        self.page.get_by_test_id("passcode-new-input").fill(PASSCODE)
        self.page.get_by_test_id("passcode-repeat-input").fill(PASSCODE)
        self.page.get_by_test_id("passcode-form-submit-button").click()
        self.fits_320(
            "/passcode/settings",
            ["passcode-settings-change-link", "passcode-settings-turn-off-link"],
        )
        self.fits_320("/passcode/change", ["passcode-current-input", "passcode-form-submit-button"])
        self.fits_320(
            "/passcode/turn-off", ["passcode-current-input", "passcode-form-submit-button"]
        )

    def test_the_passcode_screen_works_by_keyboard_alone(self):
        passcode_lock.set_passcode(self.owner, PASSCODE, PASSCODE)
        SessionLockState.objects.update(unlocked_at=None)
        page = self.page
        page.goto(self.url("/passcode"))
        page.keyboard.press("Tab")  # the skip link
        page.keyboard.press("Tab")
        expect(page.get_by_test_id("passcode-input")).to_be_focused()
        page.keyboard.type("000000")
        page.keyboard.press("Enter")
        alert = page.get_by_role("alert")
        expect(alert).to_contain_text("That passcode isn't right.")
        page.get_by_test_id("passcode-input").focus()
        page.keyboard.type(PASSCODE)
        page.keyboard.press("Enter")
        page.wait_for_url(self.url("/"))

    def test_nothing_about_the_passcode_is_stored_on_the_phone(self):
        passcode_lock.set_passcode(self.owner, PASSCODE, PASSCODE)
        page = self.page
        page.goto(self.url("/"))
        SessionLockState.objects.update(unlocked_at=None)
        page.goto(self.url("/passcode"))
        page.get_by_test_id("passcode-input").fill(PASSCODE)
        page.get_by_test_id("passcode-submit-button").click()
        page.wait_for_url(self.url("/"))
        stored = self.every_stored_item()
        text = repr(stored["local"]) + repr(stored["session"]) + repr(stored["databases"])
        self.assertNotIn(PASSCODE, text)
        self.assertNotIn("passcode", text.lower())
        self.assertNotIn("lock", text.lower())
        self.assertEqual(stored["cookies"] - {"sessionid", "csrftoken"}, set())
