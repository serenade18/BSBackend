import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.orders.models import OrderStatus
from apps.payments import services
from apps.payments.models import Payment

from .helpers import PAYSTACK, place, stock

pytestmark = pytest.mark.django_db
WEBHOOK = "/api/payments/paystack/webhook/"


def mock_init(respx_mock):
    return respx_mock.post(f"{PAYSTACK}/transaction/initialize").respond(200, json={
        "status": True, "message": "Authorization URL created",
        "data": {"authorization_url": "https://checkout.paystack.com/abc123", "access_code": "abc123", "reference": "x"},
    })  # fmt: skip


def mock_verify(respx_mock, reference, status="success", amount=19710000, currency="KES"):
    return respx_mock.get(f"{PAYSTACK}/transaction/verify/{reference}").respond(200, json={
        "status": True, "message": "Verification successful",
        "data": {"id": 4099260516, "status": status, "reference": reference, "amount": amount, "currency": currency,
                 "gateway_response": "Approved"},
    })  # fmt: skip


def signed_post(api, event: dict, secret="sk_test_abc"):  # noqa: S107 (the test secret)
    raw = json.dumps(event).encode()
    signature = hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest()
    return api.generic("POST", WEBHOOK, raw, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE=signature)


def started(api, shop, respx_mock):
    mock_init(respx_mock)
    order = place(api, shop, payment="card")
    return order, services.start_payment(order, "card")


def test_initialize_sends_the_amount_in_cents_and_returns_the_hosted_page(api, shop, live, respx_mock):
    route = mock_init(respx_mock)
    order = place(api, shop, payment="card")
    payment = services.start_payment(order, "card")
    sent = json.loads(route.calls.last.request.content)
    assert sent == {
        "email": "jane@example.com", "amount": 19710000, "currency": "KES", "reference": payment.reference,
        "callback_url": f"https://bigstore.test/checkout/confirmation?order={order.number}", "channels": ["card"],
        "metadata": {"orderNumber": order.number},
    }  # fmt: skip
    assert route.calls.last.request.headers["Authorization"] == "Bearer sk_test_abc"
    assert payment.redirect_url == "https://checkout.paystack.com/abc123"

    # Still on Paystack's page: verify says "ongoing", so the order offers the page to go back to
    respx_mock.get(f"{PAYSTACK}/transaction/verify/{payment.reference}").respond(
        200, json={"status": True, "data": {"status": "ongoing"}}
    )
    detail = api.get(f"/api/orders/{order.number}/?email=jane@example.com")
    assert detail.json()["payment"]["redirectUrl"] == "https://checkout.paystack.com/abc123"


def test_webhook_with_a_bad_signature_is_401(api, shop, live, respx_mock):
    _order, payment = started(api, shop, respx_mock)
    res = signed_post(api, {"event": "charge.success", "data": {"reference": payment.reference}}, secret="wrong")
    assert res.status_code == 401
    assert Payment.objects.get().status == "pending"
    assert api.post(WEBHOOK, {"event": "charge.success"}, format="json").status_code == 401  # no signature


def test_good_signature_then_verify_success_places_the_order(api, shop, live, respx_mock):
    order, payment = started(api, shop, respx_mock)
    verify = mock_verify(respx_mock, payment.reference)
    res = signed_post(api, {"event": "charge.success", "data": {"reference": payment.reference, "amount": 1}})
    assert res.status_code == 200
    assert verify.called
    order.refresh_from_db()
    payment.refresh_from_db()
    assert (order.status, payment.status, payment.provider_transaction_id) == (
        OrderStatus.PLACED,
        "succeeded",
        "4099260516",
    )


def test_verify_amount_mismatch(api, shop, live, respx_mock):
    order, payment = started(api, shop, respx_mock)
    mock_verify(respx_mock, payment.reference, amount=100)
    signed_post(api, {"event": "charge.success", "data": {"reference": payment.reference}})
    order.refresh_from_db()
    assert (Payment.objects.get().status, order.status) == ("failed", OrderStatus.AWAITING_PAYMENT)


def test_verify_wrong_currency(api, shop, live, respx_mock):
    _order, payment = started(api, shop, respx_mock)
    mock_verify(respx_mock, payment.reference, currency="NGN")
    signed_post(api, {"event": "charge.success", "data": {"reference": payment.reference}})
    assert Payment.objects.get().status == "failed"


def test_charge_success_webhook_but_verify_says_failed(api, shop, live, respx_mock):
    order, payment = started(api, shop, respx_mock)
    mock_verify(respx_mock, payment.reference, status="failed")
    signed_post(api, {"event": "charge.success", "data": {"reference": payment.reference}})
    order.refresh_from_db()
    assert order.status == OrderStatus.PAYMENT_FAILED
    assert Payment.objects.get().failure_reason == "The card payment didn't go through. Try again or use another card."
    assert stock(shop) == 5


def test_coming_back_from_paystack_verifies_the_payment(api, shop, live, respx_mock):
    order, payment = started(api, shop, respx_mock)
    mock_verify(respx_mock, payment.reference)
    res = api.get(f"/api/orders/{order.number}/?email=jane@example.com")
    assert res.json()["status"] == "placed"
    assert res.json()["payment"]["status"] == "succeeded"


def test_abandoned_card_payment_is_cancelled_after_an_hour(api, shop, live, respx_mock):
    order, payment = started(api, shop, respx_mock)
    mock_verify(respx_mock, payment.reference, status="abandoned")
    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=20))
    services.sweep_paystack()
    assert Payment.objects.get().status == "pending"

    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=61))
    services.sweep_paystack()
    order.refresh_from_db()
    assert (Payment.objects.get().status, order.status) == ("cancelled", OrderStatus.PAYMENT_FAILED)


def test_paystack_refuses_to_initialize(api, shop, live, respx_mock):
    respx_mock.post(f"{PAYSTACK}/transaction/initialize").respond(400, json={"status": False, "message": "Invalid key"})
    order = place(api, shop, payment="card")
    payment = services.start_payment(order, "card")
    assert (payment.status, payment.failure_reason) == (
        "failed",
        "We couldn't open the card payment page. Try again in a moment.",
    )
