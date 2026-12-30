"""VAT: worked out of the total (never added to it), copied onto each order, off until there's a KRA PIN."""

from decimal import Decimal

import pytest
from django.template.loader import render_to_string

from apps.orders.models import Order, VatSettings
from apps.orders.serializers import VAT_PIN, VAT_RATE

from .conftest import checkout

pytestmark = pytest.mark.django_db
ADMIN, PUBLIC = "/api/admin/settings/vat/", "/api/settings/vat/"
ON = {"enabled": True, "rate": 16, "pin": "P051234567X"}


def place(api, shop):
    res = api.post("/api/orders/", checkout((shop["tv"], 1, "")), format="json")
    assert res.status_code == 201, res.json()
    return res.json()


def test_off_by_default(api, admin_api, shop):
    assert api.get(PUBLIC).json() == {"enabled": False, "rate": 16.0}
    assert admin_api.get(ADMIN).json() == {"enabled": False, "rate": 16, "pin": ""}
    order = place(api, shop)
    assert (order["total"], order["vatRate"], order["vatAmount"], order["sellerPin"]) == (197100, 0, 0, "")


def test_vat_is_inside_the_total_and_old_orders_keep_theirs(api, admin_api, shop):
    before = place(api, shop)
    res = admin_api.put(ADMIN, {**ON, "pin": " p051234567x "}, format="json")
    assert (res.status_code, res.json()) == (200, ON)
    assert api.get(PUBLIC).json() == {"enabled": True, "rate": 16.0}  # the PIN isn't public here

    order = place(api, shop)
    assert order["total"] == before["total"] == 197100  # the buyer pays the same
    assert (order["vatRate"], order["vatAmount"], order["sellerPin"]) == (16.0, 27186, "P051234567X")  # 197100 x 16/116

    admin_api.put(ADMIN, {**ON, "rate": 14.5}, format="json")
    saved = {o.number: o for o in Order.objects.all()}
    assert saved[order["number"]].vat_rate == Decimal("16") and saved[order["number"]].vat_amount == 27186
    assert saved[before["number"]].vat_amount == 0


@pytest.mark.parametrize(("total", "vat"), [(116, 16), (1, 0), (4, 1), (1000, 138), (0, 0)])
def test_rounded_to_the_shilling(total, vat):
    assert VatSettings(enabled=True, pin="P051234567X").on_order(total)["vat_amount"] == vat


@pytest.mark.parametrize(
    ("change", "errors"),
    [
        ({"pin": ""}, {"pin": [VAT_PIN]}),
        ({"pin": "12345"}, {"pin": [VAT_PIN]}),
        ({"rate": 0}, {"rate": [VAT_RATE]}),
        ({"rate": 100}, {"rate": [VAT_RATE]}),
        ({"rate": "x"}, {"rate": [VAT_RATE]}),
    ],
)
def test_validation(admin_api, change, errors):
    res = admin_api.put(ADMIN, {**ON, **change}, format="json")
    assert (res.status_code, res.json()) == (400, errors)
    assert VatSettings.get_solo().enabled is False


def test_can_be_off_without_a_pin(admin_api):
    assert admin_api.put(ADMIN, {"enabled": False, "rate": 16, "pin": ""}, format="json").status_code == 200


def test_buyers_are_refused(signed_in):
    assert signed_in.get(ADMIN).status_code == 401
    assert signed_in.put(ADMIN, ON, format="json").status_code == 401
    assert VatSettings.get_solo().enabled is False


def test_only_administrators(admin_api, staff):
    staff.staff_role = "orders"
    staff.save()
    assert admin_api.put(ADMIN, ON, format="json").status_code == 403


def test_report_and_receipt(api, admin_api, shop):
    admin_api.put(ADMIN, ON, format="json")
    number = place(api, shop)["number"]
    assert admin_api.get("/api/admin/reports/").json()["vat"] == 0  # not paid yet
    order = Order.objects.get(number=number)
    order.paid_at = order.placed_at
    order.status = "placed"
    order.save()
    assert admin_api.get("/api/admin/reports/").json()["vat"] == 27186
    order.refresh_from_db()
    for kind in ("html", "txt"):
        text = render_to_string(f"emails/order_receipt.{kind}", {"order": order, "items": [], "link": "x"})
        assert "Includes VAT (16%)" in text and "27,186" in text
        order.vat_rate = Decimal("10.00")
        assert "VAT (10%)" in render_to_string(f"emails/order_receipt.{kind}", {"order": order, "items": []})
        order.vat_rate = Decimal("16.00")
