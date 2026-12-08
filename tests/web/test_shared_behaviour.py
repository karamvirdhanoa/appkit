"""The shared screens keep the journal's page-safety headers, home-page handling,
cookie and session-key names, owner-only answers and lock answers (NFR1.4, NFR1.5,
NFR1.7, NFR4.2, NFR4.4, NFR4.11, BR3.3, BR3.4, BR3.7, functional-spec W4b).

Built on the journal's `tests/sp1_untangle_screens/` files at `6ef01aa`, written again
for the kit's test project where they named journal pages:

- `test_header_sweep.py`: every named route of the kit's test project, with a made-up
  note in place of the journal's entry and mood;
- `test_home_page_references.py`: lifted, with the shared folders under `appkit/` and
  the made-up other home page `passcode-settings` in place of the journal's `moods`;
- `test_names_unchanged.py`: the shared cookie and session-key names only (the
  journal's export cookie and its own flash keys stay in the journal); its query
  counts measure the journal's own pages and stay in the journal; its no-pending-
  change check is `tests/access/test_schema_reference.py`;
- `test_owner_and_lock.py`: the owner-only and locked answers lifted, with the kit's
  page-script header from the identity; its "every moved journal route" check is
  written again over the example app's routes. The lock-exempt list itself is pinned
  in `tests/access/test_passcode_gate.py`.

Made-up people and notes only.
"""

import json
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse

from appkit.access import lockgate, services
from appkit.access import middleware as access_middleware
from appkit.access import passcode as passcode_lock
from appkit.access.lockgate import is_exempt
from appkit.core.identity import identity
from appkit.testing.people import named_routes
from appkit.web import passcode_views
from appkit.web import views as web_views
from kitdemo import urls as kitdemo_urls
from kitdemo.models import Note
from tests.access.helpers import (
    OWNER_PASSWORD,
    TokenClient,
    make_owner,
    person_with_password,
    signed_in_client,
)
from tests.web.test_shared_pages_html import signed_in_owner

KIT_ROOT = Path(__file__).resolve().parents[2]

# The journal's values, written out rather than read from the code they check.
TODAYS_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; manifest-src 'self'; form-action 'self'; base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}
COOKIE_NAMES = {"session": "sessionid", "csrf": "csrftoken", "wipe": "signed_out_wipe"}
SESSION_KEYS = {
    "previous person": "previous_person_signed_out",
    "password saved": "password_saved",
    "passcode flash": "passcode_flash",
    "session end": "session_ends_at",
}
OWNER_ONLY = ("/invite", "/invite/new-link")
SCRIPT = {identity().script_header: "1"}
MADE_UP_PASSCODE = "135791"
START_IN_PYTHON = re.compile(r"""["']start["']""")
START_IN_TEMPLATE = re.compile(r"""\{%\s*url\s+["']start["']""")
OTHER_HOME = "passcode-settings"


def made_up_address(route):
    """The route's address with any parameter set to a made-up number."""
    return "/" + re.sub(r"<[^>]+>", "1", route)


def locked_device(person):
    """A signed-in device for a person with a passcode whose session was never unlocked."""
    passcode_lock.set_passcode(person, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
    return signed_in_client(person)


class HeaderSweepTests(TestCase):
    def test_every_route_carries_the_journals_five_headers(self):
        owner, device = signed_in_owner()
        note = Note.objects.create(owner=owner, text="Made-up sweep note")
        values = {"note_id": str(note.pk), "link": "made-up-link"}
        routes = named_routes()
        self.assertGreater(len(routes), 20)
        # Sign-out last, so the sweep stays signed in throughout.
        for name, route, _ in sorted(routes, key=lambda item: item[0] == "sign-out"):
            address = "/" + re.sub(r"<\w+:(\w+)>", lambda found: values[found[1]], route)
            with self.subTest(route=name):
                response = device.get(address)
                for header, value in TODAYS_HEADERS.items():
                    self.assertEqual(response[header], value, header)


class NoDirectNameTests(TestCase):
    def test_no_shared_module_or_template_names_a_home_page(self):
        named = []
        # appkit/ops/ holds the laptop-side scripts (backup, restore), which never load
        # Django or name a page; their "start" is `docker compose start` (U3b).
        ops = KIT_ROOT / "appkit" / "ops"
        for path in sorted((KIT_ROOT / "appkit").rglob("*.py")):
            if path.is_relative_to(ops):
                continue
            if START_IN_PYTHON.search(path.read_text(encoding="utf-8")):
                named.append(path.relative_to(KIT_ROOT).as_posix())
        for path in sorted((KIT_ROOT / "appkit").rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            if START_IN_TEMPLATE.search(text) or "{% url 'note-list'" in text:
                named.append(path.relative_to(KIT_ROOT).as_posix())
        self.assertEqual(named, [])


@override_settings(APPKIT_HOME_PAGE=OTHER_HOME)
class EveryReferenceReadsTheSettingTests(TestCase):
    def test_redirects_links_and_the_manifest_follow_the_setting(self):
        home = reverse(OTHER_HOME)
        owner, device = signed_in_owner()
        # Sign-in when already signed in, and a fresh sign-in.
        self.assertRedirects(device.get("/sign-in"), home, fetch_redirect_response=False)
        fresh = TokenClient().post("/sign-in", {"password": OWNER_PASSWORD})
        self.assertRedirects(fresh, home, fetch_redirect_response=False)
        # The manifest's start address.
        manifest = json.loads(device.get(reverse("manifest")).content)
        self.assertEqual(manifest["start_url"], home)
        # The back links on the invite and passcode-settings pages.
        for page, test_id in (
            ("invite", "invite-start-link"),
            ("passcode-settings", "passcode-settings-start-link"),
        ):
            with self.subTest(page=page):
                html = device.get(reverse(page)).content.decode()
                self.assertIn(f'href="{home}" data-testid="{test_id}"', html)
        # The passcode views: no passcode means straight to the home page.
        self.assertRedirects(device.get(reverse("passcode")), home, fetch_redirect_response=False)
        self.assertRedirects(
            device.get(reverse("passcode-forgot")), home, fetch_redirect_response=False
        )
        # A new passcode after the password re-check goes to the home page.
        lockgate.record_recheck(device.session.session_key, owner)
        made_up = {"new_passcode": "135791", "repeated": "135791"}
        self.assertRedirects(
            device.post(reverse("passcode-new"), made_up), home, fetch_redirect_response=False
        )


class NamesTests(TestCase):
    def test_cookie_names_are_the_journals(self):
        found = {
            "session": settings.SESSION_COOKIE_NAME,
            "csrf": settings.CSRF_COOKIE_NAME,
            "wipe": web_views.WIPE_COOKIE,
        }
        self.assertEqual(found, COOKIE_NAMES)

    def test_session_keys_are_the_journals(self):
        found = {
            "previous person": access_middleware.PREVIOUS_PERSON_KEY,
            "password saved": web_views.PASSWORD_SAVED_KEY,
            "passcode flash": passcode_views.FLASH_KEY,
            "session end": services.SESSION_END_KEY,
        }
        self.assertEqual(found, SESSION_KEYS)


class OwnerOnlyTests(TestCase):
    def setUp(self):
        make_owner()
        self.sam = person_with_password()

    def test_a_signed_out_person_gets_not_found(self):
        device = TokenClient(email=self.sam.email)
        for address in OWNER_ONLY:
            for method in ("get", "post"):
                with self.subTest(address=address, method=method):
                    self.assertEqual(getattr(device, method)(address).status_code, 404)

    def test_a_signed_in_non_owner_gets_not_found(self):
        device = signed_in_client(self.sam)
        for address in OWNER_ONLY:
            for method in ("get", "post"):
                with self.subTest(address=address, method=method):
                    self.assertEqual(getattr(device, method)(address).status_code, 404)

    def test_a_locked_non_owner_gets_the_journals_answer(self):
        # The passcode lock answers first, before the page's own owner test:
        # a page view goes to the passcode screen, a script request gets 423.
        device = locked_device(self.sam)
        for address in OWNER_ONLY:
            with self.subTest(address=address):
                page = device.get(address)
                self.assertRedirects(
                    page,
                    f"/passcode?next={address.replace('/', '%2F')}",
                    fetch_redirect_response=False,
                )
                self.assertEqual(device.get(address, headers=SCRIPT).status_code, 423)
                self.assertRedirects(
                    device.post(address), "/passcode", fetch_redirect_response=False
                )


class LockTests(TestCase):
    def test_every_app_route_is_locked(self):
        """Written again over the example app's routes."""
        make_owner()
        device = locked_device(person_with_password())
        checked = 0
        for pattern in kitdemo_urls.urlpatterns:
            if is_exempt(pattern.callback):
                continue
            address = made_up_address(str(pattern.pattern))
            with self.subTest(route=pattern.name):
                page = device.get(address)
                self.assertEqual(page.status_code, 302)
                self.assertTrue(page["Location"].startswith("/passcode?next="))
                scripted = device.get(address, headers=SCRIPT)
                self.assertEqual(scripted.status_code, 423)
                self.assertEqual(scripted.json(), {"result": "locked"})
                checked += 1
        self.assertEqual(checked, 2)

    def test_the_development_email_check_does_not_exist_on_the_laptop(self):
        device = signed_in_client(make_owner())
        self.assertEqual(device.get("/dev/email-check").status_code, 404)
        with self.assertRaises(NoReverseMatch):
            reverse("dev-email-check")
