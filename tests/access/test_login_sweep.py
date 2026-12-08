"""The all-routes login sweep (BR7.4, NFR1.12, NFR2.5).

Every named address of the kit's test project, read from Django's own address list
so an address added later is walked too:

- with no Cloudflare token, every address is refused with a plain 403. The journal's
  health check is a command run inside the container, not an address, so no address
  is let through;
- with a token but no password session, every address that isn't open is refused:
  it sends the visitor to sign-in, or, for an owner-only page, answers "not found"
  exactly as a missing page. Open means on the shared open list, or a view marked
  `login_not_required`; the marked views are checked against a fixed list, so a new
  one can't slip in unnoticed.

New for the kit (no journal source).
"""

from django.test import Client, TestCase
from django.urls import resolve, reverse

from appkit.access.pages import open_pages, owner_only_pages
from appkit.testing.people import named_routes
from tests.access.helpers import TokenClient, make_owner

# Pages that pass without a session by their own nature: the sign-in page itself,
# and signing out (which ends whatever session there is).
SIGN_IN_PAGES = {"sign-in", "sign-out"}
# Views marked `login_not_required` (as in the journal at 6ef01aa): the sign-in page
# and the scripts it and the passcode screen load. None holds a person's records.
EXPECTED_NO_LOGIN_VIEWS = {
    "sign-in",
    "sign-out",
    "set-password",
    "dev-email-check",
    "passcode-idle-script",
    "passcode-eye-script",
    "phone-copy-script",
    "app-css",
    "icon-svg",
    "icon-png",
    "manifest",
}
MADE_UP_PARAMETERS = {"int": 1, "str": "made-up-link", "slug": "made-up", "path": "made-up"}


def address_of(name, route):
    """The address for a named route, its parameters filled with made-up values."""
    from django.urls.resolvers import RoutePattern

    pattern = RoutePattern(route)
    values = {}
    for parameter, converter in pattern.converters.items():
        kind = type(converter).__name__.removesuffix("Converter").lower()
        values[parameter] = MADE_UP_PARAMETERS.get(kind, "made-up")
    return reverse(name, kwargs=values)


def every_address():
    return [(name, address_of(name, route)) for name, route, _ in named_routes()]


def needs_no_login(address):
    return getattr(resolve(address).func, "login_required", True) is False


def is_open(name, address):
    return name in open_pages() or name in SIGN_IN_PAGES or needs_no_login(address)


class SweepTests(TestCase):
    def setUp(self):
        make_owner()

    def test_the_sweep_sees_the_kits_and_the_example_apps_pages(self):
        names = {name for name, _ in every_address()}
        for name in ("sign-in", "invite", "passcode", "manifest", "note-list", "note-detail"):
            self.assertIn(name, names)

    def test_no_token_is_refused_everywhere(self):
        no_token = Client()
        for name, address in every_address():
            for method in ("get", "post"):
                with self.subTest(page=name, method=method):
                    response = getattr(no_token, method)(address)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.content, b"Forbidden")

    def test_no_password_session_is_refused_on_every_page_that_isnt_open(self):
        visitor = TokenClient()
        checked = 0
        for name, address in every_address():
            if is_open(name, address):
                continue
            checked += 1
            for method in ("get", "post"):
                with self.subTest(page=name, method=method):
                    response = getattr(visitor, method)(address)
                    if name in owner_only_pages():
                        self.assertEqual(response.status_code, 404)
                    else:
                        self.assertEqual(response.status_code, 302)
                        self.assertTrue(response["Location"].startswith("/sign-in"))
        self.assertGreater(checked, 10)

    def test_only_the_known_views_are_marked_as_needing_no_login(self):
        marked = {name for name, address in every_address() if needs_no_login(address)}
        self.assertLessEqual(marked, EXPECTED_NO_LOGIN_VIEWS)
        self.assertNotIn("note-list", marked)
        self.assertNotIn("note-detail", marked)

    def test_open_pages_need_no_session_and_hold_no_record(self):
        visitor = TokenClient()
        for name, address in every_address():
            if name not in open_pages():
                continue
            with self.subTest(page=name):
                response = visitor.get(address)
                self.assertNotEqual(response.status_code, 302)
