"""The run modes and safety settings (BR4.2, BR4.3, BR4.6, NFR1.3, NFR3.1, NFR9).

Each test loads the kit's test project settings file, built on `appkit.core.config`
and `appkit.core.security` the way an app builds its settings, with made-up
environment variables.

Lifted from the journal's `tests/u1_first_slice/test_settings.py` at `6ef01aa`.
Written again for the kit: the file loaded is `kitproject/settings.py`, the variable
names carry the kit's `KIT_` prefix, the site address is made up, and the test
database file is named after the kit's short name. Kept in the journal: the check
that gunicorn can load `moodjournal.wsgi` (the kit has no web server entry point; an
app has its own) and the check of the journal's own test settings module name.
"""

import copy
import importlib.util
import logging
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.test import SimpleTestCase, TestCase
from django.urls import NoReverseMatch, resolve, reverse
from django.urls.exceptions import Resolver404

from appkit.core.identity import identity, logger_name
from appkit.core.logsetup import EventFormatter

SETTINGS_FILE = Path(settings.BASE_DIR) / "kitproject" / "settings.py"
PREFIX = identity().env_prefix
SECRET_VALUE = "made-up-secret-value"
SITE_ADDRESS = "https://kittest.example.invalid"


def load_settings(**environment):
    module_name = "settings_under_test"
    spec = importlib.util.spec_from_file_location(module_name, SETTINGS_FILE)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, environment, clear=True):
        spec.loader.exec_module(module)
    return module


LAPTOP_CLOUDFLARE = {
    "CF_TEAM_DOMAIN": "made-up-team.cloudflareaccess.com",
    "CF_ACCESS_AUD": "made-up-audience-tag",
    "CF_KEYS_FILE": "/keys/cf-keys.json",
}
DEV_DB_PATH = "/data/dev-kittest.sqlite3"


def laptop_settings(**changes):
    environment = {"DJANGO_SECRET_KEY": SECRET_VALUE, f"{PREFIX}SITE_ADDRESS": SITE_ADDRESS}
    return load_settings(**(environment | LAPTOP_CLOUDFLARE | changes))


def development_settings(**changes):
    """Development mode sits behind its own Cloudflare Access application too, so it
    needs the Cloudflare settings (multi-tenancy FR9.1)."""
    environment = {
        "DJANGO_SECRET_KEY": SECRET_VALUE,
        f"{PREFIX}RUN_MODE": "development",
        f"{PREFIX}DB_PATH": DEV_DB_PATH,
    }
    return load_settings(**(environment | LAPTOP_CLOUDFLARE | changes))


class RunModeTests(SimpleTestCase):
    def test_laptop_mode_is_strict(self):
        loaded = laptop_settings(**{f"{PREFIX}RUN_MODE": "laptop"})
        self.assertEqual(loaded.RUN_MODE, "laptop")
        self.assertIs(loaded.SESSION_COOKIE_SECURE, True)
        self.assertIs(loaded.CSRF_COOKIE_SECURE, True)
        self.assertEqual(loaded.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(loaded.ALLOWED_HOSTS, ["kittest.example.invalid"])
        self.assertEqual(loaded.CSRF_TRUSTED_ORIGINS, [SITE_ADDRESS])

    def test_development_mode_relaxes_only_the_test_door(self):
        loaded = development_settings()
        self.assertEqual(loaded.RUN_MODE, "development")
        self.assertIs(loaded.SESSION_COOKIE_SECURE, False)
        # Development sits behind a real tunnel too, so its https header is trusted
        # as on the laptop.
        self.assertEqual(loaded.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(loaded.ALLOWED_HOSTS, ["127.0.0.1", "localhost"])

    def test_a_missing_or_unknown_mode_means_laptop(self):
        for mode in (None, "", "dev", "Development", "production"):
            with self.subTest(mode=mode):
                extra = {} if mode is None else {f"{PREFIX}RUN_MODE": mode}
                loaded = laptop_settings(**extra)
                self.assertEqual(loaded.RUN_MODE, "laptop")
                self.assertIs(loaded.SESSION_COOKIE_SECURE, True)

    def test_debug_pages_are_off_in_both_modes(self):
        self.assertIs(laptop_settings().DEBUG, False)
        self.assertIs(development_settings().DEBUG, False)


class RefusesToStartTests(SimpleTestCase):
    def test_no_secret_key_stops_both_modes(self):
        for mode in ("laptop", "development"):
            with self.subTest(mode=mode):
                with self.assertRaisesMessage(ImproperlyConfigured, "DJANGO_SECRET_KEY"):
                    load_settings(**{f"{PREFIX}RUN_MODE": mode, f"{PREFIX}DB_PATH": DEV_DB_PATH})

    def test_laptop_mode_needs_the_site_address(self):
        with self.assertRaisesMessage(ImproperlyConfigured, f"{PREFIX}SITE_ADDRESS"):
            load_settings(DJANGO_SECRET_KEY=SECRET_VALUE, **LAPTOP_CLOUDFLARE)

    def test_a_site_address_without_https_is_refused_without_quoting_it(self):
        made_up_value = "http://not-https.example.invalid"
        with self.assertRaises(ImproperlyConfigured) as caught:
            laptop_settings(**{f"{PREFIX}SITE_ADDRESS": made_up_value})
        self.assertIn(f"{PREFIX}SITE_ADDRESS", str(caught.exception))
        self.assertNotIn(made_up_value, str(caught.exception))


class SafetySettingsTests(SimpleTestCase):
    def test_argon2_is_the_only_hasher(self):
        self.assertEqual(
            laptop_settings().PASSWORD_HASHERS,
            ["django.contrib.auth.hashers.Argon2PasswordHasher"],
        )

    def test_the_minimum_password_length_is_twelve(self):
        validator = laptop_settings().AUTH_PASSWORD_VALIDATORS[0]
        self.assertEqual(validator["OPTIONS"], {"min_length": 12})

    def test_cookies_hide_from_page_code_and_other_sites(self):
        loaded = laptop_settings()
        self.assertIs(loaded.SESSION_COOKIE_HTTPONLY, True)
        self.assertEqual(loaded.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(loaded.SESSION_COOKIE_AGE, 7 * 24 * 60 * 60)
        self.assertIs(loaded.SESSION_SAVE_EVERY_REQUEST, False)

    def test_the_admin_site_is_absent(self):
        self.assertNotIn("django.contrib.admin", laptop_settings().INSTALLED_APPS)
        with self.assertRaises(NoReverseMatch):
            reverse("admin:index")
        with self.assertRaises(Resolver404):
            resolve("/admin/")

    def test_the_test_command_never_uses_the_real_settings(self):
        self.assertEqual(settings.SETTINGS_MODULE, "kitproject.test_settings")
        # The test database is a made-up file in the system's temporary folder.
        test_file = Path(tempfile.gettempdir()) / f"{identity().short_name}-test.sqlite3"
        self.assertEqual(Path(connection.settings_dict["NAME"]), test_file)
        self.assertNotEqual(test_file.name, identity().database_file)
        self.assertEqual(os.environ[f"{PREFIX}DB_PATH"], ":memory:")


class EventFormatterTests(SimpleTestCase):
    def format(self, name, message, *args, **extra):
        record = logging.LogRecord(name, logging.ERROR, __file__, 1, message, args, None)
        record.__dict__.update(extra)
        return EventFormatter().format(record)

    def test_an_app_event_shows_its_name_and_error_kind(self):
        line = self.format(logger_name("access"), "save_failed", error_kind="OperationalError")
        self.assertEqual(line, "ERROR event=save_failed error_kind=OperationalError")

    def test_a_library_message_is_reduced_to_its_source(self):
        line = self.format("django.request", "Bad request %s", "/notes?where=Made-up cafe")
        self.assertEqual(line, "ERROR event=library_log source=django.request")

    def test_an_exception_shows_only_its_kind(self):
        try:
            raise ValueError("Made-up note text")
        except ValueError:
            info = sys.exc_info()
        record = logging.LogRecord("django.request", logging.ERROR, __file__, 1, "Boom", (), info)
        line = EventFormatter().format(record)
        self.assertIn("error_kind=ValueError", line)
        self.assertNotIn("Made-up note text", line)


class SqliteSettingsTests(TestCase):
    def test_a_real_database_file_gets_the_durability_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            settings_dict = copy.deepcopy(connection.settings_dict)
            settings_dict["NAME"] = str(Path(folder) / "made-up.sqlite3")
            probe = DatabaseWrapper(settings_dict, alias="probe")
            try:
                with probe.cursor() as cursor:
                    self.assertEqual(cursor.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                    self.assertEqual(cursor.execute("PRAGMA synchronous").fetchone()[0], 2)
                    self.assertEqual(cursor.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
                self.assertEqual(probe.transaction_mode, "IMMEDIATE")
            finally:
                probe.close()
