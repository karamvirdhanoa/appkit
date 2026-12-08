"""People and invites in the database (entities.md, contract C2, NFR7.1).

Made-up accounts and invites only. The database itself enforces the rules: a
non-blank email belongs to one account, emails are stored lower-cased, and at
most one account carries the owner mark.

Lifted from the journal's `tests/mt1_first_slice/test_models.py` at `6ef01aa`. The
account and invite checks have import-only changes. The migration check sat beside
journal rows; it is written again over `access` alone: the made-up database at
`access.0002` holds accounts only, and the kit's example app is moved out of the way
and back by Django's migration executor.
"""

from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from appkit.access.models import Account, Invite
from tests.access.helpers import make_account

BEFORE = [("access", "0002_passcode_lock")]
AFTER = [("access", "0003_people_and_invites")]


def make_invite(email="made-up-sam@example.invalid", **changes):
    now = timezone.now()
    values = {
        "email": email,
        "link_hash": "a" * 64,
        "expires_at": now + timedelta(hours=48),
    }
    return Invite.objects.create(**(values | changes))


class AccountRulesTests(TestCase):
    def test_a_non_blank_email_belongs_to_one_account_only(self):
        make_account("made-up-alex", email="made-up-same@example.invalid")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_account("made-up-sam", email="made-up-same@example.invalid")

    def test_several_accounts_may_have_a_blank_email(self):
        make_account("made-up-alex", email="")
        make_account("made-up-sam", email="")
        self.assertEqual(Account.objects.filter(email="").count(), 2)

    def test_the_database_refuses_an_email_that_isnt_lower_case(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_account("made-up-alex", email="Made-Up-Alex@Example.invalid")

    def test_only_one_account_can_carry_the_owner_mark(self):
        Account.objects.filter(pk=make_account("made-up-alex").pk).update(is_owner=True)
        sam = make_account("made-up-sam")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Account.objects.filter(pk=sam.pk).update(is_owner=True)

    def test_a_new_account_is_not_the_owner(self):
        self.assertFalse(make_account().is_owner)


class InviteTests(TestCase):
    def test_a_fresh_invite_works(self):
        self.assertTrue(make_invite().works())

    def test_an_expired_invite_does_not_work(self):
        invite = make_invite(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertFalse(invite.works())

    def test_a_used_invite_does_not_work(self):
        self.assertFalse(make_invite(used_at=timezone.now()).works())

    def test_a_replaced_invite_does_not_work(self):
        self.assertFalse(make_invite(replaced_at=timezone.now()).works())

    def test_the_database_refuses_an_invite_email_that_isnt_lower_case(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_invite(email="Made-Up-Sam@Example.invalid")

    def test_two_invites_cannot_share_a_link_hash(self):
        make_invite()
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_invite(email="made-up-jo@example.invalid")


def migrate_to(target):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(target)
    return executor.loader.project_state(target).apps


def latest():
    return MigrationExecutor(connection).loader.graph.leaf_nodes()


class MigrationTests(TransactionTestCase):
    """The people-and-invites migration on a made-up database (NFR7.1)."""

    def setUp(self):
        old = migrate_to(BEFORE)
        account_model = old.get_model("access", "Account")
        self.owner = account_model.objects.create(
            internal_name="owner", password="!", password_changed_at=timezone.now()
        )
        self.other = account_model.objects.create(
            internal_name="made-up-alex", password="!", password_changed_at=timezone.now()
        )
        self.accounts_before = list(
            account_model.objects.order_by("pk").values_list("pk", "internal_name")
        )
        self.new = migrate_to(AFTER)

    def tearDown(self):
        migrate_to(latest())

    def test_every_account_is_kept(self):
        account_model = self.new.get_model("access", "Account")
        after = list(account_model.objects.order_by("pk").values_list("pk", "internal_name"))
        self.assertEqual(after, self.accounts_before)

    def test_the_existing_owner_gets_the_owner_mark_and_keeps_a_blank_email(self):
        account_model = self.new.get_model("access", "Account")
        owner = account_model.objects.get(internal_name="owner")
        self.assertTrue(owner.is_owner)
        self.assertEqual(owner.email, "")
        other = account_model.objects.get(internal_name="made-up-alex")
        self.assertFalse(other.is_owner)

    def test_the_invite_table_starts_empty(self):
        self.assertIn("access_invite", connection.introspection.table_names())
        self.assertEqual(self.new.get_model("access", "Invite").objects.count(), 0)
