"""Reads the app's settings from environment variables.

A problem with a setting stops the app and names the setting, never its value.

The variables' names start with the app's own prefix from the identity file
(`env_prefix`, written `<P>` in the contracts), followed by a fixed suffix; the
laptop's database file name is the identity's `database_file` (FR1.3, BR1.5). The
Cloudflare settings (`CF_*`) have no prefix. Each function takes an optional
identity, and uses the repo's own when given none. A missing `<P>RUN_MODE` means
laptop mode, the strict one (BR2.6).
"""

import re
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from appkit.core.identity import identity as repo_identity

DEVELOPMENT = "development"
LAPTOP = "laptop"

DEV_HOSTS = ["127.0.0.1", "localhost"]
DEV_ORIGINS = ["http://127.0.0.1:8000", "http://localhost:8000"]

# The fixed suffixes after the app's prefix.
RUN_MODE = "RUN_MODE"
SITE_ADDRESS = "SITE_ADDRESS"
DEV_SITE_ADDRESS = "DEV_SITE_ADDRESS"
DEV_OWNER_EMAIL = "DEV_OWNER_EMAIL"
DB_PATH = "DB_PATH"

# The laptop's database folder, inside the container's own volume.
DATA_FOLDER = "/data"

# A bare host name such as example-team.cloudflareaccess.com.
HOST_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def setting_name(suffix, app=None):
    """The full variable name: the app's prefix and the fixed suffix."""
    return (app or repo_identity()).env_prefix + suffix


def laptop_db_file_name(app=None):
    """The laptop's database file name. Development mode refuses to open it (BR5.8)."""
    return (app or repo_identity()).database_file


def default_db_path(app=None):
    return f"{DATA_FOLDER}/{laptop_db_file_name(app)}"


def run_mode(environ, app=None):
    """Return the run mode. Missing or unrecognised means laptop, the strict one."""
    return DEVELOPMENT if environ.get(setting_name(RUN_MODE, app)) == DEVELOPMENT else LAPTOP


def require(environ, name):
    """Return a required setting, or stop the app naming the missing setting."""
    value = environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"{name} must be set before the app can start.")
    return value


def site_hosts_and_origins(environ, mode, app=None):
    """Return the allowed hosts and origins for the forged-request check.

    Development mode allows this computer's own address, for the automatic tests,
    plus its own tunnel address from <prefix>DEV_SITE_ADDRESS when set. It never
    reads the laptop's <prefix>SITE_ADDRESS. Laptop mode never reads the
    development address.
    """
    if mode == DEVELOPMENT:
        hosts, origins = list(DEV_HOSTS), list(DEV_ORIGINS)
        dev_address = setting_name(DEV_SITE_ADDRESS, app)
        if environ.get(dev_address, "").strip():
            host, origin = _https_address(environ, dev_address)
            hosts.append(host)
            origins.append(origin)
        return hosts, origins

    host, origin = _https_address(environ, setting_name(SITE_ADDRESS, app))
    return [host], [origin]


def _https_address(environ, name):
    """Return the host and origin of a required full https:// address setting."""
    address = urlsplit(require(environ, name))
    if address.scheme != "https" or not address.hostname:
        raise ImproperlyConfigured(
            f"{name} must be a full https:// address before the app can start."
        )
    return address.hostname, f"{address.scheme}://{address.netloc}"


def dev_owner_email(environ, mode, app=None):
    """The owner's email for the development seed only. Empty in laptop mode."""
    if mode != DEVELOPMENT:
        return ""
    return environ.get(setting_name(DEV_OWNER_EMAIL, app), "").strip().lower()


def database_path(environ, mode, app=None):
    """Return the database path. Development mode refuses the laptop's file (BR5.8)."""
    name = setting_name(DB_PATH, app)
    path = environ.get(name, "").strip() or default_db_path(app)
    if mode == DEVELOPMENT and _file_name(path) == laptop_db_file_name(app):
        raise ImproperlyConfigured(
            f"{name} names the laptop's database file, so development mode won't start."
        )
    return path


def refuse_laptop_settings_in_development(environ, mode, app=None):
    """Stop development mode if the laptop's site address is set (BR5.8). The
    development tunnel's address has its own setting, <prefix>DEV_SITE_ADDRESS."""
    name = setting_name(SITE_ADDRESS, app)
    if mode == DEVELOPMENT and environ.get(name, "").strip():
        raise ImproperlyConfigured(
            f"{name} is set, so development mode won't start. Remove it from .env."
        )


def cloudflare_settings(environ, mode):
    """Return the team address, audience tag and key file. Required in every mode:
    development mode sits behind its own Cloudflare Access application too (FR9.1)."""
    team_domain = require(environ, "CF_TEAM_DOMAIN").lower()
    if not HOST_NAME.match(team_domain):
        raise ImproperlyConfigured(
            "CF_TEAM_DOMAIN must be a bare address such as "
            "example-team.cloudflareaccess.com, without https://."
        )
    audience = require(environ, "CF_ACCESS_AUD")
    keys_file = require(environ, "CF_KEYS_FILE")
    return team_domain, audience, keys_file


def _file_name(path):
    # Accept either kind of slash, so a Windows path is read the same way.
    return PureWindowsPath(PurePosixPath(path).name).name
