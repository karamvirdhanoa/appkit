"""No token or password ever reaches a log line (BR5.7, NFR3.2, NFR14.3).

Every logger is captured in the app's real log format, including django-axes's.

Lifted from the journal's `tests/u2_secure_access/test_no_secrets_in_logs.py` at
`6ef01aa`, with import-only changes (`appkit.core.logsetup`, `appkit.testing`,
`tests/access/helpers.py`) and the signed-in page visited being the made-up `kitdemo`
notes list in place of My entries.
"""

import contextlib
import io
import logging
import time

from django.test import Client, TestCase

from appkit.core.logsetup import EventFormatter
from appkit.testing.cloudflare import make_token, new_signing_key
from appkit.testing.people import TokenClient
from tests.access.helpers import OWNER_PASSWORD, make_owner

WRONG_GUESS = "made-up-wrong-guess"


@contextlib.contextmanager
def every_log_line():
    """Collect what every logger would write, at every level."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(EventFormatter())
    handler.setLevel(logging.DEBUG)
    loggers = [logging.getLogger(), logging.getLogger("django")]
    for logger in loggers:
        logger.addHandler(handler)
    try:
        yield stream
    finally:
        for logger in loggers:
            logger.removeHandler(handler)


class NoSecretsInLogsTests(TestCase):
    def setUp(self):
        make_owner()

    def assert_absent(self, log_text, *secrets):
        self.assertTrue(log_text, "expected some log lines to check")
        for secret in secrets:
            for part in secret.split("."):
                with self.subTest(part=part[:8]):
                    self.assertNotIn(part, log_text)

    def test_valid_and_refused_tokens_are_never_logged(self):
        tokens = [
            make_token(),
            make_token(key=new_signing_key()),
            make_token(exp=int(time.time()) - 120),
            make_token(aud=["made-up-other-app"]),
            make_token(key_id="made-up-unknown-key"),
        ]
        with every_log_line() as log:
            for token in tokens:
                TokenClient(token=token).get("/sign-in")
            Client().get("/sign-in")
        self.assertIn("token_refused", log.getvalue())
        self.assert_absent(log.getvalue(), *tokens)

    def test_passwords_are_never_logged_through_sign_in_and_the_lockout(self):
        client = TokenClient()
        # "signin_locked" is written when the try commits (multi-tenancy U3, NFR3.1).
        with every_log_line() as log, self.captureOnCommitCallbacks(execute=True):
            for _ in range(6):
                client.post("/sign-in", {"password": WRONG_GUESS})
            client.post("/sign-in", {"password": OWNER_PASSWORD})
        self.assertIn("signin_locked", log.getvalue())
        self.assertNotIn(WRONG_GUESS, log.getvalue())
        self.assertNotIn(OWNER_PASSWORD, log.getvalue())

    def test_a_signed_in_session_and_sign_out_log_no_token_or_password(self):
        token = make_token()
        client = TokenClient(token=token)
        with every_log_line() as log:
            client.post("/sign-in", {"password": OWNER_PASSWORD})
            client.get("/")
            client.post("/sign-out")
        self.assertIn("signed_out", log.getvalue())
        self.assertNotIn(OWNER_PASSWORD, log.getvalue())
        self.assert_absent(log.getvalue(), token)
