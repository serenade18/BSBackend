from django.db import models

from apps.core.models import TimeStamped


class NotificationLog(TimeStamped):
    """One SMS or email. `key` is unique, so the same message is never queued twice (and Resend gets it
    as the idempotency key, so a retried task can't send the same email twice)."""

    class Channel(models.TextChoices):
        SMS = "sms", "SMS"
        EMAIL = "email", "Email"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    channel = models.CharField(max_length=5, choices=Channel.choices)
    to = models.CharField(max_length=120, help_text="Masked: 2547****678 or j***@example.com")
    template = models.CharField(max_length=40)
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="notifications"
    )
    key = models.CharField(max_length=160, unique=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.QUEUED, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_id = models.CharField(max_length=120, blank=True)
    error = models.CharField(max_length=500, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.channel} {self.template} to {self.to} ({self.status})"
