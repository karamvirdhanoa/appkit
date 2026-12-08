"""The shared routes, the one page-script header, the Cloudflare-token layer on every
route in both run modes, and the start-up refusal of a wrong page name (BR1.2, BR3.6,
BR3.8, BR4.1, FR1.1, NFR1.1, NFR1.3, NFR1.6, functional-spec W1, W3).

Built on the journal's `tests/sp1_untangle_screens/` files at `6ef01aa`, written again
for the kit's test project:

- `test_routes.py`: the shared routes are the journal's shared ones at `6ef01aa`
  (copied below from its baseline's route list), then the example app's two;
- `test_single_header.py`: the header is read once from the identity file (the kit's
  `X-Kit-Script`), no shared module holds the literal, and every check reads it from
  `appkit.access.pages`;
- `test_token_sweep.py`: lifted, over the kit's test project's routes with a made-up
  note number;
- `test_startup_refusal.py`: lifted, with the kit's test project's settings and its
  example app's route names in place of the journal's.

Made-up values only.
"""

import re
import tomllib
from pathlib import Path

from django.core.checks import run_checks
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import URLResolver, get_resolver

from appkit.access import lockgate, pages
from appkit.access import middleware as access_middleware
from appkit.access.apps import PAGE_NAMES_CHECK_ID
from appkit.core.identity import identity
from appkit.testing.cloudflare import TOKEN_HEADER
from appkit.web import middleware as web_middleware
from tests.access.helpers import TokenClient
from tests.health.helpers import ready_to_start

KIT_ROOT = Path(__file__).resolve().parents[2]
DEV_URLCONF = "tests.web.dev_urls"
LAPTOP = {"IS_DEVELOPMENT": False}
DEVELOPMENT = {"IS_DEVELOPMENT": True, "ROOT_URLCONF": DEV_URLCONF}
RUN_MODES = (("laptop", LAPTOP), ("development", DEVELOPMENT))

# The journal's shared routes at 6ef01aa, from its baseline's route list.
JOURNAL_SHARED_ROUTES = [
    ("app-css", "assets/app.css"),
    ("icon-png", "assets/icon.png"),
    ("icon-svg", "assets/icon.svg"),
    ("invite", "invite"),
    ("invite-link-script", "assets/invite-link.js"),
    ("invite-new-link", "invite/new-link"),
    ("manifest", "manifest.webmanifest"),
    ("passcode", "passcode"),
    ("passcode-change", "passcode/change"),
    ("passcode-eye-script", "assets/passcode-eye.js"),
    ("passcode-forgot", "passcode/forgot"),
    ("passcode-idle-script", "assets/passcode-idle.js"),
    ("passcode-new", "passcode/new"),
    ("passcode-set", "passcode/set"),
    ("passcode-settings", "passcode/settings"),
    ("passcode-status", "passcode/status"),
    ("passcode-turn-off", "passcode/turn-off"),
    ("phone-copy-script", "assets/phone-copy.js"),
    ("set-password", "join/<str:link>"),
    ("sign-in", "sign-in"),
    ("sign-out", "sign-out"),
]
EXAMPLE_APP_ROUTES = [("note-detail", "notes/<int:note_id>"), ("note-list", "")]
KIT_ROUTES = sorted(JOURNAL_SHARED_ROUTES + EXAMPLE_APP_ROUTES)
DEVELOPMENT_ROUTES = sorted([*KIT_ROUTES, ("dev-email-check", "dev/email-check")])

HEADER = "X-Kit-" + "Script"  # split, so this test file holds no copy of it
MADE_UP_VALUES = {"<int:note_id>": "1", "<str:link>": "made-up-link"}
GOOD_MENU = [{"route": "note-list", "label": "My notes", "test_id": "start-notes-link"}]
BAD_SETTINGS = (
    ({"APPKIT_EXTRA_OPEN_PAGES": ["made-up-open"]}, "made-up-open"),
    ({"APPKIT_EXTRA_OWNER_ONLY_PAGES": ["made-up-owner"]}, "made-up-owner"),
    ({"APPKIT_HOME_PAGE": "made-up-home"}, "made-up-home"),
    (
        {
            "APPKIT_MENU_ITEMS": [
                *GOOD_MENU,
                {"route": "made-up-menu", "label": "X", "test_id": "x"},
            ]
        },
        "made-up-menu",
    ),
    ({"APPKIT_SIGNED_OUT_SCRIPTS": ["note-list"]}, "note-list"),
    ({"APPKIT_SIGNED_OUT_SCRIPTS": ["made-up-script"]}, "made-up-script"),
)


def route_pairs(urlconf=None):
    """Every (route name, address pattern) pair, sorted, for one address list."""
    found = []

    def walk(patterns, prefix=""):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns, prefix + str(pattern.pattern))
            elif pattern.name:
                found.append((pattern.name, prefix + str(pattern.pattern)))

    walk(get_resolver(urlconf).url_patterns)
    return sorted(found)


def made_up_address(route):
    return "/" + re.sub(r"<[^>]+>", lambda found: MADE_UP_VALUES[found[0]], route)


def page_check_errors():
    return [error for error in run_checks() if error.id == PAGE_NAMES_CHECK_ID]


class RouteTests(SimpleTestCase):
    def test_laptop_routes_are_the_journals_shared_ones_and_the_example_apps(self):
        self.assertEqual(route_pairs(), KIT_ROUTES)

    def test_development_routes_add_only_the_email_check(self):
        self.assertEqual(route_pairs(DEV_URLCONF), DEVELOPMENT_ROUTES)

    def test_development_patterns_stay_importable_from_the_shared_list(self):
        from appkit.web.urls import development_patterns

        self.assertEqual(
            [(p.name, str(p.pattern)) for p in development_patterns()],
            [("dev-email-check", "dev/email-check")],
        )


class OneDefinitionTests(SimpleTestCase):
    def test_no_shared_python_module_holds_the_literal(self):
        holders = [
            path.relative_to(KIT_ROOT).as_posix()
            for path in sorted((KIT_ROOT / "appkit").rglob("*.py"))
            if HEADER in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(holders, [])

    def test_the_identity_file_holds_the_header(self):
        with (KIT_ROOT / "app-identity.toml").open("rb") as handle:
            self.assertEqual(tomllib.load(handle)["script_header"], HEADER)

    def test_every_check_reads_the_one_definition(self):
        self.assertEqual(pages.SCRIPT_HEADER, identity().script_header)
        self.assertEqual(pages.SCRIPT_HEADER, HEADER)
        self.assertIs(access_middleware.SCRIPT_HEADER, pages.SCRIPT_HEADER)
        self.assertIs(lockgate.SCRIPT_HEADER, pages.SCRIPT_HEADER)
        self.assertIs(web_middleware.SCRIPT_HEADER, pages.SCRIPT_HEADER)


class HeaderStillWorksTests(TestCase):
    def test_a_signed_out_page_script_still_gets_the_reply_word(self):
        # No account for this made-up email: the who-is-this check answers.
        response = TokenClient().get("/", headers={HEADER: "1"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"result": "signed-out"})


class TokenSweepTests(TestCase):
    def assert_refused_everywhere(self, client, urlconf=None):
        routes = route_pairs(urlconf)
        self.assertGreaterEqual(len(routes), len(KIT_ROUTES))
        for name, route in routes:
            for method in ("get", "post"):
                with self.subTest(route=name, method=method):
                    response = getattr(client, method)(made_up_address(route))
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.content, b"Forbidden")
                    self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")

    def test_no_token_is_refused_on_every_route_in_both_run_modes(self):
        with override_settings(**LAPTOP):
            self.assert_refused_everywhere(Client())
        with override_settings(**DEVELOPMENT):
            self.assert_refused_everywhere(Client(), DEV_URLCONF)

    def test_a_bad_token_is_refused_on_every_route_in_both_run_modes(self):
        bad = {TOKEN_HEADER: "made-up.not-a.token"}
        with override_settings(**LAPTOP):
            self.assert_refused_everywhere(Client(headers=bad))
        with override_settings(**DEVELOPMENT):
            self.assert_refused_everywhere(Client(headers=bad), DEV_URLCONF)


class StartUpRefusalTestCase(TestCase):
    def setUp(self):
        pages.forget_page_lists()
        self.addCleanup(pages.forget_page_lists)

    def assert_refused(self, expected_name):
        problems = pages.check_page_names()
        self.assertTrue(any(expected_name in problem for problem in problems), problems)
        errors = page_check_errors()
        self.assertTrue(any(expected_name in error.msg for error in errors), errors)
        with self.assertRaises(CommandError) as refused:
            call_command("start_check")
        self.assertIn(expected_name, str(refused.exception))


class KitSettingsStartTests(StartUpRefusalTestCase):
    def test_the_test_projects_own_settings_start_in_both_run_modes(self):
        for mode, values in RUN_MODES:
            with self.subTest(mode=mode), override_settings(**values):
                self.assertEqual(pages.check_page_names(), [])
                self.assertEqual(page_check_errors(), [])
                # Since U3b the start check also refuses the test set-up itself
                # (test switch, test helpers, test keys, no copy record).
                with ready_to_start():
                    call_command("start_check")

    def test_the_development_only_page_is_skipped_on_the_laptop_only(self):
        with override_settings(**LAPTOP):
            self.assertEqual(pages.check_page_names(), [])
        # Development mode without the email check's address is refused, naming it.
        with override_settings(IS_DEVELOPMENT=True):
            self.assert_refused("dev-email-check")


class BadNameTests(StartUpRefusalTestCase):
    def test_each_kind_of_unknown_name_stops_start_up_in_both_run_modes(self):
        for changes, name in BAD_SETTINGS:
            for mode, values in RUN_MODES:
                with self.subTest(mode=mode, name=name), override_settings(**values, **changes):
                    self.assert_refused(name)

    def test_a_signed_out_script_must_also_be_an_open_page(self):
        with override_settings(APPKIT_SIGNED_OUT_SCRIPTS=["note-list"]):
            self.assertIn(
                "APPKIT_SIGNED_OUT_SCRIPTS: 'note-list' is not an open page",
                pages.check_page_names(),
            )

    def test_a_menu_item_missing_a_field_is_refused(self):
        with override_settings(APPKIT_MENU_ITEMS=[{"route": "note-list", "label": "My notes"}]):
            self.assert_refused("APPKIT_MENU_ITEMS: item 1")

    def test_a_missing_home_page_is_refused(self):
        with override_settings(APPKIT_HOME_PAGE=""):
            self.assert_refused("APPKIT_HOME_PAGE")

    def test_every_bad_entry_is_named_on_its_own_line(self):
        with override_settings(
            APPKIT_EXTRA_OPEN_PAGES=["made-up-one", "made-up-two"],
            APPKIT_HOME_PAGE="made-up-three",
        ):
            problems = pages.check_page_names()
            self.assertEqual(len(problems), 3)
            with self.assertRaises(CommandError) as refused:
                call_command("start_check")
        lines = str(refused.exception).splitlines()
        for name in ("made-up-one", "made-up-two", "made-up-three"):
            self.assertEqual(sum(name in line for line in lines), 1)
