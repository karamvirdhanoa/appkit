"""The shared page scripts are files served by the app (BR2.1, C6, C8, NFR3).

The phone script may send the save to the app's own address and use its two storage
items, and nothing else on the phone. Its behaviour in a real browser is covered by
the browser tests.

Lifted from the journal's `tests/u1_first_slice/test_page_script.py` at `6ef01aa`: the
shared parts only. Written again for the kit: the storage item names are the kit's
test identity's (`kittest-...`) in place of `journal-...`, and the page checked is the
made-up `kitdemo` notes list. Kept in the journal: the entry form, local time, My moods
and My entries scripts and the pages that load them (journal pages and scripts), with
My entries' one session-storage key.
"""

import re

from django.test import TestCase

from appkit.core.identity import identity
from appkit.testing.people import TokenClient
from tests.access.helpers import OWNER_PASSWORD, make_owner

PHONE_SCRIPT = "/assets/phone-copy.js"
SHARED_SCRIPTS = (
    PHONE_SCRIPT,
    "/assets/passcode-idle.js",
    "/assets/passcode-eye.js",
    "/assets/invite-link.js",
)


class PageScriptTests(TestCase):
    client_class = TokenClient

    def sign_in(self):
        make_owner()
        self.client.post("/sign-in", {"password": OWNER_PASSWORD})

    def script(self, address):
        return self.client.get(address).content.decode()

    def test_the_scripts_are_served_with_the_right_type(self):
        self.sign_in()
        for address in SHARED_SCRIPTS:
            with self.subTest(address=address):
                response = self.client.get(address)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "text/javascript; charset=utf-8")
                self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_the_phone_script_sends_once_and_uses_only_its_two_storage_items(self):
        """The draft in local storage and the tab-only item in this tab's session
        storage (security-design.md, What Is Stored on the Phone)."""
        self.sign_in()
        script = self.script(PHONE_SCRIPT)
        self.assertEqual(script.count("fetch("), 1)
        self.assertIn("fetch(f.action, {", script)
        self.assertIn('credentials: "same-origin"', script)
        prefix = identity().phone_key_prefix
        names = dict(re.findall(r'var (ITEM|TAB_ITEM) = "([^"]+)"', script))
        self.assertEqual(names, {"ITEM": f"{prefix}-unsaved-entry", "TAB_ITEM": f"{prefix}-tab"})
        for storage, name in (("localStorage", "ITEM"), ("sessionStorage", "TAB_ITEM")):
            with self.subTest(storage=storage):
                calls = re.findall(rf"{storage}\.(\w+)\(([^)]*)\)", script)
                self.assertTrue(calls)
                self.assertEqual({argument.split(",")[0] for _, argument in calls}, {name})
                self.assertEqual({call for call, _ in calls}, {"getItem", "setItem", "removeItem"})
                # Every use of the storage is one of those calls: nothing reaches it another way.
                self.assertEqual(script.count(storage), len(calls))
        for never in (
            "indexedDB",
            "cookie",
            "caches",
            "serviceWorker",
            "XMLHttpRequest",
            "sendBeacon",
            "WebSocket",
            "innerHTML",
            "eval(",
        ):
            with self.subTest(call=never):
                self.assertNotIn(never, script)

    def test_no_script_writes_page_code(self):
        self.sign_in()
        for address in SHARED_SCRIPTS:
            script = self.script(address)
            for unsafe in (
                "innerHTML",
                "outerHTML",
                "insertAdjacentHTML",
                "document.write",
                "eval(",
            ):
                with self.subTest(address=address, call=unsafe):
                    self.assertNotIn(unsafe, script)

    def test_a_page_loads_only_the_apps_own_scripts(self):
        self.sign_in()
        content = self.client.get("/").content.decode()
        self.assertEqual(re.findall(r'<script[^>]*src="([^"]+)"', content), [PHONE_SCRIPT])
        self.assertEqual(len(re.findall(r"<script\b", content)), 1)
        self.assertNotIn("http://", content)
        self.assertNotIn("https://", content)

    def test_a_script_address_that_does_not_exist_is_not_found(self):
        self.sign_in()
        self.assertEqual(self.client.get("/assets/nothing-here.js").status_code, 404)
