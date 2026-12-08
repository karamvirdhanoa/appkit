"""The import boundary (BR2.4, BR3.4): nothing in `appkit/` imports the kit's test
project, its example app, its checks, its tests or any app's code, read from the
source with Python's own parser.

Built on the journal's `tests/sp1_untangle_screens/test_import_boundary.py` at
`6ef01aa` (its `imported_modules` reader is lifted unchanged); the forbidden names
are the kit's.
"""

import ast
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = ("kitproject", "kitdemo", "checks", "tests", "journal", "moodjournal", "web", "health")


def imported_modules(path):
    """Every module a Python file imports, at any depth in the file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def files_importing(folder, names):
    return {
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / folder).rglob("*.py"))
        if any(module.split(".")[0] in names for module in imported_modules(path))
    }


class ImportBoundaryTests(SimpleTestCase):
    def test_nothing_in_appkit_imports_outside_the_kit(self):
        self.assertEqual(files_importing("appkit", FORBIDDEN), set())

    def test_the_check_finds_an_import_when_there_is_one(self):
        # The example app imports the kit, so the check can see an import.
        self.assertIn("kitdemo/views.py", files_importing("kitdemo", ("appkit",)))

    def test_no_relative_import_reaches_out_of_appkit(self):
        for path in sorted((ROOT / "appkit").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level:
                    depth = len(path.relative_to(ROOT / "appkit").parts) - 1
                    with self.subTest(file=path.name):
                        self.assertLessEqual(node.level - 1, depth)

    def test_shared_templates_use_no_app_template_or_tag(self):
        for path in sorted((ROOT / "appkit" / "web" / "templates").rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(template=path.name):
                self.assertNotIn('"journal/', text)
                self.assertNotIn('"kitdemo/', text)
                self.assertNotIn("journal_tags", text)
