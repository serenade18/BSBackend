"""Customer reviews: who may rate what, the products' averages, and the email that asks for a rating."""

import logging
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Avg, Count, Exists, OuterRef, Q
from django.utils import timezone

from apps.catalog import cache
from apps.catalog.models import Product
from apps.orders.models import Order, OrderEvent, OrderItem, OrderStatus

from .models import Review

logger = logging.getLogger(__name__)
Status = Review.Status

NOT_YET = "You can rate this once your order has been delivered or collected."
NOT_BOUGHT = "This product isn't in your order."

ASK_AFTER = timedelta(days=3)  # time to use it first
ASK_UNTIL = timedelta(days=14)  # older orders aren't asked about, so a first run doesn't email every past buyer
ASK_HOURS = range(9, 19)  # Nairobi time


def recount(product_id: int) -> None:
    """The product's average and count (published reviews only), kept on the product for cards and sorting."""
    found = Review.objects.filter(product_id=product_id, status=Status.PUBLISHED).aggregate(
        a=Avg("rating"), n=Count("id")
    )
    average = round(found["a"], 1) if found["n"] else None
    Product.objects.filter(pk=product_id).update(rating=average, review_count=found["n"])
    cache.clear()  # update() sends no signal


def public_name(name: str) -> str:
    """ "Jane Wanjiku Kamau" is shown as "Jane K." """
    words = name.split()
    if not words:
        return "Bigstore customer"
    return (words[0][:60] + (f" {words[-1][0].upper()}." if len(words) > 1 else "")).strip()


def reviewable(order: Order) -> list[tuple[OrderItem, Review | None]]:
    """The order's products (a product bought in two colours counts once), each with this buyer's review."""
    if order.status != OrderStatus.DELIVERED:
        return []
    items: dict[int, OrderItem] = {}
    for item in order.items.select_related("variant__product"):
        items.setdefault(item.variant.product_id, item)
    written = {r.product_id: r for r in Review.objects.filter(email=order.email.lower(), product_id__in=items)}
    return [(item, written.get(product_id)) for product_id, item in items.items()]


@transaction.atomic
def save(order: Order, *, product_id: int, rating: int, text: str) -> Review:
    """product_id is the variant's id, as in the order. Stars alone show at once; words wait for staff, and wait
    again when they're changed. What staff have hidden stays hidden until its words change."""
    if order.status != OrderStatus.DELIVERED:
        raise ValidationError({"detail": [NOT_YET]})
    item = order.items.select_related("variant").filter(variant_id=product_id).first()
    if item is None:
        raise ValidationError({"detail": [NOT_BOUGHT]})
    text = "\n".join(line.strip() for line in text.strip().splitlines())
    who = {"product_id": item.variant.product_id, "email": order.email.lower()}
    review = Review.objects.select_for_update().filter(**who).first() or Review(**who, status=Status.PUBLISHED)
    if text and text != review.text:
        review.status = Status.PENDING
    elif not text and review.status == Status.PENDING:
        review.status = Status.PUBLISHED
    review.order, review.rating, review.text = order, rating, text
    review.name = public_name(order.name)
    review.bought = item.variant_label or item.variant.storage
    review.save()
    return review


def published(product: Product):
    return Review.objects.filter(product=product, status=Status.PUBLISHED)


def stars(product: Product) -> dict[str, int]:
    counts = dict(published(product).order_by().values_list("rating").annotate(n=Count("id")))
    return {str(n): counts.get(n, 0) for n in range(5, 0, -1)}


def reply(review: Review, text: str) -> None:
    text = text.strip()
    if text != review.reply:
        review.reply, review.replied_at = text, timezone.now() if text else None


def search(q: str):
    found = Review.objects.select_related("product", "order").prefetch_related("product__variants")
    q = (q or "").strip()
    if q:
        found = found.filter(
            Q(product__name__icontains=q) | Q(name__icontains=q) | Q(order__number__iexact=q) | Q(text__icontains=q)
        )
    return found


# ---- Asking for a rating ------------------------------------------------------------------------------


def _hour() -> int:
    return timezone.localtime().hour


def ask_due() -> int:
    """One email per order, a few days after it was delivered, about whatever the buyer hasn't rated yet."""
    from apps.notifications import services as notify
    from apps.notifications.models import NotificationLog

    if _hour() not in ASK_HOURS:
        return 0
    now = timezone.now()
    delivered = OrderEvent.objects.filter(
        order=OuterRef("pk"), to_status=OrderStatus.DELIVERED, at__gte=now - ASK_UNTIL, at__lte=now - ASK_AFTER
    )
    asked = NotificationLog.objects.filter(order=OuterRef("pk"), template="review_request")
    orders = Order.objects.filter(Exists(delivered), ~Exists(asked), status=OrderStatus.DELIVERED).order_by("pk")
    sent = 0
    for order in orders[:500]:
        items = [item for item, review in reviewable(order) if review is None]
        if not items:
            continue
        context = {"order": order, "first_name": order.name.split()[0] if order.name.split() else "", "items": items,
                   "shown_as": public_name(order.name),
                   "link": f"{notify.order_link(order)}#rate"}  # fmt: skip
        try:
            notify.email(order.email, "review_request", context, key=f"review-{order.number}", order=order)
            sent += 1
        except Exception:  # one bad message mustn't stop the others
            logger.exception("Couldn't ask for a review of order %s", order.number)
    return sent
