"""The four refusal and error pages wear the app's look (design-system.md).

Lifted from the journal's `tests/u1_first_slice/test_error_pages.py` at `6ef01aa`,
with import-only changes.
"""

from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase

from tests.access.helpers import PAGE_CODE, TokenClient

ERROR_PAGES = ("403.html", "403_csrf.html", "404.html", "500.html")


class ErrorPageLookTests(SimpleTestCase):
    def test_each_page_links_the_shared_style_sheet_and_fits_a_phone(self):
        for name in ERROR_PAGES:
            with self.subTest(page=name):
                html = render_to_string(name)
                self.assertIn('<link rel="stylesheet" href="/assets/app.css">', html)
                self.assertIn('name="viewport" content="width=device-width, initial-scale=1"', html)
                self.assertIn('name="color-scheme" content="light dark"', html)

    def test_each_page_keeps_one_title_and_heading_and_no_inline_style(self):
        # The content security policy allows only the app's own style files.
        for name in ERROR_PAGES:
            with self.subTest(page=name):
                html = render_to_string(name)
                self.assertEqual(html.count("<h1>"), 1)
                self.assertNotIn("<style", html)
                self.assertNotIn("style=", html)
                self.assertNotRegex(html, r"<title>\s*</title>")


class ErrorPageServedTests(TestCase):
    def test_a_missing_page_is_styled_for_someone_not_signed_in(self):
        signed_out = TokenClient()
        page = signed_out.get(f"/{PAGE_CODE}")
        self.assertEqual(page.status_code, 404)
        self.assertContains(page, "/assets/app.css", status_code=404)
        # The style sheet it links is open to anyone, so the page is never left bare.
        self.assertEqual(signed_out.get("/assets/app.css").status_code, 200)
