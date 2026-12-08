"""The key helper: fetches Cloudflare Access's public keys into the shared key file (W4).

It runs in its own container from the app's image, with Python's built-in tools
only. It never loads Django, and it has no personal data, database or secrets
(BR5.4). Its settings come from the environment: CF_TEAM_DOMAIN, the Cloudflare
team address, and optionally CF_KEYS_FILE, where to write the keys (default
/keys/cf-keys.json). It checks the app's identity file before it starts, as
every other part of the app does (BR4.1).

- Fetches over HTTPS with the certificate checked and a 30-second timeout.
- Keeps only keys with a key id that parse as RSA public keys.
- Writes a temporary file, then swaps it in, so the app never reads half a file.
- A failed fetch, or a reply with no usable keys, leaves the last good file.
- Retries every 5 minutes while there are no usable keys, then fetches once a
  day, or retries after an hour if a daily fetch fails (BR5.6, review R-05).

Run it from the app's folder: python appkit/keyhelper/fetch_cf_keys.py
"""

import base64
import binascii
import json
import logging
import os
import re
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Run as a script, Python puts only this folder on its path: add the folder that
# holds `appkit/`, so the identity reader (which loads no Django) can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from appkit.core.identity import IdentityError, load_identity  # noqa: E402

KEYS_FILE = Path("/keys/cf-keys.json")
KEYS_FILE_SETTING = "CF_KEYS_FILE"
TIMEOUT_SECONDS = 30
MAX_REPLY_BYTES = 1_000_000
MIN_KEY_BITS = 2048
KEYS_OUT_OF_DATE_AFTER = timedelta(days=14)

RETRY_WITHOUT_KEYS = timedelta(minutes=5)
DAILY = timedelta(hours=24)
RETRY_AFTER_FAILED_DAILY_FETCH = timedelta(hours=1)

HOST_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
BASE64URL = re.compile(r"^[A-Za-z0-9_-]+$")
PUBLIC_FIELDS = ("kid", "kty", "alg", "use", "n", "e")

logger = logging.getLogger("fetch_cf_keys")


class FetchFailed(Exception):
    """The fetch didn't give usable keys. The message is an error kind, never reply content."""


def keys_address(team_domain):
    """Cloudflare's key address for the team. Refuses anything but a bare host name."""
    team_domain = (team_domain or "").strip().lower()
    if not HOST_NAME.match(team_domain):
        raise ValueError("CF_TEAM_DOMAIN must be a bare address such as team.cloudflareaccess.com")
    return f"https://{team_domain}/cdn-cgi/access/certs"


def fetch_reply(address, opener=urllib.request.urlopen):
    """Fetch the reply over HTTPS, with the certificate and host name checked."""
    if not address.startswith("https://"):
        raise FetchFailed("NotHttps")
    context = ssl.create_default_context()
    request = urllib.request.Request(address, headers={"Accept": "application/json"})  # noqa: S310
    try:
        with opener(request, timeout=TIMEOUT_SECONDS, context=context) as reply:
            body = reply.read(MAX_REPLY_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise FetchFailed(type(error).__name__) from error
    if len(body) > MAX_REPLY_BYTES:
        raise FetchFailed("ReplyTooLarge")
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError) as error:
        raise FetchFailed("ReplyNotJson") from error


def usable_keys(reply):
    """Return the reply's usable public keys, keeping only their public fields."""
    entries = reply.get("keys") if isinstance(reply, dict) else None
    if not isinstance(entries, list):
        return []
    return [_public_part(entry) for entry in entries if _is_usable(entry)]


def _is_usable(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get("kid"), str) or not entry["kid"]:
        return False
    if entry.get("kty") != "RSA" or entry.get("alg", "RS256") != "RS256" or "d" in entry:
        return False
    modulus, exponent = _base64url_number(entry.get("n")), _base64url_number(entry.get("e"))
    if modulus is None or exponent is None:
        return False
    return modulus.bit_length() >= MIN_KEY_BITS and exponent >= 3 and exponent % 2 == 1


def _base64url_number(text):
    if not isinstance(text, str) or not BASE64URL.match(text):
        return None
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except binascii.Error, ValueError:
        return None
    return int.from_bytes(raw, "big")


def _public_part(entry):
    return {field: entry[field] for field in PUBLIC_FIELDS if field in entry}


def write_key_file(path, keys, now):
    """Write the keys to a temporary file beside the real one, then swap it in."""
    path = Path(path)
    content = json.dumps({"fetched_at": now.isoformat(), "keys": keys})
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".cf-keys-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.chmod(temporary, 0o644)  # noqa: S103 - public keys; the app reads them
        os.replace(temporary, path)
    except OSError:
        Path(temporary).unlink(missing_ok=True)
        raise


def has_usable_keys(path, now):
    """Whether the file on disk holds usable keys that aren't out of date."""
    try:
        content = json.loads(Path(path).read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(content["fetched_at"])
        keys = usable_keys(content)
    except OSError, ValueError, KeyError, TypeError:
        return False
    if fetched_at.tzinfo is None:
        return False
    return bool(keys) and now - fetched_at < KEYS_OUT_OF_DATE_AFTER


def fetch_once(team_domain, path, opener=urllib.request.urlopen, now=None):
    """One fetch. Returns whether new keys were written. Never raises for a failed fetch."""
    now = now or datetime.now(UTC)
    try:
        keys = usable_keys(fetch_reply(keys_address(team_domain), opener))
        if not keys:
            raise FetchFailed("NoUsableKeys")
        write_key_file(path, keys, now)
    except (FetchFailed, ValueError, OSError) as error:
        kind = str(error) if isinstance(error, FetchFailed) else type(error).__name__
        logger.warning(f"key_fetch_failed error_kind={kind}")
        return False
    logger.info(f"keys_fetched count={len(keys)}")
    return True


def next_wait(fetched, keys_on_disk):
    """How long to wait before the next fetch."""
    if fetched:
        return DAILY
    if not keys_on_disk:
        return RETRY_WITHOUT_KEYS
    return RETRY_AFTER_FAILED_DAILY_FETCH


def run(team_domain, path=KEYS_FILE, sleep=time.sleep, rounds=None):
    """Fetch now, then keep fetching on the timings above. `rounds` is for tests."""
    done = 0
    while rounds is None or done < rounds:
        fetched = fetch_once(team_domain, path)
        wait = next_wait(fetched, has_usable_keys(path, datetime.now(UTC)))
        done += 1
        sleep(wait.total_seconds())


def keys_file(environ):
    """Where to write the keys: CF_KEYS_FILE if set, otherwise /keys/cf-keys.json."""
    value = (environ.get(KEYS_FILE_SETTING) or "").strip()
    return Path(value) if value else KEYS_FILE


def main(environ=None, identity_path=None):
    environ = os.environ if environ is None else environ
    logging.basicConfig(level=logging.INFO, format="%(levelname)s event=%(message)s")
    try:
        load_identity(identity_path)
    except IdentityError as error:
        # Fail closed, as the app's start check does: the file names the field only.
        logger.error("helper_not_started error_kind=BadIdentity")
        print(error, file=sys.stderr)
        return 2
    team_domain = environ.get("CF_TEAM_DOMAIN", "")
    try:
        keys_address(team_domain)
    except ValueError as error:
        logger.error("helper_not_started error_kind=BadTeamDomain")
        print(error, file=sys.stderr)
        return 1
    run(team_domain, keys_file(environ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
