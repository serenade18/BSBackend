"""Merchant rules used by the other apps."""

from django.db import transaction

from .models import Merchant


@transaction.atomic
def set_status(merchant: Merchant, status: str) -> Merchant:
    """Approve or pause a store. Pausing hides its products and stops new orders for them;
    orders already placed are unaffected."""
    if status not in Merchant.Status.values:
        raise ValueError(f"Unknown merchant status: {status}")
    if merchant.status != status:
        merchant.status = status
        merchant.save(update_fields=["status", "updated_at"])
    return merchant
