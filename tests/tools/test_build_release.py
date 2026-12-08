"""The release builder (W6 step 4; BR1.5, BR5.4, BR6.8, C4; plan Step 13).

Every test builds from a throwaway git repo holding a made-up `appkit/` folder, with
a made-up tag. New for the kit (no journal source).
"""

import contextlib
import hashlib
import io
import json
import tarfile
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from appkit.tools import build_release, kitrelease
from tests.tools.made_up_kit import MADE_UP_FILES, MadeUpKitRepo

VERSION = "v0.3.0"


def shipped():
    return {
        path.removeprefix("appkit/"): text
        for path, text in MADE_UP_FILES.items()
        if path.startswith("appkit/")
    }


class BuilderTestCase(SimpleTestCase):
    def setUp(self):
        self.repo = MadeUpKitRepo()
        self.addCleanup(self.repo.cleanup)
        self.commit = self.repo.commit()
        self.repo.tag(VERSION)

    def build(self, version=VERSION, ref=None):
        package, fingerprint = build_release.build(self.repo.root, version, ref)
        return package, json.loads(fingerprint)

    def run_main(self, *argv):
        out = tempfile.TemporaryDirectory()
        self.addCleanup(out.cleanup)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = build_release.main([*argv, "--out", out.name], repo=self.repo.root)
        return code, printed.getvalue(), Path(out.name)


class FingerprintTests(BuilderTestCase):
    def test_every_tracked_file_is_listed_with_its_sha256(self):
        _, fingerprint = self.build()
        expected = {
            path: hashlib.sha256(text.encode("utf-8")).hexdigest()
            for path, text in shipped().items()
        }
        self.assertEqual(fingerprint["files"], expected)
        self.assertNotIn("README.md", fingerprint["files"])

    def test_paths_use_forward_slashes_and_are_sorted(self):
        _, fingerprint = self.build()
        paths = list(fingerprint["files"])
        self.assertEqual(paths, sorted(paths))
        self.assertTrue(all("\\" not in path for path in paths))
        self.assertIn("access/migrations/0001_initial.py", paths)

    def test_it_records_the_tag_commit_the_schema_and_the_version(self):
        _, fingerprint = self.build()
        self.assertEqual(fingerprint["version"], VERSION)
        self.assertEqual(fingerprint["release_commit"], self.commit)
        self.assertEqual(fingerprint["identity_schema_version"], 1)
        kitrelease.parse_fingerprint(json.dumps(fingerprint).encode(), VERSION)

    def test_an_untracked_cache_folder_is_left_out(self):
        self.repo.write({"appkit/core/__pycache__/identity.cpython-314.pyc": b"\x00made-up"})
        self.repo.write({"appkit/made_up_untracked.py": "# never added\n"})
        _, fingerprint = self.build()
        self.assertFalse([p for p in fingerprint["files"] if "__pycache__" in p])
        self.assertNotIn("made_up_untracked.py", fingerprint["files"])

    def test_a_tracked_cache_file_is_left_out_too(self):
        self.repo.write({"appkit/core/stray.pyc": b"\x00made-up"})
        self.repo.commit()
        _, fingerprint = self.build(ref="HEAD")
        self.assertNotIn("core/stray.pyc", fingerprint["files"])

    def test_a_link_is_refused(self):
        self.repo.add_link("appkit/core/made_up_link.py")
        with self.assertRaisesMessage(kitrelease.Refused, "is a link"):
            self.build(ref="HEAD")

    def test_the_migrations_are_listed_in_order(self):
        self.repo.write(
            {
                "appkit/health/migrations/__init__.py": "",
                "appkit/health/migrations/0001_initial.py": "# made-up\n",
                "appkit/access/migrations/0010_made_up_later.py": "# made-up 10\n",
            }
        )
        self.repo.commit()
        _, fingerprint = self.build(ref="HEAD")
        self.assertEqual(
            fingerprint["migrations"],
            [
                "access.0001_initial",
                "access.0002_made_up",
                "access.0010_made_up_later",
                "health.0001_initial",
            ],
        )

    def test_a_missing_schema_line_is_refused(self):
        self.repo.write({"appkit/core/identity.py": "# made-up, no schema line\n"})
        self.repo.commit()
        with self.assertRaisesMessage(kitrelease.Refused, "SCHEMA_VERSION"):
            self.build(ref="HEAD")


class StoredDataTests(BuilderTestCase):
    def test_the_first_release_counts_its_migrations_as_a_change(self):
        self.assertTrue(self.build()[1]["changes_stored_data"])

    def test_a_release_with_no_new_migration_does_not_change_stored_data(self):
        self.repo.write({"appkit/core/made_up.py": "# made-up\n"})
        self.repo.commit()
        self.repo.tag("v0.3.1")
        self.assertFalse(self.build("v0.3.1")[1]["changes_stored_data"])

    def test_a_release_adding_a_migration_changes_stored_data(self):
        self.repo.write({"appkit/access/migrations/0003_made_up.py": "# made-up 3\n"})
        self.repo.commit()
        self.repo.tag("v0.4.0")
        self.assertTrue(self.build("v0.4.0")[1]["changes_stored_data"])


class PackageTests(BuilderTestCase):
    def test_the_package_holds_the_kit_folder_only_as_regular_files(self):
        package, fingerprint = self.build()
        with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
            members = archive.getmembers()
            self.assertTrue(all(member.isreg() for member in members))
            names = [member.name for member in members]
            self.assertEqual(names, [f"appkit/{path}" for path in sorted(fingerprint["files"])])
            for member in members:
                data = archive.extractfile(member).read()
                expected = fingerprint["files"][member.name.removeprefix("appkit/")]
                self.assertEqual(hashlib.sha256(data).hexdigest(), expected)

    def test_building_twice_gives_the_same_bytes(self):
        self.assertEqual(self.build()[0], self.build()[0])


class ReleasedMigrationsTests(BuilderTestCase):
    def released_list(self, **changes):
        listed = {
            "access/0001_initial.py": hashlib.sha256(b"# made-up 1\n").hexdigest(),
            "access/0002_made_up.py": hashlib.sha256(b"# made-up 2\n").hexdigest(),
        }
        listed.update(changes)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "released-migrations.json"
        path.write_text(json.dumps({"migrations": listed}), encoding="utf-8")
        return path

    def test_matching_migrations_pass(self):
        _, fingerprint = self.build()
        self.assertEqual(build_release.released_problems(fingerprint, self.released_list()), [])

    def test_an_edited_unlisted_or_missing_migration_is_named(self):
        _, fingerprint = self.build()
        listed = self.released_list(
            **{"access/0002_made_up.py": "0" * 64, "access/0009_gone.py": "1" * 64}
        )
        self.assertEqual(
            build_release.released_problems(fingerprint, listed),
            [
                "access/0002_made_up.py differs from the released one",
                "access/0009_gone.py was released but is missing",
            ],
        )
        listed = self.released_list()
        listed_text = json.loads(listed.read_text(encoding="utf-8"))
        del listed_text["migrations"]["access/0002_made_up.py"]
        listed.write_text(json.dumps(listed_text), encoding="utf-8")
        self.assertEqual(
            build_release.released_problems(fingerprint, listed),
            ["access/0002_made_up.py is not in the released-migrations list"],
        )

    def test_the_command_refuses_a_release_that_differs_from_the_list(self):
        listed = self.released_list(**{"access/0001_initial.py": "0" * 64})
        code, printed, out = self.run_main(VERSION, "--released", str(listed))
        self.assertEqual(code, 1)
        self.assertIn("differs from the released one", printed)
        self.assertEqual(list(out.iterdir()), [])


class CommandTests(BuilderTestCase):
    def test_the_command_writes_both_files_and_prints_the_notes_line(self):
        code, printed, out = self.run_main(VERSION)
        self.assertEqual(code, 0, printed)
        fingerprint = out / "appkit-v0.3.0.fingerprint.json"
        self.assertTrue((out / "appkit-v0.3.0.tar.gz").is_file())
        checksum = kitrelease.sha256_file(fingerprint)
        self.assertIn(f"Fingerprint SHA-256: {checksum}", printed)

    def test_a_version_with_no_tag_fails_with_exit_2(self):
        code, printed, out = self.run_main("v9.9.9")
        self.assertEqual(code, 2)
        self.assertEqual(list(out.iterdir()), [])

    def test_a_bad_version_is_refused(self):
        code, printed, _ = self.run_main("0.3.0")
        self.assertEqual(code, 1)
        self.assertIn("not a release version", printed)
