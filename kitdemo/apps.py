from django.apps import AppConfig


class KitDemoConfig(AppConfig):
    """The kit's test-only example app: one per-person record and one child record,
    to prove the shared base (functional-spec "Where things sit"). Never shipped."""

    name = "kitdemo"
    default_auto_field = "django.db.models.BigAutoField"
