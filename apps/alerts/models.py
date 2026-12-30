import secrets

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStamped


def new_token() -> str:
    return secrets.token_hex(16)


class ProductAlert(TimeStamped):
    """One message a shopper asked for: when something is available, or when its price drops. Once it's sent the
    alert is over; cancelling deletes the row."""

    class Kind(models.TextChoices):
        STOCK = "stock", "When it's available"
        PRICE = "price", "When the price drops"

    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.CASCADE, related_name="alerts")
    kind = models.CharField(max_length=5, choices=Kind.choices)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=12, blank=True, help_text="2547XXXXXXXX. Either this or the email")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="product_alerts"
    )
    from_price = models.PositiveIntegerField(default=0, help_text="The price on screen when they asked (price alerts)")
    token = models.CharField(max_length=32, unique=True, default=new_token, help_text="Lets a guest cancel it")
    notified_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["variant", "kind", "email", "phone"],
                condition=Q(notified_at__isnull=True),
                name="one_waiting_alert_each",
            ),
            models.CheckConstraint(
                condition=(Q(email="") & ~Q(phone="")) | (~Q(email="") & Q(phone="")), name="alert_email_or_phone"
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.variant}"
