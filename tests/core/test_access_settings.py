"""Secure Access's start-up rules (BR5.3, BR5.8, NFR1.6, NFR1.9).

Each test loads the kit's test project settings file with made-up environment
variables.

Lifted from the journal's `tests/u2_secure_access/test_settings.py` at `6ef01aa`.
Written again for the kit: the settings file is `kitproject/settings.py` (through
`tests/core/test_run_settings.py`), the variable names carry the kit's `KIT_` prefix,
the laptop's database file is the kit's test identity's, and the middleware's path is
`appkit.access.middleware`.
"""

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from appkit.core.identity import identity
from tests.core.test_run_settings import (
    DEV_DB_PATH,
    LAPTOP_CLOUDFLARE,
    PREFIX,
    SECRET_VALUE,
    SITE_ADDRESS,
    development_settings,
    laptop_settings,
    load_settings,
)

LAPTOP_DB_FILE = identity().database_file


class LaptopCloudflareSettingsTests(SimpleTestCase):
    def test_laptop_mode_loads_the_cloudflare_settings(self):
        loaded = laptop_settings()
        self.assertEqual(loaded.CF_TEAM_DOMAIN, "made-up-team.cloudflareaccess.com")
        self.assertEqual(loaded.CF_ACCESS_AUD, "made-up-audience-tag")
        self.assertEqual(loaded.CF_KEYS_FILE, "/keys/cf-keys.json")
        self.assertIn("appkit.access.middleware.CloudflareTokenMiddleware", loaded.MIDDLEWARE)

    def test_each_cloudflare_setting_is_required_and_named_without_its_value(self):
        for name in LAPTOP_CLOUDFLARE:
            with self.subTest(name=name):
                environment = {
                    "DJANGO_SECRET_KEY": SECRET_VALUE,
                    f"{PREFIX}SITE_ADDRESS": SITE_ADDRESS,
                }
                environment |= {
                    key: value for key, value in LAPTOP_CLOUDFLARE.items() if key != name
                }
                with self.assertRaises(ImproperlyConfigured) as caught:
                    load_settings(**environment)
                self.assertIn(name, str(caught.exception))
                self.assertNotIn(SECRET_VALUE, str(caught.exception))

    def test_a_team_address_with_https_or_a_path_is_refused_without_quoting_it(self):
        for made_up_value in (
            "https://made-up.cloudflareaccess.com",
            "made-up/path",
            "madeuponeword",
        ):
            with self.subTest(value=made_up_value):
                with self.assertRaises(ImproperlyConfigured) as caught:
                    laptop_settings(CF_TEAM_DOMAIN=made_up_value)
                self.assertIn("CF_TEAM_DOMAIN", str(caught.exception))
                self.assertNotIn(made_up_value, str(caught.exception))

    def test_the_guessing_limit_settings_match_the_design(self):
        loaded = laptop_settings()
        self.assertEqual(loaded.AXES_FAILURE_LIMIT, 5)
        self.assertEqual(loaded.AXES_COOLOFF_TIME.total_seconds(), 15 * 60)
        self.assertEqual(loaded.AXES_LOCKOUT_PARAMETERS, ["username"])
        self.assertIs(loaded.AXES_RESET_ON_SUCCESS, True)
        self.assertIs(loaded.AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT, False)
        self.assertIs(loaded.AXES_DISABLE_ACCESS_LOG, True)
        self.assertEqual(loaded.AUTHENTICATION_BACKENDS[0], "axes.backends.AxesStandaloneBackend")
        self.assertEqual(loaded.MIDDLEWARE[-1], "axes.middleware.AxesMiddleware")


class DevelopmentRefusalTests(SimpleTestCase):
    def test_development_mode_needs_the_cloudflare_settings_too(self):
        """Changed by multi-tenancy (FR9.1): development has no skip any more."""
        loaded = development_settings()
        self.assertEqual(loaded.CF_TEAM_DOMAIN, "made-up-team.cloudflareaccess.com")
        for name in LAPTOP_CLOUDFLARE:
            with self.subTest(name=name):
                with self.assertRaisesMessage(ImproperlyConfigured, name):
                    development_settings(**{name: ""})

    def test_development_mode_refuses_the_site_address_without_quoting_it(self):
        with self.assertRaises(ImproperlyConfigured) as caught:
            development_settings(**{f"{PREFIX}SITE_ADDRESS": SITE_ADDRESS})
        self.assertIn(f"{PREFIX}SITE_ADDRESS", str(caught.exception))
        self.assertNotIn(SITE_ADDRESS, str(caught.exception))

    def test_development_mode_refuses_the_laptops_database_file(self):
        for path in (f"/data/{LAPTOP_DB_FILE}", rf"C:\made-up\{LAPTOP_DB_FILE}", ""):
            with self.subTest(path=path):
                with self.assertRaisesMessage(ImproperlyConfigured, f"{PREFIX}DB_PATH"):
                    development_settings(**{f"{PREFIX}DB_PATH": path})

    def test_development_mode_accepts_its_own_database_file(self):
        self.assertEqual(development_settings().DATABASES["default"]["NAME"], DEV_DB_PATH)

    def test_laptop_mode_keeps_the_laptops_database_file(self):
        loaded = laptop_settings(**{f"{PREFIX}DB_PATH": f"/data/{LAPTOP_DB_FILE}"})
        self.assertEqual(loaded.DATABASES["default"]["NAME"], f"/data/{LAPTOP_DB_FILE}")
