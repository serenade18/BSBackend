"""Bigstore is the only seller: take "official store" and "approved merchants" out of the content it was seeded with.

Only text that is still exactly as seeded changes; anything staff have rewritten stays. Four seeded banners had the
words drawn into the picture, so those get the corrected picture from fixtures/, and only while the banner is still
the seeded one. The old picture stays in storage.
"""

import logging
from pathlib import Path

from django.conf import settings
from django.db import migrations

logger = logging.getLogger(__name__)
FIXTURES = Path(settings.BASE_DIR) / "fixtures"

OLD_ABOUT = "## Official stores only\nExplain that every product is sold by an approved official brand store."
NEW_ABOUT = "## What we sell\nSay what Bigstore sells and where the products come from."

ACCESSORIES = "Earbuds, styluses, mice, bags and adapters{}, with compatibility and warranty on every listing."
IPHONE = "iPhone 17 Pro Max from Ksh206,000. 12GB RAM with 256GB, 512GB or 1TB.{} Shop iPhone."
TCL = 'BIG SCREEN. TCL 55C645 55" 4K QLED Google TV, Ksh62,700. 4K HDR Pro, Motion Clarity and Game Master.{} Shop.'
BUDS = (
    "BIG SAVE. Up to 20% off selected items. Samsung Galaxy Buds2 Pro Holiday Sale: "
    "save on earbuds, headphones and speakers{}. Shop."
)

# (app, model, field, seeded text, new text)
TEXTS = [
    ("content", "SiteSettings", "tagline", "Everything under one roof, from approved merchants across Kenya.",
     "Everything under one roof, delivered across Kenya."),
    ("content", "PromoBanner", "body", "Save on earbuds, headphones and speakers from approved merchants.",
     "Save on earbuds, headphones and speakers."),
    ("content", "PromoBanner", "footnote", "From the TCL Official Store", "Sold by Bigstore"),
    ("catalog", "Category", "description", ACCESSORIES.format(" from official stores"), ACCESSORIES.format("")),
]  # fmt: skip

# (app, model, image field, alt field, seeded alt, new alt, corrected picture)
PICTURES = [
    ("content", "HeroSlide", "image", "image_alt", IPHONE.format(" Sold by the Apple Official Store."),
     IPHONE.format(""), "content-images/hero/iphone-17-pro-max.jpg"),
    ("content", "PromoBanner", "banner", "banner_alt", TCL.format(" From the TCL Official Store."),
     TCL.format(""), "content-images/promos/big-screen.png"),
    ("content", "PromoBanner", "banner", "banner_alt", BUDS.format(" from approved merchants"),
     BUDS.format(""), "content-images/promos/big-save.png"),
    ("catalog", "Category", "banner", "banner_alt",
     "Category: Accessories & Gadgets. " + ACCESSORIES.format(" from official stores"),
     "Category: Accessories & Gadgets. " + ACCESSORIES.format(""),
     "catalog-images/banners/category-accessories-gadgets.png"),
]  # fmt: skip


def same_picture(field_file, path: Path) -> bool:
    """The stored picture is the seeded one: the same size, and alike but for the few words taken out."""
    from PIL import Image, ImageChops, ImageStat

    with field_file.storage.open(field_file.name) as stored, Image.open(stored) as a, Image.open(path) as b:
        if a.size != b.size:
            return False
        small = [i.convert("RGBA").resize((160, 90)).convert("RGB") for i in (a, b)]
    return max(ImageStat.Stat(ImageChops.difference(*small)).mean) < 1.5


def reword(apps, schema_editor):
    from django.core.files import File

    from apps.core.images import reencode

    changed = 0
    for app, model, field, old, new in TEXTS:
        changed += apps.get_model(app, model).objects.filter(**{field: old}).update(**{field: new})
    SitePage = apps.get_model("content", "SitePage")
    for page in SitePage.objects.filter(slug="about", body__contains=OLD_ABOUT):
        page.body = page.body.replace(OLD_ABOUT, NEW_ABOUT)
        page.save(update_fields=["body"])
        changed += 1

    for app, model, image_field, alt_field, old, new, picture in PICTURES:
        path = FIXTURES / picture
        for row in apps.get_model(app, model).objects.filter(**{alt_field: old}):
            image = getattr(row, image_field)
            try:
                if not image or not same_picture(image, path):
                    continue
                with path.open("rb") as f:
                    image.save(path.name, reencode(File(f, name=path.name)), save=False)
            except Exception as error:  # storage can't be reached: leave the banner, staff can replace it in /admin
                logger.warning("Kept the old %s %s: %s", model, row.pk, error)
                continue
            setattr(row, alt_field, new)
            row.save()
            changed += 1

    if changed:
        from apps.catalog import cache  # migration models send no signals the cache listens to

        cache.clear()


class Migration(migrations.Migration):
    dependencies = [
        ("content", "0007_news_pages"),
        ("catalog", "0004_alter_product_brand_alter_product_merchant_and_more"),
    ]
    operations = [migrations.RunPython(reword, migrations.RunPython.noop)]
