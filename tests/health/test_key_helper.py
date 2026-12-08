"""The key helper (W4, BR5.4 to BR5.6, NFR9.4, NFR9.5, review finding R-05).

Its web request is replaced in every test, so nothing reaches the internet.

Lifted from the journal's `tests/u2_secure_access/test_key_helper.py` at `6ef01aa`,
with import-only changes. The isolation check now lets the identity reader in (the
helper reads the identity file, which loads no Django), and three checks are new: the
helper refuses to start on a broken identity file, and `CF_KEYS_FILE` chooses where
the keys go.
"""

import base64
import io
import json
import ssl
import subprocess
import sys
import tempfile
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from appkit.access.cloudflare import parse_key_file
from appkit.keyhelper import fetch_cf_keys
from appkit.keyhelper.fetch_cf_keys import (
    DAILY,
    KEYS_FILE,
    RETRY_AFTER_FAILED_DAILY_FETCH,
    RETRY_WITHOUT_KEYS,
    fetch_once,
    has_usable_keys,
    keys_address,
    keys_file,
    next_wait,
    usable_keys,
)
from appkit.testing.cloudflare import (
    KEY_ID,
    TEAM_DOMAIN,
    new_signing_key,
    public_jwk,
    write_key_file,
)
from tests.helpers import IdentityFolder, identity_values

KIT_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)
SECOND_KEY = public_jwk(new_signing_key(), "made-up-key-2")


def short_key():
    small = base64.urlsafe_b64encode((2**1023 + 1).to_bytes(128, "big")).rstrip(b"=").decode()
    return public_jwk() | {"kid": "made-up-short", "n": small}


class FakeOpener:
    """Stands in for the web request and records how it was asked."""

    def __init__(self, body=None, error=None):
        self.body = body
        self.error = error
        self.calls = []

    def __call__(self, request, timeout, context):
        self.calls.append({"address": request.full_url, "timeout": timeout, "context": context})
        if self.error:
            raise self.error
        return io.BytesIO(self.body)


def reply(*keys):
    return json.dumps({"keys": list(keys), "public_cert": {"kid": KEY_ID}}).encode()


class HelperTestCase(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "cf-keys.json"

    def fetch(self, opener):
        with self.assertLogs("fetch_cf_keys", "INFO") as logs:
            fetched = fetch_once(TEAM_DOMAIN, self.path, opener, now=NOW)
        return fetched, "\n".join(logs.output)

    def assert_old_file_kept(self, opener, error_kind):
        write_key_file(self.path, fetched_at=NOW - timedelta(days=2))
        before = self.path.read_bytes()
        fetched, log = self.fetch(opener)
        self.assertFalse(fetched)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn(f"key_fetch_failed error_kind={error_kind}", log)


class FetchTests(HelperTestCase):
    def test_a_good_reply_is_written_for_the_app_to_read(self):
        opener = FakeOpener(reply(public_jwk(), SECOND_KEY))
        fetched, log = self.fetch(opener)
        self.assertTrue(fetched)
        self.assertIn("keys_fetched count=2", log)
        key_set = parse_key_file(self.path.read_text(encoding="utf-8"))
        self.assertEqual(sorted(key_set.keys), [KEY_ID, "made-up-key-2"])
        self.assertEqual(key_set.fetched_at, NOW)

    def test_it_asks_only_over_https_with_the_certificate_checked(self):
        opener = FakeOpener(reply(public_jwk()))
        self.fetch(opener)
        call = opener.calls[0]
        self.assertEqual(call["address"], f"https://{TEAM_DOMAIN}/cdn-cgi/access/certs")
        self.assertEqual(call["timeout"], 30)
        self.assertEqual(call["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(call["context"].check_hostname)

    def test_a_failed_fetch_keeps_the_old_file(self):
        self.assert_old_file_kept(FakeOpener(error=urllib.error.URLError("made-up")), "URLError")

    def test_a_timeout_keeps_the_old_file(self):
        self.assert_old_file_kept(FakeOpener(error=TimeoutError()), "TimeoutError")

    def test_a_reply_with_no_usable_keys_keeps_the_old_file(self):
        bad_only = reply({"kid": "made-up", "kty": "EC"}, short_key())
        self.assert_old_file_kept(FakeOpener(bad_only), "NoUsableKeys")

    def test_a_reply_that_isnt_json_or_is_too_large_keeps_the_old_file(self):
        self.assert_old_file_kept(FakeOpener(b"<html>made-up</html>"), "ReplyNotJson")
        self.assert_old_file_kept(FakeOpener(b" " * 1_000_001), "ReplyTooLarge")

    def test_a_bad_team_address_is_refused_before_any_request(self):
        for team in ("", "https://made-up.example.invalid", "made-up/../etc", "localhost"):
            with self.subTest(team=team):
                with self.assertRaises(ValueError):
                    keys_address(team)


class KeyChoiceTests(SimpleTestCase):
    def test_bad_keys_are_left_out_and_only_public_fields_kept(self):
        no_id = {name: value for name, value in public_jwk().items() if name != "kid"}
        private = public_jwk() | {"kid": "made-up-private", "d": "AQAB"}
        not_rsa = {"kid": "made-up-ec", "kty": "EC", "crv": "P-256"}
        other_algorithm = public_jwk() | {"kid": "made-up-hs", "alg": "HS256"}
        not_base64 = public_jwk() | {"kid": "made-up-broken", "n": "!!made-up!!"}
        extra = public_jwk() | {"x5c": ["made-up-certificate"]}
        chosen = usable_keys(
            {"keys": [extra, no_id, private, not_rsa, other_algorithm, not_base64, short_key()]}
        )
        self.assertEqual([key["kid"] for key in chosen], [KEY_ID])
        self.assertNotIn("x5c", chosen[0])

    def test_a_reply_of_the_wrong_shape_has_no_keys(self):
        for shape in ([], {"keys": "made-up"}, {"other": []}, None):
            with self.subTest(shape=shape):
                self.assertEqual(usable_keys(shape), [])


class SwapTests(HelperTestCase):
    def test_a_write_leaves_no_temporary_file(self):
        self.fetch(FakeOpener(reply(public_jwk())))
        self.assertEqual([path.name for path in self.folder.iterdir()], ["cf-keys.json"])

    def test_a_failed_swap_keeps_the_old_file_whole(self):
        write_key_file(self.path, fetched_at=NOW - timedelta(days=2))
        before = self.path.read_bytes()
        with patch("appkit.keyhelper.fetch_cf_keys.os.replace", side_effect=OSError("made-up")):
            fetched, log = self.fetch(FakeOpener(reply(public_jwk(), SECOND_KEY)))
        self.assertFalse(fetched)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["cf-keys.json"])
        self.assertIn("key_fetch_failed error_kind=OSError", log)


class TimingTests(HelperTestCase):
    def test_the_retry_timings(self):
        self.assertEqual(next_wait(fetched=True, keys_on_disk=True), DAILY)
        self.assertEqual(next_wait(fetched=False, keys_on_disk=False), RETRY_WITHOUT_KEYS)
        self.assertEqual(
            next_wait(fetched=False, keys_on_disk=True), RETRY_AFTER_FAILED_DAILY_FETCH
        )
        self.assertEqual(RETRY_WITHOUT_KEYS, timedelta(minutes=5))
        self.assertEqual(DAILY, timedelta(hours=24))
        self.assertEqual(RETRY_AFTER_FAILED_DAILY_FETCH, timedelta(hours=1))

    def test_the_loop_retries_fast_until_keys_arrive_then_daily(self):
        results = iter([False, False, True])

        def fake_fetch(team, path):
            if next(results):
                write_key_file(path, fetched_at=datetime.now(UTC))
            return self.path.exists()

        waits = []
        with patch("appkit.keyhelper.fetch_cf_keys.fetch_once", side_effect=fake_fetch):
            fetch_cf_keys.run(TEAM_DOMAIN, self.path, sleep=waits.append, rounds=3)
        self.assertEqual(waits, [300.0, 300.0, 86400.0])

    def test_keys_on_disk_count_only_when_usable_and_in_date(self):
        self.assertFalse(has_usable_keys(self.path, NOW))
        write_key_file(self.path, fetched_at=NOW - timedelta(days=13))
        self.assertTrue(has_usable_keys(self.path, NOW))
        write_key_file(self.path, fetched_at=NOW - timedelta(days=14))
        self.assertFalse(has_usable_keys(self.path, NOW))
        write_key_file(self.path, keys=[], fetched_at=NOW)
        self.assertFalse(has_usable_keys(self.path, NOW))


class IsolationTests(SimpleTestCase):
    def test_the_helper_loads_no_django_and_only_the_identity_reader_of_the_kit(self):
        script = KIT_ROOT / "appkit" / "keyhelper" / "fetch_cf_keys.py"
        probe = (
            "import runpy, sys; runpy.run_path(sys.argv[1]); "
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in "
            "('django', 'kitproject', 'kitdemo', 'jwt', 'axes', 'appkit')); "
            "print(loaded)"
        )
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-c", probe, str(script)],
            capture_output=True,
            text=True,
            check=True,
        )
        # The identity reader checks the accent name against the token table, which
        # loads nothing either.
        expected = ["appkit", "appkit.core", "appkit.core.identity", "appkit.core.tokens"]
        self.assertEqual(result.stdout.strip(), str(expected))

    def test_a_bad_team_address_stops_the_helper(self):
        with patch("sys.stderr", io.StringIO()):
            with self.assertLogs("fetch_cf_keys", "ERROR"):
                self.assertEqual(fetch_cf_keys.main(environ={"CF_TEAM_DOMAIN": ""}), 1)

    def test_a_broken_identity_file_stops_the_helper_before_anything_else(self):
        folder = IdentityFolder()
        self.addCleanup(folder.cleanup)
        path = folder.write(identity_values(env_prefix="made_up_"))
        with patch("sys.stderr", io.StringIO()) as shown, patch.object(fetch_cf_keys, "run") as run:
            with self.assertLogs("fetch_cf_keys", "ERROR") as logs:
                code = fetch_cf_keys.main(
                    environ={"CF_TEAM_DOMAIN": TEAM_DOMAIN}, identity_path=path
                )
        self.assertEqual(code, 2)
        run.assert_not_called()
        self.assertIn("error_kind=BadIdentity", "\n".join(logs.output))
        self.assertIn("app-identity.toml: env_prefix", shown.getvalue())
        self.assertNotIn("made_up_", shown.getvalue())


class KeysFileSettingTests(SimpleTestCase):
    def test_the_keys_go_to_the_shared_volume_unless_cf_keys_file_says(self):
        self.assertEqual(keys_file({}), KEYS_FILE)
        self.assertEqual(keys_file({"CF_KEYS_FILE": "  "}), KEYS_FILE)
        self.assertEqual(
            keys_file({"CF_KEYS_FILE": "made-up/cf-keys.json"}), Path("made-up/cf-keys.json")
        )

    def test_main_writes_where_cf_keys_file_says(self):
        environ = {"CF_TEAM_DOMAIN": TEAM_DOMAIN, "CF_KEYS_FILE": "made-up/cf-keys.json"}
        with patch.object(fetch_cf_keys, "run") as run:
            self.assertEqual(fetch_cf_keys.main(environ=environ), 0)
        run.assert_called_once_with(TEAM_DOMAIN, Path("made-up/cf-keys.json"))
