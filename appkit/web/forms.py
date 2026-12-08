"""The shared screens' forms: invites, setting a password from a link, sign-in, the
passcode screens and the password re-check. Every field is checked here, on the
server (NFR5.5, NFR5.9). Messages never repeat what was typed.

Also the small helpers an app's own forms use too: the save-key maker, the length
message and the password-length rule. This module imports no app code (BR2.4).
"""

import secrets

from django import forms
from django.contrib.auth import password_validation
from django.utils.html import format_html

PASSWORD_MAX = 4096


def new_save_key():
    """A one-time save key: 32 random bytes, so it can't be guessed (NFR2.4)."""
    return secrets.token_urlsafe(32)


def too_long_message(label, length, limit):
    """Says how much to shorten the text, never what it says (BR11.6)."""
    over = length - limit
    unit = "character" if over == 1 else "characters"
    return f"{label} is {over:,} {unit} too long. Keep it to {limit:,} characters or fewer."


# Invites and setting a password from a link (S3a, S4) -----------------------------

EMAIL_INPUT_MAX = 254
BAD_EMAIL_MESSAGE = "Enter an email like name@example.com"
PASSWORDS_DIFFER_MESSAGE = "Those two passwords don't match."
# Messages, not passwords.
PASSWORD_TOO_SHORT_MESSAGE = "That password is too short."  # noqa: S105
PASSWORD_TOO_COMMON_MESSAGE = "That password is too common. Try a longer phrase."  # noqa: S105
PASSWORD_REFUSED_MESSAGE = "That password can't be used. Try a longer phrase."  # noqa: S105
# Django's password rule codes, to the screen's words (S4).
PASSWORD_RULE_MESSAGES = {
    "password_too_short": PASSWORD_TOO_SHORT_MESSAGE,
    "password_too_common": PASSWORD_TOO_COMMON_MESSAGE,
}


def password_min_length():
    """The minimum length from the same rule list the owner's password uses (S4)."""
    for validator in password_validation.get_default_password_validators():
        if hasattr(validator, "min_length"):
            return validator.min_length
    return 0


class InviteForm(forms.Form):
    """S3a's email box. Its value is checked by Access's create-invite (BR2.2, BR2.3);
    what was typed stays in the box after an error."""

    email = forms.CharField(
        label="Email",
        required=False,
        strip=True,
        max_length=EMAIL_INPUT_MAX * 4,
        widget=forms.EmailInput(
            attrs={
                "autocomplete": "off",
                "autofocus": True,
                "spellcheck": "false",
                "aria-describedby": "invite-email-errors invite-cloudflare-note",
                "data-testid": "invite-email-input",
            }
        ),
        error_messages={"max_length": BAD_EMAIL_MESSAGE},
    )


class NewLinkForm(forms.Form):
    """The hidden email behind each "Send a new link" button (S3a). The server
    checks it again: Access's send-new-link refuses anyone not on the list (BR2.4)."""

    email = forms.CharField(required=False, strip=True, max_length=EMAIL_INPUT_MAX)


def _new_password_field(label, test_id, **extra):
    return forms.CharField(
        label=label,
        max_length=PASSWORD_MAX,
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "new-password", "data-testid": test_id, **extra}
        ),
    )


class SetPasswordForm(forms.Form):
    """S4's two boxes (BR3.2): they must match and follow the app's password rules.
    Messages say why in words and never repeat the password; the page clears both
    boxes after any error."""

    new_password = _new_password_field(
        "New password",
        "set-password-new-input",
        autofocus=True,
        **{"aria-describedby": "set-password-hint"},
    )
    repeated = _new_password_field("Type it again", "set-password-repeat-input")

    def clean(self):
        cleaned = super().clean()
        password, repeated = cleaned.get("new_password"), cleaned.get("repeated")
        if not password or not repeated:
            return cleaned
        if password != repeated:
            raise forms.ValidationError(PASSWORDS_DIFFER_MESSAGE)
        try:
            password_validation.validate_password(password)
        except forms.ValidationError as error:
            raise forms.ValidationError(_password_rule_messages(error)) from error
        return cleaned


def _password_rule_messages(error):
    codes = [item.code for item in error.error_list]
    messages = [PASSWORD_RULE_MESSAGES.get(code, PASSWORD_REFUSED_MESSAGE) for code in codes]
    return list(dict.fromkeys(messages))


class SignInForm(forms.Form):
    password = forms.CharField(
        max_length=PASSWORD_MAX,
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "current-password", "data-testid": "sign-in-password-input"}
        ),
    )


class PasscodeInput(forms.PasswordInput):
    """The six-dot box with its show/hide eye beside it, both in the page as sent.
    The eye starts hidden and the page script turns it on, so the script never has to
    move the box (moving it drops the cursor and the keys typed meanwhile in Firefox)."""

    def render(self, name, value, attrs=None, renderer=None):
        box = super().render(name, value, attrs, renderer)
        test_id = self.attrs["data-testid"]
        eye = format_html(
            '<button type="button" class="passcode-eye tap-target" hidden data-passcode-eye'
            ' data-testid="{}-eye-button" aria-pressed="false" aria-label="Show passcode"'
            ' aria-controls="{}"></button>',
            test_id,
            (attrs or {}).get("id") or f"id_{name}",
        )
        return format_html('<div class="passcode-wrap">{}{}</div>', box, eye)


def _passcode_field(label, test_id, autocomplete="off", **extra):
    """Six dots on the number keyboard (FR2.5). Checked again in appkit/access/passcode.py."""
    return forms.CharField(
        label=label,
        max_length=6,
        strip=False,
        widget=PasscodeInput(
            attrs={
                "class": "passcode-input",
                "inputmode": "numeric",
                "pattern": "[0-9]{6}",
                "maxlength": "6",
                "placeholder": "•" * 6,
                "autocomplete": autocomplete,
                "data-testid": test_id,
                **extra,
            }
        ),
    )


class PasscodeForm(forms.Form):
    passcode = _passcode_field(
        "Passcode", "passcode-input", **{"aria-describedby": "passcode-hint"}
    )


class NewPasscodeForm(forms.Form):
    new_passcode = _passcode_field("New passcode", "passcode-new-input", "new-password")
    repeated = _passcode_field("New passcode again", "passcode-repeat-input", "new-password")


class ChangePasscodeForm(NewPasscodeForm):
    current = _passcode_field("Current passcode", "passcode-current-input")
    field_order = ["current", "new_passcode", "repeated"]


class TurnOffPasscodeForm(forms.Form):
    current = _passcode_field("Current passcode", "passcode-current-input")


class RecheckForm(forms.Form):
    """The password typed again by hand (FR3.3a). Autofill is asked to stay off, which
    some browsers and password managers ignore: an accepted risk in requirements.md."""

    password = forms.CharField(
        max_length=PASSWORD_MAX,
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "off",
                "data-lpignore": "true",
                "data-1p-ignore": "true",
                "data-testid": "recheck-password-input",
            }
        ),
    )
