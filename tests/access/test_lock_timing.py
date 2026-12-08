"""How long one try holds the database's write lock, and that sign-in makes no new
database lookups (multi-tenancy U3: NFR6.1, NFR6.2; performance-design.md).

A `TransactionTestCase`, so each try's block is a real outermost transaction
(BEGIN IMMEDIATE to COMMIT) on the file-based test database. The measured
Argon2 time and the longest hold are printed in a failure message, so a slower
runner shows its figures instead of failing unexplained. Made-up people only.

Lifted from the journal's `tests/mt3_per_person_limit/test_timing.py` at `6ef01aa`,
with import-only changes: it measures only the shared sign-in code.
"""

import sys
import time
from contextlib import contextmanager
from unittest.mock import patch

from django.contrib.auth.hashers import Argon2PasswordHasher
from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from appkit.access.guess_limit import clear_wait, is_locked
from appkit.access.services import SignInResult, authenticate, login, sign_in
from tests.access.helpers import (
    SAM_PASSWORD,
    WRONG,
    make_sam,
    sign_in_request,
    try_sign_in,
)

TRIES = 20
CEILING_MS = 250
TRANSACTION_CONTROL = ("BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE")


def lookups(queries):
    """The queries that read or write data, leaving out transaction control."""
    return [
        q["sql"] for q in queries if not q["sql"].lstrip().upper().startswith(TRANSACTION_CONTROL)
    ]


class LockHoldTests(TransactionTestCase):
    def setUp(self):
        self.sam = make_sam()

    @contextmanager
    def measured(self):
        """Note each Argon2 check and how long each outermost transaction held the lock
        (from the moment BEGIN IMMEDIATE got the lock until its COMMIT or ROLLBACK)."""
        holds, checks = [], []
        started = []
        real_begin = connection._start_transaction_under_autocommit
        real_commit, real_rollback = connection._commit, connection._rollback
        real_verify = Argon2PasswordHasher.verify

        def begin():
            real_begin()
            started.append(time.perf_counter())

        def ended(real):
            def end():
                result = real()
                if started:
                    holds.append(time.perf_counter() - started.pop())
                return result

            return end

        def timed_verify(hasher, password, encoded):
            before = time.perf_counter()
            try:
                return real_verify(hasher, password, encoded)
            finally:
                checks.append(time.perf_counter() - before)

        connection.ensure_connection()
        with (
            patch.object(connection, "_start_transaction_under_autocommit", begin),
            patch.object(connection, "_commit", ended(real_commit)),
            patch.object(connection, "_rollback", ended(real_rollback)),
            patch.object(Argon2PasswordHasher, "verify", autospec=True, side_effect=timed_verify),
        ):
            yield holds, checks

    def test_no_try_holds_the_lock_over_the_ceiling(self):
        results = []
        with self.measured() as (holds, checks):
            # Four wrong tries then the right one, four times over: every try checks
            # a password, and the right ones also sign in and clear the count.
            for number in range(TRIES):
                password = SAM_PASSWORD if number % 5 == 4 else WRONG
                results.append(try_sign_in(self.sam, password))

        self.assertEqual(results.count(SignInResult.SIGNED_IN), 4)
        self.assertEqual(len(holds), TRIES)
        self.assertEqual(len(checks), TRIES)
        argon2_ms = max(checks) * 1000
        longest_ms = max(holds) * 1000
        figures = (
            f"Argon2 check: longest {argon2_ms:.1f} ms, "
            f"median {sorted(checks)[len(checks) // 2] * 1000:.1f} ms; "
            f"longest lock hold over {TRIES} tries: {longest_ms:.1f} ms "
            f"(ceiling {CEILING_MS} ms)"
        )
        sys.stderr.write(f"\n[u3 timing] {figures}\n")
        self.assertLessEqual(longest_ms, CEILING_MS, figures)


class QueryCountTests(TransactionTestCase):
    """Sign-in does the same lookups as before U3: the block adds only BEGIN and COMMIT."""

    def setUp(self):
        self.sam = make_sam()

    def queries_of(self, action):
        with CaptureQueriesContext(connection) as captured:
            action()
        return lookups(captured.captured_queries)

    def before_u3(self, password):
        """The steps sign-in ran before U3, one after another with no block."""

        def steps():
            request = sign_in_request(self.sam)
            name = self.sam.get_username()
            self.assertFalse(is_locked(request, name))
            account = authenticate(request, username=name, password=password)
            if account is not None:
                login(request, account)
                request.session.clear_expired()

        return steps

    def test_a_wrong_try_makes_the_same_lookups(self):
        old = self.queries_of(self.before_u3(WRONG))
        clear_wait(self.sam.get_username())  # both start from no stored tries
        new = self.queries_of(lambda: sign_in(sign_in_request(self.sam), WRONG))
        self.assertEqual(len(new), len(old))

    def test_a_right_sign_in_makes_the_same_lookups(self):
        old = self.queries_of(self.before_u3(SAM_PASSWORD))
        new = self.queries_of(lambda: sign_in(sign_in_request(self.sam), SAM_PASSWORD))
        self.assertEqual(len(new), len(old))
