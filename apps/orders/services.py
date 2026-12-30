"""Order rules: numbering, placing an order, and the one status machine every change goes through.

    awaiting_payment ─► placed ─► confirmed ─► shipped ─► delivered
           │               └──────────┴───────────┴─────► cancelled
           ▼
     payment_failed ─► (buyer retries) ─► awaiting_payment         awaiting_payment ─► cancelled (buyer)

A pay-on-delivery order starts at placed, unpaid (paid_at is empty). It can only become delivered once staff have
recorded the payment (payments.services.record_collection).

Stock is reserved when the order is created, released when payment fails or the order is cancelled
before it ships, and reserved again when the buyer retries a failed payment.
"""

import hmac
import logging
import re
import secrets
from collections import defaultdict
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.accounts import services as accounts
from apps.catalog import services as catalog
from apps.catalog.models import ProductVariant
from apps.core.images import image_asset
from apps.core.phone import mask
from apps.delivery import services as delivery
from apps.promotions import services as promotions
from apps.promotions.models import Coupon

from .models import Order, OrderEvent, OrderItem, OrderStatus, VatSettings

logger = logging.getLogger(__name__)
S = OrderStatus

ALLOWED: dict[str, set[str]] = {
    S.AWAITING_PAYMENT: {S.PLACED, S.PAYMENT_FAILED, S.CANCELLED},
    S.PAYMENT_FAILED: {S.AWAITING_PAYMENT},
    S.PLACED: {S.CONFIRMED, S.CANCELLED},
    S.CONFIRMED: {S.SHIPPED, S.CANCELLED},
    S.SHIPPED: {S.DELIVERED, S.CANCELLED},
    S.DELIVERED: set(),
    S.CANCELLED: set(),
}
FLOW = [S.AWAITING_PAYMENT, S.PLACED, S.CONFIRMED, S.SHIPPED, S.DELIVERED]
OPEN = {S.AWAITING_PAYMENT, S.PAYMENT_FAILED, S.PLACED, S.CONFIRMED, S.SHIPPED}
DONE = {S.DELIVERED, S.CANCELLED}
BUYER_CAN_CANCEL = {S.AWAITING_PAYMENT, S.PLACED}
HOLDS_STOCK = {S.AWAITING_PAYMENT, S.PLACED, S.CONFIRMED}  # reserved and not yet shipped

NOT_FOR_SALE = "{name} is no longer available. Remove it from your cart."
COMING_SOON = "{name} isn't on sale yet. Remove it from your cart."
OUT_OF_STOCK = "{name} is out of stock. Remove it from your cart."
ONLY_LEFT = "{name} has only {n} left."
EMPTY = "Add something to your cart first."
BAD_CHOICE = "Choose the storage and colour for {name} again."
PRICES_CHANGED = "Prices have changed since you opened this page. Check the new total, then pay."
RECORD_PAYMENT = "Record how the buyer paid before marking this order delivered."
CANT_CANCEL = "This order can no longer be cancelled. Contact Bigstore for help."


class TransitionError(ValueError):
    pass


def _label(status: str) -> str:
    return S(status).label.lower()


def transition_message(order: Order, to: str) -> str:
    """e.g. "An order that is shipped can't go back to confirmed." """
    frm = order.status
    if frm in FLOW and to in FLOW and FLOW.index(to) < FLOW.index(frm):
        return f"An order that is {_label(frm)} can't go back to {_label(to)}."
    if not ALLOWED.get(frm):
        return f"An order that is {_label(frm)} can't be changed."
    return f"An order that is {_label(frm)} can't be marked {_label(to)}."


# ---- Stock ------------------------------------------------------------------------------------


def _release(order: Order) -> None:
    for item in order.items.all():
        ProductVariant.objects.filter(pk=item.variant_id).update(stock=F("stock") + item.qty)


def _reserve(order: Order) -> None:
    """Take stock for the order's items again (a retried payment), and the coupon's use. Fails if either has run out
    meanwhile."""
    if order.coupon_id:
        coupon = Coupon.objects.select_for_update().get(pk=order.coupon_id)
        promotions.check_uses(coupon, user=order.user, email=order.email, phone=order.phone, exclude=order)
    wanted = defaultdict(int)
    names = {}
    for item in order.items.all():
        wanted[item.variant_id] += item.qty
        names[item.variant_id] = item.name
    locked = {v.id: v for v in ProductVariant.objects.select_for_update().filter(id__in=wanted).order_by("id")}
    problems = [_stock_problem(names[vid], locked[vid].stock, qty) for vid, qty in wanted.items()]
    problems = [p for p in problems if p]
    if problems:
        raise ValidationError({"items": problems})
    for vid, qty in wanted.items():
        ProductVariant.objects.filter(pk=vid).update(stock=F("stock") - qty)


def _stock_problem(name: str, stock: int, wanted: int) -> str | None:
    if stock <= 0:
        return OUT_OF_STOCK.format(name=name)
    if wanted > stock:
        return ONLY_LEFT.format(name=name, n=stock)
    return None


# ---- The status machine -------------------------------------------------------------------------


@transaction.atomic
def transition(order: Order, to: str, by=None, note: str = "") -> Order:
    """The only way an order's status changes. Anything not in ALLOWED raises TransitionError."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    frm = order.status
    if to not in ALLOWED.get(frm, set()):
        raise TransitionError(transition_message(order, to))
    if to == S.DELIVERED and order.is_cod and order.paid_at is None:
        raise TransitionError(RECORD_PAYMENT)

    if to == S.PAYMENT_FAILED or (to == S.CANCELLED and frm in HOLDS_STOCK):
        _release(order)
    if frm == S.PAYMENT_FAILED and to == S.AWAITING_PAYMENT:
        _reserve(order)
    if to == S.PLACED and not order.is_cod:
        order.paid_at = order.paid_at or timezone.now()
    if to == S.CANCELLED:
        order.refund_due = order.paid_at is not None
        order.cancelled_reason = note[:300]
        order.items.update(fulfilment_status=OrderItem.Fulfilment.CANCELLED)
    if to in (S.CONFIRMED, S.SHIPPED, S.DELIVERED):
        order.items.exclude(fulfilment_status=OrderItem.Fulfilment.CANCELLED).update(fulfilment_status=to)

    order.status = to
    order.save()
    event = OrderEvent.objects.create(order=order, from_status=frm, to_status=to, by=by, note=note[:300])
    logger.info("Order %s: %s -> %s", order.number, frm, to)
    transaction.on_commit(lambda: _notify(order, frm, to, event.pk))
    return order


def _notify(order: Order, frm: str, to: str, event_id: int) -> None:
    """SMS and email for the change (the notifications app decides who hears about what)."""
    from apps.notifications import services as notifications

    notifications.order_status_changed(order, frm, to, event_id)


def cancel_by_buyer(order: Order, user) -> Order:
    if order.status not in BUYER_CAN_CANCEL:
        raise TransitionError(CANT_CANCEL)
    return transition(order, S.CANCELLED, by=user, note="Cancelled by the buyer")


# ---- Placing an order -----------------------------------------------------------------------------


@dataclass
class NewOrder:
    items: list[dict]  # [{product_id, qty, variant}]
    name: str
    email: str
    phone: str
    delivery_method: str
    payment_method: str
    county: str = ""
    town: str = ""
    address: str = ""
    notes: str = ""
    pickup_point: int | None = None
    payment_phone: str = ""
    save_address: bool = False
    coupon: str = ""
    expected_total: int | None = None  # what the buyer was shown; a different total is refused, never charged
    extra: dict = field(default_factory=dict)


def new_number() -> str:
    return f"BS-{timezone.localdate():%y%m%d}-{secrets.randbelow(9000) + 1000}"


def _check_choice(variant: ProductVariant, label: str) -> None:
    """The label the buyer chose ("256GB · Titanium Black") may only name this variant's storage
    and the product's colours: it is shown on the order, so it can't be free text."""
    if not label:
        return
    allowed = {variant.storage} | {c.name for c in variant.product.colours.all()}
    if any(part.strip() not in allowed for part in label.split("·")):
        raise ValidationError({"items": [BAD_CHOICE.format(name=variant.name)]})


def _lines(items: list[dict]) -> list[dict]:
    """Same product and choice twice: one line."""
    merged: dict[tuple[int, str], dict] = {}
    for item in items:
        key = (item["product_id"], (item.get("variant") or "").strip())
        if key in merged:
            merged[key]["qty"] += item["qty"]
        else:
            merged[key] = {"product_id": key[0], "variant": key[1], "qty": item["qty"]}
    return list(merged.values())


def create_order(data: NewOrder, user=None, request=None) -> Order:
    """Validate, price and reserve stock in one transaction; start the payment after it commits."""
    lines = _lines(data.items)
    if not lines:
        raise ValidationError({"items": [EMPTY]})

    with transaction.atomic():
        ids = sorted({line["product_id"] for line in lines})
        # Lock the variants (in id order, so two checkouts can't deadlock) before checking stock
        locked = {v.id: v for v in ProductVariant.objects.select_for_update().filter(id__in=ids).order_by("id")}
        visible = {v.id: v for v in catalog.visible_variants().filter(id__in=ids).prefetch_related("product__colours")}

        problems, wanted = [], defaultdict(int)
        for line in lines:
            variant = visible.get(line["product_id"])
            if variant is None:
                name = locked[line["product_id"]].name if line["product_id"] in locked else "One of the items"
                problems.append(NOT_FOR_SALE.format(name=name))
                continue
            if catalog.is_coming_soon(variant):
                problems.append(COMING_SOON.format(name=variant.name))
                continue
            _check_choice(variant, line["variant"])
            wanted[variant.id] += line["qty"]
        for vid, qty in wanted.items():
            problem = _stock_problem(visible[vid].name, locked[vid].stock, qty)
            if problem:
                problems.append(problem)
        if problems:
            raise ValidationError({"items": list(dict.fromkeys(problems))})

        # Server prices only: whatever the browser sent is ignored
        subtotal = savings = 0
        priced = []  # for the coupon
        for line in lines:
            v = visible[line["product_id"]]
            price, compare_at = catalog.shown_price(v)  # the timed deal's price while one is running
            subtotal += price * line["qty"]
            if compare_at and compare_at > price:
                savings += (compare_at - price) * line["qty"]
            priced.append(promotions.Line(price * line["qty"], promotions.live_deal(v) is not None))
        pickup = data.delivery_method == Order.DeliveryMethod.PICKUP
        cod = data.payment_method == Order.PaymentMethod.COD
        point = delivery.chosen_point(data.pickup_point) if pickup else None
        quote = delivery.quote(data.delivery_method, data.county, subtotal, point=point)
        coupon, discount = _coupon(data, user, priced, quote.fee)
        total = subtotal - discount + quote.fee
        if data.expected_total is not None and data.expected_total != total:
            raise ValidationError({"total": [PRICES_CHANGED]})
        if cod:
            delivery.check_pay_on_delivery(data.delivery_method, point, total)

        order = _save_with_number(
            user=user if user is not None and user.is_authenticated else None,
            name=data.name,
            email=data.email,
            phone=data.phone,
            delivery_method=data.delivery_method,
            county="" if pickup else data.county,
            town="" if pickup else data.town,
            address="" if pickup else data.address,
            notes="" if pickup else data.notes,
            delivery_eta=quote.eta,
            pickup_point=point,
            pickup_name=point.name if point else "",
            pickup_address=point.place if point else "",
            pickup_phone=point.phone if point else "",
            pickup_hours=point.hours if point else "",
            subtotal=subtotal,
            savings=savings,
            delivery_fee=quote.fee,
            discount=discount,
            coupon=coupon,
            coupon_code=coupon.code if coupon else "",
            total=total,
            **VatSettings.get_solo().on_order(total),
            status=S.PLACED if cod else S.AWAITING_PAYMENT,
            payment_method=data.payment_method,
            payment_phone=data.payment_phone if data.payment_method == Order.PaymentMethod.MPESA else "",
        )
        for line in lines:
            v = visible[line["product_id"]]
            price, compare_at = catalog.shown_price(v)
            image = image_asset(v.image, v.image_alt, request, v.image_width, v.image_height)
            OrderItem.objects.create(
                order=order,
                variant=v,
                merchant=v.product.merchant,
                commission_rate=v.product.merchant.commission_rate if v.product.merchant_id else 0,
                name=_display_name(v),
                variant_label=line["variant"],
                price=price,
                compare_at_price=compare_at,
                image_url=image["src"] if image else "",
                qty=line["qty"],
            )
        for vid, qty in wanted.items():  # reserve the stock
            ProductVariant.objects.filter(pk=vid).update(stock=F("stock") - qty)
        event = OrderEvent.objects.create(
            order=order,
            to_status=order.status,
            by=order.user,
            note="Pay on delivery" if cod else "",
            at=order.placed_at,
        )

        if data.save_address and order.user and not pickup:
            _save_address(order)

        if cod:
            transaction.on_commit(lambda: _notify(order, "", S.PLACED, event.pk))  # nothing to pay yet
        else:
            transaction.on_commit(lambda: start_payment(order))
    logger.info("Order %s created (%s, phone %s)", order.number, order.payment_method, mask(order.phone))
    return order


def _coupon(data: NewOrder, user, lines: list[promotions.Line], fee: int):
    """(coupon, discount). A code that ends up taking nothing off (free delivery on a pickup) isn't used up."""
    if not data.coupon.strip():
        return None, 0
    applied = promotions.apply(data.coupon, lines, user=user, email=data.email, phone=data.phone, lock=True)
    discount = fee if applied.coupon.kind == Coupon.Kind.FREE_DELIVERY else applied.discount
    return (applied.coupon, discount) if discount else (None, 0)


def _display_name(variant: ProductVariant) -> str:
    """As the frontend's orderItems(): the storage size goes in the variant label, not the name."""
    return re.sub(r"\s\d+GB$", "", variant.name)


def _save_with_number(**fields) -> Order:
    for _ in range(20):  # NNNN is random: on a clash, draw again
        try:
            with transaction.atomic():
                return Order.objects.create(number=new_number(), **fields)
        except IntegrityError:
            continue
    raise RuntimeError("Couldn't find a free order number")


def _save_address(order: Order) -> None:
    """Checkout's "save this address": skipped if the buyer already has it."""
    user = order.user
    if user.addresses.filter(county=order.county, town=order.town, address=order.address).exists():
        return
    count = user.addresses.count()
    accounts.create_address(
        user,
        make_default=count == 0,
        label="Home" if count == 0 else f"Address {count + 1}",
        name=order.name,
        phone=order.phone,
        county=order.county,
        town=order.town,
        address=order.address,
        notes=order.notes,
    )


def start_payment(order: Order) -> None:
    """Hands the order to the payments app (M-Pesa via SasaPay, cards via Paystack).
    Until that app exists the order stays awaiting_payment."""
    try:
        from apps.payments import services as payments  # built later
    except ImportError:
        logger.info("Order %s awaiting payment: the payments app isn't built yet", order.number)
        return
    payments.start_payment(order, order.payment_method, order.payment_phone or None)


# ---- Reading -------------------------------------------------------------------------------------


def buyer_orders(user, status: str | None = None):
    qs = Order.objects.filter(user=user).prefetch_related("items__merchant", "events")
    if status == "open":
        qs = qs.filter(status__in=OPEN)
    elif status == "done":
        qs = qs.filter(status__in=DONE)
    return qs.order_by("-placed_at", "-id")


def order_key(order: Order) -> str:
    """The key in the order links we text and email (?order=…&k=…): it opens the order on any device,
    in place of the guest's email, which never goes in a link."""
    return salted_hmac("orders.order-link", order.number).hexdigest()[:16]


def find_for_viewer(number: str, user=None, email: str | None = None, key: str | None = None) -> Order | None:
    """The buyer's own order, a guest order whose contact email matches (case doesn't matter), or any
    order with the right link key. Anyone else gets None (404): the order's existence isn't revealed."""
    order = Order.objects.filter(number=number).prefetch_related("items__merchant", "events").first()
    if order is None:
        return None
    if user is not None and user.is_authenticated and order.user_id == user.id:
        return order
    if order.user_id is None and email and order.email.lower() == email.strip().lower():
        return order
    if key and hmac.compare_digest(key.strip(), order_key(order)):
        return order
    return None
