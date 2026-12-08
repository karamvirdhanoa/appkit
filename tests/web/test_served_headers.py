"""Every shared served file keeps the journal's content type and caching header, the
two unfilled page scripts are byte-identical to the journal's, and the shared style
sheet is the kit's only one (BR1.5, contract C1, NFR4.3, NFR4.5, review finding 7).

Built on the journal's `tests/sp1_untangle_screens/test_served_bytes.py` at `6ef01aa`,
with the shared files' rows of its baseline (`SERVED_FILES`) copied in below. Written
again for the kit:

- only the shared files are checked; the journal's six page scripts stay in the
  journal;
- the style sheet, phone script, passcode idle script and manifest are filled from the
  identity, so their bytes are checked against the journal's with the journal's names
  in `test_served_bytes.py`; here the kit's own served copies are checked for their
  content type and caching header;
- the icons are drawn from the identity's letter (BR2.8), so their bytes differ from
  the journal's fixed drawing on purpose (`test_icon_and_fill.py` checks them); their
  content type and caching header are the journal's;
- the phone keys check is the served-bytes check with the journal's names
  (`test_served_bytes.py`), and the kit's own keys are checked there too.

Made-up people only.
"""

import hashlib
from pathlib import Path

from django.test import TestCase
from django.urls import reverse

from tests.web.test_shared_pages_html import signed_in_owner

KIT_ROOT = Path(__file__).resolve().parents[2]
JS = "text/javascript; charset=utf-8"

# The journal's rows at 6ef01aa for the shared files: SHA-256, content type, caching.
JOURNAL_SERVED_FILES = {
    "app-css": (
        "94f741f4d31a5adf4e33417dbf99c19682bc916490f9e2306e21c15455a99b02",
        "text/css; charset=utf-8",
        "no-store",
    ),
    "icon-png": (
        "26d23420059e9e06e3d23b4bd911e05679dcc09136e69b1634bb2a28687d4c1b",
        "image/png",
        "no-store",
    ),
    "icon-svg": (
        "1c2f0406a566255f93ce3fca7425f6d21948e8dc523d261a9b80d53fc027bcf3",
        "image/svg+xml",
        "no-store",
    ),
    "invite-link-script": (
        "2231603602ab0235943b43ca87c4e24435aa725de8a77b9b88929fae60067622",
        JS,
        "no-store",
    ),
    "manifest": (
        "51a2648acde4631f97fdf0eadb188cf15c5198eeafa39dc8bac88b7d113e96f8",
        "application/manifest+json",
        "no-store",
    ),
    "passcode-eye-script": (
        "a2b35306112f2fc8ee5d305f816b5d3f34ddfc26b6de5d357df77e7a482fa2cc",
        JS,
        "no-store",
    ),
    "passcode-idle-script": (
        "9eaa8468f9ecdd782593260f778338d62c33a35baab124a950377dc152f9b6bc",
        JS,
        "no-store",
    ),
    "phone-copy-script": (
        "9de4f9c6bd649c252c004dafaba567636770412a2159440a7b3724b793b6119a",
        JS,
        "no-store",
    ),
}
UNFILLED = ("invite-link-script", "passcode-eye-script")


def served_files():
    """Each shared served file's SHA-256, content type and caching header, fetched by
    the signed-in made-up owner."""
    _, device = signed_in_owner()
    found = {}
    for name in JOURNAL_SERVED_FILES:
        response = device.get(reverse(name))
        found[name] = (
            hashlib.sha256(response.content).hexdigest(),
            response["Content-Type"],
            response["Cache-Control"],
        )
    return found


class ServedFilesTests(TestCase):
    def setUp(self):
        self.served = served_files()

    def test_the_unfilled_page_scripts_are_byte_identical(self):
        for name in UNFILLED:
            with self.subTest(script=name):
                self.assertEqual(self.served[name][0], JOURNAL_SERVED_FILES[name][0])

    def test_content_types_and_caching_headers_are_the_journals(self):
        for name, (_, content_type, caching) in JOURNAL_SERVED_FILES.items():
            with self.subTest(file=name):
                self.assertEqual(self.served[name][1:], (content_type, caching))

    def test_the_style_sheet_is_one_file(self):
        style_sheets = [
            path.relative_to(KIT_ROOT).as_posix()
            for part in ("appkit", "kitdemo", "kitproject")
            for path in (KIT_ROOT / part).rglob("*.css")
        ]
        self.assertEqual(style_sheets, ["appkit/web/assets/app.css"])

    def test_the_shared_assets_are_these_five(self):
        self.assertEqual(
            {path.name for path in (KIT_ROOT / "appkit" / "web" / "assets").iterdir()},
            {"app.css", "phone-copy.js", "passcode-idle.js", "passcode-eye.js", "invite-link.js"},
        )
