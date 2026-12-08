"""The browser tests' shared bases: Django's live test server and a real Firefox or
Chromium driven by Playwright (contract C7, FR1.5, BR5.1, BR5.4, BR7.3).

`<env_prefix>TEST_BROWSER` (the kit's own test project's `KIT_TEST_BROWSER`) chooses the
browser (`firefox` or `chromium`). Every class here is tagged `browser`, so the ordinary
run (`--exclude-tag browser`) leaves them out, and Playwright is imported only when a
browser class starts, so the ordinary run doesn't need it installed. Importing this
module outside a test run raises an error naming `APPKIT_TESTING`, and a class refuses
to set up unless it is True.

Playwright's step-by-step mode runs its own background loop, and Django refuses
database calls inside one unless DJANGO_ALLOW_ASYNC_UNSAFE is set. This base
sets it for its own run and puts it back afterwards; it's a test-only setting
that the Compose check refuses anywhere else.

The live server is plain http on this computer, so the HTTPS-only cookie flags
are relaxed for these tests only, and the live server's own file servers are
moved out of the way. Everything else is the real settings, including the
Cloudflare token check (every request carries a made-up token) and the page
security rules.
"""

import json
import os
import threading

from django.core.exceptions import ImproperlyConfigured
from django.core.servers.basehttp import ThreadedWSGIServer
from django.test import Client, LiveServerTestCase, override_settings, tag
from django.test.testcases import LiveServerThread
from django.utils import timezone

from appkit.access.services import SESSION_END_KEY, SESSION_LENGTH
from appkit.core.identity import identity
from appkit.testing.cloudflare import MADE_UP_EMAIL, TOKEN_HEADER, make_token
from appkit.testing.people import require_testing

# Refused at import outside a test run (BR7.3).
require_testing()

BROWSER_SETTING = f"{identity().env_prefix}TEST_BROWSER"
BROWSERS = ("firefox", "chromium")
ASYNC_SETTING = "DJANGO_ALLOW_ASYNC_UNSAFE"
# The phone copy's storage keys, as the shared phone script names them.
STORAGE_ITEM = f"{identity().phone_key_prefix}-unsaved-entry"
TAB_ITEM = f"{identity().phone_key_prefix}-tab"
# A phone-sized window, for a test that wants one.
PHONE = {"width": 390, "height": 844}
# The narrowest phone the screens must fit (NFR11.2).
NARROW_PHONE = {"width": 320, "height": 640}
# Long enough for a slow test machine, short enough that a hang fails the test.
WAIT_MS = 20_000


class OneAtATimeServer(ThreadedWSGIServer):
    """The live server, letting the app answer one request at a time.

    The test database's server threads share one SQLite connection. A browser
    loads a page's style sheet and scripts in parallel, and with several threads
    one request's transaction could end another's, losing a just-saved session
    now and then. Connections are still accepted in parallel, so an idle browser
    connection can't block the server. An app runs separate workers with
    their own connections to a file, so this only concerns the tests.
    """

    def set_app(self, application):
        one_at_a_time = threading.Lock()

        def app(environ, start_response):
            with one_at_a_time:
                return application(environ, start_response)

        super().set_app(app)


class OneAtATimeServerThread(LiveServerThread):
    server_class = OneAtATimeServer


def chosen_browser():
    require_testing()
    name = os.environ.get(BROWSER_SETTING, "chromium").strip().lower()
    if name not in BROWSERS:
        raise ImproperlyConfigured(f"{BROWSER_SETTING} must be one of {', '.join(BROWSERS)}.")
    return name


@tag("browser")
# The live server puts Django's static and media file servers in front of the app.
# The app has neither, so give them addresses no page uses, or they'd take over
# every request.
@override_settings(
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    STATIC_URL="/test-only-static-unused/",
    MEDIA_URL="/test-only-media-unused/",
)
class BrowserTestCase(LiveServerTestCase):
    server_thread_class = OneAtATimeServerThread

    @classmethod
    def setUpClass(cls):
        require_testing()
        cls._async_before = os.environ.get(ASYNC_SETTING)
        os.environ[ASYNC_SETTING] = "true"
        super().setUpClass()
        from playwright.sync_api import sync_playwright

        cls.browser_name = chosen_browser()
        cls.playwright = sync_playwright().start()
        try:
            cls.browser = getattr(cls.playwright, cls.browser_name).launch()
        except Exception:
            # Stop Playwright's loop, or every later class fails for the wrong reason.
            cls.playwright.stop()
            super().tearDownClass()
            cls._put_back_async_setting()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        super().tearDownClass()
        cls._put_back_async_setting()

    @classmethod
    def _put_back_async_setting(cls):
        if cls._async_before is None:
            os.environ.pop(ASYNC_SETTING, None)
        else:
            os.environ[ASYNC_SETTING] = cls._async_before

    def setUp(self):
        self.context = self.new_context()
        self.page = self.context.new_page()
        self.page.set_default_timeout(WAIT_MS)

    def tearDown(self):
        self.context.close()

    def new_context(self, email=MADE_UP_EMAIL, **options):
        """A fresh browser, as if arriving through Cloudflare Access as `email`
        (by default the made-up email). Pass `viewport=PHONE` for a phone-sized one."""
        headers = {TOKEN_HEADER: make_token(email=email)}
        return self.browser.new_context(extra_http_headers=headers, **options)

    def url(self, address):
        return f"{self.live_server_url}{address}"

    def sign_in_as(self, account, context=None):
        """A made-up account gets a session the way the tests' client does. The
        browser then arrives through Cloudflare as that account's made-up email,
        so the app takes it to be that person."""
        client = Client()
        client.force_login(account)
        session = client.session
        session[SESSION_END_KEY] = (timezone.now() + SESSION_LENGTH).isoformat()
        session.save()
        context = context or self.context
        context.set_extra_http_headers({TOKEN_HEADER: make_token(email=account.email)})
        cookie = {"name": "sessionid", "value": session.session_key, "url": self.live_server_url}
        context.add_cookies([cookie])

    # The phone copy ---------------------------------------------------------

    def stored_items(self, page=None):
        """Everything the app has stored in this browser's local storage."""
        return (page or self.page).evaluate(
            "() => Object.fromEntries(Object.entries(window.localStorage))"
        )

    def stored_copy(self, page=None):
        text = self.stored_items(page).get(STORAGE_ITEM)
        return json.loads(text) if text else None


class PhoneBrowserTestCase(BrowserTestCase):
    """Contract C7: the base for the one phone-sized browser test. Every page opens in a
    phone-sized window (`viewport`, default 390 by 844; set `viewport = NARROW_PHONE`
    for the narrowest phone)."""

    viewport = PHONE

    def setUp(self):
        self.context = self.new_context(viewport=self.viewport)
        self.page = self.context.new_page()
        self.page.set_default_timeout(WAIT_MS)
