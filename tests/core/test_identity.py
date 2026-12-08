"""Reading and refusing the identity file (FR1.3, BR1.1 to BR1.3, BR2.5, NFR1.9, NFR2.4,
NFR4.13, NFR8.1; review R-07). Broken files are made-up ones in a temporary folder.

Lifted from the journal's `tests/sp2_untangle_identity/test_identity.py` at `6ef01aa`,
with import-only changes; the "today's journal names" checks read the kit's own made-up
identity instead, and the R-07 checks (where the file is looked for) are new.
"""

import dataclasses
import importlib.util
import shutil
import sys
import tomllib
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase

from appkit.core import identity as identity_module
from appkit.core.identity import AppIdentity, IdentityError, identity, load_identity
from appkit.testing.people import TokenClient, make_person
from tests.helpers import (
    KIT_VALUES,
    LEAVE_OUT,
    MADE_UP_VALUES,
    IdentityFolder,
    identity_values,
    toml_text,
)

KIT_ROOT = Path(__file__).resolve().parents[2]

# One broken value per patterned field, each the wrong shape.
BROKEN_VALUES = {
    "app_name": "",
    "short_name": "Made-Up",
    "accent_colour": "made-up-pink",
    "icon_letter": "jj",
    "env_prefix": "made_up_",
    "script_header": "Made-Up-Script",
    "database_file": "made-up.db",
    "log_prefix": "Made.Up",
    "phone_key_prefix": "Made_up",
    "web_address": "http://made-up.example.invalid/path",
}


class KitIdentityTests(SimpleTestCase):
    def test_the_kits_file_gives_its_made_up_names(self):
        self.assertEqual(dataclasses.asdict(load_identity()), KIT_VALUES | {"web_address": None})

    def test_the_kits_file_holds_no_web_address(self):
        self.assertIsNone(identity().web_address)

    def test_the_settings_keep_the_identity_read_at_start_up(self):
        self.assertIsInstance(settings.APPKIT_IDENTITY, AppIdentity)
        self.assertEqual(settings.APPKIT_IDENTITY, identity())

    def test_the_identity_cant_be_changed_once_read(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            identity().env_prefix = "MADEUP_"

    def test_the_reader_imports_nothing_from_django(self):
        source = identity_module.__loader__.get_source(identity_module.__name__)
        self.assertNotIn("django", source)


class WhereTheFileIsTests(SimpleTestCase):
    """The file sits in the folder that holds `appkit/` (BR2.5, review R-07)."""

    def test_the_kits_test_project_finds_the_file_at_the_kit_root(self):
        self.assertEqual(identity_module.REPO_ROOT, KIT_ROOT)
        self.assertTrue((identity_module.REPO_ROOT / "appkit").is_dir())

    def test_an_app_folder_holding_appkit_finds_the_apps_own_file(self):
        folder = IdentityFolder()
        self.addCleanup(folder.cleanup)
        core = folder.path / "appkit" / "core"
        core.mkdir(parents=True)
        shutil.copyfile(KIT_ROOT / "appkit" / "core" / "identity.py", core / "identity.py")
        folder.write(MADE_UP_VALUES)

        spec = importlib.util.spec_from_file_location("made_up_app_identity", core / "identity.py")
        module = importlib.util.module_from_spec(spec)
        self.addCleanup(sys.modules.pop, "made_up_app_identity", None)
        spec.loader.exec_module(module)

        self.assertEqual(module.REPO_ROOT, folder.path.resolve())
        found = module.load_identity()
        self.assertEqual(dataclasses.asdict(found), MADE_UP_VALUES | {"web_address": None})


class RefusalTests(SimpleTestCase):
    def setUp(self):
        self.folder = IdentityFolder()
        self.addCleanup(self.folder.cleanup)

    def refusal(self, values=None, text=None):
        path = self.folder.write(values, text)
        with self.assertRaises(IdentityError) as caught:
            load_identity(path)
        return str(caught.exception)

    def assert_names_only(self, message, field, value=None):
        self.assertTrue(message.startswith(f"app-identity.toml: {field} "), message)
        if value not in (None, ""):
            self.assertNotIn(str(value), message)

    def test_a_missing_file_is_refused_naming_the_file(self):
        with self.assertRaises(IdentityError) as caught:
            load_identity(self.folder.path / "app-identity.toml")
        self.assertEqual(str(caught.exception), "app-identity.toml: the file is missing")

    def test_a_file_that_cant_be_read_is_refused(self):
        with self.assertRaises(IdentityError) as caught:
            load_identity(self.folder.path)
        self.assertEqual(str(caught.exception), f"{self.folder.path.name}: the file can't be read")

    def test_a_file_that_isnt_toml_is_refused(self):
        message = self.refusal(text="schema_version = = 1\n")
        self.assertEqual(message, "app-identity.toml: the file isn't valid TOML")

    def test_a_file_with_no_version_is_refused(self):
        message = self.refusal(identity_values(schema_version=LEAVE_OUT))
        self.assertEqual(message, "app-identity.toml: schema_version is missing")

    def test_an_unknown_version_is_refused(self):
        for version in (2, 0, "1", True):
            with self.subTest(version=version):
                message = self.refusal(identity_values(schema_version=version))
                self.assertEqual(
                    message, "app-identity.toml: schema_version is not a known version"
                )

    def test_each_missing_field_is_refused_naming_it(self):
        for field in KIT_VALUES:
            with self.subTest(field=field):
                message = self.refusal(identity_values(**{field: LEAVE_OUT}))
                self.assertEqual(message, f"app-identity.toml: {field} is missing")

    def test_an_unknown_field_is_refused_naming_it(self):
        message = self.refusal(identity_values(made_up_colour="made-up-value"))
        self.assertEqual(message, "app-identity.toml: made_up_colour is not a known field")
        self.assertNotIn("made-up-value", message)

    def test_each_broken_value_is_refused_naming_only_its_field(self):
        for field, value in BROKEN_VALUES.items():
            with self.subTest(field=field):
                message = self.refusal(identity_values(**{field: value}))
                self.assert_names_only(message, field, value)

    def test_a_number_where_text_belongs_is_refused(self):
        message = self.refusal(identity_values(env_prefix=7))
        self.assertEqual(message, "app-identity.toml: env_prefix must be text")

    def test_an_app_name_too_long_is_refused(self):
        message = self.refusal(identity_values(app_name="M" * 41))
        self.assert_names_only(message, "app_name")

    def test_the_web_address_may_be_absent_or_well_formed(self):
        path = self.folder.write(identity_values())
        self.assertIsNone(load_identity(path).web_address)
        path = self.folder.write(identity_values(web_address="https://made-up.example.invalid"))
        self.assertEqual(load_identity(path).web_address, "https://made-up.example.invalid")

    def test_a_made_up_apps_file_is_read_with_its_own_names(self):
        path = self.folder.write(text=toml_text(MADE_UP_VALUES))
        found = load_identity(path)
        self.assertEqual((found.short_name, found.env_prefix), ("madeup", "MADEUP_"))


class ReadOnceTests(TestCase):
    def test_the_file_is_not_read_again_for_page_requests(self):
        make_person("made-up-owner@example.com", "made-up correct horse 4821", owner=True)
        real_load = tomllib.load
        with patch("appkit.core.identity.tomllib.load", side_effect=real_load) as reads:
            device = TokenClient()
            for address in ("/sign-in", "/sign-in", "/manifest.webmanifest", "/assets/app.css"):
                device.get(address)
        self.assertEqual(reads.call_count, 0)
