"""Pickup points at checkout, and orders paid for when the buyer gets them."""

import pytest

from apps.catalog.models import ProductVariant
from apps.delivery.models import DeliveryRate, PayOnDelivery, PickupPoint
from apps.notifications.models import NotificationLog
from apps.orders import services
from apps.orders.models import Order
from apps.payments.models import Payment

from .conftest import checkout

pytestmark = pytest.mark.django_db
ORDERS = "/api/orders/"


@pytest.fixture
def point(db):
    return PickupPoint.objects.create(name="Posta Kisumu", operator="Posta Kenya", county="Kisumu", town="Kisumu",
                                      address="Oginga Odinga St", hours="Mon to Fri 8 am to 5 pm", fee=250)  # fmt: skip


@pytest.fixture
def cod(db):
    rules = PayOnDelivery.get_solo()
    rules.enabled = True
    rules.save()
    return rules


def pickup(shop, point_id, payment="cod", **extra):
    body = checkout((shop["tv"], 1, ""), method="pickup", payment=payment, **extra)
    body["delivery"]["pickupPoint"] = point_id
    return body


def test_pickup_uses_the_points_fee_and_keeps_a_copy(api, shop, point):
    res = api.post(ORDERS, pickup(shop, point.pk, "mpesa"), format="json")
    assert res.status_code == 201, res.json()
    body = res.json()
    assert (body["deliveryFee"], body["total"], body["toCollect"]) == (250, 197050, 0)
    assert body["delivery"]["point"]["name"] == "Posta Kisumu"
    assert body["delivery"]["point"]["address"] == "Oginga Odinga St, Kisumu"
    point.delete()
    order = Order.objects.get()
    assert (order.pickup_point, order.pickup_name) == (None, "Posta Kisumu")


def test_a_point_must_be_chosen_and_open(api, shop, point):
    assert api.post(ORDERS, pickup(shop, None, "mpesa"), format="json").json() == {
        "pickupPoint": ["Choose a pickup point."]
    }
    point.active = False
    point.save()
    assert "pickupPoint" in api.post(ORDERS, pickup(shop, point.pk, "mpesa"), format="json").json()
    # none open at all: pickup is from Bigstore's own store, as before
    assert api.post(ORDERS, pickup(shop, None, "mpesa"), format="json").status_code == 201


def test_free_delivery_threshold_covers_the_pickup_fee(api, shop, point):
    rates = DeliveryRate.get_solo()
    rates.free_over = 100000
    rates.save()
    assert api.post(ORDERS, pickup(shop, point.pk, "mpesa"), format="json").json()["deliveryFee"] == 0


def test_the_rules_refuse_pay_on_delivery(api, shop, point, cod):
    def why(body):
        res = api.post(ORDERS, body, format="json")
        assert res.status_code == 400
        return res.json()["payment"][0]

    assert "only for pickup points" in why(checkout((shop["tv"], 1, ""), payment="cod"))
    cod.max_total = 100000
    cod.save()
    assert "up to Ksh100,000" in why(pickup(shop, point.pk))
    cod.max_total = 0
    cod.save()
    PickupPoint.objects.update(pay_on_collection=False)
    assert "can't take payments" in why(pickup(shop, point.pk))
    cod.enabled = False
    cod.save()
    assert "isn't available" in why(pickup(shop, point.pk))
    assert Order.objects.count() == 0


def test_home_delivery_when_switched_on(api, shop, cod):
    cod.home_delivery = True
    cod.save()
    assert api.post(ORDERS, checkout((shop["tv"], 1, ""), payment="cod"), format="json").json()["status"] == "placed"


def test_from_order_to_collected_and_paid(api, admin_api, shop, point, cod, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        res = api.post(ORDERS, pickup(shop, point.pk), format="json")
    body = res.json()
    assert (body["status"], body["toCollect"], body["payment"]["status"]) == ("placed", 197050, "pending")
    assert [e["status"] for e in body["timeline"]] == ["placed"]
    order = Order.objects.get()
    assert order.paid_at is None and not Payment.objects.exists()  # nothing is asked for yet
    assert ProductVariant.objects.get(pk=shop["tv"].pk).stock == 4  # held
    assert NotificationLog.objects.filter(order=order, template="order_placed").count() == 1

    url = f"/api/admin/orders/{order.number}/"
    for step in ("confirmed", "shipped"):
        assert admin_api.patch(url, {"status": step}, format="json").json()["status"] == step
    assert admin_api.get("/api/admin/reports/").json()["revenue"] == 0  # no money yet

    assert "paidWith" in admin_api.patch(url, {"status": "delivered"}, format="json").json()
    no_receipt = admin_api.patch(url, {"status": "delivered", "paidWith": "mpesa"}, format="json")
    assert "receipt" in no_receipt.json()
    order.refresh_from_db()
    assert (order.status, order.paid_at, Payment.objects.count()) == ("shipped", None, 0)

    done = admin_api.patch(
        url, {"status": "delivered", "paidWith": "mpesa", "receipt": "tlu4x9k2qp"}, format="json"
    ).json()
    assert (done["status"], done["toCollect"], done["payment"]["status"]) == ("delivered", 0, "succeeded")
    assert (done["payments"][0]["paidWith"], done["payments"][0]["receipt"]) == ("mpesa", "TLU4X9K2QP")
    assert admin_api.get("/api/admin/payments/").json()["results"][0]["paidWith"] == "mpesa"
    report = admin_api.get("/api/admin/reports/").json()
    assert (report["revenue"], report["byPaymentMethod"][0]["name"]) == (197050, "Pay on delivery")


def test_delivered_is_refused_without_a_recorded_payment(api, shop, point, cod):
    api.post(ORDERS, pickup(shop, point.pk), format="json")
    order = Order.objects.get()
    for step in ("confirmed", "shipped"):
        services.transition(order, step)
    with pytest.raises(services.TransitionError, match="Record how the buyer paid"):
        services.transition(order, "delivered")


def test_cancelling_an_unpaid_one_owes_no_refund(api, admin_api, shop, point, cod):
    api.post(ORDERS, pickup(shop, point.pk), format="json")
    order = Order.objects.get()
    out = admin_api.patch(f"/api/admin/orders/{order.number}/", {"status": "cancelled"}, format="json").json()
    assert (out["refundDue"], out["toCollect"]) == (False, 0)
    assert ProductVariant.objects.get(pk=shop["tv"].pk).stock == 5


def test_a_failed_online_payment_cant_switch_to_pay_on_delivery(api, shop):
    api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json")
    order = Order.objects.get()
    services.transition(order, "payment_failed")
    res = api.post(f"{ORDERS}{order.number}/pay/?email=jane@example.com", {"method": "cod"}, format="json")
    assert res.status_code == 400 and "method" in res.json()


def test_messages_say_where_and_how_much(api, shop, point, cod):
    from django.template.loader import render_to_string

    from apps.notifications.services import _summary

    api.post(ORDERS, pickup(shop, point.pk), format="json")
    text = render_to_string("emails/order_receipt.txt", _summary(Order.objects.get()))
    assert "You'll pay when you get it" in text and "To pay on delivery: KES 197,050" in text
    assert "collect from Posta Kisumu, Oginga Odinga St, Kisumu" in text and "received your payment" not in text
