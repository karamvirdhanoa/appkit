"""The home page's menu, logs and sessions with two people (US4.1; BR1.1; NFR1.1, NFR3.1).

The shared menu names the signed-in person and their own passcode state only; a log
capture across a two-person run holds no email, account id or note text; ending one
person's sessions ends only theirs. Made-up people and data only.

Lifted from the journal's `tests/mt5_private_everywhere/test_start_and_logs.py` at
`6ef01aa`. Written again for the kit: the home page is the made-up `kitdemo` notes
list with the shared menu (the journal's Start screen is its own page), and the
two-person run uses the shared pages and notes. Kept in the journal: the returning
tab's account check (`/entries/account-check`, a My entries address) and the journal
pages in its log run (search, Thought Record, My moods).
"""

from appkit.access import lockgate
from appkit.access.models import Passcode
from appkit.access.services import end_sessions
from appkit.testing.people import sign_in
from tests.access.helpers import captured_log_lines
from tests.web.two_people import SHARED_WORD, TwoPeopleTestCase


class StartTests(TwoPeopleTestCase):
    def test_the_home_page_names_only_the_signed_in_person(self):
        for person, other in self.pairs():
            with self.subTest(person=person.name):
                page = self.device_of(person).get("/")
                self.assertContains(page, person.email)
                self.assertNotContains(page, other.email)

    def test_the_menu_shows_your_own_passcode_state(self):
        Passcode.objects.filter(account_id=self.sam.pk).delete()
        lockgate.forget_account(self.sam.pk)
        self.assertContains(self.device_of(self.owner).get("/"), "Passcode lock</a>")
        self.assertContains(self.device_of(self.sam).get("/"), "Passcode lock: off")


class SessionTests(TwoPeopleTestCase):
    def test_ending_one_persons_sessions_leaves_the_other_signed_in(self):
        for person, other in self.pairs():
            with self.subTest(person=person.name):
                end_sessions(person.account)
                gone = self.device_of(person).get("/")
                self.assertEqual(gone.status_code, 302)
                self.assertIn("/sign-in", gone["Location"])
                self.assertEqual(self.device_of(other).get("/").status_code, 200)
                # Sign back in for the next round, through the same chain.
                sign_in(person, self.device_of(person))


class LogTests(TwoPeopleTestCase):
    def test_a_two_person_run_logs_no_email_account_id_or_text(self):
        with captured_log_lines() as log:
            for person, other in self.pairs():
                device = sign_in(person)
                device.get("/")
                device.post("/", {"text": f"Made-up {person.word} log note"})
                device.get(f"/notes/{other.notes['own'].pk}")
                device.post(f"/notes/{other.notes['own'].pk}", {"label": "made-up-tag"})
                device.post(f"/notes/{person.notes['own'].pk}", {"label": "made-up-own-tag"})
                device.get("/invite")
                device.post(
                    "/passcode/change",
                    {"current": "999999", "new_passcode": "112358", "repeated": "112358"},
                )
                device.post("/sign-out")
        text = log.getvalue()
        self.assertIn("event=", text)
        for person in (self.owner, self.sam):
            private = (person.email, str(person.pk), person.word, SHARED_WORD)
            for value in private:
                with self.subTest(person=person.name, value=value):
                    self.assertNotIn(value, text)
