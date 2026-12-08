from django.apps import AppConfig


class HealthConfig(AppConfig):
    # The code lives in the kit; the app label stays "health" (BR2.3).
    name = "appkit.health"
    label = "health"
