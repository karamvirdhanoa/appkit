"""The kit's security settings block keeps the journal's values at `6ef01aa` (lift
table; NFR1.12). New for the kit: the journal's values are written out here as
constants, with the journal's module paths moved under `appkit.`, as the lift table
says. Also the errors and the log format (BR2.1)."""

import json
import logging
import sys
from datetime import timedelta

from django.conf import settings
from django.test import SimpleTestCase

from appkit.core import security
from appkit.core.errors import StorageFailed
from appkit.core.logsetup import APP_LOGGER_PREFIX, EventFormatter

# The journal's values at 6ef01aa (moodjournal/settings.py), module paths moved under appkit.
JOURNAL_MIDDLEWARE = [
    "appkit.web.middleware.RequestTimingMiddleware",
    "appkit.web.middleware.PageProtectionMiddleware",
    "appkit.access.middleware.CloudflareTokenMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "appkit.access.middleware.WhoIsThisMiddleware",
    "appkit.access.middleware.SessionEndMiddleware",
    "appkit.web.middleware.SignInRequiredMiddleware",
    "appkit.access.lockgate.LockGateMiddleware",
    "axes.middleware.AxesMiddleware",
]
JOURNAL_VALUES = {
    "DEBUG": False,
    "AUTHENTICATION_BACKENDS": [
        "axes.backends.AxesStandaloneBackend",
        "django.contrib.auth.backends.ModelBackend",
    ],
    "AUTH_USER_MODEL": "access.Account",
    "PASSWORD_HASHERS": ["django.contrib.auth.hashers.Argon2PasswordHasher"],
    "AUTH_PASSWORD_VALIDATORS": [
        {
            "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
            "OPTIONS": {"min_length": 12},
        },
        {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    ],
    "LOGIN_URL": "/sign-in",
    "SESSION_COOKIE_AGE": 7 * 24 * 60 * 60,
    "SESSION_SAVE_EVERY_REQUEST": False,
    "SESSION_COOKIE_HTTPONLY": True,
    "SESSION_COOKIE_SAMESITE": "Lax",
    "CSRF_COOKIE_HTTPONLY": True,
    "CSRF_COOKIE_SAMESITE": "Lax",
    "SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https"),
    "AXES_ENABLED": True,
    "AXES_FAILURE_LIMIT": 5,
    "AXES_COOLOFF_TIME": timedelta(minutes=15),
    "AXES_LOCKOUT_PARAMETERS": ["username"],
    "AXES_USERNAME_CALLABLE": "appkit.access.guess_limit.account_name",
    "AXES_RESET_ON_SUCCESS": True,
    "AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT": False,
    "AXES_DISABLE_ACCESS_LOG": True,
    "AXES_ENABLE_ACCESS_FAILURE_LOG": False,
    "AXES_HANDLER": "appkit.access.guess_limit.FormFreeDatabaseHandler",
    "AXES_LOCKOUT_CALLABLE": "appkit.web.views.locked_out",
    "AXES_VERBOSE": False,
    "SILENCED_SYSTEM_CHECKS": ["axes.W006"],
    "MIDDLEWARE": JOURNAL_MIDDLEWARE,
}


class SecurityBlockTests(SimpleTestCase):
    def test_every_value_is_the_journals(self):
        for name, value in JOURNAL_VALUES.items():
            with self.subTest(name=name):
                self.assertEqual(getattr(security, name), value)

    def test_the_block_exports_exactly_these_names(self):
        self.assertEqual(sorted(security.__all__), sorted(JOURNAL_VALUES))

    def test_the_test_project_uses_the_block_unchanged(self):
        for name, value in JOURNAL_VALUES.items():
            with self.subTest(name=name):
                self.assertEqual(getattr(settings, name), value)

    def test_cookies_are_https_only_outside_development(self):
        self.assertTrue(security.secure_cookies(is_development=False))
        self.assertFalse(security.secure_cookies(is_development=True))
        self.assertTrue(settings.SESSION_COOKIE_SECURE)
        self.assertTrue(settings.CSRF_COOKIE_SECURE)

    def test_both_login_layers_are_in_the_chain_in_order(self):
        chain = security.MIDDLEWARE
        token = chain.index("appkit.access.middleware.CloudflareTokenMiddleware")
        sessions = chain.index("django.contrib.sessions.middleware.SessionMiddleware")
        sign_in = chain.index("appkit.web.middleware.SignInRequiredMiddleware")
        lock = chain.index("appkit.access.lockgate.LockGateMiddleware")
        self.assertLess(token, sessions)
        self.assertLess(sessions, sign_in)
        self.assertLess(sign_in, lock)


class ErrorsAndLogsTests(SimpleTestCase):
    def test_storage_failed_is_an_exception(self):
        self.assertTrue(issubclass(StorageFailed, Exception))

    def test_the_log_prefix_comes_from_the_identity(self):
        self.assertEqual(APP_LOGGER_PREFIX, "kittest")

    def test_the_apps_own_line_holds_the_event_name_only(self):
        record = logging.LogRecord("kittest.access", logging.INFO, __file__, 1, "made_up", (), None)
        self.assertEqual(EventFormatter().format(record), "INFO event=made_up")

    def test_another_librarys_line_is_reduced_to_its_logger_name(self):
        record = logging.LogRecord(
            "django.request", logging.WARNING, __file__, 1, "made-up words %s", ("alpaca",), None
        )
        line = EventFormatter().format(record)
        self.assertEqual(line, "WARNING event=library_log source=django.request")
        self.assertNotIn("alpaca", line)

    def test_an_error_kind_is_added_without_its_message(self):
        try:
            raise StorageFailed("made-up detail")
        except StorageFailed:
            record = logging.LogRecord(
                "kittest.access", logging.ERROR, __file__, 1, "save_failed", (), sys.exc_info()
            )
        line = EventFormatter().format(record)
        self.assertEqual(line, "ERROR event=save_failed error_kind=StorageFailed")
        self.assertNotIn("made-up detail", json.dumps(line))
