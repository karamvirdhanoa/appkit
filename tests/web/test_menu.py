"""The shared menu draws the app's own items first, in order, then the kit's passcode
link, "Signed in as" line and sign-out form (BR1.6, functional-spec W4).

Lifted from the journal's `tests/sp1_untangle_screens/test_menu.py` at `6ef01aa`.
Written again for the kit: the app's own items are the example app's one menu item
(`start-notes-link`) in place of the journal's Export and My moods, and the made-up
menu setting names kit routes. The kit's items and their order are checked unchanged.
"""

import re

from django.test import TestCase, override_settings

from tests.access.helpers import MADE_UP_EMAIL
from tests.web.test_shared_pages_html import signed_in_owner

MADE_UP_MENU = [
    {"route": "note-list", "label": "Made-up notes", "test_id": "made-up-notes-link"},
    {"route": "passcode-settings", "label": "Made-up lock", "test_id": "Made_Up.Lock-Link"},
]
KIT_IDS = [
    "start-passcode-link",
    "start-signed-in-as",
    "start-sign-out-form",
    "start-sign-out-button",
]
MENU_BLOCK = re.compile(r'<div class="menu-list">(.*?)</div>\s*</details>', re.DOTALL)
TEST_IDS = re.compile(r'data-testid="([^"]+)"')


def menu_of(device):
    html = device.get("/").content.decode()
    return MENU_BLOCK.search(html)[1]


class MenuOrderTests(TestCase):
    def test_the_apps_items_come_first_then_the_kits(self):
        _, device = signed_in_owner()
        ids = TEST_IDS.findall(menu_of(device))
        self.assertEqual(ids, ["start-notes-link", *KIT_IDS])

    @override_settings(APPKIT_MENU_ITEMS=MADE_UP_MENU)
    def test_another_menu_setting_draws_those_items_first_with_their_labels(self):
        _, device = signed_in_owner()
        menu = menu_of(device)
        self.assertEqual(
            TEST_IDS.findall(menu), ["made-up-notes-link", "Made_Up.Lock-Link", *KIT_IDS]
        )
        self.assertIn(
            '<a class="menu-link tap-target" href="/" data-testid="made-up-notes-link">'
            "Made-up notes</a>",
            menu,
        )
        self.assertIn(
            'href="/passcode/settings" data-testid="Made_Up.Lock-Link">Made-up lock</a>', menu
        )
        self.assertNotIn("start-notes-link", menu)

    @override_settings(APPKIT_MENU_ITEMS=[])
    def test_with_no_app_items_only_the_kits_are_drawn(self):
        _, device = signed_in_owner()
        self.assertEqual(TEST_IDS.findall(menu_of(device)), KIT_IDS)


class KitItemsTests(TestCase):
    def test_the_passcode_text_and_the_signed_in_email(self):
        _, device = signed_in_owner(lock_on=False)
        menu = menu_of(device)
        self.assertIn('data-testid="start-passcode-link">Passcode lock: off</a>', menu)
        self.assertIn(f'Signed in as <span class="email-text">{MADE_UP_EMAIL}</span>', menu)

    def test_the_sign_out_form_carries_the_forged_request_token_and_works(self):
        _, device = signed_in_owner()
        device.handler.enforce_csrf_checks = True
        menu = menu_of(device)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', menu)
        self.assertIsNotNone(token)
        signed_out = device.post("/sign-out", {"csrfmiddlewaretoken": token[1]})
        self.assertRedirects(signed_out, "/sign-in", fetch_redirect_response=False)
