from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import admin_api, signed_in, staff, user  # noqa: F401
from apps.orders import services as orders
from apps.orders.models import Order, OrderStatus, VatSettings
from apps.orders.tests.conftest import checkout, shop  # noqa: F401
from apps.promotions.models import Coupon

from .test_deals import make_deal

pytestmark = pytest.mark.django_db
CHECK, ORDERS, COUPONS = "/api/coupons/check/", "/api/orders/", "/api/admin/coupons/"


def coupon(**fields):
    return Coupon.objects.create(**{"code": "KARIBU10", "value": 10, **fields})


def check(api, *items, code="karibu10 "):
    return api.post(CHECK, {"code": code, "items": [{"productId": v.id, "qty": q} for v, q in items]}, format="json")


def place(shop, *items, email="jane@example.com", phone="0712 345 678", code="KARIBU10", **extra):  # noqa: F811
    body = checkout(*(items or [(shop["tv"], 1, "")]), coupon=code, **extra)
    body["contact"] = {"name": "Jane Wanjiku", "email": email, "phone": phone}
    return APIClient().post(ORDERS, body, format="json")


def refused(res) -> str:
    assert res.status_code == 400, res.json()
    return res.json()["coupon"][0]


def test_percent_off_with_a_cap(api, shop):  # noqa: F811
    c = coupon()
    assert check(api, (shop["tv"], 1)).json() == {"code": "KARIBU10", "kind": "percent", "discount": 19680}
    c.max_discount = 5000
    c.save()
    assert check(api, (shop["tv"], 1)).json()["discount"] == 5000
    order = place(shop).json()
    assert (order["discount"], order["couponCode"], order["total"]) == (5000, "KARIBU10", 196800 - 5000 + 300)


def test_amount_off_never_leaves_nothing_to_pay(shop):  # noqa: F811
    coupon(kind="fixed", value=500000)
    order = place(shop, method="pickup", county="").json()
    assert (order["discount"], order["total"]) == (196799, 1)


def test_free_delivery(api, shop):  # noqa: F811
    c = coupon(kind="free_delivery", value=0)
    assert check(api, (shop["tv"], 1)).json() == {"code": "KARIBU10", "kind": "free_delivery", "discount": 0}
    pickup = place(shop, method="pickup", county="").json()
    assert (pickup["discount"], pickup["couponCode"]) == (0, "") and c.orders.count() == 0  # not used up
    order = place(shop, county="Mombasa").json()
    assert (order["deliveryFee"], order["discount"], order["total"]) == (600, 600, 196800)


def test_vat_is_worked_out_after_the_discount(shop):  # noqa: F811
    VatSettings.objects.create(enabled=True, pin="P051234567X")
    coupon()
    order = place(shop).json()
    assert order["vatAmount"] == round(order["total"] * 16 / 116)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"code": "OTHER"}, "We couldn't find that code. Check it and try again."),
        ({"active": False}, "We couldn't find that code. Check it and try again."),
        ({"starts_at": 1}, "We couldn't find that code. Check it and try again."),
        ({"ends_at": -1}, "This code has ended."),
        ({"min_spend": 200000}, "Spend Ksh200,000 or more to use this code."),
    ],
)
def test_codes_that_dont_apply(api, shop, fields, message):  # noqa: F811
    for key in ("starts_at", "ends_at"):
        if key in fields:
            fields[key] = timezone.now() + timedelta(days=fields[key])
    coupon(**fields)
    assert refused(check(api, (shop["tv"], 1))) == message
    assert refused(place(shop)) == message
    assert Order.objects.count() == 0


def test_not_on_timed_deals_unless_allowed(api, shop):  # noqa: F811
    c = coupon(min_spend=130000)
    make_deal((shop["tv"], 180000))
    assert refused(check(api, (shop["tv"], 1))) == "This code can't be used on items in a timed deal."
    assert "outside timed deals" in refused(check(api, (shop["tv"], 1), (shop["s25"], 1)))
    assert check(api, (shop["tv"], 1), (shop["s25"], 2)).json()["discount"] == 24000  # only the phones
    c.with_deals = True
    c.save()
    assert check(api, (shop["tv"], 1)).json()["discount"] == 18000


def test_usage_limits_and_what_gives_a_use_back(shop):  # noqa: F811
    coupon(usage_limit=2)
    first = place(shop)
    assert first.status_code == 201
    assert refused(place(shop, email="JANE@example.com", phone="0722 000 111")) == "You've already used this code."
    assert refused(place(shop, email="else@example.com")) == "You've already used this code."  # the same phone
    assert place(shop, email="bob@example.com", phone="0722 000 111").status_code == 201
    assert refused(place(shop, email="dee@example.com", phone="0733 000 111")) == "This code has been used up."

    orders.transition(Order.objects.get(number=first.json()["number"]), OrderStatus.CANCELLED)
    assert place(shop, email="dee@example.com", phone="0733 000 111").status_code == 201


def test_retrying_a_failed_payment_needs_the_use_to_be_free(shop):  # noqa: F811
    coupon(usage_limit=1)
    order = Order.objects.get(number=place(shop).json()["number"])
    orders.transition(order, OrderStatus.PAYMENT_FAILED)
    assert place(shop, email="bob@example.com", phone="0722 000 111").status_code == 201
    with pytest.raises(Exception, match="used up"):
        orders.transition(order, OrderStatus.AWAITING_PAYMENT)
    Order.objects.exclude(pk=order.pk).update(status=OrderStatus.CANCELLED)
    assert orders.transition(order, OrderStatus.AWAITING_PAYMENT).discount == 19680


def test_signed_in_buyers_hear_about_used_codes_in_the_cart(signed_in, shop):  # noqa: F811
    coupon()
    assert place(shop).status_code == 201
    Order.objects.update(email="old@example.com", phone="254722000111")
    from apps.accounts.models import User

    Order.objects.update(user=User.objects.get(email="jane@example.com"))
    assert refused(check(signed_in, (shop["tv"], 1))) == "You've already used this code."


def test_a_changed_total_is_refused_not_charged(shop):  # noqa: F811
    res = place(shop, code="", expectedTotal=180300)  # a deal ended while the buyer was filling in the form
    assert res.status_code == 400
    assert res.json() == {"total": ["Prices have changed since you opened this page. Check the new total, then pay."]}
    assert Order.objects.count() == 0
    assert place(shop, code="", expectedTotal=197100).status_code == 201


def test_staff_manage_coupons(admin_api, shop):  # noqa: F811
    res = admin_api.post(
        COUPONS, {"code": " save 500 ", "kind": "fixed", "value": 500, "maxDiscount": 9}, format="json"
    )
    assert res.status_code == 201, res.json()
    row = res.json()
    assert (row["code"], row["maxDiscount"], row["perCustomer"], row["state"], row["uses"]) == (
        "SAVE500",
        0,
        1,
        "live",
        0,
    )
    place(shop, code="save500")
    [row] = admin_api.get(COUPONS).json()
    assert (row["uses"], row["given"]) == (1, 500)
    row = admin_api.patch(f"{COUPONS}{row['id']}/", {"active": False}, format="json").json()
    assert (row["state"], row["uses"], row["value"]) == ("off", 1, 500)
    assert admin_api.delete(f"{COUPONS}{row['id']}/").status_code == 204
    order = Order.objects.get()
    assert (order.coupon_id, order.coupon_code, order.discount) == (None, "SAVE500", 500)


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({"code": "A!", "value": 5}, {"code": ["Use 3 to 24 letters and digits, like KARIBU10."]}),
        ({"code": "karibu10", "value": 5}, {"code": ["Another coupon already uses this code."]}),
        ({"code": "HALF", "value": 95}, {"value": ["Enter a percent from 1 to 90."]}),
        ({"code": "HALF", "kind": "fixed", "value": 0}, {"value": ["Enter the amount to take off, in Ksh."]}),
        ({"code": "HALF", "value": 5, "startsAt": "2027-01-02T00:00:00+03:00", "endsAt": "2027-01-01T00:00:00+03:00"},
         {"endsAt": ["The end must be after the start."]}),
    ],
)  # fmt: skip
def test_coupon_field_messages(admin_api, body, errors):  # noqa: F811
    coupon()
    res = admin_api.post(COUPONS, body, format="json")
    assert res.status_code == 400 and res.json() == errors


def test_the_receipt_and_export_show_the_code(shop, admin_api, django_capture_on_commit_callbacks):  # noqa: F811
    from django.template.loader import render_to_string

    from apps.notifications.services import _summary

    coupon()
    place(shop)
    order = Order.objects.get()
    for kind in ("html", "txt"):
        assert "Code KARIBU10" in render_to_string(f"emails/order_receipt.{kind}", _summary(order))
    header, row = admin_api.get("/api/admin/orders/export/").content.decode("utf-8-sig").splitlines()[:2]
    assert "Discount (Ksh),Coupon" in header and "19680,KARIBU10" in row


def test_guessing_codes_is_limited(api, shop, settings):  # noqa: F811
    codes = [check(api, (shop["tv"], 1), code=f"GUESS{i}").status_code for i in range(41)]
    assert codes[0] == 400 and codes[-1] == 429
