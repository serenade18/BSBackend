from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import admin_api, signed_in, staff, user  # noqa: F401  (shared fixtures)
from apps.orders import services as orders
from apps.orders.models import Order, OrderStatus
from apps.orders.tests.conftest import checkout, shop  # noqa: F401

S = OrderStatus


def make_order(
    shop,  # noqa: F811
    *items,
    email,
    days_ago=0,
    then=(),
    payment="mpesa",
    name="Jane Wanjiku",
    phone="0712 345 678",
):
    """Places an order through the API, backdates it, and moves it through `then` (first PLACED = paid)."""
    body = checkout(*[(shop[key], qty, "") for key, qty in items], payment=payment)
    body["contact"] = {"name": name, "email": email, "phone": phone}
    res = APIClient().post("/api/orders/", body, format="json")
    assert res.status_code == 201, res.json()
    order = Order.objects.get(number=res.json()["number"])
    when = timezone.now() - timedelta(days=days_ago)
    Order.objects.filter(pk=order.pk).update(placed_at=when)
    for status in then:
        orders.transition(order, status)
    if S.PLACED in then:
        Order.objects.filter(pk=order.pk).update(paid_at=when)
    order.refresh_from_db()
    return order


@pytest.fixture
def book(shop, user):  # noqa: F811
    """Five orders with known numbers (Nairobi delivery: 300 per store).

    A  today       TV x1    197,100  M-Pesa  jane@example.com  placed
    B  3 days ago  S25 x2   240,300  card    Bob@Example.com   delivered
    C  10 days ago S25 x1   120,300  M-Pesa  JANE@example.com  paid, then cancelled (not revenue)
    D  today       Tab x1   143,300  M-Pesa  dee@example.com   awaiting payment (not revenue, not a customer)
    E  40 days ago TV x1    197,100  M-Pesa  old@example.com   confirmed
    """
    return {
        "A": make_order(shop, ("tv", 1), email="jane@example.com", then=[S.PLACED]),
        "B": make_order(shop, ("s25", 2), email="Bob@Example.com", name="Bob Otieno", phone="0722 000 111",
                        days_ago=3, payment="card", then=[S.PLACED, S.CONFIRMED, S.SHIPPED, S.DELIVERED]),
        "C": make_order(shop, ("s25", 1), email="JANE@example.com", days_ago=10, then=[S.PLACED, S.CANCELLED]),
        "D": make_order(shop, ("tab", 1), email="dee@example.com", name="Dee Achieng"),
        "E": make_order(shop, ("tv", 1), email="old@example.com", name="Old Buyer", days_ago=40,
                        then=[S.PLACED, S.CONFIRMED]),
    }  # fmt: skip
