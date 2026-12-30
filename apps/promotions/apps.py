from django.apps import AppConfig


class PromotionsConfig(AppConfig):
    name = "apps.promotions"
    label = "promotions"
    verbose_name = "Promotions"

    def ready(self):
        from . import signals  # noqa: F401
