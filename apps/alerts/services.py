"""Alerts shoppers ask for on a product: "tell me when it's available" and "tell me if the price drops".

A Beat task (send_due) compares every waiting alert with the shop as it is now, so it doesn't matter what changed:
a restock, a cancelled order, a new price in /admin or a timed deal starting. One message each, then the alert ends.
"""

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.catalog import services as catalog
from apps.catalog.models import ProductVariant
from apps.core.phone import normalize_phone

from .models import ProductAlert

logger = logging.getLogger(__name__)
Kind = ProductAlert.Kind

BAD_CONTACT = "Enter a mobile number, like 0712 345 678, or an email address."
GONE = "This product isn't on Bigstore any more."
IN_STOCK = "Good news: it's in stock now. Refresh the page to buy it."
NO_PRICE = "This product has no price yet. Ask to be told when it's available."
TOO_MANY = "You have a lot of alerts waiting already. Cancel one to add another."
MAX_WAITING = 30  # per phone number or email
BATCH = 500  # alerts sent per run; the rest go in the next one
SMS_HOURS = range(8, 20)  # Nairobi time: nobody's phone buzzes at night


def _contact(value: str) -> dict:
    value = value.strip()
    if "@" in value:
        try:
            validate_email(value)
        except ValidationError:
            raise ValidationError({"contact": [BAD_CONTACT]}) from None
        return {"email": value.lower(), "phone": ""}
    phone = normalize_phone(value)
    if not phone:
        raise ValidationError({"contact": [BAD_CONTACT]})
    return {"email": "", "phone": phone}


def add(*, product_id: int, kind: str, contact: str, user=None) -> tuple[ProductAlert, bool]:
    """(the alert, whether it's new). Asking twice keeps one alert, against today's price."""
    who = _contact(contact)
    variant = catalog.visible_variants().filter(pk=product_id).first()
    if variant is None:
        raise ValidationError({"detail": [GONE]})
    if kind == Kind.STOCK and catalog.in_stock(variant):
        raise ValidationError({"detail": [IN_STOCK]})
    if kind == Kind.PRICE and catalog.is_coming_soon(variant):
        raise ValidationError({"detail": [NO_PRICE]})
    price = catalog.shown_price(variant)[0] if kind == Kind.PRICE else 0
    waiting = ProductAlert.objects.filter(notified_at__isnull=True, **who)
    known = waiting.filter(variant=variant, kind=kind).first()
    if known is None:
        if waiting.count() >= MAX_WAITING:
            raise ValidationError({"detail": [TOO_MANY]})
        try:
            with transaction.atomic():
                return ProductAlert.objects.create(variant=variant, kind=kind, from_price=price, user=user, **who), True
        except IntegrityError:  # asked twice at the same moment
            known = waiting.get(variant=variant, kind=kind)
    if known.from_price != price:
        known.from_price = price
        known.save(update_fields=["from_price", "updated_at"])
    return known, False


def _is_due(alert: ProductAlert, variant: ProductVariant) -> bool:
    """A lower price is only news when it can be bought."""
    if not catalog.in_stock(variant):
        return False
    return alert.kind == Kind.STOCK or catalog.shown_price(variant)[0] < alert.from_price


def _hour() -> int:
    return timezone.localtime().hour


def send_due() -> int:
    """Sends what's due and returns how many. SMS wait for the morning, and are checked again then."""
    waiting = ProductAlert.objects.filter(notified_at__isnull=True)
    if _hour() not in SMS_HOURS:
        waiting = waiting.filter(phone="")
    wanted = waiting.order_by().values("variant_id").distinct()
    variants = {v.pk: v for v in catalog.visible_variants().filter(pk__in=wanted) if catalog.in_stock(v)}
    sent = 0
    for pk in list(_due_ids(waiting, variants)):
        with transaction.atomic():
            # locked, so two workers can't both send it
            alert = (
                ProductAlert.objects.select_for_update(skip_locked=True).filter(pk=pk, notified_at__isnull=True).first()
            )
            if alert is None:
                continue
            alert.notified_at = timezone.now()
            alert.save(update_fields=["notified_at", "updated_at"])
            transaction.on_commit(lambda a=alert: _tell(a, variants[a.variant_id]))
            sent += 1
    if sent:
        logger.info("Sent %s product alerts", sent)
    return sent


def _due_ids(waiting, variants: dict[int, ProductVariant]):
    found = 0
    for alert in waiting.filter(variant_id__in=variants).order_by("created_at", "id").iterator():
        if _is_due(alert, variants[alert.variant_id]):
            yield alert.pk
            found += 1
            if found == BATCH:
                return


def _tell(alert: ProductAlert, variant: ProductVariant) -> None:
    from apps.notifications import services as notify

    price, _ = catalog.shown_price(variant)
    deal = catalog.shown_deal(variant)
    link = f"{settings.FRONTEND_URL.rstrip('/')}/product/{variant.slug}"
    dropped = alert.kind == Kind.PRICE
    key = f"alert-{alert.pk}"
    try:
        if alert.phone:
            now = f"is now {notify.money(price)}, down from {notify.money(alert.from_price)}" if dropped else (
                f"is available now at {notify.money(price)}")  # fmt: skip
            room = notify.SMS_LIMIT - len(notify.gsm(f"Bigstore: X {now}. {link}")) + 1
            name = notify.gsm(variant.name)
            if len(name) > room > 3:
                name = name[: room - 3].rstrip() + "..."
            notify.sms(alert.phone, f"Bigstore: {name} {now}. {link}", template=f"alert_{alert.kind}", key=key)
        else:
            context = {"name": variant.name, "price": price, "from_price": alert.from_price, "dropped": dropped,
                       "saving": alert.from_price - price, "deal": deal, "link": link}  # fmt: skip
            notify.email(alert.email, "product_alert", context, key=key)
    except Exception:  # one bad message mustn't stop the others
        logger.exception("Product alert %s wasn't sent", alert.pk)


def demand():
    """What shoppers are waiting for, most wanted first."""
    open_ = Q(alerts__notified_at__isnull=True)
    return (
        ProductVariant.objects.filter(alerts__isnull=False)
        .select_related("product")
        .annotate(
            waiting_stock=Count("alerts", filter=open_ & Q(alerts__kind=Kind.STOCK)),
            waiting_price=Count("alerts", filter=open_ & Q(alerts__kind=Kind.PRICE)),
            told=Count("alerts", filter=~open_),
            last_asked=Max("alerts__created_at"),
        )
        .order_by("-waiting_stock", "-waiting_price", "-last_asked", "id")
    )
