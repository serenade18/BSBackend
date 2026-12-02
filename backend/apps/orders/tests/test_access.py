import pytest

from apps.accounts.tests.conftest import sign_in
from apps.accounts.tests.factories import UserFactory
from apps.orders import services
from apps.orders.models import Order, OrderStatus

from .conftest import checkout

pytestmark = pytest.mark.django_db


def place(client, shop, **kw):
    return client.post("/api/orders/", checkout((shop["tv"], 1, ""), **kw), format="json").json()["number"]


def test_guest_reads_their_order_with_the_contact_email(api, shop):
    number = place(api, shop)
    assert api.get(f"/api/orders/{number}/?email=JANE@example.com").status_code == 200
    assert api.get(f"/api/orders/{number}/?email=someone@example.com").status_code == 404
    assert api.get(f"/api/orders/{number}/").status_code == 404


def test_a_buyers_order_cannot_be_read_with_the_email_alone(api, signed_in, shop):
    number = place(signed_in, shop)
    assert signed_in.get(f"/api/orders/{number}/").status_code == 200
    from rest_framework.test import APIClient

    assert APIClient().get(f"/api/orders/{number}/?email=jane@example.com").status_code == 404


def test_other_buyers_get_404(signed_in, shop):
    number = place(signed_in, shop)
    from rest_framework.test import APIClient

    other = APIClient()
    UserFactory(email="other@example.com")
    sign_in(other, "other@example.com")
    assert other.get(f"/api/orders/{number}/").status_code == 404
    assert other.post(f"/api/orders/{number}/cancel/").status_code == 404
    assert other.get("/api/orders/").json()["results"] == []


def test_unknown_order_is_404(api):
    assert api.get("/api/orders/BS-000000-0000/?email=a@b.co").status_code == 404


def test_order_list_paginated_newest_first_with_status_filter(signed_in, shop, user):
    numbers = [place(signed_in, shop) for _ in range(3)]
    services.transition(Order.objects.get(number=numbers[0]), OrderStatus.CANCELLED)

    res = signed_in.get("/api/orders/").json()
    assert set(res) == {"count", "next", "previous", "results"}
    assert [o["number"] for o in res["results"]] == numbers[::-1]
    assert [o["number"] for o in signed_in.get("/api/orders/?status=open").json()["results"]] == numbers[:0:-1]
    assert [o["number"] for o in signed_in.get("/api/orders/?status=done").json()["results"]] == [numbers[0]]


def test_order_list_needs_a_buyer_session(api, admin_api):
    assert api.get("/api/orders/").status_code == 401
    assert admin_api.get("/api/orders/").status_code == 401


def test_admins_cannot_order_as_buyers(admin_api, shop):
    number = place(admin_api, shop)  # an admin session doesn't count in the store: a guest order
    assert Order.objects.get(number=number).user is None


def test_buyer_cancels_while_awaiting_payment_or_placed(signed_in, shop):
    number = place(signed_in, shop)
    res = signed_in.post(f"/api/orders/{number}/cancel/")
    assert res.status_code == 200
    assert res.json()["status"] == "cancelled"
    assert [t["status"] for t in res.json()["timeline"]] == ["awaiting_payment", "cancelled"]

    number = place(signed_in, shop)
    services.transition(Order.objects.get(number=number), OrderStatus.PLACED)
    assert signed_in.post(f"/api/orders/{number}/cancel/").json()["status"] == "cancelled"
    assert Order.objects.get(number=number).refund_due is True


def test_buyer_cannot_cancel_once_confirmed(signed_in, shop):
    number = place(signed_in, shop)
    order = Order.objects.get(number=number)
    services.transition(order, OrderStatus.PLACED)
    services.transition(order, OrderStatus.CONFIRMED)
    res = signed_in.post(f"/api/orders/{number}/cancel/")
    assert res.status_code == 400
    assert res.json() == {"detail": "This order can no longer be cancelled. Contact the merchant for help."}


def test_guests_cannot_cancel(api, shop):
    number = place(api, shop)
    assert api.post(f"/api/orders/{number}/cancel/").status_code == 401
