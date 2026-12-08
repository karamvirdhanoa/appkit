"""The update script (W7; BR6.1 to BR6.5, BR6.7; NFR7.1, NFR7.2; plan Step 14).

Every test runs against made-up releases built by the real builder and served by
`http.server` from a temporary folder on this computer (tests/tools/fake_release.py).
The tests call the script's own `update()` with that server's address; the command
line has no such option. Every failure leaves the old copy byte-identical.

New for the kit (no journal source). Made-up data only.
"""

import contextlib
import gzip
import io
import os
import re
import tarfile
from pathlib import Path
from types import SimpleNamespace

from django.test import SimpleTestCase

from appkit.tools import kitrelease, update_kit
from tests.tools.fake_release import MadeUpReleases
from tests.tools.made_up_app import MadeUpApp

OLD, NEW = "v0.3.0", "v0.4.0"
NEW_MIGRATION = {"appkit/access/migrations/0003_made_up_new.py": "# made-up 3\n"}
TOOLS = Path(update_kit.__file__).resolve().parent


def made_up_package(*members):
    """A .tar.gz holding `members`: (TarInfo, bytes or None)."""
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as packed:
        with tarfile.open(fileobj=packed, mode="w") as archive:
            for info, data in members:
                archive.addfile(info, io.BytesIO(data) if data is not None else None)
    return buffer.getvalue()


def member(name, data=b"# made-up\n", kind=tarfile.REGTYPE, link=""):
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = link
    info.size = len(data) if kind == tarfile.REGTYPE else 0
    return info, (data if kind == tarfile.REGTYPE else None)


class UpdateTestCase(SimpleTestCase):
    def setUp(self):
        self.made_up = MadeUpReleases()
        self.addCleanup(self.made_up.cleanup)
        self.made_up.publish(OLD)
        self.new_commit = self.made_up.publish(NEW, changes=NEW_MIGRATION)
        self.app = MadeUpApp()
        self.addCleanup(self.app.cleanup)
        self.app.take(OLD, self.made_up.built[OLD][0])
        self.before = self.app.snapshot()

    def run_update(self, version=NEW, releases=None, rename=os.rename):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = update_kit.update(
                version, self.app.root, releases or self.made_up.releases, rename=rename
            )
        return code, printed.getvalue()

    def assert_unchanged(self, code, printed, expected_code, words):
        self.assertEqual(code, expected_code, printed)
        self.assertIn(words, printed)
        self.assertEqual(self.app.snapshot(), self.before)
        self.assertEqual(self.app.leftovers(), [])

    def replace_package(self, version, package):
        self.made_up.attach(version, kitrelease.package_name(version), package)


class UpdateTests(UpdateTestCase):
    def test_an_update_puts_the_new_release_in_place(self):
        code, printed = self.run_update()
        self.assertEqual(code, update_kit.UPDATED, printed)
        fingerprint = kitrelease.parse_fingerprint(self.made_up.built[NEW][1], NEW)
        self.assertFalse(kitrelease.compare(fingerprint["files"], self.app.kit))
        self.assertEqual(kitrelease.read_copy_record(self.app.root), NEW)
        self.assertEqual(self.app.leftovers(), [])
        self.assertIn(f"Updated the kit copy to {NEW}.", printed)

    def test_new_migrations_are_listed_with_a_reminder_to_back_up(self):
        code, printed = self.run_update()
        self.assertIn("This release adds database changes: access.0003_made_up_new.", printed)
        self.assertIn("Back up the database", printed)
        self.assertNotIn("access.0001_initial", printed)

    def test_a_release_with_no_new_migration_gives_no_reminder(self):
        self.made_up.publish("v0.4.1", changes={"appkit/core/made_up.py": "# made-up\n"})
        self.run_update()
        code, printed = self.run_update("v0.4.1")
        self.assertEqual(code, update_kit.UPDATED, printed)
        self.assertNotIn("Back up", printed)

    def test_the_same_version_is_already_on_it(self):
        code, printed = self.run_update(OLD)
        self.assert_unchanged(code, printed, update_kit.UPDATED, f"Already on {OLD}")

    def test_a_fresh_app_with_no_copy_takes_the_release(self):
        fresh = MadeUpApp()
        self.addCleanup(fresh.cleanup)
        with contextlib.redirect_stdout(io.StringIO()):
            code = update_kit.update(NEW, fresh.root, self.made_up.releases)
        self.assertEqual(code, update_kit.UPDATED)
        self.assertEqual(kitrelease.read_copy_record(fresh.root), NEW)


class RefusalTests(UpdateTestCase):
    def test_a_version_that_is_not_a_version_is_refused(self):
        code, printed = self.run_update("0.4.0")
        self.assert_unchanged(code, printed, update_kit.REFUSED, "not a release version")

    def test_a_downgrade_is_refused(self):
        self.run_update()
        self.before = self.app.snapshot()
        code, printed = self.run_update(OLD)
        self.assert_unchanged(code, printed, update_kit.REFUSED, "the kit never moves back")

    def test_a_version_that_is_not_published_is_refused(self):
        code, printed = self.run_update("v0.9.0")
        self.assert_unchanged(code, printed, update_kit.REFUSED, "not a published release")

    def test_a_release_with_no_fingerprint_is_refused(self):
        self.made_up.publish("v0.5.0", fingerprint=False)
        code, printed = self.run_update("v0.5.0")
        self.assert_unchanged(code, printed, update_kit.REFUSED, "no fingerprint attached")

    def test_a_different_identity_schema_is_refused(self):
        (self.app.root / "app-identity.toml").write_text("schema_version = 2\n", "utf-8")
        self.before = self.app.snapshot()
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.REFUSED, "schema version 1")

    def test_local_edits_are_refused_and_named(self):
        (self.app.kit / "core" / "identity.py").write_text("# made-up edit\n", encoding="utf-8")
        (self.app.kit / "made_up_extra.py").write_text("# made-up\n", encoding="utf-8")
        self.before = self.app.snapshot()
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.REFUSED, "local edits")
        self.assertIn("edited: core/identity.py", printed)
        self.assertIn("added: made_up_extra.py", printed)

    def test_python_cache_files_are_not_local_edits(self):
        cache = self.app.kit / "core" / "__pycache__"
        cache.mkdir()
        (cache / "identity.cpython-314.pyc").write_bytes(b"\x00made-up")
        code, printed = self.run_update()
        self.assertEqual(code, update_kit.UPDATED, printed)

    def test_a_copy_with_an_unreadable_record_is_refused(self):
        self.app.record.write_text("{made-up", encoding="utf-8")
        self.before = self.app.snapshot()
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.REFUSED, "unreadable")

    def test_a_missing_identity_file_fails(self):
        (self.app.root / "app-identity.toml").unlink()
        self.before = self.app.snapshot()
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.FAILED, "app-identity.toml")


class ReleaseCheckTests(UpdateTestCase):
    def test_a_fingerprint_that_does_not_match_the_notes_line_fails(self):
        self.made_up.publish("v0.5.0", page_sha="0" * 64)
        code, printed = self.run_update("v0.5.0")
        self.assert_unchanged(code, printed, update_kit.FAILED, "checksum line")

    def test_a_page_with_no_notes_line_fails(self):
        self.made_up.publish("v0.5.0")
        page = self.made_up.serve / "made-up/appkit/releases/tag/v0.5.0"
        page.write_text(re.sub(r"Fingerprint SHA-256:", "", page.read_text("utf-8")), "utf-8")
        code, printed = self.run_update("v0.5.0")
        self.assert_unchanged(code, printed, update_kit.FAILED, "checksum line")

    def test_a_fingerprint_commit_that_is_not_the_tag_fails(self):
        self.made_up.publish("v0.5.0", page_commit="2" * 40)
        code, printed = self.run_update("v0.5.0")
        self.assert_unchanged(code, printed, update_kit.FAILED, "commit the tag points at")

    def test_a_package_that_does_not_match_the_fingerprint_fails(self):
        package = made_up_package(member("appkit/__init__.py", b"# not the released bytes\n"))
        self.replace_package(NEW, package)
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.FAILED, "does not match its fingerprint")


class PackageContentsTests(UpdateTestCase):
    def assert_package_refused(self, words, *members):
        self.replace_package(NEW, made_up_package(*members))
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.FAILED, words)

    def test_a_path_outside_the_kit_folder_is_refused(self):
        self.assert_package_refused("outside appkit/", member("appkit/../made_up.py"))
        self.assert_package_refused("outside appkit/", member("made_up_elsewhere.py"))
        self.assert_package_refused("outside appkit/", member("/appkit/made_up.py"))

    def test_a_link_is_refused(self):
        self.assert_package_refused(
            "a link or a device file",
            member("appkit/made_up_link.py", kind=tarfile.SYMTYPE, link="../made_up.py"),
        )
        self.assert_package_refused(
            "a link or a device file",
            member("appkit/made_up_hard.py", kind=tarfile.LNKTYPE, link="appkit/__init__.py"),
        )

    def test_a_device_file_is_refused(self):
        self.assert_package_refused(
            "a link or a device file", member("appkit/made_up_device", kind=tarfile.CHRTYPE)
        )

    def test_an_oversized_unpacked_package_is_refused(self):
        big = b"\0" * (kitrelease.MAX_UNPACKED + 1)
        self.assert_package_refused("larger than 50 MB", member("appkit/made_up_big.bin", big))

    def test_an_oversized_download_is_refused(self):
        self.replace_package(NEW, os.urandom(kitrelease.MAX_DOWNLOAD + 1))
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.FAILED, "larger than 10 MB")

    def test_a_package_that_is_not_an_archive_fails(self):
        self.replace_package(NEW, b"made-up bytes, not a package")
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.FAILED, "could not be unpacked")


class DownloadTests(UpdateTestCase):
    def test_a_redirect_to_an_allowed_host_is_followed(self):
        name = kitrelease.package_name(NEW)
        package = self.made_up.built[NEW][0]
        assets = self.made_up.serve / "assets"
        assets.mkdir()
        (assets / name).write_bytes(package)
        self.made_up.redirect(
            NEW, name, f"http://localhost:{self.made_up.server.port}/assets/{name}"
        )
        code, printed = self.run_update()
        self.assertEqual(code, update_kit.UPDATED, printed)

    def test_a_redirect_to_another_host_is_refused(self):
        name = kitrelease.package_name(NEW)
        self.made_up.redirect(NEW, name, f"http://127.0.0.2:{self.made_up.server.port}/{name}")
        code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.FAILED, "isn't allowed")

    def test_a_redirect_to_plain_http_is_refused(self):
        port = self.made_up.server.port
        https_only = kitrelease.Policy(
            origins={
                ("http", f"127.0.0.1:{port}"): "/made-up/appkit/releases/",
                ("https", f"localhost:{port}"): None,
            }
        )
        name = kitrelease.package_name(NEW)
        self.made_up.redirect(NEW, name, f"http://localhost:{port}/assets/{name}")
        releases = kitrelease.Releases(base=self.made_up.base, policy=https_only)
        code, printed = self.run_update(releases=releases)
        self.assert_unchanged(code, printed, update_kit.FAILED, "isn't allowed")

    def test_no_network_fails_and_changes_nothing(self):
        closed = kitrelease.Releases(
            base="http://127.0.0.1:9/made-up/appkit/releases",
            policy=kitrelease.Policy(origins={("http", "127.0.0.1:9"): None}),
        )
        code, printed = self.run_update(releases=closed)
        self.assert_unchanged(code, printed, update_kit.FAILED, "could not be reached")


class SwapTests(UpdateTestCase):
    def failing_rename(self, fail_on_call):
        calls = []

        def rename(source, target):
            calls.append((source, target))
            if len(calls) == fail_on_call:
                raise OSError("made-up failure")
            os.rename(source, target)

        return rename

    def test_the_swap_failing_halfway_leaves_the_old_copy_byte_identical(self):
        code, printed = self.run_update(rename=self.failing_rename(2))
        self.assert_unchanged(code, printed, update_kit.FAILED, "the old copy was put back")

    def test_the_swap_failing_at_the_start_leaves_the_old_copy(self):
        code, printed = self.run_update(rename=self.failing_rename(1))
        self.assert_unchanged(code, printed, update_kit.FAILED, "the old copy was put back")

    def test_the_record_failing_to_write_puts_the_old_copy_back(self):
        real_replace = os.replace

        def failing_replace(source, target):
            if Path(target).name == kitrelease.COPY_RECORD:
                raise OSError("made-up failure")
            return real_replace(source, target)

        with unittest_patch(update_kit.os, "replace", failing_replace):
            code, printed = self.run_update()
        self.assert_unchanged(code, printed, update_kit.FAILED, "the old copy was put back")


class TemporaryCopyTests(SimpleTestCase):
    def test_it_runs_from_a_temporary_copy_that_is_removed_afterwards(self):
        app = MadeUpApp()
        self.addCleanup(app.cleanup)
        seen = {}

        def run(args, cwd, check):
            script = Path(args[1])
            seen["files"] = sorted(path.name for path in script.parent.iterdir())
            seen["folder"] = script.parent
            seen["args"] = args[2:]
            seen["cwd"] = cwd
            return SimpleNamespace(returncode=7)

        self.assertEqual(update_kit.run_from_copy(NEW, app.root, run=run), 7)
        self.assertEqual(seen["files"], sorted(update_kit.OWN_FILES))
        self.assertEqual(seen["folder"].parent, app.root)
        self.assertEqual(seen["args"], [NEW, update_kit.FROM_COPY])
        self.assertFalse(seen["folder"].exists())

    def test_the_temporary_copy_runs_without_the_kit_on_its_path(self):
        # The real thing: the copy imports its two modules from its own folder.
        app = MadeUpApp()
        self.addCleanup(app.cleanup)
        code = update_kit.run_from_copy("not-a-version", app.root)
        self.assertEqual(code, update_kit.REFUSED)
        self.assertEqual(app.leftovers(), [])


class NoKeyTests(SimpleTestCase):
    def test_the_tools_send_no_key_and_read_no_token(self):
        for name in update_kit.OWN_FILES:
            text = (TOOLS / name).read_text(encoding="utf-8")
            with self.subTest(file=name):
                for word in ("Authorization", "GITHUB_TOKEN", "GH_TOKEN", "environ", "getenv"):
                    self.assertNotIn(word, text)

    def test_the_real_policy_allows_only_the_kit_releases_over_https(self):
        allows = kitrelease.GITHUB.allows
        repo = kitrelease.KIT_REPO
        self.assertTrue(allows(f"https://github.com/{repo}/releases/tag/v0.1.0"))
        self.assertTrue(allows("https://release-assets.githubusercontent.com/made-up/file"))
        self.assertTrue(allows("https://objects.githubusercontent.com/made-up/file"))
        for refused in (
            f"http://github.com/{repo}/releases/tag/v0.1.0",
            f"https://github.com/{repo}/archive/main.tar.gz",
            "https://github.com/made-up/other/releases/tag/v0.1.0",
            f"https://github.com@made-up.test/{repo}/releases/x",
            f"https://github.com:8443/{repo}/releases/x",
            "https://api.github.com/repos/made-up/appkit/releases",
            "file:///made-up/appkit.tar.gz",
            "https://made-up.example/appkit.tar.gz",
        ):
            with self.subTest(url=refused):
                self.assertFalse(allows(refused))


@contextlib.contextmanager
def unittest_patch(target, name, value):
    original = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, original)
