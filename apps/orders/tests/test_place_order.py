import threading

import pytest
from django.db import connection

from apps.accounts.models import Address
from apps.catalog.models import ProductVariant
from apps.merchants.models import Merchant
from apps.orders.models import Order, OrderStatus

from .conftest import checkout

pytestmark = pytest.mark.django_db
ORDERS = "/api/orders/"


def test_guest_order_matches_the_spec_shape(api, shop):
    tv = shop["tv"]
    res = api.post(ORDERS, checkout((tv, 1, "")), format="json")
    assert res.status_code == 201, res.json()
    body = res.json()
    number, placed_at, timeline = body.pop("number"), body.pop("placedAt"), body.pop("timeline")
    image = body["items"][0].pop("image")
    assert body == {
        "status": "awaiting_payment",
        "items": [{"productId": tv.id, "name": 'TCL 75C645 75" 4K QLED', "variant": "", "qty": 1, "price": 196800,
                   "merchant": "Bigstore"}],
        "subtotal": 196800, "savings": 0, "deliveryFee": 300, "discount": 0, "couponCode": "", "total": 197100, "toCollect": 0, "vatRate": 0, "vatAmount": 0, "sellerPin": "",
        "contact": {"name": "Jane Wanjiku", "phone": "254712345678", "email": "jane@example.com"},
        "delivery": {"method": "delivery", "county": "Nairobi", "town": "Kilimani",
                     "address": "Argwings Kodhek Rd, Apt 5B", "notes": "", "eta": "1–2 business days"},
        "payment": {"method": "mpesa", "provider": "sasapay", "status": "pending", "phone": "254712345678",
                    "receipt": None, "redirectUrl": None},
    }  # fmt: skip
    import re

    assert re.fullmatch(r"BS-\d{6}-\d{4}", number)
    assert placed_at.endswith("+03:00")
    assert timeline == [{"status": "awaiting_payment", "at": placed_at}]
    assert image.startswith("http://testserver/media/catalog/products/")
    assert Order.objects.get().user is None


def test_prices_totals_savings_and_fee_come_from_the_server(api, shop):
    body = checkout((shop["s25"], 2, "256GB · Titanium Black"), (shop["tv"], 1, ""), county="Mombasa")
    body["items"][0]["price"] = 1  # ignored
    body["subtotal"], body["total"], body["deliveryFee"] = 5, 5, 0  # ignored
    res = api.post(ORDERS, body, format="json").json()
    assert res["subtotal"] == 2 * 120000 + 196800
    assert res["savings"] == 2 * 10000
    assert res["deliveryFee"] == 600  # one fee, whatever is in it (outside Nairobi)
    assert res["total"] == res["subtotal"] + 600
    assert res["items"][0] == {**res["items"][0], "name": "Samsung Galaxy S25 Ultra", "variant": "256GB · Titanium Black",
                               "price": 120000}  # fmt: skip


def test_pickup_is_free_and_stores_no_address(api, shop):
    res = api.post(ORDERS, checkout((shop["tv"], 1, ""), method="pickup", county=""), format="json").json()
    assert res["deliveryFee"] == 0
    assert res["delivery"] == {"method": "pickup", "eta": "Ready in 1 business day", "point": None}
    assert Order.objects.get().address == ""


def test_card_payment_has_no_phone(api, shop):
    res = api.post(ORDERS, checkout((shop["tv"], 1, ""), payment="card"), format="json").json()
    assert res["payment"]["provider"] == "paystack"
    assert res["payment"]["phone"] is None


def test_stock_is_reserved(api, shop):
    api.post(ORDERS, checkout((shop["tv"], 2, "")), format="json")
    assert ProductVariant.objects.get(pk=shop["tv"].pk).stock == 3


def test_signed_in_order_belongs_to_the_buyer_and_can_save_the_address(signed_in, user, shop):
    res = signed_in.post(ORDERS, checkout((shop["tv"], 1, ""), saveAddress=True), format="json")
    order = Order.objects.get(number=res.json()["number"])
    assert order.user == user
    address = Address.objects.get(user=user)
    assert (address.label, address.is_default, address.town) == ("Home", True, "Kilimani")

    signed_in.post(ORDERS, checkout((shop["tv"], 1, ""), saveAddress=True), format="json")
    assert Address.objects.filter(user=user).count() == 1  # the same address isn't saved twice


def test_short_stock(api, shop):
    res = api.post(ORDERS, checkout((shop["tab"], 2, "")), format="json")
    assert res.status_code == 400
    assert res.json() == {"items": ["Samsung Galaxy Tab S10 Ultra has only 1 left."]}
    assert not Order.objects.exists()
    assert ProductVariant.objects.get(pk=shop["tab"].pk).stock == 1


def test_out_of_stock_and_the_same_item_twice(api, shop):
    shop["tv"].stock = 0
    shop["tv"].save()
    res = api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json")
    assert res.json() == {"items": ['TCL 75C645 75" 4K QLED is out of stock. Remove it from your cart.']}
    res = api.post(ORDERS, checkout((shop["tab"], 1, ""), (shop["tab"], 1, "")), format="json")
    assert res.json() == {"items": ["Samsung Galaxy Tab S10 Ultra has only 1 left."]}  # lines are combined


def test_coming_soon_hidden_and_paused_store_items_are_refused(api, shop):
    res = api.post(ORDERS, checkout((shop["fold8"], 1, "")), format="json")
    assert res.json() == {"items": ["Samsung Galaxy Z Fold8 isn't on sale yet. Remove it from your cart."]}

    merchant = shop["tv"].product.merchant
    merchant.status = Merchant.Status.PAUSED
    merchant.save()
    res = api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json")
    assert res.json() == {"items": ['TCL 75C645 75" 4K QLED is no longer available. Remove it from your cart.']}

    res = api.post(ORDERS, {**checkout(), "items": [{"productId": 98765, "qty": 1}]}, format="json")
    assert res.json() == {"items": ["One of the items is no longer available. Remove it from your cart."]}


def test_made_up_variant_choice_is_refused(api, shop):
    res = api.post(ORDERS, checkout((shop["s25"], 1, "1TB · Gold")), format="json")
    assert res.json() == {"items": ["Choose the storage and colour for Samsung Galaxy S25 Ultra 256GB again."]}


@pytest.mark.parametrize(
    ("change", "errors"),
    [
        (lambda b: b["contact"].update(name="Jane"), {"contact": {"name": ["Enter your first and last name."]}}),
        (lambda b: b["contact"].update(phone="020 123"), {"contact": {"phone": ["Enter a Kenyan mobile number, like 0712 345 678."]}}),
        (lambda b: b["contact"].update(email="jane@"), {"contact": {"email": ["Enter an email address, like name@example.com."]}}),
        (lambda b: b["delivery"].update(county=""), {"delivery": {"county": ["Choose your county."]}}),
        (lambda b: b["delivery"].update(town="K"), {"delivery": {"town": ["Enter your town or area."]}}),
        (lambda b: b["delivery"].update(address="Rd"), {"delivery": {"address": ["Enter the street, building and house or office number."]}}),
        (lambda b: b["payment"].update(phone=""), {"payment": {"phone": ["Enter the M-Pesa number to send the payment prompt to."]}}),
        (lambda b: b.update(items=[]), {"items": ["Add something to your cart first."]}),
    ],
)  # fmt: skip
def test_checkout_messages(api, shop, change, errors):
    body = checkout((shop["tv"], 1, ""))
    change(body)
    res = api.post(ORDERS, body, format="json")
    assert res.status_code == 400
    assert res.json() == errors


def test_order_numbers_retry_on_a_clash(api, shop, monkeypatch):
    from apps.orders import services

    numbers = iter(["BS-261202-1111", "BS-261202-1111", "BS-261202-2222"])
    monkeypatch.setattr(services, "new_number", lambda: next(numbers))
    first = api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json").json()["number"]
    second = api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json").json()["number"]
    assert (first, second) == ("BS-261202-1111", "BS-261202-2222")


def test_placing_orders_is_throttled(api, shop, settings):
    from rest_framework.settings import api_settings

    rates = {**api_settings.DEFAULT_THROTTLE_RATES, "place_order": "2/hour"}
    monkey = pytest.MonkeyPatch()
    monkey.setattr("apps.orders.throttles.PlaceOrderThrottle.THROTTLE_RATES", rates)
    try:
        api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json")
        api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json")
        assert api.post(ORDERS, checkout((shop["tv"], 1, "")), format="json").status_code == 429
    finally:
        monkey.undo()


@pytest.mark.django_db(transaction=True)
def test_two_checkouts_for_the_last_unit_only_one_wins(shop):
    """Both requests lock the variant row; the second sees the stock the first took."""
    from rest_framework.test import APIClient

    results = []
    barrier = threading.Barrier(2)

    def buy():
        barrier.wait()
        res = APIClient().post(ORDERS, checkout((shop["tab"], 1, "")), format="json")
        results.append(res.status_code)
        connection.close()

    threads = [threading.Thread(target=buy) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == [201, 400]
    assert ProductVariant.objects.get(pk=shop["tab"].pk).stock == 0
    assert Order.objects.filter(status=OrderStatus.AWAITING_PAYMENT).count() == 1
