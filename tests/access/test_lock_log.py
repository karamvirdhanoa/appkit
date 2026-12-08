"""The lock line, "signin_locked", is written once, when the try that started the
wait commits, and never carries a name, email or password (multi-tenancy U3:
BR3.3, NFR3.1).

In an ordinary `TestCase` nothing really commits, so the tries run inside
`captureOnCommitCallbacks(execute=True)`, which runs what a commit would.

Lifted from the journal's `tests/mt3_per_person_limit/test_logs.py` at `6ef01aa`,
with import-only changes: it checks only the shared sign-in code.
"""

from unittest.mock import patch

from django.db import DatabaseError
from django.test import TestCase

from appkit.access import services
from appkit.access.services import SignInResult
from tests.access.helpers import (
    SAM_PASSWORD,
    WRONG,
    captured_log_lines,
    count_for,
    make_alex,
    make_owner,
    make_sam,
    try_recheck,
    try_sign_in,
)

LOCK_LINE = "WARNING event=signin_locked"


def locked_lines(log):
    return [line for line in log.getvalue().splitlines() if "signin_locked" in line]


class LockLogTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.sam = make_sam()
        self.alex = make_alex()

    def test_the_fifth_wrong_sign_in_logs_one_line(self):
        with captured_log_lines() as log, self.captureOnCommitCallbacks(execute=True):
            for _ in range(4):
                try_sign_in(self.sam, WRONG)
            self.assertEqual(locked_lines(log), [])
            try_sign_in(self.sam, WRONG)
        self.assertEqual(locked_lines(log), [LOCK_LINE])

    def test_refused_tries_during_the_wait_log_no_more_lines(self):
        with self.captureOnCommitCallbacks(execute=True):
            for _ in range(5):
                try_sign_in(self.sam, WRONG)
        with captured_log_lines() as log, self.captureOnCommitCallbacks(execute=True) as run:
            try_sign_in(self.sam, WRONG)
            try_sign_in(self.sam, SAM_PASSWORD)
            try_recheck(self.sam, WRONG)
            try_recheck(self.sam, SAM_PASSWORD)
        self.assertEqual(locked_lines(log), [])
        self.assertEqual(run, [])

    def test_a_wait_started_at_the_recheck_logs_one_line(self):
        with captured_log_lines() as log, self.captureOnCommitCallbacks(execute=True):
            for _ in range(3):
                try_sign_in(self.sam, WRONG)
            for _ in range(3):
                try_recheck(self.sam, WRONG)
        self.assertEqual(locked_lines(log), [LOCK_LINE])

    def test_a_rolled_back_fifth_try_logs_nothing_and_starts_no_wait(self):
        for _ in range(4):
            try_sign_in(self.sam, WRONG)
        real = services.authenticate

        def count_then_fail(*args, **kwargs):
            real(*args, **kwargs)  # django-axes counts the fifth and sends its signal
            raise DatabaseError("made-up failure")

        with (
            captured_log_lines() as log,
            self.captureOnCommitCallbacks(execute=True),
            patch.object(services, "authenticate", side_effect=count_then_fail),
            self.assertRaises(DatabaseError),
        ):
            try_sign_in(self.sam, WRONG)
        self.assertEqual(locked_lines(log), [])
        self.assertEqual(count_for(self.sam), 4)
        # No wait started: the next wrong try is the fifth again, and logs once.
        with captured_log_lines() as log, self.captureOnCommitCallbacks(execute=True):
            self.assertIs(try_sign_in(self.sam, WRONG), SignInResult.LOCKED)
        self.assertEqual(locked_lines(log), [LOCK_LINE])

    def test_no_line_carries_a_name_email_or_password(self):
        with captured_log_lines() as log, self.captureOnCommitCallbacks(execute=True):
            for account in (self.sam, self.alex):
                for _ in range(6):
                    try_sign_in(account, WRONG)
                try_recheck(account, WRONG)
            try_sign_in(self.owner, SAM_PASSWORD)
        text = log.getvalue()
        self.assertEqual(len(locked_lines(log)), 2)
        for private in (
            self.sam.internal_name,
            self.sam.email,
            self.alex.internal_name,
            self.alex.email,
            self.owner.email,
            WRONG,
            SAM_PASSWORD,
            "@",
        ):
            self.assertNotIn(private, text)
