"""Who hears about what (spec 4.8):

| Event                                    | Buyer               | Merchant                          |
|------------------------------------------|---------------------|-----------------------------------|
| Order placed (paid)                      | SMS + email receipt | SMS + email with only its items   |
| Confirmed / shipped / delivered          | SMS                 | -                                 |
| Cancelled                                | SMS + email         | SMS (only if it had been paid)    |
| Payment failed                           | SMS with a pay link | -                                 |
| Password reset                           | email               | -                                 |

orders.services.transition() calls order_status_changed() after every status change commits. Each message
gets a NotificationLog row with a unique key, then a Celery task sends it.
"""

import logging
import re
import unicodedata
import uuid
from collections import defaultdict
from contextvars import ContextVar

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.template.loader import render_to_string

from apps.core.phone import mask
from apps.orders.models import Order, OrderStatus

from .models import NotificationLog
from .tasks import send_notification

logger = logging.getLogger(__name__)
S = OrderStatus
SMS_LIMIT = 160


# ---- Helpers -----------------------------------------------------------------------------------


def money(amount: int) -> str:
    return f"KES {amount:,}"


def mask_email(email: str) -> str:
    """'jane@example.com' -> 'j***@example.com'"""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


_GSM_SWAPS = str.maketrans(
    {
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
        "\u00b7": "-",
    }
)  # dashes, curly quotes, ellipsis, middle dot
_GSM = re.compile(r"[^A-Za-z0-9 \n@£$¥!\"#%&'()*+,\-./:;<=>?_¡§¿ÄÅÆÇÉÑÖØÜßàäåæèéìñòöøùü]")


def gsm(text: str) -> str:
    """Plain GSM characters only (no emoji, no curly quotes), so an SMS fits one 160-character part."""
    text = unicodedata.normalize("NFKC", text.translate(_GSM_SWAPS))
    return re.sub(r" {2,}", " ", _GSM.sub("", text)).strip()


def order_link(order: Order) -> str:
    """Opens the order on any device: the key stands in for the guest's email (orders.services.order_key)."""
    from apps.orders.services import order_key

    return f"{settings.FRONTEND_URL.rstrip('/')}/checkout/confirmation?order={order.number}&k={order_key(order)}"


# While resending: (the original message's key, the new message's key). Only that one message is queued.
_resending: ContextVar[tuple[str, str] | None] = ContextVar("_resending", default=None)


def _queue(*, channel: str, to: str, template: str, key: str, payload: dict, order: Order | None = None) -> None:
    resending = _resending.get()
    if resending:
        if key[:160] != resending[0]:
            return  # another message of the same event
        key = resending[1]
    masked = mask(to) if channel == NotificationLog.Channel.SMS else mask_email(to)
    try:
        with transaction.atomic():
            log, created = NotificationLog.objects.get_or_create(
                key=key[:160], defaults={"channel": channel, "to": masked, "template": template, "order": order}
            )
    except IntegrityError:  # the same message queued at the same moment elsewhere
        return
    if not created:
        if log.status != NotificationLog.Status.FAILED:
            return  # queued or sent already: never twice
        log.status, log.error = NotificationLog.Status.QUEUED, ""
        log.save(update_fields=["status", "error", "updated_at"])
    try:
        send_notification.delay(log.pk, {"to": to, **payload})
    except Exception:  # the broker is down: keep the row so it can be found and re-sent
        logger.exception("Couldn't queue %s %s to %s", channel, template, masked)


def sms(to: str, text: str, *, template: str, key: str, order: Order | None = None) -> None:
    if not to:
        return
    text = gsm(text)
    if len(text) > SMS_LIMIT:
        logger.warning("SMS %s is %s characters; Onfon will send it in parts", template, len(text))
    _queue(channel="sms", to=to, template=template, key=key, payload={"text": text}, order=order)


def email(to: str, template: str, context: dict, *, key: str, order: Order | None = None) -> None:
    """Renders templates/emails/<template>.{subject.txt,html,txt}."""
    if not to:
        return
    context = {"support_email": settings.SUPPORT_EMAIL, "frontend_url": settings.FRONTEND_URL.rstrip("/"), **context}
    subject = " ".join(render_to_string(f"emails/{template}.subject.txt", context).split())
    payload = {
        "subject": subject,
        "html": render_to_string(f"emails/{template}.html", context),
        "text": render_to_string(f"emails/{template}.txt", context),
    }
    _queue(channel="email", to=to, template=template, key=key, payload=payload, order=order)


# ---- Order events --------------------------------------------------------------------------------


def order_status_changed(order: Order, frm: str, to: str, event_id: int) -> None:
    """Called after a status change commits. Never raises: a notification problem mustn't break checkout."""
    try:
        order = Order.objects.prefetch_related("items__merchant", "payments").get(pk=order.pk)
        handler = HANDLERS.get(to)
        if handler:
            handler(order, frm, f"order-{order.number}-{event_id}")
    except Exception:
        logger.exception("Notifications for order %s (%s -> %s) failed", order.number, frm, to)


def _receipt(order: Order) -> str:
    payment = order.payments.filter(status="succeeded").order_by("-created_at").first()
    return payment.receipt if payment else ""


def _paid_with(order: Order, receipt: str) -> str:
    if order.is_cod:
        return "Paid on delivery" if order.paid_at else "Pay when you get your order"
    if order.payment_method == Order.PaymentMethod.CARD:
        return "Paid by card"
    return f"M-Pesa receipt {receipt}" if receipt else "Paid with M-Pesa"


def _summary(order: Order) -> dict:
    receipt = _receipt(order)
    return {
        "order": order,
        "items": list(order.items.all()),
        "receipt": receipt,
        "paid_with": _paid_with(order, receipt),
        "link": order_link(order),
        "pickup": order.delivery_method == Order.DeliveryMethod.PICKUP,
    }


def _by_merchant(order: Order) -> dict:
    groups = defaultdict(list)
    for item in order.items.all():
        if item.merchant_id:  # Bigstore's own items have no store to tell
            groups[item.merchant].append(item)
    return groups


def _placed(order: Order, frm: str, key: str) -> None:
    ready = "ready" if order.is_pickup else "on its way"
    if order.is_cod:
        text = f"Bigstore: We've got order {order.number}. You'll pay {money(order.total)} when you get it."
    else:
        paid = _paid_with(order, _receipt(order))
        text = f"Bigstore: We've received {money(order.total)} for order {order.number}. {paid}."
    sms(
        order.phone,
        f"{text} We'll text you when it's {ready}.",
        template="order_placed",
        key=f"{key}-buyer-sms",
        order=order,
    )
    email(order.email, "order_receipt", _summary(order), key=f"{key}-buyer-email", order=order)

    where = (
        "Pickup" if order.delivery_method == Order.DeliveryMethod.PICKUP else f"Deliver to {order.town}, {order.county}"
    )
    for merchant, items in _by_merchant(order).items():
        units = sum(i.qty for i in items)
        value = sum(i.price * i.qty for i in items)
        sms(
            merchant.contact_phone,
            f"Bigstore: New {'pay-on-delivery' if order.is_cod else 'paid'} order {order.number}: "
            f"{units} item{'s' if units != 1 else ''}, {money(value)}. "
            f"{where}. Details are in your email.",
            template="merchant_order",
            key=f"{key}-merchant-{merchant.pk}-sms",
            order=order,
        )
        email(
            merchant.contact_email,
            "merchant_order",
            {**_summary(order), "merchant": merchant, "items": items, "items_total": value, "units": units},
            key=f"{key}-merchant-{merchant.pk}-email",
            order=order,
        )


def _confirmed(order: Order, frm: str, key: str) -> None:
    sms(order.phone, f"Bigstore: Order {order.number} is confirmed. "
        f"We'll text you when it's {'ready' if order.is_pickup else 'on its way'}.",
        template="order_confirmed", key=f"{key}-buyer-sms", order=order)  # fmt: skip


def _shipped(order: Order, frm: str, key: str) -> None:
    if order.delivery_method == Order.DeliveryMethod.PICKUP:
        where = f" at {order.pickup_name}, {order.pickup_address}" if order.pickup_name else ""
        text = f"Bigstore: Order {order.number} is ready for pickup{where}. Bring your order number and ID."
    else:
        text = f"Bigstore: Order {order.number} is on its way. Arrives in {order.delivery_eta}."
    if order.to_collect:
        text += f" Pay {money(order.to_collect)}."
    sms(order.phone, text, template="order_shipped", key=f"{key}-buyer-sms", order=order)


def _delivered(order: Order, frm: str, key: str) -> None:
    done = "collected" if order.delivery_method == Order.DeliveryMethod.PICKUP else "delivered"
    sms(order.phone, f"Bigstore: Order {order.number} has been {done}. Thank you for shopping with Bigstore.",
        template="order_delivered", key=f"{key}-buyer-sms", order=order)  # fmt: skip


def _cancelled(order: Order, frm: str, key: str) -> None:
    refund = f" We'll refund your {money(order.total)}." if order.refund_due else ""
    sms(order.phone, f"Bigstore: Order {order.number} has been cancelled.{refund}",
        template="order_cancelled", key=f"{key}-buyer-sms", order=order)  # fmt: skip
    email(order.email, "order_cancelled", _summary(order), key=f"{key}-buyer-email", order=order)
    if order.paid_at is None:
        return  # merchants only hear about paid orders
    for merchant in _by_merchant(order):
        sms(
            merchant.contact_phone,
            f"Bigstore: Order {order.number} has been cancelled. Don't send the items; "
            "if they're already on the way, contact Bigstore.",
            template="merchant_order_cancelled",
            key=f"{key}-merchant-{merchant.pk}-sms",
            order=order,
        )


def _payment_failed(order: Order, frm: str, key: str) -> None:
    sms(order.phone, f"Bigstore: Payment for order {order.number} didn't go through. Pay again: {order_link(order)}",
        template="payment_failed", key=f"{key}-buyer-sms", order=order)  # fmt: skip


HANDLERS = {
    S.PLACED: _placed,
    S.CONFIRMED: _confirmed,
    S.SHIPPED: _shipped,
    S.DELIVERED: _delivered,
    S.CANCELLED: _cancelled,
    S.PAYMENT_FAILED: _payment_failed,
}


# ---- Accounts ------------------------------------------------------------------------------------


def password_reset(user, link: str) -> None:
    email(
        user.email,
        "password_reset",
        {"name": user.first_name, "link": link,
         "hours": settings.PASSWORD_RESET_TIMEOUT // 3600},
        key=f"password-reset-{user.public_id}-{uuid.uuid4().hex[:12]}",
    )  # fmt: skip


# ---- Sending again from /admin ---------------------------------------------------------------------

NOT_RESENDABLE = "Only order messages can be sent again. Password reset and invitation links need a new request."
NO_CONTACT = "This can't be sent again: there's no phone number or email for them on file now."
_AGAIN = re.compile(r"-again-\d+$")


def original_key(log: NotificationLog) -> str:
    return _AGAIN.sub("", log.key)


def can_resend(log: NotificationLog) -> bool:
    return log.order_id is not None and log.key.startswith("order-")


def resend(log: NotificationLog) -> NotificationLog:
    """Writes the same message again, from the order as it is now (a store's new phone number is used), and
    queues it as a new log row ("…-again-N"). The original row stays as it was."""
    if not can_resend(log):
        raise ValidationError({"detail": [NOT_RESENDABLE]})
    base = original_key(log)
    order = Order.objects.prefetch_related("items__merchant", "payments").get(pk=log.order_id)
    match = re.match(rf"order-{re.escape(order.number)}-(\d+)-", base)
    event = order.events.filter(pk=int(match.group(1))).first() if match else None
    handler = HANDLERS.get(event.to_status) if event else None
    if handler is None:
        raise ValidationError({"detail": [NOT_RESENDABLE]})
    n = NotificationLog.objects.filter(key__startswith=f"{base}-again-").count() + 1
    new_key = f"{base}-again-{n}"
    token = _resending.set((base, new_key))
    try:
        handler(order, event.from_status, f"order-{order.number}-{event.pk}")
    finally:
        _resending.reset(token)
    new = NotificationLog.objects.filter(key=new_key).first()
    if new is None:
        raise ValidationError({"detail": [NO_CONTACT]})
    logger.info("Resent %s %s for order %s", new.channel, new.template, order.number)
    return new
