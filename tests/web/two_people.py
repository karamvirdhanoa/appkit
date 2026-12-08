"""Two made-up people for the kit's per-person tests: the owner and Sam, each with
made-up `kitdemo` notes and tags and a passcode, signed in on their own devices.

Written for the kit from the journal's `tests/mt5_private_everywhere/helpers.py` at
`6ef01aa`: the same shape (the shared two-person base filled with an app's hooks),
with made-up notes in place of a full made-up journal. Nothing here is real.
"""

from dataclasses import dataclass, field

from django.test import TestCase

from appkit.access import passcode as passcode_lock
from appkit.access.models import Account, Passcode
from appkit.testing.people import TwoPeopleBase
from kitdemo.models import Note, NoteTag
from tests.access.helpers import OWNER_PASSWORD, make_owner, person_with_password

SAM_PASSWORD = "made-up-sam-password-5"
OWNER_PASSCODE = "246810"
SAM_PASSCODE = "135791"
SHARED_WORD = "Harbourlight"


@dataclass
class Person:
    """One made-up person and what they hold. `words` are the made-up words only this
    person used: if any of them shows to the other person, it's a leak."""

    name: str
    account: Account
    email: str
    password: str
    passcode: str
    word: str
    notes: dict = field(default_factory=dict)

    @property
    def pk(self):
        return self.account.pk

    @property
    def words(self):
        return (self.word, self.email)


def _fill(person):
    shared = Note.objects.create(owner=person.account, text=f"Made-up {SHARED_WORD} note")
    own = Note.objects.create(owner=person.account, text=f"Made-up {person.word} note")
    NoteTag.for_note(own, f"made-up-{person.word.lower()}").save()
    person.notes = {"shared": shared, "own": own}
    passcode_lock.set_passcode(person.account, person.passcode, person.passcode)
    return person


def make_two_people():
    """The owner and Sam, each with made-up notes and a passcode."""
    owner_account = make_owner()
    sam_account = person_with_password("made-up-sam", SAM_PASSWORD)
    owner = Person(
        "owner", owner_account, owner_account.email, OWNER_PASSWORD, OWNER_PASSCODE, "Zorblewick"
    )
    sam = Person("sam", sam_account, sam_account.email, SAM_PASSWORD, SAM_PASSCODE, "Quillamore")
    return _fill(owner), _fill(sam)


def rows_of(person):
    """Every stored row that is this person's, as plain values."""
    account_id = person.pk
    return {
        "account": list(
            Account.objects.filter(pk=account_id).values(
                "email", "password", "is_owner", "password_changed_at"
            )
        ),
        "notes": list(Note.objects.filter(owner_id=account_id).order_by("pk").values()),
        "tags": list(NoteTag.objects.filter(owner_id=account_id).order_by("pk").values()),
        "passcode": list(Passcode.objects.filter(account_id=account_id).values()),
    }


class TwoPeopleTestCase(TwoPeopleBase, TestCase):
    """Both people signed in on their own devices (`owner_device`, `sam_device`), and
    each person's rows kept from before the test, for `assert_unchanged`."""

    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.sam = make_two_people()

    @property
    def people(self):
        return (self.owner, self.sam)

    def make_people(self):
        return make_two_people()

    def rows_of(self, person):
        return rows_of(person)

    def setUp(self):
        self.sign_in_both()
