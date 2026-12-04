from django.conf import settings
from django.db import models


class ConfigValue(models.Model):
    """A key set in /admin. Secrets are stored encrypted (apps.integrations.config)."""

    key = models.CharField(max_length=60, unique=True)
    value = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return self.key
