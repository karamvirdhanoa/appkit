"""The shared page scripts send only the identity's header, and the phone script
stores under the identity's keys, as served (BR2.2, NFR4.12).

Lifted from the journal's `tests/sp2_untangle_identity/test_script_consistency.py` at
`6ef01aa`. Written again for the kit: since U3 fills the scripts from the identity, the
checks read the scripts as the kit serves them, not the files on disk; the sending
scripts are the shared ones (the journal's `entries.js` and `export.js` stay in the
journal), and there are five shared scripts instead of the journal's ten.
"""

import re

from django.test import SimpleTestCase, TestCase

from appkit.core.identity import identity
from tests.access.helpers import TokenClient, make_owner

SCRIPT_ADDRESSES = {
    "invite-link.js": "/assets/invite-link.js",
    "passcode-eye.js": "/assets/passcode-eye.js",
    "passcode-idle.js": "/assets/passcode-idle.js",
    "phone-copy.js": "/assets/phone-copy.js",
}
# The header a script puts on the requests it sends itself.
HEADER_IN_SCRIPT = re.compile(r'headers:\s*\{\s*"([^"]+)":\s*"1"\s*\}')
# A name the phone script stores the draft or the tab under.
STORAGE_NAME = re.compile(r'var (ITEM|TAB_ITEM) = "([^"]+)";')
# The shared scripts that send the header.
SENDING_SCRIPTS = {"passcode-idle.js", "phone-copy.js"}


def served_scripts():
    # The made-up person has an account, so the who-is-this check lets the scripts through.
    make_owner()
    device = TokenClient()
    return {
        name: device.get(address).content.decode() for name, address in SCRIPT_ADDRESSES.items()
    }


class ScriptConsistencyTests(TestCase):
    def test_every_header_a_script_sends_is_the_identitys(self):
        senders = set()
        for name, text in served_scripts().items():
            headers = HEADER_IN_SCRIPT.findall(text)
            if headers:
                senders.add(name)
            with self.subTest(script=name):
                self.assertEqual(set(headers) - {identity().script_header}, set())
        self.assertEqual(senders, SENDING_SCRIPTS)

    def test_the_phone_storage_keys_are_the_identitys(self):
        prefix = identity().phone_key_prefix
        self.assertEqual(
            dict(STORAGE_NAME.findall(served_scripts()["phone-copy.js"])),
            {"ITEM": f"{prefix}-unsaved-entry", "TAB_ITEM": f"{prefix}-tab"},
        )


class CatchesTests(SimpleTestCase):
    def test_a_different_header_would_be_caught(self):
        made_up = 'fetch(a, { headers: { "X-Made-Up-Script": "1" } })'
        self.assertNotEqual(HEADER_IN_SCRIPT.findall(made_up), [identity().script_header])
