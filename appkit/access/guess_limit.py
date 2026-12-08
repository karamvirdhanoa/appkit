"""The wrong-password limit, built on django-axes (BR8.1 to BR8.6).

django-axes normally keeps the submitted form, the browser's name, the network
address and the page address with each wrong try. This handler keeps none of
them, so a stored try
holds only the account name, a count and a time (entities.md, LoginAttempt).
"""

import logging

from axes.handlers.database import AxesDatabaseHandler
from axes.handlers.proxy import AxesProxyHandler
from axes.helpers import get_credentials
from axes.utils import reset
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import QueryDict

from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("access"))


class FormFreeDatabaseHandler(AxesDatabaseHandler):
    def user_login_failed(self, sender, credentials, request=None, **kwargs):
        if request is None:
            return super().user_login_failed(sender, credentials, request, **kwargs)

        # django-axes copies these into its table. Blank them for the record only.
        # Tries count by account name alone, so the address isn't needed either.
        request.axes_ip_address = None
        request.axes_user_agent = ""
        request.axes_http_accept = ""
        request.axes_path_info = ""
        original_get, original_post = request.GET, request.POST
        request.GET, request.POST = QueryDict(), QueryDict()
        try:
            return super().user_login_failed(sender, credentials, request, **kwargs)
        finally:
            request.GET, request.POST = original_get, original_post


def account_name(request, credentials=None):
    """The name a try counts against: the signing-in account's hidden internal name
    only (NFR2.7, security-design.md "Per-account counting").

    When a caller names the account (`credentials["username"]`, as sign-in, the
    password re-check, the wait check and wait clearing do), that name is used.
    Otherwise it is the account the who-is-this check already found for the
    checked email, with no second lookup. With neither, nothing is counted. It is
    never the email and never a form value: the sign-in form asks only for the
    password.
    """
    named = _named_account(credentials)
    if named:
        return named
    account = getattr(request, "checked_account", None)
    return None if account is None else account.get_username()


def _named_account(credentials):
    """The account name a caller passed: `username` from `authenticate(...)`, or the
    account's name field from django-axes's own wait checks (`get_credentials`)."""
    if not credentials:
        return None
    for key in ("username", get_user_model().USERNAME_FIELD):
        if credentials.get(key):
            return credentials[key]
    return None


def is_locked(request, account_name):
    """Return whether the account's wait is running, without counting anything."""
    return AxesProxyHandler.is_locked(request, get_credentials(account_name))


def clear_wait(account_name):
    """Forget the account's wrong tries, which also ends any wait (BR8.5)."""
    return reset(username=account_name)


def log_lockout(sender, **kwargs):
    """Log the lockout once, when the limit is reached. No name or address is logged.

    The line is written only when the try that started the wait commits (NFR3.1):
    a try rolled back after its count change started no wait, so it logs nothing.
    """
    transaction.on_commit(_write_lockout_line)


def _write_lockout_line():
    logger.warning("signin_locked")
