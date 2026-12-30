"""Numbers and lists for the Next.js /admin (staff only). No models of its own: it reads orders, payments,
the catalogue and accounts, and changes them only through their own services.

Revenue everywhere = totals of paid, non-cancelled orders. Days are Nairobi days.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, Max, Min, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.functions import Coalesce, Lower, TruncDate
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Category, Product, ProductVariant
from apps.core.phone import normalize_phone
from apps.merchants.models import seller_name
from apps.orders import services as orders
from apps.orders.models import Order, OrderItem, OrderStatus

S = OrderStatus
LOW_STOCK = 5
OPEN = (S.PLACED, S.CONFIRMED)  # "to fulfil"
STAFF_CAN_SET = (S.CONFIRMED, S.SHIPPED, S.DELIVERED, S.CANCELLED)
PAYMENT_DRIVEN = "Orders become placed or payment failed from the payment provider's answer, not by hand."
PERIODS = ("today", "week", "month", "all")


def paid_orders() -> QuerySet[Order]:
    return Order.objects.filter(paid_at__isnull=False).exclude(status=S.CANCELLED)


def _since(period: str, now=None):
    now = timezone.localtime(now or timezone.now())
    if period == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "week":
        return now - timedelta(days=7)
    if period == "month":
        return now - timedelta(days=30)
    return None


def _in_period(qs, period: str, now=None, field="placed_at"):
    since = _since(period, now)
    return qs.filter(**{f"{field}__gte": since}) if since else qs


# ---- Dashboard ---------------------------------------------------------------------------------


def _top(items: QuerySet[OrderItem], key: str, name: str, image: str | None = None, limit: int = 5) -> list[dict]:
    fields = list(dict.fromkeys([key, name] + ([image] if image else [])))
    rows = (
        items.values(*fields)
        .annotate(units=Sum("qty"), revenue=Sum(F("price") * F("qty")))
        .order_by("-revenue", "-units", name)[:limit]
    )
    return [
        {"key": str(r[key]), "name": r[name], "image": (r[image] or None) if image else None,
         "units": r["units"], "revenue": r["revenue"]}
        for r in rows
    ]  # fmt: skip


def _top_products(items: QuerySet[OrderItem], limit: int = 5) -> list[dict]:
    """By variant; the name and image are the latest order line's copies."""
    rows = list(
        items.values("variant_id")
        .annotate(units=Sum("qty"), revenue=Sum(F("price") * F("qty")), last=Max("id"))
        .order_by("-revenue", "-units", "variant_id")[:limit]
    )
    copies = {i.id: i for i in OrderItem.objects.filter(id__in=[r["last"] for r in rows])}
    return [
        {"product_id": r["variant_id"], "name": copies[r["last"]].name, "image": copies[r["last"]].image_url or None,
         "units": r["units"], "revenue": r["revenue"]}
        for r in rows
    ]  # fmt: skip


def period_summary(period: str, now=None) -> dict:
    qs = _in_period(paid_orders(), period, now)
    totals = qs.aggregate(revenue=Sum("total"), orders=Count("id"), mpesa=Count("id", filter=Q(payment_method="mpesa")))
    revenue, count = totals["revenue"] or 0, totals["orders"]
    items = OrderItem.objects.filter(order__in=qs)
    products = _top_products(items)
    return {
        "revenue": revenue,
        "orders": count,
        "average_order": round(revenue / count) if count else None,
        "mpesa_share": round(totals["mpesa"] * 100 / count) if count else None,
        "top_categories": _top(items, "variant__product__category__slug", "variant__product__category__name"),
        "top_brands": _top(items, "variant__product__brand", "variant__product__brand"),
        "top_products": [{**p, "key": str(p["product_id"])} for p in products],
    }


def revenue_by_day(days: int = 14, now=None) -> list[dict]:
    today = timezone.localdate(now or timezone.now())
    first = today - timedelta(days=days - 1)
    rows = (
        paid_orders()
        .filter(placed_at__date__gte=first)
        .annotate(day=TruncDate("placed_at"))
        .values("day")
        .annotate(revenue=Sum("total"), orders=Count("id"))
    )
    by_day = {r["day"]: r for r in rows}
    out = []
    for i in range(days):
        day = first + timedelta(days=i)
        row = by_day.get(day, {})
        out.append({"date": day.isoformat(), "revenue": row.get("revenue") or 0, "orders": row.get("orders") or 0})
    return out


def status_counts(qs: QuerySet[Order] | None = None) -> dict:
    qs = Order.objects.all() if qs is None else qs
    counts = dict.fromkeys(S.values, 0)
    for row in qs.order_by().values("status").annotate(n=Count("id")):
        counts[row["status"]] = row["n"]
    return counts


def product_counts() -> dict:
    variants = ProductVariant.objects.all()
    active = variants.filter(product__status=Product.Status.ACTIVE)
    return {
        "total": variants.count(),
        "live": active.count(),
        "low_stock": active.filter(stock__gt=0, stock__lte=LOW_STOCK).count(),
        "out_of_stock": active.filter(stock=0).count(),
        "coming_soon": variants.filter(product__status=Product.Status.COMING_SOON).count(),
    }


def dashboard(now=None) -> dict:
    now = now or timezone.now()
    month = period_summary("month", now)
    people = customers(now=now)
    week_ago = now - timedelta(days=7)
    counts = status_counts()
    recent = Order.objects.prefetch_related("items__merchant", "events", "payments").order_by("-placed_at", "-id")[:6]
    return {
        "tiles": {
            "revenue30": month["revenue"],
            "orders30": month["orders"],
            "average_order": month["average_order"],
            "customers": len(people),
        },
        "revenue_by_day": revenue_by_day(14, now),
        "status_counts": counts,
        "to_fulfil": sum(counts[s] for s in OPEN),
        "recent": list(recent),
        "top_products": [{k: v for k, v in p.items() if k != "key"} for p in month["top_products"]],
        # For the dashboard's period switches and side cards
        "periods": {p: (month if p == "month" else period_summary(p, now)) for p in PERIODS},
        "customer_counts": {
            "total": len(people),
            "registered": sum(1 for c in people if c.registered),
            "guests": sum(1 for c in people if not c.registered),
            "first_order_this_week": sum(1 for c in people if c.first_order and c.first_order >= week_ago),
        },
        "product_counts": product_counts(),
        "catalog": {
            "categories": Category.objects.count(),
            "brands": sorted(set(Product.objects.values_list("brand", flat=True))),
        },
    }


# ---- Orders -----------------------------------------------------------------------------------------

ORDER_TABS = ("all", "open", *S.values)
PAID = ("yes", "no")
DAY = "Use a date like 2026-12-31."


def search_orders(qs: QuerySet[Order], q: str) -> QuerySet[Order]:
    q = (q or "").strip()
    if not q:
        return qs
    match = Q(number__icontains=q) | Q(name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q)
    match |= Q(pickup_name__icontains=q)
    phone = normalize_phone(q)
    if phone:
        match |= Q(phone=phone) | Q(payment_phone=phone)
    return qs.filter(match)


def _day(value: str, field: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({field: [DAY]}) from None


def admin_orders(
    status: str = "all", q: str = "", date_from: str = "", date_to: str = "", paid: str = ""
) -> tuple[QuerySet[Order], dict]:
    """The list for a tab, and the count for every tab (both with the search and filters applied).
    Days are Nairobi days, both included. paid: "yes" (money was received, even if cancelled since) or "no"."""
    base = search_orders(Order.objects.all(), q)
    first, last = _day(date_from, "from"), _day(date_to, "to")
    if first:
        base = base.filter(placed_at__date__gte=first)
    if last:
        base = base.filter(placed_at__date__lte=last)
    if paid in PAID:
        base = base.filter(paid_at__isnull=paid == "no")
    by_status = status_counts(base)
    counts = {"all": sum(by_status.values()), "open": sum(by_status[s] for s in OPEN), **by_status}
    qs = base
    if status == "open":
        qs = qs.filter(status__in=OPEN)
    elif status in S.values:
        qs = qs.filter(status=status)
    qs = qs.prefetch_related("items__merchant", "events", "payments").order_by("-placed_at", "-id")
    return qs, counts


EXPORT_COLUMNS = (
    "Order", "Placed", "Status", "Paid", "Customer", "Email", "Phone", "Items", "Units", "Delivery", "County", "Town",
    "Address", "Payment method", "Receipt", "Subtotal (Ksh)", "Delivery fee (Ksh)", "Discount (Ksh)", "Coupon",
    "Total (Ksh)", "VAT in total (Ksh)", "VAT rate (%)", "Refund due",
)  # fmt: skip


def _cell(value) -> str | int:
    """Buyers type their own names and addresses: text a spreadsheet would run as a formula gets a leading '."""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def _when(moment) -> str:
    return timezone.localtime(moment).strftime("%Y-%m-%d %H:%M") if moment else ""


def export_rows(qs: QuerySet[Order]) -> Iterator[list]:
    """The header, then a row per order. Phones are written 0712 345 678, so a spreadsheet keeps them as text."""
    yield list(EXPORT_COLUMNS)
    for o in qs.iterator(chunk_size=500):
        items = list(o.items.all())
        paid = [p for p in o.payments.all() if p.status == "succeeded"]
        phone = f"0{o.phone[3:6]} {o.phone[6:9]} {o.phone[9:]}"
        yield [_cell(v) for v in (
            o.number, _when(o.placed_at), o.get_status_display(), _when(o.paid_at), o.name, o.email, phone,
            "; ".join(f"{i.qty} x {i.name}{f' ({i.variant_label})' if i.variant_label else ''}" for i in items),
            sum(i.qty for i in items), o.get_delivery_method_display(), o.county, o.town,
            ", ".join(p for p in (o.address or o.pickup_name, o.pickup_address) if p),
            o.get_payment_method_display(), ", ".join(p.receipt for p in paid if p.receipt),
            o.subtotal, o.delivery_fee, o.discount, o.coupon_code, o.total, o.vat_amount, float(o.vat_rate),
            "Yes" if o.refund_due else "",
        )]  # fmt: skip


def get_order(number: str) -> Order | None:
    return (
        Order.objects.filter(number=number)
        .prefetch_related("items__merchant", "events__by", "payments", "notifications")
        .first()
    )


def set_status(order: Order, to: str, staff, note: str = "", paid_with: str = "", receipt: str = "") -> Order:
    """Staff move an order along (confirmed, shipped, delivered) or cancel it. The transition sends the
    buyer's SMS. Paid and payment-failed only ever come from the payment provider, except that delivering a
    pay-on-delivery order records how the buyer paid."""
    if to not in STAFF_CAN_SET:
        raise ValidationError({"status": [PAYMENT_DRIVEN]})
    try:
        with transaction.atomic():
            if to == S.DELIVERED and order.status == S.SHIPPED and order.to_collect:
                from apps.payments.services import record_collection

                paid = record_collection(order, paid_with, receipt)
                note = note or f"Paid Ksh{paid.amount:,}, {paid.get_paid_with_display()} {paid.receipt}".strip()
            return orders.transition(
                order, to, by=staff, note=note or ("Cancelled by Bigstore" if to == S.CANCELLED else "")
            )
    except orders.TransitionError as exc:
        raise ValidationError({"status": [str(exc)]}) from exc


# ---- Products -----------------------------------------------------------------------------------

NAME = "Enter the product name."
PRICE = "Enter a price in Ksh."
ORIGINAL_PRICE = "The original price must be higher than the price, or leave it empty."
STOCK = "Enter a whole number, 0 or more."
SPEC = "Enter a short spec line, like 256GB · 12GB RAM."


# ?sort=. Ties, and anything else, keep the store's own order (category, then the size's place in it).
STORE_ORDER = ("product__category__sort_order", "sort_order", "id")
PRODUCT_SORTS = {
    "newest": ("-id",),
    "name": (Lower("name"),),
    "price": ("price",),
    "-price": ("-price",),
    "stock": ("stock",),
    "-stock": ("-stock",),
    "-sold": ("-units_sold",),
}


def admin_products(
    q: str = "", category: str = "", stock: str = "", status: str = "", best_seller: bool = False, sort: str = ""
) -> QuerySet[ProductVariant]:
    """Each row carries `units_sold`: units in paid orders that weren't cancelled (as the dashboard counts them)."""
    sold = (
        OrderItem.objects.filter(variant=OuterRef("pk"), order__in=paid_orders())
        .values("variant")
        .annotate(units=Sum("qty"))
        .values("units")
    )
    qs = ProductVariant.objects.select_related("product__category", "product__merchant").annotate(
        units_sold=Coalesce(Subquery(sold), 0)
    )
    q = (q or "").strip()
    if q:
        match = Q(name__icontains=q) | Q(product__brand__icontains=q)
        if settings.MARKETPLACE:
            match |= Q(product__merchant__name__icontains=q)
        qs = qs.filter(match)
    if category and category != "all":
        qs = qs.filter(product__category__slug=category)
    if stock in ("low", "out"):
        qs = qs.filter(product__status=Product.Status.ACTIVE)
        qs = qs.filter(stock=0) if stock == "out" else qs.filter(stock__gt=0, stock__lte=LOW_STOCK)
    if status in Product.Status.values:
        qs = qs.filter(product__status=status)
    if best_seller:
        qs = qs.filter(product__best_seller=True)
    return qs.order_by(*PRODUCT_SORTS.get(sort, ()), *STORE_ORDER)


PRODUCT_COLUMNS = (
    "Name", "Spec", "Brand", "Category", "Store", "SKU", "Web address", "Price (Ksh)", "Original price (Ksh)", "Stock",
    "Status", "Best seller", "Units sold",
)  # fmt: skip


def product_rows(qs: QuerySet[ProductVariant]) -> Iterator[list]:
    """The header, then a row per size, in the list's order. No "Store" column unless there are several."""
    store = PRODUCT_COLUMNS.index("Store")

    def shown(row) -> list:
        return [value for i, value in enumerate(row) if i != store or settings.MARKETPLACE]

    yield shown(PRODUCT_COLUMNS)
    for v in qs.iterator(chunk_size=500):
        p = v.product
        yield shown(_cell(value) for value in (
            v.name, v.spec, p.brand, p.category.name, seller_name(p.merchant), v.sku, v.slug,
            v.price, "" if v.compare_at_price is None else v.compare_at_price, v.stock, p.get_status_display(),
            "Yes" if p.best_seller else "", v.units_sold,
        ))  # fmt: skip


@dataclass
class ProductEdit:
    name: str | None = None
    spec: str | None = None
    price: int | None = None
    compare_at_price: int | None = None
    compare_at_price_set: bool = False  # null clears it, so "not sent" needs its own flag
    stock: int | None = None
    status: str | None = None


@transaction.atomic
def update_product(variant: ProductVariant, edit: ProductEdit) -> ProductVariant:
    """The /admin product form's rules. `status` belongs to the product, so it applies to all of its
    sizes (variants). Saving clears the catalogue cache (catalog.signals)."""
    variant = ProductVariant.objects.select_for_update().select_related("product").get(pk=variant.pk)
    product = variant.product
    name = variant.name if edit.name is None else edit.name.strip()
    spec = variant.spec if edit.spec is None else edit.spec.strip()
    price = variant.price if edit.price is None else edit.price
    compare = edit.compare_at_price if edit.compare_at_price_set else variant.compare_at_price
    status = product.status if edit.status is None else edit.status

    errors = {}
    if len(name) < 3:
        errors["name"] = [NAME]
    if not spec:
        errors["spec"] = [SPEC]
    if status != Product.Status.COMING_SOON and not price > 0:
        errors["price"] = [PRICE]
    if compare is not None and compare <= price:
        errors["compare_at_price"] = [ORIGINAL_PRICE]
    if edit.stock is not None and edit.stock < 0:
        errors["stock"] = [STOCK]
    if errors:
        raise ValidationError(errors)

    variant.name, variant.spec, variant.price, variant.compare_at_price = name, spec, price, compare
    if edit.stock is not None:
        variant.stock = edit.stock
    variant.save()
    if status != product.status:
        product.status = status
        product.save(update_fields=["status", "updated_at"])
    return variant


# ---- Reports, catalogue summary, payments -----------------------------------------------------------


def _split(items: QuerySet[OrderItem], key: str, name: str) -> list[dict]:
    """Item-level: an order with two stores counts once for each, with only its own items' value."""
    rows = (
        items.values(*dict.fromkeys([key, name]))
        .annotate(orders=Count("order_id", distinct=True), units=Sum("qty"), revenue=Sum(F("price") * F("qty")))
        .order_by("-revenue", name)
    )
    return [{"key": str(r[key]), "name": r[name], "orders": r["orders"], "units": r["units"], "revenue": r["revenue"]}
            for r in rows]  # fmt: skip


def report(period: str = "month", now=None) -> dict:
    """GET /api/admin/reports/?period=today|week|month|all (paid, non-cancelled orders)."""
    period = period if period in PERIODS else "month"
    qs = _in_period(paid_orders(), period, now)
    totals = qs.aggregate(revenue=Sum("total"), orders=Count("id"), vat=Sum("vat_amount"))
    items = OrderItem.objects.filter(order__in=qs)

    counties = {}
    for row in qs.values("delivery_method", "county").annotate(orders=Count("id"), revenue=Sum("total")):
        name = "Pickup" if row["delivery_method"] == Order.DeliveryMethod.PICKUP else row["county"] or "-"
        entry = counties.setdefault(name, {"key": name, "name": name, "orders": 0, "revenue": 0})
        entry["orders"] += row["orders"]
        entry["revenue"] += row["revenue"]
    methods = {"mpesa": "M-Pesa (SasaPay)", "card": "Card (Paystack)", "cod": "Pay on delivery"}
    by_method = [
        {"key": r["payment_method"], "name": methods.get(r["payment_method"], r["payment_method"]),
         "orders": r["orders"], "revenue": r["revenue"]}
        for r in qs.values("payment_method").annotate(orders=Count("id"), revenue=Sum("total")).order_by("-revenue")
    ]  # fmt: skip
    return {
        "period": period,
        "revenue": totals["revenue"] or 0,
        "orders": totals["orders"],
        "vat": totals["vat"] or 0,
        "by_category": _split(items, "variant__product__category__slug", "variant__product__category__name"),
        "by_brand": _split(items, "variant__product__brand", "variant__product__brand"),
        "by_merchant": _split(items, "merchant__slug", "merchant__name"),
        "by_county": sorted(counties.values(), key=lambda r: (-r["revenue"], r["name"])),
        "by_payment_method": by_method,
    }


def catalog_summary() -> dict:
    """Per category and per brand: how many products (variants) and how many are live."""
    live = Q(product__status=Product.Status.ACTIVE, listed=True)
    categories = {
        c.slug: {"slug": c.slug, "name": c.name, "products": 0, "live": 0}
        for c in Category.objects.order_by("sort_order", "id")
    }
    for row in ProductVariant.objects.values("product__category__slug").annotate(
        n=Count("id"), live=Count("id", filter=live)
    ):
        categories[row["product__category__slug"]].update(products=row["n"], live=row["live"])
    brands: dict[str, dict] = {}
    rows = ProductVariant.objects.values("product__brand", "product__merchant__name").annotate(
        n=Count("id"), live=Count("id", filter=live)
    )
    for row in rows.order_by("product__brand", "product__merchant__name"):
        b = brands.setdefault(
            row["product__brand"], {"name": row["product__brand"], "merchants": [], "products": 0, "live": 0}
        )
        if settings.MARKETPLACE:
            b["merchants"].append(row["product__merchant__name"])
        b["products"] += row["n"]
        b["live"] += row["live"]
    return {"categories": list(categories.values()), "brands": sorted(brands.values(), key=lambda b: b["name"])}


def admin_payments(provider: str = "", status: str = "", q: str = ""):
    """Every payment attempt, newest first, and the totals cards."""
    from apps.payments.models import Payment

    qs = Payment.objects.select_related("order")
    if provider in Payment.Provider.values:
        qs = qs.filter(provider=provider)
    if status in Payment.Status.values:
        qs = qs.filter(status=status)
    q = (q or "").strip()
    if q:
        qs = qs.filter(Q(reference__icontains=q) | Q(order__number__icontains=q) | Q(receipt__icontains=q)
                       | Q(order__name__icontains=q))  # fmt: skip
    succeeded = Payment.objects.filter(status=Payment.Status.SUCCEEDED)
    totals = {
        p: succeeded.filter(provider=p).aggregate(amount=Sum("amount"), count=Count("id"))
        for p in Payment.Provider.values
    }
    refunds = Order.objects.filter(refund_due=True).aggregate(amount=Sum("total"), count=Count("id"))
    return qs.order_by("-created_at", "-id"), {
        **{p: {"amount": t["amount"] or 0, "count": t["count"]} for p, t in totals.items()},
        "refunds_due": {"amount": refunds["amount"] or 0, "count": refunds["count"]},
    }


# ---- Merchants ---------------------------------------------------------------------------------


def merchant_stats() -> dict[int, dict]:
    """Per store: variants listed on Bigstore, how many are live, and its share of paid, non-cancelled
    orders (orders containing its items, units and revenue of its own items only)."""
    stats: dict[int, dict] = {}
    variants = ProductVariant.objects.values("product__merchant_id").annotate(
        products=Count("id"),
        live=Count("id", filter=Q(product__status=Product.Status.ACTIVE, listed=True)),
    )
    for row in variants:
        stats[row["product__merchant_id"]] = {"products": row["products"], "live": row["live"],
                                              "orders": 0, "units": 0, "revenue": 0}  # fmt: skip
    sales = (
        OrderItem.objects.filter(order__in=paid_orders())
        .values("merchant_id")
        .annotate(orders=Count("order_id", distinct=True), units=Sum("qty"), revenue=Sum(F("price") * F("qty")))
    )
    for row in sales:
        entry = stats.setdefault(row["merchant_id"], {"products": 0, "live": 0})
        entry.update(orders=row["orders"], units=row["units"], revenue=row["revenue"])
    return stats


# ---- Customers ------------------------------------------------------------------------------------


@dataclass
class Customer:
    key: str
    name: str
    email: str
    phone: str
    registered: bool
    orders: int = 0
    spend: int = 0
    last_order: object = None
    first_order: object = None


def customers(q: str = "", now=None) -> list[Customer]:
    """Buyer accounts plus everyone who has paid for an order, grouped by email (guests included).
    `orders` counts paid orders, `spend` paid and not cancelled. Most spend first."""
    people: dict[str, Customer] = {}
    for user in User.objects.filter(is_staff=False, is_active=True):
        email = user.email.lower()
        people[email] = Customer(key=str(user.public_id), name=user.get_full_name(), email=email, phone=user.phone,
                                 registered=True)  # fmt: skip

    paid = Order.objects.filter(paid_at__isnull=False).annotate(email_key=Lower("email"))
    groups = paid.values("email_key").annotate(
        orders=Count("id"),
        spend=Sum("total", filter=~Q(status=S.CANCELLED)),
        last_order=Max("placed_at"),
        first_order=Min("placed_at"),
        latest_id=Max("id"),
    )
    groups = list(groups)
    latest = {o.id: o for o in Order.objects.filter(id__in=[g["latest_id"] for g in groups])}
    for g in groups:
        person = people.get(g["email_key"])
        if person is None:
            order = latest[g["latest_id"]]
            person = people[g["email_key"]] = Customer(
                key=g["email_key"], name=order.name, email=g["email_key"], phone=order.phone, registered=False
            )
        person.orders, person.spend = g["orders"], g["spend"] or 0
        person.last_order, person.first_order = g["last_order"], g["first_order"]

    rows = list(people.values())
    q = (q or "").strip().lower()
    if q:
        phone = normalize_phone(q)
        rows = [c for c in rows if q in c.name.lower() or q in c.email or q in c.phone or (phone and c.phone == phone)]
    return sorted(rows, key=lambda c: (-c.spend, -(c.last_order.timestamp() if c.last_order else 0), c.email))
