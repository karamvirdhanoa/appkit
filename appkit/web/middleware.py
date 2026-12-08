"""One place that protects every response, so no page can forget (BR4.4, NFR3).

Also the request timing (NFR14.6) and the sign-in check that tells the phone
script, rather than redirecting it, when the session has ended.
"""

import logging
import time

from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.http import Http404, JsonResponse
from django.urls import Resolver404, resolve

from appkit.access.middleware import is_open_page
from appkit.access.pages import SCRIPT_HEADER, owner_only_pages
from appkit.core.identity import logger_name

logger = logging.getLogger(logger_name("web"))

# Page scripts may send requests to the app's own address only, so the phone
# script can send a save; the home-screen manifest comes from the app too.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "connect-src 'self'",
        "manifest-src 'self'",
        "form-action 'self'",
        "base-uri 'none'",
        "frame-ancestors 'none'",
    ]
)

# The phone script marks the saves it sends itself with SCRIPT_HEADER (one
# definition, appkit/access/pages.py); only the reply's shape changes.
UNMATCHED_PAGE = "unmatched"
SIGNED_OUT_STATUS = 401


def is_scripted(request):
    return request.headers.get(SCRIPT_HEADER) == "1"


class PageProtectionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["Cache-Control"] = "no-store"
        response["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response["X-Frame-Options"] = "DENY"
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "same-origin"
        return response


class RequestTimingMiddleware:
    """Logs one `request_done` line per request with the page's route name, never its
    address, and `request_failed` with the error kind for an unexpected error."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        response = self.get_response(request)
        took_ms = round((time.perf_counter() - started) * 1000)
        page = _route_name(request)
        logger.info(f"request_done page={page} status={response.status_code} ms={took_ms}")
        return response

    def process_exception(self, request, exception):
        # Django then shows the plain error page; the log gets the kind only.
        logger.error("request_failed", extra={"error_kind": type(exception).__name__})


def _route_name(request):
    """The matched page's route name. A request refused before its address was
    matched is matched here, so it still logs the page it was for."""
    match = getattr(request, "resolver_match", None)
    if match is None:
        try:
            match = resolve(request.path_info)
        except Resolver404:
            return UNMATCHED_PAGE
    return match.url_name or UNMATCHED_PAGE


class SignInRequiredMiddleware(LoginRequiredMiddleware):
    """Django's own sign-in check. A save sent by the phone script gets 401 and a
    result word instead of the sign-in redirect, so the script can keep the copy.

    Pages on Access's shared open list pass without a session, as they pass the
    who-is-this check without an account (security-design.md).
    """

    def process_view(self, request, view_func, view_args, view_kwargs):
        if is_open_page(request):
            return None
        return super().process_view(request, view_func, view_args, view_kwargs)

    def handle_no_permission(self, request, view_func):
        # An owner-only page answers anyone signed out exactly as an unknown
        # address does, rather than revealing it by asking them to sign in (BR2.1).
        # The list is the kit's plus the app's extras (appkit/access/pages.py, BR3.4).
        match = getattr(request, "resolver_match", None)
        if match is not None and match.url_name in owner_only_pages():
            raise Http404
        if is_scripted(request):
            return JsonResponse({"result": "signed-out"}, status=SIGNED_OUT_STATUS)
        return super().handle_no_permission(request, view_func)
