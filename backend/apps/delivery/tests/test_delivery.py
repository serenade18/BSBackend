import pytest
from django.core.exceptions import ValidationError

from apps.catalog.models import Product
from apps.catalog.tests.factories import ProductFactory, VariantFactory
from apps.delivery import services
from apps.delivery.models import DeliveryRate
from apps.merchants.models import Merchant
from apps.merchants.tests.factories import MerchantFactory

pytestmark = pytest.mark.django_db
QUOTE = "/api/delivery/quote/"


@pytest.fixture
def cart():
    """A Samsung phone, a second Samsung item (same store) and a TCL TV (another store)."""
    samsung = MerchantFactory(brand="Samsung")
    phone = VariantFactory(product=ProductFactory(merchant=samsung), slug="phone", price=120000)
    buds = VariantFactory(product=ProductFactory(name="Galaxy Buds", merchant=samsung), slug="buds", price=15000)
    tv = VariantFactory(product=ProductFactory(name="TCL TV", brand="TCL", merchant=MerchantFactory(brand="TCL")),
                        slug="tv", price=62700)  # fmt: skip
    return {"phone": phone, "buds": buds, "tv": tv}


def body(method="delivery", county="Nairobi", items=()):
    return {"method": method, "county": county, "items": [{"productId": v.id, "qty": q} for v, q in items]}


# ---- services.quote: the rules -----------------------------------------------------------


def test_defaults_are_the_frontend_placeholders():
    r = DeliveryRate.get_solo()
    assert (r.nairobi_fee, r.nairobi_eta, r.other_fee, r.other_eta, r.pickup_eta, r.free_over) == (
        300, "1–2 business days", 600, "2–4 business days", "Ready in 1 business day", 0,
    )  # fmt: skip


def test_pickup_is_free_with_the_pickup_eta():
    assert services.quote("pickup", "", 3, 500000) == services.Quote(0, "Ready in 1 business day")


def test_nairobi_and_other_counties():
    assert services.quote("delivery", "Nairobi", 1, 1000) == services.Quote(300, "1–2 business days")
    assert services.quote("delivery", "Mombasa", 1, 1000) == services.Quote(600, "2–4 business days")


def test_each_store_ships_separately():
    assert services.quote("delivery", "Nairobi", 2, 1000).fee == 600
    assert services.quote("delivery", "Kisumu", 3, 1000).fee == 1800


def test_free_over_threshold():
    rate = DeliveryRate.get_solo()
    rate.free_over = 100000
    rate.save()
    assert services.quote("delivery", "Nairobi", 2, 99999).fee == 600
    assert services.quote("delivery", "Nairobi", 2, 100000) == services.Quote(0, "1–2 business days")
    assert services.quote("delivery", "Turkana", 1, 150000) == services.Quote(0, "2–4 business days")


def test_free_over_0_means_never_free():
    assert services.quote("delivery", "Nairobi", 1, 10_000_000).fee == 300


def test_missing_county_for_delivery():
    with pytest.raises(ValidationError) as exc:
        services.quote("delivery", "", 1, 1000)
    assert exc.value.message_dict == {"county": ["Choose your county."]}


# ---- POST /api/delivery/quote/ ------------------------------------------------------------


def test_quote_counts_stores_from_the_catalogue(api, cart):
    res = api.post(QUOTE, body(items=[(cart["phone"], 1), (cart["buds"], 2)]), format="json")
    assert res.status_code == 200
    assert res.json() == {"fee": 300, "eta": "1–2 business days"}  # one store

    res = api.post(QUOTE, body(county="Nakuru", items=[(cart["phone"], 1), (cart["tv"], 1)]), format="json")
    assert res.json() == {"fee": 1200, "eta": "2–4 business days"}  # two stores


def test_quote_uses_server_prices_for_the_free_threshold(api, cart):
    rate = DeliveryRate.get_solo()
    rate.free_over = 130000
    rate.save()
    # 120,000 + 15,000 = 135,000 on the server, whatever the client thinks the prices are
    items = body(items=[(cart["phone"], 1), (cart["buds"], 1)])
    items["items"][0]["price"] = 1
    assert api.post(QUOTE, items, format="json").json()["fee"] == 0
    assert api.post(QUOTE, body(items=[(cart["phone"], 1)]), format="json").json()["fee"] == 300


def test_quote_pickup(api, cart):
    res = api.post(QUOTE, body(method="pickup", county="", items=[(cart["tv"], 1)]), format="json")
    assert res.json() == {"fee": 0, "eta": "Ready in 1 business day"}


@pytest.mark.parametrize(
    ("payload", "errors"),
    [
        ({"method": "drone", "county": "Nairobi", "items": []}, {"method": ["Choose delivery or pickup."]}),
        ({"method": "delivery", "county": "", "items": "CART"}, None),
        ({"method": "delivery", "county": "Atlantis", "items": []}, {"county": ["Choose your county."]}),
    ],
)
def test_quote_field_messages(api, payload, errors):
    res = api.post(QUOTE, payload, format="json")
    assert res.status_code == 400
    if errors:
        assert res.json() == errors


def test_quote_missing_county(api, cart):
    res = api.post(QUOTE, body(county="", items=[(cart["phone"], 1)]), format="json")
    assert res.status_code == 400
    assert res.json() == {"county": ["Choose your county."]}


def test_quote_empty_cart(api):
    res = api.post(QUOTE, body(items=[]), format="json")
    assert res.json() == {"items": ["Add something to your cart first."]}


def test_quote_rejects_unknown_hidden_and_coming_soon_items(api, cart):
    unknown = {"method": "delivery", "county": "Nairobi", "items": [{"productId": 9999, "qty": 1}]}
    assert api.post(QUOTE, unknown, format="json").json() == {
        "items": ["One of the items in your cart is no longer available. Remove it and try again."]
    }

    cart["tv"].product.merchant.status = Merchant.Status.PAUSED
    cart["tv"].product.merchant.save()
    assert api.post(QUOTE, body(items=[(cart["tv"], 1)]), format="json").status_code == 400

    cart["buds"].product.status = Product.Status.COMING_SOON
    cart["buds"].product.save()
    res = api.post(QUOTE, body(items=[(cart["buds"], 1)]), format="json")
    assert res.json() == {"items": ["Galaxy Buds 256GB isn't on sale yet. Remove it from your cart."]}


def test_quote_qty_is_1_to_5(api, cart):
    res = api.post(QUOTE, body(items=[(cart["phone"], 6)]), format="json")
    assert res.status_code == 400
    assert "items" in res.json()


# ---- Rates: public read, staff write -------------------------------------------------------


def test_public_rates(api):
    assert api.get("/api/settings/delivery/").json() == {
        "nairobiFee": 300,
        "nairobiEta": "1–2 business days",
        "otherFee": 600,
        "otherEta": "2–4 business days",
        "pickupEta": "Ready in 1 business day",
        "freeOver": 0,
    }


def rates_body(**overrides):
    body = {"nairobiFee": 350, "nairobiEta": "Next day", "otherFee": 700, "otherEta": "2–3 business days",
            "pickupEta": "Ready today", "freeOver": 150000}  # fmt: skip
    body.update(overrides)
    return body


def test_staff_update_rates_and_the_public_cache_clears(api, admin_api):
    assert api.get("/api/settings/delivery/").json()["nairobiFee"] == 300  # now cached
    res = admin_api.put("/api/admin/settings/delivery/", rates_body(), format="json")
    assert res.status_code == 200
    assert res.json() == rates_body()
    assert api.get("/api/settings/delivery/").json() == rates_body()
    assert services.quote("delivery", "Nairobi", 1, 1000).fee == 350
    assert DeliveryRate.objects.count() == 1


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("nairobiFee", -1, "Enter a fee in Ksh (0 for free)."),
        ("otherFee", "abc", "Enter a fee in Ksh (0 for free)."),
        ("freeOver", -5, "Enter an amount in Ksh, or 0 for never."),
        ("pickupEta", " ", "Enter a delivery time, like 1–2 business days."),
        ("nairobiEta", "", "Enter a delivery time, like 1–2 business days."),
    ],
)
def test_rates_validation(admin_api, field, value, message):
    res = admin_api.put("/api/admin/settings/delivery/", rates_body(**{field: value}), format="json")
    assert res.status_code == 400
    assert res.json() == {field: [message]}


def test_put_needs_every_field(admin_api):
    body = rates_body()
    del body["pickupEta"]
    res = admin_api.put("/api/admin/settings/delivery/", body, format="json")
    assert res.json() == {"pickupEta": ["Enter a delivery time, like 1–2 business days."]}


def test_free_delivery_0_is_allowed(admin_api):
    res = admin_api.put("/api/admin/settings/delivery/", rates_body(nairobiFee=0, freeOver=0), format="json")
    assert res.status_code == 200


def test_buyers_and_signed_out_cannot_change_rates(api, signed_in):
    assert api.get("/api/admin/settings/delivery/").status_code == 401
    assert signed_in.put("/api/admin/settings/delivery/", rates_body(), format="json").status_code == 401
    assert DeliveryRate.get_solo().nairobi_fee == 300
