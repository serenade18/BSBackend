from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.catalog.models import ProductVariant
from apps.core.models import TimeStamped

MAX_QTY = 5  # per line, as in the frontend


class CartItem(TimeStamped):
    """A signed-in buyer's cart line. Guests keep their cart in the browser and merge it on sign-in."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cart_items")
    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="+")
    variant_label = models.CharField(
        max_length=120, blank=True, help_text='The choice made, e.g. "256GB · Titanium Black"'
    )
    qty = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QTY)])

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "variant", "variant_label"], name="one_line_per_variant_choice"),
            models.CheckConstraint(condition=models.Q(qty__gte=1, qty__lte=MAX_QTY), name="cart_qty_1_to_5"),
        ]

    def __str__(self):
        return f"{self.qty} x {self.variant} ({self.variant_label or 'standard'})"

    @property
    def key(self) -> str:
        """The frontend's line key: "productId|variant", or just "productId"."""
        return f"{self.variant_id}|{self.variant_label}" if self.variant_label else str(self.variant_id)
