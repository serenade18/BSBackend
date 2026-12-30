from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.text import slugify

from apps.core.fields import PhoneNumberField, UploadedImageField
from apps.core.images import reencode_if_new
from apps.core.models import TimeStamped

RESERVED_SLUGS = {"payouts"}  # /api/admin/merchants/payouts/


def unique_slug(name: str) -> str:
    """'Samsung Official Store' -> 'samsung-official-store' (with -2, -3… if taken). Kept when renamed."""
    base = slugify(name)[:130] or "store"
    if base in RESERVED_SLUGS:
        base = f"{base}-store"
    slug, n = base, 2
    while Merchant.objects.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


class MerchantQuerySet(models.QuerySet):
    def approved(self):
        """Stores whose products are listed and can be ordered."""
        return self.filter(status=Merchant.Status.APPROVED)


def seller_name(merchant: "Merchant | None") -> str:
    """Who an item is sold by. Always Bigstore, unless it runs as a marketplace (settings.MARKETPLACE)."""
    return merchant.name if settings.MARKETPLACE and merchant else "Bigstore"


class Merchant(TimeStamped):
    """An approved official brand store selling on Bigstore, e.g. "Samsung Official Store".

    A paused merchant's products drop out of listings and can't be ordered (the catalog and
    orders apps filter on Merchant.objects.approved()).
    """

    class Status(models.TextChoices):
        APPROVED = "approved", "Approved"
        PAUSED = "paused", "Paused"

    slug = models.SlugField(
        max_length=140, unique=True, blank=True, help_text="The store's id in the API (made from the name when saved)"
    )
    name = models.CharField(max_length=120, unique=True, help_text='Shown to buyers, e.g. "Samsung Official Store"')
    brand = models.CharField(max_length=60, help_text='e.g. "Samsung"')
    logo = UploadedImageField(
        upload_to="merchants/logos/", blank=True, width_field="logo_width", height_field="logo_height"
    )
    logo_width = models.PositiveIntegerField(null=True, blank=True, editable=False)
    logo_height = models.PositiveIntegerField(null=True, blank=True, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.APPROVED, db_index=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = PhoneNumberField(blank=True)
    payout_reference = models.CharField(
        max_length=120, blank=True, help_text="SasaPay or bank payout details (added later)"
    )
    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Bigstore's share of each sale, in percent. Copied onto each order item when the order is placed.",
    )
    staff = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="merchant_stores",
        help_text="People who will manage this store (merchant-scoped access comes later)",
    )

    objects = MerchantQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def is_approved(self) -> bool:
        return self.status == self.Status.APPROVED

    def clean(self):
        super().clean()
        self.name = self.name.strip()
        self.brand = self.brand.strip()
        self.contact_email = self.contact_email.strip().lower()

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self.name)
        reencode_if_new(self.logo)
        super().save(*args, **kwargs)


class Payout(TimeStamped):
    """Money Bigstore paid a store for its delivered sales (recorded by hand: SasaPay or bank transfer)."""

    class Method(models.TextChoices):
        SASAPAY = "sasapay", "SasaPay"
        BANK = "bank", "Bank transfer"
        MPESA = "mpesa", "M-Pesa"
        OTHER = "other", "Other"

    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name="payouts")
    amount = models.PositiveIntegerField(help_text="Whole Kenyan shillings")
    method = models.CharField(max_length=10, choices=Method.choices)
    reference = models.CharField(max_length=120, help_text="The SasaPay, M-Pesa or bank transaction reference")
    paid_on = models.DateField()
    note = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-paid_on", "-id"]

    def __str__(self):
        return f"KES {self.amount:,} to {self.merchant} on {self.paid_on}"
