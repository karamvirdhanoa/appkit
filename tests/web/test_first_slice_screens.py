"""The sign-in, no-account, invite, link and set-password screens and the development
email check (US1.1, US2.1, US3.1, US3.2, US7.2; NFR2.5, NFR2.6, NFR2.9, NFR3.1-NFR3.3,
NFR4).

Made-up people, links and passwords only.

Lifted from the journal's `tests/mt1_first_slice/test_screens.py` at `6ef01aa`, with
import-only changes, except:

- the journal's "No journal yet" page (S2) stays in the journal (contract C2); its
  check is written again against the kit's general page, `web/no_account.html`;
- the development address list is the kit's test project's (`tests/web/dev_urls.py`).

The invite form's "already has a journal" message is the shared screen's wording as
the journal has it at `6ef01aa`; it is checked as it is.
"""

import re
from unittest.mock import patch

from django.db import DatabaseError
from django.test import TestCase, override_settings

from appkit.access.invites import PEOPLE_LIMIT, create_invite
from appkit.access.models import Account, Invite
from tests.access.helpers import (
    MADE_UP_EMAIL,
    OWNER_PASSWORD,
    SAM_EMAIL,
    SAM_PASSWORD,
    TokenClient,
    captured_log_lines,
    make_account,
    make_owner,
    person_with_password,
    signed_in_client,
)

LINK_IN_PAGE = re.compile(r"https?://[^\s<\"]+/join/([A-Za-z0-9_-]{43})")
OUTSIDE_LINK = re.compile(r'(?:href|src|action)="(?:https?:)?//')


def owner_device(owner):
    return signed_in_client(owner)


def create_on_page(device, email):
    return device.post("/invite", {"email": email})


def link_from(response):
    return LINK_IN_PAGE.search(response.content.decode()).group(1)


class SignInPageTests(TestCase):
    def test_the_page_says_who_is_signing_in(self):
        make_owner()
        response = TokenClient(email="Made-Up-Person@Example.INVALID").get("/sign-in")
        self.assertContains(response, "Signing in as")
        self.assertContains(response, MADE_UP_EMAIL)
        self.assertNotContains(response, 'name="email"')

    def test_forgot_it_differs_for_the_owner_and_everyone_else(self):
        make_owner()
        sam = person_with_password()
        owner_page = TokenClient().get("/sign-in")
        sam_page = TokenClient(email=sam.email).get("/sign-in")
        self.assertContains(owner_page, "Reset it with the password command on the laptop.")
        self.assertContains(sam_page, "Forgot it? Ask the owner for a new link.")


class NoAccountPageTests(TestCase):
    """Written again: the kit's general page in place of the journal's S2."""

    def test_the_page_names_the_email_with_no_form_or_link(self):
        response = TokenClient(email="made-up-nobody@example.invalid").get("/")
        text = response.content.decode()
        self.assertTemplateUsed(response, "web/no_account.html")
        self.assertContains(response, "<h1>No account yet</h1>", html=True)
        self.assertIn("made-up-nobody@example.invalid", text)
        self.assertIn("Ask the owner for an invite link.", text)
        self.assertNotIn("<form", text)
        self.assertNotIn("<a ", text.split("<main", 1)[1])


class InvitePageTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.device = owner_device(self.owner)

    def test_the_owner_sees_the_email_box(self):
        response = self.device.get("/invite")
        self.assertContains(response, "Invite people")
        self.assertContains(response, 'data-testid="invite-email-input"')
        self.assertContains(response, "also add this email in Cloudflare Access")

    def test_anyone_else_gets_the_ordinary_page_not_found(self):
        sam = person_with_password()
        unknown = signed_in_client(sam).get("/made-up-unknown-address")
        for who, device in (
            ("second person", signed_in_client(sam)),
            ("owner signed out", TokenClient()),
            ("second person signed out", TokenClient(email=sam.email)),
        ):
            for method in ("get", "post"):
                with self.subTest(who=who, method=method):
                    response = getattr(device, method)("/invite", {"email": SAM_EMAIL})
                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(response.content, unknown.content)
        self.assertEqual(Invite.objects.count(), 0)

    def test_a_new_link_is_shown_once_on_its_own_page(self):
        response = create_on_page(self.device, "Made-Up-Sam@Example.invalid")
        self.assertTemplateUsed(response, "web/invite_link.html")
        self.assertContains(response, f"Link for {SAM_EMAIL}")
        self.assertContains(response, "Works once, for 48 hours.")
        self.assertContains(response, "It won't be shown again.")
        self.assertEqual(len(link_from(response)), 43)
        self.assertNotIn(link_from(response), self.device.get("/invite").content.decode())

    def test_errors_keep_what_was_typed_and_say_why(self):
        make_account("made-up-jo")
        create_on_page(self.device, SAM_EMAIL)
        cases = {
            "made-up-sam@": "Enter an email like name@example.com",
            "Made-Up-Jo@Example.invalid": "made-up-jo@example.invalid already has a journal.",
            SAM_EMAIL: f"{SAM_EMAIL} already has a link waiting.",
        }
        for typed, message in cases.items():
            with self.subTest(typed=typed):
                response = create_on_page(self.device, typed)
                self.assertTemplateUsed(response, "web/invite.html")
                self.assertContains(response, message)
                self.assertContains(response, f'value="{typed}"')
                self.assertContains(response, 'aria-invalid="true"')

    def test_the_limit_message(self):
        for number in range(PEOPLE_LIMIT - 1):
            make_account(f"made-up-person-{number}")
        response = create_on_page(self.device, SAM_EMAIL)
        self.assertContains(
            response, "You&#x27;ve reached 10 people. An expired link frees a place."
        )

    def test_a_storage_failure_shows_couldnt_save(self):
        failure = DatabaseError("made-up")
        with patch("appkit.access.invites.Invite.objects.create", side_effect=failure):
            response = create_on_page(self.device, SAM_EMAIL)
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "Couldn't save. Try again.", status_code=503)


class LinkPageProtectionTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.device = owner_device(self.owner)
        self.response = create_on_page(self.device, SAM_EMAIL)
        self.link = link_from(self.response)

    def test_both_link_pages_are_never_stored_and_send_no_referrer(self):
        set_page = TokenClient(email=SAM_EMAIL).get(f"/join/{self.link}")
        for name, response in (("link shown once", self.response), ("set password", set_page)):
            with self.subTest(page=name):
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Cache-Control"], "no-store")
                self.assertEqual(response["Referrer-Policy"], "same-origin")
                self.assertIsNone(OUTSIDE_LINK.search(response.content.decode()))

    def test_the_timing_log_names_the_route_never_the_link(self):
        with captured_log_lines() as log:
            TokenClient(email=SAM_EMAIL).get(f"/join/{self.link}")
        self.assertIn("request_done page=set-password", log.getvalue())
        self.assertNotIn(self.link, log.getvalue())


class FormProtectionTests(TestCase):
    def test_every_new_form_refuses_a_post_without_the_protection_token(self):
        owner = make_owner()
        link = create_invite(owner, SAM_EMAIL).link
        strict_owner = TokenClient(enforce_csrf_checks=True)
        strict_owner.force_login(owner)
        posts = {
            "sign-in": (TokenClient(enforce_csrf_checks=True), "/sign-in", {"password": "x"}),
            "invite": (strict_owner, "/invite", {"email": "made-up-jo@example.invalid"}),
            "set-password": (
                TokenClient(email=SAM_EMAIL, enforce_csrf_checks=True),
                f"/join/{link}",
                {"new_password": SAM_PASSWORD, "repeated": SAM_PASSWORD},
            ),
        }
        for name, (device, address, data) in posts.items():
            with self.subTest(form=name):
                self.assertEqual(device.post(address, data).status_code, 403)
        self.assertEqual(Invite.objects.count(), 1)
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())


class SetPasswordPageTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.link = create_invite(self.owner, SAM_EMAIL).link
        self.sam_device = TokenClient(email=SAM_EMAIL)
        self.address = f"/join/{self.link}"

    def save(self, password, repeated=None):
        data = {"new_password": password, "repeated": password if repeated is None else repeated}
        return self.sam_device.post(self.address, data)

    def test_s4_names_the_email_and_the_length_rule(self):
        response = self.sam_device.get(self.address)
        self.assertContains(response, "Set a password for")
        self.assertContains(response, SAM_EMAIL)
        self.assertContains(response, "At least 12 characters.")

    def test_another_email_gets_the_link_cant_be_used_page(self):
        response = TokenClient(email="made-up-jo@example.invalid").get(self.address)
        self.assertTemplateUsed(response, "web/link_unusable.html")
        self.assertContains(response, "This link can't be used.")
        self.assertNotContains(response, SAM_EMAIL)

    def test_unknown_and_stored_hash_links_get_the_same_page(self):
        stored = Invite.objects.get().link_hash[:43]
        for link in ("made-up-not-a-link", stored, "x" * 43):
            with self.subTest(link=link):
                response = self.sam_device.get(f"/join/{link}")
                self.assertTemplateUsed(response, "web/link_unusable.html")

    def test_errors_clear_both_boxes_and_say_why(self):
        cases = {
            ("made-up-sam-pw-1", "made-up-sam-pw-2"): "Those two passwords don&#x27;t match.",
            ("short-pw", "short-pw"): "That password is too short.",
            ("password1234", "password1234"): "That password is too common.",
        }
        for (password, repeated), message in cases.items():
            with self.subTest(password=password):
                response = self.save(password, repeated)
                self.assertContains(response, message)
                self.assertContains(response, 'role="alert"')
                self.assertNotContains(response, password)
                self.assertIsNone(
                    re.search(r'type="password"[^>]*value=', response.content.decode())
                )
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())

    def test_saving_goes_to_sign_in_with_the_saved_note_once(self):
        response = self.save(SAM_PASSWORD)
        self.assertRedirects(response, "/sign-in", fetch_redirect_response=False)
        first = self.sam_device.get("/sign-in")
        self.assertContains(first, "Password saved. Sign in with it now.")
        self.assertContains(first, SAM_EMAIL)
        again = self.sam_device.get("/sign-in")
        self.assertNotContains(again, "Password saved.")
        self.assertTemplateUsed(self.save(SAM_PASSWORD), "web/link_unusable.html")

    def test_a_storage_failure_shows_couldnt_save(self):
        with patch("appkit.access.invites.end_sessions", side_effect=DatabaseError("made-up")):
            response = self.save(SAM_PASSWORD)
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "Couldn't save. Try again.", status_code=503)
        self.assertFalse(Account.objects.filter(email=SAM_EMAIL).exists())


class PrivacyInLogsTests(TestCase):
    def test_no_email_link_or_password_reaches_the_log(self):
        with captured_log_lines() as log:
            owner = make_owner()
            device = owner_device(owner)
            link = link_from(create_on_page(device, SAM_EMAIL))
            create_on_page(device, SAM_EMAIL)
            sam = TokenClient(email=SAM_EMAIL)
            sam.get(f"/join/{link}")
            sam.post(f"/join/{link}", {"new_password": SAM_PASSWORD, "repeated": SAM_PASSWORD})
            sam.post("/sign-in", {"password": SAM_PASSWORD})
            TokenClient().post("/sign-in", {"password": OWNER_PASSWORD})
            TokenClient(email="made-up-nobody@example.invalid").get("/")
        text = log.getvalue()
        for event in ("invite_created", "invite_refused reason=link_waiting"):
            self.assertIn(event, text)
        self.assertIn("password_set_from_link", text)
        for private in (SAM_EMAIL, MADE_UP_EMAIL, "made-up-nobody", link, SAM_PASSWORD):
            self.assertNotIn(private, text)


@override_settings(ROOT_URLCONF="tests.web.dev_urls")
class DevEmailCheckTests(TestCase):
    def test_development_mode_says_email_found_and_logs_yes_only(self):
        with override_settings(IS_DEVELOPMENT=True), captured_log_lines() as log:
            response = TokenClient().get("/dev/email-check")
        self.assertContains(response, "Email found")
        self.assertNotContains(response, MADE_UP_EMAIL)
        self.assertIn("dev_email_check found=yes", log.getvalue())
        self.assertNotIn(MADE_UP_EMAIL, log.getvalue())
        self.assertNotIn("sessionid", response.cookies)

    def test_the_check_refuses_outside_development_mode(self):
        self.assertEqual(TokenClient().get("/dev/email-check").status_code, 404)


class DevEmailCheckRoutingTests(TestCase):
    def test_the_laptop_never_routes_the_check(self):
        make_owner()
        self.assertEqual(TokenClient().get("/dev/email-check").status_code, 404)
