from django.apps import AppConfig


class WebConfig(AppConfig):
    # The code lives in the kit; the app label stays "web" (BR2.3).
    name = "appkit.web"
    label = "web"
