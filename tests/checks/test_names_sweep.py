"""Shared code names no app's values: it reads them from the identity (FR1.3, BR1.4,
functional-spec W2).

String literals are read with Python's own parser, so comments and docstrings, which
may still mention the journal, are not matched.

Lifted from the journal's `tests/sp2_untangle_identity/test_names_sweep.py` at
`6ef01aa`. Written again for the kit: the shared code is everything under `appkit/`
(the journal's shared folders, `moodjournal/config.py` and `moodjournal/logsetup.py`
moved there), the templates are `appkit/web/templates/`, and the values looked for are
the journal's and also the kit's own test identity's (its `KIT_` settings, `X-Kit-Script`,
`kittest`), so neither app's name can creep into shared code.
"""

import ast
import re
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

KIT_ROOT = Path(__file__).resolve().parents[2]
SHARED_TEMPLATES = KIT_ROOT / "appkit" / "web" / "templates"

# Split, so this test file holds no copy of either header's name.
APP_LITERALS = (
    "MOOD_",
    "X-Mood-" + "Script",
    "journal.sqlite3",
    "moodjournal",
    "journal-unsaved-entry",
    "journal-tab",
    # The kit's own prefix is looked for through its settings' names, since "KIT_" alone
    # is also the end of the shared "APPKIT_" setting names.
    "KIT_RUN_MODE",
    "KIT_DB_PATH",
    "X-Kit-" + "Script",
    "kittest",
    "Kit Test App",
)
APP_NAMES = ("Journal", "Mood Journal")
# In a template, the app name as a word anywhere in its text.
NAME_IN_TEMPLATE = re.compile(r"\bJournal\b")


def shared_python_files():
    return sorted((KIT_ROOT / "appkit").rglob("*.py"))


def docstring_nodes(tree):
    """The docstring constant of the module and of each class and function."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ) and (
            node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        ):
            found.add(id(node.body[0].value))
    return found


def string_literals(path):
    """Every string literal in a Python file except docstrings, f-string parts included."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    skipped = docstring_nodes(tree)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
    ]


def app_names_in(literals):
    found = set()
    for text in literals:
        found.update(literal for literal in APP_LITERALS if literal in text)
        if text in APP_NAMES:
            found.add(text)
    return found


class PythonSweepTests(SimpleTestCase):
    def test_no_shared_python_module_names_an_apps_value(self):
        offenders = {}
        for path in shared_python_files():
            found = app_names_in(string_literals(path))
            if found:
                offenders[path.relative_to(KIT_ROOT).as_posix()] = sorted(found)
        self.assertEqual(offenders, {})

    def test_the_sweep_covers_the_shared_modules(self):
        names = {path.relative_to(KIT_ROOT).as_posix() for path in shared_python_files()}
        for expected in (
            "appkit/access/pages.py",
            "appkit/access/apps.py",
            "appkit/testing/browser.py",
            "appkit/web/icon.py",
            "appkit/health/management/commands/start_check.py",
            "appkit/core/config.py",
            "appkit/core/logsetup.py",
        ):
            self.assertIn(expected, names)


class SweepCatchesTests(SimpleTestCase):
    """The sweep itself finds an app's value, so a pass means something."""

    def test_a_literal_is_found_but_a_docstring_or_comment_is_not(self):
        source = (
            '"""Mentions moodjournal in a docstring."""\n'
            "# moodjournal in a comment\n"
            'NAME = "moodjournal.access"\n'
            'TITLE = "Journal"\n'
            'PART = f"{NAME}-journal-tab"\n'
        )
        folder = tempfile.TemporaryDirectory(prefix="made-up-sweep-")
        self.addCleanup(folder.cleanup)
        tree_file = Path(folder.name) / "made_up_module.py"
        tree_file.write_text(source, encoding="utf-8")
        found = app_names_in(string_literals(tree_file))
        self.assertEqual(found, {"moodjournal", "Journal", "journal-tab"})

    def test_a_word_containing_journal_is_not_the_app_name(self):
        self.assertEqual(app_names_in(["My Journal entries", "journal"]), set())


class TemplateSweepTests(SimpleTestCase):
    def test_no_shared_template_names_an_apps_value(self):
        offenders = {}
        for path in sorted(SHARED_TEMPLATES.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            found = {literal for literal in APP_LITERALS if literal in text}
            found.update(f'"{name}"' for name in APP_NAMES if f'"{name}"' in text)
            if NAME_IN_TEMPLATE.search(text):
                found.add("Journal")
            if found:
                offenders[path.name] = sorted(found)
        self.assertEqual(offenders, {})

    def test_the_template_sweep_reads_the_shared_pages(self):
        names = {path.name for path in SHARED_TEMPLATES.rglob("*.html")}
        self.assertTrue({"base.html", "sign_in.html", "passcode.html"} <= names)
