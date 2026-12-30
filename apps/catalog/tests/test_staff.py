"""/admin catalogue management: brands, categories and products (create, read, update, delete)."""

import pytest
from django.core.files.storage import default_storage

from apps.accounts.tests.conftest import admin_api, sign_in, staff, user  # noqa: F401  (shared fixtures)
from apps.catalog.models import Brand, Category, CategoryGroup, Product, ProductVariant
from apps.catalog.staff import ensure_brand
from apps.core.tests.images import upload
from apps.merchants.models import Merchant
from apps.merchants.tests.factories import MerchantFactory
from apps.orders.models import Order, OrderItem
from apps.orders.tests.conftest import checkout

from .factories import CategoryFactory, GroupFactory, ProductFactory, VariantFactory

pytestmark = pytest.mark.django_db
BRANDS, CATEGORIES, PRODUCTS = "/api/admin/brands/", "/api/admin/categories/", "/api/admin/products/"


@pytest.fixture
def catalogue():
    """Samsung (with a store and a phone in two sizes), Apple with nothing, two categories."""
    phones = CategoryFactory()
    GroupFactory(category=phones, key="fold", label="Foldables")
    CategoryFactory(slug="tablets", name="Tablets")
    store = MerchantFactory(brand="Samsung")
    s25 = ProductFactory(name="Samsung Galaxy S25 Ultra", category=phones, merchant=store)
    VariantFactory(product=s25, slug="galaxy-s25-ultra-256", storage="256GB", price=120000, sort_order=0)
    VariantFactory(product=s25, slug="galaxy-s25-ultra-512", storage="512GB", price=130000, sort_order=1)
    for name in ("Samsung", "Apple"):
        ensure_brand(name)
    return {"phones": phones, "store": store, "s25": s25}


@pytest.mark.parametrize(
    "method,url",
    [("get", BRANDS), ("post", BRANDS), ("patch", f"{BRANDS}samsung/"), ("delete", f"{BRANDS}samsung/"),
     ("get", CATEGORIES), ("post", CATEGORIES), ("patch", f"{CATEGORIES}tablets/"), ("delete", f"{CATEGORIES}x/"),
     ("put", f"{CATEGORIES}order/"), ("post", f"{CATEGORIES}x/hero-images/"), ("post", PRODUCTS),
     ("delete", f"{PRODUCTS}x/"), ("post", f"{PRODUCTS}x/sizes/"), ("post", f"{PRODUCTS}x/duplicate/"),
     ("post", f"{PRODUCTS}bulk-delete/"), ("post", f"{CATEGORIES}bulk-delete/")],
)  # fmt: skip
def test_buyers_and_anonymous_are_refused(api, user, method, url):  # noqa: F811
    assert getattr(api, method)(url, {}, format="json").status_code == 401
    sign_in(api, user.email)
    assert getattr(api, method)(url, {}, format="json").status_code == 401


# ---- Brands ---------------------------------------------------------------------------------------------


def test_brand_list_counts_and_stores(admin_api, catalogue, settings):  # noqa: F811
    assert all(r["merchants"] == [] for r in admin_api.get(BRANDS).json())  # Bigstore is the only seller
    settings.MARKETPLACE = True
    rows = {r["name"]: r for r in admin_api.get(BRANDS).json()}
    assert rows["Samsung"] == {
        "id": "samsung", "name": "Samsung", "logo": None, "products": 2, "live": 2,
        "merchants": ["Samsung Official Store"],
    }  # fmt: skip
    assert (rows["Apple"]["products"], rows["Apple"]["merchants"]) == (0, [])


def test_brand_list_with_products_sold_by_bigstore_and_by_a_store(admin_api, catalogue, settings):  # noqa: F811
    settings.MARKETPLACE = True
    ProductFactory(brand="Samsung", category=catalogue["phones"], merchant=None)
    res = admin_api.get(BRANDS)
    assert res.status_code == 200
    assert {r["name"]: r["merchants"] for r in res.json()}["Samsung"] == ["Bigstore", "Samsung Official Store"]


def test_brand_create_rename_logo_delete(admin_api, catalogue, django_capture_on_commit_callbacks):  # noqa: F811
    res = admin_api.post(BRANDS, {"name": " Sony ", "logo": upload("sony.png", size=(30, 30))}, format="multipart")
    assert res.status_code == 201, res.content
    assert (res.json()["id"], res.json()["name"], res.json()["logo"]["width"]) == ("sony", "Sony", 30)
    assert admin_api.post(BRANDS, {"name": "samsung"}, format="json").json() == {
        "name": ["A brand with this name already exists."]
    }
    assert admin_api.post(BRANDS, {}, format="json").json() == {"name": ["Enter the brand name, like Samsung."]}

    # Renaming renames it on products and stores; the id stays
    res = admin_api.patch(f"{BRANDS}samsung/", {"name": "Samsung Electronics"}, format="json")
    assert (res.json()["id"], res.json()["products"]) == ("samsung", 2)
    assert Product.objects.get().brand == "Samsung Electronics"
    assert Merchant.objects.get().brand == "Samsung Electronics"

    logo = Brand.objects.get(slug="sony").logo.name
    with django_capture_on_commit_callbacks(execute=True):
        assert admin_api.patch(f"{BRANDS}sony/", {"removeLogo": True}, format="json").json()["logo"] is None
    assert not default_storage.exists(logo)

    assert admin_api.delete(f"{BRANDS}sony/").status_code == 204
    res = admin_api.delete(f"{BRANDS}samsung/")
    assert res.status_code == 400
    assert res.json() == {
        "detail": ["2 products use Samsung Electronics. Move them to another brand or delete them first."]
    }


def test_brand_used_only_by_a_store_cant_be_deleted_in_a_marketplace(admin_api, settings):  # noqa: F811
    settings.MARKETPLACE = True
    MerchantFactory(brand="Tecno")  # saving a store through services adds its brand; a factory doesn't
    ensure_brand("Tecno")
    assert admin_api.delete(f"{BRANDS}tecno/").json() == {
        "detail": ["Tecno Official Store sells Tecno. Change the store's brand first."]
    }
    settings.MARKETPLACE = False  # the store isn't shown anywhere, so it mustn't be in the way
    assert admin_api.delete(f"{BRANDS}tecno/").status_code == 204


def test_new_store_adds_its_brand(admin_api):  # noqa: F811
    admin_api.post("/api/admin/merchants/", {"name": "Oppo Official Store", "brand": "Oppo"}, format="json")
    assert Brand.objects.filter(name="Oppo").exists()


# ---- Categories -----------------------------------------------------------------------------------------


def category_form(**overrides):
    form = {
        "name": "Smart Watches", "title": "Smart Watches & Fitness Bands", "description": "Track every move.",
        "banner": upload("watches.png", size=(274, 88)), "bannerAlt": "Category: Smart Watches", "allLabel": "All watches",
        "optionLabel": "Size", "groups": '[{"label": "Galaxy Watch"}, {"key": "apple", "label": "Apple Watch"}]',
    }  # fmt: skip
    form.update(overrides)
    return {k: v for k, v in form.items() if v is not None}


def test_create_category_with_groups_and_list(admin_api, api, catalogue):  # noqa: F811
    res = admin_api.post(CATEGORIES, category_form(), format="multipart")
    assert res.status_code == 201, res.content
    body = res.json()
    assert (body["id"], body["sortOrder"], body["products"]) == ("smart-watches", 1, 0)  # after the last
    assert body["groups"] == [
        {"key": "galaxy-watch", "label": "Galaxy Watch"},
        {"key": "apple", "label": "Apple Watch"},
    ]
    public = api.get("/api/categories/smart-watches/").json()
    assert public["groups"] == [
        {"id": "all", "label": "All watches"}, {"id": "galaxy-watch", "label": "Galaxy Watch"},
        {"id": "apple", "label": "Apple Watch"},
    ]  # fmt: skip
    listed = admin_api.get(CATEGORIES).json()
    assert [(c["id"], c["products"], c["live"]) for c in listed] == [
        ("smartphones", 2, 2), ("tablets", 0, 0), ("smart-watches", 0, 0)
    ]  # fmt: skip


def test_category_messages(admin_api, catalogue):  # noqa: F811
    res = admin_api.post(CATEGORIES, {"groups": '[{"label": ""}]'}, format="multipart")
    errors = res.json()
    assert errors["name"] == ["Enter the category name, like Smartphones."]
    assert errors["banner"] == ["Upload the category banner."]
    assert errors["allLabel"] == ['Enter the first quick filter, like "All phones".']
    taken = admin_api.post(CATEGORIES, category_form(slug="tablets"), format="multipart")
    assert taken.json() == {"slug": ["A category with this web address already exists."]}
    reserved = admin_api.post(CATEGORIES, category_form(slug="order"), format="multipart")
    assert reserved.json() == {"slug": ["A category with this web address already exists."]}
    dupes = admin_api.post(CATEGORIES, category_form(groups='[{"label": "A"}, {"label": "a"}]'), format="multipart")
    assert dupes.json() == {"groups": ['Two quick filters are called "a". Give each its own name.']}


def test_edit_category_groups_banner_keeps_slug(admin_api, catalogue, django_capture_on_commit_callbacks):  # noqa: F811
    old_banner = catalogue["phones"].banner.name
    with django_capture_on_commit_callbacks(execute=True):
        res = admin_api.patch(
            f"{CATEGORIES}smartphones/",
            {"name": "Phones", "slug": "phones", "banner": upload("new.png", size=(100, 32)),
             "groups": '[{"key": "fold", "label": "Fold phones"}, {"label": "Budget"}]'},
            format="multipart",
        )  # fmt: skip
    assert res.status_code == 200, res.content
    body = res.json()
    assert (body["id"], body["name"], body["banner"]["width"]) == ("smartphones", "Phones", 100)
    assert [g["label"] for g in body["groups"]] == ["Fold phones", "Budget"]
    assert not default_storage.exists(old_banner)


def test_removing_a_group_in_use_is_refused(admin_api, catalogue):  # noqa: F811
    catalogue["s25"].group_key = "fold"
    catalogue["s25"].save()
    res = admin_api.patch(f"{CATEGORIES}smartphones/", {"groups": []}, format="json")
    assert res.json() == {
        "groups": ['2 products are in "Foldables". Move them to another quick filter before removing it.']
    }
    assert CategoryGroup.objects.filter(key="fold").exists()


def test_delete_reorder_and_hero_images(admin_api, catalogue):  # noqa: F811
    res = admin_api.delete(f"{CATEGORIES}smartphones/")
    assert res.json() == {"detail": ["Smartphones has 2 products. Move them to another category or delete them first."]}

    res = admin_api.put(f"{CATEGORIES}order/", {"ids": ["tablets", "smartphones"]}, format="json")
    assert [c["id"] for c in res.json()] == ["tablets", "smartphones"]
    assert admin_api.put(f"{CATEGORIES}order/", {"ids": ["tablets"]}, format="json").status_code == 400

    res = admin_api.post(f"{CATEGORIES}tablets/hero-images/", {"image": upload("ipad.png")}, format="multipart")
    hero = res.json()["heroImages"][0]
    res = admin_api.delete(f"{CATEGORIES}tablets/hero-images/{hero['id']}/")
    assert res.json()["heroImages"] == []

    assert admin_api.delete(f"{CATEGORIES}tablets/").status_code == 204
    assert not Category.objects.filter(slug="tablets").exists()


# ---- Products -------------------------------------------------------------------------------------------


def product_form(**overrides):
    form = {
        "productName": "Samsung Galaxy Z Flip7", "brand": "samsung", "category": "smartphones",
        "merchant": "samsung-official-store", "group": "fold", "storage": "256GB", "spec": "256GB · 12GB RAM",
        "price": "130000", "compareAtPrice": "", "stock": "5", "image": upload("flip.png", size=(40, 40)),
        "imageAlt": "Galaxy Z Flip7", "specs": '[{"label": "Display", "value": "6.9 inch"}]',
        "inTheBox": '["Phone", "USB-C cable"]', "colours": '[{"name": "Blue Shadow", "hex": "#2b3a55"}]',
    }  # fmt: skip
    form.update(overrides)
    return {k: v for k, v in form.items() if v is not None}


def test_create_product_shows_in_store(admin_api, api, catalogue):  # noqa: F811
    res = admin_api.post(PRODUCTS, product_form(), format="multipart")
    assert res.status_code == 201, res.content
    p = res.json()
    assert {k: p[k] for k in ("slug", "name", "productName", "brand", "brandId", "merchantId", "group", "price",
                              "compareAtPrice", "stock", "status", "sku", "storage")} == {
        "slug": "samsung-galaxy-z-flip7-256gb", "name": "Samsung Galaxy Z Flip7 256GB",
        "productName": "Samsung Galaxy Z Flip7", "brand": "Samsung", "brandId": "samsung",
        "merchantId": "samsung-official-store", "group": "fold", "price": 130000, "compareAtPrice": None, "stock": 5,
        "status": "active", "sku": "SAMSUNG-GALAXY-Z-FLIP7-256GB", "storage": "256GB",
    }  # fmt: skip
    assert p["colours"] == [{"name": "Blue Shadow", "hex": "#2B3A55"}]
    assert p["sizes"] == [{"slug": p["slug"], "label": "256GB", "price": 130000, "stock": 5, "listed": True}]
    detail = api.get(f"/api/products/{p['slug']}/").json()
    assert (detail["inTheBox"], detail["specs"][0]) == (
        ["Phone", "USB-C cable"],
        {"label": "Display", "value": "6.9 inch"},
    )


def test_create_product_messages(admin_api, catalogue):  # noqa: F811
    res = admin_api.post(PRODUCTS, {"brand": "nope", "price": "-1"}, format="multipart")
    errors = res.json()
    assert errors["productName"] == ['Enter the product name without the size, like "Samsung Galaxy S25 Ultra".']
    assert errors["brand"] == ["Choose a brand, or leave it empty."]
    assert errors["category"] == ["Choose a category."]
    assert "merchant" not in errors  # optional: Bigstore sells it
    assert errors["price"] == ["Enter a price in Ksh."]
    assert errors["image"] == ["Upload a product photo."]
    bad = admin_api.post(PRODUCTS, product_form(group="budget", compareAtPrice="100"), format="multipart").json()
    assert bad == {"group": ["Choose one of Smartphones's quick filters, or none."]}
    bad = admin_api.post(PRODUCTS, product_form(compareAtPrice="100", group=""), format="multipart").json()
    assert bad == {"compareAtPrice": ["The original price must be higher than the price, or leave it empty."]}
    taken = admin_api.post(PRODUCTS, product_form(slug="galaxy-s25-ultra-256", group=""), format="multipart").json()
    assert taken == {"slug": ["Another product already uses this web address."]}


def test_product_without_brand_or_store_is_sold_by_bigstore(admin_api, api, catalogue):  # noqa: F811
    res = admin_api.post(PRODUCTS, product_form(brand="", merchant="", group=""), format="multipart")
    assert res.status_code == 201, res.json()
    p = res.json()
    assert (p["brand"], p["merchant"], p["merchantId"], p["brandId"]) == ("", "Bigstore", None, None)
    card = api.get(f"/api/products/{p['slug']}/").json()
    assert card["merchant"] == "Bigstore"
    # And it can be bought: the order item has no store and no commission
    variant = ProductVariant.objects.get(slug=p["slug"])
    order = api.post("/api/orders/", checkout((variant, 1, "256GB")), format="json")
    assert order.status_code == 201, order.json()
    item = OrderItem.objects.get(order__number=order.json()["number"])
    assert (item.merchant_id, item.commission_rate, item.seller) == (None, 0, "Bigstore")


def test_gallery_add_reorder_and_remove(admin_api, api, catalogue, django_capture_on_commit_callbacks):  # noqa: F811
    form = product_form(gallery='[{"alt": "Back"}, {"alt": "Side"}]')
    form["galleryFiles"] = [upload("back.png", size=(30, 30)), upload("side.png", size=(30, 30))]
    p = admin_api.post(PRODUCTS, form, format="multipart").json()
    assert [g["alt"] for g in p["gallery"]] == ["Back", "Side"]
    back, side = p["gallery"]
    shown = api.get(f"/api/products/{p['slug']}/").json()["gallery"]
    assert [g["alt"] for g in shown] == ["Back", "Side"]

    # Swap them, drop Back, add one: Back's file goes once the save commits
    rows = f'[{{"id": {side["id"]}, "alt": "Left side"}}, {{"alt": "Box"}}]'
    with django_capture_on_commit_callbacks(execute=True):
        res = admin_api.patch(
            f"{PRODUCTS}{p['slug']}/", {"gallery": rows, "galleryFiles": [upload("box.png", size=(30, 30))]},
            format="multipart",
        )  # fmt: skip
    assert res.status_code == 200, res.json()
    assert [g["alt"] for g in res.json()["gallery"]] == ["Left side", "Box"]
    gone = back["image"]["src"].split("/media/", 1)[-1]
    assert not default_storage.exists(gone)

    bad = admin_api.patch(f"{PRODUCTS}{p['slug']}/", {"gallery": '[{"alt": "x"}]'}, format="multipart")
    assert bad.json() == {"gallery": ["A new gallery photo didn't arrive. Add it again."]}


def test_full_edit_moves_family_fields_for_every_size(admin_api, catalogue, django_capture_on_commit_callbacks):  # noqa: F811
    v = ProductVariant.objects.get(slug="galaxy-s25-ultra-256")
    old_image = v.image.name
    with django_capture_on_commit_callbacks(execute=True):
        res = admin_api.patch(
            f"{PRODUCTS}galaxy-s25-ultra-256/",
            {"price": "119000", "category": "tablets", "brand": "apple", "sku": "S25U-256", "warranty": "2 years",
             "image": upload("new.png", size=(60, 60)), "compareAtPrice": ""},
            format="multipart",
        )  # fmt: skip
    assert res.status_code == 200, res.content
    p = res.json()
    assert (p["price"], p["category"], p["brand"], p["sku"], p["warranty"], p["group"]) == (
        119000, "tablets", "Apple", "S25U-256", "2 years", ""
    )  # fmt: skip
    assert ProductVariant.objects.get(slug="galaxy-s25-ultra-512").product.category.slug == "tablets"
    assert not default_storage.exists(old_image)
    # basic and full-form errors come back together
    res = admin_api.patch(f"{PRODUCTS}galaxy-s25-ultra-256/", {"price": "x", "brand": "nope"}, format="json")
    assert res.json() == {"brand": ["Choose a brand, or leave it empty."], "price": ["Enter a price in Ksh."]}


def test_add_size_copies_the_photo(admin_api, catalogue):  # noqa: F811
    res = admin_api.post(
        f"{PRODUCTS}galaxy-s25-ultra-256/sizes/",
        {"storage": "1TB", "spec": "1TB · 12GB RAM", "price": 150000, "stock": 2},
        format="json",
    )
    assert res.status_code == 201, res.content
    p = res.json()
    source = ProductVariant.objects.get(slug="galaxy-s25-ultra-256")
    assert (p["slug"], p["name"]) == ("samsung-galaxy-s25-ultra-1tb", "Samsung Galaxy S25 Ultra 1TB")
    assert p["image"]["width"] == source.image_width and p["image"]["src"] != source.image.url
    assert [s["label"] for s in p["sizes"]] == ["256GB", "512GB", "1TB"]
    assert admin_api.post(
        f"{PRODUCTS}galaxy-s25-ultra-256/sizes/", {"spec": "x", "price": 1, "stock": 1}, "json"
    ).json() == {"storage": ["Enter the size that makes it different, like 512GB."]}


def test_duplicate_is_a_hidden_product_of_its_own(admin_api, catalogue):  # noqa: F811
    source = ProductVariant.objects.get(slug="galaxy-s25-ultra-256")
    s25 = catalogue["s25"]
    Product.objects.filter(pk=s25.pk).update(best_seller=True, specs=[{"label": "Display", "value": "6.9"}])
    s25.colours.create(name="Black", hex="#000000")
    s25.gallery.create(image=upload(), alt="Back")
    s25.related.add(ProductVariant.objects.get(slug="galaxy-s25-ultra-512"))

    res = admin_api.post(f"{PRODUCTS}galaxy-s25-ultra-256/duplicate/")
    assert res.status_code == 201, res.content
    p = res.json()
    assert (p["productName"], p["slug"]) == (f"{s25.name} (copy)", "samsung-galaxy-s25-ultra-copy-256gb")
    assert p["name"] == "Samsung Galaxy S25 Ultra (copy) 256GB"
    assert (p["status"], p["stock"], p["bestSeller"], p["price"]) == ("hidden", 0, False, 120000)
    assert len(p["sizes"]) == 1  # only the size that was copied

    new = ProductVariant.objects.select_related("product").get(slug=p["slug"])
    assert new.product_id != s25.pk and new.sku != source.sku
    assert (new.product.category_id, new.product.merchant_id) == (s25.category_id, s25.merchant_id)
    assert new.product.specs == [{"label": "Display", "value": "6.9"}]
    assert [c.name for c in new.product.colours.all()] == ["Black"]
    assert new.product.related.count() == 1
    source.refresh_from_db()
    assert (source.stock, source.product.status, source.product.best_seller) == (source.stock, "active", True)

    # The photos are its own: deleting the copy leaves the original's in place
    photo, theirs = new.product.gallery.get().image.name, s25.gallery.get().image.name
    assert new.image.name != source.image.name and photo != theirs
    again = admin_api.post(f"{PRODUCTS}galaxy-s25-ultra-256/duplicate/").json()
    assert again["slug"] not in (new.slug, source.slug)
    assert admin_api.delete(f"{PRODUCTS}{new.slug}/").status_code == 204
    assert default_storage.exists(source.image.name) and default_storage.exists(theirs)
    assert admin_api.post(f"{PRODUCTS}nope/duplicate/").status_code == 404


def test_duplicate_of_a_long_name_fits(admin_api, catalogue):  # noqa: F811
    ProductVariant.objects.filter(slug="galaxy-s25-ultra-256").update(name="Long " * 32)
    slugs = {admin_api.post(f"{PRODUCTS}galaxy-s25-ultra-256/duplicate/").json()["slug"] for _ in range(3)}
    assert len(slugs) == 3


def test_delete_size_then_product_but_not_once_ordered(admin_api, catalogue):  # noqa: F811
    v512 = ProductVariant.objects.get(slug="galaxy-s25-ultra-512")
    order = Order.objects.create(
        number="BS-261201-0001", name="Jane", email="j@example.com", phone="254712345678", delivery_method="pickup",
        subtotal=1, savings=0, delivery_fee=0, total=1, payment_method="mpesa",
    )  # fmt: skip
    OrderItem.objects.create(order=order, variant=v512, merchant=catalogue["store"], name="x", price=1, qty=1)
    res = admin_api.delete(f"{PRODUCTS}galaxy-s25-ultra-512/")
    assert res.status_code == 400
    assert res.json() == {
        "detail": ["This product has been ordered, so it can't be deleted (orders keep a link to it). Hide it instead."]
    }

    assert admin_api.delete(f"{PRODUCTS}galaxy-s25-ultra-256/").status_code == 204
    assert Product.objects.filter(pk=catalogue["s25"].pk).exists()  # the 512GB size is still there
    OrderItem.objects.all().delete()
    assert admin_api.delete(f"{PRODUCTS}galaxy-s25-ultra-512/").status_code == 204
    assert not Product.objects.filter(pk=catalogue["s25"].pk).exists()  # last size gone: product gone
    assert admin_api.get(f"{PRODUCTS}galaxy-s25-ultra-512/").status_code == 404


def test_bulk_delete_products_keeps_ordered_ones(admin_api, catalogue, django_capture_on_commit_callbacks):  # noqa: F811
    other = VariantFactory(product=ProductFactory(category=catalogue["phones"]), slug="pixel", name="Pixel")
    order = Order.objects.create(
        number="BS-261201-0001", name="Jane", email="j@example.com", phone="254712345678", delivery_method="pickup",
        subtotal=1, savings=0, delivery_fee=0, total=1, payment_method="mpesa",
    )  # fmt: skip
    OrderItem.objects.create(order=order, variant=other, merchant=catalogue["store"], name="x", price=1, qty=1)
    photos = list(ProductVariant.objects.filter(product=catalogue["s25"]).values_list("image", flat=True))
    ids = ["galaxy-s25-ultra-256", "pixel", "galaxy-s25-ultra-512", "gone", "galaxy-s25-ultra-256"]
    with django_capture_on_commit_callbacks(execute=True):
        res = admin_api.post(f"{PRODUCTS}bulk-delete/", {"ids": ids}, format="json")
    assert res.status_code == 200, res.content
    assert res.json() == {
        "deleted": ["galaxy-s25-ultra-256", "galaxy-s25-ultra-512"],
        "failed": [
            {"id": "pixel", "name": "Pixel", "error": "This product has been ordered, so it can't be deleted "
             "(orders keep a link to it). Hide it instead."},
            {"id": "gone", "name": "gone", "error": "It was already deleted."},
        ],
    }  # fmt: skip
    assert list(ProductVariant.objects.values_list("slug", flat=True)) == ["pixel"]
    assert not Product.objects.filter(pk=catalogue["s25"].pk).exists()  # both sizes gone: product gone
    assert not any(default_storage.exists(p) for p in photos if p)


def test_bulk_delete_categories_keeps_ones_with_products(admin_api, catalogue):  # noqa: F811
    CategoryFactory(slug="audio", name="Audio")
    res = admin_api.post(f"{CATEGORIES}bulk-delete/", {"ids": ["tablets", "smartphones", "audio"]}, format="json")
    assert res.status_code == 200, res.content
    assert res.json() == {
        "deleted": ["tablets", "audio"],
        "failed": [{"id": "smartphones", "name": "Smartphones", "error": "Smartphones has 2 products. "
                    "Move them to another category or delete them first."}],
    }  # fmt: skip
    assert list(Category.objects.values_list("slug", flat=True)) == ["smartphones"]


@pytest.mark.parametrize("url", [PRODUCTS, CATEGORIES])
def test_bulk_delete_needs_1_to_100_ids(admin_api, catalogue, url):  # noqa: F811
    for ids in ([], ["x"] * 101):
        assert admin_api.post(f"{url}bulk-delete/", {"ids": ids}, format="json").status_code == 400


def test_edit_form_round_trip_as_the_browser_sends_it(admin_api, catalogue):  # noqa: F811
    """The edit page sends every field back: booleans as text, lists as JSON text, an empty original price."""
    import json

    p = admin_api.get(f"{PRODUCTS}galaxy-s25-ultra-256/").json()
    form = {
        "productName": p["productName"], "name": p["name"], "brand": p["brandId"], "category": p["category"],
        "merchant": p["merchantId"], "group": p["group"], "status": p["status"], "bestSeller": str(p["bestSeller"]).lower(),
        "warranty": p["warranty"], "watermark": p["watermark"], "specs": json.dumps(p["specs"]),
        "inTheBox": json.dumps(p["inTheBox"]), "colours": json.dumps(p["colours"]), "slug": p["slug"], "sku": p["sku"],
        "storage": p["storage"], "option": p["option"], "spec": p["spec"], "price": str(p["price"]),
        "compareAtPrice": "", "stock": str(p["stock"]), "imageAlt": p["image"]["alt"], "listed": "false",
    }  # fmt: skip
    res = admin_api.patch(f"{PRODUCTS}galaxy-s25-ultra-256/", form, format="multipart")
    assert res.status_code == 200, res.content
    after = res.json()
    assert after["listed"] is False
    assert {k: after[k] for k in ("name", "price", "stock", "brandId", "category", "sku")} == {
        k: p[k] for k in ("name", "price", "stock", "brandId", "category", "sku")
    }
