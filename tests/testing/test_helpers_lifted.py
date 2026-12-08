"""The shared test helpers (FR1.5, BR5.1 to BR5.4, NFR1.10): they work only in a test
run, keep their key files in marked temporary folders, feed the real Cloudflare check,
and give a new app a two-person base with nothing of any app's data in it.

Lifted from the journal's `tests/sp2_untangle_identity/test_helpers.py` at `6ef01aa`.
Written again for the kit: the helpers are `appkit.testing`, the settings files are
`kitproject/`, the routes are the made-up `kitdemo` notes, and the browser names come
from the kit's test identity. Checks already in `tests/testing/test_helpers.py` are not
repeated. Kept in the journal: the check that its old U2 names still point at the
shared helpers, and the check that its `.dockerignore` leaves the helpers out (the kit
has no image until U4).
"""

import json
import re
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings

from appkit.access.cloudflare import parse_key_file
from appkit.core.identity import identity
from appkit.testing import cloudflare
from appkit.testing.browser import BROWSER_SETTING, STORAGE_ITEM, TAB_ITEM, chosen_browser
from appkit.testing.people import (
    Person,
    TokenClient,
    TwoPeopleBase,
    make_person,
    named_routes,
    plain_addresses,
    require_testing,
    sign_in,
)

KIT_ROOT = Path(__file__).resolve().parents[2]


def made_up(name):
    email = f"made-up-{name}@example.invalid"
    return make_person(email, f"made-up-{name}-password-7", name=name, words=(email,))


class OffOutsideTestsTests(SimpleTestCase):
    """With APPKIT_TESTING off, every Django-using helper refuses, naming the setting."""

    def assert_refused(self, action):
        with (
            override_settings(APPKIT_TESTING=False),
            self.assertRaisesMessage(ImproperlyConfigured, "APPKIT_TESTING"),
        ):
            action()

    def test_each_helper_refuses_when_used(self):
        person = Person("x", "made-up-x@example.invalid", "made-up", None)
        for action in (
            require_testing,
            TokenClient,
            lambda: sign_in(person),
            named_routes,
            plain_addresses,
            chosen_browser,
            lambda: TwoPeopleBase().set_up_people(),
            lambda: TwoPeopleBase().sign_in_both(),
        ):
            with self.subTest(action=getattr(action, "__name__", "lambda")):
                self.assert_refused(action)

    def test_a_test_class_refuses_to_set_up(self):
        class MadeUpTwoPeopleTests(TwoPeopleBase, SimpleTestCase):
            pass

        with override_settings(APPKIT_TESTING=False), self.assertRaises(ImproperlyConfigured):
            MadeUpTwoPeopleTests.setUpClass()

    def test_the_real_settings_fix_the_switch_off_in_code(self):
        text = (KIT_ROOT / "kitproject" / "settings.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^APPKIT_TESTING = (.+)$", text, re.MULTILINE), ["False"])
        self.assertNotIn("environ", re.search(r"^APPKIT_TESTING.*$", text, re.MULTILINE)[0])

    def test_only_the_test_settings_switch_it_on(self):
        text = (KIT_ROOT / "kitproject" / "test_settings.py").read_text(encoding="utf-8")
        self.assertIn("\nAPPKIT_TESTING = True\n", text)


class KeyFileTests(SimpleTestCase):
    def test_a_key_file_carries_the_test_mark(self):
        content = json.loads(cloudflare.key_file_text())
        self.assertIs(content[cloudflare.TEST_MARK_FIELD], True)

    def test_the_real_key_reader_ignores_the_mark(self):
        key_set = parse_key_file(cloudflare.key_file_text())
        self.assertEqual(list(key_set.keys), [cloudflare.KEY_ID])

    def test_its_own_key_files_land_in_a_temporary_folder_it_made(self):
        folder, path = cloudflare.new_key_file()
        self.addCleanup(folder.cleanup)
        temporary = Path(tempfile.gettempdir()).resolve()
        self.assertEqual(Path(path).resolve().parent.parent, temporary)
        self.assertTrue(Path(path).parent.name.startswith(f"{identity().short_name}-test-keys-"))

    def test_the_cloudflare_helpers_import_nothing_from_django(self):
        source = (KIT_ROOT / "appkit" / "testing" / "cloudflare.py").read_text(encoding="utf-8")
        self.assertNotIn("django", source)


class RealCheckTests(TestCase):
    def test_a_made_up_token_signs_in_through_the_real_check(self):
        device = sign_in(made_up("alex"))
        self.assertEqual(device.get("/").status_code, 200)

    def test_a_token_from_another_key_is_refused_by_the_real_check(self):
        other_key = cloudflare.new_signing_key()
        device = TokenClient(token=cloudflare.make_token(key=other_key))
        self.assertEqual(device.get("/sign-in").status_code, 403)

    def test_named_routes_and_plain_addresses_read_the_app(self):
        names = {name for name, _, _ in named_routes()}
        self.assertTrue({"sign-in", "note-list", "note-detail"} <= names)
        self.assertNotIn("note-detail", dict(plain_addresses()))


class MadeUpTwoPeopleTests(TwoPeopleBase, TestCase):
    """A new app's two-person test: accounts only, no app data."""

    def make_people(self):
        return (made_up("alex"), made_up("sam"))

    def rows_of(self, person):
        accounts = get_user_model().objects.filter(pk=person.account.pk)
        return list(accounts.values("email", "password"))

    def setUp(self):
        self.set_up_people()
        self.sign_in_both()

    def test_both_people_are_signed_in_on_their_own_devices(self):
        alex, sam = self.people
        self.assertIs(self.device_of(alex), self.alex_device)
        self.assertIs(self.device_of(sam), self.sam_device)
        self.assertIsNot(self.alex_device, self.sam_device)
        for viewer, _ in self.pairs():
            page = self.device_of(viewer).get("/").content.decode()
            self.assertIn(viewer.email, page)

    def test_neither_sees_the_others_email(self):
        for viewer, other in self.pairs():
            page = self.device_of(viewer).get("/").content.decode()
            self.assert_none_of_their_words(page, other)

    def test_one_persons_change_leaves_the_others_rows_unchanged(self):
        alex, sam = self.people
        accounts = get_user_model().objects
        accounts.filter(pk=alex.account.pk).update(email="made-up-new@example.invalid")
        self.assert_unchanged(sam)
        with self.assertRaises(AssertionError):
            self.assert_unchanged(alex)
        self.keep(alex)
        self.assert_unchanged(alex)

    def test_the_hooks_must_give_two_people(self):
        self.make_people = lambda: (self.people[0],)
        with self.assertRaisesMessage(AssertionError, "two people"):
            self.set_up_people()


class NotInTheAppTests(SimpleTestCase):
    def test_nothing_the_app_runs_imports_the_helpers(self):
        for folder in ("appkit", "kitdemo", "kitproject"):
            for path in (KIT_ROOT / folder).rglob("*.py"):
                # The kit's test settings sit in kitproject/ (the journal's sit in
                # tests/); they are for test runs only, so they may use the helpers.
                if "testing" in path.relative_to(KIT_ROOT).parts or path.name == "test_settings.py":
                    continue
                with self.subTest(path=path.name):
                    self.assertNotIn("appkit.testing", path.read_text(encoding="utf-8"))

    def test_the_browser_names_come_from_the_identity(self):
        self.assertEqual(BROWSER_SETTING, "KIT_TEST_BROWSER")
        self.assertEqual((STORAGE_ITEM, TAB_ITEM), ("kittest-unsaved-entry", "kittest-tab"))
