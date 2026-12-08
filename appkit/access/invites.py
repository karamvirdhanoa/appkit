"""Invites, the owner's people list, new links, and setting a password from a
one-time link (US1.1, US1.2, US2.1, US2.3; BR2.1-BR2.7, BR3.1-BR3.4; contract C3;
U2's BR1.1-BR1.3, BR2.1-BR2.4, BR4.1-BR4.4, NFR2.1-NFR2.6).

The owner is always recognised by the owner mark, never by email: before the
link command runs the owner's email is blank, and a blank email matches nothing.

An invite is a waiting invitation for one email, never an account. Its link holds
32 random bytes from the standard library's secure generator (256 bits, NFR2.3);
only the link's SHA-256 hash is stored, and opening a link hashes what was
presented, so a stored hash presented as a link never matches (BR2.6).

Creating an invite and saving a password are each one transaction under the
database's immediate write lock. "Used" and "replaced" are set with conditional
updates, so of two parallel saves of one link exactly one wins (NFR7.2, BR3.4).
Logs hold event names and reasons only: never an email, a link or a password
(NFR3.1, observability-design.md).
"""

import hashlib
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import DatabaseError, transaction
from django.utils import timezone

from appkit.access.guess_limit import clear_wait
from appkit.access.models import EMAIL_MAX, Invite
from appkit.access.services import end_sessions
from appkit.core.errors import StorageFailed
from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("access"))

# A link works once, for this long (default, changeable).
INVITE_LIFETIME = timedelta(hours=48)
# Accounts plus working invites (default, changeable; BR2.4).
PEOPLE_LIMIT = 10
LINK_BYTES = 32
# What token_urlsafe(32) makes: 43 URL-safe characters.
LINK_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")
NEW_PERSON_NAME_PREFIX = "person-"

# Why an invite or a new link was refused, as logged (observability-design.md).
INVALID = "invalid"
HAS_JOURNAL = "has_journal"
LINK_WAITING = "link_waiting"
LIMIT = "limit"
OWNER = "owner"
NOT_LISTED = "not_listed"

# A person's status on the owner's people list (entities.md, PersonStatus).
PASSWORD_SET = "password_set"  # noqa: S105 - a status name, not a password
STATUS_LINK_WAITING = "link_waiting"
LINK_EXPIRED = "link_expired"


class NotOwner(Exception):
    """Only the account with the owner mark may invite (BR2.1)."""


def _require_owner(owner):
    if owner is None or not getattr(owner, "is_owner", False):
        raise NotOwner


@dataclass(frozen=True)
class NewLink:
    """A waiting invite's email and its link, to be shown once and never stored."""

    email: str
    link: str


@dataclass(frozen=True)
class Refused:
    """Why no invite was made: one of INVALID, HAS_JOURNAL, LINK_WAITING, LIMIT."""

    email: str
    reason: str


class SetPasswordResult:
    SAVED = "saved"
    UNUSABLE = "unusable"


class _LinkGone(Exception):
    """The conditional "used" mark changed nothing: another save won, or it expired."""


def normalised_email(text):
    """Trimmed and lower-cased (BR1.3)."""
    return (text or "").strip().lower()


def link_hash(link):
    """The SHA-256 hash of a link, the only form of it that is stored."""
    return hashlib.sha256(link.encode("utf-8")).hexdigest()


def _working(queryset, now):
    return queryset.filter(used_at__isnull=True, replaced_at__isnull=True, expires_at__gt=now)


# Creating an invite --------------------------------------------------------------


def create_invite(owner, email):
    """Make a waiting invite for `email` and return NewLink, or Refused with a reason.

    The owner mark is checked first (NotOwner). The checks run in the order the
    rules give: a valid email (BR2.2), no journal and no waiting link for it
    (BR2.3), then the 10-person limit (BR2.4). An email whose only invites have
    expired gets a fresh link (BR2.7). Raises StorageFailed if the database
    couldn't be written; then nothing was changed.
    """
    _require_owner(owner)
    email = normalised_email(email)
    if not _is_valid_email(email):
        return _refuse(email, INVALID)
    try:
        with transaction.atomic():
            reason = _refusal_reason(email, timezone.now())
            if reason is not None:
                return _refuse(email, reason)
            link = _make_invite(email)
    except DatabaseError as error:
        logger.error("invite_failed", extra={"error_kind": type(error).__name__})
        raise StorageFailed from error
    logger.info("invite_created")
    return NewLink(email=email, link=link)


def _is_valid_email(email):
    if not email or len(email) > EMAIL_MAX:
        return False
    try:
        validate_email(email)
    except ValidationError:
        return False
    return True


def _refusal_reason(email, now):
    account = get_user_model().objects.filter(email=email).only("is_owner").first()
    if account is not None:
        # The owner's own email is never invited (NFR2.2, BR4.4).
        return OWNER if account.is_owner else HAS_JOURNAL
    if _working(Invite.objects.filter(email=email), now).exists():
        return LINK_WAITING
    if _people_count(now) >= PEOPLE_LIMIT:
        return LIMIT
    return None


def _people_count(now):
    """How many people count towards the limit, each once (NFR2.5).

    Every account counts once, by its row, so the owner counts even while their
    email is blank; then each email with a working invite and no account. A
    person with an account and a reset link counts once; an expired invite on
    its own doesn't count.
    """
    accounts = get_user_model().objects
    account_emails = accounts.exclude(email="").values("email")
    invite_only = (
        _working(Invite.objects, now)
        .exclude(email__in=account_emails)
        .values("email")
        .distinct()
        .count()
    )
    return accounts.count() + invite_only


def _make_invite(email):
    """Mark older invites for the email replaced, then store the new link's hash."""
    now = timezone.now()
    Invite.objects.filter(email=email, used_at__isnull=True, replaced_at__isnull=True).update(
        replaced_at=now
    )
    link = secrets.token_urlsafe(LINK_BYTES)
    Invite.objects.create(
        email=email, link_hash=link_hash(link), created_at=now, expires_at=now + INVITE_LIFETIME
    )
    return link


def _refuse(email, reason):
    logger.info(f"invite_refused reason={reason}")
    return Refused(email=email, reason=reason)


# The owner's people list -----------------------------------------------------------


@dataclass(frozen=True)
class Person:
    """One row of the owner's people list (entities.md, PersonStatus). Never stored.

    `time_left` is set only for a waiting link. `new_link_expired` is set only for
    someone with a password whose newest link expired unused (BR1.3).
    """

    email: str
    status: str
    newest_at: datetime
    time_left: timedelta | None = None
    new_link_expired: bool = False


def people(owner):
    """Everyone the owner has invited, newest first, by email and status only (BR1.1).

    Two queries, one for accounts and one for invites, never one per person
    (NFR6.1). Reads no journal table (NFR1.1). The owner's account, and any
    invite for the owner's email, is left out (BR4.4).
    """
    _require_owner(owner)
    now = timezone.now()
    accounts = get_user_model().objects
    owner_emails = accounts.filter(is_owner=True).exclude(email="").values("email")
    account_rows = (
        accounts.filter(is_owner=False).exclude(email="").values_list("email", "created_at")
    )
    invite_rows = (
        Invite.objects.exclude(email__in=owner_emails)
        .order_by("created_at")
        .values_list("email", "created_at", "expires_at", "used_at", "replaced_at")
    )
    created = dict(account_rows)
    invites = {}
    for email, created_at, expires_at, used_at, replaced_at in invite_rows:
        invites.setdefault(email, []).append((created_at, expires_at, used_at, replaced_at))
    rows = [
        _person(email, created.get(email), invites.get(email, []), now)
        for email in set(created) | set(invites)
    ]
    rows.sort(key=lambda person: (person.newest_at, person.email), reverse=True)
    return rows


def _person(email, account_created_at, invites, now):
    """One person's status from their account (if any) and invites, oldest first."""
    moments = [created_at for created_at, *_ in invites]
    if account_created_at is not None:
        moments.append(account_created_at)
    newest_at = max(moments)
    if account_created_at is not None:
        expired_unused = False
        if invites:
            _, expires_at, used_at, replaced_at = invites[-1]
            expired_unused = used_at is None and replaced_at is None and expires_at <= now
        return Person(email, PASSWORD_SET, newest_at, new_link_expired=expired_unused)
    for _, expires_at, used_at, replaced_at in reversed(invites):
        if used_at is None and replaced_at is None and expires_at > now:
            return Person(email, STATUS_LINK_WAITING, newest_at, time_left=expires_at - now)
    return Person(email, LINK_EXPIRED, newest_at)


# Sending a new link -----------------------------------------------------------------


def send_new_link(owner, email):
    """Send a listed person a new link, and return NewLink or Refused (US1.2, US2.3).

    The owner mark is checked first (NotOwner). Then, in one transaction under
    the immediate write lock (NFR7.2): the owner's own account is refused
    (OWNER, NFR2.2); an email with no account and no invite is refused
    (NOT_LISTED, BR2.4); an email with no account and no working invite is a
    renewal that counts like a new invite, so it's refused at the limit (LIMIT,
    NFR2.5). Otherwise every older link for the email stops working and a new
    one is made (BR2.1, BR2.2). Nothing about an existing account changes until
    a password is saved from the link (BR4.2). Raises StorageFailed if the
    database couldn't be written; then nothing was changed.
    """
    _require_owner(owner)
    email = normalised_email(email)
    if not _is_valid_email(email):
        # A blank or malformed email is never on the list, so it can't match the
        # owner's blank email before the link command runs.
        return _refuse_new_link(email, NOT_LISTED)
    try:
        with transaction.atomic():
            reason = _new_link_refusal(email, timezone.now())
            if reason is not None:
                return _refuse_new_link(email, reason)
            link = _make_invite(email)
    except DatabaseError as error:
        logger.error("new_link_failed", extra={"error_kind": type(error).__name__})
        raise StorageFailed from error
    logger.info("new_link_sent")
    return NewLink(email=email, link=link)


def _new_link_refusal(email, now):
    account = get_user_model().objects.filter(email=email).only("is_owner").first()
    if account is not None:
        # A reset link for someone with an account never adds to the count.
        return OWNER if account.is_owner else None
    invites = Invite.objects.filter(email=email)
    if not invites.exists():
        return NOT_LISTED
    if not _working(invites, now).exists() and _people_count(now) >= PEOPLE_LIMIT:
        return LIMIT
    return None


def _refuse_new_link(email, reason):
    logger.info(f"new_link_refused reason={reason}")
    return Refused(email=email, reason=reason)


# Opening a link and setting a password -------------------------------------------


def invite_for_link(link, checked_email):
    """The working invite this link opens for this checked email, or None.

    One answer for expired, used, replaced, unknown, badly shaped, or made for a
    different email (FR3.4), so nobody learns who else was invited.
    """
    if not isinstance(link, str) or not LINK_SHAPE.fullmatch(link):
        return None
    invite = Invite.objects.filter(link_hash=link_hash(link)).first()
    if invite is None or not invite.works():
        return None
    if invite.email != normalised_email(checked_email):
        return None
    return invite


def set_password_from_link(request, link, password):
    """Save a password from a link, all or nothing (BR3.3), and return SAVED or UNUSABLE.

    Raises Django's ValidationError, changing nothing, if the password breaks the
    app's rules (at least 12 characters, not too common; BR3.2). In one
    transaction: mark the invite used only if it still works, create the account
    (or change an existing person's password), end that account's other
    sessions and clear its wrong-password wait only. Raises StorageFailed if the
    database couldn't be written; then nothing was saved.
    """
    invite = invite_for_link(link, getattr(request, "checked_email", ""))
    if invite is None:
        logger.info("link_unusable")
        return SetPasswordResult.UNUSABLE
    validate_password(password)
    try:
        with transaction.atomic():
            _mark_used(invite)
            account = _account_with_password(invite.email, password)
            end_sessions(account)
            clear_wait(account.get_username())
    except _LinkGone:
        logger.info("link_unusable")
        return SetPasswordResult.UNUSABLE
    except DatabaseError as error:
        logger.error("password_set_failed", extra={"error_kind": type(error).__name__})
        raise StorageFailed from error
    logger.info("password_set_from_link")
    return SetPasswordResult.SAVED


def _mark_used(invite):
    now = timezone.now()
    marked = _working(Invite.objects.filter(pk=invite.pk), now).update(used_at=now)
    if marked != 1:
        raise _LinkGone


def _account_with_password(email, password):
    """The account for the email, created with a random hidden name if it's new."""
    accounts = get_user_model().objects
    now = timezone.now()
    account = accounts.filter(email=email).first()
    if account is None:
        account = accounts.model(
            internal_name=NEW_PERSON_NAME_PREFIX + secrets.token_hex(16),
            email=email,
            password_changed_at=now,
        )
    account.set_password(password)
    account.password_changed_at = now
    account.save()
    return account
