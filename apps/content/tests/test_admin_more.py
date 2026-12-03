"""/admin editing of category tiles, the brand strip and news posts."""

import datetime

import pytest
from django.core.files.storage import default_storage

from apps.accounts.tests.conftest import admin_api, sign_in, staff, user  # noqa: F401  (shared fixtures)
from apps.catalog.tests.factories import CategoryFactory
from apps.content.models import Brand, CategoryTile, CategoryTileImage, NewsPost
from apps.core.tests.images import upload

pytestmark = pytest.mark.django_db
TILES = "/api/admin/category-tiles/"
BRANDS = "/api/admin/brand-strip/"
NEWS = "/api/admin/news-posts/"


def tile(slug="smartphones", sort_order=0, **kwargs):
    cat = CategoryFactory(slug=slug, name=slug.title())
    defaults = {"tagline": "All brands", "watermark": "PHONES", "variant": "navy", "size": "sm"}
    return CategoryTile.objects.create(category=cat, sort_order=sort_order, **{**defaults, **kwargs})


@pytest.mark.parametrize("base", [TILES, BRANDS, NEWS])
def test_signed_out_and_buyers_are_refused(api, user, base):  # noqa: F811
    for state in ("anonymous", "buyer"):
        if state == "buyer":
            sign_in(api, user.email)
        assert api.get(base).status_code == 401
        assert api.post(base, {}, format="multipart").status_code == 401
        assert api.patch(f"{base}1/", {}, format="json").status_code == 401
        assert api.delete(f"{base}1/").status_code == 401
    assert api.post(f"{TILES}1/images/", {}, format="multipart").status_code == 401
    assert api.delete(f"{TILES}1/images/1/").status_code == 401


# ---- Category tiles ---------------------------------------------------------------------------------------


def test_create_tile_for_a_category_then_add_cutouts(admin_api, api):  # noqa: F811
    tile("smartphones")
    CategoryFactory(slug="tablets", name="Tablets")
    res = admin_api.post(
        TILES,
        {"category": "tablets", "tagline": " iPad & Android ", "watermark": "TABLETS", "variant": "gold", "size": "md"},
        format="json",
    )
    assert res.status_code == 201, res.content
    body = res.json()
    assert {k: body[k] for k in ("slug", "name", "tagline", "variant", "size", "sortOrder", "images")} == {
        "slug": "tablets", "name": "Tablets", "tagline": "iPad & Android", "variant": "gold", "size": "md",
        "sortOrder": 1, "images": [],
    }  # fmt: skip

    res = admin_api.post(
        f"{TILES}{body['id']}/images/", {"image": upload("ipad.png", size=(37, 42)), "layout": "tablet"}, "multipart"
    )
    assert res.status_code == 201, res.content
    assert (res.json()["layout"], res.json()["image"]["width"]) == ("tablet", 37)
    home_tiles = api.get("/api/home/").json()["categoryTiles"]
    assert [t["slug"] for t in home_tiles] == ["smartphones", "tablets"]
    assert home_tiles[1]["images"][0]["layout"] == "tablet"
    assert "id" not in home_tiles[1]["images"][0]  # the public shape is unchanged


def test_tile_messages(admin_api):  # noqa: F811
    tile("smartphones")
    res = admin_api.post(TILES, {"category": "nope", "variant": "pink", "size": "xl"}, format="json")
    assert res.status_code == 400
    assert res.json() == {
        "category": ["Choose a category."],
        "tagline": ["Enter a short line above the name, like iPad & Android."],
        "watermark": ["Enter the big faded word, like TABLETS."],
        "variant": ["Choose navy, gold, orange, mist or green."],
        "size": ["Choose small, medium or large."],
    }
    res = admin_api.post(
        TILES,
        {"category": "smartphones", "tagline": "x", "watermark": "x", "variant": "navy", "size": "sm"},
        format="json",
    )
    assert res.json() == {"category": ["This category already has a tile. Edit that one instead."]}


def test_edit_tile_keeps_its_category(admin_api):  # noqa: F811
    t = tile("smartphones")
    CategoryFactory(slug="tablets", name="Tablets")
    res = admin_api.patch(f"{TILES}{t.id}/", {"watermark": "MOBILE", "category": "tablets"}, format="json")
    assert (res.json()["watermark"], res.json()["slug"]) == ("MOBILE", "smartphones")


def test_cutouts_replace_move_and_delete(admin_api, django_capture_on_commit_callbacks):  # noqa: F811
    t = tile()
    img = CategoryTileImage.objects.create(tile=t, image=upload("s25.png"), layout="phone-back")
    old = img.image.name
    url = f"{TILES}{t.id}/images/{img.id}/"

    with django_capture_on_commit_callbacks(execute=True):
        res = admin_api.patch(url, {"image": upload("s26.png", size=(50, 50))}, format="multipart")
    assert (res.json()["layout"], res.json()["image"]["width"]) == ("phone-back", 50)
    assert not default_storage.exists(old)

    assert admin_api.patch(url, {"layout": "tv"}, format="json").json()["layout"] == "tv"
    assert admin_api.patch(url, {"layout": "middle"}, format="json").json() == {
        "layout": ["Choose where the cut-out sits on the tile."]
    }
    assert admin_api.delete(f"{TILES}999/images/{img.id}/").status_code == 404  # must belong to that tile
    assert admin_api.delete(url).status_code == 204
    assert not t.images.exists()


def test_reorder_and_delete_tiles(admin_api, django_capture_on_commit_callbacks):  # noqa: F811
    a, b = tile("smartphones", 0), tile("tablets", 1)
    CategoryTileImage.objects.create(tile=b, image=upload("ipad.png"), layout="tablet")
    res = admin_api.put(f"{TILES}order/", {"ids": [b.id, a.id]}, format="json")
    assert [t["slug"] for t in res.json()] == ["tablets", "smartphones"]
    assert res.json()[0]["images"][0]["layout"] == "tablet"

    name = b.images.get().image.name
    with django_capture_on_commit_callbacks(execute=True):
        assert admin_api.delete(f"{TILES}{b.id}/").status_code == 204
    assert not default_storage.exists(name)
    assert list(CategoryTile.objects.values_list("category__slug", flat=True)) == ["smartphones"]


# ---- Brand strip ------------------------------------------------------------------------------------------


def test_brand_strip(admin_api, api):  # noqa: F811
    Brand.objects.create(name="Samsung", logo=upload("samsung.png"))
    res = admin_api.post(BRANDS, {"name": " Sony ", "logo": upload("sony.png", size=(30, 30))}, format="multipart")
    assert res.status_code == 201, res.content
    sony = res.json()
    assert (sony["name"], sony["sortOrder"], sony["logo"]["alt"]) == ("Sony", 1, "Sony")

    assert admin_api.post(BRANDS, {"name": "samsung", "logo": upload()}, format="multipart").json() == {
        "name": ["The brand strip already has this brand."]
    }
    assert admin_api.post(BRANDS, {}, format="multipart").json() == {
        "name": ["Enter the brand name, like Samsung."],
        "logo": ["Upload the brand's logo."],
    }
    samsung_id = Brand.objects.get(name="Samsung").id
    assert admin_api.patch(f"{BRANDS}{sony['id']}/", {"name": "SAMSUNG"}, format="json").status_code == 400
    assert admin_api.patch(f"{BRANDS}{sony['id']}/", {"name": "Sony Kenya"}, format="json").json()["name"] == (
        "Sony Kenya"
    )

    admin_api.put(f"{BRANDS}order/", {"ids": [sony["id"], samsung_id]}, format="json")
    assert [b["name"] for b in api.get("/api/home/").json()["brands"]] == ["Sony Kenya", "Samsung"]
    assert admin_api.delete(f"{BRANDS}{samsung_id}/").status_code == 204
    assert list(Brand.objects.values_list("name", flat=True)) == ["Sony Kenya"]


# ---- News posts -------------------------------------------------------------------------------------------


def test_news_posts(admin_api, api):  # noqa: F811
    form = {"date": "2026-11-24", "title": " iPhone 17 vs iPhone 17 Pro ", "excerpt": "Camera and battery.",
            "background": "#eaf0f6", "image": upload("iphone.png", size=(38, 46))}  # fmt: skip
    res = admin_api.post(NEWS, form, format="multipart")
    assert res.status_code == 201, res.content
    post = res.json()
    assert {k: post[k] for k in ("date", "title", "background")} == {
        "date": "2026-11-24", "title": "iPhone 17 vs iPhone 17 Pro", "background": "#EAF0F6"
    }  # fmt: skip

    older = admin_api.post(NEWS, {**form, "date": "2026-10-01", "title": "Older", "image": upload()}, "multipart")
    assert [p["title"] for p in admin_api.get(NEWS).json()] == ["iPhone 17 vs iPhone 17 Pro", "Older"]

    res = admin_api.patch(f"{NEWS}{older.json()['id']}/", {"date": "2026-12-01"}, format="json")
    assert res.json()["date"] == "2026-12-01"
    assert api.get("/api/home/").json()["newsPosts"][0]["title"] == "Older"  # newest date first

    assert admin_api.post(NEWS, {"date": "24/11/2026", "background": "orange"}, format="multipart").json() == {
        "date": ["Enter the date, like 2026-11-24."],
        "title": ["Enter the title, like QLED or LED: Which Smart TV?"],
        "excerpt": ["Enter a sentence about the post."],
        "background": ["Use a colour like #101C35."],
        "image": ["Upload the picture for the card."],
    }
    assert admin_api.delete(f"{NEWS}{post['id']}/").status_code == 204
    assert NewsPost.objects.get().date == datetime.date(2026, 12, 1)
