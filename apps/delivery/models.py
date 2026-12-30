from django.core.cache import cache
from django.db import models

from apps.core.kenya import COUNTY_CHOICES
from apps.core.models import TimeStamped

CACHE_KEY = "delivery:rates"


class DeliveryRate(TimeStamped):
    """The one set of delivery rates (always row 1; use DeliveryRate.get_solo()).

    Fees are per order, whatever is in it. The defaults are PLACEHOLDERS;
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


class PickupPoint(TimeStamped):
    """Where buyers can collect an order: a Bigstore shop, a Posta branch, or any other partner's counter."""

    name = models.CharField(max_length=80)
    operator = models.CharField(max_length=40, default="Bigstore", help_text="Who runs it, e.g. Posta Kenya")
    code = models.CharField(max_length=30, blank=True, help_text="The operator's own branch code")
    county = models.CharField(max_length=40, choices=COUNTY_CHOICES)
    town = models.CharField(max_length=80)
    address = models.CharField(max_length=160, blank=True, help_text="Building, street or landmark")
    phone = models.CharField(max_length=30, blank=True)
    hours = models.CharField(max_length=120, blank=True, help_text="e.g. Mon to Fri 8 am to 5 pm")
    fee = models.PositiveIntegerField(default=0, help_text="Ksh per order; 0 = free")
    eta = models.CharField(max_length=60, default="Ready in 2–4 business days")
    pay_on_collection = models.BooleanField(default=True, help_text="Can take the buyer's payment")
    active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["county", "town", "name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["operator", "county", "town", "name"], name="one_point_per_name")
        ]

    def __str__(self):
        return f"{self.name}, {self.town}"

    @property
    def place(self) -> str:
        """ "Kenyatta Avenue, Nairobi" (a town that is also the county is written once)."""
        return ", ".join(dict.fromkeys(p for p in (self.address, self.town, self.county) if p))


class PayOnDelivery(TimeStamped):
    """Whether buyers may pay when they get the order (always row 1; use get_solo()). Off until staff switch it on."""

    enabled = models.BooleanField(default=False)
    home_delivery = models.BooleanField(default=False, help_text="Also for home and office delivery")
    max_total = models.PositiveIntegerField(default=0, help_text="Largest order total, in Ksh; 0 = no limit")

    class Meta:
        verbose_name = verbose_name_plural = "pay on delivery settings"

    def __str__(self):
        return "Pay on delivery " + ("on" if self.enabled else "off")

    @classmethod
    def get_solo(cls) -> "PayOnDelivery":
        return cls.objects.get_or_create(pk=1)[0]

    def save(self, *args, **kwargs):
        self.pk = 1  # there is only ever one row
        super().save(*args, **kwargs)
