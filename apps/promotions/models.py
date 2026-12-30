"""Timed deals (a lower price for chosen products between two times) and coupons (a code typed in the cart)."""

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import TimeStamped


def _state(active: bool, starts_at, ends_at, now=None) -> str:
    now = now or timezone.now()
    if ends_at and ends_at <= now:
        return "ended"
    if not active:
        return "off"
    return "scheduled" if starts_at and starts_at > now else "live"


class DealQuerySet(models.QuerySet):
    def live(self, now=None):
        now = now or timezone.now()
        return self.filter(active=True, starts_at__lte=now, ends_at__gt=now)


class Deal(TimeStamped):
    name = models.CharField(max_length=60, help_text='Shown to buyers, e.g. "Weekend deals"')
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(db_index=True)
    active = models.BooleanField(default=True, help_text="Off: the deal doesn't run, whatever its dates")

    objects = DealQuerySet.as_manager()

    class Meta:
        ordering = ["-starts_at", "-id"]
        constraints = [models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="deal_ends_after_start")]

    def __str__(self):
        return self.name

    @property
    def state(self) -> str:
        return _state(self.active, self.starts_at, self.ends_at)


class DealItem(models.Model):
    """One size's price in a deal. Ignored while it isn't below the size's own price."""

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.CASCADE, related_name="deal_items")
    price = models.PositiveIntegerField(validators=[MinValueValidator(1)], help_text="Ksh, during the deal")

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["deal", "variant"], name="one_price_per_size_in_a_deal")]

    def __str__(self):
        return f"{self.deal}: {self.variant_id} at {self.price}"


class Coupon(TimeStamped):
    """How often a code has been used is counted from its orders, so a cancelled order gives its use back."""

    class Kind(models.TextChoices):
        PERCENT = "percent", "Percent off"
        FIXED = "fixed", "Amount off"
        FREE_DELIVERY = "free_delivery", "Free delivery"

    code = models.CharField(max_length=24, unique=True, help_text="Capitals and digits, e.g. KARIBU10")
    kind = models.CharField(max_length=14, choices=Kind.choices, default=Kind.PERCENT)
    value = models.PositiveIntegerField(default=0, help_text="Percent, or Ksh. 0 for free delivery")
    max_discount = models.PositiveIntegerField(default=0, help_text="Most a percent code takes off, Ksh; 0: no limit")
    min_spend = models.PositiveIntegerField(default=0, help_text="Ksh of items, before delivery; 0: none")
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(default=0, help_text="Orders in all; 0: no limit")
    per_customer = models.PositiveIntegerField(
        default=1, validators=[MaxValueValidator(1000)], help_text="Orders per buyer; 0: no limit"
    )
    with_deals = models.BooleanField(default=False, help_text="Also takes money off items already in a timed deal")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.code

    @property
    def state(self) -> str:
        return _state(self.active, self.starts_at, self.ends_at)
