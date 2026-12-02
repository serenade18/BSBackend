import base64
from datetime import timedelta

import httpx
import pytest
from django.utils import timezone

from apps.orders.models import OrderEvent, OrderStatus
from apps.payments import services
from apps.payments.models import Payment

from .helpers import SASA, failed_status, mock_sasapay, paid_status, place, stock

pytestmark = pytest.mark.django_db
CALLBACK = "/api/payments/sasapay/callback/cb-token-0123456789abcdef/"


def start(order):
    return services.start_payment(order, "mpesa", order.payment_phone)


def callback_body(**overrides):
    body = {"MerchantRequestID": "mr_1", "CheckoutRequestID": "ws_CO_123", "ResultCode": "0",
            "ResultDesc": "Success", "TransAmount": "197100", "TransactionCode": "SLK1234ABC"}  # fmt: skip
    body.update(overrides)
    return body


def test_payment_request_sends_the_order_to_sasapay(api, shop, live, respx_mock):
    mock_sasapay(respx_mock)
    order = place(api, shop)
    payment = start(order)

    assert (payment.status, payment.provider_request_id, payment.reference) == (
        "pending",
        "ws_CO_123",
        f"{order.number.replace('-', '')}-1",
    )
    token_call, request_call = respx_mock.calls
    assert token_call.request.headers["Authorization"] == "Basic " + base64.b64encode(b"client:secret").decode()
    sent = __import__("json").loads(request_call.request.content)
    assert sent == {
        "MerchantCode": "600980", "NetworkCode": "63902", "PhoneNumber": "254712345678",
        "TransactionDesc": f"Bigstore order {order.number}", "AccountReference": payment.reference,
        "Currency": "KES", "Amount": 197100,
        "CallBackURL": "https://api.bigstore.test/api/payments/sasapay/callback/cb-token-0123456789abcdef/",
    }  # fmt: skip
    assert request_call.request.headers["Authorization"] == "Bearer tok"


def test_success_callback_is_confirmed_with_the_status_api(api, shop, live, respx_mock):
    status_route = mock_sasapay(respx_mock, status=paid_status())
    order = place(api, shop)
    start(order)

    res = api.post(CALLBACK, callback_body(), format="json")
    assert res.status_code == 200
    assert status_route.called
    assert __import__("json").loads(status_route.calls.last.request.content) == {
        "merchantCode": "600980", "checkoutRequestId": "ws_CO_123"
    }  # fmt: skip
    order.refresh_from_db()
    payment = Payment.objects.get()
    assert (order.status, payment.status, payment.receipt) == (OrderStatus.PLACED, "succeeded", "SLK1234ABC")
    assert order.paid_at is not None
    assert payment.raw_callback["CheckoutRequestID"] == "ws_CO_123"

    detail = api.get(f"/api/orders/{order.number}/?email=jane@example.com").json()
    assert detail["status"] == "placed"
    assert detail["payment"] | {} == {
        **detail["payment"],
        "status": "succeeded",
        "receipt": "SLK1234ABC",
        "provider": "sasapay",
    }


def test_cancelled_on_the_phone(api, shop, live, respx_mock):
    mock_sasapay(respx_mock, status=failed_status("1032", "Request cancelled by user"))
    order = place(api, shop)
    start(order)
    assert stock(shop) == 4

    api.post(CALLBACK, callback_body(ResultCode="1032", ResultDesc="Request cancelled by user"), format="json")
    order.refresh_from_db()
    payment = Payment.objects.get()
    assert (payment.status, order.status) == ("cancelled", OrderStatus.PAYMENT_FAILED)
    assert payment.failure_reason == "You cancelled the M-Pesa prompt. Try again when you're ready."
    assert stock(shop) == 5  # released


@pytest.mark.parametrize(
    ("code", "desc", "message"),
    [
        (
            "1037",
            "DS timeout user cannot be reached",
            "The M-Pesa prompt timed out. Try again and enter your PIN when it appears.",
        ),
        (
            "1",
            "The balance is insufficient for the transaction",
            "Your M-Pesa balance wasn't enough. Top up and try again.",
        ),
        ("2001", "The initiator information is invalid", "The M-Pesa PIN was wrong. Try again."),
        ("9999", "Something new", "M-Pesa didn't complete the payment. Try again."),
    ],
)
def test_failure_reasons_for_the_buyer(api, shop, live, respx_mock, code, desc, message):
    mock_sasapay(respx_mock, status=failed_status(code, desc))
    order = place(api, shop)
    start(order)
    api.post(CALLBACK, callback_body(ResultCode=code), format="json")
    assert Payment.objects.get().failure_reason == message


def test_no_callback_status_query_finds_it_paid(api, shop, live, respx_mock):
    mock_sasapay(respx_mock, status=paid_status())
    order = place(api, shop)
    payment = start(order)
    assert services.sweep_sasapay(now=timezone.now()) == 0  # too soon: under 60 s
    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(seconds=90))

    assert services.sweep_sasapay() == 1
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED


def test_no_answer_after_10_minutes_fails(api, shop, live, respx_mock):
    mock_sasapay(respx_mock, status={"status": True, "data": {"ResultCode": "", "ResultDesc": "Pending"}})
    order = place(api, shop)
    payment = start(order)
    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=5))
    services.sweep_sasapay()
    assert Payment.objects.get().status == "pending"

    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now() - timedelta(minutes=11))
    services.sweep_sasapay()
    payment.refresh_from_db()
    order.refresh_from_db()
    assert (payment.status, payment.failure_reason) == ("failed", "No response from M-Pesa. Try again.")
    assert order.status == OrderStatus.PAYMENT_FAILED


def test_duplicate_callbacks_are_processed_once(api, shop, live, respx_mock):
    status_route = mock_sasapay(respx_mock, status=paid_status())
    order = place(api, shop)
    start(order)
    for _ in range(3):
        assert api.post(CALLBACK, callback_body(), format="json").status_code == 200
    assert status_route.call_count == 1  # later callbacks find the payment already settled
    assert OrderEvent.objects.filter(order=order, to_status=OrderStatus.PLACED).count() == 1


def test_forged_success_callback_is_ignored_when_the_status_api_says_failed(api, shop, live, respx_mock):
    mock_sasapay(respx_mock, status=failed_status("1", "Insufficient funds"))
    order = place(api, shop)
    start(order)
    api.post(CALLBACK, callback_body(ResultCode="0", ResultDesc="Success", TransAmount="197100"), format="json")
    order.refresh_from_db()
    assert order.status == OrderStatus.PAYMENT_FAILED
    assert Payment.objects.get().status == "failed"


def test_status_for_another_checkout_is_ignored(api, shop, live, respx_mock):
    mock_sasapay(respx_mock, status=paid_status(checkout_id="ws_CO_SOMEONE_ELSE"))
    order = place(api, shop)
    start(order)
    api.post(CALLBACK, callback_body(), format="json")
    assert Payment.objects.get().status == "pending"


def test_amount_mismatch_fails_the_payment_and_leaves_the_order_unpaid(api, shop, live, respx_mock, caplog):
    mock_sasapay(respx_mock, status=paid_status(amount=100))
    order = place(api, shop)
    start(order)
    api.post(CALLBACK, callback_body(TransAmount="100"), format="json")
    order.refresh_from_db()
    payment = Payment.objects.get()
    assert (payment.status, order.status) == ("failed", OrderStatus.AWAITING_PAYMENT)
    assert payment.failure_reason == "The amount paid didn't match the order total. Our team will contact you."
    assert any("ALERT staff" in r.getMessage() for r in caplog.records)


def test_refused_request_fails_with_sasapays_message(api, shop, live, respx_mock):
    mock_sasapay(respx_mock, request={"status": False, "ResponseCode": "1", "CustomerMessage": "Invalid phone number"})
    order = place(api, shop)
    payment = start(order)
    order.refresh_from_db()
    assert (payment.status, payment.failure_reason, order.status) == (
        "failed",
        "Invalid phone number",
        OrderStatus.PAYMENT_FAILED,
    )
    assert stock(shop) == 5


def test_sasapay_unreachable(api, shop, live, respx_mock):
    respx_mock.get(f"{SASA}/v1/auth/token/").mock(side_effect=httpx.ConnectTimeout("down"))
    order = place(api, shop)
    payment = start(order)
    assert (payment.status, payment.failure_reason) == ("failed", "We couldn't reach M-Pesa. Try again in a moment.")


def test_token_is_cached(api, shop, live, respx_mock):
    mock_sasapay(respx_mock)
    start(place(api, shop))
    start(place(api, shop))
    token_calls = [c for c in respx_mock.calls if "/auth/token/" in str(c.request.url)]
    assert len(token_calls) == 1


def test_callback_with_a_wrong_token_is_404(api, shop):
    assert api.post("/api/payments/sasapay/callback/guess/", callback_body(), format="json").status_code == 404


def test_callback_for_an_unknown_checkout_is_accepted_and_logged(api, caplog):
    res = api.post(CALLBACK, callback_body(CheckoutRequestID="ws_CO_unknown"), format="json")
    assert res.status_code == 200
    assert any("unknown CheckoutRequestID" in r.getMessage() for r in caplog.records)


def test_callbacks_need_no_csrf_or_session(shop):
    from rest_framework.test import APIClient

    client = APIClient(enforce_csrf_checks=True)
    assert client.post(CALLBACK, callback_body(), format="json").status_code == 200
