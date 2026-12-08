"""The nothing-private check (BR3.4, NFR8.2): one test per kind of finding, a clean
pass on the kit's own tree, and the check never prints what it matched.

Every file here is made up, in a temporary folder. The one address the email check
must catch is put together while the test runs, so this file itself never holds it.

New for the kit (no journal source).
"""

import contextlib
import io
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from checks import nothing_private
from checks.nothing_private import (
    DATABASE_FILE,
    EMAIL_ADDRESS,
    ENV_FILE,
    EXPORT_FILE,
    PRIVATE_FOLDER,
    findings,
)

KIT_ROOT = Path(__file__).resolve().parents[2]
# Put together at run time: a made-up name at a real-looking mail domain.
REAL_LOOKING = "made-up-person" + "@" + "mail-provider" + ".com"


class FindingTestCase(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "README.md").write_text("A made-up clean file.\n", encoding="utf-8")

    def add(self, relative, text="made-up\n"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def assert_finds(self, relative, kind, text="made-up\n"):
        self.add(relative, text)
        self.assertEqual(findings(self.root), [(Path(relative).as_posix(), kind)])

    def run_main(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = nothing_private.main([str(self.root)])
        return code, printed.getvalue()


class KindTests(FindingTestCase):
    def test_a_clean_tree_passes(self):
        self.add("app/notes.py", 'EMAIL = "made-up@example.invalid"\n')
        self.assertEqual(findings(self.root), [])
        self.assertEqual(self.run_main()[0], 0)

    def test_a_dot_env_file_is_found(self):
        for name in (".env", ".env.tunnel", "deploy/.env.local"):
            with self.subTest(name=name):
                path = self.add(name)
                self.assertIn((Path(name).as_posix(), ENV_FILE), findings(self.root))
                path.unlink()

    def test_the_example_env_file_is_allowed(self):
        self.add(".env.example", "MADE_UP_SETTING=made-up\n")
        self.assertEqual(findings(self.root), [])

    def test_a_database_file_is_found(self):
        for name in ("data/made-up.sqlite3", "made-up.db", "x.sqlite", "x.sqlite3-wal", "x-shm"):
            with self.subTest(name=name):
                path = self.add(name)
                self.assertIn((name, DATABASE_FILE), findings(self.root))
                path.unlink()

    def test_an_export_file_is_found(self):
        for name in (
            "mood-journal-2026-11-01.json",
            "downloads/mood-journal-2026-11-01.csv",
            "moodjournal-export-made-up.lock",
        ):
            with self.subTest(name=name):
                path = self.add(name)
                self.assertIn((name, EXPORT_FILE), findings(self.root))
                path.unlink()

    def test_anything_in_a_private_folder_is_found(self):
        for name in ("private-inputs/notes.md", "aidlc/memory.md", ".claude/settings.json"):
            with self.subTest(name=name):
                path = self.add(name)
                self.assertIn((name, PRIVATE_FOLDER), findings(self.root))
                path.unlink()

    def test_a_real_looking_email_is_found(self):
        self.assert_finds("docs/contact.md", EMAIL_ADDRESS, f"Write to {REAL_LOOKING}.\n")

    def test_made_up_and_no_reply_addresses_are_allowed(self):
        allowed = [
            "a@example.com",
            "b@sub.example.org",
            "c@example.net",
            "d@made-up.test",
            "e@made-up.invalid",
            "12345+made-up@users.noreply.github.com",
            "noreply@github.com",
        ]
        self.add("docs/made-up.md", "\n".join(allowed) + "\n")
        self.assertEqual(findings(self.root), [])

    def test_only_githubs_merge_address_is_allowed_on_github_com(self):
        # U3c: the history sweep allows GitHub's merge address, so this check does too.
        self.assert_finds("docs/other.md", EMAIL_ADDRESS, "made-up.person" + "@github.com\n")

    def test_git_and_cache_folders_are_skipped(self):
        self.add(".git/config", f"email = {REAL_LOOKING}\n")
        self.add("__pycache__/made_up.db")
        self.assertEqual(findings(self.root), [])

    def test_a_file_that_isnt_text_is_not_searched(self):
        (self.root / "icon.png").write_bytes(b"\x89PNG\xff\xfe" + REAL_LOOKING.encode())
        self.assertEqual(findings(self.root), [])


class OutputTests(FindingTestCase):
    def test_it_prints_the_path_and_kind_never_the_matched_text(self):
        self.add("docs/contact.md", f"Write to {REAL_LOOKING}.\n")
        self.add(".env", "MADE_UP_SECRET=made-up-secret-value\n")
        code, printed = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(f"docs/contact.md: {EMAIL_ADDRESS}", printed)
        self.assertIn(f".env: {ENV_FILE}", printed)
        self.assertNotIn(REAL_LOOKING, printed)
        self.assertNotIn("made-up-secret-value", printed)

    def test_a_file_found_by_its_name_is_never_opened(self):
        env = self.add(".env", f"{REAL_LOOKING}\n")
        opened = []
        real_read = Path.read_text

        def watched_read(path, *args, **kwargs):
            opened.append(Path(path).name)
            return real_read(path, *args, **kwargs)

        from unittest.mock import patch

        with patch.object(Path, "read_text", watched_read):
            found = findings(self.root)
        self.assertEqual(found, [(".env", ENV_FILE)])
        self.assertNotIn(env.name, opened)


class KitTreeTests(SimpleTestCase):
    def test_the_kits_own_tree_is_clean(self):
        self.assertEqual(findings(KIT_ROOT), [])
