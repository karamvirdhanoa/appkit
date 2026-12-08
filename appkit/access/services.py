"""Signing in, signing out and setting the password, using Django's own tools only.

The wrong-password limit comes from django-axes (see appkit/access/guess_limit.py).
"""

import enum
import logging
from datetime import datetime, timedelta

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone

from appkit.access.guess_limit import clear_wait, is_locked
from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("access"))

OWNER_NAME = "owner"
SESSION_END_KEY = "session_ends_at"
SESSION_LENGTH = timedelta(days=7)
ACCOUNT_SESSION_KEY = "_auth_user_id"


class SignInResult(enum.Enum):
    SIGNED_IN = "signed_in"
    WRONG_PASSWORD = "wrong_password"  # noqa: S105 - a result name, not a password
    LOCKED = "locked"

    def __bool__(self):
        return self is SignInResult.SIGNED_IN


def sign_in(request, password):
    """Start a session for the checked email's account if the password matches and
    no wait is running (BR1.6, NFR2.7).

    The account is the one the who-is-this check found for Cloudflare's checked
    email (`request.checked_account`), never a form value (NFR2.2). Every try
    counts against that account's hidden internal name only. With no account,
    nothing is counted. During a wait the password isn't checked and nothing is
    recorded (BR8.1, BR8.3). The result is true only when a session started.

    One try is one locked step (U3, NFR2.4, NFR2.5): the wait check, the password
    check with its count, and the sign-in itself run inside one block, opened
    before the wait check. Running outermost, the block takes SQLite's write lock
    as it opens (IMMEDIATE mode), so a second try for anyone waits and then sees
    the count this one committed: no more than 5 wrong passwords are ever checked
    for one person. A database error rolls the whole try back (NFR7.2).
    """
    checked = getattr(request, "checked_account", None)
    if checked is None:
        logger.warning("sign_in_failed_no_account")
        return SignInResult.WRONG_PASSWORD
    name = checked.get_username()
    with transaction.atomic():
        if is_locked(request, name):
            logger.info("sign_in_refused_waiting")
            return SignInResult.LOCKED

        account = authenticate(request, username=name, password=password)
        if account is None or account.pk != checked.pk:
            if getattr(request, "axes_locked_out", False):
                return SignInResult.LOCKED
            _log_failed_sign_in(checked)
            return SignInResult.WRONG_PASSWORD

        # django-axes clears this account's count on sign-in, inside this block (NFR2.6).
        login(request, account)
        request.session[SESSION_END_KEY] = (timezone.now() + SESSION_LENGTH).isoformat()
        request.session.clear_expired()
    logger.info("sign_in_succeeded")
    return SignInResult.SIGNED_IN


def account_for_email(email):
    """The account whose email is `email`, or None (C3). One database lookup
    (NFR6.1). A blank email never matches, so a blank-email account can never be
    signed into (C2)."""
    email = (email or "").strip().lower()
    if not email:
        return None
    return get_user_model().objects.filter(email=email).first()


def recheck_password(request, password):
    """Check the signed-in person's password again, for the passcode lock (FR3.3a, ADR-008).

    It goes through the same counted path as sign-in: django-axes's backend via
    `authenticate(request, ...)` and the same wait check, so a wrong try counts
    toward the password limit and a running wait refuses it. It doesn't log in
    again and doesn't change the session. Tries count against the signed-in
    account's own hidden name only, as sign-in's do (NFR2.7).

    Like sign-in, the try is one locked step opened before the wait check (U3,
    NFR2.4). A right password clears this account's count, and only this
    account's, inside the same block, so both stand or neither does (NFR2.6,
    NFR7.3).
    """
    account = request.user
    if not account.is_authenticated:
        return SignInResult.WRONG_PASSWORD
    name = account.get_username()
    with transaction.atomic():
        if is_locked(request, name):
            logger.info("recheck_refused_waiting")
            return SignInResult.LOCKED
        checked = authenticate(request, username=name, password=password)
        if checked is None or checked.pk != account.pk:
            if getattr(request, "axes_locked_out", False):
                return SignInResult.LOCKED
            logger.info("recheck_failed")
            return SignInResult.WRONG_PASSWORD
        clear_wait(name)
    logger.info("recheck_succeeded")
    return SignInResult.SIGNED_IN


def _log_failed_sign_in(account):
    if not account.has_usable_password():
        logger.warning("sign_in_failed_no_password_set")
    else:
        logger.info("sign_in_failed")


def sign_out(request):
    """End this device's session only (BR7.1). Safe to call with no session."""
    was_signed_in = request.user.is_authenticated
    logout(request)
    if was_signed_in:
        logger.info("signed_out")


def has_session_ended(session):
    """Return whether the session's fixed end has passed. No end time means ended."""
    ends_at = session.get(SESSION_END_KEY)
    if not ends_at:
        return True
    return timezone.now() >= datetime.fromisoformat(ends_at)


def set_owner_password(new_password):
    """Set the owner's password, end the owner's sessions and clear the owner's
    wait, all or nothing.

    The owner is the account with the owner mark, or, before the link command
    (U6) has run, the one with the hidden name "owner". The first time, it is
    created with that name and the mark. Raises Django's ValidationError,
    changing nothing, if the password is too short or too common. Clearing the
    wait means you can always get back in from the laptop (BR8.5); other people's
    sessions and waits are left alone.
    """
    validate_password(new_password)
    with transaction.atomic():
        now = timezone.now()
        account = _owner_account() or get_user_model()(
            internal_name=OWNER_NAME, is_owner=True, password_changed_at=now
        )
        account.set_password(new_password)
        account.password_changed_at = now
        account.save()
        _end_sessions(account)
        clear_wait(account.get_username())
    return account


def _owner_account():
    accounts = get_user_model().objects
    return (
        accounts.filter(is_owner=True).first() or accounts.filter(internal_name=OWNER_NAME).first()
    )


def end_sessions(account):
    """Remove every session of this account, and only this account (C3)."""
    _end_sessions(account)


def _end_sessions(account):
    """Remove the account's sessions. Reading each is fine for a handful of rows."""
    account_id = account._meta.pk.value_to_string(account)
    for session in Session.objects.all():
        if session.get_decoded().get(ACCOUNT_SESSION_KEY) == account_id:
            session.delete()
