from django.apps import AppConfig


class ContentConfig(AppConfig):
    name = "apps.content"
    label = "content"
    verbose_name = "Home page content"

    def ready(self):
        from . import signals  # noqa: F401  (clears the cached home page on save)
