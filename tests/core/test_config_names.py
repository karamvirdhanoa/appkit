"""The settings' variable names are the identity's prefix plus a fixed suffix, and a
missing run mode still means laptop mode (BR1.5, BR2.6, NFR4.16). Made-up values only.

Lifted from the journal's `tests/sp2_untangle_identity/test_config_names.py` at
`6ef01aa`, with import-only changes: the module is `appkit.core.config`, the repo's own
names are the kit's made-up `KIT_` ones, and the journal's `MOOD_` names are checked
through the journal's identity values passed in.
"""

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from appkit.core import config
from appkit.core.identity import AppIdentity
from tests.helpers import JOURNAL_VALUES, MADE_UP_VALUES

MADE_UP_APP = AppIdentity(**MADE_UP_VALUES)
JOURNAL_APP = AppIdentity(**JOURNAL_VALUES)
SUFFIXES = ("RUN_MODE", "SITE_ADDRESS", "DEV_SITE_ADDRESS", "DEV_OWNER_EMAIL", "DB_PATH")


class KitNameTests(SimpleTestCase):
    def test_each_name_carries_the_kits_prefix(self):
        names = [config.setting_name(suffix) for suffix in SUFFIXES]
        self.assertEqual(
            names,
            [
                "KIT_RUN_MODE",
                "KIT_SITE_ADDRESS",
                "KIT_DEV_SITE_ADDRESS",
                "KIT_DEV_OWNER_EMAIL",
                "KIT_DB_PATH",
            ],
        )

    def test_the_laptop_database_is_the_kits(self):
        self.assertEqual(config.default_db_path(), "/data/kittest.sqlite3")

    def test_a_missing_or_unknown_run_mode_means_laptop(self):
        self.assertEqual(config.run_mode({}), config.LAPTOP)
        self.assertEqual(config.run_mode({"KIT_RUN_MODE": "made-up"}), config.LAPTOP)
        self.assertEqual(config.run_mode({"KIT_RUN_MODE": "development"}), config.DEVELOPMENT)

    def test_development_refuses_the_laptop_database_naming_the_full_variable(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "KIT_DB_PATH names the laptop's"):
            config.database_path({"KIT_DB_PATH": "/made-up/kittest.sqlite3"}, config.DEVELOPMENT)

    def test_the_cloudflare_names_have_no_prefix(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "CF_TEAM_DOMAIN must be set"):
            config.cloudflare_settings({"KIT_CF_TEAM_DOMAIN": "made-up.example"}, config.LAPTOP)


class JournalNameTests(SimpleTestCase):
    """The journal's identity still gives today's journal names through the kit."""

    def test_each_name_is_the_journals(self):
        names = [config.setting_name(suffix, JOURNAL_APP) for suffix in SUFFIXES]
        self.assertEqual(
            names,
            [
                "MOOD_RUN_MODE",
                "MOOD_SITE_ADDRESS",
                "MOOD_DEV_SITE_ADDRESS",
                "MOOD_DEV_OWNER_EMAIL",
                "MOOD_DB_PATH",
            ],
        )

    def test_the_journals_laptop_database(self):
        self.assertEqual(config.default_db_path(JOURNAL_APP), "/data/journal.sqlite3")


class MadeUpAppNameTests(SimpleTestCase):
    """Another app's prefix is read, and the kit's is not."""

    def test_the_run_mode_is_read_with_the_apps_prefix(self):
        environ = {"MADEUP_RUN_MODE": "development", "KIT_RUN_MODE": "laptop"}
        self.assertEqual(config.run_mode(environ, MADE_UP_APP), config.DEVELOPMENT)
        self.assertEqual(config.run_mode({"KIT_RUN_MODE": "development"}, MADE_UP_APP), "laptop")

    def test_the_site_address_is_read_with_the_apps_prefix(self):
        environ = {"MADEUP_SITE_ADDRESS": "https://made-up.example.invalid"}
        hosts, origins = config.site_hosts_and_origins(environ, config.LAPTOP, MADE_UP_APP)
        self.assertEqual(hosts, ["made-up.example.invalid"])
        self.assertEqual(origins, ["https://made-up.example.invalid"])
        with self.assertRaisesMessage(ImproperlyConfigured, "MADEUP_SITE_ADDRESS must be set"):
            config.site_hosts_and_origins({}, config.LAPTOP, MADE_UP_APP)

    def test_the_database_file_is_the_apps(self):
        self.assertEqual(
            config.database_path({}, config.LAPTOP, MADE_UP_APP), "/data/madeup.sqlite3"
        )
        with self.assertRaisesMessage(ImproperlyConfigured, "MADEUP_DB_PATH names"):
            config.database_path({}, config.DEVELOPMENT, MADE_UP_APP)
        # The kit's file name is not another app's laptop file.
        found = config.database_path(
            {"MADEUP_DB_PATH": "/d/kittest.sqlite3"}, config.DEVELOPMENT, MADE_UP_APP
        )
        self.assertEqual(found, "/d/kittest.sqlite3")

    def test_the_development_settings_use_the_apps_prefix(self):
        environ = {"MADEUP_DEV_OWNER_EMAIL": "Made-Up@Example.Invalid", "MADEUP_SITE_ADDRESS": "x"}
        self.assertEqual(
            config.dev_owner_email(environ, config.DEVELOPMENT, MADE_UP_APP),
            "made-up@example.invalid",
        )
        with self.assertRaisesMessage(ImproperlyConfigured, "MADEUP_SITE_ADDRESS is set"):
            config.refuse_laptop_settings_in_development(environ, config.DEVELOPMENT, MADE_UP_APP)
