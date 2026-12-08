"""The workflow-pinning test (NFR7.4; cicd-pipeline sections 2 and 3).

It reads every workflow file the kit has (`checks.yml` now; `release.yml` arrives in
U3c) and fails on:

- an action that isn't GitHub's own, or isn't pinned to a full commit id;
- any permission other than reading the code (`contents: read`);
- any trigger other than the file's allowed ones.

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
            if granted != ["contents: read"]:
                problems.append(f"{path.name}: a permission other than contents: read")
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


class CatchesProblemsTests(SimpleTestCase):
    """The checker itself catches each kind of problem, on made-up workflow files."""

    def write(self, text, name="checks.yml"):
        import tempfile

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / name
        path.write_text(text, encoding="utf-8")
        return path

    def made_up(self, uses="actions/checkout@" + "a" * 40, permissions="contents: read"):
        return (
            "name: Made-up\n"
            "on:\n  pull_request:\n    branches: [main]\n"
            f"permissions:\n  {permissions}\n"
            "jobs:\n  made-up:\n    runs-on: ubuntu-24.04\n    steps:\n"
            f"      - uses: {uses}\n"
        )

    def test_a_clean_made_up_file_passes(self):
        self.assertEqual(check(self.write(self.made_up())), [])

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
