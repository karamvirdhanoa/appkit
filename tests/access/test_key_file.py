"""Reading the shared key file (C9, BR5.4, BR5.5, NFR8.3, NFR9.6).

Every file here is a real temporary file holding made-up public keys.

Lifted from the journal's `tests/u2_secure_access/test_key_file.py` at `6ef01aa`, with
import-only changes.
"""

import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from appkit.access.cloudflare import (
    EMPTY,
    MISSING,
    OUT_OF_DATE,
    UNREADABLE,
    KeyFile,
    KeysUnusable,
    parse_key_file,
)
from appkit.testing.cloudflare import (
    KEY_ID,
    key_file_text,
    new_signing_key,
    public_jwk,
    write_key_file,
)

FETCHED_AT = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


class KeyFileTestCase(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cf-keys.json"

    def assert_unusable(self, reason, now=FETCHED_AT):
        with self.assertRaises(KeysUnusable) as caught:
            KeyFile(self.path).current(now)
        self.assertEqual(caught.exception.reason, reason)


class ReadingTests(KeyFileTestCase):
    def test_a_good_file_gives_its_keys_and_fetch_time(self):
        write_key_file(self.path, fetched_at=FETCHED_AT)
        key_set = KeyFile(self.path).current(FETCHED_AT + timedelta(days=1))
        self.assertEqual(list(key_set.keys), [KEY_ID])
        self.assertEqual(key_set.fetched_at, FETCHED_AT)

    def test_a_missing_file_is_refused(self):
        self.assert_unusable(MISSING)

    def test_a_half_written_file_is_refused(self):
        self.path.write_text(key_file_text(fetched_at=FETCHED_AT)[:40], encoding="utf-8")
        self.assert_unusable(UNREADABLE)

    def test_a_file_that_isnt_text_is_refused(self):
        self.path.write_bytes(b"\xff\xfe\x00made-up")
        self.assert_unusable(UNREADABLE)

    def test_a_folder_in_place_of_the_file_is_refused(self):
        self.path.mkdir()
        self.assert_unusable(UNREADABLE)

    def test_a_fetch_time_with_no_time_zone_is_refused(self):
        write_key_file(self.path, fetched_at=FETCHED_AT.replace(tzinfo=None))
        self.assert_unusable(UNREADABLE)

    def test_an_empty_key_list_is_refused(self):
        write_key_file(self.path, keys=[], fetched_at=FETCHED_AT)
        self.assert_unusable(EMPTY)


class AgeTests(KeyFileTestCase):
    def setUp(self):
        super().setUp()
        write_key_file(self.path, fetched_at=FETCHED_AT)

    def test_keys_just_under_14_days_old_still_work(self):
        just_under = FETCHED_AT + timedelta(days=14, seconds=-1)
        self.assertIn(KEY_ID, KeyFile(self.path).current(just_under).keys)

    def test_keys_14_days_old_are_out_of_date(self):
        self.assert_unusable(OUT_OF_DATE, now=FETCHED_AT + timedelta(days=14))


class MemoryTests(KeyFileTestCase):
    def test_the_file_is_read_once_while_it_is_unchanged(self):
        write_key_file(self.path, fetched_at=FETCHED_AT)
        key_file = KeyFile(self.path)
        key_file.current(FETCHED_AT)
        with patch("appkit.access.cloudflare.parse_key_file") as parse:
            for _ in range(3):
                key_file.current(FETCHED_AT)
        parse.assert_not_called()

    def test_a_changed_file_is_read_again(self):
        write_key_file(self.path, fetched_at=FETCHED_AT)
        key_file = KeyFile(self.path)
        self.assertIn(KEY_ID, key_file.current(FETCHED_AT).keys)

        new_key = public_jwk(new_signing_key(), "made-up-key-2")
        write_key_file(self.path, keys=[new_key], fetched_at=FETCHED_AT)
        later = os.stat(self.path).st_mtime_ns + 1_000_000_000
        os.utime(self.path, ns=(later, later))

        self.assertEqual(list(key_file.current(FETCHED_AT).keys), ["made-up-key-2"])

    def test_a_file_that_disappears_is_refused_and_not_remembered(self):
        write_key_file(self.path, fetched_at=FETCHED_AT)
        key_file = KeyFile(self.path)
        key_file.current(FETCHED_AT)
        self.path.unlink()
        with self.assertRaises(KeysUnusable):
            key_file.current(FETCHED_AT)


class KeyEntryTests(SimpleTestCase):
    def parse(self, *entries):
        return parse_key_file(key_file_text(keys=list(entries), fetched_at=FETCHED_AT))

    def test_keys_without_an_id_or_not_rsa_are_left_out(self):
        good = public_jwk()
        no_id = {name: value for name, value in public_jwk().items() if name != "kid"}
        not_rsa = public_jwk() | {"kid": "made-up-ec", "kty": "EC"}
        other_algorithm = public_jwk() | {"kid": "made-up-hs", "alg": "HS256"}
        broken = public_jwk() | {"kid": "made-up-broken", "n": "!!not-base64!!"}
        key_set = self.parse(good, no_id, not_rsa, other_algorithm, broken, "not-a-key")
        self.assertEqual(list(key_set.keys), [KEY_ID])

    def test_a_list_of_only_bad_keys_is_empty(self):
        with self.assertRaises(KeysUnusable) as caught:
            self.parse({"kid": "made-up", "kty": "RSA"})
        self.assertEqual(caught.exception.reason, EMPTY)
