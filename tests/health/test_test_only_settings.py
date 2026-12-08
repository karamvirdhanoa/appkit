"""The Compose check refuses the browser tests' DJANGO_ALLOW_ASYNC_UNSAFE in either
Compose file or the Dockerfile (cicd-pipeline.md, Job 2). Docker isn't needed.

Lifted from the journal's `tests/u3_mood_log/test_check_compose.py` at `6ef01aa`.
Written again for the kit: the script is `appkit/ops/check_compose.py`, and the files
fed to it are the made-up laptop and development texts and samples in
`tests/health/test_check_compose_rules.py` (`kittest` names) in place of the journal's
real files. Kept in the journal: the check that its own Compose files and Dockerfile
pass (the kit has none until U4).
"""

import contextlib
import copy
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from appkit.ops import check_compose
from appkit.ops.check_compose import check_test_only_settings
from tests.health.test_check_compose_rules import (
    MADE_UP_DEV_TEXT,
    MADE_UP_LAPTOP_TEXT,
    SAFE_DEV,
    SAFE_LAPTOP,
)

MADE_UP_DOCKERFILE = "# A made-up Dockerfile for the tests.\nFROM made-up\nUSER 10001:10001\n"
MODULE = "appkit.ops.check_compose"


class TextRuleTests(SimpleTestCase):
    def test_the_made_up_files_pass(self):
        for name, text in (
            (check_compose.LAPTOP_FILE, MADE_UP_LAPTOP_TEXT),
            (check_compose.DEV_FILE, MADE_UP_DEV_TEXT),
            (check_compose.DOCKERFILE, MADE_UP_DOCKERFILE),
        ):
            with self.subTest(name=name):
                self.assertEqual(check_test_only_settings(name, text), [])

    def test_the_setting_in_a_compose_file_is_refused(self):
        text = MADE_UP_DEV_TEXT + '\n      DJANGO_ALLOW_ASYNC_UNSAFE: "true"\n'
        problems = check_test_only_settings("compose.dev.yaml", text)
        self.assertEqual(len(problems), 1)
        self.assertIn("for the browser tests only", problems[0])

    def test_the_setting_in_the_dockerfile_is_refused(self):
        text = MADE_UP_DOCKERFILE + "\nENV DJANGO_ALLOW_ASYNC_UNSAFE=true\n"
        self.assertTrue(check_test_only_settings("Dockerfile", text))

    def test_a_comment_mentioning_it_is_allowed(self):
        text = "# Never set DJANGO_ALLOW_ASYNC_UNSAFE here.\nFROM made-up\n"
        self.assertEqual(check_test_only_settings("Dockerfile", text), [])


class CommandTests(SimpleTestCase):
    def run_main(self, laptop=SAFE_LAPTOP, dev=SAFE_DEV, texts=None):
        texts = {
            check_compose.LAPTOP_FILE: MADE_UP_LAPTOP_TEXT,
            check_compose.DEV_FILE: MADE_UP_DEV_TEXT,
            check_compose.DOCKERFILE: MADE_UP_DOCKERFILE,
        } | (texts or {})
        outputs = [
            SimpleNamespace(returncode=0, stdout=json.dumps(laptop)),
            SimpleNamespace(returncode=0, stdout=json.dumps(dev)),
        ]

        def read_text(path, *args, **kwargs):
            return texts[path.name]

        printed = io.StringIO()
        with (
            patch(f"{MODULE}.subprocess.run", side_effect=outputs),
            patch(f"{MODULE}.Path.read_text", autospec=True, side_effect=read_text),
            contextlib.redirect_stdout(printed),
        ):
            code = check_compose.main()
        return code, printed.getvalue()

    def test_the_safe_set_up_passes(self):
        code, printed = self.run_main()
        self.assertEqual(code, 0, printed)

    def test_the_setting_in_dockers_resolved_settings_fails_the_command(self):
        dev = copy.deepcopy(SAFE_DEV)
        dev["services"]["app"]["environment"]["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
        code, printed = self.run_main(dev=dev)
        self.assertEqual(code, 1)
        self.assertIn("compose.dev.yaml: app gets DJANGO_ALLOW_ASYNC_UNSAFE", printed)

    def test_the_setting_in_the_dockerfile_fails_the_command(self):
        code, printed = self.run_main(texts={"Dockerfile": "ENV DJANGO_ALLOW_ASYNC_UNSAFE=true\n"})
        self.assertEqual(code, 1)
        self.assertIn("Dockerfile: sets DJANGO_ALLOW_ASYNC_UNSAFE", printed)
