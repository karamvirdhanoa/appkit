"""Your password and passcode still work after the update (AC6.1.3, BR1.5).

A made-up database at the version before people and invites (`access.0002`) with a
made-up owner whose password and passcode are set: migrate, run `link_owner`, then the
owner signs in through a made-up Cloudflare note with the same password and unlocks
with the same passcode.

Lifted from the journal's `tests/mt6_owner_update/test_after_update.py` at `6ef01aa`.
Written again for the kit: the owner's made-up data is two `kitdemo` notes in place of
journal entries, and the version before is `access.0002` with the example app's
first version in place of the journal's. The migration helpers are the
journal's, from `tests/mt6_owner_update/helpers.py`; `answers` and `run_command` are
the kit's copies in `tests/access/test_link_owner.py`.
"""

from django.contrib.auth.hashers import make_password
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

from appkit.access.services import ACCOUNT_SESSION_KEY
from appkit.testing.people import TokenClient
from tests.access.helpers import clock_at, minutes_from
from tests.access.test_link_owner import answers, run_command

BEFORE = [("access", "0002_passcode_lock"), ("kitdemo", "0001_initial")]
OWNER_EMAIL = "made-up-owner@example.invalid"
MADE_UP_PASSWORD = "made-up-password-1"
MADE_UP_PASSCODE = "246810"
WRONG_EMAIL = "made-up-typo@example.invalid"


def migrate_to(target):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(target)
    return executor.loader.project_state(target).apps


def latest():
    return MigrationExecutor(connection).loader.graph.leaf_nodes()


class AfterTheUpdateTests(TransactionTestCase):
    def setUp(self):
        old = migrate_to(BEFORE)
        owner = old.get_model("access", "Account").objects.create(
            internal_name="owner",
            password=make_password(MADE_UP_PASSWORD),
            password_changed_at=timezone.now(),
        )
        now = timezone.now()
        old.get_model("access", "Passcode").objects.create(
            account=owner, passcode_hash=make_password(MADE_UP_PASSCODE), set_at=now, changed_at=now
        )
        note_model = old.get_model("kitdemo", "Note")
        for number in range(2):
            note_model.objects.create(owner_id=owner.pk, text=f"Made-up note {number}")
        migrate_to(latest())

    def tearDown(self):
        migrate_to(latest())

    def link(self, email=OWNER_EMAIL):
        with answers(email, email, "yes"):
            _, error = run_command("link_owner")
        self.assertIsNone(error)

    def sign_in(self, email=OWNER_EMAIL, password=MADE_UP_PASSWORD):
        device = TokenClient(email=email)
        return device, device.post("/sign-in", {"password": password})

    def test_same_password_and_same_passcode_after_migrate_and_link(self):
        self.link()
        device, response = self.sign_in()
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertIn(ACCOUNT_SESSION_KEY, device.session)

        # Away for a few minutes, the passcode lock closes; the same passcode opens it.
        with clock_at(minutes_from(timezone.now(), 3)):
            locked = device.get("/")
            self.assertEqual(locked.status_code, 302)
            self.assertTrue(locked["Location"].startswith("/passcode"))
            unlocked = device.post("/passcode", {"passcode": MADE_UP_PASSCODE, "next": "/"})
            self.assertRedirects(unlocked, "/", fetch_redirect_response=False)
            notes = device.get("/")
        self.assertEqual(notes.status_code, 200)
        self.assertContains(notes, "Made-up note 0")
        self.assertContains(notes, "Made-up note 1")

    def test_before_the_link_nobody_gets_into_the_owners_account(self):
        device, _ = self.sign_in()
        self.assertNotIn(ACCOUNT_SESSION_KEY, device.session)

    def test_a_different_email_gets_nowhere_after_the_link(self):
        self.link()
        device, _ = self.sign_in(email=WRONG_EMAIL)
        self.assertNotIn(ACCOUNT_SESSION_KEY, device.session)

    def test_a_typo_is_fixed_by_linking_again(self):
        self.link(WRONG_EMAIL)
        with answers("yes", OWNER_EMAIL, OWNER_EMAIL, "yes"):
            _, error = run_command("link_owner")
        self.assertIsNone(error)
        device, response = self.sign_in()
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertIn(ACCOUNT_SESSION_KEY, device.session)
