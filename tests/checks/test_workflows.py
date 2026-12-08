"""The workflow-pinning test (NFR7.4; cicd-pipeline sections 2 and 3).

It reads every workflow file the kit has (`checks.yml`, and since U3c `release.yml`)
and fails on:

- an action that isn't GitHub's own, or isn't pinned to a full commit id;
- any permission other than the file's allowed one: reading the code
  (`contents: read`) for the checks, writing release files (`contents: write`) for
  the release check only (BR1.6);
- any trigger other than the file's allowed ones;
- a checkout that keeps the token (`persist-credentials` must be `false`).

The files are read as plain text, line by line, so no YAML library is needed.

New for the kit (no journal source).
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
ALLOWED_TRIGGERS = {
    "checks.yml": {"pull_request", "push"},
    "release.yml": {"release"},
}
ALLOWED_PERMISSION = {
    "checks.yml": "contents: read",
    "release.yml": "contents: write",
}
PINNED_ACTION = re.compile(r"^actions/[a-z-]+@[0-9a-f]{40}$")
USES = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")


def workflow_files():
    return sorted(WORKFLOWS.glob("*.y*ml"))


def block(lines, key, indent=0):
    """The lines under a `key:` line at `indent` spaces, up to the next line at that
    indent or less. A value written on the key's own line is returned as one line."""
    found, inside = [], False
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        depth = len(line) - len(line.lstrip())
        if inside:
            if depth <= indent:
                break
            found.append(line)
        elif depth == indent and line.strip().startswith(f"{key}:"):
            inside = True
            rest = line.split(":", 1)[1].strip()
            if rest:
                found.append(" " * (indent + 2) + rest)
    return found


def child_keys(lines):
    depth = min(len(line) - len(line.lstrip()) for line in lines)
    return {
        line.strip().split(":", 1)[0] for line in lines if len(line) - len(line.lstrip()) == depth
    }


def lines_of(path):
    return path.read_text(encoding="utf-8").splitlines()


def check(path):
    """The problems in one workflow file, as plain sentences."""
    lines = lines_of(path)
    problems = []
    for line in lines:
        match = USES.match(line)
        if match and not PINNED_ACTION.match(match.group(1)):
            problems.append(f"{path.name}: an action isn't GitHub's own pinned to a commit id")
    permission_lines = [line.strip() for line in lines if line.strip().startswith("permissions")]
    for number, line in enumerate(lines):
        if line.strip().startswith("permissions:"):
            depth = len(line) - len(line.lstrip())
            granted = [
                entry.strip() for entry in block(lines[number:], "permissions", indent=depth)
            ]
            allowed_permission = ALLOWED_PERMISSION.get(path.name, "contents: read")
            if granted != [allowed_permission]:
                problems.append(f"{path.name}: a permission other than {allowed_permission}")
    for number, line in enumerate(lines):
        match = USES.match(line)
        if match and match.group(1).startswith("actions/checkout@"):
            step_depth = len(line) - len(line.lstrip())
            step = []
            for later in lines[number + 1 :]:
                if later.strip() and len(later) - len(later.lstrip()) <= step_depth:
                    break
                step.append(later)
            settings = [entry.strip() for entry in block(step, "with", step_depth + 2)]
            if "persist-credentials: false" not in settings:
                problems.append(f"{path.name}: a checkout keeps the token")
    if not permission_lines:
        problems.append(f"{path.name}: no permissions line")
    triggers = block(lines, "on")
    allowed = ALLOWED_TRIGGERS.get(path.name, set())
    if not triggers or child_keys(triggers) - allowed:
        problems.append(f"{path.name}: a trigger other than {sorted(allowed)}")
    return problems


class WorkflowPinningTests(SimpleTestCase):
    def test_the_checks_workflow_exists(self):
        self.assertTrue((WORKFLOWS / "checks.yml").is_file())

    def test_every_workflow_file_is_known(self):
        for path in workflow_files():
            with self.subTest(file=path.name):
                self.assertIn(path.name, ALLOWED_TRIGGERS)

    def test_every_workflow_passes(self):
        for path in workflow_files():
            with self.subTest(file=path.name):
                self.assertEqual(check(path), [])

    def test_the_checks_workflow_runs_every_check(self):
        text = (WORKFLOWS / "checks.yml").read_text(encoding="utf-8")
        for step in (
            "ruff format --check .",
            "ruff check .",
            "coverage report --fail-under=80",
            "makemigrations --check --dry-run",
            "checks/nothing_private.py",
            "pip-audit -r requirements.txt",
            "pip-audit -r requirements-dev.txt",
            "KIT_TEST_BROWSER: firefox",
            "KIT_TEST_BROWSER: chromium",
        ):
            with self.subTest(step=step):
                self.assertIn(step, text)


class ReleaseWorkflowTests(SimpleTestCase):
    """The release check's own promises (cicd-pipeline section 3; BR1.5 to BR1.7)."""

    def setUp(self):
        self.text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        self.lines = self.text.splitlines()

    def test_it_runs_only_when_a_release_is_published(self):
        self.assertEqual(
            [line.strip() for line in block(self.lines, "on")],
            ["release:", "types: [published]"],
        )

    def test_it_builds_from_the_tag_never_from_main(self):
        self.assertIn("ref: refs/tags/${{ env.TAG }}", self.text)
        self.assertIn('--commit "refs/tags/$TAG"', self.text)
        working = [line for line in self.lines if not line.lstrip().startswith("#")]
        self.assertFalse([line for line in working if "main" in line])

    def test_it_refuses_a_bad_tag_and_a_second_run_before_building(self):
        order = [
            self.text.index("^v[0-9]+\\.[0-9]+\\.[0-9]+$"),
            self.text.index("Refuse to run twice"),
            self.text.index("appkit/tools/build_release.py"),
            self.text.index("gh release upload"),
            self.text.index("notes-line"),
            self.text.index("verify-notes"),
        ]
        self.assertEqual(order, sorted(order))

    def test_it_checks_the_released_migrations(self):
        self.assertIn("--released tests/reference/released-migrations.json", self.text)

    def test_it_never_replaces_an_attached_file(self):
        self.assertNotIn("--clobber", self.text)
        self.assertIn("gh release delete-asset", self.text)

    def test_the_only_token_is_the_runs_own_given_as_gh_token(self):
        self.assertNotIn("secrets.", self.text)
        token_lines = [line.strip() for line in self.lines if "token" in line.lower()]
        self.assertTrue(token_lines)
        for line in token_lines:
            with self.subTest(line=line):
                self.assertTrue(
                    line == "GH_TOKEN: ${{ github.token }}" or line.startswith("#"), line
                )

    def test_every_step_that_runs_gh_is_given_the_token(self):
        steps = self.text.split("\n      - ")
        for step in steps:
            if "gh release" in step:
                with self.subTest(step=step.splitlines()[0]):
                    self.assertIn("GH_TOKEN: ${{ github.token }}", step)

    def test_the_tag_reaches_the_shell_only_as_an_environment_value(self):
        run_lines = [line for line in self.lines if "github.event" in line]
        self.assertEqual([line.strip() for line in run_lines], [
            "TAG: ${{ github.event.release.tag_name }}"
        ])  # fmt: skip


class CatchesProblemsTests(SimpleTestCase):
    """The checker itself catches each kind of problem, on made-up workflow files."""

    def write(self, text, name="checks.yml"):
        import tempfile

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / name
        path.write_text(text, encoding="utf-8")
        return path

    def made_up(
        self,
        uses="actions/checkout@" + "a" * 40,
        permissions="contents: read",
        trigger="  pull_request:\n    branches: [main]\n",
        keep="false",
    ):
        return (
            "name: Made-up\n"
            f"on:\n{trigger}"
            f"permissions:\n  {permissions}\n"
            "jobs:\n  made-up:\n    runs-on: ubuntu-24.04\n    steps:\n"
            f"      - uses: {uses}\n"
            f"        with:\n          persist-credentials: {keep}\n"
            "      - run: echo made-up\n"
        )

    def test_a_clean_made_up_file_passes(self):
        self.assertEqual(check(self.write(self.made_up())), [])

    def test_a_checkout_that_keeps_the_token_fails(self):
        self.assertTrue(check(self.write(self.made_up(keep="true"))))
        bare = self.made_up().replace("        with:\n          persist-credentials: false\n", "")
        self.assertIn("checks.yml: a checkout keeps the token", check(self.write(bare)))

    def test_a_made_up_release_file_may_write_release_files_only(self):
        release = {"trigger": "  release:\n    types: [published]\n"}
        self.assertEqual(
            check(
                self.write(self.made_up(permissions="contents: write", **release), "release.yml")
            ),
            [],
        )
        for permissions in ("contents: read", "packages: write"):
            with self.subTest(permissions=permissions):
                text = self.made_up(permissions=permissions, **release)
                self.assertTrue(check(self.write(text, "release.yml")))
        text = self.made_up(permissions="contents: write")
        self.assertTrue(check(self.write(text, "release.yml")), "a pull_request trigger")

    def test_a_tag_pinned_action_fails(self):
        self.assertTrue(check(self.write(self.made_up(uses="actions/checkout@v4"))))

    def test_an_outside_action_fails_even_when_pinned(self):
        self.assertTrue(check(self.write(self.made_up(uses="made-up/action@" + "b" * 40))))

    def test_a_write_permission_fails(self):
        self.assertTrue(check(self.write(self.made_up(permissions="contents: write"))))

    def test_another_trigger_fails(self):
        text = self.made_up().replace("  pull_request:\n", "  pull_request_target:\n")
        self.assertTrue(check(self.write(text)))

    def test_a_job_level_permission_is_checked_too(self):
        text = self.made_up() + "    permissions:\n      id-token: write\n"
        self.assertTrue(check(self.write(text)))
