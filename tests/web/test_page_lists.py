"""The shared page lists come from the kit's list plus the app's settings, and settings
can only add (BR3.1, BR3.2, BR3.4, BR3.5, BR2.1, NFR1.2, NFR4.1).

Lifted from the journal's `tests/sp1_untangle_screens/test_page_lists.py` at
`6ef01aa`. The checks on settings and on the lists being worked out once have
import-only changes. The journal's "today's lists" checks compared against its own
baseline; they are written again for the kit's test project, which adds no page of
its own, and the journal's page names are kept as made-up names the kit must not list.
"""

from django.test import TestCase, override_settings

from appkit.access import pages
from tests.access.helpers import TokenClient

# The journal's own pages and scripts (functional-spec W1): none is the kit's.
JOURNAL_PAGES = frozenset(
    {
        "start",
        "entries",
        "entries-search",
        "entries-account-check",
        "new-entry",
        "edit-entry",
        "entry-detail",
        "delete-entry",
        "thought-record",
        "thought-record-clear",
        "moods",
        "mood-add",
        "mood-rename",
        "mood-hide",
        "mood-show",
        "export",
        "export-script",
        "entry-form-script",
        "moods-script",
        "local-time-script",
        "thought-record-script",
        "entries-script",
    }
)


class PageListTestCase(TestCase):
    def setUp(self):
        pages.forget_page_lists()
        self.addCleanup(pages.forget_page_lists)


class KitListsTests(PageListTestCase):
    def test_the_kit_has_the_journals_seven_shared_open_pages(self):
        self.assertEqual(len(pages.KIT_OPEN_PAGES), 7)
        self.assertEqual(pages.open_pages(), pages.KIT_OPEN_PAGES)

    def test_owner_only_pages_are_the_two_invite_pages(self):
        self.assertEqual(pages.owner_only_pages(), frozenset({"invite", "invite-new-link"}))


class SettingsOnlyAddTests(PageListTestCase):
    def test_a_missing_empty_or_hostile_setting_keeps_every_kit_page(self):
        for value in (None, [], (), "", "set-password", ["no-such-page"]):
            with self.subTest(value=value):
                with override_settings(
                    APPKIT_EXTRA_OPEN_PAGES=value, APPKIT_EXTRA_OWNER_ONLY_PAGES=value
                ):
                    pages.forget_page_lists()
                    self.assertTrue(pages.KIT_OPEN_PAGES <= pages.open_pages())
                    self.assertTrue(pages.KIT_OWNER_ONLY_PAGES <= pages.owner_only_pages())
                pages.forget_page_lists()

    def test_a_single_name_counts_as_one_name_not_its_letters(self):
        with override_settings(APPKIT_EXTRA_OPEN_PAGES="moods-script"):
            pages.forget_page_lists()
            self.assertEqual(pages.open_pages() - pages.KIT_OPEN_PAGES, {"moods-script"})

    def test_the_kit_lists_name_no_journal_page(self):
        self.assertFalse(pages.KIT_OPEN_PAGES & JOURNAL_PAGES)
        self.assertFalse(pages.KIT_OWNER_ONLY_PAGES & JOURNAL_PAGES)
        self.assertNotIn(pages.PASSCODE_PAGE, JOURNAL_PAGES)
        self.assertFalse(pages.DEVELOPMENT_ONLY_PAGES & JOURNAL_PAGES)


class WorkedOutOnceTests(PageListTestCase):
    def test_the_lists_are_built_at_most_once_in_twenty_requests(self):
        device = TokenClient()
        for _ in range(20):
            device.get("/assets/app.css")
            device.get("/")
        self.assertLessEqual(pages.open_pages.cache_info().misses, 1)
        self.assertLessEqual(pages.owner_only_pages.cache_info().misses, 1)
        self.assertGreaterEqual(pages.open_pages.cache_info().hits, 20)
