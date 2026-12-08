"""Settings for the kit's own test project, built the way an app builds its settings
on the kit: the kit's security block, the app's own apps and page lists (contract C2),
and everything else from environment variables. Only made-up values are ever given to
it, by `kitproject/test_settings.py`; it holds no secret and never runs anywhere.
"""

import os
import tempfile
from pathlib import Path

from appkit.core.config import (
    DEVELOPMENT,
    cloudflare_settings,
    database_path,
    dev_owner_email,
    refuse_laptop_settings_in_development,
    require,
    run_mode,
    site_hosts_and_origins,
)
from appkit.core.identity import identity
from appkit.core.security import *  # noqa: F403
from appkit.core.security import secure_cookies

BASE_DIR = Path(__file__).resolve().parent.parent

# The app's own names, from app-identity.toml beside appkit/ (contract C1).
APPKIT_IDENTITY = identity()

# The test helpers (appkit/testing/) work only when this is True. Fixed off here, in
# code; only kitproject/test_settings.py sets it True (contract C7).
APPKIT_TESTING = False

RUN_MODE = run_mode(os.environ)
IS_DEVELOPMENT = RUN_MODE == DEVELOPMENT

SECRET_KEY = require(os.environ, "DJANGO_SECRET_KEY")
refuse_laptop_settings_in_development(os.environ, RUN_MODE)
ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS = site_hosts_and_origins(os.environ, RUN_MODE)
CF_TEAM_DOMAIN, CF_ACCESS_AUD, CF_KEYS_FILE = cloudflare_settings(os.environ, RUN_MODE)
DEV_OWNER_EMAIL = dev_owner_email(os.environ, RUN_MODE)

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "appkit.access",
    "kitdemo",
    "appkit.web",
    "appkit.health",
    "axes",
]

# The test-only example app's pages (contract C2): its list is the home page, and its
# menu has one item before the kit's own.
APPKIT_EXTRA_OPEN_PAGES = []
APPKIT_EXTRA_OWNER_ONLY_PAGES = []
APPKIT_HOME_PAGE = "note-list"
APPKIT_MENU_ITEMS = [
    {"route": "note-list", "label": "My notes", "test_id": "start-notes-link"},
]
APPKIT_SIGNED_OUT_SCRIPTS = []

ROOT_URLCONF = "kitproject.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "appkit.web.context.signed_in_account",
                "appkit.web.context.passcode_lock",
            ]
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": database_path(os.environ, RUN_MODE),
        "OPTIONS": {
            "timeout": 5,
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;",
        },
        # Test runs only: a throwaway file in the system's temporary folder, in WAL
        # mode like an app's.
        "TEST": {
            "NAME": str(Path(tempfile.gettempdir()) / f"{APPKIT_IDENTITY.short_name}-test.sqlite3")
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_SECURE = secure_cookies(IS_DEVELOPMENT)
CSRF_COOKIE_SECURE = secure_cookies(IS_DEVELOPMENT)

LANGUAGE_CODE = "en"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"event": {"()": "appkit.core.logsetup.EventFormatter"}},
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "event",
        },
    },
    "root": {"handlers": ["stdout"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
    },
}
