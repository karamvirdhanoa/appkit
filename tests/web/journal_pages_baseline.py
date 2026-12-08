# ruff: noqa: E501
"""The journal's shared pages as it rendered them before the split, for a made-up
person: the sign-in page, and the invite and passcode-settings pages with the lock off
and on.

Lifted from the journal's `tests/sp1_untangle_screens/baseline.py` at `6ef01aa`
(recorded there once on the unchanged code at `6e39f68`, never regenerated): only the
page head and the three shared pages are copied, unchanged. The journal's own pages in
that file (its start page, its no-journal page, its route lists, its served-file
hashes and its query counts) stay in the journal; the kit checks its own routes and
served files elsewhere.

Made-up people only; the pages hold no journal text. The forged-request token and the
account number are replaced by the fixed placeholders `CSRF-TOKEN` and `ACCOUNT`.
"""

_HEAD = (
    "<!doctype html>\n"
    '<html lang="en">\n'
    "<head>\n"
    '  <meta charset="utf-8">\n'
    '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
    '  <meta name="color-scheme" content="light dark">\n'
    '  <meta name="theme-color" content="#FBF6EE" media="(prefers-color-scheme: light)">\n'
    '  <meta name="theme-color" content="#1F1B18" media="(prefers-color-scheme: dark)">\n'
    '  <meta name="apple-mobile-web-app-title" content="Journal">\n'
    '  <meta name="mobile-web-app-capable" content="yes">\n'
)
_LINKS = (
    '  <link rel="stylesheet" href="/assets/app.css">\n'
    '  <link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">\n'
    '  <link rel="icon" href="/assets/icon.svg" type="image/svg+xml">\n'
    '  <link rel="apple-touch-icon" href="/assets/icon.png">\n'
    "</head>\n"
    "\n"
    "\n"
    "\n"
)
_SKIP = '  <a class="skip-link" href="#main" data-testid="page-skip-link">Skip to content</a>\n'
_MAIN = '  <main id="main" tabindex="-1" data-testid="page-main">\n'
_PHONE_COPY = '  <script src="/assets/phone-copy.js"></script>\n'
_IDLE = '  <script src="/assets/passcode-idle.js"></script>\n'


def _page(title, body_tag, middle):
    return _HEAD + f"  <title>{title} - Journal</title>\n" + _LINKS + body_tag + _SKIP + middle


SIGN_IN_PAGE = _page(
    "Sign in",
    '<body data-account="">\n',
    "  \n" + _MAIN + "    \n"
    "<h1>Mood Journal</h1>\n"
    "\n"
    "\n"
    "\n"
    "\n"
    "\n"
    '<p class="signing-in-as" data-testid="sign-in-email"><span class="muted">Signing in as</span><br><strong class="email-text">made-up-person@example.invalid</strong></p>\n'
    '<form method="post" action="/sign-in" class="form" data-testid="sign-in-form">\n'
    '  <input type="hidden" name="csrfmiddlewaretoken" value="CSRF-TOKEN">\n'
    '  <div class="field">\n'
    '    <label for="id_password">Password</label>\n'
    '    <input type="password" name="password" autocomplete="current-password" data-testid="sign-in-password-input" maxlength="4096" required id="id_password">\n'
    "  </div>\n"
    '  <button type="submit" class="main-button full-width" data-testid="sign-in-submit-button">Sign in</button>\n'
    "</form>\n"
    "\n"
    '<p class="muted" data-testid="sign-in-forgot">Forgot it? Reset it with the password command on the laptop.</p>\n'
    "\n"
    "\n"
    "  </main>\n" + _PHONE_COPY + "  \n"
    "  \n"
    "\n"
    '<script src="/assets/entries.js"></script>\n'
    "\n"
    "</body>\n"
    "</html>\n",
)


def _invite(body_tag, idle):
    return _page(
        "Invite people",
        body_tag,
        "  \n"
        '<header class="page-header">\n'
        '  <a class="back-link" href="/" data-testid="invite-start-link">Start</a>\n'
        "  <h1>Invite people</h1>\n"
        "</header>\n"
        "\n" + _MAIN + "    \n"
        "\n"
        "\n"
        '<form method="post" action="/invite" class="form" novalidate data-testid="invite-form">\n'
        '  <input type="hidden" name="csrfmiddlewaretoken" value="CSRF-TOKEN">\n'
        '  <div class="field">\n'
        '    <label for="id_email">Email</label>\n'
        '    <input type="email" name="email" autocomplete="off" autofocus spellcheck="false" aria-describedby="invite-email-errors invite-cloudflare-note" data-testid="invite-email-input" maxlength="1016" id="id_email">\n'
        '    <div id="invite-email-errors" data-testid="invite-email-errors">\n'
        "</div>\n"
        "  </div>\n"
        '  <button type="submit" class="main-button full-width" data-testid="invite-create-button">Create invite link</button>\n'
        "</form>\n"
        '<p class="muted" id="invite-cloudflare-note" data-testid="invite-cloudflare-note">Remember: also add this email in Cloudflare Access.</p>\n'
        "\n"
        "\n"
        "\n"
        '<h2 id="invite-people-heading">People</h2>\n'
        "\n"
        '<p class="muted" data-testid="invite-people-empty">No one invited yet.</p>\n'
        "\n"
        "\n"
        "  </main>\n" + _PHONE_COPY + idle + "  \n"
        "</body>\n"
        "</html>\n",
    )


def _passcode_settings(body_tag, idle, state):
    return _page(
        "Passcode lock",
        body_tag,
        "  \n"
        '<header class="page-header">\n'
        '  <a class="back-link" href="/" data-testid="passcode-settings-start-link">Start</a>\n'
        "  <h1>Passcode lock</h1>\n"
        "</header>\n"
        "\n" + _MAIN + "    \n"
        "\n"
        "\n" + state + "\n"
        "\n"
        "  </main>\n" + _PHONE_COPY + idle + "  \n"
        "</body>\n"
        "</html>\n",
    )


_OFF_BODY = '<body data-account="ACCOUNT">\n'
_ON_BODY = '<body data-account="ACCOUNT" data-passcode-lock="on">\n'
_STATE_OFF = (
    '<p data-testid="passcode-settings-state">Passcode lock: off. Anyone holding your unlocked phone can open the journal.</p>\n'
    '<p><a class="main-button tap-target" href="/passcode/set" data-testid="passcode-settings-set-link">Set a passcode</a></p>\n'
)
_STATE_ON = (
    '<p data-testid="passcode-settings-state">Passcode lock: on. The journal asks for your passcode after 2 minutes away.</p>\n'
    '<p><a class="main-button tap-target" href="/passcode/change" data-testid="passcode-settings-change-link">Change passcode</a></p>\n'
    '<p><a class="quiet-button tap-target" href="/passcode/turn-off" data-testid="passcode-settings-turn-off-link">Turn off passcode</a></p>\n'
)

PAGES_LOCK_OFF = {
    "invite": _invite(_OFF_BODY, "  \n"),
    "passcode-settings": _passcode_settings(_OFF_BODY, "  \n", _STATE_OFF),
}
PAGES_LOCK_ON = {
    "invite": _invite(_ON_BODY, _IDLE),
    "passcode-settings": _passcode_settings(_ON_BODY, _IDLE, _STATE_ON),
}
