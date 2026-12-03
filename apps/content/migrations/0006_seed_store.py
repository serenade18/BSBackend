"""Fill an empty database with the store: what seed_catalog and seed_content load, in one migration.

Runs once per database, like every migration (the staging deploy runs `migrate` before each release):
- the official stores, 5 categories, 41 products (44 sizes) with their colours, related products and images
- the brand list, and the home page: hero slides, category tiles, promo banners (with where each one shows),
  brand logos and news posts
Site details and the information pages come from 0004.

It does nothing on a database that already has categories (local databases filled with the seed commands,
or a live store), and nothing when SEED_STORE_ON_MIGRATE is off (the tests, which make their own data).
Images are uploaded to the configured storage (the DigitalOcean Space on staging), so the migration needs
the same storage settings as the API.

Written against the migration's own models, not apps.*.models, so it keeps working on a fresh database after
later migrations change the models. It reads fixtures/: keep that folder's format as it is now.
"""

import datetime
import json
from pathlib import Path

from django.conf import settings
from django.core.management.color import no_style
from django.db import migrations
from django.utils.text import slugify

FIXTURES = Path(settings.BASE_DIR) / "fixtures"
CATALOG_IMAGES = FIXTURES / "catalog-images"


def _attach(field_file, path: Path) -> None:
    """Upload one fixture image, re-encoded the way uploads are (models do it in save(), which doesn't run here)."""
    from django.core.files import File

    from apps.core.images import reencode

    with path.open("rb") as f:
        clean = reencode(File(f, name=path.name))
    field_file.save(path.name, clean, save=False)


def _unique_slug(model, name: str, fallback: str, max_length: int) -> str:
    base = slugify(name)[: max_length - 4] or fallback
    slug, n = base, 2
    while model.objects.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def _catalog(apps, data) -> None:
    Merchant = apps.get_model("merchants", "Merchant")
    Brand = apps.get_model("catalog", "Brand")
    Category = apps.get_model("catalog", "Category")
    CategoryGroup = apps.get_model("catalog", "CategoryGroup")
    CategoryHeroImage = apps.get_model("catalog", "CategoryHeroImage")
    Product = apps.get_model("catalog", "Product")
    ProductColour = apps.get_model("catalog", "ProductColour")
    ProductVariant = apps.get_model("catalog", "ProductVariant")

    merchants = {}
    for m in data["merchants"]:
        merchant = Merchant(name=m["name"], brand=m["brand"], slug=_unique_slug(Merchant, m["name"], "store", 140))
        if m["logo"]:
            _attach(merchant.logo, CATALOG_IMAGES / m["logo"])
        merchant.save()
        merchants[m["name"]] = merchant

    categories = {}
    for order, c in enumerate(data["categories"]):
        category = Category(
            slug=c["slug"], name=c["name"], title=c["title"], description=c["description"],
            banner_alt=c["bannerAlt"], all_label=c["allLabel"], option_label=c["optionLabel"], sort_order=order,
        )  # fmt: skip
        _attach(category.banner, CATALOG_IMAGES / c["banner"])
        category.save()
        for i, g in enumerate(c["groups"]):
            CategoryGroup.objects.create(category=category, key=g["key"], label=g["label"], sort_order=i)
        for i, rel in enumerate(c["heroImages"]):
            hero = CategoryHeroImage(category=category, sort_order=i)
            _attach(hero.image, CATALOG_IMAGES / rel)
            hero.save()
        categories[c["slug"]] = category

    products = []
    for p in data["products"]:
        product = Product.objects.create(
            name=p["name"], brand=p["brand"], category=categories[p["category"]], merchant=merchants[p["merchant"]],
            group_key=p["group"], specs=p["specs"], in_the_box=p["inTheBox"], watermark=p["watermark"],
            status=p["status"], best_seller=p["bestSeller"], sort_order=p["sortOrder"],
        )  # fmt: skip
        for i, c in enumerate(p["colours"]):
            ProductColour.objects.create(product=product, name=c["name"], hex=c["hex"], sort_order=i)
        for v in p["variants"]:
            # ids match the frontend's product ids, so carts saved in browsers keep pointing at the right sizes
            variant = ProductVariant(
                id=v["id"], slug=v["slug"], product=product, sku=v["sku"], name=v["name"], storage=v["storage"],
                option=v["option"], spec=v["spec"], price=v["price"], compare_at_price=v["compareAtPrice"],
                image_alt=v["imageAlt"], sort_order=v["sortOrder"], stock=v["stock"],
            )  # fmt: skip
            _attach(variant.image, CATALOG_IMAGES / v["image"])
            variant.save()
        products.append((product, p))
    for product, p in products:
        for slug in p["related"]:  # one at a time: the hand-picked order is kept
            product.related.add(ProductVariant.objects.get(slug=slug))

    names = {m.brand.strip() for m in merchants.values()} | {p["brand"].strip() for p in data["products"]}
    for name in sorted(names):
        if not Brand.objects.filter(name__iexact=name).exists():
            Brand.objects.create(name=name, slug=_unique_slug(Brand, name, "brand", 80))


def _content(apps, data) -> None:
    Category = apps.get_model("catalog", "Category")
    HeroSlide = apps.get_model("content", "HeroSlide")
    CategoryTile = apps.get_model("content", "CategoryTile")
    CategoryTileImage = apps.get_model("content", "CategoryTileImage")
    PromoBanner = apps.get_model("content", "PromoBanner")
    Brand = apps.get_model("content", "Brand")
    NewsPost = apps.get_model("content", "NewsPost")
    categories = {c.slug: c for c in Category.objects.all()}

    for order, s in enumerate(data["heroSlides"]):
        slide = HeroSlide(title=s["title"], href=s["href"], image_alt=s["imageAlt"], sort_order=order)
        _attach(slide.image, FIXTURES / s["image"])
        slide.save()

    for order, t in enumerate(data["categoryTiles"]):
        tile = CategoryTile.objects.create(
            category=categories[t["category"]], tagline=t["tagline"], watermark=t["watermark"],
            variant=t["variant"], size=t["size"], sort_order=order,
        )  # fmt: skip
        for i, img in enumerate(t["images"]):
            image = CategoryTileImage(tile=tile, layout=img["layout"], sort_order=i)
            _attach(image.image, FIXTURES / img["image"])
            image.save()

    for order, p in enumerate(data["promoBanners"]):
        big1, big2 = p["bigText"]
        promo = PromoBanner(
            big_text_1=big1, big_text_2=big2, variant=p["variant"], href=p["href"], banner_alt=p["bannerAlt"],
            kicker=p["kicker"], footnote=p["footnote"], title=p["title"], heading=p["heading"], body=p["body"],
            cta_label=p["ctaLabel"], product_alt=p["productAlt"], sort_order=order,
            home_position=p.get("homePosition", "none"),
        )  # fmt: skip
        _attach(promo.banner, FIXTURES / p["banner"])
        _attach(promo.product, FIXTURES / p["product"])
        promo.save()
        promo.categories.set([categories[slug] for slug in p.get("categories", [])])

    for order, b in enumerate(data["brands"]):
        brand = Brand(name=b["name"], sort_order=order)
        _attach(brand.logo, FIXTURES / b["logo"])
        brand.save()

    for n in data["newsPosts"]:
        post = NewsPost(
            title=n["title"], date=datetime.date.fromisoformat(n["date"]), excerpt=n["excerpt"],
            background=n["background"], image_alt=n.get("imageAlt", ""),
        )  # fmt: skip
        _attach(post.image, FIXTURES / n["image"])
        post.save()


def seed(apps, schema_editor):
    if not getattr(settings, "SEED_STORE_ON_MIGRATE", True):
        return
    if apps.get_model("catalog", "Category").objects.exists():
        return  # already filled (seed commands, or a live store): never touch it
    _catalog(apps, json.loads((FIXTURES / "catalog.json").read_text()))
    _content(apps, json.loads((FIXTURES / "content.json").read_text()))

    # variant ids were set by hand: move the id counters past them
    models = [apps.get_model("catalog", n) for n in ("ProductVariant", "Product", "Category")]
    models.append(apps.get_model("merchants", "Merchant"))
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        for statement in connection.ops.sequence_reset_sql(no_style(), models):
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("content", "0005_promo_placement"),
        ("catalog", "0003_fill_brands"),
        ("merchants", "0003_commission_and_payouts"),
    ]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop, elidable=True)]
