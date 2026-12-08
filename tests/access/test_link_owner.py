"""The link command (US6.1; BR1.1-BR1.6; NFR2.1-NFR2.6, NFR3.1, NFR7.5).

Made-up accounts, emails (`@example.invalid`) and notes only. The command's prompts
are fed by `answers`, as if typed at the laptop's terminal.

Lifted from the journal's `tests/mt6_owner_update/test_link_owner.py` at `6ef01aa`,
with its helpers `answers` and `run_command` from `tests/mt6_owner_update/helpers.py`.
The command checks have import-only changes. The "nothing else changes" check sat
beside journal rows; it is written again against the kit's example app: made-up notes
and tags in place of entries, moods and Thought Records.
"""

import contextlib
import io
from datetime import timedelta
from unittest.mock import patch

from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.db.models import QuerySet
from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from appkit.access import passcode as passcode_lock
from appkit.access.management.commands.link_owner import REFUSALS
from appkit.access.models import EMAIL_MAX, Account, Invite, Passcode, SessionLockState
from kitdemo.models import Note, NoteTag
from tests.access.helpers import TokenClient, captured_log_lines, make_account, make_owner

OWNER_EMAIL = "made-up-owner@example.invalid"
NEW_EMAIL = "made-up-owner-fixed@example.invalid"
OTHER_EMAIL = "made-up-sam@example.invalid"
MADE_UP_PASSCODE = "246810"
COMMAND_MODULE = "appkit.access.management.commands.link_owner"

REPLACE = "Replace it? (yes/no) "
FIRST = "Your Cloudflare email: "
AGAIN = "The same email again: "
CONFIRM = "Link this email to your journal? (yes/no) "


def run_command(name, *args):
    """Run a laptop command; return (what it printed, the error it stopped with)."""
    out, err = io.StringIO(), io.StringIO()
    error = None
    try:
        call_command(name, *args, stdout=out, stderr=err)
    except Exception as raised:  # noqa: BLE001 - the test inspects whatever stopped it
        error = raised
    return out.getvalue(), error


@contextlib.contextmanager
def answers(*replies, terminal=True):
    """Feed the command's prompts, as if typed at a terminal (`terminal=False`:
    as with `-T` or piped input). A reply that is an exception class (EOFError,
    KeyboardInterrupt) is raised at that prompt, as at the real terminal.
    Yields the list of prompts shown."""
    shown = []
    queue = list(replies)

    def fake_input(prompt=""):
        shown.append(prompt)
        if not queue:
            raise AssertionError(f"Unexpected extra prompt: {prompt!r}")
        reply = queue.pop(0)
        if isinstance(reply, type) and issubclass(reply, BaseException):
            raise reply
        return reply

    with (
        patch(f"{COMMAND_MODULE}.input", fake_input, create=True),
        patch(f"{COMMAND_MODULE}.stdin_is_terminal", return_value=terminal),
    ):
        yield shown


def owner_with_email(email=""):
    owner = make_owner()
    Account.objects.filter(pk=owner.pk).update(email=email)
    owner.refresh_from_db()
    return owner


def link(*replies, terminal=True):
    """Run `link_owner` with these replies: (printed, error, prompts shown)."""
    with answers(*replies, terminal=terminal) as shown:
        printed, error = run_command("link_owner")
    return printed, error, shown


def email_of(account):
    return Account.objects.get(pk=account.pk).email


class FirstLinkTests(TestCase):
    def setUp(self):
        self.owner = owner_with_email("")

    def assertRefused(self, error, reason):
        self.assertIsInstance(error, CommandError)
        self.assertEqual(str(error), REFUSALS[reason])
        self.assertEqual(email_of(self.owner), "")

    def test_links_after_twice_the_same_a_show_back_and_yes(self):
        printed, error, shown = link(OWNER_EMAIL, OWNER_EMAIL, "yes")
        self.assertIsNone(error)
        self.assertEqual(shown, [FIRST, AGAIN, CONFIRM])
        self.assertIn(f"You typed: {OWNER_EMAIL}", printed)
        self.assertTrue(printed.rstrip().endswith("Linked."))
        self.assertEqual(email_of(self.owner), OWNER_EMAIL)
        self.assertTrue(Account.objects.get(pk=self.owner.pk).is_owner)

    def test_spaces_and_capital_letters_are_ignored(self):
        _, error, _ = link(f"  {OWNER_EMAIL.upper()} ", OWNER_EMAIL, " YES ")
        self.assertIsNone(error)
        self.assertEqual(email_of(self.owner), OWNER_EMAIL)

    def test_two_different_emails_are_refused(self):
        _, error, shown = link(OWNER_EMAIL, NEW_EMAIL)
        self.assertRefused(error, "mismatch")
        self.assertEqual(shown, [FIRST, AGAIN])

    def test_a_wrong_shape_is_refused(self):
        too_long = "a" * (EMAIL_MAX - len("@example.invalid") + 1) + "@example.invalid"
        for typed in (
            "",
            "made-up-no-at",
            "a@b@example.invalid",
            "made up@example.invalid",
            "@example.invalid",
            "made-up@",
            too_long,
        ):
            with self.subTest(typed=typed):
                _, error, _ = link(typed, typed)
                self.assertRefused(error, "shape")

    def test_anything_but_yes_changes_nothing(self):
        for reply in ("no", "", "y", "yes please"):
            with self.subTest(reply=reply):
                _, error, _ = link(OWNER_EMAIL, OWNER_EMAIL, reply)
                self.assertRefused(error, "declined")

    def test_end_of_input_or_ctrl_c_at_any_prompt_changes_nothing(self):
        replies = [OWNER_EMAIL, OWNER_EMAIL, "yes"]
        for stop in (EOFError, KeyboardInterrupt):
            for at in range(3):
                with self.subTest(stop=stop.__name__, prompt=at):
                    _, error, shown = link(*replies[:at], stop)
                    self.assertRefused(error, "no_answer")
                    self.assertEqual(len(shown), at + 1)
                    self.assertNotIn("Traceback", str(error))

    def test_without_a_terminal_it_asks_nothing_and_changes_nothing(self):
        _, error, shown = link(OWNER_EMAIL, OWNER_EMAIL, "yes", terminal=False)
        self.assertRefused(error, "no_answer")
        self.assertEqual(shown, [])

    def test_an_email_on_another_account_is_refused(self):
        make_account("made-up-sam", email=OTHER_EMAIL)
        _, error, _ = link(OTHER_EMAIL, OTHER_EMAIL, "yes")
        self.assertRefused(error, "taken")

    def test_the_database_constraint_is_the_backstop(self):
        make_account("made-up-sam", email=OTHER_EMAIL)
        with patch.object(QuerySet, "exists", return_value=False):
            _, error, _ = link(OTHER_EMAIL, OTHER_EMAIL, "yes")
        self.assertRefused(error, "taken")

    def test_a_waiting_invite_for_that_email_does_not_block(self):
        Invite.objects.create(
            email=OWNER_EMAIL, link_hash="b" * 64, expires_at=timezone.now() + timedelta(hours=48)
        )
        _, error, _ = link(OWNER_EMAIL, OWNER_EMAIL, "yes")
        self.assertIsNone(error)
        self.assertEqual(email_of(self.owner), OWNER_EMAIL)
        self.assertEqual(Invite.objects.filter(email=OWNER_EMAIL).count(), 1)

    def test_a_storage_error_changes_nothing(self):
        with patch.object(Account, "save", side_effect=OperationalError("made-up failure")):
            _, error, _ = link(OWNER_EMAIL, OWNER_EMAIL, "yes")
        self.assertRefused(error, "storage")

    def test_it_takes_no_arguments(self):
        with answers() as shown:
            _, error = run_command("link_owner", OWNER_EMAIL)
        self.assertIsInstance(error, CommandError)
        self.assertEqual(shown, [])
        self.assertEqual(email_of(self.owner), "")


class OwnerMarkTests(TestCase):
    def test_no_owner_is_refused(self):
        make_account("made-up-sam", email=OTHER_EMAIL)
        _, error, shown = link(OWNER_EMAIL, OWNER_EMAIL, "yes")
        self.assertIsInstance(error, CommandError)
        self.assertEqual(str(error), REFUSALS["no_owner"])
        self.assertEqual(shown, [])

    def test_two_owners_are_refused(self):
        # The database allows only one owner mark, so a second is pretended.
        owner = owner_with_email("")
        other = make_account("made-up-sam", email=OTHER_EMAIL)
        with patch.object(Account.objects, "filter", return_value=[owner, other]):
            _, error, shown = link(OWNER_EMAIL, OWNER_EMAIL, "yes")
        self.assertIsInstance(error, CommandError)
        self.assertEqual(str(error), REFUSALS["no_owner"])
        self.assertEqual(shown, [])
        self.assertEqual(email_of(owner), "")

    def test_the_owner_is_found_by_the_mark_not_the_hidden_name(self):
        Account.objects.filter(pk=owner_with_email("").pk).update(internal_name="made-up-x")
        _, error, _ = link(OWNER_EMAIL, OWNER_EMAIL, "yes")
        self.assertIsNone(error)
        self.assertEqual(Account.objects.get(is_owner=True).email, OWNER_EMAIL)

    def test_there_is_no_page_for_it(self):
        for name in ("link_owner", "link-owner", "owner_counts"):
            with self.subTest(name=name), self.assertRaises(NoReverseMatch):
                reverse(name)


class RelinkTests(TestCase):
    def setUp(self):
        self.owner = owner_with_email(OWNER_EMAIL)
        self.sam = make_account("made-up-sam", email=OTHER_EMAIL)
        TokenClient().force_login(self.owner)
        TokenClient().force_login(self.sam)
        now = timezone.now()
        for key, account in (("made-up-owner-key", self.owner), ("made-up-sam-key", self.sam)):
            SessionLockState.objects.create(
                session_key=key, account=account, unlocked_at=now, last_request_at=now
            )

    def sessions_of(self, account):
        account_id = account._meta.pk.value_to_string(account)
        return [
            s for s in Session.objects.all() if s.get_decoded().get("_auth_user_id") == account_id
        ]

    def test_shows_the_current_email_and_replaces_it_on_yes(self):
        printed, error, shown = link("yes", NEW_EMAIL, NEW_EMAIL, "yes")
        self.assertIsNone(error)
        self.assertEqual(shown, [REPLACE, FIRST, AGAIN, CONFIRM])
        self.assertIn(OWNER_EMAIL, printed)
        self.assertEqual(email_of(self.owner), NEW_EMAIL)

    def test_a_relink_ends_only_the_owners_sessions_and_lock_rows(self):
        link("yes", NEW_EMAIL, NEW_EMAIL, "yes")
        self.assertEqual(self.sessions_of(self.owner), [])
        self.assertEqual(len(self.sessions_of(self.sam)), 1)
        self.assertFalse(SessionLockState.objects.filter(account=self.owner).exists())
        self.assertTrue(SessionLockState.objects.filter(account=self.sam).exists())
        self.assertEqual(email_of(self.sam), OTHER_EMAIL)

    def test_no_at_replace_changes_nothing_and_ends_nothing(self):
        _, error, shown = link("no")
        self.assertEqual(str(error), REFUSALS["declined"])
        self.assertEqual(shown, [REPLACE])
        self.assertEqual(email_of(self.owner), OWNER_EMAIL)
        self.assertEqual(len(self.sessions_of(self.owner)), 1)
        self.assertTrue(SessionLockState.objects.filter(account=self.owner).exists())

    def test_ctrl_c_at_replace_changes_nothing(self):
        _, error, _ = link(KeyboardInterrupt)
        self.assertEqual(str(error), REFUSALS["no_answer"])
        self.assertEqual(email_of(self.owner), OWNER_EMAIL)

    def test_a_relink_to_another_accounts_email_ends_nothing(self):
        _, error, _ = link("yes", OTHER_EMAIL, OTHER_EMAIL, "yes")
        self.assertEqual(str(error), REFUSALS["taken"])
        self.assertEqual(email_of(self.owner), OWNER_EMAIL)
        self.assertEqual(len(self.sessions_of(self.owner)), 1)
        self.assertTrue(SessionLockState.objects.filter(account=self.owner).exists())


def snapshot(account):
    """Every row the owner has, with the account's email left out."""
    account_row = Account.objects.filter(pk=account.pk).values().get()
    account_row.pop("email")
    rows = {
        "account": account_row,
        "passcode": list(Passcode.objects.filter(account=account).order_by("pk").values()),
    }
    for name, model in (("notes", Note), ("tags", NoteTag)):
        rows[name] = list(model.objects.filter(owner=account).order_by("pk").values())
    return rows


class NothingElseChangesTests(TestCase):
    def test_link_and_relink_change_only_the_email(self):
        owner = owner_with_email("")
        passcode_lock.set_passcode(owner, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
        for number in range(3):
            note = Note.objects.create(owner=owner, text=f"Made-up note {number}")
        NoteTag.for_note(note, "made-up-tag").save()
        before = snapshot(owner)
        self.assertEqual((len(before["notes"]), len(before["tags"])), (3, 1))

        _, error, _ = link(OWNER_EMAIL, OWNER_EMAIL, "yes")
        self.assertIsNone(error)
        self.assertEqual(snapshot(owner), before)

        _, error, _ = link("yes", NEW_EMAIL, NEW_EMAIL, "yes")
        self.assertIsNone(error)
        self.assertEqual(snapshot(owner), before)
        self.assertEqual(email_of(owner), NEW_EMAIL)


class LogTests(TestCase):
    def test_no_log_line_ever_holds_the_email(self):
        owner = owner_with_email("")
        make_account("made-up-sam", email=OTHER_EMAIL)
        runs = [
            (OWNER_EMAIL, NEW_EMAIL),  # mismatch
            ("made-up-no-at", "made-up-no-at"),  # shape
            (OWNER_EMAIL, OWNER_EMAIL, "no"),  # declined
            (OWNER_EMAIL, EOFError),  # no_answer
            (OTHER_EMAIL, OTHER_EMAIL, "yes"),  # taken
            (OWNER_EMAIL, OWNER_EMAIL, "yes"),  # linked
            ("yes", NEW_EMAIL, NEW_EMAIL, "yes"),  # relinked
        ]
        with captured_log_lines() as log:
            for replies in runs:
                link(*replies)
            with patch.object(Account, "save", side_effect=OperationalError("made-up")):
                link("yes", OWNER_EMAIL, OWNER_EMAIL, "yes")  # storage
            Account.objects.filter(pk=owner.pk).update(is_owner=False)
            link(OWNER_EMAIL, OWNER_EMAIL, "yes")  # no_owner
        lines = log.getvalue()
        for email in (OWNER_EMAIL, NEW_EMAIL, OTHER_EMAIL, "example.invalid", "made-up-no-at"):
            self.assertNotIn(email, lines)
        for event in ("owner_linked", "owner_relinked"):
            self.assertIn(f"event={event}\n", lines)
        for reason in (
            "mismatch",
            "shape",
            "declined",
            "no_answer",
            "taken",
            "storage",
            "no_owner",
        ):
            self.assertIn(f"event=owner_link_refused reason={reason}", lines)
