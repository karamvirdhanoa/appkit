"""The app's kit copy record, `appkit.lock.json` (contract C4; BR5.1, BR5.2).

It says which kit release the app's `appkit/` folder is a copy of. It sits beside
the identity file, in the folder that holds `appkit/`. A missing or unreadable record
is a problem the health command and the start check name, never something skipped.

This module imports nothing from Django, so the backup and restore scripts can use
it on the laptop without loading the app.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from appkit.core.identity import REPO_ROOT

FILE_NAME = "appkit.lock.json"
VERSION = re.compile(r"^v\d+\.\d+\.\d+$")
MISSING = "missing"
UNREADABLE = "unreadable"


class CopyRecordError(Exception):
    """The copy record is missing or unreadable. `reason` is one of the two."""

    def __init__(self, reason):
        super().__init__(f"the kit copy record ({FILE_NAME}) is {reason}")
        self.reason = reason


def record_path():
    """Where the app's copy record is: beside its identity file."""
    return REPO_ROOT / FILE_NAME


def kit_version(path=None):
    """The kit version the copy record names, such as `v0.1.0`.

    Raises CopyRecordError when the file is missing, is not JSON, or its `version`
    or `copied_at` is missing or wrong. The file's text is never put in the error.
    """
    path = Path(path) if path is not None else record_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise CopyRecordError(MISSING) from error
    except (OSError, UnicodeDecodeError) as error:
        raise CopyRecordError(UNREADABLE) from error
    try:
        content = json.loads(text)
        version = content["version"]
        copied_at = datetime.fromisoformat(content["copied_at"])
    except (ValueError, KeyError, TypeError) as error:
        raise CopyRecordError(UNREADABLE) from error
    if not isinstance(version, str) or not VERSION.match(version) or copied_at.tzinfo is None:
        raise CopyRecordError(UNREADABLE)
    return version
