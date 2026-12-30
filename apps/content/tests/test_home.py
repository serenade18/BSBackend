import datetime

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command

from apps.catalog.tests.factories import CategoryFactory, ProductFactory, VariantFactory
from apps.content.models import Brand, CategoryTile, CategoryTileImage, HeroSlide, NewsPost, PromoBanner
from apps.core.tests.images import upload
from apps.merchants.models import Merchant

pytestmark = pytest.mark.django_db

KEYS = ["heroSlides", "promoBanners", "categoryTiles", "deals", "bestSellers", "brands", "newsPosts"]


def promo(**kwargs):
    defaults = dict(
        variant="orange", href="/product/tcl-55c645", banner=upload("big-screen.png", size=(270, 113)),
        banner_alt="BIG SCREEN. TCL 55C645.", kicker="4K QLED · Google TV", big_text_1="BIG", big_text_2="SCREEN",
        footnote="From the TCL Official Store", title='TCL 55C645 55"', heading="Ksh62,700",
        body="4K HDR Pro.", cta_label="Shop", product=upload("tv.png", size=(78, 48)), product_alt="TCL C645 QLED TV",
    )  # fmt: skip
    return PromoBanner.objects.create(**{**defaults, **kwargs})


def news(title, date, **kwargs):
    return NewsPost.objects.create(
        title=title, date=date, excerpt="Read this.", background="#EAF0F6", image=upload("n.png"), **kwargs
    )


def test_empty_home_has_every_section(api):
    assert api.get("/api/home/").json() == {key: [] for key in KEYS}


def test_home_shapes_match_the_frontend_types(api):
    slide = HeroSlide.objects.create(
        title="Galaxy Z Fold8", href="/product/galaxy-z-fold8", image=upload("fold.png", size=(32, 18)),
        image_alt="Galaxy Z Fold8 — Unfold.",
    )  # fmt: skip
    p = promo()
    tile = CategoryTile.objects.create(
        category=CategoryFactory(), tagline="All brands", watermark="PHONES", variant="navy", size="sm"
    )
    CategoryTileImage.objects.create(tile=tile, image=upload("s25.png", size=(47, 47)), layout="phone-back")
    brand = Brand.objects.create(name="Samsung", logo=upload("samsung.png", size=(30, 30)))
    post = news("iPhone 17 vs iPhone 17 Pro", datetime.date(2026, 11, 24))

    body = api.get("/api/home/").json()
    assert list(body) == KEYS

    s = body["heroSlides"][0]
    assert s["image"]["src"].startswith("http://testserver/media/content/hero/")
    assert s == {
        "id": slide.id, "title": "Galaxy Z Fold8", "href": "/product/galaxy-z-fold8",
        "image": {"src": s["image"]["src"], "width": 32, "height": 18, "alt": "Galaxy Z Fold8 — Unfold."},
    }  # fmt: skip

    b = body["promoBanners"][0]
    assert {k: v for k, v in b.items() if k not in ("banner", "product")} == {
        "id": p.id, "variant": "orange", "href": "/product/tcl-55c645", "kicker": "4K QLED · Google TV",
        "bigText": ["BIG", "SCREEN"], "footnote": "From the TCL Official Store", "title": 'TCL 55C645 55"',
        "heading": "Ksh62,700", "body": "4K HDR Pro.", "ctaLabel": "Shop", "homePosition": "none", "categories": [],
    }  # fmt: skip
    assert (b["banner"]["width"], b["banner"]["height"], b["banner"]["alt"]) == (270, 113, "BIG SCREEN. TCL 55C645.")
    assert (b["product"]["width"], b["product"]["alt"]) == (78, "TCL C645 QLED TV")

    t = body["categoryTiles"][0]
    assert {k: v for k, v in t.items() if k != "images"} == {
        "id": tile.id, "slug": "smartphones", "name": "Smartphones", "tagline": "All brands",
        "watermark": "PHONES", "variant": "navy", "size": "sm",
    }  # fmt: skip
    assert [(i["layout"], i["width"], i["height"], i["alt"]) for i in t["images"]] == [("phone-back", 47, 47, "")]

    assert body["brands"] == [
        {"id": brand.id, "name": "Samsung",
         "logo": {"src": body["brands"][0]["logo"]["src"], "width": 30, "height": 30, "alt": "Samsung"}}
    ]  # fmt: skip
    n = body["newsPosts"][0]
    assert {k: v for k, v in n.items() if k != "image"} == {
        "id": post.id, "slug": "iphone-17-vs-iphone-17-pro", "date": "2026-11-24",
        "title": "iPhone 17 vs iPhone 17 Pro", "excerpt": "Read this.", "background": "#EAF0F6",
    }  # fmt: skip


def test_sections_follow_their_order_and_rules(api):
    HeroSlide.objects.create(title="Second", href="/", image=upload(), image_alt="", sort_order=2)
    HeroSlide.objects.create(title="First", href="/", image=upload(), image_alt="", sort_order=1)
    HeroSlide.objects.create(title="Off", href="/", image=upload(), image_alt="", active=False)
    promo(big_text_1="FOLD", big_text_2="WEEK", sort_order=2)
    promo(sort_order=1)
    for day in (3, 20, 14, 24):
        news(f"Post {day}", datetime.date(2026, 11, day))

    body = api.get("/api/home/").json()
    assert [s["title"] for s in body["heroSlides"]] == ["First", "Second"]  # inactive slides are left out
    assert [b["bigText"][0] for b in body["promoBanners"]] == ["BIG", "FOLD"]
    assert [n["title"] for n in body["newsPosts"]] == ["Post 24", "Post 20", "Post 14"]  # the three newest


def test_best_sellers_follow_catalogue_rules(api):
    s25 = ProductFactory(best_seller=True)
    VariantFactory(product=s25, slug="galaxy-s25-ultra-256", sort_order=1)
    VariantFactory(product=s25, slug="galaxy-s25-ultra-512", sort_order=2)
    VariantFactory(product=ProductFactory(best_seller=False), slug="not-a-best-seller")
    paused = ProductFactory(best_seller=True, merchant__name="Paused Store", merchant__status=Merchant.Status.PAUSED)
    VariantFactory(product=paused, slug="from-a-paused-store")

    best = api.get("/api/home/").json()["bestSellers"]
    assert [p["slug"] for p in best] == ["galaxy-s25-ultra-256"]  # one card per product, paused stores hidden
    assert best == api.get("/api/products/?best_seller=true").json()


def test_home_is_cached_and_cleared_on_save(api, django_assert_max_num_queries):
    slide = HeroSlide.objects.create(title="Before", href="/", image=upload(), image_alt="")
    assert api.get("/api/home/").json()["heroSlides"][0]["title"] == "Before"
    with django_assert_max_num_queries(0):
        api.get("/api/home/")

    slide.title = "After"
    slide.save()
    assert api.get("/api/home/").json()["heroSlides"][0]["title"] == "After"

    slide.delete()
    assert api.get("/api/home/").json()["heroSlides"] == []


def test_home_is_public_and_read_only(api):
    assert api.get("/api/home/").status_code == 200
    assert api.post("/api/home/", {}).status_code == 405


def test_news_background_must_be_a_colour():
    post = NewsPost(title="x", date=datetime.date(2026, 1, 1), excerpt="x", background="orange", image=upload())
    with pytest.raises(ValidationError) as err:
        post.full_clean()
    assert err.value.message_dict["background"] == ["Use a colour like #101C35."]


def test_seed_content_loads_the_frontend_home_page(api):
    call_command("seed_catalog", verbosity=0)
    call_command("seed_content", verbosity=0)
    body = api.get("/api/home/").json()

    assert [s["title"] for s in body["heroSlides"]] == ["Galaxy Z Fold8", "iPhone 17 Pro Max", "Galaxy Tab S10 Ultra"]
    assert [t["slug"] for t in body["categoryTiles"]] == [
        "smartphones", "tablets", "laptops-computers", "tvs-home-entertainment", "accessories-gadgets"
    ]  # fmt: skip
    assert [i["layout"] for i in body["categoryTiles"][3]["images"]] == ["tv", "soundbar"]
    assert [" ".join(b["bigText"]) for b in body["promoBanners"]] == [
        "BIG SCREEN",
        "FOLD WEEK",
        "BIG SAVE",
        "WATCH WEEK",
    ]
    assert [b["name"] for b in body["brands"]] == ["Samsung", "Apple", "Oppo", "Hisense", "LG", "Haier", "Beko"]
    assert [n["date"] for n in body["newsPosts"]] == ["2026-11-24", "2026-11-20", "2026-11-14"]
    assert len(body["bestSellers"]) == 8
    assert body["heroSlides"][0]["image"]["width"] > 0


def test_seed_content_again_keeps_staff_images_and_needs_the_catalogue():
    from django.core.management.base import CommandError

    with pytest.raises(CommandError, match="run seed_catalog first"):
        call_command("seed_content", verbosity=0)

    call_command("seed_catalog", verbosity=0)
    call_command("seed_content", verbosity=0)
    slide = HeroSlide.objects.get(title="Galaxy Z Fold8")
    image = slide.image.name
    call_command("seed_content", verbosity=0)
    slide.refresh_from_db()
    assert slide.image.name == image
    assert HeroSlide.objects.count() == 3 and CategoryTileImage.objects.count() == 8
