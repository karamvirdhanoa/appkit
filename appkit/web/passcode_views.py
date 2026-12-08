"""The passcode screens (the shared screens' part of the passcode lock).

The passcode only unlocks a session that is already signed in (FR4.1). Every
screen acts for the signed-in person only, taken from the session (FR1.4).
Messages never repeat what was typed, and nothing typed is logged (NFR2).

Screens that must work while the session is locked are marked
`lock_not_required` (ADR-007): entering the passcode, the password re-check,
setting a new passcode right after that re-check, and the idle check. Setting,
changing and turning off from the menu need an unlocked session, like any
other page.
"""

from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods

from appkit.access import lockgate
from appkit.access import passcode as passcode_lock
from appkit.access.lockgate import lock_not_required
from appkit.access.pages import home_page
from appkit.access.passcode import Outcome, PasscodeRefused
from appkit.access.services import SignInResult, recheck_password
from appkit.web.forms import (
    ChangePasscodeForm,
    NewPasscodeForm,
    PasscodeForm,
    RecheckForm,
    TurnOffPasscodeForm,
)

FLASH_KEY = "passcode_flash"
LOCKED_OUT_STATUS = 429
CANT_CHECK_STATUS = 503

WRONG_TEXT = "That passcode isn't right."
EMPTY_TEXT = "Enter your 6-digit passcode."
LOCKED_OUT_TEXT = "Passcode locked. Sign in with your password to try again."
CANT_CHECK_TEXT = "Can't check your passcode right now. Try again in a moment."
REFUSAL_TEXTS = {
    passcode_lock.BAD_SHAPE: "A passcode is 6 digits.",
    passcode_lock.MISMATCH: "The two new passcodes don't match. Enter them again.",
}
TURNED_ON_TEXT = "Passcode lock is on."
CHANGED_TEXT = "Passcode changed."
TURNED_OFF_TEXT = "Passcode lock is off."
PASSWORD_WRONG_TEXT = "That password didn't match. Try again."  # noqa: S105 - a message, not a password
PASSWORD_WAIT_TEXT = "Too many tries for this account. Wait a few minutes."  # noqa: S105 - a message


# Entering the passcode (FR2) -------------------------------------------------------


@lock_not_required
@require_http_methods(["GET", "POST"])
def passcode(request):
    account = request.user
    key = request.session.session_key
    after = _next_address(request)
    if not passcode_lock.has_passcode(account.pk) or lockgate.is_unlocked(key):
        return redirect(after)
    context = {"form": PasscodeForm(), "next": after}

    if request.method == "GET":
        if passcode_lock.is_locked_out(account.pk):
            return _locked_out(request, context)
        return render(request, "web/passcode.html", context)

    form = PasscodeForm(request.POST)
    if not form.is_valid():
        return render(request, "web/passcode.html", context | {"error": EMPTY_TEXT})
    try:
        verdict = passcode_lock.verify(account.pk, form.cleaned_data["passcode"])
        if verdict.is_right:
            lockgate.mark_unlocked(key, account)
            return redirect(after)
    except DatabaseError:
        # The lock holds when the passcode can't be checked (FR8.1).
        return render(
            request,
            "web/passcode.html",
            context | {"error": CANT_CHECK_TEXT},
            status=CANT_CHECK_STATUS,
        )
    if verdict.outcome is Outcome.LOCKED_OUT:
        return _locked_out(request, context)
    if verdict.outcome is Outcome.NO_PASSCODE:
        return redirect(after)
    return render(request, "web/passcode.html", context | _wrong(verdict))


def _wrong(verdict):
    return {
        "error": WRONG_TEXT,
        "guesses_left": verdict.guesses_left if verdict.show_guesses_left else None,
    }


def _locked_out(request, context):
    return render(
        request, "web/passcode.html", context | {"locked_out": True}, status=LOCKED_OUT_STATUS
    )


def _next_address(request):
    """Back to the page that was refused: a path on this site only, never elsewhere."""
    wanted = request.POST.get("next") or request.GET.get("next") or ""
    safe = url_has_allowed_host_and_scheme(
        wanted, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    if safe and wanted.startswith("/") and not wanted.startswith("//"):
        return wanted
    return reverse(home_page())


# Forgot it? The password re-check (FR2.6, FR3.3a, FR5.3) ------------------------------


@lock_not_required
@require_http_methods(["GET", "POST"])
def passcode_forgot(request):
    account = request.user
    if not passcode_lock.has_passcode(account.pk):
        return redirect(home_page())
    if request.method == "GET":
        return render(request, "web/passcode_forgot.html", {"form": RecheckForm()})

    form = RecheckForm(request.POST)
    if not form.is_valid():
        return _recheck_page(request, PASSWORD_WRONG_TEXT)
    result = recheck_password(request, form.cleaned_data["password"])
    if result is SignInResult.LOCKED:
        return _recheck_page(request, PASSWORD_WAIT_TEXT, status=LOCKED_OUT_STATUS)
    if result is not SignInResult.SIGNED_IN:
        return _recheck_page(request, PASSWORD_WRONG_TEXT)

    # The old passcode works again straight away (FR3.3), and for 5 minutes this
    # session may set a new one without it.
    passcode_lock.clear_lockout(account.pk)
    lockgate.record_recheck(request.session.session_key, account)
    return redirect("passcode-new")


def _recheck_page(request, error, status=200):
    context = {"form": RecheckForm(), "error": error}
    return render(request, "web/passcode_forgot.html", context, status=status)


def recheck_locked_out(request):
    """django-axes's page when the password limit is reached during a re-check."""
    return _recheck_page(request, PASSWORD_WAIT_TEXT, status=LOCKED_OUT_STATUS)


@lock_not_required
@require_http_methods(["GET", "POST"])
def passcode_new(request):
    """A new passcode without the old one, right after the password re-check (FR5.3).
    It can only set a passcode: turning the lock off always needs the current one."""
    account = request.user
    key = request.session.session_key
    if not lockgate.has_recent_recheck(key):
        return redirect("passcode-forgot")
    context = {"form": NewPasscodeForm(), "screen": "new"}
    if request.method == "GET":
        return render(request, "web/passcode_form.html", context)

    form = NewPasscodeForm(request.POST)
    refusal = _new_passcode_refusal(form)
    if refusal:
        return render(request, "web/passcode_form.html", context | {"error": refusal})
    if not lockgate.consume_recheck(key):
        return redirect("passcode-forgot")
    passcode_lock.replace_after_recheck(
        account, form.cleaned_data["new_passcode"], form.cleaned_data["repeated"], True
    )
    lockgate.mark_unlocked(key, account)
    return redirect(home_page())


def _new_passcode_refusal(form):
    """Check the two new entries before anything else, so a typo costs nothing."""
    if not form.is_valid():
        return REFUSAL_TEXTS[passcode_lock.BAD_SHAPE]
    new, repeated = form.cleaned_data["new_passcode"], form.cleaned_data["repeated"]
    if not passcode_lock.is_passcode_shape(new):
        return REFUSAL_TEXTS[passcode_lock.BAD_SHAPE]
    if new != repeated:
        return REFUSAL_TEXTS[passcode_lock.MISMATCH]
    return ""


# Passcode lock from the menu (FR1, FR5): these need an unlocked session --------------


@require_GET
def passcode_settings(request):
    has_one = passcode_lock.has_passcode(request.user.pk)
    context = {"has_passcode": has_one, "flash": request.session.pop(FLASH_KEY, "")}
    return render(request, "web/passcode_settings.html", context)


@require_http_methods(["GET", "POST"])
def passcode_set(request):
    account = request.user
    if passcode_lock.has_passcode(account.pk):
        return redirect("passcode-change")
    context = {"form": NewPasscodeForm(), "screen": "set"}
    if request.method == "GET":
        return render(request, "web/passcode_form.html", context)

    form = NewPasscodeForm(request.POST)
    refusal = _new_passcode_refusal(form)
    if refusal:
        return render(request, "web/passcode_form.html", context | {"error": refusal})
    try:
        passcode_lock.set_passcode(
            account, form.cleaned_data["new_passcode"], form.cleaned_data["repeated"]
        )
    except PasscodeRefused:
        return redirect("passcode-change")
    lockgate.mark_unlocked(request.session.session_key, account)
    return _done(request, TURNED_ON_TEXT)


@require_http_methods(["GET", "POST"])
def passcode_change(request):
    account = request.user
    if not passcode_lock.has_passcode(account.pk):
        return redirect("passcode-set")
    context = {"form": ChangePasscodeForm(), "screen": "change"}
    if request.method == "GET":
        return render(request, "web/passcode_form.html", context)

    form = ChangePasscodeForm(request.POST)
    refusal = _new_passcode_refusal(form)
    if refusal:
        return render(request, "web/passcode_form.html", context | {"error": refusal})
    try:
        passcode_lock.change_passcode(
            account,
            form.cleaned_data["current"],
            form.cleaned_data["new_passcode"],
            form.cleaned_data["repeated"],
        )
    except PasscodeRefused as refused:
        return _current_refused(request, context, refused)
    lockgate.mark_unlocked(request.session.session_key, account)
    return _done(request, CHANGED_TEXT)


@require_http_methods(["GET", "POST"])
def passcode_turn_off(request):
    account = request.user
    if not passcode_lock.has_passcode(account.pk):
        return redirect("passcode-settings")
    context = {"form": TurnOffPasscodeForm(), "screen": "turn-off"}
    if request.method == "GET":
        return render(request, "web/passcode_form.html", context)

    form = TurnOffPasscodeForm(request.POST)
    if not form.is_valid():
        return render(request, "web/passcode_form.html", context | {"error": EMPTY_TEXT})
    try:
        passcode_lock.turn_off(account, form.cleaned_data["current"])
    except PasscodeRefused as refused:
        return _current_refused(request, context, refused)
    lockgate.forget_account(account.pk)
    return _done(request, TURNED_OFF_TEXT)


def _current_refused(request, context, refused):
    verdict = refused.verdict
    if verdict is not None and verdict.outcome is Outcome.LOCKED_OUT:
        return render(
            request,
            "web/passcode_form.html",
            context | {"locked_out": True},
            status=LOCKED_OUT_STATUS,
        )
    extra = _wrong(verdict) if verdict is not None else {"error": WRONG_TEXT}
    return render(request, "web/passcode_form.html", context | extra)


def _done(request, message):
    request.session[FLASH_KEY] = message
    return redirect("passcode-settings")


# The idle check and its script (ADR-004) ---------------------------------------------


@lock_not_required
@require_GET
def passcode_status(request):
    """Locked or not, without refreshing the clock, and nothing else."""
    try:
        locked = passcode_lock.has_passcode(request.user.pk) and not lockgate.is_unlocked(
            request.session.session_key
        )
    except DatabaseError:
        locked = True
    return JsonResponse({"locked": locked})
