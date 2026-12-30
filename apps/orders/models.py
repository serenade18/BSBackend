"""Orders, their items (copied at the moment of purchase) and their status history."""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.catalog.models import ProductVariant
from apps.core.fields import PhoneNumberField
from apps.core.kenya import COUNTY_CHOICES
from apps.core.models import TimeStamped
from apps.merchants.models import Merchant, seller_name


class OrderStatus(models.TextChoices):
    AWAITING_PAYMENT = "awaiting_payment", "Awaiting payment"
    PAYMENT_FAILED = "payment_failed", "Payment failed"
    PLACED = "placed", "Placed"
    CONFIRMED = "confirmed", "Confirmed"
    SHIPPED = "shipped", "Shipped"
    DELIVERED = "delivered", "Delivered"
    CANCELLED = "cancelled", "Cancelled"


class VatSettings(TimeStamped):
    """Whether Bigstore charges VAT (always row 1; use get_solo()). Prices already include it, so it never changes
    what a buyer pays: it's worked out of the total. Off until staff enter the KRA PIN in /admin → Settings."""

    enabled = models.BooleanField(default=False)
    rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("16"), help_text="Percent")
    pin = models.CharField(max_length=11, blank=True, help_text="The business's KRA PIN, printed on invoices")

    class Meta:
        verbose_name = verbose_name_plural = "VAT settings"

    def __str__(self):
        return f"VAT {self.rate}%" if self.enabled else "VAT off"

    @classmethod
    def get_solo(cls) -> "VatSettings":
        return cls.objects.get_or_create(pk=1)[0]

    def save(self, *args, **kwargs):
        self.pk = 1  # there is only ever one row
        super().save(*args, **kwargs)

    def on_order(self, total: int) -> dict:
        """The VAT fields of a new order: a copy, so changing the settings never changes old invoices."""
        if not self.enabled:
            return {}
        amount = (total * self.rate / (100 + self.rate)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return {"vat_rate": self.rate, "vat_amount": int(amount), "seller_pin": self.pin}


class Order(TimeStamped):
    class DeliveryMethod(models.TextChoices):
        DELIVERY = "delivery", "Delivery"
        PICKUP = "pickup", "Pickup"

    class PaymentMethod(models.TextChoices):
        MPESA = "mpesa", "M-Pesa"
        CARD = "card", "Card"
        COD = "cod", "Pay on delivery"

    number = models.CharField(max_length=20, unique=True, help_text="BS-YYMMDD-NNNN")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders",
        help_text="Empty for guest checkout",
    )  # fmt: skip

    # Contact, as entered at checkout
    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = PhoneNumberField()

    # Delivery: a copy of the address (later address-book edits don't change orders)
    delivery_method = models.CharField(max_length=10, choices=DeliveryMethod.choices)
    county = models.CharField(max_length=40, choices=COUNTY_CHOICES, blank=True)
    town = models.CharField(max_length=80, blank=True)
    address = models.CharField(max_length=200, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    delivery_eta = models.CharField(max_length=60)
    # Pickup: the point, and a copy of it as it was when ordered
    pickup_point = models.ForeignKey(
        "delivery.PickupPoint", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders_here"
    )
    pickup_name = models.CharField(max_length=80, blank=True)
    pickup_address = models.CharField(max_length=300, blank=True)
    pickup_phone = models.CharField(max_length=30, blank=True)
    pickup_hours = models.CharField(max_length=120, blank=True)

    # Money: whole Kenyan shillings, all computed on the server
    subtotal = models.PositiveIntegerField()
    savings = models.PositiveIntegerField(default=0)
    delivery_fee = models.PositiveIntegerField(default=0)
    discount = models.PositiveIntegerField(default=0, help_text="Taken off by the coupon")
    coupon = models.ForeignKey(
        "promotions.Coupon", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders"
    )
    coupon_code = models.CharField(max_length=24, blank=True, help_text="A copy, kept if the coupon is deleted")
    total = models.PositiveIntegerField()
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0, help_text="Percent; 0: no VAT")
    vat_amount = models.PositiveIntegerField(default=0, help_text="Already in the total, not added to it")
    seller_pin = models.CharField(max_length=11, blank=True, help_text="Bigstore's KRA PIN when it was ordered")

    status = models.CharField(
        max_length=20, choices=OrderStatus.choices, default=OrderStatus.AWAITING_PAYMENT, db_index=True
    )
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices)
    payment_phone = PhoneNumberField(blank=True, help_text="The M-Pesa number the payment prompt goes to")
    placed_at = models.DateTimeField(default=timezone.now, db_index=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    refund_due = models.BooleanField(default=False, help_text="Cancelled after payment: refund by hand (for now)")
    cancelled_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-placed_at", "-id"]
        indexes = [models.Index(fields=["user", "-placed_at"])]

    def __str__(self):
        return self.number

    @property
    def is_pickup(self) -> bool:
        return self.delivery_method == self.DeliveryMethod.PICKUP

    @property
    def is_cod(self) -> bool:
        return self.payment_method == self.PaymentMethod.COD

    @property
    def to_collect(self) -> int:
        """What the buyer still pays when they get the order (0: paid already, or paid online)."""
        return self.total if self.is_cod and self.paid_at is None and self.status != OrderStatus.CANCELLED else 0


class OrderItem(TimeStamped):
    class Fulfilment(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="+")
    merchant = models.ForeignKey(
        Merchant, on_delete=models.PROTECT, related_name="order_items", null=True, blank=True,
        help_text="Blank: sold by Bigstore itself (no store payout)",
    )  # fmt: skip
    # Copies, so the order reads the same if the product changes later
    name = models.CharField(max_length=160)
    variant_label = models.CharField(max_length=120, blank=True)
    price = models.PositiveIntegerField()
    compare_at_price = models.PositiveIntegerField(null=True, blank=True)
    image_url = models.URLField(max_length=500, blank=True)
    qty = models.PositiveSmallIntegerField()
    fulfilment_status = models.CharField(max_length=12, choices=Fulfilment.choices, default=Fulfilment.PENDING)
    commission_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, help_text="The store's commission (percent) when it was ordered"
    )

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.qty} x {self.name}"

    @property
    def line_total(self) -> int:
        return self.price * self.qty

    @property
    def seller(self) -> str:
        return seller_name(self.merchant)


class OrderEvent(models.Model):
    """One status change. from_status is blank for the order being created; `by` empty = the system."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    from_status = models.CharField(max_length=20, choices=OrderStatus.choices, blank=True)
    to_status = models.CharField(max_length=20, choices=OrderStatus.choices)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["at", "id"]

    def __str__(self):
        return f"{self.order}: {self.from_status or 'new'} -> {self.to_status}"
