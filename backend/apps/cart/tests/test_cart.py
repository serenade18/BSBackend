import pytest
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import sign_in
from apps.accounts.tests.factories import UserFactory
from apps.cart.models import CartItem
from apps.catalog.models import Product
from apps.catalog.tests.factories import ProductFactory, VariantFactory
from apps.merchants.models import Merchant
from apps.merchants.tests.factories import MerchantFactory

pytestmark = pytest.mark.django_db
CART = "/api/cart/"
MERGE = "/api/cart/merge/"


@pytest.fixture
def items():
    samsung = MerchantFactory(brand="Samsung")
    return {
        "s25": VariantFactory(product=ProductFactory(merchant=samsung), slug="s25"),
        "tv": VariantFactory(product=ProductFactory(name="TCL TV", merchant=MerchantFactory(brand="TCL")), slug="tv"),
        "fold8": VariantFactory(
            product=ProductFactory(name="Fold8", status=Product.Status.COMING_SOON, merchant=samsung),
            slug="fold8",
            price=0,
        ),
        "hidden": VariantFactory(
            product=ProductFactory(name="Old", status=Product.Status.HIDDEN, merchant=samsung), slug="old"
        ),
    }


def line(v, qty=1, variant=""):
    return {"productId": v.id, "variant": variant, "qty": qty}


def test_cart_needs_a_buyer_session(api, admin_api):
    assert api.get(CART).status_code == 401
    assert api.put(CART, [], format="json").status_code == 401
    assert admin_api.get(CART).status_code == 401  # admins don't shop


def test_empty_cart(signed_in):
    assert signed_in.get(CART).json() == []


def test_put_replaces_the_cart_and_returns_the_frontend_shape(signed_in, items):
    s25, tv = items["s25"], items["tv"]
    res = signed_in.put(CART, [line(s25, 1, "256GB · Titanium Black"), line(tv, 2)], format="json")
    assert res.status_code == 200
    assert res.json() == [
        {"key": f"{s25.id}|256GB · Titanium Black", "productId": s25.id, "variant": "256GB · Titanium Black", "qty": 1},
        {"key": str(tv.id), "productId": tv.id, "variant": "", "qty": 2},
    ]
    assert signed_in.get(CART).json() == res.json()

    res = signed_in.put(CART, [line(tv, 1)], format="json")
    assert [(i["productId"], i["qty"]) for i in res.json()] == [(tv.id, 1)]
    assert signed_in.put(CART, [], format="json").json() == []


def test_two_colours_of_one_phone_are_separate_lines(signed_in, items):
    s25 = items["s25"]
    res = signed_in.put(CART, [line(s25, 1, "Titanium Black"), line(s25, 1, "Titanium Gray")], format="json")
    assert len(res.json()) == 2


def test_quantities_are_capped_at_5_and_duplicates_combined(signed_in, items):
    s25 = items["s25"]
    res = signed_in.put(CART, [line(s25, 9), line(items["tv"], 3), line(items["tv"], 4)], format="json")
    assert [i["qty"] for i in res.json()] == [5, 5]


def test_unknown_hidden_coming_soon_and_paused_store_lines_are_dropped(signed_in, items):
    paused = VariantFactory(product=ProductFactory(name="Sony", merchant=MerchantFactory(brand="Sony",
                            status=Merchant.Status.PAUSED)), slug="sony")  # fmt: skip
    body = [
        line(items["s25"]),
        line(items["fold8"]),
        line(items["hidden"]),
        line(paused),
        {"productId": 99999, "qty": 1},
    ]
    res = signed_in.put(CART, body, format="json")
    assert [i["productId"] for i in res.json()] == [items["s25"].id]


def test_saved_lines_hide_while_a_product_is_unavailable_and_return_after(signed_in, items):
    signed_in.put(CART, [line(items["tv"], 2)], format="json")
    product = items["tv"].product
    product.status = Product.Status.HIDDEN
    product.save()
    assert signed_in.get(CART).json() == []
    product.status = Product.Status.ACTIVE
    product.save()
    assert signed_in.get(CART).json()[0]["qty"] == 2


@pytest.mark.parametrize(
    "body",
    [
        {"productId": 1, "qty": 1},  # not a list
        [{"productId": "abc", "qty": 1}],
        [{"productId": 1, "qty": 0}],
        [{"qty": 1}],
    ],
)
def test_bad_input_is_400(signed_in, items, body):
    assert signed_in.put(CART, body, format="json").status_code == 400


# ---- Merge after sign-in ---------------------------------------------------------------------


def test_merge_adds_quantities_capped_at_5(signed_in, items):
    s25, tv = items["s25"], items["tv"]
    signed_in.put(CART, [line(s25, 3, "Black"), line(tv, 1)], format="json")

    res = signed_in.post(MERGE, [line(s25, 4, "Black"), line(s25, 1, "Gray"), line(tv, 1)], format="json")
    assert res.status_code == 200
    assert {(i["productId"], i["variant"]): i["qty"] for i in res.json()} == {
        (s25.id, "Black"): 5,
        (tv.id, ""): 2,
        (s25.id, "Gray"): 1,
    }


def test_merge_drops_unsellable_lines(signed_in, items):
    res = signed_in.post(
        MERGE, [line(items["fold8"]), line(items["hidden"]), {"productId": 424242, "qty": 1}], format="json"
    )
    assert res.json() == []
    assert not CartItem.objects.exists()


def test_merge_into_an_empty_cart(signed_in, items):
    res = signed_in.post(MERGE, [line(items["tv"], 2)], format="json")
    assert [(i["productId"], i["qty"]) for i in res.json()] == [(items["tv"].id, 2)]


def test_other_buyers_carts_are_untouched(api, user, items):
    other = UserFactory(email="other@example.com")
    CartItem.objects.create(user=other, variant=items["tv"], qty=4)

    sign_in(api, user.email)
    api.put(CART, [line(items["s25"])], format="json")
    api.post(MERGE, [line(items["tv"], 1)], format="json")
    api.put(CART, [], format="json")

    assert list(CartItem.objects.filter(user=other).values_list("variant_id", "qty")) == [(items["tv"].id, 4)]


def test_cart_writes_need_csrf(user, items):
    client = APIClient(enforce_csrf_checks=True)
    sign_in(client, user.email)
    assert client.put(CART, [line(items["tv"])], format="json").status_code == 403
    token = client.cookies["csrftoken"].value
    assert client.put(CART, [line(items["tv"])], format="json", HTTP_X_CSRFTOKEN=token).status_code == 200


def test_qty_constraint_in_the_database(user, items):
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        CartItem.objects.create(user=user, variant=items["tv"], qty=6)
