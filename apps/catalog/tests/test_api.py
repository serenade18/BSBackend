import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.catalog.models import Product
from apps.merchants.models import Merchant
from apps.merchants.tests.factories import MerchantFactory

from .factories import CategoryFactory, ColourFactory, GroupFactory, ProductFactory, VariantFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def phones():
    """An S25 Ultra in two sizes, a Fold7, a coming-soon Fold8 and a TV in another category."""
    cat = CategoryFactory()
    GroupFactory(category=cat, key="new", label="New generation", sort_order=0)
    GroupFactory(category=cat, key="fold", label="Foldables", sort_order=1)
    s25 = ProductFactory(group_key="new", best_seller=True, watermark="ULTRA")
    s25_256 = VariantFactory(
        product=s25, slug="galaxy-s25-ultra-256", price=120000, compare_at_price=130000, sort_order=1
    )
    s25_512 = VariantFactory(product=s25, slug="galaxy-s25-ultra-512", storage="512GB", spec="512GB · 12GB RAM",
                             price=130000, compare_at_price=140000, sort_order=5)  # fmt: skip
    fold7 = VariantFactory(
        product=ProductFactory(name="Samsung Galaxy Z Fold7 256GB", group_key="fold", merchant=s25.merchant),
        slug="galaxy-z-fold7-256", price=184000, sort_order=3,
    )  # fmt: skip
    fold8 = VariantFactory(
        product=ProductFactory(name="Samsung Galaxy Z Fold8", group_key="fold", status=Product.Status.COMING_SOON,
                               merchant=s25.merchant),
        slug="galaxy-z-fold8", storage="", spec="Fold8 Ultra & Fold8", price=0, stock=0, sort_order=12,
    )  # fmt: skip
    tvs = CategoryFactory(slug="tvs-home-entertainment", name="TVs", option_label="Screen size")
    tv = VariantFactory(
        product=ProductFactory(name='TCL 55C645 55" 4K QLED', brand="TCL", category=tvs,
                               merchant=MerchantFactory(brand="TCL")),
        slug="tcl-55c645", storage="", option='55"', spec="4K QLED · Google TV", price=62700, sort_order=13,
    )  # fmt: skip
    return {"s25_256": s25_256, "s25_512": s25_512, "fold7": fold7, "fold8": fold8, "tv": tv}


# ---- Products -----------------------------------------------------------------------------


def test_product_card_shape_matches_the_spec_example(api, phones):
    v = phones["s25_256"]
    item = api.get("/api/products/?slugs=galaxy-s25-ultra-256").json()[0]
    image = item.pop("image")
    assert item == {
        "id": v.id,
        "slug": "galaxy-s25-ultra-256",
        "name": "Samsung Galaxy S25 Ultra 256GB",
        "brand": "Samsung",
        "price": 120000,
        "compareAtPrice": 130000,
        "category": "smartphones",
        "spec": "256GB · 12GB RAM",
        "storage": "256GB",
        "option": None,
        "group": "new",
        "merchant": "Bigstore",
        "comingSoon": False,
        "inStock": True,
        "deal": None,
        "rating": None,
        "reviewCount": 0,
    }
    assert image["src"].startswith("http://testserver/media/catalog/products/phone")
    assert (image["width"], image["height"], image["alt"]) == (47, 47, "Samsung Galaxy S25 Ultra")


def test_list_by_category_in_display_order(api, phones):
    slugs = [p["slug"] for p in api.get("/api/products/?category=smartphones").json()]
    assert slugs == ["galaxy-s25-ultra-256", "galaxy-z-fold7-256", "galaxy-s25-ultra-512", "galaxy-z-fold8"]
    assert [p["slug"] for p in api.get("/api/products/?category=tvs-home-entertainment").json()] == ["tcl-55c645"]
    assert api.get("/api/products/?category=nope").json() == []


def test_list_everything(api, phones):
    assert len(api.get("/api/products/").json()) == 5


def test_coming_soon_shows_price_0(api, phones):
    phones["fold8"].price = 199000
    phones["fold8"].save()
    item = api.get("/api/products/?slugs=galaxy-z-fold8").json()[0]
    assert (item["price"], item["compareAtPrice"], item["comingSoon"], item["inStock"]) == (0, None, True, False)


def test_tv_option_and_no_storage(api, phones):
    item = api.get("/api/products/?slugs=tcl-55c645").json()[0]
    assert (item["storage"], item["option"], item["group"]) == (None, '55"', None)


def test_best_sellers_show_one_card_per_product(api, phones):
    assert [p["slug"] for p in api.get("/api/products/?best_seller=true").json()] == ["galaxy-s25-ultra-256"]


def test_slugs_keep_the_order_given_and_skip_unknown(api, phones):
    res = api.get("/api/products/?slugs=tcl-55c645,nope,galaxy-s25-ultra-512,tcl-55c645")
    assert [p["slug"] for p in res.json()] == ["tcl-55c645", "galaxy-s25-ultra-512"]
    assert api.get("/api/products/?slugs=").json() == []


def test_out_of_stock(api, phones):
    phones["fold7"].stock = 0
    phones["fold7"].save()
    assert api.get("/api/products/?slugs=galaxy-z-fold7-256").json()[0]["inStock"] is False


@pytest.mark.parametrize("hide", ["status", "listed", "merchant"])
def test_hidden_unlisted_and_paused_store_products_disappear(api, phones, hide):
    v = phones["fold7"]
    if hide == "status":
        v.product.status = Product.Status.HIDDEN
        v.product.save()
    elif hide == "listed":
        v.listed = False
        v.save()
    else:
        merchant = v.product.merchant
        merchant.status = Merchant.Status.PAUSED  # as the /admin pause does
        merchant.save()

    slugs = [p["slug"] for p in api.get("/api/products/?category=smartphones").json()]
    assert "galaxy-z-fold7-256" not in slugs
    assert api.get("/api/products/galaxy-z-fold7-256/").status_code == 404


def test_paused_store_hides_all_its_products(api, phones):
    merchant = phones["s25_256"].product.merchant
    merchant.status = Merchant.Status.PAUSED
    merchant.save()
    assert [p["slug"] for p in api.get("/api/products/").json()] == ["tcl-55c645"]


def test_unknown_product_is_404(api, phones):
    assert api.get("/api/products/nope/").status_code == 404


# ---- Product detail -------------------------------------------------------------------------


def test_detail_storage_options_cheapest_first(api, phones):
    res = api.get("/api/products/galaxy-s25-ultra-512/").json()
    assert res["storageOptions"] == [
        {"label": "256GB", "price": 120000, "compareAtPrice": 130000, "slug": "galaxy-s25-ultra-256", "deal": None},
        {"label": "512GB", "price": 130000, "compareAtPrice": 140000, "slug": "galaxy-s25-ultra-512", "deal": None},
    ]


def test_single_variant_storage_option_says_standard(api, phones):
    assert api.get("/api/products/tcl-55c645/").json()["storageOptions"] == [
        {"label": "Standard", "price": 62700, "compareAtPrice": None, "slug": "tcl-55c645", "deal": None}
    ]


def test_full_specs_get_storage_after_memory_and_end_with_warranty(api, phones):
    product = phones["s25_512"].product
    product.specs = [
        {"label": "Display", "value": '6.9" Dynamic AMOLED 2X, 120Hz'},
        {"label": "Memory", "value": "12GB RAM"},
        {"label": "Battery", "value": "5,000mAh"},
    ]
    product.save()
    assert api.get("/api/products/galaxy-s25-ultra-512/").json()["specs"] == [
        {"label": "Display", "value": '6.9" Dynamic AMOLED 2X, 120Hz'},
        {"label": "Memory", "value": "12GB RAM"},
        {"label": "Storage", "value": "512GB"},
        {"label": "Battery", "value": "5,000mAh"},
        {"label": "Warranty", "value": "1-year manufacturer"},
    ]


def test_specs_from_the_card_line_when_there_are_no_full_specs(api, phones):
    assert api.get("/api/products/galaxy-z-fold7-256/").json()["specs"] == [
        {"label": "Key spec", "value": "256GB"},
        {"label": "Feature", "value": "12GB RAM"},
        {"label": "Storage", "value": "256GB"},
        {"label": "Warranty", "value": "1-year manufacturer"},
    ]


def test_detail_defaults(api, phones):
    res = api.get("/api/products/tcl-55c645/").json()
    assert res["inTheBox"] == ['TCL 55C645 55" 4K QLED', "Manufacturer documentation"]
    assert res["warranty"] == "1-year manufacturer warranty"
    assert res["watermark"] == "TCL"
    assert res["colours"] == []
    assert api.get("/api/products/galaxy-s25-ultra-256/").json()["watermark"] == "ULTRA"


def test_detail_colours_in_order(api, phones):
    product = phones["s25_256"].product
    ColourFactory(product=product, name="Titanium Silverblue", hex="#B7C3D6", sort_order=0)
    ColourFactory(product=product, name="Titanium Black", hex="#2B2D31", sort_order=1)
    assert api.get("/api/products/galaxy-s25-ultra-256/").json()["colours"] == [
        {"name": "Titanium Silverblue", "hex": "#B7C3D6"},
        {"name": "Titanium Black", "hex": "#2B2D31"},
    ]


def test_related_falls_back_to_the_same_category_without_this_product_or_coming_soon(api, phones):
    related = api.get("/api/products/galaxy-s25-ultra-256/").json()["related"]
    assert [r["slug"] for r in related] == ["galaxy-z-fold7-256"]


def test_hand_picked_related_keep_their_order_and_skip_hidden(api, phones):
    product = phones["s25_256"].product
    product.related.add(phones["tv"])
    product.related.add(phones["fold7"])
    assert [r["slug"] for r in api.get("/api/products/galaxy-s25-ultra-256/").json()["related"]] == [
        "tcl-55c645",
        "galaxy-z-fold7-256",
    ]
    phones["tv"].product.status = Product.Status.HIDDEN
    phones["tv"].product.save()
    assert [r["slug"] for r in api.get("/api/products/galaxy-s25-ultra-256/").json()["related"]] == [
        "galaxy-z-fold7-256"
    ]


# ---- Categories ----------------------------------------------------------------------------


def test_category_shape(api, phones):
    res = api.get("/api/categories/smartphones/").json()
    banner = res.pop("banner")
    assert res == {
        "slug": "smartphones",
        "name": "Smartphones",
        "title": "Smartphones & Mobile Phones",
        "description": "Approved brands and models.",
        "heroImages": [],
        "groups": [
            {"id": "all", "label": "All phones"},
            {"id": "new", "label": "New generation"},
            {"id": "fold", "label": "Foldables"},
        ],
        "optionLabel": "Storage",
    }
    assert (banner["width"], banner["height"], banner["alt"]) == (274, 88, "Category: Smartphones")
    assert banner["src"].startswith("http://testserver/media/catalog/banners/")


def test_category_list_and_no_option_label(api, phones):
    CategoryFactory(slug="accessories-gadgets", name="Accessories", option_label="", sort_order=9)
    cats = api.get("/api/categories/").json()
    assert [c["slug"] for c in cats][-1] == "accessories-gadgets"
    assert cats[-1]["optionLabel"] is None
    assert api.get("/api/categories/nope/").status_code == 404


# ---- Cache --------------------------------------------------------------------------------


def test_responses_are_cached_and_cleared_on_save(api, phones, django_assert_num_queries):
    url = "/api/products/galaxy-z-fold7-256/"
    assert api.get(url).json()["price"] == 184000
    with django_assert_num_queries(0):
        assert api.get(url).json()["price"] == 184000  # from the cache

    phones["fold7"].price = 179000
    phones["fold7"].save()
    assert api.get(url).json()["price"] == 179000


def test_cache_cleared_when_related_change(api, phones):
    url = "/api/products/galaxy-s25-ultra-256/"
    api.get(url)
    phones["s25_256"].product.related.add(phones["tv"])
    assert [r["slug"] for r in api.get(url).json()["related"]] == ["tcl-55c645"]


# ---- Model rules --------------------------------------------------------------------------


def test_compare_at_price_must_be_above_price(phones):
    v = phones["fold7"]
    v.compare_at_price = v.price
    with pytest.raises(ValidationError) as exc:
        v.full_clean()
    assert exc.value.message_dict["compare_at_price"] == ["The original price must be more than the price."]
    with pytest.raises(IntegrityError), transaction.atomic():
        v.save()


def test_product_group_must_belong_to_its_category(phones):
    product = phones["fold7"].product
    product.group_key = "tv"
    with pytest.raises(ValidationError) as exc:
        product.full_clean()
    assert exc.value.message_dict == {"group_key": ["Use one of the category's group keys."]}


def test_product_specs_must_be_label_value_rows(phones):
    product = phones["fold7"].product
    product.specs = [{"name": "Display"}]
    with pytest.raises(ValidationError):
        product.full_clean()
