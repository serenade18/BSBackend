import pytest
from django.core.files.storage import default_storage

from apps.accounts.tests.conftest import admin_api, sign_in, staff, user  # noqa: F401  (shared fixtures)
from apps.content.models import HeroSlide, PromoBanner
from apps.core.tests.images import upload

pytestmark = pytest.mark.django_db
SLIDES = "/api/admin/hero-slides/"
PROMOS = "/api/admin/promo-banners/"


def slide(title="Galaxy Z Fold8", sort_order=0, **kwargs):
    return HeroSlide.objects.create(
        title=title, href="/product/galaxy-z-fold8", image=upload("fold.png", size=(32, 18)), image_alt="Unfold.",
        sort_order=sort_order, **kwargs,
    )  # fmt: skip


def promo_form(**overrides):
    form = {
        "variant": "orange", "href": "/product/tcl-55c645", "banner": upload("big.png", size=(2700, 1136)),
        "bannerAlt": "BIG SCREEN. TCL 55C645.", "kicker": "4K QLED · Google TV", "bigText1": "BIG",
        "bigText2": "SCREEN", "footnote": "From the TCL Official Store", "title": 'TCL 55C645 55"',
        "heading": "Ksh62,700", "body": "4K HDR Pro.", "ctaLabel": "Shop", "product": upload("tv.png", size=(780, 480)),
        "productAlt": "TCL C645 QLED TV",
    }  # fmt: skip
    form.update(overrides)
    return {k: v for k, v in form.items() if v is not None}


@pytest.mark.parametrize("base", [SLIDES, PROMOS])
def test_signed_out_and_buyers_are_refused(api, user, base):  # noqa: F811
    for client_state in ("anonymous", "buyer"):
        if client_state == "buyer":
            sign_in(api, user.email)
        assert api.get(base).status_code == 401
        assert api.post(base, {}, format="multipart").status_code == 401
        assert api.patch(f"{base}1/", {}, format="json").status_code == 401
        assert api.delete(f"{base}1/").status_code == 401
        assert api.put(f"{base}order/", {"ids": []}, format="json").status_code == 401


def test_list_includes_hidden_slides_in_order(admin_api):  # noqa: F811
    b = slide("Second", sort_order=1, active=False)
    a = slide("First", sort_order=0)
    body = admin_api.get(SLIDES).json()
    assert [(s["id"], s["active"], s["sortOrder"]) for s in body] == [(a.id, True, 0), (b.id, False, 1)]
    assert body[0]["image"]["alt"] == "Unfold."


def test_create_slide_goes_last_and_shows_on_home(admin_api, api):  # noqa: F811
    slide("Existing")
    res = admin_api.post(
        SLIDES,
        {"title": " iPhone 17 Pro Max ", "href": "/product/iphone-17-pro-max", "imageAlt": "iPhone 17 Pro Max.",
         "image": upload("iphone.jpg", fmt="JPEG", size=(1920, 1080))},
        format="multipart",
    )  # fmt: skip
    assert res.status_code == 201, res.content
    body = res.json()
    assert (body["title"], body["active"], body["sortOrder"]) == ("iPhone 17 Pro Max", True, 1)
    assert (body["image"]["width"], body["image"]["height"]) == (1920, 1080)
    assert [s["title"] for s in api.get("/api/home/").json()["heroSlides"]] == ["Existing", "iPhone 17 Pro Max"]


def test_create_slide_messages(admin_api):  # noqa: F811
    res = admin_api.post(SLIDES, {"href": "javascript:alert(1)"}, format="multipart")
    assert res.status_code == 400
    assert res.json() == {
        "title": ["Enter a short name for the slide, like Galaxy Z Fold8."],
        "href": ["Use a page on Bigstore, like /product/galaxy-z-fold8, a full https:// address, or # for no link."],
        "image": ["Upload the banner image."],
        "imageAlt": ["Type the text that's on the banner, for screen readers."],
    }
    res = admin_api.post(
        SLIDES,
        {"title": "x", "href": "//evil.example", "imageAlt": "x", "image": upload("a.gif", fmt="GIF")},
        format="multipart",
    )
    assert res.json()["image"] == ["Upload a PNG, JPG or WebP image."]
    assert "href" in res.json()


@pytest.mark.parametrize(
    ("size", "ok"),
    [((1920, 1080), True), ((2732, 1536), True), ((3200, 1800), True), ((1600, 900), False), ((1920, 1200), False),
     ((2000, 1000), False)],
)  # fmt: skip
def test_slide_image_must_be_16_9_and_big_enough(admin_api, size, ok):  # noqa: F811
    s = slide()
    res = admin_api.patch(f"{SLIDES}{s.id}/", {"image": upload("b.jpg", fmt="JPEG", size=size)}, format="multipart")
    if ok:
        assert res.status_code == 200, res.content
    else:
        assert res.status_code == 400
        assert res.json() == {
            "image": [f"Use a 16:9 banner at least 1920 × 1080 pixels. This one is {size[0]} × {size[1]}."]  # noqa: RUF001
        }


@pytest.mark.parametrize(
    ("banner", "product", "errors"),
    [
        ((2700, 1136), (526, 190), {}),
        ((1350, 675), (300, 500), {}),
        ((1200, 520), (780, 480), {"banner"}),
        ((2700, 1500), (780, 480), {"banner"}),
        ((2700, 1000), (400, 300), {"banner", "product"}),
    ],
)
def test_promo_image_sizes(admin_api, banner, product, errors):  # noqa: F811
    form = promo_form(banner=upload("b.png", size=banner), product=upload("p.png", size=product))
    res = admin_api.post(PROMOS, form, format="multipart")
    if not errors:
        assert res.status_code == 201, res.content
        return
    assert res.status_code == 400
    assert set(res.json()) == errors
    if "banner" in errors:
        w, h = banner
        assert res.json()["banner"] == [
            f"Use a wide banner at least 1350 pixels across, 2 to 2.6 times as wide as it is high, like 2700 × 1150."  # noqa: RUF001
            f" This one is {w} × {h}."  # noqa: RUF001
        ]
    if "product" in errors:
        w, h = product
        assert res.json()["product"] == [
            f"Use a cut-out at least 500 pixels on its longest side. This one is {w} × {h}."  # noqa: RUF001
        ]


@pytest.mark.parametrize("href", ["/", "/category/tablets", "#", "https://www.samsung.com/ke/"])
def test_links_that_are_allowed(admin_api, href):  # noqa: F811
    s = slide()
    assert admin_api.patch(f"{SLIDES}{s.id}/", {"href": href}, format="json").json()["href"] == href


def test_edit_hide_and_replace_image(admin_api, api, django_capture_on_commit_callbacks):  # noqa: F811
    s = slide()
    old = s.image.name
    res = admin_api.patch(f"{SLIDES}{s.id}/", {"active": False, "title": "Fold8"}, format="json")
    assert (res.json()["active"], res.json()["title"]) == (False, "Fold8")
    assert api.get("/api/home/").json()["heroSlides"] == []

    with django_capture_on_commit_callbacks(execute=True):
        res = admin_api.patch(f"{SLIDES}{s.id}/", {"image": upload("new.png", size=(3200, 1800))}, format="multipart")
    assert res.status_code == 200
    s.refresh_from_db()
    assert (s.width, s.height, s.active) == (3200, 1800, False)  # a multipart edit doesn't switch it back on
    assert not default_storage.exists(old)  # the replaced file is removed


def test_delete_removes_slide_and_file(admin_api, django_capture_on_commit_callbacks):  # noqa: F811
    s = slide()
    name = s.image.name
    with django_capture_on_commit_callbacks(execute=True):
        assert admin_api.delete(f"{SLIDES}{s.id}/").status_code == 204
    assert not HeroSlide.objects.exists()
    assert not default_storage.exists(name)
    assert admin_api.delete(f"{SLIDES}{s.id}/").status_code == 404


def test_reorder(admin_api, api):  # noqa: F811
    a, b, c = slide("A", 0), slide("B", 1), slide("C", 2)
    res = admin_api.put(f"{SLIDES}order/", {"ids": [c.id, a.id, b.id]}, format="json")
    assert [s["title"] for s in res.json()] == ["C", "A", "B"]
    assert [s["title"] for s in api.get("/api/home/").json()["heroSlides"]] == ["C", "A", "B"]

    for ids in ([a.id, b.id], [a.id, a.id, b.id], [a.id, b.id, c.id, 999]):
        res = admin_api.put(f"{SLIDES}order/", {"ids": ids}, format="json")
        assert res.status_code == 400
        assert res.json() == {"ids": ["Send every item once, in the new order."]}


def test_create_promo_and_messages(admin_api, api):  # noqa: F811
    res = admin_api.post(PROMOS, promo_form(), format="multipart")
    assert res.status_code == 201, res.content
    body = res.json()
    assert (body["bigText"], body["variant"], body["sortOrder"]) == (["BIG", "SCREEN"], "orange", 0)
    assert (body["banner"]["width"], body["product"]["alt"]) == (2700, "TCL C645 QLED TV")
    assert api.get("/api/home/").json()["promoBanners"][0]["title"] == 'TCL 55C645 55"'

    res = admin_api.post(PROMOS, promo_form(variant="pink", bigText1="", banner=None, product=None), format="multipart")
    assert res.status_code == 400
    errors = res.json()
    assert errors["variant"] == ["Choose orange or navy."]
    assert errors["bigText1"] == ["Enter the first big word, like BIG."]
    assert errors["banner"] == ["Upload the banner image."]
    assert errors["product"] == ["Upload the product cut-out for phones."]


def test_edit_reorder_and_delete_promo(admin_api):  # noqa: F811
    first = admin_api.post(PROMOS, promo_form(), format="multipart").json()
    second = admin_api.post(PROMOS, promo_form(bigText1="FOLD", bigText2="WEEK"), format="multipart").json()

    res = admin_api.patch(f"{PROMOS}{first['id']}/", {"heading": " Ksh59,999 ", "variant": "navy"}, format="json")
    assert (res.json()["heading"], res.json()["variant"]) == ("Ksh59,999", "navy")

    res = admin_api.put(f"{PROMOS}order/", {"ids": [second["id"], first["id"]]}, format="json")
    assert [b["bigText"][0] for b in res.json()] == ["FOLD", "BIG"]

    assert admin_api.delete(f"{PROMOS}{second['id']}/").status_code == 204
    assert list(PromoBanner.objects.values_list("big_text_1", flat=True)) == ["BIG"]


def test_promo_placement_active_and_one_banner_per_category(admin_api, api):  # noqa: F811
    import json

    from apps.catalog.tests.factories import CategoryFactory

    phones, tvs = CategoryFactory(slug="smartphones", name="Smartphones"), CategoryFactory(slug="tvs", name="TVs")
    first = admin_api.post(PROMOS, promo_form(homePosition="after_categories", categories=json.dumps(["smartphones", "tvs"])),
                           format="multipart").json()  # fmt: skip
    assert first["homePosition"] == "after_categories" and sorted(first["categories"]) == ["smartphones", "tvs"]
    assert first["active"] is True
    second = admin_api.post(PROMOS, promo_form(bigText1="FOLD", bigText2="WEEK"), format="multipart").json()
    assert second["homePosition"] == "none" and second["categories"] == []

    # Giving phones to the second banner takes it off the first
    res = admin_api.patch(f"{PROMOS}{second['id']}/", {"categories": ["smartphones"], "homePosition": "after_news"},
                          format="json")  # fmt: skip
    assert res.json()["categories"] == ["smartphones"]
    assert PromoBanner.objects.get(pk=first["id"]).categories.get() == tvs
    home = {b["id"]: b for b in api.get("/api/home/").json()["promoBanners"]}
    assert home[first["id"]]["categories"] == ["tvs"] and home[second["id"]]["homePosition"] == "after_news"

    # Hidden banners show nowhere
    assert admin_api.patch(f"{PROMOS}{first['id']}/", {"active": False}, format="json").json()["active"] is False
    assert [b["id"] for b in api.get("/api/home/").json()["promoBanners"]] == [second["id"]]
    assert {b["id"] for b in admin_api.get(PROMOS).json()} == {first["id"], second["id"]}

    bad = admin_api.patch(f"{PROMOS}{second['id']}/", {"categories": ["nope"], "homePosition": "top"}, format="json")
    assert bad.json() == {"categories": ["Choose categories from the list."],
                          "homePosition": ["Choose where it shows on the home page."]}  # fmt: skip
    assert phones.promo_banners.count() == 1
