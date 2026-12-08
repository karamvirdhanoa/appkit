"""Reads Cloudflare's public keys from the shared key file (C9, BR5.4, BR5.5).

The key helper writes the file; the app only reads it. The keys stay in memory
until the file's modified time changes, so a check costs one file look-up
(NFR8.3). A missing, unreadable, empty or out-of-date file means refusal.

File shape:
    {"fetched_at": "<ISO date-time with zone>", "keys": [<Cloudflare's JWKs>]}
"""

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from django.utils import timezone
from jwt.algorithms import RSAAlgorithm
from jwt.exceptions import InvalidKeyError

KEYS_OUT_OF_DATE_AFTER = timedelta(days=14)
# Public keys only, and no weak ones. Cloudflare's are 2048-bit RSA.
MIN_KEY_BITS = 2048
BASE64URL = re.compile(r"^[A-Za-z0-9_-]+$")

MISSING = "missing"
UNREADABLE = "unreadable"
EMPTY = "empty"
OUT_OF_DATE = "out_of_date"


class KeysUnusable(Exception):
    """The keys can't be used. `reason` is one of the names above, never file content."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class KeySet:
    keys: dict
    fetched_at: datetime

    def age(self, now=None):
        return (now or timezone.now()) - self.fetched_at


def parse_key_file(text):
    """Turn the file's text into a KeySet. Keys without an id or that aren't RSA are left out."""
    try:
        content = json.loads(text)
        fetched_at = datetime.fromisoformat(content["fetched_at"])
        entries = content["keys"]
    except (ValueError, KeyError, TypeError) as error:
        raise KeysUnusable(UNREADABLE) from error
    if fetched_at.tzinfo is None or not isinstance(entries, list):
        raise KeysUnusable(UNREADABLE)

    keys = {}
    for entry in entries:
        key = _rsa_key(entry)
        if key is not None:
            keys[entry["kid"]] = key
    if not keys:
        raise KeysUnusable(EMPTY)
    return KeySet(keys=keys, fetched_at=fetched_at)


def _rsa_key(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get("kid"), str) or not entry["kid"]:
        return None
    if entry.get("kty") != "RSA" or entry.get("alg", "RS256") != "RS256":
        return None
    if not all(BASE64URL.match(str(entry.get(part, ""))) for part in ("n", "e")):
        return None
    try:
        key = RSAAlgorithm.from_jwk(entry)
    except InvalidKeyError, ValueError, TypeError:
        return None
    if not isinstance(key, RSAPublicKey) or key.key_size < MIN_KEY_BITS:
        return None
    return key


class KeyFile:
    """The key file at one path, read again only when it changes."""

    def __init__(self, path):
        self.path = path
        self._modified = None
        self._key_set = None

    def current(self, now=None):
        """Return the usable KeySet, or raise KeysUnusable."""
        key_set = self._load()
        if key_set.age(now) >= KEYS_OUT_OF_DATE_AFTER:
            raise KeysUnusable(OUT_OF_DATE)
        return key_set

    def _load(self):
        try:
            modified = self._stat()
            if modified == self._modified and self._key_set is not None:
                return self._key_set
            with open(self.path, encoding="utf-8") as key_file:
                key_set = parse_key_file(key_file.read())
        except FileNotFoundError as error:
            self._forget()
            raise KeysUnusable(MISSING) from error
        except (OSError, UnicodeDecodeError) as error:
            self._forget()
            raise KeysUnusable(UNREADABLE) from error
        except KeysUnusable:
            self._forget()
            raise
        self._modified, self._key_set = modified, key_set
        return key_set

    def _stat(self):
        status = os.stat(self.path)
        return (status.st_mtime_ns, status.st_size)

    def _forget(self):
        self._modified, self._key_set = None, None


# The field the test helpers add to every key file they write (contract C7). The real
# key helper never writes it. It is spelled here as well as in appkit/testing/, because
# the running app must never import the test helpers; a kit test keeps the two equal.
TEST_MARK_FIELD = "made_up_for_tests"


def carries_test_mark(path):
    """Whether the key file at `path` is one the test helpers wrote (BR5.2, NFR1.13).
    A file that is missing or can't be read as JSON carries no mark."""
    try:
        with open(path, encoding="utf-8") as key_file:
            content = json.loads(key_file.read())
    except OSError, UnicodeDecodeError, ValueError:
        return False
    return isinstance(content, dict) and TEST_MARK_FIELD in content
