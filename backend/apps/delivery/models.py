from django.core.cache import cache
from django.db import models

from apps.core.models import TimeStamped

CACHE_KEY = "delivery:rates"


class DeliveryRate(TimeStamped):
    """The one set of delivery rates (always row 1; use DeliveryRate.get_solo()).

    Fees are per merchant shipment: each store ships its own items. The defaults are PLACEHOLDERS;
    Bigstore staff set the real values in /admin → Settings.
    """

    nairobi_fee = models.PositiveIntegerField(default=300, help_text="Ksh per shipment within Nairobi")
    nairobi_eta = models.CharField(max_length=60, default="1–2 business days")
    other_fee = models.PositiveIntegerField(default=600, help_text="Ksh per shipment to other counties")
    other_eta = models.CharField(max_length=60, default="2–4 business days")
    pickup_eta = models.CharField(max_length=60, default="Ready in 1 business day")
    free_over = models.PositiveIntegerField(default=0, help_text="Free delivery from this order subtotal; 0 = never")

    class Meta:
        verbose_name = "delivery rates"
        verbose_name_plural = "delivery rates"

    def __str__(self):
        return "Delivery rates"

    @classmethod
    def get_solo(cls) -> "DeliveryRate":
        rates, _ = cls.objects.get_or_create(pk=1)
        return rates

    def save(self, *args, **kwargs):
        self.pk = 1  # there is only ever one row
        super().save(*args, **kwargs)
        cache.delete(CACHE_KEY)

    def delete(self, *args, **kwargs):  # pragma: no cover - never deleted, only edited
        raise RuntimeError("Delivery rates can't be deleted; edit them instead.")
