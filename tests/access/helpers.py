"""Made-up helpers for the shared sign-in, invite, passcode and guess-limit tests.
Nothing here comes from a real app's data: made-up people with `@example.invalid`
emails, made-up passwords, passcodes and links.

Lifted from the journal's test helpers at `6ef01aa`, gathered into one module with
import-only changes:

- `tests/u1_first_slice/helpers.py` (made-up accounts, the owner, log capture);
- `tests/mt1_first_slice/helpers.py` (a second person with a password);
- `tests/u2_secure_access/helpers.py` (the clock);
- `tests/u10_passcode_lock/helpers.py` (passcodes and locked sessions);
- `tests/mt3_per_person_limit/helpers.py` (per-person wrong-try counts);
- `tests/mt2_invite_management/helpers.py` (made-up invites).

The journal's entry helpers (`entry_fields`, `form_data`) are not lifted: the kit's
example app, `kitdemo`, takes their place.
"""

import contextlib
import io
import logging
import secrets
import uuid
from datetime import timedelta
from unittest.mock import patch

from axes.models import AccessAttempt
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory
from django.utils import timezone

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.invites import INVITE_LIFETIME, link_hash
from appkit.access.models import Account, Invite
from appkit.access.services import (
    OWNER_NAME,
    SESSION_END_KEY,
    SESSION_LENGTH,
    recheck_password,
    set_owner_password,
    sign_in,
)
from appkit.core.identity import identity
from appkit.core.logsetup import EventFormatter
from appkit.testing.cloudflare import MADE_UP_EMAIL, TOKEN_HEADER, make_token
from appkit.testing.people import TokenClient

__all__ = [
    "ALEX_PASSWORD",
    "JO_EMAIL",
    "MADE_UP_EMAIL",
    "NEW_PASSCODE",
    "NEW_PASSWORD",
    "OTHER_PASSCODE",
    "OWNER_PASSWORD",
    "PASSCODE",
    "SAM_EMAIL",
    "SAM_PASSWORD",
    "SITE_HOST",
    "SITE_ORIGIN",
    "TOKEN_HEADER",
    "WRONG",
    "WRONG_PASSCODE",
    "TokenClient",
    "captured_log_lines",
    "clock_at",
    "count_for",
    "made_up_email",
    "made_up_invite",
    "make_account",
    "make_owner",
    "make_token",
    "person_with_password",
    "signed_in_client",
]

OWNER_PASSWORD = "made-up-password-1"
NEW_PASSWORD = "made-up-password-2"
# The kit's test project's made-up site address (kitproject/test_settings.py).
SITE_HOST = "kittest.example.invalid"
SITE_ORIGIN = f"https://{SITE_HOST}"
PAGE_CODE = "<script>alert(1)</script>"

SAM_EMAIL = "made-up-sam@example.invalid"
SAM_PASSWORD = "made-up-sam-password-7"
ALEX_PASSWORD = "made-up-alex-password-8"
JO_EMAIL = "made-up-jo@example.invalid"
OWNER_EMAIL = MADE_UP_EMAIL
WRONG = "made-up-wrong-guess"
WAIT_SENTENCE = "Too many tries for this account. Wait a few minutes."
OLD_SENTENCE = "Too many tries. Please wait 15 minutes and try again."

PASSCODE = "246810"
OTHER_PASSCODE = "135791"
WRONG_PASSCODE = "000000"
NEW_PASSCODE = "112358"

CLOCK_TARGETS = (
    "django.utils.timezone.now",
    "axes.handlers.proxy.now",
    "axes.attempts.now",
)


# Accounts --------------------------------------------------------------------


def made_up_email(name):
    """A made-up email for a made-up account: `<name>@example.invalid`."""
    return f"{name}@example.invalid"


def make_account(name="made-up-alex", email=None):
    """Create a made-up account that nobody can sign in to with a password. It gets
    a made-up email, so a device arriving with that email is taken to be it."""
    account = Account(
        internal_name=name,
        email=made_up_email(name) if email is None else email,
        password_changed_at=timezone.now(),
    )
    account.set_unusable_password()
    account.save()
    return account


def make_owner(password=OWNER_PASSWORD):
    """Create the owner account the normal way, through the password service, then
    give it the owner mark and the made-up email every test device arrives with by
    default."""
    set_owner_password(password)
    Account.objects.filter(internal_name=OWNER_NAME).update(email=MADE_UP_EMAIL, is_owner=True)
    return Account.objects.get(internal_name=OWNER_NAME)


def person_with_password(name="made-up-sam", password=SAM_PASSWORD):
    """A made-up second person with their own password, as an invite would leave them."""
    account = make_account(name)
    account.set_password(password)
    account.save()
    return account


def make_sam():
    return person_with_password("made-up-sam", SAM_PASSWORD)


def make_alex():
    return person_with_password("made-up-alex", ALEX_PASSWORD)


def missing_account_id():
    """An account id that belongs to nobody."""
    return uuid.uuid4()


def accounts_up_to(total):
    """Made-up accounts until there are `total` accounts, the owner included."""
    for number in range(total - Account.objects.count()):
        make_account(f"made-up-person-{number}")


# Devices ---------------------------------------------------------------------


def signed_in_client(account):
    """A device arriving through Cloudflare as `account`'s email, signed in to it."""
    client = TokenClient(email=account.email)
    client.force_login(account)
    session = client.session
    session[SESSION_END_KEY] = (timezone.now() + SESSION_LENGTH).isoformat()
    session.save()
    return client


def owner_signed_in_client(client=None):
    """The owner's device, signed in with the password (so its session starts unlocked)."""
    client = client or TokenClient()
    client.post("/sign-in", {"password": OWNER_PASSWORD})
    return client


def signed_in_as(account, client=None):
    """A made-up person's device, signed in directly, with the session's fixed end."""
    client = client or TokenClient()
    client.force_login(account)
    session = client.session
    session[SESSION_END_KEY] = (timezone.now() + SESSION_LENGTH).isoformat()
    session.save()
    return client


def session_key(client):
    return client.session.session_key


def unlock(client, account):
    lockgate.mark_unlocked(session_key(client), account)


def owner_with_passcode(code=PASSCODE):
    owner = make_owner()
    passcode_lock.set_passcode(owner, code, code)
    return owner


# The clock -------------------------------------------------------------------


@contextlib.contextmanager
def clock_at(moment):
    """Move the app's and django-axes's clock to `moment`, without waiting."""
    with contextlib.ExitStack() as stack:
        for target in CLOCK_TARGETS:
            stack.enter_context(patch(target, return_value=moment))
        yield moment


def minutes_from(start, minutes):
    return start + timedelta(minutes=minutes)


def now():
    return timezone.now()


def later(minutes=0, seconds=0):
    return timezone.now() + timedelta(minutes=minutes, seconds=seconds)


# Wrong-try counting ----------------------------------------------------------


def sign_in_request(account):
    """A sign-in request as the who-is-this check leaves it: Cloudflare's checked
    email found `account`, nobody is signed in yet, and a real (empty) session."""
    request = RequestFactory().post("/sign-in")
    request.checked_account = account
    request.checked_email = account.email
    request.session = SessionStore()
    return request


def recheck_request(account):
    """A passcode re-check request from `account`'s signed-in device."""
    request = RequestFactory().post("/passcode/forgot")
    request.user = account
    request.session = SessionStore()
    return request


def try_sign_in(account, password):
    return sign_in(sign_in_request(account), password)


def try_recheck(account, password):
    return recheck_password(recheck_request(account), password)


def count_for(account):
    """The stored wrong-try count for `account`, or 0 when nothing is stored."""
    attempt = AccessAttempt.objects.filter(username=account.get_username()).first()
    return 0 if attempt is None else attempt.failures_since_start


# Invites ---------------------------------------------------------------------


def made_up_invite(email, created_at=None, *, expired=False, used=False, replaced=False):
    """Store an invite for `email` directly, as the database would hold it, and
    return its made-up link. `created_at` defaults to now."""
    created_at = created_at or timezone.now()
    expires_at = created_at + INVITE_LIFETIME
    if expired:
        created_at = min(created_at, timezone.now() - INVITE_LIFETIME - timedelta(minutes=1))
        expires_at = created_at + INVITE_LIFETIME
    link = secrets.token_urlsafe(32)
    Invite.objects.create(
        email=email,
        link_hash=link_hash(link),
        created_at=created_at,
        expires_at=expires_at,
        used_at=created_at if used else None,
        replaced_at=created_at if replaced else None,
    )
    return link


def expire_all(email=None):
    """Make every invite (or every invite for `email`) expired a second ago."""
    invites = Invite.objects.all() if email is None else Invite.objects.filter(email=email)
    invites.update(expires_at=timezone.now() - timedelta(seconds=1))


def request_from(email):
    """A request whose Cloudflare-checked email is `email`, as set-password sees it."""
    request = RequestFactory().post("/join/made-up")
    request.checked_email = email
    return request


# Logs ------------------------------------------------------------------------


@contextlib.contextmanager
def captured_log_lines():
    """Collect what the app's real log format would write."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(EventFormatter())
    loggers = [logging.getLogger(name) for name in (identity().log_prefix, "django")]
    for logger in loggers:
        logger.addHandler(handler)
    try:
        yield stream
    finally:
        for logger in loggers:
            logger.removeHandler(handler)


def log_text(stream):
    return stream.getvalue()
