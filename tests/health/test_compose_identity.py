"""The Compose check reads the identity file and fails closed without it; every Docker
project, built image and volume name starts with the app's short name (FR9.2, BR6.1).
Made-up identities and made-up settings only.

Lifted from the journal's `tests/sp2_untangle_identity/test_compose_identity.py` at
`6ef01aa`. Written again for the kit: the samples are the kit's (`kittest` names, from
`tests/health/test_check_compose.py`) in place of the journal's `moodjournal` ones, and
the script is `appkit/ops/check_compose.py`. The journal's check that its own Compose
files use its short name stays in the journal (the kit has no Compose files until U4).
The one test that starts the script as GitHub does may ask Docker to read a Compose
file, so it is tagged `docker`.
"""

import contextlib
import copy
import io
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, tag

from appkit.core.identity import AppIdentity
from appkit.ops import check_compose
from appkit.ops.check_compose import check_dev, check_laptop, check_laptop_file_text
from tests.health.test_check_compose import SAFE_DEV, SAFE_LAPTOP
from tests.helpers import MADE_UP_VALUES, IdentityFolder, identity_values

KIT_ROOT = Path(__file__).resolve().parents[2]
MADE_UP_APP = AppIdentity(**MADE_UP_VALUES)
MODULE = "appkit.ops.check_compose"


def named(config, project, image=None):
    """A copy of a safe sample with a project name and, optionally, an app image."""
    result = copy.deepcopy(config)
    result["name"] = project
    if image is not None:
        result["services"]["app"]["image"] = image
    return result


def run_main(laptop, dev):
    outputs = [
        SimpleNamespace(returncode=0, stdout=json.dumps(laptop)),
        SimpleNamespace(returncode=0, stdout=json.dumps(dev)),
    ]
    printed = io.StringIO()
    with (
        patch(f"{MODULE}.subprocess.run", side_effect=outputs),
        patch(f"{MODULE}.Path.read_text", return_value=""),
        patch(f"{MODULE}.check_laptop_file_text", return_value=[]),
        contextlib.redirect_stdout(printed),
    ):
        code = check_compose.main()
    return code, printed.getvalue()


class FailsClosedTests(SimpleTestCase):
    def setUp(self):
        self.folder = IdentityFolder()
        self.addCleanup(self.folder.cleanup)

    def run_with_identity_file(self, path):
        printed = io.StringIO()
        with (
            patch(f"{MODULE}.IDENTITY_FILE", path),
            patch(f"{MODULE}.subprocess.run") as docker,
            contextlib.redirect_stdout(printed),
        ):
            code = check_compose.main()
        return code, printed.getvalue(), docker

    def test_no_identity_file_fails_closed_before_asking_docker(self):
        code, printed, docker = self.run_with_identity_file(self.folder.path / "app-identity.toml")
        self.assertEqual(code, 2)
        self.assertIn("app-identity.toml: the file is missing", printed)
        docker.assert_not_called()

    def test_a_wrong_identity_file_fails_closed_naming_the_field(self):
        path = self.folder.write(identity_values(short_name="Made Up"))
        code, printed, _ = self.run_with_identity_file(path)
        self.assertEqual(code, 2)
        self.assertIn("short_name", printed)
        self.assertNotIn("Made Up", printed)


class ShortNameRuleTests(SimpleTestCase):
    def test_the_kits_names_pass(self):
        laptop = named(SAFE_LAPTOP, "kittest-laptop", "kittest-app")
        self.assertEqual(check_laptop(laptop), [])
        dev = named(SAFE_DEV, "kittest-dev", "kittest-dev-app")
        self.assertEqual(check_dev(dev), [])

    def test_a_project_name_without_the_short_name_is_refused(self):
        problems = check_laptop(named(SAFE_LAPTOP, "made-up-laptop"))
        self.assertIn("laptop: the project name must start with 'kittest'", problems)

    def test_an_image_without_the_short_name_is_refused(self):
        problems = check_dev(named(SAFE_DEV, "kittest-dev", "made-up-app:1.0"))
        self.assertIn("app: its image name must start with 'kittest'", problems)

    def test_a_volume_name_without_the_short_name_is_refused(self):
        laptop = copy.deepcopy(SAFE_LAPTOP)
        laptop["volumes"]["app-data"]["name"] = "made-up-data"
        problems = check_laptop(laptop)
        self.assertIn(
            "laptop: volume 'app-data' must have a name starting with 'kittest'", problems
        )

    def test_cloudflares_image_is_exempt(self):
        laptop = named(SAFE_LAPTOP, "kittest-laptop")
        laptop["services"]["app"]["image"] = "cloudflare/cloudflared:2026.10.7"
        self.assertNotIn("image", " ".join(check_laptop(laptop)))

    def test_another_apps_names_are_checked_against_its_own_short_name(self):
        laptop = named(SAFE_LAPTOP, f"{MADE_UP_APP.short_name}-laptop")
        laptop["services"]["app"]["image"] = f"{MADE_UP_APP.short_name}-app"
        laptop["services"]["app"]["environment"] = {f"{MADE_UP_APP.env_prefix}RUN_MODE": "laptop"}
        laptop["volumes"]["app-data"]["name"] = f"{MADE_UP_APP.short_name}-laptop-data"
        self.assertEqual(check_laptop(laptop, MADE_UP_APP), [])
        self.assertIn(
            "laptop: the project name must start with 'kittest'",
            check_laptop(laptop),
        )


class PrefixTests(SimpleTestCase):
    def test_the_run_mode_is_read_with_the_apps_prefix(self):
        problems = check_laptop(named(SAFE_LAPTOP, f"{MADE_UP_APP.short_name}-laptop"), MADE_UP_APP)
        self.assertIn("app: doesn't set laptop mode", problems)

    def test_the_laptop_file_rule_uses_the_apps_prefix(self):
        prefix = MADE_UP_APP.env_prefix
        problems = check_laptop_file_text(f"      {prefix}RUN_MODE: laptop\n", MADE_UP_APP)
        self.assertNotIn("RUN_MODE must be written once", " ".join(problems))
        problems = check_laptop_file_text("      KIT_RUN_MODE: laptop\n", MADE_UP_APP)
        self.assertIn(
            f"laptop file: {prefix}RUN_MODE must be written once, as the fixed value laptop",
            problems,
        )

    def test_development_refuses_the_apps_own_laptop_database_file(self):
        prefix = MADE_UP_APP.env_prefix
        dev = copy.deepcopy(SAFE_DEV)
        dev["services"]["app"]["environment"] = {
            f"{prefix}RUN_MODE": "development",
            f"{prefix}DB_PATH": f"/data/{MADE_UP_APP.database_file}",
        }
        problems = check_dev(dev, identity=MADE_UP_APP)
        self.assertIn("app: must set its own database file name, not the laptop's", problems)


class WholeCheckTests(SimpleTestCase):
    def test_the_whole_check_passes_the_kits_settings_with_names(self):
        code, printed = run_main(
            named(SAFE_LAPTOP, "kittest-laptop"), named(SAFE_DEV, "kittest-dev")
        )
        # The safe samples have no tunnel, so only the tunnel rule may complain.
        self.assertNotIn("must start with", printed)
        self.assertNotIn("Check failed", printed)
        self.assertIn(code, (0, 1))


@tag("docker")
class RunsAsGitHubRunsItTests(SimpleTestCase):
    def test_the_script_runs_from_the_repo_root(self):
        # The identity reader must import and the check must run to an answer; with no
        # Compose file in the kit, Docker's answer is a refusal to read one.
        result = subprocess.run(  # noqa: S603 - this computer's own Python and the repo's script
            [sys.executable, "appkit/ops/check_compose.py"],
            cwd=KIT_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn(result.returncode, (0, 1))
        self.assertRegex(result.stdout, r"(Problem:|No problems|Check failed: Docker)")
