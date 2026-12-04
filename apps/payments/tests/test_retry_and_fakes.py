import pytest
from django.urls import reverse

from apps.orders.models import OrderStatus
from apps.payments import services
from apps.payments.models import Payment
from apps.payments.providers import fake

from .helpers import place, stock

pytestmark = pytest.mark.django_db


def test_order_creation_starts_the_payment_after_commit(api, shop, django_capture_on_commit_callbacks):
    fake.SENT.clear()
    with django_capture_on_commit_callbacks(execute=True):
        order = place(api, shop)
    payment = Payment.objects.get(order=order)
    assert (payment.provider, payment.status, payment.amount, payment.phone) == (
        "sasapay",
        "pending",
        197100,
        "254712345678",
    )
    assert fake.SENT[-1]["reference"] == payment.reference


def test_fake_mpesa_succeed_and_fail(api, shop):
    order = place(api, shop)
    payment = services.start_payment(order, "mpesa", "254712345678")
    res = api.post(f"/api/dev/sasapay/{payment.reference}/succeed/")
    assert res.json() == {"reference": payment.reference, "status": "succeeded"}
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED

    order2 = place(api, shop)
    p2 = services.start_payment(order2, "mpesa", "254712345678")
    api.post(f"/api/dev/sasapay/{p2.reference}/fail/")
    order2.refresh_from_db()
    assert order2.status == OrderStatus.PAYMENT_FAILED


def test_fake_card_page(api, client, shop):
    order = place(api, shop, payment="card")
    payment = services.start_payment(order, "card")
    assert payment.redirect_url == f"https://api.bigstore.test/api/dev/paystack/{payment.reference}/"
    page = client.get(f"/api/dev/paystack/{payment.reference}/")
    assert page.status_code == 200 and b"Test card payment" in page.content

    res = client.post(f"/api/dev/paystack/{payment.reference}/", {"outcome": "pay"})
    assert res.status_code == 302
    assert (
        res["Location"]
        == f"https://bigstore.test/checkout/confirmation?order={order.number}&reference={payment.reference}"
    )
    assert api.get(f"/api/orders/{order.number}/?email=jane@example.com").json()["status"] == "placed"


def test_dev_endpoints_are_off_in_live_mode(api, client, shop, live):
    assert api.post("/api/dev/sasapay/BS1-1/succeed/").status_code == 404
    assert client.get("/api/dev/paystack/BS1-1/").status_code == 404


def test_retry_after_a_failed_payment(signed_in, shop):
    order = place(signed_in, shop)
    first = services.start_payment(order, "mpesa", "254712345678")
    signed_in.post(f"/api/dev/sasapay/{first.reference}/fail/")
    assert stock(shop) == 5

    res = signed_in.post(
        f"/api/orders/{order.number}/pay/", {"method": "mpesa", "phone": "0799 111 222"}, format="json"
    )
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["status"] == "awaiting_payment"
    assert body["payment"]["status"] == "pending"
    assert body["payment"]["phone"] == "254799111222"
    second = Payment.objects.filter(order=order).order_by("-id").first()
    assert second.reference.endswith("-2")
    assert stock(shop) == 4  # reserved again

    signed_in.post(f"/api/dev/sasapay/{second.reference}/succeed/")
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED


def test_retry_with_a_card(signed_in, shop):
    order = place(signed_in, shop)
    p = services.start_payment(order, "mpesa", "254712345678")
    signed_in.post(f"/api/dev/sasapay/{p.reference}/fail/")
    res = signed_in.post(f"/api/orders/{order.number}/pay/", {"method": "card"}, format="json").json()
    assert res["payment"]["provider"] == "paystack"
    assert res["payment"]["redirectUrl"].startswith("https://api.bigstore.test/api/dev/paystack/")


def test_retry_only_after_a_failure(signed_in, shop):
    order = place(signed_in, shop)
    res = signed_in.post(f"/api/orders/{order.number}/pay/", {"method": "mpesa", "phone": "0712345678"}, format="json")
    assert res.status_code == 400
    assert res.json() == {"detail": ["You can only pay again after a payment fails."]}


def test_guest_retries_with_the_email(api, shop):
    order = place(api, shop)
    p = services.start_payment(order, "mpesa", "254712345678")
    api.post(f"/api/dev/sasapay/{p.reference}/fail/")
    assert api.post(f"/api/orders/{order.number}/pay/", {"method": "card"}, format="json").status_code == 404
    res = api.post(f"/api/orders/{order.number}/pay/?email=jane@example.com", {"method": "card"}, format="json")
    assert res.status_code == 200


def test_retry_messages(signed_in, shop):
    order = place(signed_in, shop)
    p = services.start_payment(order, "mpesa", "254712345678")
    signed_in.post(f"/api/dev/sasapay/{p.reference}/fail/")
    res = signed_in.post(f"/api/orders/{order.number}/pay/", {"method": "mpesa", "phone": "123"}, format="json")
    assert res.json() == {"phone": ["Enter the M-Pesa number to send the payment prompt to."]}


def test_refused_number_in_the_fake(api, shop):
    order = place(api, shop)
    payment = services.start_payment(order, "mpesa", "254700000000")
    assert (payment.status, payment.failure_reason) == ("failed", "The number isn't registered for M-Pesa.")


def test_urls_exist():
    assert reverse("paystack-webhook") == "/api/payments/paystack/webhook/"
