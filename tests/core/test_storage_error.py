"""One storage-error class, still caught everywhere (FR1.2, BR3.1). Made-up people
and made-up data only.

Lifted from the journal's `tests/sp2_untangle_identity/test_storage_error.py` at
`6ef01aa`, with import-only changes for its shared checks (the class lives in
`appkit.core.errors`). Its journal checks (the journal's own names for the class,
`TooSlow`, and a failed entry save) stay in the journal.
"""

from unittest.mock import patch

from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase

from appkit.access import invites
from appkit.core import errors as shared_errors
from appkit.web import views as web_views
from tests.access.helpers import OWNER_PASSWORD, TokenClient, make_owner


class OneClassTests(SimpleTestCase):
    def test_the_shared_names_are_one_class(self):
        shared = shared_errors.StorageFailed
        self.assertIs(invites.StorageFailed, shared)
        self.assertIs(web_views.StorageFailed, shared)

    def test_the_class_lives_in_shared_code(self):
        self.assertEqual(shared_errors.StorageFailed.__module__, "appkit.core.errors")


class StillCaughtTests(TestCase):
    def test_an_invite_failure_is_still_answered_calmly(self):
        make_owner()
        device = TokenClient()
        self.assertEqual(device.post("/sign-in", {"password": OWNER_PASSWORD}).status_code, 302)
        with patch("appkit.access.invites._refusal_reason", side_effect=DatabaseError):
            response = device.post("/invite", {"email": "made-up-new@example.invalid"})
        self.assertEqual(response.status_code, web_views.NOT_SAVED_STATUS)

    def test_an_invite_failure_raises_the_shared_class(self):
        owner = make_owner()
        with (
            patch("appkit.access.invites._refusal_reason", side_effect=DatabaseError),
            self.assertRaises(shared_errors.StorageFailed),
        ):
            invites.create_invite(owner, "made-up-new@example.invalid")
