"""What the shared phone script forgets on a shared phone, in a real browser (US3.4;
BR2.2-BR2.6; NFR2.6-NFR2.8, NFR7.3; contract C5 as changed by the owner's answer
Q1 C: 30 days). Tagged `browser`.

- A draft unchanged for more than 30 days (`keptAt`) is deleted unseen on any page,
  and one unchanged for 29 days is kept.
- On a page with no account (the sign-in page), the 30-day deletion still runs, and
  a draft within 30 days stays.
- Another account's page and the wipe-all page after a switch still delete.
- Storage that throws keeps and shows nothing, with no page error; nothing is sent to
  decide any of it.

Built on the journal's `tests/mt4_shared_phone/test_phone_script.py` at `6ef01aa`, with
its draft builder (`new_draft`, from `tests/u4_drafts/helpers.py`) copied in. Written
again against the kit's example app: the page the script runs on is the note list
(`/`) in place of the journal's start page, and a kept draft is checked in the
browser's storage, since the example app has no draft card. The journal's checks of
the draft card, the entry form's save key and the thought-record drafts
(`StartedAtTests`, the card in `KeptAtTests`) stay in the journal: those are the
journal's own screens.

Made-up accounts and drafts only.
"""

import json
import secrets
from datetime import UTC, datetime, timedelta

from appkit.testing.browser import STORAGE_ITEM, TAB_ITEM, BrowserTestCase
from appkit.testing.cloudflare import TOKEN_HEADER, make_token
from tests.access.helpers import make_account, make_owner
from tests.web.test_shared_phone_screens import NOTE

DAY = timedelta(days=1)


def days_ago(days):
    return datetime.now(UTC) - days * DAY


def iso(moment):
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def new_draft(account, started=None, kept=None):
    """A made-up draft in the shape the phone script writes (journal `u4_drafts`)."""
    started = started or datetime.now(UTC) - timedelta(minutes=5)
    return {
        "account": str(account.pk),
        "kind": "new",
        "entry": "",
        "key": secrets.token_urlsafe(32),
        "keptAt": iso(kept or started + timedelta(minutes=1)),
        "fields": {
            "when": "2026-03-14T09:30+05:30",
            "where": "Made-up draft cafe",
            "situation": "Made-up draft meeting",
            "notes": "Made-up draft note",
        },
        "moods": [{"name": "Anxious", "rating": 70}, {"name": "Sad", "rating": 25}],
        "hot": "Sad",
        "id": secrets.token_urlsafe(16),
        "startedAt": iso(started),
        "failed": False,
    }


class PhoneScriptTestCase(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.owner = make_owner()
        self.sign_in_as(self.owner)
        self.page.goto(self.url("/"))

    def put_draft(self, draft, page=None):
        """Store a made-up draft, as if an earlier visit had kept it."""
        (page or self.page).evaluate(
            "([item, text]) => localStorage.setItem(item, text)",
            [STORAGE_ITEM, json.dumps(draft)],
        )

    def draft(self, page=None):
        text = self.stored_items(page).get(STORAGE_ITEM)
        return json.loads(text) if text else None

    def tab_item(self):
        return self.page.evaluate("(name) => sessionStorage.getItem(name)", TAB_ITEM)

    def show_home_with(self, draft):
        self.put_draft(draft)
        self.page.goto(self.url("/"))


class KeptAtTests(PhoneScriptTestCase):
    """Deleted unseen after 30 days without a change (NFR2.6)."""

    def test_a_draft_unchanged_for_29_days_is_kept(self):
        draft = new_draft(self.owner, started=days_ago(29), kept=days_ago(29))
        self.show_home_with(draft)
        self.assertEqual(self.draft()["id"], draft["id"])

    def test_a_draft_unchanged_for_31_days_is_deleted_unseen(self):
        self.show_home_with(new_draft(self.owner, started=days_ago(31), kept=days_ago(31)))
        self.assertEqual(self.stored_items(), {})


class NoAccountPageTests(BrowserTestCase):
    """On a page with no account and no wipe signal: the 30-day deletion first; a
    draft within 30 days stays, hidden (BR2.3, NFR2.6)."""

    def setUp(self):
        super().setUp()
        # The owner's own sign-in page, not signed in: it names no account.
        self.owner = make_owner()
        self.page.goto(self.url("/sign-in"))

    def reload_sign_in_with(self, draft):
        self.page.evaluate(
            "([item, text]) => localStorage.setItem(item, text)",
            [STORAGE_ITEM, json.dumps(draft)],
        )
        self.page.goto(self.url("/sign-in"))
        self.page.get_by_test_id("sign-in-form").wait_for()

    def test_a_draft_within_30_days_is_kept_hidden(self):
        draft = new_draft(self.owner, kept=days_ago(29), started=days_ago(29))
        self.reload_sign_in_with(draft)
        self.assertEqual(self.stored_copy()["id"], draft["id"])
        self.assertNotIn("Made-up draft", self.page.content())

    def test_a_draft_over_30_days_is_deleted_there_too(self):
        self.reload_sign_in_with(new_draft(self.owner, kept=days_ago(31), started=days_ago(31)))
        self.assertIsNone(self.stored_copy())


class StillDeletedTests(PhoneScriptTestCase):
    """Another account's page and the wipe-all page still delete (BR2.2)."""

    def test_a_draft_marked_for_another_account_is_deleted_unseen(self):
        sam = make_account("made-up-sam")
        self.show_home_with(new_draft(sam))
        self.assertIsNone(self.draft())

    def test_the_wipe_all_page_after_a_switch_deletes_a_recent_draft(self):
        alex = make_account("made-up-alex")
        self.put_draft(new_draft(self.owner))
        self.context.set_extra_http_headers({TOKEN_HEADER: make_token(email=alex.email)})
        self.page.goto(self.url("/sign-in"))
        self.assertEqual(
            self.page.get_by_test_id("sign-in-previous-person").inner_text().strip(), NOTE
        )
        self.assertEqual(self.stored_items(), {})
        self.assertIsNone(self.tab_item())


class StorageAndNetworkTests(PhoneScriptTestCase):
    def test_storage_that_throws_keeps_and_shows_nothing(self):
        draft = new_draft(self.owner)
        self.put_draft(draft)
        broken = self.context.new_page()
        broken.add_init_script(
            "Storage.prototype.getItem = function () { throw new Error('made-up'); };"
            "Storage.prototype.removeItem = function () { throw new Error('made-up'); };"
        )
        errors = []
        broken.on("pageerror", lambda error: errors.append(str(error)))
        broken.goto(self.url("/"))
        broken.get_by_test_id("note-form").wait_for()
        self.assertNotIn("Made-up draft", broken.content())
        self.assertEqual(errors, [])
        broken.close()
        # The draft is still there for a working page.
        self.assertEqual(self.draft()["id"], draft["id"])

    def test_no_network_call_is_made_to_decide_a_wipe(self):
        sent = []
        self.page.on("request", lambda request: sent.append(request))
        for draft in (
            new_draft(self.owner, started=days_ago(31), kept=days_ago(31)),
            new_draft(make_account("made-up-sam")),
            new_draft(self.owner),
        ):
            self.put_draft(draft)
            self.page.goto(self.url("/"))
            self.page.wait_for_load_state("networkidle")
        scripted = [r.url for r in sent if r.resource_type in ("fetch", "xhr")]
        self.assertEqual(scripted, [])
        self.assertEqual([r.url for r in sent if r.method != "GET"], [])
        self.assertFalse([r.url for r in sent if "Made-up" in r.url])
