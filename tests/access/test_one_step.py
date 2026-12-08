"""One try is one locked step (multi-tenancy U3: BR3.1, NFR2.4, NFR2.5, NFR7.2,
NFR7.3; security-design.md "Proof").

These run as `TransactionTestCase`s on the file-based test database, so blocks
really commit, really roll back and really take SQLite's write lock: nothing
wraps the code under test in a block of its own. Made-up people only.

Lifted from the journal's `tests/mt3_per_person_limit/test_one_step.py` at `6ef01aa`,
with import-only changes (the patched view modules are `appkit.web`'s).
"""

import threading
import time
from unittest.mock import patch

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import DatabaseError, connection, connections
from django.test import SimpleTestCase, TransactionTestCase

from appkit.access import passcode as passcode_lock
from appkit.access import services
from appkit.access.services import ACCOUNT_SESSION_KEY, SignInResult
from tests.access.helpers import (
    SAM_PASSWORD,
    WRONG,
    TokenClient,
    captured_log_lines,
    count_for,
    make_sam,
    signed_in_client,
    try_recheck,
    try_sign_in,
)

# Thread A holds the lock this long inside its password check, so B surely
# arrives while A's try is still open.
HOLD_SECONDS = 0.2
# A hang fails the test after this long instead of blocking the run.
JOIN_SECONDS = 15
MADE_UP_PASSCODE = "246810"


class OverlapTests(TransactionTestCase):
    """The review's required test: two tries at once, really overlapping."""

    def test_a_try_arriving_during_another_waits_and_then_sees_its_count(self):
        sam = make_sam()
        for _ in range(4):
            try_sign_in(sam, WRONG)
        self.assertEqual(count_for(sam), 4)

        moments, checked, results = {}, [], {}
        notes = threading.Lock()
        a_is_checking = threading.Event()
        real_authenticate = services.authenticate
        real_is_locked = services.is_locked

        def note(name):
            with notes:
                moments.setdefault(name, time.monotonic())

        def held_authenticate(request, **credentials):
            who = threading.current_thread().name
            with notes:
                checked.append(who)
            if who == "A":
                a_is_checking.set()
                time.sleep(HOLD_SECONDS)
            return real_authenticate(request, **credentials)

        def noted_is_locked(request, name):
            note(f"{threading.current_thread().name} wait check")
            return real_is_locked(request, name)

        def run(who):
            try:
                if who == "A":
                    # Noted as A's commit starts: B can't get the lock before it.
                    real_commit = connection._commit

                    def noted_commit():
                        note("A commit")
                        return real_commit()

                    connection._commit = noted_commit
                else:
                    note("B started")
                results[who] = try_sign_in(sam, WRONG)
            except Exception as error:  # noqa: BLE001 - reported by the assertions below
                results[who] = error
            finally:
                connection.close()

        with (
            captured_log_lines() as log,
            patch.object(services, "authenticate", side_effect=held_authenticate),
            patch.object(services, "is_locked", side_effect=noted_is_locked),
        ):
            thread_a = threading.Thread(target=run, args=("A",), name="A")
            thread_b = threading.Thread(target=run, args=("B",), name="B")
            thread_a.start()
            self.assertTrue(a_is_checking.wait(JOIN_SECONDS), "A never reached its check")
            thread_b.start()
            thread_a.join(JOIN_SECONDS)
            thread_b.join(JOIN_SECONDS)

        self.assertFalse(thread_a.is_alive() or thread_b.is_alive(), "a try never finished")
        self.assertEqual(results, {"A": SignInResult.LOCKED, "B": SignInResult.LOCKED})
        # Exactly one password was checked: A's. B was refused unchecked.
        self.assertEqual(checked, ["A"])
        # B really waited: its wait check ran only once A's commit had started.
        self.assertGreater(moments["B wait check"], moments["A commit"])
        self.assertGreater(moments["A commit"], moments["B started"])
        self.assertEqual(count_for(sam), 5)
        locked_lines = [line for line in log.getvalue().splitlines() if "signin_locked" in line]
        self.assertEqual(locked_lines, ["WARNING event=signin_locked"])


class StructureTests(TransactionTestCase):
    """No block is open when a try starts, and the password check runs inside the
    same outermost block that covered the wait check."""

    def setUp(self):
        self.sam = make_sam()
        self.seen = {}

    def watched(self, entry_target):
        real_entry = entry_target[1]
        real_is_locked = services.is_locked
        real_authenticate = services.authenticate

        def entry(*args, **kwargs):
            self.seen["open at entry"] = connection.in_atomic_block
            return real_entry(*args, **kwargs)

        def is_locked(request, name):
            self.seen["wait check"] = list(connection.atomic_blocks)
            return real_is_locked(request, name)

        def authenticate(request, **credentials):
            self.seen["password check"] = list(connection.atomic_blocks)
            return real_authenticate(request, **credentials)

        return (
            patch(entry_target[0], side_effect=entry),
            patch.object(services, "is_locked", side_effect=is_locked),
            patch.object(services, "authenticate", side_effect=authenticate),
        )

    def assert_one_outermost_block(self):
        self.assertIs(self.seen["open at entry"], False)
        self.assertEqual(len(self.seen["wait check"]), 1, "the wait check ran outside one block")
        self.assertEqual(len(self.seen["password check"]), 1, "the check ran in another block")
        self.assertIs(self.seen["password check"][0], self.seen["wait check"][0])

    def test_sign_in_checks_the_wait_and_the_password_in_one_outermost_block(self):
        entry, wait, check = self.watched(("appkit.web.views.start_session", services.sign_in))
        with entry, wait, check:
            response = TokenClient(email=self.sam.email).post("/sign-in", {"password": WRONG})
        self.assertEqual(response.status_code, 200)
        self.assert_one_outermost_block()

    def test_the_recheck_checks_the_wait_and_the_password_in_one_outermost_block(self):
        passcode_lock.set_passcode(self.sam, MADE_UP_PASSCODE, MADE_UP_PASSCODE)
        device = signed_in_client(self.sam)
        entry, wait, check = self.watched(
            ("appkit.web.passcode_views.recheck_password", services.recheck_password)
        )
        with entry, wait, check:
            response = device.post("/passcode/forgot", {"password": WRONG})
        self.assertEqual(response.status_code, 200)
        self.assert_one_outermost_block()


class RequestSettingsTests(SimpleTestCase):
    def test_requests_are_not_wrapped_in_a_transaction(self):
        # A request-wide block would make every try's block a savepoint, which
        # doesn't take the write lock (security-design.md).
        self.assertFalse(settings.DATABASES["default"].get("ATOMIC_REQUESTS", False))
        self.assertIs(connections["default"].settings_dict["ATOMIC_REQUESTS"], False)


class DatabaseErrorTests(TransactionTestCase):
    """A database error inside a try rolls the whole try back (NFR7.2, NFR7.3)."""

    def setUp(self):
        self.sam = make_sam()
        for _ in range(2):
            try_sign_in(self.sam, WRONG)

    def failing_after(self, name):
        real = getattr(services, name)

        def run_then_fail(*args, **kwargs):
            real(*args, **kwargs)
            raise DatabaseError("made-up failure")

        return patch.object(services, name, side_effect=run_then_fail)

    def test_an_error_after_a_wrong_password_is_counted_leaves_no_count_change(self):
        with self.failing_after("authenticate"), self.assertRaises(DatabaseError):
            try_sign_in(self.sam, WRONG)
        self.assertEqual(count_for(self.sam), 2)
        # The lock was let go: the next try is counted as usual.
        self.assertIs(try_sign_in(self.sam, WRONG), SignInResult.WRONG_PASSWORD)
        self.assertEqual(count_for(self.sam), 3)

    def test_an_error_during_sign_in_leaves_no_session_and_no_clear(self):
        device = TokenClient(email=self.sam.email)
        with self.failing_after("login"), self.assertRaises(DatabaseError):
            device.post("/sign-in", {"password": SAM_PASSWORD})
        self.assertEqual(count_for(self.sam), 2)
        signed_in = [s.get_decoded().get(ACCOUNT_SESSION_KEY) for s in Session.objects.all()]
        self.assertNotIn(str(self.sam.pk), signed_in)

    def test_an_error_while_clearing_after_a_right_recheck_leaves_the_count(self):
        with self.failing_after("clear_wait"), self.assertRaises(DatabaseError):
            try_recheck(self.sam, SAM_PASSWORD)
        self.assertEqual(count_for(self.sam), 2)
