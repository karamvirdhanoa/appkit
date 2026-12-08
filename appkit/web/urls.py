"""The shared screens' addresses. An app's own are in its own urls module; the app's
address list puts these first. Addresses carry numbers and one-time links only,
never a person's text (C8, NFR3.8)."""

from django.conf import settings
from django.urls import path

from appkit.web import passcode_views, views


def development_patterns():
    """Addresses that exist only in development mode: the email check (FR9.5).
    Never routed on the laptop."""
    return [path("dev/email-check", views.dev_email_check, name="dev-email-check")]


urlpatterns = [
    path("sign-in", views.sign_in, name="sign-in"),
    path("sign-out", views.sign_out, name="sign-out"),
    # Invites (owner only; anyone else gets "page not found") and the one-time
    # link's set-password page. The route name, never the address, is what the
    # timing log records, so links stay out of logs (NFR3.3).
    path("invite", views.invite, name="invite"),
    # "Send a new link" beside a person; the email travels in the form body only.
    path("invite/new-link", views.invite_new_link, name="invite-new-link"),
    path("join/<str:link>", views.set_password, name="set-password"),
    path("assets/invite-link.js", views.invite_link_script, name="invite-link-script"),
    # The passcode lock. The first four work while the session is locked (ADR-007).
    path("passcode", passcode_views.passcode, name="passcode"),
    path("passcode/forgot", passcode_views.passcode_forgot, name="passcode-forgot"),
    path("passcode/new", passcode_views.passcode_new, name="passcode-new"),
    path("passcode/status", passcode_views.passcode_status, name="passcode-status"),
    path("passcode/settings", passcode_views.passcode_settings, name="passcode-settings"),
    path("passcode/set", passcode_views.passcode_set, name="passcode-set"),
    path("passcode/change", passcode_views.passcode_change, name="passcode-change"),
    path("passcode/turn-off", passcode_views.passcode_turn_off, name="passcode-turn-off"),
    path("assets/passcode-idle.js", views.passcode_idle_script, name="passcode-idle-script"),
    path("assets/passcode-eye.js", views.passcode_eye_script, name="passcode-eye-script"),
    path("assets/phone-copy.js", views.phone_copy_script, name="phone-copy-script"),
    path("assets/app.css", views.style_sheet, name="app-css"),
    path("assets/icon.svg", views.icon_svg_file, name="icon-svg"),
    path("assets/icon.png", views.icon_png_file, name="icon-png"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
]

if settings.IS_DEVELOPMENT:
    urlpatterns += development_patterns()
