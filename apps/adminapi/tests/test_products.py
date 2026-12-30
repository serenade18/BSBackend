import csv
import io

import pytest

from apps.catalog.models import Product, ProductVariant

pytestmark = pytest.mark.django_db
LIST = "/api/admin/products/"


def test_list_shape_and_filters(admin_api, shop):
    shop["tv"].stock = 3
    shop["tv"].save()
    shop["tab"].stock = 0
    shop["tab"].save()
    res = admin_api.get(LIST).json()
    assert res["count"] == 4
    row = next(r for r in res["results"] if r["slug"] == "galaxy-s25-ultra-256")
    assert set(row) == {"id", "slug", "name", "brand", "category", "categoryName", "merchant", "spec", "price",
                        "compareAtPrice", "stock", "status", "productId", "bestSeller", "unitsSold", "image"}  # fmt: skip
    assert (row["price"], row["compareAtPrice"], row["stock"], row["status"], row["merchant"]) == (
        120000, 130000, 10, "active", "Bigstore"
    )  # fmt: skip

    slugs = lambda **params: {r["slug"] for r in admin_api.get(LIST, params).json()["results"]}  # noqa: E731
    assert slugs(stock="low") == {"tcl-75c645"}
    assert slugs(stock="out") == {"galaxy-tab-s10-ultra"}  # coming-soon Fold8 (stock 0) isn't "out of stock"
    assert slugs(status="coming_soon") == {"galaxy-z-fold8"}
    assert slugs(q="tcl") == {"tcl-75c645"}
    assert slugs(q="samsung") == {"galaxy-s25-ultra-256", "galaxy-tab-s10-ultra", "galaxy-z-fold8"}
    category = shop["tv"].product.category.slug
    assert "tcl-75c645" in slugs(category=category)


def test_units_sold_count_paid_orders_that_were_not_cancelled(admin_api, shop, book):
    rows = {r["slug"]: r["unitsSold"] for r in admin_api.get(LIST).json()["results"]}
    assert rows["galaxy-s25-ultra-256"] == 2  # B (x2, delivered); C was cancelled
    assert rows["tcl-75c645"] == 2  # A and E
    assert rows["galaxy-tab-s10-ultra"] == 0  # D was never paid


def test_best_seller_switch_reaches_the_home_page(admin_api, shop, api):
    Product.objects.update(best_seller=False)
    assert api.get("/api/home/").json()["bestSellers"] == []
    res = admin_api.patch(f"{LIST}tcl-75c645/", {"bestSeller": True}, format="json")
    assert res.status_code == 200, res.json()
    row = next(r for r in admin_api.get(LIST).json()["results"] if r["slug"] == "tcl-75c645")
    assert row["bestSeller"] is True
    assert {r["slug"] for r in admin_api.get(LIST, {"best_seller": "true"}).json()["results"]} == {"tcl-75c645"}
    assert [p["slug"] for p in api.get("/api/home/").json()["bestSellers"]] == ["tcl-75c645"]

    admin_api.patch(f"{LIST}tcl-75c645/", {"bestSeller": False}, format="json")
    assert api.get("/api/home/").json()["bestSellers"] == []


def test_detail_and_404(admin_api, shop):
    assert admin_api.get(f"{LIST}tcl-75c645/").json()["name"] == 'TCL 75C645 75" 4K QLED'
    assert admin_api.get(f"{LIST}nope/").status_code == 404


def test_edit_saves_and_the_store_sees_it(admin_api, shop, api):
    before = api.get("/api/products/tcl-75c645/").json()  # cached by the catalogue
    res = admin_api.patch(f"{LIST}tcl-75c645/", {"name": "TCL 75C645 QLED", "price": 189000, "compareAtPrice": 196800,
                                                 "stock": 12, "spec": "75\" · 4K QLED"}, format="json")  # fmt: skip
    assert res.status_code == 200, res.json()
    assert (res.json()["price"], res.json()["compareAtPrice"], res.json()["stock"]) == (189000, 196800, 12)
    after = api.get("/api/products/tcl-75c645/").json()
    assert before["price"] == 196800 and after["price"] == 189000 and after["compareAtPrice"] == 196800

    cleared = admin_api.patch(f"{LIST}tcl-75c645/", {"compareAtPrice": None}, format="json").json()
    assert cleared["compareAtPrice"] is None and cleared["price"] == 189000


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({"name": "TV"}, {"name": ["Enter the product name."]}),
        ({"name": ""}, {"name": ["Enter the product name."]}),
        ({"spec": "  "}, {"spec": ["Enter a short spec line, like 256GB · 12GB RAM."]}),
        ({"price": 0}, {"price": ["Enter a price in Ksh."]}),
        ({"price": "abc"}, {"price": ["Enter a price in Ksh."]}),
        ({"compareAtPrice": 100}, {"compareAtPrice": ["The original price must be higher than the price, or leave it empty."]}),
        ({"price": 200000, "compareAtPrice": 200000},
         {"compareAtPrice": ["The original price must be higher than the price, or leave it empty."]}),
        ({"stock": -1}, {"stock": ["Enter a whole number, 0 or more."]}),
        ({"stock": 2.5}, {"stock": ["Enter a whole number, 0 or more."]}),
        ({"status": "deleted"}, {"status": ["Choose active, hidden or coming soon."]}),
    ],
)  # fmt: skip
def test_edit_rules(admin_api, shop, body, errors):
    res = admin_api.patch(f"{LIST}tcl-75c645/", body, format="json")
    assert res.status_code == 400
    assert res.json() == errors
    assert ProductVariant.objects.get(slug="tcl-75c645").price == 196800


def test_status_applies_to_the_whole_product(admin_api, shop, api):
    sibling = ProductVariant.objects.create(
        product=shop["s25"].product, slug="galaxy-s25-ultra-512", sku="S25U-512", name="Samsung Galaxy S25 Ultra 512GB",
        storage="512GB", spec="512GB", price=140000, stock=3, image=shop["s25"].image, image_alt="S25",
    )  # fmt: skip
    res = admin_api.patch(f"{LIST}galaxy-s25-ultra-256/", {"status": "hidden"}, format="json")
    assert res.json()["status"] == "hidden"
    assert admin_api.get(f"{LIST}{sibling.slug}/").json()["status"] == "hidden"
    assert api.get("/api/products/galaxy-s25-ultra-256/").status_code == 404


def test_coming_soon_may_have_no_price_but_going_live_needs_one(admin_api, shop):
    assert admin_api.patch(f"{LIST}galaxy-z-fold8/", {"stock": 4}, format="json").status_code == 200
    res = admin_api.patch(f"{LIST}galaxy-z-fold8/", {"status": "active"}, format="json")
    assert res.json() == {"price": ["Enter a price in Ksh."]}
    res = admin_api.patch(f"{LIST}galaxy-z-fold8/", {"status": "active", "price": 250000}, format="json")
    assert res.status_code == 200 and Product.objects.get(pk=shop["fold8"].product_id).status == "active"


def test_sorting(admin_api, shop, book):
    ProductVariant.objects.filter(slug="tcl-75c645").update(stock=3)
    ProductVariant.objects.filter(slug="galaxy-tab-s10-ultra").update(stock=50, name="a tab in lower case")
    rows = lambda sort: admin_api.get(LIST, {"sort": sort}).json()["results"]  # noqa: E731
    column = lambda sort, key: [r[key] for r in rows(sort)]  # noqa: E731
    assert column("price", "price") == sorted(column("", "price"))
    assert column("-price", "price") == sorted(column("", "price"), reverse=True)
    assert column("stock", "stock") == sorted(column("", "stock"))
    assert column("-stock", "stock")[0] == 50
    assert column("-sold", "unitsSold") == [2, 2, 0, 0]
    assert column("newest", "id") == sorted(column("", "id"), reverse=True)
    assert column("name", "name") == sorted(column("", "name"), key=str.lower)  # case doesn't matter
    assert column("nonsense", "slug") == column("", "slug")  # the store's order


def test_export_follows_the_filters_and_order(admin_api, shop, book):
    def export(**params):
        res = admin_api.get(f"{LIST}export/", params)
        assert res.status_code == 200 and res["Content-Type"].startswith("text/csv")
        return list(csv.DictReader(io.StringIO(res.content.decode("utf-8-sig"))))

    Product.objects.filter(variants__slug="tcl-75c645").update(best_seller=True, brand="=1+1")
    rows = export(sort="-price")
    prices = [int(r["Price (Ksh)"]) for r in rows]
    assert len(rows) == 4 and prices == sorted(prices, reverse=True)
    phone = next(r for r in rows if r["Web address"] == "galaxy-s25-ultra-256")
    assert (phone["Price (Ksh)"], phone["Original price (Ksh)"], phone["Units sold"], phone["Status"]) == (
        "120000", "130000", "2", "Active"
    )  # fmt: skip
    tv = export(best_seller="true", q="tcl")
    assert [(r["Web address"], r["Best seller"], r["Brand"]) for r in tv] == [("tcl-75c645", "Yes", "'=1+1")]
    assert [r["Status"] for r in export(status="coming_soon")] == ["Coming soon"]


def test_export_has_every_page(admin_api, shop):
    product = shop["tv"].product
    for i in range(20):
        ProductVariant.objects.create(product=product, slug=f"x-{i}", sku=f"X-{i}", name=f"X {i}", spec="x", price=1)
    assert admin_api.get(f"{LIST}export/").content.decode().strip().count("\n") == 24


def test_stores_are_hidden_unless_it_is_a_marketplace(admin_api, shop, settings):
    def header():
        return admin_api.get(f"{LIST}export/").content.decode("utf-8-sig").splitlines()[0].split(",")

    find = lambda q: admin_api.get(LIST, {"q": q}).json()["count"]  # noqa: E731
    assert "Store" not in header() and find("official store") == 0
    settings.MARKETPLACE = True
    assert "Store" in header() and find("official store") == 4
    row = admin_api.get(LIST, {"q": "tcl"}).json()["results"][0]
    assert row["merchant"] == "TCL Official Store"
