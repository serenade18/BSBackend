"""What Bigstore owes each store, the payouts recorded against it, and monthly statements.

A store earns from its items in **delivered** orders (cancelled items don't count). Bigstore keeps the
commission that was copied onto each item when it was ordered (rounded to the shilling per item). The balance
is earnings minus payouts. A delivered order counts in the month it was delivered.
"""

import calendar
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, OuterRef, Subquery, Sum
from django.utils import timezone

from .models import Merchant, Payout

ENTER_AMOUNT = "Enter the amount paid, in shillings."
ENTER_REFERENCE = "Enter the transaction reference, like the SasaPay or bank reference."
FUTURE_DATE = "The payout date can't be in the future."
MORE_THAN_OWED = "That's more than the {owed} Bigstore owes {store}."
BAD_MONTH = "Choose a month, like 2026-11."


def _commission(line_total: int, rate: Decimal) -> int:
    return int((Decimal(line_total) * rate / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def delivered_items(merchant: Merchant | None = None):
    """Items of delivered orders, each with the moment its order was delivered."""
    from apps.orders.models import OrderEvent, OrderItem, OrderStatus

    delivered_at = (
        OrderEvent.objects.filter(order=OuterRef("order"), to_status=OrderStatus.DELIVERED)
        .order_by("-at")
        .values("at")[:1]
    )
    qs = (
        OrderItem.objects.filter(order__status=OrderStatus.DELIVERED)
        .exclude(fulfilment_status=OrderItem.Fulfilment.CANCELLED)
        .annotate(delivered_at=Subquery(delivered_at))
        .select_related("order")
    )
    return qs.filter(merchant=merchant) if merchant else qs


def _earnings(items) -> dict[int, dict]:
    """merchant pk -> {sales, commission}"""
    out: dict[int, dict] = {}
    for item in items.select_related(None).only("merchant_id", "price", "qty", "commission_rate"):
        if item.merchant_id is None:
            continue  # sold by Bigstore itself: nothing to pay out
        row = out.setdefault(item.merchant_id, {"sales": 0, "commission": 0})
        row["sales"] += item.line_total
        row["commission"] += _commission(item.line_total, item.commission_rate)
    return out


def balances() -> list[dict]:
    """Every store with its delivered sales, commission, earnings (net), payouts and the balance owed."""
    earned = _earnings(delivered_items())
    paid = dict(Payout.objects.values("merchant").annotate(total=Sum("amount")).values_list("merchant", "total"))
    last = dict(Payout.objects.values("merchant").annotate(on=Max("paid_on")).values_list("merchant", "on"))
    rows = []
    for m in Merchant.objects.order_by("name"):
        e = earned.get(m.pk, {"sales": 0, "commission": 0})
        net, out = e["sales"] - e["commission"], paid.get(m.pk, 0)
        rows.append({"merchant": m, "sales": e["sales"], "commission": e["commission"], "net": net,
                     "paid": out, "balance": net - out, "last_payout": last.get(m.pk)})  # fmt: skip
    return rows


def balance_of(merchant: Merchant) -> int:
    e = _earnings(delivered_items(merchant)).get(merchant.pk, {"sales": 0, "commission": 0})
    paid = merchant.payouts.aggregate(total=Sum("amount"))["total"] or 0
    return e["sales"] - e["commission"] - paid


@transaction.atomic
def record_payout(merchant: Merchant, *, amount: int, method: str, reference: str, paid_on: dt.date, note: str = "",
                  by=None) -> Payout:  # fmt: skip
    from apps.notifications.services import money

    merchant = Merchant.objects.select_for_update().get(pk=merchant.pk)  # one payout at a time per store
    errors = {}
    if amount < 1:
        errors["amount"] = [ENTER_AMOUNT]
    if not reference.strip():
        errors["reference"] = [ENTER_REFERENCE]
    if paid_on > timezone.localdate():
        errors["paid_on"] = [FUTURE_DATE]
    if not errors:
        owed = balance_of(merchant)
        if amount > owed:
            errors["amount"] = [MORE_THAN_OWED.format(owed=money(max(owed, 0)), store=merchant.name)]
    if errors:
        raise ValidationError(errors)
    return Payout.objects.create(merchant=merchant, amount=amount, method=method, reference=reference.strip(),
                                 paid_on=paid_on, note=note.strip(), recorded_by=by)  # fmt: skip


def parse_month(value: str) -> dt.date:
    try:
        year, month = (int(x) for x in (value or "").split("-"))
        return dt.date(year, month, 1)
    except (ValueError, TypeError):
        raise ValidationError({"month": [BAD_MONTH]}) from None


def statement(merchant: Merchant, month: dt.date) -> dict:
    """One store's month: each delivered order (its items only), payouts, and opening/closing balances."""
    tz = timezone.get_current_timezone()
    start = dt.datetime.combine(month, dt.time.min, tzinfo=tz)
    end_day = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    end = dt.datetime.combine(end_day + dt.timedelta(days=1), dt.time.min, tzinfo=tz)

    items = delivered_items(merchant)
    before = _earnings(items.filter(delivered_at__lt=start)).get(merchant.pk, {"sales": 0, "commission": 0})
    paid_before = merchant.payouts.filter(paid_on__lt=month).aggregate(t=Sum("amount"))["t"] or 0
    opening = before["sales"] - before["commission"] - paid_before

    orders: dict[int, dict] = {}
    for item in items.filter(delivered_at__gte=start, delivered_at__lt=end).order_by("delivered_at", "order_id", "id"):
        row = orders.setdefault(item.order_id, {"order": item.order.number, "delivered_at": item.delivered_at,
                                                "items": [], "sales": 0, "commission": 0})  # fmt: skip
        row["items"].append(f"{item.qty} x {item.name}" + (f" ({item.variant_label})" if item.variant_label else ""))
        row["sales"] += item.line_total
        row["commission"] += _commission(item.line_total, item.commission_rate)
    lines = [{**r, "net": r["sales"] - r["commission"]} for r in orders.values()]
    payouts = list(merchant.payouts.filter(paid_on__gte=month, paid_on__lte=end_day).order_by("paid_on", "id"))
    totals = {
        "sales": sum(r["sales"] for r in lines),
        "commission": sum(r["commission"] for r in lines),
        "net": sum(r["net"] for r in lines),
        "paid": sum(p.amount for p in payouts),
    }
    return {"merchant": merchant, "month": month.strftime("%Y-%m"), "opening": opening, "lines": lines,
            "payouts": payouts, "totals": totals, "closing": opening + totals["net"] - totals["paid"]}  # fmt: skip
