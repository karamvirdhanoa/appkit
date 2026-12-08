"""The two-person test helpers (contract C7; BR7.3, NFR1.14).

- Outside a test run the helpers that use Django refuse, naming `APPKIT_TESTING`:
  at import, and again when used.
- Every key file the helpers write carries the test mark.
- The helpers feed the app's real Cloudflare check: a made-up token is accepted, and
  a token for another audience is refused. Nothing switches a check off.
- The contract's names and U2's names are both importable.

New for the kit (no journal source).
"""

import subprocess
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings

import appkit.testing as testing
from appkit.access.middleware import CloudflareTokenMiddleware, TokenRefused
from appkit.testing import cloudflare, people
from appkit.testing.people import TESTING_SETTING

KIT_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_NAMES = (
    "fake_cloudflare_keys",
    "cloudflare_token",
    "make_person",
    "signed_in_client",
    "TwoPersonTestCase",
    "route_sweep",
    "PhoneBrowserTestCase",
)
U2_NAMES = (
    "new_key_file",
    "make_token",
    "write_key_file",
    "TokenClient",
    "sign_in",
    "named_routes",
    "plain_addresses",
    "TwoPeopleBase",
    "require_testing",
    "BrowserTestCase",
)
# Imports each Django-using helper under bare settings with no APPKIT_TESTING.
REFUSAL_PROBE = """
import sys
sys.path.insert(0, sys.argv[1])
import django
from django.conf import settings
settings.configure(
    INSTALLED_APPS=[
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "django.contrib.sessions",
        "appkit.access",
        "axes",
    ],
    AUTH_USER_MODEL="access.Account",
)
django.setup()
for name in ("appkit.testing.people", "appkit.testing.browser"):
    try:
        __import__(name)
    except Exception as error:
        print(name, type(error).__name__, error)
    else:
        print(name, "imported")
"""


class ImportRefusalTests(SimpleTestCase):
    def test_outside_a_test_run_the_django_helpers_refuse_to_import(self):
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-c", REFUSAL_PROBE, str(KIT_ROOT)],
            capture_output=True,
            text=True,
            check=True,
            cwd=KIT_ROOT,
        )
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 2, result.stdout + result.stderr)
        for line in lines:
            with self.subTest(line=line):
                self.assertIn("ImproperlyConfigured", line)
                self.assertIn(TESTING_SETTING, line)
                self.assertNotIn("imported", line)

    def test_the_cloudflare_helper_loads_no_django(self):
        source = Path(cloudflare.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import django", source)
        self.assertNotIn("from django", source)


class UseRefusalTests(TestCase):
    @override_settings(APPKIT_TESTING=False)
    def test_each_helper_refuses_when_used_outside_a_test_run(self):
        refusals = {
            "require_testing": people.require_testing,
            "TokenClient": people.TokenClient,
            "make_person": lambda: people.make_person("made-up@example.invalid", "made-up pw"),
            "named_routes": people.named_routes,
            "route_sweep": lambda: people.route_sweep(None, []),
        }
        for name, use in refusals.items():
            with self.subTest(helper=name), self.assertRaises(ImproperlyConfigured) as caught:
                use()
            self.assertIn(TESTING_SETTING, str(caught.exception))

    @override_settings(APPKIT_TESTING="yes")
    def test_only_true_itself_switches_them_on(self):
        with self.assertRaises(ImproperlyConfigured):
            people.require_testing()


class TestMarkTests(SimpleTestCase):
    def test_every_key_file_written_carries_the_test_mark(self):
        folder, path = cloudflare.new_key_file()
        self.addCleanup(folder.cleanup)
        other_folder, other_path = cloudflare.fake_cloudflare_keys(keys=[])
        self.addCleanup(other_folder.cleanup)
        third = Path(folder.name) / "made-up-keys.json"
        cloudflare.write_key_file(third)
        for written in (path, other_path, third, cloudflare.SHARED_KEY_FILE):
            with self.subTest(file=Path(written).name):
                self.assertTrue(
                    cloudflare.is_test_key_file(Path(written).read_text(encoding="utf-8"))
                )

    def test_a_file_without_the_mark_is_not_taken_for_a_test_file(self):
        self.assertFalse(cloudflare.is_test_key_file('{"fetched_at": "x", "keys": []}'))
        self.assertFalse(cloudflare.is_test_key_file("{made-up"))
        self.assertFalse(cloudflare.is_test_key_file('["made-up"]'))

    def test_key_folders_are_temporary_and_named_after_the_app(self):
        folder = cloudflare.temporary_key_folder()
        self.addCleanup(folder.cleanup)
        self.assertIn("kittest-test-keys-", Path(folder.name).name)


class RealCheckTests(SimpleTestCase):
    def setUp(self):
        self.check = CloudflareTokenMiddleware(lambda request: None).check

    def test_a_made_up_token_passes_the_real_check(self):
        token = testing.cloudflare_token("made-up-person-a@example.invalid")
        self.assertEqual(self.check(token), "made-up-person-a@example.invalid")

    def test_a_token_for_another_audience_is_refused(self):
        with self.assertRaises(TokenRefused):
            self.check(cloudflare.make_token(aud=["made-up-other-audience"]))

    def test_a_token_signed_by_another_key_is_refused(self):
        with self.assertRaises(TokenRefused):
            self.check(cloudflare.make_token(key=cloudflare.new_signing_key()))


class NamesTests(SimpleTestCase):
    def test_the_contract_names_and_u2s_names_are_importable(self):
        for name in CONTRACT_NAMES + U2_NAMES:
            with self.subTest(name=name):
                self.assertIn(name, testing.__all__)
                self.assertIsNotNone(getattr(testing, name))

    def test_an_unknown_name_is_an_attribute_error(self):
        with self.assertRaises(AttributeError):
            testing.made_up_helper  # noqa: B018
