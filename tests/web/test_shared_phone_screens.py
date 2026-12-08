"""What the person sees on a shared phone (US3.4; S1b, S6; BR2.1, BR3.1-BR3.3;
NFR2.3, NFR2.4, NFR2.5, NFR2.9).

The one-time "previous person" note with the wipe signal, exactly once and only
after a switch, and "Signed in as <email>" in the Start menu. Two made-up people
(sam and alex) only.

Lifted from the journal's `tests/mt4_shared_phone/test_screens.py` at `6ef01aa`, with
its helpers (`tests/mt4_shared_phone/helpers.py`) copied in, and with these changes:

- the journal's signed-in pages (`/entries` and the start page `/`) are the kit's
  example app's note list (`/`), which carries the shared Start menu;
- a scripted save posts to the note list, with the kit's page-script header from the
  identity file in place of the journal's `X-Mood-Script`;
- the journal's "no journal" page is the kit's general no-account page.
"""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from appkit.access.middleware import PREVIOUS_PERSON_KEY
from appkit.access.services import SESSION_LENGTH, end_sessions
from appkit.core.identity import identity
from tests.access.helpers import (
    ALEX_PASSWORD,
    SAM_PASSWORD,
    TokenClient,
    clock_at,
    person_with_password,
    signed_in_client,
)

HOME = "/"
NOBODY = "made-up-nobody@example.invalid"
SCRIPTED = {identity().script_header: "1"}
# The one fixed sentence the sign-in page shows once after a switch (S1b, BR3.1).
NOTE = "The previous person on this browser was signed out."
WIPE_ALL = 'data-wipe="all"'
NOTE_TEST_ID = 'data-testid="sign-in-previous-person"'


def sam_and_alex():
    """Two made-up people, each with their own password."""
    sam = person_with_password("made-up-sam", SAM_PASSWORD)
    alex = person_with_password("made-up-alex", ALEX_PASSWORD)
    return sam, alex


def switched_device(account, to_email):
    """`account`'s signed-in device, on which Cloudflare's email becomes `to_email`."""
    device = signed_in_client(account)
    device.use_email(to_email)
    return device


class NoteTests(TestCase):
    def setUp(self):
        self.sam, self.alex = sam_and_alex()

    def assert_plain_sign_in(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, NOTE)
        self.assertNotContains(response, WIPE_ALL)

    def test_the_note_shows_once_with_the_wipe_signal_then_never_on_a_reload(self):
        device = switched_device(self.sam, self.alex.email)
        page = device.get("/sign-in")
        self.assertContains(page, NOTE, count=1)
        self.assertContains(page, NOTE_TEST_ID)
        self.assertContains(page, 'role="status"')
        self.assertContains(page, WIPE_ALL)
        self.assertNotIn(PREVIOUS_PERSON_KEY, device.session)
        self.assert_plain_sign_in(device.get("/sign-in"))

    def test_a_switch_on_the_sign_in_page_itself_shows_the_note(self):
        device = switched_device(self.sam, self.alex.email)
        page = device.get("/sign-in")
        self.assertContains(page, NOTE, count=1)

    def test_the_note_shows_after_the_redirect_from_another_page(self):
        device = switched_device(self.sam, self.alex.email)
        page = device.get(HOME, follow=True)
        self.assertContains(page, NOTE, count=1)
        self.assertContains(page, WIPE_ALL)

    def test_a_wrong_password_never_brings_it_back(self):
        device = switched_device(self.sam, self.alex.email)
        device.get("/sign-in")
        wrong = device.post("/sign-in", {"password": "made-up-wrong-password"})
        self.assertContains(wrong, "That password didn't match")
        self.assertNotContains(wrong, NOTE)
        self.assertNotContains(wrong, WIPE_ALL)

    def test_a_post_never_takes_the_mark_and_a_sign_in_drops_it(self):
        device = switched_device(self.sam, self.alex.email)
        device.post(HOME, {}, headers=SCRIPTED)
        wrong = device.post("/sign-in", {"password": "made-up-wrong-password"})
        self.assertNotContains(wrong, NOTE)
        self.assertIs(device.session.get(PREVIOUS_PERSON_KEY), True)
        response = device.post("/sign-in", {"password": ALEX_PASSWORD})
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertNotIn(PREVIOUS_PERSON_KEY, device.session)

    def test_a_scripted_request_after_a_switch_leaves_the_mark_for_the_next_full_page(self):
        device = switched_device(self.sam, self.alex.email)
        saved = device.post(HOME, {}, headers=SCRIPTED)
        self.assertEqual(saved.json(), {"result": "signed-out"})
        scripted_page = device.get("/sign-in", headers=SCRIPTED)
        self.assertNotContains(scripted_page, NOTE)
        self.assertIs(device.session.get(PREVIOUS_PERSON_KEY), True)
        page = device.get("/sign-in")
        self.assertContains(page, NOTE, count=1)
        self.assertContains(page, WIPE_ALL)

    def test_an_ordinary_sign_out_wipes_but_shows_no_note(self):
        device = signed_in_client(self.sam)
        device.post("/sign-out")
        page = device.get("/sign-in")
        self.assertContains(page, WIPE_ALL)
        self.assertNotContains(page, NOTE)

    def test_a_time_out_shows_neither(self):
        device = signed_in_client(self.sam)
        with clock_at(timezone.now() + SESSION_LENGTH + timedelta(minutes=1)):
            response = device.get(HOME, follow=True)
        self.assert_plain_sign_in(response)

    def test_a_new_password_shows_neither(self):
        device = signed_in_client(self.sam)
        end_sessions(self.sam)
        self.assert_plain_sign_in(device.get(HOME, follow=True))

    def test_a_first_visit_shows_neither(self):
        self.assert_plain_sign_in(TokenClient(email=self.sam.email).get("/sign-in"))

    def test_the_note_names_no_one(self):
        device = switched_device(self.sam, self.alex.email)
        page = device.get("/sign-in").content.decode()
        note_line = next(line for line in page.splitlines() if NOTE_TEST_ID in line)
        for name in (self.sam.email, self.alex.email, "made-up-sam", "made-up-alex"):
            with self.subTest(name=name):
                self.assertNotIn(name, note_line)
        self.assertNotIn(self.sam.email, page)

    def test_the_no_account_page_after_a_switch_wipes_once_with_no_note(self):
        device = switched_device(self.sam, NOBODY)
        page = device.get(HOME)
        self.assertTemplateUsed(page, "web/no_account.html")
        self.assertContains(page, WIPE_ALL)
        self.assertNotContains(page, NOTE)
        again = device.get(HOME)
        self.assertNotContains(again, WIPE_ALL)

    def test_no_stale_note_when_a_no_account_email_later_gets_an_account(self):
        device = switched_device(self.sam, NOBODY)
        device.get(HOME)
        later = nobody_gets_an_account()
        device.use_email(later.email)
        self.assert_plain_sign_in(device.get("/sign-in"))

    def test_pages_after_a_switch_keep_no_store(self):
        for to_email, address in ((self.alex.email, "/sign-in"), (NOBODY, HOME)):
            with self.subTest(to_email=to_email):
                response = switched_device(self.sam, to_email).get(address)
                self.assertEqual(response["Cache-Control"], "no-store")


def nobody_gets_an_account():
    """The made-up no-account email gets an account later, as an invite would."""
    account = person_with_password("made-up-nobody", "made-up-nobody-password-3")
    account.email = NOBODY
    account.save()
    return account


class SignedInAsTests(TestCase):
    def setUp(self):
        self.sam, self.alex = sam_and_alex()

    def test_the_start_menu_names_the_signed_in_person_s_own_email(self):
        for me, other in ((self.sam, self.alex), (self.alex, self.sam)):
            with self.subTest(me=me.internal_name):
                page = signed_in_client(me).get(HOME)
                self.assertContains(page, 'data-testid="start-signed-in-as"')
                self.assertContains(
                    page, f'Signed in as <span class="email-text">{me.email}</span>'
                )
                self.assertNotContains(page, other.email)

    def test_it_sits_right_above_sign_out(self):
        page = signed_in_client(self.sam).get(HOME).content.decode()
        signed_in_as = page.index('data-testid="start-signed-in-as"')
        sign_out = page.index('data-testid="start-sign-out-form"')
        self.assertLess(signed_in_as, sign_out)
        self.assertNotIn("data-testid=", page[page.index("</p>", signed_in_as) : sign_out])

    def test_the_email_is_escaped(self):
        odd = nobody_gets_an_account()
        odd.email = "made-up-<b>odd</b>@example.invalid"
        odd.save()
        page = signed_in_client(odd).get(HOME)
        self.assertNotContains(page, "<b>odd</b>")
        self.assertContains(page, "made-up-&lt;b&gt;odd&lt;/b&gt;@example.invalid")

    def test_sam_s_password_still_signs_sam_in_and_shows_sam(self):
        device = TokenClient(email=self.sam.email)
        device.post("/sign-in", {"password": SAM_PASSWORD})
        self.assertContains(device.get(HOME), self.sam.email)
