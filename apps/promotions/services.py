"""What a deal or a coupon takes off. The server decides both; the browser only shows them."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, Min, Prefetch, Q, QuerySet, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Coupon, Deal, DealItem

UNKNOWN = "We couldn't find that code. Check it and try again."
ENDED = "This code has ended."
USED_UP = "This code has been used up."
USED_BY_YOU = "You've already used this code."
SPEND_MORE = "Spend Ksh{amount:,} or more to use this code."
SPEND_MORE_OUTSIDE_DEALS = "Spend Ksh{amount:,} or more on items outside timed deals to use this code."
ONLY_DEALS = "This code can't be used on items in a timed deal."


# ---- Timed deals --------------------------------------------------------------------------------------


def with_live_deals(variants: QuerySet, now: datetime | None = None) -> QuerySet:
    """Loads each size's running deals in one query, for live_deal() below."""
    running = DealItem.objects.filter(deal__in=Deal.objects.live(now)).select_related("deal").order_by("price", "id")
    return variants.prefetch_related(Prefetch("deal_items", queryset=running, to_attr="live_deals"))


def live_deal(variant) -> DealItem | None:
    """The lowest running deal price, if it beats the size's own price."""
    if not hasattr(variant, "live_deals"):
        running = variant.deal_items.filter(deal__in=Deal.objects.live()).select_related("deal")
        variant.live_deals = list(running.order_by("price", "id"))
    best = variant.live_deals[0] if variant.live_deals else None
    return best if best and best.price < variant.price else None


def seconds_to_next_change(now: datetime | None = None) -> float | None:
    """Until the next deal starts or ends: how long a cached price can be trusted."""
    now = now or timezone.now()
    times = Deal.objects.filter(active=True, ends_at__gt=now).aggregate(
        start=Min("starts_at", filter=Q(starts_at__gt=now)), end=Min("ends_at")
    )
    upcoming = [t for t in times.values() if t]
    return (min(upcoming) - now).total_seconds() if upcoming else None


@transaction.atomic
def save_deal(deal: Deal, *, items: list[dict] | None = None, **fields) -> Deal:
    """`items` ([{variant, price}]) replaces the deal's products; leave it out to keep them."""
    for key, value in fields.items():
        setattr(deal, key, value)
    deal.save()
    if items is not None:
        deal.items.all().delete()
        DealItem.objects.bulk_create(DealItem(deal=deal, variant=i["variant"], price=i["price"]) for i in items)
    from apps.catalog import cache

    transaction.on_commit(cache.clear)  # again once it's visible to other requests
    return deal


# ---- Coupons ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    amount: int  # price x quantity
    in_deal: bool


@dataclass(frozen=True)
class Applied:
    coupon: Coupon
    discount: int  # off the items; free delivery is worked out from the fee


def normalise(code: str) -> str:
    return "".join((code or "").split()).upper()


def _uses(coupon: Coupon) -> QuerySet:
    """Orders that hold one of the coupon's uses: all but cancelled and failed ones."""
    from apps.orders.models import OrderStatus as S

    return coupon.orders.exclude(status__in=[S.CANCELLED, S.PAYMENT_FAILED])


def check_uses(coupon: Coupon, *, user=None, email: str = "", phone: str = "", exclude=None) -> None:
    uses = _uses(coupon)
    if exclude is not None:
        uses = uses.exclude(pk=exclude.pk)
    if coupon.usage_limit and uses.count() >= coupon.usage_limit:
        raise ValidationError({"coupon": [USED_UP]})
    who = Q()
    if user is not None and user.is_authenticated:
        who |= Q(user=user)
    if email:
        who |= Q(email__iexact=email)
    if phone:
        who |= Q(phone=phone)
    if coupon.per_customer and who and uses.filter(who).count() >= coupon.per_customer:
        raise ValidationError({"coupon": [USED_BY_YOU]})


def apply(
    code: str, lines: Iterable[Line], *, user=None, email: str = "", phone: str = "", lock: bool = False
) -> Applied:
    """The coupon and what it takes off these lines, or a ValidationError on `coupon` saying why not.
    `lock` (placing an order) holds the coupon, so two orders can't both take its last use."""
    coupons = Coupon.objects.select_for_update() if lock else Coupon.objects
    coupon = coupons.filter(code=normalise(code)).first()
    if coupon is None or coupon.state in ("off", "scheduled"):
        raise ValidationError({"coupon": [UNKNOWN]})
    if coupon.state == "ended":
        raise ValidationError({"coupon": [ENDED]})
    lines = list(lines)
    counted = sum(line.amount for line in lines if coupon.with_deals or not line.in_deal)
    if not counted:
        raise ValidationError({"coupon": [ONLY_DEALS]})
    if counted < coupon.min_spend:
        everything = sum(line.amount for line in lines)
        message = SPEND_MORE if counted == everything else SPEND_MORE_OUTSIDE_DEALS
        raise ValidationError({"coupon": [message.format(amount=coupon.min_spend)]})
    check_uses(coupon, user=user, email=email, phone=phone)

    if coupon.kind == Coupon.Kind.PERCENT:
        discount = counted * coupon.value // 100
        if coupon.max_discount:
            discount = min(discount, coupon.max_discount)
    elif coupon.kind == Coupon.Kind.FIXED:
        discount = min(coupon.value, counted)
    else:
        discount = 0
    # An order always leaves at least Ksh 1 to pay: M-Pesa and cards can't take a payment of nothing
    return Applied(coupon, min(discount, sum(line.amount for line in lines) - 1))


def coupon_rows() -> QuerySet[Coupon]:
    """For /admin: each code with its orders and what it has taken off."""
    from apps.orders.models import OrderStatus as S

    counted = ~Q(orders__status__in=[S.CANCELLED, S.PAYMENT_FAILED])
    return Coupon.objects.annotate(
        uses=Count("orders", filter=counted), given=Coalesce(Sum(F("orders__discount"), filter=counted), 0)
    )
