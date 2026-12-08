"""Filled with the journal's identity, the shared style sheet, phone script, passcode
idle script and home-screen manifest are exactly the bytes the journal serves at
`6ef01aa` (NFR4.18, BR2.7, BR2.9).

The reference is `tests/reference/journal-pages/`: the manifest in full, and each
larger file's SHA-256 and size. New for the kit; the journal's own check of its
served bytes (`tests/sp1_untangle_screens/test_served_bytes.py`) compared against a
baseline of its own.
"""

import hashlib
import json
from pathlib import Path

from django.test import SimpleTestCase, TestCase

from appkit.core.identity import AppIdentity, identity
from appkit.web import views
from appkit.web.fill import fill_script, fill_style_sheet
from appkit.web.icon import manifest_text
from tests.access.helpers import TokenClient
from tests.helpers import JOURNAL_VALUES

KIT_ROOT = Path(__file__).resolve().parents[2]
REFERENCE = KIT_ROOT / "tests" / "reference" / "journal-pages"
ASSETS = KIT_ROOT / "appkit" / "web" / "assets"
JOURNAL = AppIdentity(**JOURNAL_VALUES, web_address=None)


def reference(name):
    return json.loads((REFERENCE / "served-files.json").read_text(encoding="utf-8"))["files"][name]


def asset(name):
    return (ASSETS / name).read_text(encoding="utf-8")


def served_bytes(text):
    return text.encode("utf-8")


class JournalBytesTests(SimpleTestCase):
    def assert_same_as_the_journals(self, name, text):
        expected = reference(name)
        data = served_bytes(text)
        self.assertEqual(len(data), expected["size"], f"{name}: the size differs")
        self.assertEqual(hashlib.sha256(data).hexdigest(), expected["sha256"], name)

    def test_the_style_sheet_is_the_journals(self):
        text = fill_style_sheet(asset("app.css"), JOURNAL.accent_colour)
        self.assert_same_as_the_journals("app.css", text)

    def test_the_phone_script_is_the_journals(self):
        text = fill_script(asset("phone-copy.js"), JOURNAL, "phone-copy.js")
        self.assert_same_as_the_journals("phone-copy.js", text)

    def test_the_passcode_idle_script_is_the_journals(self):
        text = fill_script(asset("passcode-idle.js"), JOURNAL, "passcode-idle.js")
        self.assert_same_as_the_journals("passcode-idle.js", text)

    def test_the_manifest_is_the_journals(self):
        expected = (REFERENCE / "manifest.webmanifest").read_bytes()
        text = manifest_text("/", ("/assets/icon.svg", "/assets/icon.png"), JOURNAL)
        self.assertEqual(served_bytes(text), expected)


class KitIdentityTests(TestCase):
    """The kit's own test project serves the files filled with its own names."""

    def test_the_served_phone_script_carries_the_kits_names(self):
        app = identity()
        body = TokenClient().get("/assets/phone-copy.js").content.decode()
        self.assertEqual(body, views.PHONE_COPY_SCRIPT)
        self.assertIn(f'"{app.phone_key_prefix}-', body)
        self.assertIn(app.script_header, body)
        self.assertNotIn("__APPKIT_", body)
        self.assertNotIn("X-Mood-Script", body)

    def test_the_served_manifest_names_the_kits_test_app(self):
        manifest = json.loads(TokenClient().get("/manifest.webmanifest").content)
        self.assertEqual(manifest["name"], identity().app_name)
        self.assertEqual(manifest["start_url"], "/")

    def test_the_served_style_sheet_is_the_filled_one(self):
        body = TokenClient().get("/assets/app.css").content.decode()
        self.assertEqual(body, views.STYLE_SHEET)
