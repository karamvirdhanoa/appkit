"""Log lines read the same: every shared logger keeps the area name it had in the
journal, built from the identity's `log_prefix` (BR2.3, NFR4.17). Read from the
running code, not the source.

Lifted from the journal's `tests/sp2_untangle_identity/test_logger_names.py` at
`6ef01aa`, with its `logger_names_in_use` and `modules_calling_get_logger` readers
(from `capture.py`) copied in. Written again for the kit: the expected list is the
journal's baseline rows for the shared modules, moved under `appkit.`, with the
journal's `moodjournal` prefix replaced by the identity's `log_prefix` (the journal's
own rows for `journal.*` stay in the journal). The formatter check uses the kit's
prefix in place of `moodjournal`.
"""

import ast
import importlib
import logging
from pathlib import Path

from django.test import SimpleTestCase

from appkit.core.identity import identity
from appkit.core.logsetup import EventFormatter

KIT_ROOT = Path(__file__).resolve().parents[2]


def expected_names():
    """The journal's baseline at 6ef01aa for its shared modules, kit paths."""
    prefix = identity().log_prefix
    access, health, web = f"{prefix}.access", f"{prefix}.health", f"{prefix}.web"
    return {
        "appkit.access.guess_limit": [access],
        "appkit.access.invites": [access],
        "appkit.access.lockgate": [access],
        "appkit.access.management.commands.link_owner": [access],
        "appkit.access.middleware": [access],
        "appkit.access.passcode": [access],
        "appkit.access.services": [access],
        "appkit.health.management.commands.start_check": [health],
        "appkit.keyhelper.fetch_cf_keys": ["fetch_cf_keys"],
        "appkit.web.middleware": [web],
        "appkit.web.views": [access],
    }


def module_name(path):
    return ".".join(path.relative_to(KIT_ROOT).with_suffix("").parts)


def modules_calling_get_logger():
    """Each module under `appkit/` whose source calls `getLogger`."""
    return sorted(
        module_name(path)
        for path in sorted((KIT_ROOT / "appkit").rglob("*.py"))
        if any(
            isinstance(node, ast.Attribute) and node.attr == "getLogger"
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        )
    )


def logger_names_in_use():
    """Each module's loggers as the running code names them."""
    found = {}
    for name in modules_calling_get_logger():
        module = importlib.import_module(name)
        names = {value.name for value in vars(module).values() if isinstance(value, logging.Logger)}
        found[name] = sorted(names)
    return found


class LoggerNameTests(SimpleTestCase):
    def test_every_shared_logger_keeps_its_journal_area_name(self):
        self.assertEqual(logger_names_in_use(), expected_names())

    def test_no_module_gained_or_lost_a_logger(self):
        self.assertEqual(modules_calling_get_logger(), sorted(expected_names()))

    def test_the_formatter_still_treats_the_apps_lines_as_events(self):
        formatter = EventFormatter()
        own_name = f"{identity().log_prefix}.access"
        own = logging.LogRecord(own_name, logging.INFO, "", 0, "made_up", (), None)
        other = logging.LogRecord("made.up.library", logging.INFO, "", 0, "secret", (), None)
        self.assertEqual(formatter.format(own), "INFO event=made_up")
        self.assertEqual(formatter.format(other), "INFO event=library_log source=made.up.library")
