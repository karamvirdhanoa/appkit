"""A made-up Cloudflare for the tests: a throwaway signing key, key files and tokens
(contract C7, BR5.2, BR5.3).

The key is made fresh for each test run and never leaves this process. Nothing
here touches Cloudflare or a real key. The tokens it makes are checked by the
app's real Cloudflare check, through a key file holding the throwaway key's
public half: nothing switches a check off.

This module loads before Django's settings, so it imports nothing from Django and
has no use-time guard. Its safety rules instead: every key file it writes carries
a test mark (an extra field the real key reader ignores), and its own key file
lives in a temporary folder it creates.
"""

import json
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from appkit.core.identity import identity

TEAM_DOMAIN = "made-up-team.cloudflareaccess.com"
ISSUER = f"https://{TEAM_DOMAIN}"
AUDIENCE = "made-up-audience-tag"
KEY_ID = "made-up-key-1"
TOKEN_HEADER = "Cf-Access-Jwt-Assertion"
MADE_UP_EMAIL = "made-up-person@example.invalid"

# The test mark every key file written here carries. The app's key reader reads
# only `fetched_at` and `keys`, so the mark changes nothing it does.
TEST_MARK_FIELD = "made_up_for_tests"
KEY_FILE_NAME = "cf-keys.json"


def new_signing_key():
    """A throwaway RSA key, as Cloudflare would sign with."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


SIGNING_KEY = new_signing_key()


def public_jwk(private_key=SIGNING_KEY, key_id=KEY_ID):
    """The public half of a key, shaped like one entry in Cloudflare's key list."""
    jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    return jwk | {"kid": key_id, "alg": "RS256", "use": "sig"}


def key_file_text(keys=None, fetched_at=None):
    """The key file's content, as the key helper writes it, plus the test mark."""
    fetched_at = fetched_at or datetime.now(UTC)
    keys = [public_jwk()] if keys is None else keys
    return json.dumps({"fetched_at": fetched_at.isoformat(), "keys": keys, TEST_MARK_FIELD: True})


def write_key_file(path, keys=None, fetched_at=None):
    """Write a marked key file at `path`. The tests only ever pass a path inside a
    temporary folder; `new_key_file` makes one of its own."""
    Path(path).write_text(key_file_text(keys, fetched_at), encoding="utf-8")
    return path


def temporary_key_folder():
    """A fresh temporary folder for key files, named after the app's short name.
    Removed when the returned object is cleaned up or the process ends."""
    return tempfile.TemporaryDirectory(prefix=f"{identity().short_name}-test-keys-")


def new_key_file(keys=None, fetched_at=None):
    """A marked key file in a temporary folder of its own. Returns (folder, path);
    keep the folder object for as long as the file is needed."""
    folder = temporary_key_folder()
    return folder, write_key_file(Path(folder.name) / KEY_FILE_NAME, keys, fetched_at)


def is_test_key_file(text):
    """Whether a key file's text carries the test mark. Unreadable text is not marked."""
    try:
        content = json.loads(text)
    except ValueError:
        return False
    return isinstance(content, dict) and content.get(TEST_MARK_FIELD) is True


def claims(**changes):
    """Valid token contents; a test changes only what it's checking."""
    now = int(time.time())
    values = {
        "iss": ISSUER,
        "aud": [AUDIENCE],
        "iat": now,
        "nbf": now,
        "exp": now + 3600,
        "sub": "made-up-subject",
        "email": MADE_UP_EMAIL,
    }
    values.update(changes)
    return {name: value for name, value in values.items() if value is not None}


def make_token(key=SIGNING_KEY, key_id=KEY_ID, algorithm="RS256", **changes):
    """A signed token. Pass a claim as None to leave it out."""
    headers = {} if key_id is None else {"kid": key_id}
    return jwt.encode(claims(**changes), key, algorithm=algorithm, headers=headers)


def cloudflare_token(email=MADE_UP_EMAIL):
    """Contract C7: a token for `email` that the kit's real check accepts in tests."""
    return make_token(email=email)


def fake_cloudflare_keys(keys=None, fetched_at=None):
    """Contract C7: a throwaway signing key's public half in a marked key file, in a
    temporary folder of its own. Returns (folder, path); keep the folder object for as
    long as the file is needed. Same as `new_key_file`, U2's name."""
    return new_key_file(keys, fetched_at)


# One key file shared by the whole test run, in a throwaway folder.
_SHARED_FOLDER, SHARED_KEY_FILE = new_key_file()
