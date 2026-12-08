"""The test project's addresses plus one made-up address where the journal serves its
signed-out page script (`/assets/entries.js`), so the shared sign-in page can name a
signed-out script exactly as the journal's does (APPKIT_SIGNED_OUT_SCRIPTS takes
route names). Only reversed, never fetched: the view answers "not found"."""

from django.http import Http404
from django.urls import path

from kitproject.urls import urlpatterns as kit_patterns


def made_up_script(request):
    raise Http404


urlpatterns = [
    *kit_patterns,
    path("assets/entries.js", made_up_script, name="entries-script"),
]
