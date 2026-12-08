"""On the narrowest phone (320 pixels wide), the sign-in page and the passcode screens
fit without sideways scrolling, and every button, field and tap link is at least 44
points tall (NFR11.2). Runs in Firefox and Chromium (tagged `browser`), with a
made-up person arriving through the kit's real Cloudflare check.

New for the kit (no journal source).
"""

from appkit.access import passcode as passcode_lock
from appkit.testing.browser import NARROW_PHONE, PhoneBrowserTestCase
from tests.access.helpers import PASSCODE, SAM_PASSWORD, clock_at, later, person_with_password

TAP_SIZE = 44
# Everything a thumb presses: buttons, fields, the menu button and marked tap links.
TAPPABLE = "button, input:not([type=hidden]), select, summary, a.tap-target, a.main-button"
MEASURE = """(selector) => [...document.querySelectorAll(selector)]
    .filter((element) => element.offsetParent !== null)
    .map((element) => {
        const box = element.getBoundingClientRect();
        return {what: element.outerHTML.slice(0, 80), height: box.height};
    })"""


class NarrowPhoneTests(PhoneBrowserTestCase):
    viewport = NARROW_PHONE

    def setUp(self):
        self.sam = person_with_password()
        super().setUp()
        self.context.close()
        self.context = self.new_context(email=self.sam.email, viewport=self.viewport)
        self.page = self.context.new_page()

    def assert_fits_a_narrow_phone(self, screen):
        width = self.page.evaluate("() => document.documentElement.scrollWidth")
        self.assertLessEqual(width, NARROW_PHONE["width"], f"{screen} scrolls sideways")
        targets = self.page.evaluate(MEASURE, TAPPABLE)
        self.assertTrue(targets, f"{screen} has nothing to press")
        for target in targets:
            with self.subTest(screen=screen, target=target["what"]):
                self.assertGreaterEqual(round(target["height"]), TAP_SIZE)

    def sign_in(self):
        page = self.page
        page.goto(self.url("/sign-in"))
        page.get_by_test_id("sign-in-password-input").fill(SAM_PASSWORD)
        page.get_by_test_id("sign-in-submit-button").click()
        page.wait_for_url(self.url("/"))

    def test_the_sign_in_page_fits(self):
        self.page.goto(self.url("/sign-in"))
        self.assertIn(self.sam.email, self.page.get_by_test_id("sign-in-email").inner_text())
        self.assert_fits_a_narrow_phone("sign-in")

    def test_the_passcode_settings_and_set_screens_fit(self):
        self.sign_in()
        for address in ("/passcode/settings", "/passcode/set"):
            self.page.goto(self.url(address))
            self.assert_fits_a_narrow_phone(address)

    def test_the_locked_passcode_screen_fits(self):
        self.sign_in()
        passcode_lock.set_passcode(self.sam, PASSCODE, PASSCODE)
        with clock_at(later(minutes=3)):
            self.page.goto(self.url("/"))
            self.page.get_by_test_id("passcode-form").wait_for()
            self.assert_fits_a_narrow_phone("passcode")
