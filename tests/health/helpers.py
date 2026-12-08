"""Made-up set-up for the health and start-check tests (U3b, Step 10).

The kit's own test project is not a running app: its test switch is on, its
`appkit/testing/` folder is there, its key file is a marked test one, and it has no
copy record. `ready_to_start()` gives the start check a clean app instead: the switch
off, the test helpers' folder looked for somewhere it isn't, an unmarked made-up key
file, and a made-up copy record. Each test then breaks one thing.
"""

import contextlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import override_settings

from appkit.core.copy_record import FILE_NAME as COPY_RECORD
from appkit.testing.cloudflare import TEST_MARK_FIELD, key_file_text

MADE_UP_VERSION = "v0.0.7"
MADE_UP_RECORD = {"version": MADE_UP_VERSION, "copied_at": "2026-12-01T09:30:00+00:00"}


def unmarked_key_file_text():
    """A real-shaped made-up key file, as the real key helper writes it: no test mark."""
    content = json.loads(key_file_text())
    del content[TEST_MARK_FIELD]
    return json.dumps(content)


class MadeUpApp:
    """A throwaway folder standing in for an app's root: its copy record and key file."""

    def __init__(self):
        self._folder = tempfile.TemporaryDirectory(prefix="kittest-app-")
        self.root = Path(self._folder.name)
        self.record = self.root / COPY_RECORD
        self.keys = self.root / "cf-keys.json"
        self.testing = self.root / "appkit" / "testing"
        self.write_record(MADE_UP_RECORD)
        self.keys.write_text(unmarked_key_file_text(), encoding="utf-8")

    def write_record(self, content):
        text = content if isinstance(content, str) else json.dumps(content)
        self.record.write_text(text, encoding="utf-8")

    def cleanup(self):
        self._folder.cleanup()


@contextlib.contextmanager
def ready_to_start(app=None):
    """Within this, the start check and health see a clean made-up app."""
    own = app is None
    app = app or MadeUpApp()
    try:
        with (
            override_settings(APPKIT_TESTING=False, CF_KEYS_FILE=str(app.keys)),
            patch("appkit.core.copy_record.REPO_ROOT", app.root),
            patch("appkit.health.services.TESTING_FOLDER", app.testing),
        ):
            yield app
    finally:
        if own:
            app.cleanup()


class ReadyToStartMixin:
    """For test classes whose every test runs the start check on a clean made-up app."""

    def setUp(self):
        super().setUp()
        self.app = MadeUpApp()
        self.addCleanup(self.app.cleanup)
        context = ready_to_start(self.app)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
