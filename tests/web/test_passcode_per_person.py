"""W7 The passcode lock, per person (US4.1 AC4.1.3; BR1.6; NFR1.1).

Setting, changing or turning off a passcode, the lock state and the wrong-guess count
each affect only the signed-in person: the other person's passcode, lock state and
count stay as they were, and one person's passcode never opens the other's lock.
Made-up people, data and passcodes only.

Lifted from the journal's `tests/mt5_private_everywhere/test_passcode.py` at
`6ef01aa`. Written again for the kit: the two people hold made-up `kitdemo` notes
(`tests/web/two_people.py`) in place of journals, and the locked page checked is a
person's own note in place of My entries.
"""

from urllib.parse import quote

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.models import Passcode
from tests.web.two_people import TwoPeopleTestCase

NEW_PASSCODE = "112358"
WRONG_PASSCODE = "000000"


class PasscodeTests(TwoPeopleTestCase):
    def lock(self, person):
        """Lock this person's session, as two minutes away would: its unlocked row goes."""
        lockgate.forget_session(self.device_of(person).session.session_key)

    def own_page(self, person):
        return f"/notes/{person.notes['own'].pk}"

    def assert_open(self, person):
        self.assertEqual(self.device_of(person).get(self.own_page(person)).status_code, 200)

    def assert_locked(self, person):
        address = self.own_page(person)
        page = self.device_of(person).get(address)
        expected = f"/passcode?next={quote(address, safe='')}"
        self.assertRedirects(page, expected, fetch_redirect_response=False)

    def test_each_persons_settings_show_their_own_passcode_state(self):
        Passcode.objects.filter(account_id=self.sam.pk).delete()
        lockgate.forget_account(self.sam.pk)
        owner_page = self.device_of(self.owner).get("/passcode/settings")
        sam_page = self.device_of(self.sam).get("/passcode/settings")
        self.assertTrue(owner_page.context["has_passcode"])
        self.assertFalse(sam_page.context["has_passcode"])

    def test_changing_and_turning_off_yours_leaves_the_others_alone(self):
        for person, other in self.pairs():
            with self.subTest(person=person.name):
                self.keep(other)
                device = self.device_of(person)
                changed = device.post(
                    "/passcode/change",
                    {
                        "current": person.passcode,
                        "new_passcode": NEW_PASSCODE,
                        "repeated": NEW_PASSCODE,
                    },
                )
                self.assertRedirects(changed, "/passcode/settings", fetch_redirect_response=False)
                turned_off = device.post("/passcode/turn-off", {"current": NEW_PASSCODE})
                self.assertRedirects(
                    turned_off, "/passcode/settings", fetch_redirect_response=False
                )
                self.assertFalse(passcode_lock.has_passcode(person.pk))
                self.assert_unchanged(other)
                self.assertTrue(passcode_lock.has_passcode(other.pk))
                # The other person's lock still works on their own device.
                self.lock(other)
                self.assert_locked(other)
                self.device_of(other).post("/passcode", {"passcode": other.passcode, "next": "/"})
                self.assert_open(other)
                # Set it back up for the next round.
                device.post(
                    "/passcode/set", {"new_passcode": person.passcode, "repeated": person.passcode}
                )

    def test_one_persons_lock_is_their_session_alone(self):
        for person, other in self.pairs():
            with self.subTest(person=person.name):
                self.lock(person)
                self.assert_locked(person)
                self.assert_open(other)
                self.device_of(person).post("/passcode", {"passcode": person.passcode, "next": "/"})
                self.assert_open(person)

    def test_the_other_persons_passcode_never_opens_your_lock(self):
        for person, other in self.pairs():
            with self.subTest(person=person.name):
                self.lock(person)
                page = self.device_of(person).post("/passcode", {"passcode": other.passcode})
                self.assertEqual(page.status_code, 200)
                self.assert_locked(person)
                # It was a wrong guess for this person, and nothing for the other.
                self.assertEqual(Passcode.objects.get(account_id=person.pk).wrong_in_a_row, 1)
                self.assertEqual(Passcode.objects.get(account_id=other.pk).wrong_in_a_row, 0)
                self.device_of(person).post("/passcode", {"passcode": person.passcode, "next": "/"})

    def test_wrong_guesses_count_and_lock_out_only_the_guesser(self):
        self.lock(self.sam)
        sam = self.device_of(self.sam)
        for _ in range(passcode_lock.GUESS_LIMIT):
            sam.post("/passcode", {"passcode": WRONG_PASSCODE})
        self.assertTrue(passcode_lock.is_locked_out(self.sam.pk))
        self.assertFalse(passcode_lock.is_locked_out(self.owner.pk))
        self.assert_unchanged(self.owner)
        # The owner's own passcode still opens the owner's lock.
        self.lock(self.owner)
        self.device_of(self.owner).post("/passcode", {"passcode": self.owner.passcode, "next": "/"})
        self.assert_open(self.owner)
        # And Sam, locked out, can't get in with the owner's passcode either.
        sam.post("/passcode", {"passcode": self.owner.passcode})
        self.assertTrue(passcode_lock.is_locked_out(self.sam.pk))
        self.assert_locked(self.sam)

    def test_a_wrong_current_passcode_for_a_change_counts_only_for_you(self):
        for person, other in self.pairs():
            with self.subTest(person=person.name):
                self.keep(other)
                device = self.device_of(person)
                # The other person's passcode is just a wrong one here.
                device.post(
                    "/passcode/change",
                    {
                        "current": other.passcode,
                        "new_passcode": NEW_PASSCODE,
                        "repeated": NEW_PASSCODE,
                    },
                )
                self.assertFalse(passcode_lock.verify(person.pk, NEW_PASSCODE).is_right)
                self.assert_unchanged(other)
                passcode_lock.clear_lockout(person.pk)
