"""The copy check (W8; BR6.6, BR6.8; NFR7.3; review R-01; plan Step 15).

Against a made-up release built by the real builder and served from a temporary
folder on this computer (tests/tools/fake_release.py). New for the kit (no journal
source). Made-up data only.
"""

import contextlib
import io
import shutil
from pathlib import Path

from django.test import SimpleTestCase

from appkit.tools import check_kit_copy, kitrelease
from tests.tools.fake_release import MadeUpReleases
from tests.tools.made_up_app import MadeUpApp

VERSION = "v0.3.0"


class CopyCheckTests(SimpleTestCase):
    def setUp(self):
        self.made_up = MadeUpReleases()
        self.addCleanup(self.made_up.cleanup)
        self.made_up.publish(VERSION)
        self.app = MadeUpApp()
        self.addCleanup(self.app.cleanup)
        self.app.take(VERSION, self.made_up.built[VERSION][0])

    def check(self, releases=None):
        return check_kit_copy.check(self.app.root, releases or self.made_up.releases)

    def test_an_untouched_copy_passes(self):
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.PASSED)
        self.assertEqual(lines, [f"Copy check passed: the kit copy matches release {VERSION}."])

    def test_a_copy_that_has_run_passes_with_its_cache_files(self):
        # Review R-01: an untouched copy after the kit's code has run.
        cache = self.app.kit / "core" / "__pycache__"
        cache.mkdir()
        (cache / "identity.cpython-314.pyc").write_bytes(b"\x00made-up")
        (self.app.kit / "access" / "stray.pyc").write_bytes(b"\x00made-up")
        self.assertEqual(self.check()[0], check_kit_copy.PASSED)

    def test_one_other_added_file_fails_and_is_named(self):
        (self.app.kit / "core" / "made_up_extra.py").write_text("# made-up\n", encoding="utf-8")
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.DIFFERS)
        self.assertIn("added: core/made_up_extra.py", lines)

    def test_a_file_in_a_cache_named_way_but_not_a_cache_still_counts(self):
        (self.app.kit / "core" / "made_up.pyc.txt").write_text("# made-up\n", encoding="utf-8")
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.DIFFERS)
        self.assertIn("added: core/made_up.pyc.txt", lines)

    def test_an_edited_file_fails_and_is_named(self):
        (self.app.kit / "core" / "identity.py").write_text("# made-up edit\n", encoding="utf-8")
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.DIFFERS)
        self.assertIn("edited: core/identity.py", lines)

    def test_a_removed_file_fails_and_is_named(self):
        (self.app.kit / "tools" / "kitrelease.py").unlink()
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.DIFFERS)
        self.assertIn("removed: tools/kitrelease.py", lines)

    def test_a_missing_folder_fails_naming_every_file(self):
        shutil.rmtree(self.app.kit)
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.DIFFERS)
        self.assertIn("removed: core/identity.py", lines)

    def test_a_missing_record_gives_exit_2(self):
        self.app.record.unlink()
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.FAILED)
        self.assertIn("is missing", lines[0])

    def test_an_unreadable_record_gives_exit_2(self):
        for text in ("{made-up", '{"version": "0.3.0", "copied_at": "2026-12-08T09:30:00+00:00"}',
                     '{"version": "v0.3.0", "copied_at": "2026-12-08T09:30:00"}'):  # fmt: skip
            with self.subTest(text=text):
                self.app.record.write_text(text, encoding="utf-8")
                code, lines = self.check()
                self.assertEqual(code, check_kit_copy.FAILED)
                self.assertIn("unreadable", lines[0])
                self.assertNotIn("made-up", lines[0])

    def test_an_unreachable_fingerprint_gives_exit_2(self):
        closed = kitrelease.Releases(
            base="http://127.0.0.1:9/made-up/appkit/releases",
            policy=kitrelease.Policy(origins={("http", "127.0.0.1:9"): None}),
        )
        code, lines = self.check(closed)
        self.assertEqual(code, check_kit_copy.FAILED)
        self.assertIn("could not be reached", lines[0])

    def test_an_unpublished_fingerprint_gives_exit_2(self):
        self.app.record.write_text(kitrelease.copy_record_text("v0.9.0"), encoding="utf-8")
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.FAILED)
        self.assertIn("no published fingerprint", lines[0])

    def test_a_fingerprint_for_another_version_gives_exit_2(self):
        self.made_up.attach(
            "v0.3.1", kitrelease.fingerprint_name("v0.3.1"), self.made_up.built[VERSION][1]
        )
        self.app.record.write_text(kitrelease.copy_record_text("v0.3.1"), encoding="utf-8")
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.FAILED)
        self.assertIn("not a valid fingerprint", lines[0])

    def test_the_command_prints_the_lines_and_returns_the_code(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = check_kit_copy.main(self.app.root, self.made_up.releases)
        self.assertEqual(code, 0)
        self.assertIn("Copy check passed", printed.getvalue())

    def test_the_command_line_has_no_address_option(self):
        text = Path(check_kit_copy.__file__).read_text(encoding="utf-8")
        self.assertNotIn("argparse", text)
        self.assertNotIn("sys.argv", text)

    def test_a_link_in_the_copy_counts_as_a_difference(self):
        link = self.app.kit / "core" / "made_up_link.py"
        try:
            link.symlink_to(self.app.kit / "core" / "identity.py")
        except OSError:
            self.skipTest("this computer doesn't allow links without extra rights")
        code, lines = self.check()
        self.assertEqual(code, check_kit_copy.DIFFERS)
        self.assertIn("not a plain file: core/made_up_link.py", lines)
