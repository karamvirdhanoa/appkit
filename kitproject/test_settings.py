"""Made-up settings for the kit's tests: laptop mode, a throwaway database and key.

Every value here is made up. A test run needs no `.env` file and can never open a
real database. The Cloudflare settings point at a made-up team and a key file signed
with a key made for this run only.
"""

import os
import secrets

from appkit.core.identity import identity
from appkit.testing.cloudflare import AUDIENCE, SHARED_KEY_FILE, TEAM_DOMAIN

_PREFIX = identity().env_prefix

os.environ["DJANGO_SECRET_KEY"] = secrets.token_urlsafe(50)
os.environ[f"{_PREFIX}RUN_MODE"] = "laptop"
os.environ[f"{_PREFIX}SITE_ADDRESS"] = "https://kittest.example.invalid"
os.environ[f"{_PREFIX}DB_PATH"] = ":memory:"
os.environ["CF_TEAM_DOMAIN"] = TEAM_DOMAIN
os.environ["CF_ACCESS_AUD"] = AUDIENCE
os.environ["CF_KEYS_FILE"] = str(SHARED_KEY_FILE)

from kitproject.settings import *  # noqa: E402, F403
from kitproject.settings import LOGGING  # noqa: E402

# The only place the test helpers (appkit/testing/) are switched on (C7).
APPKIT_TESTING = True

# Keep test output readable. Tests that check log lines attach their own handler.
LOGGING["handlers"]["stdout"] = {"class": "logging.NullHandler"}
