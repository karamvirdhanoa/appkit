"""The kit's test project's addresses: the kit's shared screens, then the example app's.
Kept as one include, as an app's are, so code that reads `url_patterns[0].url_patterns`
sees every address."""

from django.urls import include, path

from appkit.web import urls as web_urls
from kitdemo import urls as kitdemo_urls

urlpatterns = [
    path("", include(web_urls.urlpatterns + kitdemo_urls.urlpatterns)),
]
