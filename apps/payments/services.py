"""Payments: starting them, and the one path that marks an order paid.

- start_payment(order, method, phone): M-Pesa -> SasaPay prompt, card -> Paystack hosted page.
- confirm_payment(payment): asks the provider for the final status and applies it. The ONLY way a
  payment succeeds: callbacks and webhooks are hints that trigger it, never proof on their own.
- apply_result(...): idempotent; the exact amount must match the order total.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.integrations import config
from apps.orders import services as orders
from apps.orders.models import Order, OrderStatus

from . import providers
from .models import Payment
from .providers.base import ProviderError, StatusResult

logger = logging.getLogger(__name__)
P = Payment.Status

NO_RESPONSE = "No response from M-Pesa. Try again."
UNREACHABLE = {
    Payment.Provider.SASAPAY: "We couldn't reach M-Pesa. Try again in a moment.",
    Payment.Provider.PAYSTACK: "We couldn't open the card payment page. Try again in a moment.",
}
ABANDONED = "The card payment wasn't finished. Try again."
AMOUNT_MISMATCH = "The amount paid didn't match the order total. Our team will contact you."
RETRY_ONLY_AFTER_FAILURE = "You can only pay again after a payment fails."

SASAPAY_CONFIRM_AFTER = timedelta(seconds=60)
SASAPAY_GIVE_UP_AFTER = timedelta(minutes=10)
PAYSTACK_CONFIRM_AFTER = timedelta(minutes=15)
PAYSTACK_GIVE_UP_AFTER = timedelta(hours=1)


def reference_for(order: Order) -> str:
    """BS-261201-4795, attempt 2 -> BS2612014795-2."""
    return f"{order.number.replace('-', '')}-{order.payments.count() + 1}"


def sasapay_callback_url() -> str:
    return f"{settings.API_BASE_URL.rstrip('/')}/api/payments/sasapay/callback/{config.get('SASAPAY_CALLBACK_TOKEN')}/"


def paystack_callback_url(order: Order) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/checkout/confirmation?order={order.number}"


# ---- Start ------------------------------------------------------------------------------------


def start_payment(order: Order, method: str, phone: str | None = None) -> Payment:
    """Called after the order is saved (and again on a retry). A refused or unreachable request
    fails the payment at once and the order becomes payment_failed (the buyer can retry)."""
    provider = Payment.Provider.SASAPAY if method == Order.PaymentMethod.MPESA else Payment.Provider.PAYSTACK
    payment = Payment.objects.create(
        order=order,
        provider=provider,
        method=method,
        amount=order.total,
        phone=(phone or "") if method == Order.PaymentMethod.MPESA else "",
        reference=reference_for(order),
    )
    try:
        if provider == Payment.Provider.SASAPAY:
            result = providers.get_sasapay().request_payment(payment, sasapay_callback_url())
        else:
            result = providers.get_paystack().initialize(payment, order.email, paystack_callback_url(order))
    except ProviderError:
        logger.exception("Payment %s: couldn't reach %s", payment.reference, provider)
        _fail(payment, P.FAILED, UNREACHABLE[provider], {})
        return payment

    payment.raw_request = result.raw
    if not result.ok:
        _fail(payment, P.FAILED, result.message or UNREACHABLE[provider], {})
        return payment
    payment.provider_request_id = result.request_id
    payment.redirect_url = result.redirect_url
    payment.save(update_fields=["raw_request", "provider_request_id", "redirect_url", "updated_at"])
    logger.info("Payment %s started with %s", payment.reference, provider)
    return payment


# ---- Confirm and apply ------------------------------------------------------------------------------


def confirm_payment(payment: Payment) -> Payment:
    """Ask the provider for the final status (SasaPay status API / Paystack verify) and apply it."""
    if payment.status != P.PENDING:
        return payment
    try:
        if payment.provider == Payment.Provider.SASAPAY:
            if not payment.provider_request_id:
                return payment
            result = providers.get_sasapay().check_status(payment)
        else:
            result = providers.get_paystack().verify(payment)
    except ProviderError:
        logger.warning("Payment %s: status check failed; will try again", payment.reference)
        return payment

    payment.raw_verification = result.raw
    Payment.objects.filter(pk=payment.pk).update(raw_verification=result.raw)
    expected_id = payment.provider_request_id if payment.provider == Payment.Provider.SASAPAY else payment.reference
    if result.state != "pending" and result.request_id and result.request_id != expected_id:
        logger.error("Payment %s: provider answered for %s, ignoring", payment.reference, result.request_id)
        return payment
    return apply_result(payment, result)


@transaction.atomic
def apply_result(payment: Payment, result: StatusResult) -> Payment:
    """Idempotent: a payment that is no longer pending is left as it is (duplicate callbacks, retries)."""
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    if payment.status != P.PENDING or result.state == "pending":
        return payment

    if result.state == "paid":
        if result.amount is None or result.amount != payment.order.total or result.currency != "KES":
            logger.error(
                "ALERT staff: payment %s amount %s %s doesn't match order %s total %s",
                payment.reference, result.amount, result.currency, payment.order.number, payment.order.total,
            )  # fmt: skip
            payment.status = P.FAILED
            payment.failure_reason = AMOUNT_MISMATCH
            payment.completed_at = timezone.now()
            payment.save()
            return payment  # the order stays unpaid
        payment.status = P.SUCCEEDED
        payment.receipt = result.receipt[:60]
        payment.provider_transaction_id = result.transaction_id[:120]
        payment.completed_at = timezone.now()
        payment.save()
        if payment.order.status == OrderStatus.AWAITING_PAYMENT:
            orders.transition(
                payment.order, OrderStatus.PLACED, note=f"Paid ({payment.provider} {payment.receipt})".strip()
            )  # the transition queues the buyer's receipt and the merchants' notices
        else:
            logger.error("ALERT staff: payment %s succeeded but order %s is %s", payment.reference,
                         payment.order.number, payment.order.status)  # fmt: skip
        return payment

    status = P.CANCELLED if result.state == "cancelled" else P.FAILED
    return _fail(payment, status, result.reason, result.raw)


def _fail(payment: Payment, status: str, reason: str, raw: dict) -> Payment:
    payment.status = status
    payment.failure_reason = (reason or "")[:300]
    payment.completed_at = timezone.now()
    payment.save()
    order = Order.objects.get(pk=payment.order_id)
    if order.status == OrderStatus.AWAITING_PAYMENT:
        orders.transition(order, OrderStatus.PAYMENT_FAILED, note=payment.failure_reason)  # releases the stock
    return payment


# ---- Pay on delivery -------------------------------------------------------------------------------

HOW_PAID = "Choose how the buyer paid."
NEEDS_RECEIPT = "Enter the receipt or reference for this payment."


@transaction.atomic
def record_collection(order: Order, paid_with: str, receipt: str = "") -> Payment:
    """Staff say the buyer has paid for a pay-on-delivery order, and how. Cash needs no receipt."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    receipt = receipt.strip().upper()[:60]
    if paid_with not in Payment.PaidWith.values:
        raise ValidationError({"paid_with": [HOW_PAID]})
    if paid_with != Payment.PaidWith.CASH and not receipt:
        raise ValidationError({"receipt": [NEEDS_RECEIPT]})
    now = timezone.now()
    payment = Payment.objects.create(
        order=order, provider=Payment.Provider.COLLECTED, method=Order.PaymentMethod.COD, amount=order.total,
        paid_with=paid_with, receipt=receipt, reference=reference_for(order), status=P.SUCCEEDED, completed_at=now,
    )  # fmt: skip
    Order.objects.filter(pk=order.pk).update(paid_at=now)
    return payment


# ---- Retry --------------------------------------------------------------------------------------


def retry(order: Order, method: str, phone: str | None) -> Payment:
    """POST /api/orders/{number}/pay/: a new attempt after a failed one."""
    if order.status != OrderStatus.PAYMENT_FAILED:
        raise ValidationError({"detail": [RETRY_ONLY_AFTER_FAILURE]})
    with transaction.atomic():
        orders.transition(order, OrderStatus.AWAITING_PAYMENT, note="Buyer is paying again")  # re-reserves stock
        Order.objects.filter(pk=order.pk).update(
            payment_method=method, payment_phone=(phone or "") if method == Order.PaymentMethod.MPESA else ""
        )
    order.refresh_from_db()
    return start_payment(order, method, phone)


# ---- No callback: sweeps (Celery Beat) ------------------------------------------------------------


def sweep_sasapay(now=None) -> int:
    """Pending M-Pesa payments: ask SasaPay after 60 s; still pending after 10 minutes -> failed."""
    now = now or timezone.now()
    handled = 0
    for payment in Payment.objects.filter(provider=Payment.Provider.SASAPAY, status=P.PENDING,
                                          created_at__lte=now - SASAPAY_CONFIRM_AFTER):  # fmt: skip
        payment = confirm_payment(payment)
        if payment.status == P.PENDING and payment.created_at <= now - SASAPAY_GIVE_UP_AFTER:
            apply_result(payment, StatusResult(state="failed", reason=NO_RESPONSE))
        handled += 1
    return handled


def sweep_paystack(now=None) -> int:
    """Pending card payments: verify after 15 minutes; abandoned after an hour -> cancelled."""
    now = now or timezone.now()
    handled = 0
    for payment in Payment.objects.filter(provider=Payment.Provider.PAYSTACK, status=P.PENDING,
                                          created_at__lte=now - PAYSTACK_CONFIRM_AFTER):  # fmt: skip
        payment = confirm_payment(payment)
        if payment.status == P.PENDING and payment.created_at <= now - PAYSTACK_GIVE_UP_AFTER:
            apply_result(payment, StatusResult(state="cancelled", reason=ABANDONED))
        handled += 1
    return handled


def latest(order: Order) -> Payment | None:
    return order.payments.order_by("-id").first()


def refresh_card_payment(order: Order) -> None:
    """GET /api/orders/{number}/ while a card payment is pending: verify with Paystack (the buyer has
    probably just come back from its page)."""
    payment = latest(order)
    if payment and payment.provider == Payment.Provider.PAYSTACK and payment.status == P.PENDING:
        confirm_payment(payment)
