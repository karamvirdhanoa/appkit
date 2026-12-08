"""W9 An invited person gets every feature but the invite pages (US4.1 AC4.1.4; BR3.3;
NFR1.1).

Sam reaches every named page the owner reaches, with the same reply, except the two
invite pages (`invite`, `invite-new-link`), which give Sam the ordinary "page not
found", exactly like an address that doesn't exist, and change nothing. Made-up people
and data only.

Lifted from the journal's `tests/mt5_private_everywhere/test_invited_features.py` at
`6ef01aa`. Written again for the kit: the app pages are the made-up `kitdemo` notes,
and Sam's feature use is saving a note. Kept in the journal: using My moods and the
export as Sam (journal features).
"""

from appkit.access.models import Account, Invite
from appkit.testing.people import plain_addresses
from kitdemo.models import Note
from tests.web.two_people import TwoPeopleTestCase

OWNER_ONLY = {"invite", "invite-new-link"}
NO_SUCH_PAGE = "/no-such-page"


class InvitedFeaturesTests(TwoPeopleTestCase):
    def test_sam_reaches_every_page_the_owner_does_but_the_invite_pages(self):
        compared = []
        for name, address in plain_addresses():
            if name == "sign-out":
                continue
            with self.subTest(page=name):
                owners = self.device_of(self.owner).get(address)
                sams = self.device_of(self.sam).get(address)
                if name in OWNER_ONLY:
                    self.assertIn(owners.status_code, (200, 302))
                    self.assertEqual(sams.status_code, 404)
                else:
                    self.assertEqual(sams.status_code, owners.status_code)
                    compared.append(name)
        for name in ("note-list", "passcode-settings"):
            self.assertIn(name, compared)

    def test_the_invite_pages_give_sam_the_ordinary_not_found(self):
        sam = self.device_of(self.sam)
        missing = sam.get(NO_SUCH_PAGE)
        self.assertEqual(missing.status_code, 404)
        for method, address, data in (
            ("get", "/invite", None),
            ("post", "/invite", {"email": "made-up-new@example.invalid"}),
            ("get", "/invite/new-link", None),
            ("post", "/invite/new-link", {"email": self.owner.email}),
        ):
            with self.subTest(method=method, address=address):
                page = getattr(sam, method)(address, data or {})
                self.assertEqual(page.status_code, 404)
                self.assertEqual(page.content, missing.content)
        self.assertFalse(Invite.objects.exists())
        self.assertEqual(Account.objects.count(), 2)
        self.assert_unchanged(self.owner)

    def test_sam_uses_the_apps_features_as_the_owner_does(self):
        sam = self.device_of(self.sam)
        saved = sam.post("/", {"text": "Made-up Sam feature note"})
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(Note.objects.get(text="Made-up Sam feature note").owner_id, self.sam.pk)
        self.assertEqual(sam.get("/passcode/settings").status_code, 200)
        self.assert_unchanged(self.owner)
