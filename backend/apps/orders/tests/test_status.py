import re

import pytest

from apps.catalog.models import ProductVariant
from apps.orders import services
from apps.orders.models import Order, OrderEvent, OrderItem, OrderStatus

from .conftest import checkout

pytestmark = pytest.mark.django_db
S = OrderStatus
ALL = list(S.values)


@pytest.fixture
def order(api, shop):
    number = api.post("/api/orders/", checkout((shop["tv"], 2, "")), format="json").json()["number"]
    return Order.objects.get(number=number)


def _stock(shop):
    return ProductVariant.objects.get(pk=shop["tv"].pk).stock


def _force(order, status):
    Order.objects.filter(pk=order.pk).update(status=status)
    order.refresh_from_db()
    return order


ALLOWED = [(frm, to) for frm, tos in services.ALLOWED.items() for to in tos]
FORBIDDEN = [(frm, to) for frm in ALL for to in ALL if to not in services.ALLOWED[frm]]


@pytest.mark.parametrize(("frm", "to"), ALLOWED)
def test_every_allowed_transition(order, frm, to):
    _force(order, frm)
    services.transition(order, to, note="test")
    order.refresh_from_db()
    assert order.status == to
    event = OrderEvent.objects.filter(order=order).last()
    assert (event.from_status, event.to_status, event.note) == (frm, to, "test")


@pytest.mark.parametrize(("frm", "to"), FORBIDDEN)
def test_every_forbidden_transition(order, frm, to):
    _force(order, frm)
    with pytest.raises(services.TransitionError):
        services.transition(order, to)
    order.refresh_from_db()
    assert order.status == frm


def test_forbidden_messages(order):
    _force(order, S.SHIPPED)
    with pytest.raises(
        services.TransitionError, match=re.escape("An order that is shipped can't go back to confirmed.")
    ):
        services.transition(order, S.CONFIRMED)
    _force(order, S.DELIVERED)
    with pytest.raises(services.TransitionError, match=re.escape("An order that is delivered can't be changed.")):
        services.transition(order, S.CANCELLED)


def test_paying_sets_paid_at(order):
    services.transition(order, S.PLACED)
    order.refresh_from_db()
    assert order.paid_at is not None


def test_payment_failed_releases_stock_and_retry_takes_it_again(order, shop):
    assert _stock(shop) == 3
    services.transition(order, S.PAYMENT_FAILED)
    assert _stock(shop) == 5
    services.transition(order, S.AWAITING_PAYMENT)
    assert _stock(shop) == 3


def test_retry_fails_if_the_stock_was_sold_meanwhile(order, shop):
    services.transition(order, S.PAYMENT_FAILED)
    ProductVariant.objects.filter(pk=shop["tv"].pk).update(stock=1)
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError) as exc:
        services.transition(order, S.AWAITING_PAYMENT)
    assert exc.value.message_dict == {"items": ['TCL 75C645 75" 4K QLED has only 1 left.']}
    order.refresh_from_db()
    assert order.status == S.PAYMENT_FAILED


def test_cancelling_before_payment_releases_stock_without_refund(order, shop):
    services.transition(order, S.CANCELLED, note="Changed my mind")
    order.refresh_from_db()
    assert (order.refund_due, order.cancelled_reason) == (False, "Changed my mind")
    assert _stock(shop) == 5
    assert set(order.items.values_list("fulfilment_status", flat=True)) == {OrderItem.Fulfilment.CANCELLED}


def test_cancelling_after_payment_marks_refund_due(order, shop):
    services.transition(order, S.PLACED)
    services.transition(order, S.CANCELLED)
    order.refresh_from_db()
    assert order.refund_due is True
    assert _stock(shop) == 5


def test_cancelling_after_shipping_does_not_restock(order, shop):
    for to in (S.PLACED, S.CONFIRMED, S.SHIPPED, S.CANCELLED):
        services.transition(order, to)
    assert _stock(shop) == 3  # the goods left the store; returns are handled by hand
    order.refresh_from_db()
    assert order.refund_due is True


def test_fulfilment_follows_the_order(order):
    for to in (S.PLACED, S.CONFIRMED, S.SHIPPED):
        services.transition(order, to)
    assert set(order.items.values_list("fulfilment_status", flat=True)) == {"shipped"}
