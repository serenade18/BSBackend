"""Delivery fees, identical to the frontend's deliveryQuote() in src/lib/checkout.ts."""

from collections.abc import Iterable
from dataclasses import dataclass

from django.core.cache import cache
from django.core.exceptions import ValidationError

from apps.catalog import services as catalog

from .models import CACHE_KEY, DeliveryRate

CHOOSE_COUNTY = "Choose your county."
EMPTY = "Add something to your cart first."
UNAVAILABLE = "{name} is no longer available. Remove it from your cart."
UNKNOWN = "One of the items in your cart is no longer available. Remove it and try again."
COMING_SOON = "{name} isn't on sale yet. Remove it from your cart."

CACHE_TTL = 5 * 60


@dataclass(frozen=True)
class Quote:
    fee: int
    eta: str


def rates() -> DeliveryRate:
    """The current rates (cached 5 minutes; saving them clears the cache)."""
    cached = cache.get(CACHE_KEY)
    if cached is None:
        cached = DeliveryRate.get_solo()
        cache.set(CACHE_KEY, cached, CACHE_TTL)
    return cached


def quote(method: str, county: str, merchant_count: int, subtotal: int, rate: DeliveryRate | None = None) -> Quote:
    """Pickup: free. Delivery: free from `free_over` (when set), else the Nairobi or other-county fee
    times the number of stores shipping (each ships separately). The ETA comes from the same zone."""
    rate = rate or rates()
    if method == "pickup":
        return Quote(0, rate.pickup_eta)
    if not county:
        raise ValidationError({"county": [CHOOSE_COUNTY]})
    nairobi = county == "Nairobi"
    eta = rate.nairobi_eta if nairobi else rate.other_eta
    if rate.free_over > 0 and subtotal >= rate.free_over:
        return Quote(0, eta)
    return Quote((rate.nairobi_fee if nairobi else rate.other_fee) * max(merchant_count, 1), eta)


def quote_items(method: str, county: str, items: Iterable[dict]) -> Quote:
    """Quote for cart items [{product_id, qty}], with prices and stores taken from the catalogue
    (never from the client). Items must be on sale: visible, from an approved store, not coming soon."""
    items = list(items)
    if not items:
        raise ValidationError({"items": [EMPTY]})
    by_id = {v.id: v for v in catalog.visible_variants().filter(id__in=[i["product_id"] for i in items])}
    subtotal, merchants = 0, set()
    for item in items:
        variant = by_id.get(item["product_id"])
        if variant is None:
            raise ValidationError({"items": [UNKNOWN]})
        if catalog.is_coming_soon(variant):
            raise ValidationError({"items": [COMING_SOON.format(name=variant.name)]})
        subtotal += variant.price * item["qty"]
        merchants.add(variant.product.merchant_id)
    return quote(method, county, len(merchants), subtotal)
