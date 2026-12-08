"""LockGate: whether each signed-in session is unlocked, and the request check.

Owns the SessionLockState record (appkit/access/models.py). The server enforces only
the 2-minute away rule (plan decision, replacing ADR-010's tab marker): a
session is unlocked when its row says so and its last page or data request was
within AWAY_LIMIT. The check and the refresh are one atomic UPDATE (ADR-002).

LockGateMiddleware is default-deny (ADR-007). It runs after the Cloudflare
check, the session end and the sign-in check, so it never weakens them. For a
signed-in person with a passcode, every view is refused while the session is
locked, unless the view is public (served to signed-out visitors anyway) or
marked with `lock_not_required`. Refused pages go to the passcode screen;
script requests get 423 and a short "locked" body, with no journal text (FR2.8).
"""

import functools
import logging
from datetime import timedelta
from urllib.parse import urlencode

from django.db import DatabaseError, IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from appkit.access import passcode as passcode_lock
from appkit.access.middleware import is_open_page
from appkit.access.models import SessionLockState
from appkit.access.pages import PASSCODE_PAGE, SCRIPT_HEADER
from appkit.access.services import SESSION_LENGTH
from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("access"))

# More than this since the session's last page or data request locks it (FR2.1, FR2.7).
AWAY_LIMIT = timedelta(minutes=2)
# A password re-check proves itself once, within this window (FR3.3a). Changeable.
RECHECK_WINDOW = timedelta(minutes=5)
# Rows idle longer than a session can live are removed when someone unlocks.
ROW_LIFETIME = SESSION_LENGTH

LOCKED_STATUS = 423
# Where a locked session is sent: the shared passcode page (appkit/access/pages.py).
PASSCODE_SCREEN = PASSCODE_PAGE


def lock_not_required(view):
    """Mark a view as allowed while the session is locked (ADR-007's exempt list).

    Only for views that return no journal data: the passcode and re-check
    screens, the idle check, and the pages' own script files.
    """

    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        return view(*args, **kwargs)

    wrapped.lock_not_required = True
    return wrapped


def is_exempt(view_func):
    """Public views are served to signed-out visitors anyway, so they hold no
    journal data; the rest must be marked one by one."""
    return getattr(view_func, "lock_not_required", False) or not getattr(
        view_func, "login_required", True
    )


# The lock state -------------------------------------------------------------------


def mark_unlocked(session_key, account):
    """A right passcode, a password sign-in, or a new passcode unlocks this session only
    (FR2.3, FR4.2, FR4.5). Old rows are tidied at the same time."""
    now = timezone.now()
    _upsert(session_key, account, unlocked_at=now, last_request_at=now)
    remove_old_rows(now)


def touch_if_unlocked(session_key, now=None):
    """Allow one page or data request: refresh the last-request time only if the session
    is unlocked and its last request was within AWAY_LIMIT. Returns whether it was."""
    now = now or timezone.now()
    changed = SessionLockState.objects.filter(
        session_key=session_key,
        unlocked_at__isnull=False,
        last_request_at__gt=now - AWAY_LIMIT,
    ).update(last_request_at=now)
    return changed == 1


def is_unlocked(session_key, now=None):
    """The same rule as `touch_if_unlocked`, without refreshing (the idle check, ADR-004)."""
    now = now or timezone.now()
    return SessionLockState.objects.filter(
        session_key=session_key,
        unlocked_at__isnull=False,
        last_request_at__gt=now - AWAY_LIMIT,
    ).exists()


def record_recheck(session_key, account):
    """Remember a fresh password re-check for this session, creating its row if missing.
    It doesn't unlock the session."""
    now = timezone.now()
    updated = SessionLockState.objects.filter(session_key=session_key).update(rechecked_at=now)
    if not updated:
        _upsert(session_key, account, unlocked_at=None, last_request_at=now, rechecked_at=now)


def has_recent_recheck(session_key, now=None):
    now = now or timezone.now()
    return SessionLockState.objects.filter(
        session_key=session_key, rechecked_at__gt=now - RECHECK_WINDOW
    ).exists()


def consume_recheck(session_key, now=None):
    """Use up the re-check: true once, within RECHECK_WINDOW, in one atomic update."""
    now = now or timezone.now()
    used = SessionLockState.objects.filter(
        session_key=session_key, rechecked_at__gt=now - RECHECK_WINDOW
    ).update(rechecked_at=None)
    return used == 1


def forget_session(session_key):
    """Sign-out drops the unlocked state (FR4.6)."""
    if session_key:
        SessionLockState.objects.filter(session_key=session_key).delete()


def forget_account(account_id):
    """Turning the passcode off removes the person's lock rows."""
    SessionLockState.objects.filter(account_id=account_id).delete()


def remove_old_rows(now=None):
    now = now or timezone.now()
    SessionLockState.objects.filter(last_request_at__lt=now - ROW_LIFETIME).delete()


def _upsert(session_key, account, **values):
    updated = SessionLockState.objects.filter(session_key=session_key).update(**values)
    if updated:
        return
    try:
        with transaction.atomic():
            SessionLockState.objects.create(session_key=session_key, account=account, **values)
    except IntegrityError:
        # A parallel request created it first: write the same values over it.
        SessionLockState.objects.filter(session_key=session_key).update(**values)


# The request check ----------------------------------------------------------------


def is_session_open(request):
    """Whether this signed-in request may reach journal data. Refreshes the clock."""
    if not passcode_lock.has_passcode(request.user.pk):
        return True  # FR1.2: no passcode, no lock
    return touch_if_unlocked(request.session.session_key)


class LockGateMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        # Pages on Access's shared open list hold no journal data (security-design.md).
        if not request.user.is_authenticated or is_exempt(view_func) or is_open_page(request):
            return None
        try:
            if is_session_open(request):
                return None
        except DatabaseError:
            # Can't tell: stay locked (FR8.1).
            logger.error("lock_check_failed")
        return locked_response(request)


def locked_response(request):
    if request.headers.get(SCRIPT_HEADER) == "1":
        return JsonResponse({"result": "locked"}, status=LOCKED_STATUS)
    address = reverse(PASSCODE_SCREEN)
    # Only a plain page view comes back after unlocking; a refused form post doesn't
    # repeat. The address holds the path only, which carries numbers, never text.
    if request.method == "GET":
        address = f"{address}?{urlencode({'next': request.path})}"
    return redirect(address)
