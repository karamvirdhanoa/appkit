"""The security settings block an app includes in its project settings, with the values
the journal used at `6ef01aa` (lift table; NFR1.12).

An app's settings take it with `from appkit.core.security import *` and then add only
what is the app's own: its installed apps, its page lists (contract C2), its database
and its addresses. Only these names are exported. The cookies' HTTPS-only flags depend
on the run mode, so the app sets them with `secure_cookies(IS_DEVELOPMENT)`.

Nothing here can switch either login layer off (BR7.4): the Cloudflare token check and
the app's own sign-in check are always in the request chain, in this order.
"""

from datetime import timedelta

__all__ = [
    "AUTHENTICATION_BACKENDS",
    "AUTH_PASSWORD_VALIDATORS",
    "AUTH_USER_MODEL",
    "AXES_COOLOFF_TIME",
    "AXES_DISABLE_ACCESS_LOG",
    "AXES_ENABLED",
    "AXES_ENABLE_ACCESS_FAILURE_LOG",
    "AXES_FAILURE_LIMIT",
    "AXES_HANDLER",
    "AXES_LOCKOUT_CALLABLE",
    "AXES_LOCKOUT_PARAMETERS",
    "AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT",
    "AXES_RESET_ON_SUCCESS",
    "AXES_USERNAME_CALLABLE",
    "AXES_VERBOSE",
    "CSRF_COOKIE_HTTPONLY",
    "CSRF_COOKIE_SAMESITE",
    "DEBUG",
    "LOGIN_URL",
    "MIDDLEWARE",
    "PASSWORD_HASHERS",
    "SECURE_PROXY_SSL_HEADER",
    "SESSION_COOKIE_AGE",
    "SESSION_COOKIE_HTTPONLY",
    "SESSION_COOKIE_SAMESITE",
    "SESSION_SAVE_EVERY_REQUEST",
    "SILENCED_SYSTEM_CHECKS",
]

# Debug pages stay off in every mode.
DEBUG = False

# The request timing comes first, so it times everything, refusals included
# (NFR14.6). The token check comes straight after the page protections, so a
# refusal still carries them, and before sessions, so nothing reads a session
# first (BR5.1); it also hands on the checked email. The who-is-this check
# finds that email's account right after authentication and, with no account,
# shows only the no-account page. The sign-in check is Django's own, replying
# 401 instead of a redirect only to the phone script. The passcode lock comes
# after every check above, so it never weakens them. django-axes goes last, as
# its guide says.
MIDDLEWARE = [
    "appkit.web.middleware.RequestTimingMiddleware",
    "appkit.web.middleware.PageProtectionMiddleware",
    "appkit.access.middleware.CloudflareTokenMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "appkit.access.middleware.WhoIsThisMiddleware",
    "appkit.access.middleware.SessionEndMiddleware",
    "appkit.web.middleware.SignInRequiredMiddleware",
    "appkit.access.lockgate.LockGateMiddleware",
    "axes.middleware.AxesMiddleware",
]

# django-axes's backend comes first, so a locked account is refused before the
# password is checked (BR8.1).
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_USER_MODEL = "access.Account"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    # Part of Django, not a new dependency: refuses the most common passwords, for
    # everyone, the owner's laptop command included (NFR2.4).
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LOGIN_URL = "/sign-in"

SESSION_COOKIE_AGE = 7 * 24 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"

# The tunnel says the original request was HTTPS. Every mode sits behind a
# Cloudflare tunnel, and every request must carry Cloudflare's signed note anyway.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# The wrong-password limit (BR8.1 to BR8.6). Tries count against the signing-in
# account only (NFR2.7), a correct password starts the count again, and tries
# refused during the wait are neither counted nor extend it.
AXES_ENABLED = True
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = ["username"]
AXES_USERNAME_CALLABLE = "appkit.access.guess_limit.account_name"
AXES_RESET_ON_SUCCESS = True
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
# Keep no record of successful sign-ins, and no form data or browser details.
AXES_DISABLE_ACCESS_LOG = True
AXES_ENABLE_ACCESS_FAILURE_LOG = False
AXES_HANDLER = "appkit.access.guess_limit.FormFreeDatabaseHandler"
# The locked-out page is the normal sign-in screen with the calm message.
AXES_LOCKOUT_CALLABLE = "appkit.web.views.locked_out"
AXES_VERBOSE = False
# django-axes warns when tries aren't also counted per address. Here they count
# per account on purpose (BR8.4): a guesser changing browser or address still
# hits the same account's limit, and every address seen is the tunnel's anyway.
SILENCED_SYSTEM_CHECKS = ["axes.W006"]


def secure_cookies(is_development):
    """Whether the session and forged-request cookies are HTTPS-only. Only development
    mode may relax HTTPS, for the test door on 127.0.0.1."""
    return not is_development
