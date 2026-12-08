"""What every page tells the phone script: the signed-in account's number, nothing else.
And whether that person has a passcode, for the idle cover and the menu reminder."""

from django.db import DatabaseError

from appkit.access.passcode import has_passcode


def signed_in_account(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"signed_in_account": ""}
    return {"signed_in_account": str(user.pk)}


def passcode_lock(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"passcode_lock_on": False}
    try:
        return {"passcode_lock_on": has_passcode(user.pk)}
    except DatabaseError:
        return {"passcode_lock_on": False}
