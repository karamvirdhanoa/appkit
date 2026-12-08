"""The shared menu on a phone: a wide panel whose rows never wrap (design-system.md).
Runs in Firefox and Chromium (tagged `browser`).

Lifted from the journal's `tests/mt4_shared_phone/test_browser_start_menu.py` at
`6ef01aa`. Written again for the kit: the menu is opened on the made-up `kitdemo`
notes list, the owner is signed in with the kit base's `sign_in_as`, and the number of
rows is the app's own menu items plus the kit's passcode link and sign-out button (the
journal's menu has its own items).
"""

from django.conf import settings

from appkit.testing.browser import WAIT_MS, BrowserTestCase
from tests.access.helpers import make_owner

MEASURE = """() => {
  const panel = document.querySelector('.menu-list').getBoundingClientRect();
  const rows = [...document.querySelectorAll('.menu-link, .menu-list .quiet-button')]
    .map(row => row.getBoundingClientRect().height);
  return {left: panel.left, right: panel.right, width: panel.width, rows,
          page: document.documentElement.clientWidth};
}"""


class StartMenuPhoneTests(BrowserTestCase):
    def open_menu(self, width, scheme="light"):
        owner = make_owner()
        self.context.close()
        self.context = self.new_context(
            viewport={"width": width, "height": 700}, color_scheme=scheme
        )
        self.page = self.context.new_page()
        self.page.set_default_timeout(WAIT_MS)
        self.sign_in_as(owner)
        self.page.goto(self.url("/"))
        self.page.get_by_test_id("start-menu-button").click()
        return self.page.evaluate(MEASURE)

    def test_the_menu_is_wide_and_stays_on_a_320_pixel_screen(self):
        box = self.open_menu(320)
        self.assertGreaterEqual(box["left"], 0)
        self.assertLessEqual(box["right"], box["page"])
        self.assertGreaterEqual(box["width"], 270)

    def test_no_row_wraps_and_each_is_a_full_size_tap_target(self):
        for width in (320, 1280):
            with self.subTest(width=width):
                box = self.open_menu(width)
                self.assertEqual(len(box["rows"]), len(settings.APPKIT_MENU_ITEMS) + 2)
                for height in box["rows"]:
                    self.assertGreaterEqual(height, 44)
                    self.assertLessEqual(height, 56)

    def test_the_account_stays_right_above_sign_out(self):
        self.open_menu(320)
        page = self.page
        email = page.get_by_test_id("start-signed-in-as").bounding_box()
        sign_out = page.get_by_test_id("start-sign-out-button").bounding_box()
        self.assertLess(email["y"], sign_out["y"])
        self.assertLess(sign_out["y"] - (email["y"] + email["height"]), 20)
