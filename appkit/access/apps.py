from django.apps import AppConfig
from django.core import checks

# The framework check's id for an unknown page name (BR3.6, functional-spec W3).
PAGE_NAMES_CHECK_ID = "access.E001"


def page_names_check(app_configs, **kwargs):
    """Every page name in the page-list settings, the home page, the menu and the
    signed-out scripts must exist, so tests and management commands stop on a wrong
    one too. `start_check` runs the same check before the app starts."""
    from appkit.access.pages import check_page_names

    return [checks.Error(problem, id=PAGE_NAMES_CHECK_ID) for problem in check_page_names()]


class AccessConfig(AppConfig):
    # The code lives in the kit; the app label, tables and migrations stay "access" (BR2.3).
    name = "appkit.access"
    label = "access"

    def ready(self):
        from axes.signals import user_locked_out

        from appkit.access.guess_limit import log_lockout
        from appkit.core.identity import identity

        # "<log_prefix>_signin_locked": internal, never shown.
        dispatch_uid = f"{identity().log_prefix}_signin_locked"
        user_locked_out.connect(log_lockout, dispatch_uid=dispatch_uid)
        checks.register(page_names_check, checks.Tags.urls)
