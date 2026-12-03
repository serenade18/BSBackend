"""Merchant rules. Staff manage stores from /admin through these."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from .models import Merchant

NAME_TAKEN = "A store with this name already exists."


def _check_name(name: str, exclude: Merchant | None = None) -> None:
    others = Merchant.objects.exclude(pk=exclude.pk) if exclude else Merchant.objects.all()
    if others.filter(name__iexact=name).exists():
        raise ValidationError({"name": [NAME_TAKEN]})


def _save(merchant: Merchant) -> Merchant:
    from apps.catalog.staff import ensure_brand  # the catalogue imports merchants, so import here

    try:
        with transaction.atomic():
            merchant.save()
            ensure_brand(merchant.brand)  # a store's brand is always in the brand list
    except IntegrityError:
        raise ValidationError({"name": [NAME_TAKEN]}) from None  # a store with this name was added just now
    return merchant


def create_merchant(*, name: str, brand: str, logo=None, **fields) -> Merchant:
    """New stores start approved unless a status is given."""
    name, brand = name.strip(), brand.strip()
    _check_name(name)
    merchant = Merchant(name=name, brand=brand, **fields)
    if logo is not None:
        merchant.logo = logo  # re-encoded when saved
    return _save(merchant)


def update_merchant(merchant: Merchant, *, remove_logo: bool = False, logo=None, **fields) -> Merchant:
    """Any of name, brand, status, contact_email, contact_phone, payout_reference; a new logo or remove_logo.
    The slug (the store's id) stays the same when the store is renamed."""
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        _check_name(fields["name"], exclude=merchant)
    if "brand" in fields:
        fields["brand"] = fields["brand"].strip()
    for key, value in fields.items():
        setattr(merchant, key, value)
    if logo is not None:
        merchant.logo = logo
    elif remove_logo and merchant.logo:
        merchant.logo.delete(save=False)
        merchant.logo = None
    return _save(merchant)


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


IN_USE = "{name} can't be deleted while it has {what}. Pause the store instead."


@transaction.atomic
def delete_merchant(merchant: Merchant) -> None:
    """Only a store with no products, orders or payouts (a store added by mistake). Otherwise pause it."""
    from apps.catalog.models import Product
    from apps.orders.models import OrderItem

    what = [label for label, used in (
        ("products", Product.objects.filter(merchant=merchant).exists()),
        ("orders", OrderItem.objects.filter(merchant=merchant).exists()),
        ("payouts", merchant.payouts.exists()),
    ) if used]  # fmt: skip
    if what:
        raise ValidationError({"detail": [IN_USE.format(name=merchant.name, what=" and ".join(what))]})
    logo = merchant.logo.name if merchant.logo else ""
    merchant.delete()
    if logo:
        storage = Merchant._meta.get_field("logo").storage
        transaction.on_commit(lambda: storage.delete(logo))
