"""The notes line, shared by the release check and the update script (BR1.5, BR6.1;
plan Step 16).

The release check writes the line with `kitrelease.py notes-line` and checks it with
`kitrelease.py verify-notes`; the update script finds it in the release page with
`notes_sha256`. These tests prove the writer and both readers agree. New for the kit
(no journal source).
"""

import contextlib
import hashlib
import io
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from appkit.tools import kitrelease

CHECKSUM = hashlib.sha256(b"made-up fingerprint").hexdigest()
OTHER = hashlib.sha256(b"another made-up fingerprint").hexdigest()


def run_command(*argv):
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = kitrelease.main(list(argv))
    return code, printed.getvalue()


class NotesLineTests(SimpleTestCase):
    def test_the_line_has_one_fixed_form(self):
        self.assertEqual(kitrelease.notes_line(CHECKSUM), f"Fingerprint SHA-256: {CHECKSUM}")

    def test_only_a_sha256_makes_a_line(self):
        for bad in ("", "0" * 63, "G" * 64, CHECKSUM.upper(), CHECKSUM + "0"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kitrelease.notes_line(bad)

    def test_the_release_checks_line_is_found_in_the_notes_as_written(self):
        code, printed = run_command("notes-line", CHECKSUM)
        self.assertEqual(code, 0)
        notes = "Made-up notes.\n\n- Made-up change.\n" + "\n" + printed
        self.assertEqual(kitrelease.notes_sha256(notes), CHECKSUM)

    def test_it_is_found_in_a_rendered_page(self):
        page = f"<p>Made-up notes.</p>\n<p>Fingerprint SHA-256: <code>{CHECKSUM}</code></p>"
        self.assertEqual(kitrelease.notes_sha256(page), CHECKSUM)

    def test_no_line_or_two_different_lines_give_nothing(self):
        self.assertIsNone(kitrelease.notes_sha256("Made-up notes with no line."))
        two = f"{kitrelease.notes_line(CHECKSUM)}\n{kitrelease.notes_line(OTHER)}\n"
        self.assertIsNone(kitrelease.notes_sha256(two))
        same_twice = f"{kitrelease.notes_line(CHECKSUM)}\n{kitrelease.notes_line(CHECKSUM)}\n"
        self.assertEqual(kitrelease.notes_sha256(same_twice), CHECKSUM)

    def test_a_longer_hex_string_is_not_taken_for_a_checksum(self):
        self.assertIsNone(kitrelease.notes_sha256(f"Fingerprint SHA-256: {CHECKSUM}00"))

    def test_a_checksum_without_the_label_is_not_taken(self):
        self.assertIsNone(kitrelease.notes_sha256(f"Released from {CHECKSUM}."))


class VerifyNotesTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.fingerprint = self.folder / "appkit-v0.3.0.fingerprint.json"
        self.fingerprint.write_bytes(b'{"made-up": true}\n')
        self.notes = self.folder / "notes.md"

    def test_matching_notes_pass(self):
        line = kitrelease.notes_line(kitrelease.sha256_file(self.fingerprint))
        self.notes.write_text(f"Made-up notes.\n\n{line}\n", encoding="utf-8")
        code, printed = run_command("verify-notes", str(self.notes), str(self.fingerprint))
        self.assertEqual(code, 0, printed)

    def test_notes_for_another_file_fail(self):
        self.notes.write_text(kitrelease.notes_line(OTHER) + "\n", encoding="utf-8")
        code, printed = run_command("verify-notes", str(self.notes), str(self.fingerprint))
        self.assertEqual(code, 1)
        self.assertIn("does not match", printed)

    def test_notes_with_no_line_fail(self):
        self.notes.write_text("Made-up notes.\n", encoding="utf-8")
        code, _ = run_command("verify-notes", str(self.notes), str(self.fingerprint))
        self.assertEqual(code, 1)

    def test_wrong_use_gives_exit_2(self):
        for argv in ([], ["notes-line", "not-a-checksum"], ["made-up"]):
            with self.subTest(argv=argv):
                self.assertEqual(run_command(*argv)[0], 2)
