"""Request checks owned by Access: Cloudflare's token (BR5.1, BR1.1-BR1.3), who is
this (BR1.5, security-design.md step 3) and the session end (BR1.4).

The request chain's order is fixed in settings: Cloudflare check, session,
authentication, who-is-this, session end, sign-in required, passcode gate.
"""

import logging

import jwt
from django.conf import settings
from django.contrib.auth import logout
from django.db import DatabaseError
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render

from appkit.access.cloudflare import KeyFile, KeysUnusable
from appkit.access.pages import SCRIPT_HEADER, no_account_template, open_pages
from appkit.access.services import ACCOUNT_SESSION_KEY, account_for_email, has_session_ended
from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("access"))

TOKEN_HEADER = "Cf-Access-Jwt-Assertion"  # noqa: S105 - a header name, not a secret
ALLOWED_ALGORITHMS = ["RS256"]
REQUIRED_CLAIMS = ["exp", "iat", "aud", "iss"]
EMAIL_CLAIM = "email"
SIGNED_OUT_STATUS = 401
# The one-time "previous person was signed out" mark a switch leaves in the new,
# empty session. It holds no account, name or email (BR1.2).
PREVIOUS_PERSON_KEY = "previous_person_signed_out"


def is_open_page(request):
    """Whether this request is for a page on the shared open list (by route name,
    which `process_view` always has). The who-is-this, sign-in and passcode checks
    all read the same worked-out list (appkit/access/pages.py), so they can't drift
    apart."""
    match = getattr(request, "resolver_match", None)
    return match is not None and match.url_name in open_pages()


# Allows for a small difference between Cloudflare's clock and the laptop's.
CLOCK_ALLOWANCE_SECONDS = 60

# Error kind to the reason that's logged. Anything else is logged as bad_token.
REFUSAL_REASONS = [
    (jwt.ExpiredSignatureError, "expired"),
    (jwt.ImmatureSignatureError, "not_yet_valid"),
    (jwt.InvalidAudienceError, "wrong_audience"),
    (jwt.InvalidIssuerError, "wrong_issuer"),
    (jwt.InvalidSignatureError, "bad_signature"),
    (jwt.InvalidAlgorithmError, "wrong_algorithm"),
    (jwt.MissingRequiredClaimError, "missing_claim"),
]


class TokenRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def refused():
    """A plain refusal with nothing of the app in it."""
    return HttpResponseForbidden("Forbidden", content_type="text/plain; charset=utf-8")


class CloudflareTokenMiddleware:
    """Every request, in every run mode, must carry a valid Cloudflare Access token
    with an email in it (BR1.1, BR1.2, NFR2.1). There is no development skip.

    It adds to the app's own login and never replaces it (BR5.2). The checked
    email, trimmed and lower-cased, goes on the request as `checked_email` (C4);
    nothing after this reads the email from anywhere else.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.key_file = KeyFile(settings.CF_KEYS_FILE)
        self.audience = settings.CF_ACCESS_AUD
        self.issuer = f"https://{settings.CF_TEAM_DOMAIN}"

    def __call__(self, request):
        try:
            request.checked_email = self.check(request.headers.get(TOKEN_HEADER, ""))
        except KeysUnusable as problem:
            logger.error(f"keys_unusable reason={problem.reason}")
            return refused()
        except TokenRefused as problem:
            logger.warning(f"token_refused reason={problem.reason}")
            return refused()
        return self.get_response(request)

    def check(self, token):
        """Return the token's email, trimmed and lower-cased (BR1.3). Raise
        TokenRefused or KeysUnusable unless the token passes every check."""
        if not token:
            raise TokenRefused("missing")
        key = self.key_for(token)
        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=ALLOWED_ALGORITHMS,
                audience=self.audience,
                issuer=self.issuer,
                leeway=CLOCK_ALLOWANCE_SECONDS,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.InvalidTokenError as error:
            raise TokenRefused(_reason_for(error)) from error
        email = claims.get(EMAIL_CLAIM)
        if not isinstance(email, str) or not email.strip():
            raise TokenRefused("no_email")
        return email.strip().lower()

    def key_for(self, token):
        """Find the key named by the token's key id. The token's own settings are never used."""
        try:
            key_id = jwt.get_unverified_header(token).get("kid")
        except jwt.InvalidTokenError as error:
            raise TokenRefused("bad_token") from error
        keys = self.key_file.current().keys
        if not isinstance(key_id, str) or key_id not in keys:
            raise TokenRefused("unknown_key")
        return keys[key_id]


def _reason_for(error):
    for kind, reason in REFUSAL_REASONS:
        if isinstance(error, kind):
            return reason
    return "bad_token"


class WhoIsThisMiddleware:
    """Finds the account for the checked email, with one lookup (NFR6.1), and puts
    it on the request as `checked_account` (or None).

    - The "same person?" check (BR1.1-BR1.4, contract C4): a session for a
      different account than the checked email is ended here, with its passcode
      lock state, before the session-end, sign-in and passcode checks. The
      request then goes on with no one signed in, as `person_switched`.
    - With no account (or only a blank-email one), only the pages on the shared
      open list are reachable. Everything else shows the no-account page and
      starts no session (BR1.5); a save from the phone script gets the existing
      401 reply word instead.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        email = getattr(request, "checked_email", "")
        request.checked_account = account_for_email(email)
        request.person_switched = False
        # Both ids are already in hand, so the "same person?" check adds no lookup (BR1.4).
        new_id = _account_id(request.checked_account)
        if _session_account_id(request) not in (None, new_id):
            _end_switched_session(request, has_account=new_id is not None)
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.checked_account is not None or is_open_page(request):
            return None
        logger.info("no_journal_for_email")
        if request.headers.get(SCRIPT_HEADER) == "1":
            return JsonResponse({"result": "signed-out"}, status=SIGNED_OUT_STATUS)
        return no_journal_page(request)


def _end_switched_session(request, has_account):
    """A different person on this browser (BR1.2, security-design.md).

    The old session's passcode lock-state row goes first, by the old session key;
    the session then always ends, even if that removal failed (fail closed). The
    new, empty session carries only the "previous person" flag, and only when the
    new email has an account: the no-account page starts no session (BR1.5), so
    its wipe rides on `request.person_switched` for this response only. A second
    request that also saw the switch finds nothing left to remove.
    """
    # Imported here: lockgate reads this module's open-page list.
    from appkit.access import lockgate

    try:
        lockgate.forget_session(request.session.session_key)
    except DatabaseError as error:
        logger.error(f"session_switch_cleanup_failed kind={type(error).__name__}")
    logout(request)
    request.person_switched = True
    if has_account:
        request.session[PREVIOUS_PERSON_KEY] = True
    logger.info("session_switched")


def no_journal_page(request):
    """S2: there's no account for this email yet. No form, no menu, no link.

    Straight after a switch of person it carries the wipe-all signal, so the
    previous person's draft and search words go before it shows (BR2.1). It
    stores nothing, so no later page shows a stale note."""
    context = {
        "checked_email": request.checked_email,
        "wipe_all": getattr(request, "person_switched", False),
    }
    return render(request, no_account_template(), context)


def _session_account_id(request):
    """The session's account id as stored, without loading the account."""
    session = getattr(request, "session", None)
    return None if session is None else session.get(ACCOUNT_SESSION_KEY)


def _account_id(account):
    return None if account is None else account._meta.pk.value_to_string(account)


class SessionEndMiddleware:
    """Ends a session at its fixed end time, however much it has been used (BR1.4)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and has_session_ended(request.session):
            logout(request)
        return self.get_response(request)
