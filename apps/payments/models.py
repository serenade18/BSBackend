from django.db import models

from apps.core.fields import PhoneNumberField
from apps.core.models import TimeStamped
from apps.orders.models import Order


class Payment(TimeStamped):
    """One attempt to pay for an order. An order can have several (a retry after a failure is a new one).

    Only payments.services.confirm_payment() marks a payment succeeded, from the provider's own answer
    (SasaPay's status API, Paystack's verify), never from a callback body alone. The exception is pay on delivery:
    staff record what was collected (payments.services.record_collection).
    """

    class Provider(models.TextChoices):
        SASAPAY = "sasapay", "SasaPay (M-Pesa)"
        PAYSTACK = "paystack", "Paystack (card)"
        COLLECTED = "collected", "Paid on delivery"

    class PaidWith(models.TextChoices):
        CASH = "cash", "Cash"
        MPESA = "mpesa", "M-Pesa"
        CARD = "card", "Card"
        POSTAPAY = "postapay", "PostaPay"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")
    provider = models.CharField(max_length=10, choices=Provider.choices)
    method = models.CharField(max_length=10, choices=Order.PaymentMethod.choices)
    amount = models.PositiveIntegerField(help_text="Ksh: the order total when the attempt started")
    paid_with = models.CharField(max_length=10, choices=PaidWith.choices, blank=True, help_text="Pay on delivery only")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    phone = PhoneNumberField(blank=True)
    reference = models.CharField(max_length=40, unique=True, help_text="Ours, e.g. BS2612014795-1")
    provider_request_id = models.CharField(max_length=120, blank=True, db_index=True,
                                           help_text="SasaPay CheckoutRequestID / Paystack access_code")  # fmt: skip
    provider_transaction_id = models.CharField(
        max_length=120, blank=True, help_text="SasaPay transaction code / Paystack transaction id"
    )
    receipt = models.CharField(max_length=60, blank=True, help_text="The M-Pesa receipt shown to the buyer")
    redirect_url = models.URLField(max_length=500, blank=True, help_text="Paystack's hosted card page")
    raw_request = models.JSONField(default=dict, blank=True)
    raw_callback = models.JSONField(default=dict, blank=True)
    raw_verification = models.JSONField(default=dict, blank=True)
    failure_reason = models.CharField(max_length=300, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["provider", "status", "created_at"])]

    def __str__(self):
        return f"{self.reference} ({self.status})"
