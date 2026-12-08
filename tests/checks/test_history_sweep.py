"""The pre-public history sweep (W6 step 2; BR1.2, BR1.8, NFR8.3; plan Step 16).

Every test runs on a throwaway git repo. The personal-looking address is built inside
the test from pieces, so this file itself holds no such address (and passes the
nothing-private check). New for the kit (no journal source).
"""

import contextlib
import io
import os
import tempfile

from django.test import SimpleTestCase

from checks import history_sweep
from tests.tools.made_up_kit import MadeUpKitRepo, run_git

# A made-up address on a domain that isn't a reserved example one.
PERSONAL_LOOKING = "made.up.person" + "@" + "kitsweep-not-reserved" + ".net"
NO_REPLY = "12345+made-up@users.noreply.github.com"


class SweepTests(SimpleTestCase):
    def setUp(self):
        self.repo = MadeUpKitRepo()
        self.addCleanup(self.repo.cleanup)
        self.first = self.repo.commit("Made-up first commit")

    def commit_as(self, author=None, committer=None, files=None):
        if files:
            self.repo.write(files)
        env = dict(os.environ)
        if author:
            env["GIT_AUTHOR_EMAIL"] = author
        if committer:
            env["GIT_COMMITTER_EMAIL"] = committer
        run_git(self.repo.root, "add", "--all")
        run_git(self.repo.root, "commit", "--quiet", "--allow-empty", "-m", "Made-up", env=env)
        return run_git(self.repo.root, "rev-parse", "HEAD")

    def run_sweep(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = history_sweep.main(["--repo", str(self.repo.root)])
        return code, printed.getvalue()

    def test_a_clean_history_passes(self):
        self.commit_as(author=NO_REPLY, committer="noreply@github.com")
        code, printed = self.run_sweep()
        self.assertEqual(code, 0, printed)
        self.assertIn("History sweep passed: 2 commit(s) checked.", printed)

    def test_a_personal_author_address_names_the_commit_and_not_the_address(self):
        personal = self.commit_as(author=PERSONAL_LOOKING)
        self.commit_as(author=NO_REPLY)
        code, printed = self.run_sweep()
        self.assertEqual(code, 1)
        self.assertIn(f"commit {personal}: {history_sweep.ADDRESS_FINDING}", printed)
        self.assertNotIn(self.first, printed)
        self.assertNotIn(PERSONAL_LOOKING, printed)
        self.assertNotIn("kitsweep-not-reserved", printed)

    def test_a_personal_committer_address_is_found_too(self):
        personal = self.commit_as(committer=PERSONAL_LOOKING)
        code, printed = self.run_sweep()
        self.assertEqual(code, 1)
        self.assertIn(f"commit {personal}:", printed)
        self.assertNotIn(PERSONAL_LOOKING, printed)

    def test_a_private_file_in_an_old_commit_is_found_after_it_was_removed(self):
        added = self.commit_as(files={".env": "MADE_UP=1\n"})
        self.repo.remove(".env")
        self.commit_as()
        code, printed = self.run_sweep()
        self.assertEqual(code, 1)
        self.assertIn(f"commit {added}: .env: a .env file", printed)
        self.assertEqual(printed.count(".env:"), 1)

    def test_an_address_inside_an_old_file_names_the_commit_and_path_only(self):
        added = self.commit_as(files={"notes.md": f"Made-up contact: {PERSONAL_LOOKING}\n"})
        self.repo.write({"notes.md": "Made-up, cleaned.\n"})
        self.commit_as()
        code, printed = self.run_sweep()
        self.assertEqual(code, 1)
        self.assertIn(f"commit {added}: notes.md: an email address", printed)
        self.assertNotIn(PERSONAL_LOOKING, printed)

    def test_a_database_file_and_a_private_folder_are_found(self):
        added = self.commit_as(files={"made_up.sqlite3": b"\0", "aidlc/made-up.md": "made-up\n"})
        code, printed = self.run_sweep()
        self.assertIn(f"commit {added}: made_up.sqlite3: a database file", printed)
        self.assertIn(f"commit {added}: aidlc/made-up.md: inside a private folder", printed)

    def test_a_folder_that_is_not_a_repo_fails_with_exit_2(self):
        with tempfile.TemporaryDirectory() as folder:
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                code = history_sweep.main(["--repo", folder])
        self.assertEqual(code, 2)

    def test_the_allowed_addresses(self):
        allowed = history_sweep.address_is_allowed
        for address in (NO_REPLY, "noreply@github.com", "builder@example.com", "x@made-up.test"):
            with self.subTest(address=address):
                self.assertTrue(allowed(address))
        lookalike = "noreply@github.com" + ".made-up.net"
        for address in (PERSONAL_LOOKING, lookalike, "@example.com", ""):
            with self.subTest(address=address):
                self.assertFalse(allowed(address))
