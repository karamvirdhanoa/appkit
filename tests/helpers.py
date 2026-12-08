"""Made-up identity files for the kit's tests. Nothing here comes from a real app's data.

Lifted from the journal's `tests/sp2_untangle_identity/helpers.py` at `6ef01aa`, with
the kit's own made-up identity added. A broken or made-up identity is written into a
temporary folder and its path is passed in; the kit's own `app-identity.toml` is never
changed.
"""

import json
import tempfile
from pathlib import Path

# The journal's names at 6ef01aa (BR1.2), used to prove the kit fills the shared files
# with exactly the bytes the journal serves today (NFR4.18).
JOURNAL_VALUES = {
    "schema_version": 1,
    "app_name": "Journal",
    "short_name": "moodjournal",
    "accent_colour": "accent",
    "icon_letter": "J",
    "env_prefix": "MOOD_",
    "script_header": "X-Mood-Script",
    "database_file": "journal.sqlite3",
    "log_prefix": "moodjournal",
    "phone_key_prefix": "journal",
}

# The kit's own test project's made-up identity (app-identity.toml at the kit's root).
KIT_VALUES = {
    "schema_version": 1,
    "app_name": "Kit Test App",
    "short_name": "kittest",
    "accent_colour": "accent",
    "icon_letter": "K",
    "env_prefix": "KIT_",
    "script_header": "X-Kit-Script",
    "database_file": "kittest.sqlite3",
    "log_prefix": "kittest",
    "phone_key_prefix": "kittest",
}

# A made-up app, for the tests that need names that are neither the kit's nor the journal's.
MADE_UP_VALUES = {
    "schema_version": 1,
    "app_name": "Made-up Tracker",
    "short_name": "madeup",
    "accent_colour": "accent",
    "icon_letter": "M",
    "env_prefix": "MADEUP_",
    "script_header": "X-Madeup-Script",
    "database_file": "madeup.sqlite3",
    "log_prefix": "madeup",
    "phone_key_prefix": "madeup",
}

LEAVE_OUT = object()


def toml_text(values):
    """The values as TOML. Text and numbers only, which JSON writes the same way."""
    return "".join(f"{name} = {json.dumps(value)}\n" for name, value in values.items())


def identity_values(base=None, **changes):
    """Identity values with `changes`; a change of LEAVE_OUT drops the field."""
    values = dict(KIT_VALUES if base is None else base)
    for name, value in changes.items():
        if value is LEAVE_OUT:
            values.pop(name, None)
        else:
            values[name] = value
    return values


class IdentityFolder:
    """A temporary folder for made-up identity files, removed afterwards."""

    def __init__(self):
        self._folder = tempfile.TemporaryDirectory(prefix="made-up-identity-")
        self.path = Path(self._folder.name)

    def write(self, values=None, text=None, name="app-identity.toml"):
        path = self.path / name
        path.write_text(toml_text(values) if text is None else text, encoding="utf-8")
        return path

    def cleanup(self):
        self._folder.cleanup()
