import datetime as dt
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import admin_api, admin_sign_in, staff  # noqa: F401
from apps.accounts.tests.factories import AdminFactory
from apps.catalog.models import Product
from apps.merchants import payouts
from apps.merchants.models import Merchant, Payout
from apps.orders import services as orders
from apps.orders.models import Order, OrderEvent, OrderStatus
from apps.orders.tests.conftest import checkout, shop  # noqa: F401

from .factories import MerchantFactory

pytestmark = pytest.mark.django_db
S = OrderStatus
URL = "/api/admin/merchants/payouts/"


def order(api, *items, deliver=True) -> Order:
    res = api.post("/api/orders/", checkout(*items), format="json")
    assert res.status_code == 201, res.json()
    o = Order.objects.get(number=res.json()["number"])
    o.paid_at = timezone.now()
    o.save()
    for to in [S.PLACED, S.CONFIRMED, S.SHIPPED] + ([S.DELIVERED] if deliver else []):
        orders.transition(o, to)
    return o


@pytest.fixture
def sales(api, shop):  # noqa: F811
    """Samsung (8% commission): 2 x S25 delivered = 240,000; a tab order not yet delivered.
    TCL (0%): 1 TV delivered = 196,800."""
    samsung = shop["s25"].product.merchant
    samsung.commission_rate = Decimal("8")
    samsung.save()
    order(api, (shop["s25"], 2, ""))
    order(api, (shop["tab"], 1, ""), deliver=False)
    order(api, (shop["tv"], 1, ""))
    return shop


def test_balances_count_delivered_items_less_the_commission_when_ordered(admin_api, sales):  # noqa: F811
    samsung = sales["s25"].product.merchant
    samsung.commission_rate = Decimal("20")  # a later change doesn't touch orders already placed
    samsung.save()
    body = admin_api.get(URL).json()
    rows = {r["id"]: r for r in body["stores"]}
    s = rows[samsung.slug]
    assert (s["sales"], s["commission"], s["net"], s["paid"], s["balance"]) == (240000, 19200, 220800, 0, 220800)
    assert s["commissionRate"] == 20.0 and s["lastPayout"] is None
    tv = rows[sales["tv"].product.merchant.slug]
    assert (tv["sales"], tv["commission"], tv["balance"]) == (196800, 0, 196800)
    assert body["totals"] == {"sales": 436800, "commission": 19200, "net": 417600, "paid": 0, "balance": 417600}


def test_record_payout_rules_history_and_delete(admin_api, sales):  # noqa: F811
    samsung = sales["s25"].product.merchant
    today = timezone.localdate()
    body = {"merchant": samsung.slug, "amount": 300000, "method": "sasapay", "reference": "SP123", "paidOn": str(today)}
    res = admin_api.post(URL, body, format="json")
    assert res.status_code == 400
    assert res.json() == {"amount": [f"That's more than the KES 220,800 Bigstore owes {samsung.name}."]}
    res = admin_api.post(URL, {**body, "reference": " ", "paidOn": str(today + dt.timedelta(days=1))}, format="json")
    assert res.json() == {"reference": [payouts.ENTER_REFERENCE], "paidOn": [payouts.FUTURE_DATE]}
    assert admin_api.post(URL, {**body, "merchant": "nope"}, format="json").json() == {
        "merchant": ["Choose the store."]
    }

    res = admin_api.post(URL, {**body, "amount": 200000, "note": "November"}, format="json")
    assert res.status_code == 201, res.content
    payout = res.json()
    assert payout["merchantName"] == samsung.name and payout["recordedBy"] and payout["amount"] == 200000
    row = next(r for r in admin_api.get(URL).json()["stores"] if r["id"] == samsung.slug)
    assert (row["paid"], row["balance"], row["lastPayout"]) == (200000, 20800, str(today))

    history = admin_api.get(f"{URL}history/", {"merchant": samsung.slug}).json()
    assert history["count"] == 1 and history["results"][0]["reference"] == "SP123"
    assert admin_api.delete(f"{URL}{payout['id']}/").status_code == 204
    assert Payout.objects.count() == 0


def test_monthly_statement(admin_api, sales):  # noqa: F811
    samsung = sales["s25"].product.merchant
    # An earlier delivery, last month: part of the opening balance
    earlier = order(admin_api, (sales["s25"], 1, ""))
    month = timezone.localdate().replace(day=1)
    OrderEvent.objects.filter(order=earlier, to_status=S.DELIVERED).update(
        at=timezone.make_aware(dt.datetime.combine(month - dt.timedelta(days=3), dt.time(12)))
    )
    Payout.objects.create(merchant=samsung, amount=50000, method="bank", reference="B1", paid_on=month)

    res = admin_api.get(f"{URL}statements/{samsung.slug}/", {"month": month.strftime("%Y-%m")})
    assert res.status_code == 200, res.content
    st = res.json()
    assert st["opening"] == 120000 - 9600
    [line] = st["lines"]
    assert line["items"] == [f"2 x {Order.objects.get(number=line['order']).items.get().name}"]
    assert (line["sales"], line["commission"], line["net"]) == (240000, 19200, 220800)
    assert st["totals"] == {"sales": 240000, "commission": 19200, "net": 220800, "paid": 50000}
    assert [p["reference"] for p in st["payouts"]] == ["B1"]
    assert st["closing"] == 110400 + 220800 - 50000
    assert admin_api.get(f"{URL}statements/{samsung.slug}/", {"month": "soon"}).json() == {"month": [payouts.BAD_MONTH]}


def test_payouts_and_commission_are_for_administrators(sales):
    member = AdminFactory(staff_role="catalogue")
    client = APIClient()
    admin_sign_in(client, member.email)
    assert client.get(URL).status_code == 403
    slug = sales["s25"].product.merchant.slug
    assert client.get(f"{URL}statements/{slug}/", {"month": "2026-11"}).status_code == 403
    res = client.patch(f"/api/admin/merchants/{slug}/", {"commissionRate": "5"}, format="json")
    assert res.status_code == 400 and res.json() == {
        "commissionRate": ["Only administrators can change the commission."]
    }
    assert client.patch(f"/api/admin/merchants/{slug}/", {"contactEmail": "s@x.co"}, format="json").status_code == 200


def test_commission_rate_is_checked(admin_api):  # noqa: F811
    m = MerchantFactory(brand="Oppo")
    for bad in ("-1", "101", "abc", "7.555"):
        res = admin_api.patch(f"/api/admin/merchants/{m.slug}/", {"commissionRate": bad}, format="json")
        assert res.json() == {"commissionRate": ["Enter a percentage from 0 to 100, like 8 or 7.5."]}, bad
    assert (
        admin_api.patch(f"/api/admin/merchants/{m.slug}/", {"commissionRate": "7.5"}, format="json").json()[
            "commissionRate"
        ]
        == 7.5
    )


def test_delete_store_only_when_unused(admin_api, sales):  # noqa: F811
    samsung = sales["s25"].product.merchant
    res = admin_api.delete(f"/api/admin/merchants/{samsung.slug}/")
    assert res.status_code == 400
    assert res.json()["detail"] == [
        f"{samsung.name} can't be deleted while it has products and orders. Pause the store instead."
    ]
    spare = MerchantFactory(brand="Nokia")
    assert admin_api.delete(f"/api/admin/merchants/{spare.slug}/").status_code == 204
    assert not Merchant.objects.filter(pk=spare.pk).exists()
    assert Product.objects.filter(merchant=samsung).exists()


def test_a_store_called_payouts_gets_another_id(admin_api):  # noqa: F811
    res = admin_api.post("/api/admin/merchants/", {"name": "Payouts", "brand": "X"}, format="json")
    assert res.json()["id"] == "payouts-store"
