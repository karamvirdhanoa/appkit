"""The shared page names: which pages pass the shared checks without an account or
a session, which are the owner's only, where the passcode screen and the home page
are, and the page-script header (FR1.4, BR3.1 to BR3.8, BR4.1, ADR-010).

The kit's own lists are fixed here. An app adds its own pages through the
`APPKIT_*` settings and can only add: no setting removes a kit page or switches a
check off (BR3.5). Every check reads the same worked-out lists, so they can't
drift apart (BR3.1).
"""

import functools

from django.conf import settings
from django.urls import URLResolver, get_resolver

from appkit.core.identity import identity

# The phone script marks the requests it sends itself; it gets a reply word, not a
# page. Its name comes from the identity file's `script_header`; every check reads
# it from here (BR4.1, U2's BR1.4).
SCRIPT_HEADER = identity().script_header

# Pages that pass the who-is-this, sign-in and passcode checks without an account
# or a session (security-design.md). None holds journal data.
KIT_OPEN_PAGES = frozenset(
    {
        "set-password",  # the invite link's page; it does its own email match
        "dev-email-check",  # development mode only; signs nobody in
        # The static files the signed-out pages need: the style sheet, the phone
        # script, the icons and the home-screen manifest.
        "app-css",
        "phone-copy-script",
        "icon-svg",
        "icon-png",
        "manifest",
    }
)
# Pages only the owner mark may see; to everyone else they don't exist (BR2.1).
KIT_OWNER_ONLY_PAGES = frozenset({"invite", "invite-new-link"})
# Where a locked session is sent (ADR-007).
PASSCODE_PAGE = "passcode"
# Routed in development mode only, so the start-up check skips them on the laptop.
DEVELOPMENT_ONLY_PAGES = frozenset({"dev-email-check"})

EXTRA_OPEN_PAGES = "APPKIT_EXTRA_OPEN_PAGES"
EXTRA_OWNER_ONLY_PAGES = "APPKIT_EXTRA_OWNER_ONLY_PAGES"
HOME_PAGE = "APPKIT_HOME_PAGE"
MENU_ITEMS = "APPKIT_MENU_ITEMS"
NO_ACCOUNT_TEMPLATE = "APPKIT_NO_ACCOUNT_TEMPLATE"
SIGNED_OUT_SCRIPTS = "APPKIT_SIGNED_OUT_SCRIPTS"
MENU_ITEM_KEYS = ("route", "label", "test_id")
# The kit's general page for a checked email with no account (contract C2).
DEFAULT_NO_ACCOUNT_TEMPLATE = "web/no_account.html"


def _names(setting):
    """A list setting as page names. Missing or empty gives none; a single name
    written without a list still counts as one name, never as its letters."""
    value = getattr(settings, setting, None) or ()
    if isinstance(value, str):
        value = (value,)
    return tuple(str(name) for name in value)


@functools.cache
def open_pages():
    """The kit's open pages plus the app's extras, worked out once per process (NFR4.1)."""
    return KIT_OPEN_PAGES | frozenset(_names(EXTRA_OPEN_PAGES))


@functools.cache
def owner_only_pages():
    """The kit's owner-only pages plus the app's extras, worked out once per process."""
    return KIT_OWNER_ONLY_PAGES | frozenset(_names(EXTRA_OWNER_ONLY_PAGES))


def forget_page_lists():
    """Work the lists out again on next use. For tests that change the settings."""
    open_pages.cache_clear()
    owner_only_pages.cache_clear()


def home_page():
    """The app's home page route name (BR3.7)."""
    return str(getattr(settings, HOME_PAGE, "") or "")


def no_account_template():
    """The page a person with no account sees (BR3.7): the app's own if it names one,
    otherwise the kit's general page (contract C2's default)."""
    return str(getattr(settings, NO_ACCOUNT_TEMPLATE, "") or DEFAULT_NO_ACCOUNT_TEMPLATE)


def menu_items():
    """The app's own menu items, in order, drawn before the kit's (BR1.6)."""
    return list(getattr(settings, MENU_ITEMS, None) or ())


def signed_out_scripts():
    """The app's scripts the shared signed-out pages load (BR3.8)."""
    return list(_names(SIGNED_OUT_SCRIPTS))


# The start-up check (BR3.6, BR3.8) --------------------------------------------------


def _route_names(urlconf=None):
    found = set()

    def walk(patterns):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns)
            elif pattern.name:
                found.add(pattern.name)

    walk(get_resolver(urlconf).url_patterns)
    return found


def _menu_problems(known):
    problems = []
    for position, item in enumerate(menu_items()):
        if not isinstance(item, dict) or any(not item.get(key) for key in MENU_ITEM_KEYS):
            problems.append(f"{MENU_ITEMS}: item {position + 1} needs a route, label and test_id")
        elif item["route"] not in known:
            problems.append(f"{MENU_ITEMS}: unknown page name {item['route']!r}")
    return problems


def check_page_names(urlconf=None):
    """Every listed page name, the home page, every menu route and every signed-out
    script, resolved against the address list for this run mode. Returns one line
    per bad entry, naming it; an empty list means all are known.

    The kit's development-only pages are skipped outside development mode, where
    they are deliberately absent. An app's own names are always checked.
    """
    known = _route_names(urlconf)
    skipped = frozenset() if settings.IS_DEVELOPMENT else DEVELOPMENT_ONLY_PAGES
    problems = []
    lists = (
        ("open pages", KIT_OPEN_PAGES, ()),
        (EXTRA_OPEN_PAGES, (), _names(EXTRA_OPEN_PAGES)),
        ("owner-only pages", KIT_OWNER_ONLY_PAGES, ()),
        (EXTRA_OWNER_ONLY_PAGES, (), _names(EXTRA_OWNER_ONLY_PAGES)),
    )
    for label, kit_names, app_names in lists:
        for name in sorted(kit_names):
            if name not in known and name not in skipped:
                problems.append(f"{label}: unknown page name {name!r}")
        problems += [f"{label}: unknown page name {n!r}" for n in app_names if n not in known]
    if PASSCODE_PAGE not in known:
        problems.append(f"passcode page: unknown page name {PASSCODE_PAGE!r}")
    if home_page() not in known:
        problems.append(f"{HOME_PAGE}: unknown page name {home_page()!r}")
    problems += _menu_problems(known)
    # Read from the settings again, not the kept list, so the check sees what is set now.
    open_now = KIT_OPEN_PAGES | frozenset(_names(EXTRA_OPEN_PAGES))
    for name in signed_out_scripts():
        if name not in known:
            problems.append(f"{SIGNED_OUT_SCRIPTS}: unknown page name {name!r}")
        elif name not in open_now:
            problems.append(f"{SIGNED_OUT_SCRIPTS}: {name!r} is not an open page")
    return problems
