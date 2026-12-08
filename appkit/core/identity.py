"""The app's own names, read from `app-identity.toml` (contract C1 as amended by the
owner's Q1 A; FR1.3, BR1.1 to BR1.3; in the kit, BR2.5).

Shared code never writes an app's names itself: it reads them from here. This
module imports nothing from Django, so the Compose check and other scripts can
use it without loading the app (functional-spec W1, W6).

The file sits in the folder that holds the `appkit/` folder: the app repo's root in
an app, the kit repo's root for the kit's own test project (BR2.5, review R-07).

A missing file, an unknown `schema_version`, a missing or unknown field, or a
value failing its pattern raises `IdentityError`, naming the file and the field
and never the value (NFR2.4).
"""

import functools
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from appkit.core.tokens import is_accent_token

FILE_NAME = "app-identity.toml"
# The folder that holds `appkit/`: this file is appkit/core/identity.py.
REPO_ROOT = Path(__file__).resolve().parents[2]
# The identity file version this kit reads. The release builder copies it into each
# release's fingerprint, and the update script refuses a release whose number differs
# from the app's file (BR6.2). Keep it on one line in this form.
SCHEMA_VERSION = 1
SCHEMA_VERSIONS = frozenset({SCHEMA_VERSION})

# Each text field's pattern (entities.md). `app_name` is checked by length instead.
PATTERNS = {
    "short_name": re.compile(r"^[a-z][a-z0-9-]{1,29}$"),
    "web_address": re.compile(r"^https://[a-z0-9.-]+$"),
    "icon_letter": re.compile(r"^[A-Z]$"),
    "env_prefix": re.compile(r"^[A-Z][A-Z0-9]{1,15}_$"),
    "script_header": re.compile(r"^X-[A-Za-z-]{1,40}$"),
    "database_file": re.compile(r"^[a-z0-9_-]+\.sqlite3$"),
    "log_prefix": re.compile(r"^[a-z][a-z0-9_]{1,30}$"),
    "phone_key_prefix": re.compile(r"^[a-z][a-z0-9-]{1,20}$"),
}
APP_NAME_LENGTH = (1, 40)

REQUIRED_FIELDS = (
    "schema_version",
    "app_name",
    "short_name",
    "accent_colour",
    "icon_letter",
    "env_prefix",
    "script_header",
    "database_file",
    "log_prefix",
    "phone_key_prefix",
)
OPTIONAL_FIELDS = ("web_address",)


class IdentityError(ValueError):
    """The identity file is missing or wrong. The message names the file and the
    field, never a value."""


@dataclass(frozen=True)
class AppIdentity:
    schema_version: int
    app_name: str
    short_name: str
    accent_colour: str
    icon_letter: str
    env_prefix: str
    script_header: str
    database_file: str
    log_prefix: str
    phone_key_prefix: str
    web_address: str | None = None


def _refuse(path, field, problem):
    raise IdentityError(f"{path.name}: {field} {problem}")


def _check_field(path, field, value):
    if field == "schema_version":
        # A TOML true is a bool, which Python counts as an int: refuse it too.
        if isinstance(value, bool) or value not in SCHEMA_VERSIONS:
            _refuse(path, field, "is not a known version")
        return
    if not isinstance(value, str):
        _refuse(path, field, "must be text")
    if field == "app_name":
        shortest, longest = APP_NAME_LENGTH
        if not shortest <= len(value.strip()) <= longest or value != value.strip():
            _refuse(path, field, f"must be {shortest} to {longest} characters")
    elif field == "accent_colour":
        # A token name from the kit's design-token table, never a raw colour (BR2.9).
        if not is_accent_token(value):
            _refuse(path, field, "is not an accent colour token of the design system")
    elif not PATTERNS[field].match(value):
        _refuse(path, field, "doesn't have the expected shape")


def load_identity(path=None):
    """Read and check an identity file (default: the one beside `appkit/`) and return
    an `AppIdentity`. Raises `IdentityError` naming the file and the field."""
    path = Path(path) if path is not None else REPO_ROOT / FILE_NAME
    try:
        with path.open("rb") as handle:
            values = tomllib.load(handle)
    except FileNotFoundError:
        raise IdentityError(f"{path.name}: the file is missing") from None
    except OSError as error:
        raise IdentityError(f"{path.name}: the file can't be read") from error
    except tomllib.TOMLDecodeError:
        raise IdentityError(f"{path.name}: the file isn't valid TOML") from None

    # The version first: a file of an unknown version is not checked further.
    if "schema_version" not in values:
        _refuse(path, "schema_version", "is missing")
    _check_field(path, "schema_version", values["schema_version"])
    for field in sorted(set(values) - set(REQUIRED_FIELDS) - set(OPTIONAL_FIELDS)):
        _refuse(path, field, "is not a known field")
    for field in REQUIRED_FIELDS:
        if field not in values:
            _refuse(path, field, "is missing")
        _check_field(path, field, values[field])
    for field in OPTIONAL_FIELDS:
        if field in values:
            _check_field(path, field, values[field])
    return AppIdentity(**values)


@functools.cache
def identity():
    """The repo's own identity, read once per process and kept (NFR4.13)."""
    return load_identity()


def logger_name(area):
    """A shared logger's name: "<log_prefix>.<area>", such as the journal's
    "moodjournal.access" (BR2.3)."""
    return f"{identity().log_prefix}.{area}"
