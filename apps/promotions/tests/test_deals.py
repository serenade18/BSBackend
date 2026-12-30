from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.tests.conftest import admin_api, signed_in, staff, user  # noqa: F401
from apps.orders.models import Order
from apps.orders.tests.conftest import checkout, shop  # noqa: F401
from apps.promotions import services
from apps.promotions.models import Deal, DealItem

pytestmark = pytest.mark.django_db
DEALS = "/api/admin/deals/"


def make_deal(*prices, start=-1, end=1, **fields):
    """Hours from now."""
    now = timezone.now()
    deal = Deal.objects.create(name="Weekend deals", starts_at=now + timedelta(hours=start),
                               ends_at=now + timedelta(hours=end), **fields)  # fmt: skip
    for variant, price in prices:
        DealItem.objects.create(deal=deal, variant=variant, price=price)
    return deal


def product(api, slug="tcl-75c645"):
    return api.get(f"/api/products/{slug}/").json()


def test_a_running_deal_changes_the_price_everywhere(api, shop):  # noqa: F811
    deal = make_deal((shop["tv"], 180000), (shop["s25"], 110000))
    tv, s25 = product(api), product(api, "galaxy-s25-ultra-256")
    assert (tv["price"], tv["compareAtPrice"]) == (180000, 196800)  # no original price: its own is crossed out
    assert (s25["price"], s25["compareAtPrice"]) == (110000, 130000)
    assert tv["deal"]["name"] == "Weekend deals" and tv["deal"]["regularPrice"] == 196800
    assert tv["deal"]["regularCompareAtPrice"] is None
    assert s25["storageOptions"][0]["price"] == 110000
    assert [p["slug"] for p in api.get("/api/products/?deals=true").json()] == ["galaxy-s25-ultra-256", "tcl-75c645"]
    assert len(api.get("/api/home/").json()["deals"]) == 2

    order = api.post("/api/orders/", checkout((shop["tv"], 2, "")), format="json").json()
    assert (order["subtotal"], order["savings"], order["total"]) == (360000, 2 * 16800, 360300)
    assert order["items"][0]["price"] == 180000
    deal.delete()
    assert product(api)["price"] == 196800
    assert Order.objects.get().total == 360300  # placed orders keep their price


@pytest.mark.parametrize("fields", [{"start": 1, "end": 2}, {"start": -2, "end": -1}, {"active": False}])
def test_deals_that_arent_running_change_nothing(api, shop, fields):  # noqa: F811
    make_deal((shop["tv"], 180000), **fields)
    tv = product(api)
    assert (tv["price"], tv["compareAtPrice"], tv["deal"]) == (196800, None, None)
    assert api.get("/api/products/?deals=true").json() == []


def test_the_lowest_deal_wins_and_a_dearer_one_is_ignored(api, shop):  # noqa: F811
    make_deal((shop["tv"], 185000))
    make_deal((shop["tv"], 180000))
    assert product(api)["price"] == 180000
    Deal.objects.all().delete()
    make_deal((shop["tv"], 190000))
    shop["tv"].price = 150000  # the normal price has since dropped below the deal's
    shop["tv"].save()
    assert (product(api)["price"], product(api)["deal"]) == (150000, None)


def test_cached_prices_expire_when_the_next_deal_changes(shop):  # noqa: F811
    from apps.catalog.cache import TTL, _ttl

    assert services.seconds_to_next_change() is None and _ttl() == TTL
    make_deal((shop["tv"], 180000), start=-1, end=5)
    assert _ttl() == TTL
    soon = make_deal((shop["tv"], 170000), start=2, end=3)
    Deal.objects.filter(pk=soon.pk).update(starts_at=timezone.now() + timedelta(seconds=40))
    assert 30 <= _ttl() <= 40


def test_listing_products_with_deals_takes_no_query_per_product(api, shop, django_assert_max_num_queries):  # noqa: F811
    make_deal((shop["tv"], 180000), (shop["s25"], 110000), (shop["tab"], 100000))
    with django_assert_max_num_queries(8):
        assert len(api.get("/api/products/").json()) == 4


def body(shop, **changes):  # noqa: F811
    now = timezone.now()
    return {"name": "Flash sale", "startsAt": (now - timedelta(hours=1)).isoformat(),
            "endsAt": (now + timedelta(days=1)).isoformat(),
            "items": [{"variant": shop["tv"].pk, "price": 150000}], **changes}  # fmt: skip


def test_staff_create_edit_and_delete_a_deal(admin_api, shop):  # noqa: F811
    res = admin_api.post(DEALS, body(shop), format="json")
    assert res.status_code == 201, res.json()
    deal = res.json()
    assert deal["state"] == "live" and deal["items"][0]["regularPrice"] == 196800
    assert product(admin_api)["price"] == 150000

    res = admin_api.patch(
        f"{DEALS}{deal['id']}/", {"items": [{"variant": shop["s25"].pk, "price": 99000}]}, format="json"
    )
    assert [i["slug"] for i in res.json()["items"]] == ["galaxy-s25-ultra-256"]
    assert product(admin_api)["price"] == 196800
    assert admin_api.patch(f"{DEALS}{deal['id']}/", {"active": False}, format="json").json()["state"] == "off"
    assert product(admin_api, "galaxy-s25-ultra-256")["price"] == 120000
    assert admin_api.delete(f"{DEALS}{deal['id']}/").status_code == 204
    assert admin_api.get(DEALS).json() == []


def test_deal_field_messages(admin_api, shop):  # noqa: F811
    def errors(**changes):
        res = admin_api.post(DEALS, body(shop, **changes), format="json")
        assert res.status_code == 400
        return res.json()

    tv = shop["tv"]
    assert errors(name=" ") == {"name": ["Name the deal, like Weekend deals."]}
    assert errors(items=[]) == {"items": {"nonFieldErrors": ["Add at least one product."]}}
    assert errors(endsAt=(timezone.now() - timedelta(days=2)).isoformat()) == {
        "endsAt": ["The end must be after the start."]
    }
    assert errors(items=[{"variant": tv.pk, "price": 196800}]) == {
        "items": [f"The deal price of {tv.name} must be below its price, Ksh196,800."]
    }
    assert errors(items=[{"variant": tv.pk, "price": 5}] * 2) == {"items": [f"{tv.name} is in the deal twice."]}
    fold = shop["fold8"]
    assert "isn't on sale yet" in errors(items=[{"variant": fold.pk, "price": 5}])["items"][0]


def test_buyers_cant_open_the_deals_or_coupons(signed_in):  # noqa: F811
    assert signed_in.get(DEALS).status_code == 401
    assert signed_in.get("/api/admin/coupons/").status_code == 401
