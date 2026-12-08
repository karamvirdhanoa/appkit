"""The token check stays under 50 ms (NFR8.3, performance-design.md).

Lifted from the journal's `tests/u2_secure_access/test_token_timing.py` at `6ef01aa`,
with import-only changes.
"""

import time

from django.test import SimpleTestCase

from appkit.access.middleware import CloudflareTokenMiddleware, TokenRefused
from appkit.testing.cloudflare import make_token, new_signing_key

CHECKS = 100
LIMIT_SECONDS = 0.050


class TokenTimingTests(SimpleTestCase):
    def setUp(self):
        self.middleware = CloudflareTokenMiddleware(lambda request: None)

    def average_seconds(self, token, expect_refusal=False):
        started = time.perf_counter()
        for _ in range(CHECKS):
            if expect_refusal:
                with self.assertRaises(TokenRefused):
                    self.middleware.check(token)
            else:
                self.middleware.check(token)
        return (time.perf_counter() - started) / CHECKS

    def test_100_valid_checks_average_under_50_ms(self):
        self.assertLess(self.average_seconds(make_token()), LIMIT_SECONDS)

    def test_100_forged_checks_also_average_under_50_ms(self):
        forged = make_token(key=new_signing_key())
        self.assertLess(self.average_seconds(forged, expect_refusal=True), LIMIT_SECONDS)
