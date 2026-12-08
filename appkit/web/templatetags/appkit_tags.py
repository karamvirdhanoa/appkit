"""The shared screens' tags: the menu, the scripts an app's signed-out pages load, the
home page's address and the page heading, all read from the `APPKIT_*` settings, and
the app's name, read from the identity file (BR1.6, BR3.7, BR3.8, functional-spec
W4, W4a, W4b; U2's BR2.4). They name no app page and no app name themselves."""

from django import template
from django.conf import settings
from django.urls import reverse
from django.utils.html import format_html_join

from appkit.access import pages
from appkit.core.identity import identity

register = template.Library()

PAGE_HEADING = "APPKIT_PAGE_HEADING"


@register.inclusion_tag("web/menu.html", takes_context=True)
def app_menu(context):
    """The menu: the app's own items in order, then the passcode link, "Signed in as"
    and the sign-out form. The passcode state is the page's own `passcode_lock_on`,
    already worked out for every page, so the menu adds no database query. The email
    is the signed-in account's own (S6, BR3.3); the forged-request token is passed
    through for the sign-out form."""
    items = [
        {"href": reverse(item["route"]), "label": item["label"], "test_id": item["test_id"]}
        for item in pages.menu_items()
    ]
    return {
        "items": items,
        "passcode_lock_on": context.get("passcode_lock_on", False),
        # The page's own request: the project adds no request to page contexts.
        "signed_in_email": context.request.user.email,
        "csrf_token": context.get("csrf_token"),
    }


@register.simple_tag
def signed_out_scripts():
    """One script element per name in the app's signed-out scripts setting, one per
    line, each address escaped."""
    return format_html_join(
        "\n",
        '<script src="{}"></script>',
        ((reverse(name),) for name in pages.signed_out_scripts()),
    )


@register.simple_tag
def home_page_url():
    """The app's home page address (APPKIT_HOME_PAGE)."""
    return reverse(pages.home_page())


@register.simple_tag
def app_name():
    """The app's name from the identity file, for page titles and the home-screen
    title (BR2.4). Escaped like any other value."""
    return identity().app_name


@register.simple_tag
def page_heading():
    """The heading of the shared sign-in and passcode pages (APPKIT_PAGE_HEADING),
    which may be longer than the app's name."""
    return str(getattr(settings, PAGE_HEADING, "") or identity().app_name)
