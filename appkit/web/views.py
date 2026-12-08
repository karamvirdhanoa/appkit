"""The shared screens: sign-in and sign-out, the locked-out page, invites, setting a
password from a link, the development email check, and the files every page uses
(the style sheet, icons, manifest and the shared page scripts). An app's own pages
are in its own views; this module imports no app code (BR2.4).

The signed-in account always comes from the session (BR1.7). A request sent by a
page script carries the page-script header (appkit/access/pages.py).

The style sheet, the phone script, the idle script, the icons and the manifest are
filled from the app's identity once, when this module loads (BR2.7 to BR2.9).
"""

import logging
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.invites import (
    HAS_JOURNAL,
    INVALID,
    INVITE_LIFETIME,
    LIMIT,
    LINK_WAITING,
    NOT_LISTED,
    OWNER,
    PASSWORD_SET,
    PEOPLE_LIMIT,
    STATUS_LINK_WAITING,
    NewLink,
    SetPasswordResult,
    create_invite,
    invite_for_link,
    people,
    send_new_link,
    set_password_from_link,
)
from appkit.access.middleware import PREVIOUS_PERSON_KEY
from appkit.access.pages import home_page
from appkit.access.services import SignInResult
from appkit.access.services import sign_in as start_session
from appkit.access.services import sign_out as end_session
from appkit.core.errors import StorageFailed
from appkit.core.identity import identity, logger_name
from appkit.web.fill import fill_script, fill_style_sheet
from appkit.web.forms import (
    BAD_EMAIL_MESSAGE,
    InviteForm,
    NewLinkForm,
    SetPasswordForm,
    SignInForm,
    password_min_length,
)
from appkit.web.icon import icon_png, icon_svg, manifest_text
from appkit.web.middleware import is_scripted
from appkit.web.passcode_views import recheck_locked_out

logger = logging.getLogger(logger_name("access"))

# S3c's words for each refusal (mockups.md). Only the typed email is put in, and
# the page escapes it.
INVITE_REFUSALS = {
    INVALID: BAD_EMAIL_MESSAGE,
    HAS_JOURNAL: "{email} already has a journal. Use 'Send a new link' below.",
    LINK_WAITING: "{email} already has a link waiting. Use 'Send a new link' below.",
    LIMIT: f"You've reached {PEOPLE_LIMIT} people. An expired link frees a place.",
    # The owner's own email is never invited; their password is reset on the laptop.
    OWNER: "{email} is your own email. Reset your password with the laptop command.",
}
# "Send a new link" refusals (S3a). The owner's own email reads like any unknown
# one, so a forged request learns nothing (NFR2.2).
NOT_LISTED_MESSAGE = "That person isn't on the list."
NEW_LINK_REFUSALS = {
    OWNER: NOT_LISTED_MESSAGE,
    NOT_LISTED: NOT_LISTED_MESSAGE,
    LIMIT: INVITE_REFUSALS[LIMIT],
}
INVITE_HOURS = int(INVITE_LIFETIME.total_seconds() // 3600)
# The one-time "Password saved" note on the next sign-in page; holds no account.
PASSWORD_SAVED_KEY = "password_saved"  # noqa: S105 - a session key name, not a password

ASSETS_FOLDER = Path(__file__).parent / "assets"


def _asset(name):
    return (ASSETS_FOLDER / name).read_text(encoding="utf-8")


APP = identity()
JS_TYPE = "text/javascript; charset=utf-8"
PHONE_COPY_SCRIPT = fill_script(_asset("phone-copy.js"), APP, "phone-copy.js")
PASSCODE_IDLE_SCRIPT = fill_script(_asset("passcode-idle.js"), APP, "passcode-idle.js")
PASSCODE_EYE_SCRIPT = _asset("passcode-eye.js")
STYLE_SHEET = fill_style_sheet(_asset("app.css"), APP.accent_colour)
INVITE_LINK_SCRIPT = _asset("invite-link.js")
ICON_SVG = icon_svg(APP)
ICON_PNG = icon_png(APP)

# Too many wrong tries: the sign-in screen with the calm message (BR8.1).
LOCKED_STATUS = 429
NOT_SAVED_STATUS = 503

# Sign-out leaves this short-lived marker, with no content, so the next sign-in
# page tells the phone script to wipe its copy even if the browser ignored the
# clear-data header (security-design.md, Phone Copy).
WIPE_COOKIE = "signed_out_wipe"
WIPE_COOKIE_SECONDS = 60
CLEAR_SITE_DATA = '"storage"'


# Signing in and out ---------------------------------------------------------


@login_not_required
@require_http_methods(["GET", "POST"])
def sign_in(request):
    """S1a: "Signing in as <email>" and one password box (BR1.6). The account is the
    one Cloudflare's checked email names; a person with no account never gets here
    (the who-is-this check shows them the no-account page)."""
    if request.user.is_authenticated:
        return redirect(home_page())
    if request.method == "GET":
        return _sign_in_page(request)

    form = SignInForm(request.POST)
    if not form.is_valid():
        return _render_sign_in(request, sign_in_failed=True)
    result = start_session(request, form.cleaned_data["password"])
    if result is SignInResult.SIGNED_IN:
        # A fresh password sign-in counts as unlocked, and the old passcode works
        # again (FR4.2, FR3.3). Done here so sign-in gains no new dependency (ADR-009).
        lockgate.mark_unlocked(request.session.session_key, request.user)
        passcode_lock.clear_lockout(request.user.pk)
        # A switch mark no full page took (say, a sign-in form left open in another
        # tab) never follows this person into their session (BR3.2).
        request.session.pop(PREVIOUS_PERSON_KEY, None)
        return redirect(home_page())
    if result is SignInResult.LOCKED:
        return locked_out(request)
    return _render_sign_in(request, sign_in_failed=True)


def _sign_in_context(request, **extra):
    """Who is signing in, from the checked email only, and the right "Forgot it?"."""
    account = getattr(request, "checked_account", None)
    return {
        "form": SignInForm(),
        "checked_email": getattr(request, "checked_email", ""),
        "is_owner": bool(account is not None and account.is_owner),
        **extra,
    }


def _render_sign_in(request, status=200, **extra):
    return render(request, "web/sign_in.html", _sign_in_context(request, **extra), status=status)


def _sign_in_page(request):
    """Carries the wipe signal only straight after a sign-out, then removes the
    marker, so a sign-in page reached any other way (such as an expired session)
    never wipes a copy kept after a failed save. Shows "Password saved" once,
    straight after a password is set from a link.

    Straight after a switch of person (US3.4), it shows once "The previous person
    on this browser was signed out." and carries the wipe signal (BR2.1, BR3.1).
    Only this full GET render takes the mark; a POST, a scripted request or a
    JSON reply never does, so a reload or a wrong password shows neither again."""
    signed_out_here = request.COOKIES.get(WIPE_COOKIE) == "1"
    password_saved = bool(request.session.pop(PASSWORD_SAVED_KEY, False))
    previous_person = getattr(request, "person_switched", False)
    if not is_scripted(request):
        previous_person = bool(request.session.pop(PREVIOUS_PERSON_KEY, False)) or previous_person
    response = _render_sign_in(
        request,
        wipe_all=signed_out_here or previous_person,
        password_saved=password_saved,
        previous_person=previous_person,
    )
    if signed_out_here:
        response.delete_cookie(WIPE_COOKIE, samesite="Strict")
    return response


def locked_out(request, original_response=None, credentials=None):
    """The page for a running wait. django-axes also calls this when the limit is reached.

    A signed-in person reaching it came from the passcode's password re-check, so
    they get that screen with the same calm message rather than sign-in again.
    """
    if request.user.is_authenticated:
        return recheck_locked_out(request)
    return _render_sign_in(request, status=LOCKED_STATUS, sign_in_locked=True)


# Invites, setting a password from a link, and the development check -------------


@require_http_methods(["GET", "POST"])
def invite(request):
    """S3a and, after a new link, S3d (US1.1). Only the owner mark gets this page;
    anyone else, signed in or not, gets the ordinary "page not found" (BR2.1).

    The new link is shown once, in this POST's reply only. Every reply is marked
    never to be stored, so reloading or going back shows S3a, never the link.
    """
    if not _is_owner(request):
        raise Http404
    if request.method == "GET":
        return _invite_page(request, InviteForm())
    form = InviteForm(request.POST)
    if not form.is_valid():
        return _invite_page(request, form)
    try:
        result = create_invite(request.user, form.cleaned_data["email"])
    except StorageFailed:
        return _invite_page(request, form, save_failed=True, status=NOT_SAVED_STATUS)
    if isinstance(result, NewLink):
        return _link_shown_once(request, result)
    form.add_error("email", INVITE_REFUSALS[result.reason].format(email=result.email))
    return _invite_page(request, form)


def _is_owner(request):
    return request.user.is_authenticated and request.user.is_owner


@require_http_methods(["GET", "POST"])
def invite_new_link(request):
    """ "Send a new link" beside a person on S3a (US1.2, US2.3), then S3d once.

    Owner only: anyone else, signed in or not, gets the ordinary "page not found"
    before the method is even looked at (BR2.1). The email comes from the form
    and is checked again by Access (BR2.4); a forged one is refused in words.
    """
    if not _is_owner(request):
        raise Http404
    if request.method != "POST":
        return redirect("invite")
    form = NewLinkForm(request.POST)
    email = form.cleaned_data["email"] if form.is_valid() else ""
    try:
        result = send_new_link(request.user, email)
    except StorageFailed:
        return _invite_page(request, InviteForm(), save_failed=True, status=NOT_SAVED_STATUS)
    if isinstance(result, NewLink):
        return _link_shown_once(request, result)
    return _invite_page(request, InviteForm(), new_link_error=NEW_LINK_REFUSALS[result.reason])


def _link_shown_once(request, new_link):
    link = request.build_absolute_uri(reverse("set-password", args=[new_link.link]))
    context = {"invited_email": new_link.email, "link": link, "hours": INVITE_HOURS}
    return render(request, "web/invite_link.html", context)


def _invite_page(request, form, status=200, save_failed=False, new_link_error=""):
    if form.errors.get("email"):
        form.fields["email"].widget.attrs["aria-invalid"] = "true"
    # Read-only; a database error here shows the existing error page.
    rows = [_person_row(person) for person in people(request.user)]
    context = {
        "form": form,
        "save_failed": save_failed,
        "new_link_error": new_link_error,
        "people": rows,
    }
    return render(request, "web/invite.html", context, status=status)


def _person_row(person):
    """A person's status in words (S3a); never anything a person wrote."""
    if person.status == PASSWORD_SET:
        status = "Password set · new link expired" if person.new_link_expired else "Password set"
    elif person.status == STATUS_LINK_WAITING:
        status = f"Link waiting ({time_left_words(person.time_left)} left)"
    else:
        status = "Link expired"
    return {"email": person.email, "status": status}


def time_left_words(time_left):
    """Whole days, or whole hours under one day, never "0" (S3a; default, changeable)."""
    days = time_left // timedelta(days=1)
    if days >= 1:
        return "1 day" if days == 1 else f"{days} days"
    hours = max(1, time_left // timedelta(hours=1))
    return "1 hour" if hours == 1 else f"{hours} hours"


@login_not_required
@require_http_methods(["GET", "POST"])
def set_password(request, link):
    """S4 from an invite link (US2.1). On the shared open list: it does its own
    check that the link works and was made for the checked email (BR3.1);
    otherwise S5, one page for every reason (FR3.4)."""
    invited = invite_for_link(link, request.checked_email)
    if invited is None:
        return _link_unusable(request)
    if request.method == "GET":
        return _set_password_page(request, SetPasswordForm(), invited.email)
    form = SetPasswordForm(request.POST)
    if not form.is_valid():
        # Unbound again, so both boxes are cleared (BR3.2).
        return _set_password_page(request, SetPasswordForm(), invited.email, form=form)
    try:
        result = set_password_from_link(request, link, form.cleaned_data["new_password"])
    except StorageFailed:
        return _set_password_page(
            request, SetPasswordForm(), invited.email, save_failed=True, status=NOT_SAVED_STATUS
        )
    if result != SetPasswordResult.SAVED:
        return render(request, "web/link_unusable.html")
    # This browser's own session, if any, was just ended with the person's others;
    # start a fresh, empty one for the one-time note.
    logout(request)
    request.session[PASSWORD_SAVED_KEY] = True
    return redirect("sign-in")


def _link_unusable(request):
    logger.info("link_unusable")
    return render(request, "web/link_unusable.html")


def _set_password_page(request, blank_form, email, form=None, save_failed=False, status=200):
    context = {
        "form": blank_form,
        "errors": form.non_field_errors() if form is not None else [],
        "field_errors": bool(form is not None and form.errors),
        "invited_email": email,
        "min_length": password_min_length(),
        "save_failed": save_failed,
    }
    return render(request, "web/set_password.html", context, status=status)


@login_not_required
@require_GET
def dev_email_check(request):
    """Development mode only (FR9.5): says whether Cloudflare's note carried an email.

    It signs nobody in and reads no one's records, and it logs only whether the
    email was there, never the email. It isn't routed at all in laptop mode, and
    refuses there anyway.
    """
    if not settings.IS_DEVELOPMENT:
        raise Http404
    found = bool(getattr(request, "checked_email", ""))
    logger.info(f"dev_email_check found={'yes' if found else 'no'}")
    return render(request, "web/dev_email_check.html", {"email_found": found})


@login_not_required
@require_POST
def sign_out(request):
    """Ends this device's session and shows sign-in (BR7.1). Forged forms are refused.

    Also tells the browser to clear the app's stored data, which wipes any phone
    copy, and leaves the marker cookie for browsers that ignore that header.
    """
    lockgate.forget_session(request.session.session_key)  # FR4.6
    end_session(request)
    response = redirect("sign-in")
    response["Clear-Site-Data"] = CLEAR_SITE_DATA
    response.set_cookie(
        WIPE_COOKIE,
        "1",
        max_age=WIPE_COOKIE_SECONDS,
        httponly=True,
        samesite="Strict",
        secure=settings.SESSION_COOKIE_SECURE,
    )
    return response


# Files the pages use ----------------------------------------------------------


@login_not_required
@require_GET
def passcode_idle_script(request):
    """Covers the page after 2 minutes of no use (ADR-004). Holds no one's records."""
    return HttpResponse(PASSCODE_IDLE_SCRIPT, content_type=JS_TYPE)


@login_not_required
@require_GET
def passcode_eye_script(request):
    """The show/hide eye on passcode boxes. Works on the locked screen too and holds nothing."""
    return HttpResponse(PASSCODE_EYE_SCRIPT, content_type=JS_TYPE)


@require_GET
def invite_link_script(request):
    """S3d's Copy link. It reads the link from the page only and sends nothing. Only
    the owner's invite page loads it, so it needs a session like that page."""
    return HttpResponse(INVITE_LINK_SCRIPT, content_type=JS_TYPE)


# The sign-in page needs the look, and the phone script for the sign-out wipe, so
# these are served without a session. They hold no one's records, and Cloudflare's
# token check still applies to them.


@login_not_required
@require_GET
def phone_copy_script(request):
    return HttpResponse(PHONE_COPY_SCRIPT, content_type=JS_TYPE)


@login_not_required
@require_GET
def style_sheet(request):
    return HttpResponse(STYLE_SHEET, content_type="text/css; charset=utf-8")


@login_not_required
@require_GET
def manifest(request):
    icons = (reverse("icon-svg"), reverse("icon-png"))
    text = manifest_text(reverse(home_page()), icons, APP)
    return HttpResponse(text, content_type="application/manifest+json")


@login_not_required
@require_GET
def icon_svg_file(request):
    return HttpResponse(ICON_SVG, content_type="image/svg+xml")


@login_not_required
@require_GET
def icon_png_file(request):
    return HttpResponse(ICON_PNG, content_type="image/png")
