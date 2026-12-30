"""Delivery fees, identical to the frontend's deliveryQuote() in src/lib/checkout.ts."""

from collections.abc import Iterable
from dataclasses import dataclass

from django.core.cache import cache
from django.core.exceptions import ValidationError

from apps.catalog import services as catalog

from .models import CACHE_KEY, DeliveryRate, PayOnDelivery, PickupPoint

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


def quote(
    method: str, county: str, subtotal: int, rate: DeliveryRate | None = None, point: PickupPoint | None = None
) -> Quote:
    """Pickup: the point's fee (free without points). Delivery: free from `free_over` (when set), else the
    Nairobi or other-county fee, once per order whatever is in it. The ETA comes from the same zone."""
    rate = rate or rates()
    if method == "pickup":
        if point is None:
            return Quote(0, rate.pickup_eta)
        return Quote(0 if rate.free_over > 0 and subtotal >= rate.free_over else point.fee, point.eta)
    if not county:
        raise ValidationError({"county": [CHOOSE_COUNTY]})
    nairobi = county == "Nairobi"
    eta = rate.nairobi_eta if nairobi else rate.other_eta
    if rate.free_over > 0 and subtotal >= rate.free_over:
        return Quote(0, eta)
    return Quote(rate.nairobi_fee if nairobi else rate.other_fee, eta)


def quote_items(method: str, county: str, items: Iterable[dict]) -> Quote:
    """Quote for cart items [{product_id, qty}], with prices taken from the catalogue (never from the
    client). Items must be on sale: visible and not coming soon."""
    items = list(items)
    if not items:
        raise ValidationError({"items": [EMPTY]})
    by_id = {v.id: v for v in catalog.visible_variants().filter(id__in=[i["product_id"] for i in items])}
    subtotal = 0
    for item in items:
        variant = by_id.get(item["product_id"])
        if variant is None:
            raise ValidationError({"items": [UNKNOWN]})
        if catalog.is_coming_soon(variant):
            raise ValidationError({"items": [COMING_SOON.format(name=variant.name)]})
        subtotal += catalog.shown_price(variant)[0] * item["qty"]
    return quote(method, county, subtotal)


# ---- Pickup points and pay on delivery -----------------------------------------------------------------

CHOOSE_POINT = "Choose a pickup point."
POINT_CLOSED = "That pickup point isn't available now. Choose another one."
COD_OFF = "Pay on delivery isn't available now. Choose M-Pesa or card."
COD_NOT_HOME = "Pay on delivery is only for pickup points. Choose a pickup point, or pay with M-Pesa or card."
COD_NOT_HERE = "This pickup point can't take payments. Choose another one, or pay with M-Pesa or card."
COD_TOO_MUCH = "Pay on delivery is for orders up to Ksh{amount:,}. Pay with M-Pesa or card."


def chosen_point(point_id: int | None) -> PickupPoint | None:
    """The active point the buyer chose. Before any are set up, pickup is from "our store", with none to choose."""
    if point_id is None:
        if PickupPoint.objects.filter(active=True).exists():
            raise ValidationError({"pickup_point": [CHOOSE_POINT]})
        return None
    point = PickupPoint.objects.filter(pk=point_id, active=True).first()
    if point is None:
        raise ValidationError({"pickup_point": [POINT_CLOSED]})
    return point


def check_pay_on_delivery(method: str, point: PickupPoint | None, total: int) -> None:
    rules = PayOnDelivery.get_solo()
    problem = ""
    if not rules.enabled:
        problem = COD_OFF
    elif method != "pickup" and not rules.home_delivery:
        problem = COD_NOT_HOME
    elif method == "pickup" and point is not None and not point.pay_on_collection:
        problem = COD_NOT_HERE
    elif rules.max_total and total > rules.max_total:
        problem = COD_TOO_MUCH.format(amount=rules.max_total)
    if problem:
        raise ValidationError({"payment": [problem]})
