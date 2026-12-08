"""No address makes an account (US1.5, BR9.1, BR9.2, NFR2).

Lifted from the journal's `tests/u2_secure_access/test_account_separation.py` at
`6ef01aa`: the shared part. Written again for the kit: the known addresses are the
kit's shared ones and the made-up `kitdemo` notes in place of the journal's. Kept in
the journal: its two-account entry checks, which the kit proves for its example app in
`tests/kitdemo/test_two_people.py` (each list shows only its own notes, and a posted
owner is ignored).
"""

from django.test import TestCase
from django.urls import get_resolver

from appkit.access.models import Account
from appkit.testing.people import TokenClient

KNOWN_ADDRESSES = {
    # The kit's shared addresses. None creates an account by itself: only a working
    # one-time link made by the owner, for the checked email, does (BR3.1).
    "sign-in",
    "sign-out",
    "invite",
    "invite/new-link",
    "join/<str:link>",
    "assets/invite-link.js",
    "passcode",
    "passcode/forgot",
    "passcode/new",
    "passcode/status",
    "passcode/settings",
    "passcode/set",
    "passcode/change",
    "passcode/turn-off",
    "assets/passcode-idle.js",
    "assets/passcode-eye.js",
    "assets/phone-copy.js",
    "assets/app.css",
    "assets/icon.svg",
    "assets/icon.png",
    "manifest.webmanifest",
    # The made-up example app's two addresses.
    "",
    "notes/<int:note_id>",
}


class NoAccountCreationTests(TestCase):
    client_class = TokenClient

    def test_the_app_has_only_its_known_addresses(self):
        addresses = {
            str(pattern.pattern) for pattern in get_resolver().url_patterns[0].url_patterns
        }
        self.assertEqual(addresses, KNOWN_ADDRESSES)

    def test_no_address_creates_an_account(self):
        for address in ("/sign-up", "/register", "/accounts/signup", "/admin/", "/sign-in"):
            with self.subTest(address=address):
                self.client.post(address, {"username": "made-up-new", "password": "made-up-pw-123"})
        self.assertEqual(Account.objects.count(), 0)

    def test_sign_up_style_addresses_dont_exist(self):
        for address in ("/sign-up", "/register", "/accounts/signup"):
            with self.subTest(address=address):
                self.assertEqual(self.client.get(address).status_code, 404)
