import json

import pytest
from django.core.management import call_command

from apps.catalog.models import Category, Product, ProductVariant
from apps.merchants.models import Merchant

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded(settings):
    settings.MEDIA_ROOT = settings.MEDIA_ROOT  # tmp (root conftest)
    call_command("seed_catalog", verbosity=0)


def test_seed_loads_the_frontend_catalogue(seeded, api):
    assert Merchant.objects.count() == 7
    assert Category.objects.count() == 5
    assert Product.objects.count() == 41
    assert ProductVariant.objects.count() == 44
    assert sorted(ProductVariant.objects.values_list("id", flat=True)) == [*range(1, 45)]  # the frontend's ids
    assert Merchant.objects.get(name="Redmi Official Store").brand == "Xiaomi"


def test_seeded_s25_ultra_matches_the_spec_example(seeded, api):
    item = api.get("/api/products/?slugs=galaxy-s25-ultra-256").json()[0]
    item.pop("image")
    assert item == {
        "id": 1, "slug": "galaxy-s25-ultra-256", "name": "Samsung Galaxy S25 Ultra 256GB", "brand": "Samsung",
        "price": 120000, "compareAtPrice": 130000, "category": "smartphones", "spec": "256GB · 12GB RAM",
        "storage": "256GB", "option": None, "group": "new", "merchant": "Bigstore",
        "comingSoon": False, "inStock": True, "deal": None, "rating": None, "reviewCount": 0,
    }  # fmt: skip
    detail = api.get("/api/products/galaxy-s25-ultra-256/").json()
    assert detail["storageOptions"][1] == {
        "label": "512GB", "price": 130000, "compareAtPrice": 140000, "slug": "galaxy-s25-ultra-512",
        "deal": None,
    }  # fmt: skip
    assert detail["colours"][0] == {"name": "Titanium Silverblue", "hex": "#B7C3D6"}
    assert detail["specs"][0] == {"label": "Display", "value": '6.9" Dynamic AMOLED 2X, 120Hz'}
    assert detail["inTheBox"][:2] == ["Galaxy S25 Ultra", "S Pen (built in)"]
    assert detail["watermark"] == "ULTRA"
    assert [r["slug"] for r in detail["related"]] == [
        "galaxy-z-fold7-256", "iphone-17-pro", "galaxy-s25-fe-256", "tecno-phantom-v-fold-256"
    ]  # fmt: skip
    assert len(api.get("/api/products/?best_seller=true").json()) == 8
    assert api.get("/api/products/galaxy-z-fold8/").json()["price"] == 0


def test_seed_again_keeps_staff_changes_and_new_ids_follow(seeded):
    v = ProductVariant.objects.get(slug="tcl-55c645")
    v.stock = 3
    v.save()
    image = v.image.name

    call_command("seed_catalog", verbosity=0)
    v.refresh_from_db()
    assert v.stock == 3  # stock is never overwritten
    assert v.image.name == image  # images are never replaced
    assert ProductVariant.objects.count() == 44

    extra = ProductVariant.objects.create(
        product=v.product, slug="new-one", sku="NEW-ONE", name="New", spec="x", price=1, image=v.image, image_alt=""
    )
    assert extra.id == 45  # the id counter moved past the frontend's ids


def test_fixture_is_valid_json_with_placeholder_note():
    from apps.catalog.management.commands.seed_catalog import FIXTURES

    data = json.loads((FIXTURES / "catalog.json").read_text())
    assert "placeholders" in data["_note"]
