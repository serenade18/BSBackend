"""Copy every image already uploaded (products, brands, categories, home page, stores) into the library once,
so staff can pick them again. Each is copied, not shared: items delete their own files."""

import hashlib
import io
from pathlib import PurePath

from django.core.files.base import ContentFile
from django.db import migrations
from PIL import Image

SOURCES = [
    ("catalog", "ProductVariant", "image"),
    ("catalog", "Brand", "logo"),
    ("catalog", "Category", "banner"),
    ("catalog", "CategoryHeroImage", "image"),
    ("content", "HeroSlide", "image"),
    ("content", "PromoBanner", "banner"),
    ("content", "PromoBanner", "product"),
    ("content", "CategoryTileImage", "image"),
    ("content", "Brand", "logo"),
    ("content", "NewsPost", "image"),
    ("merchants", "Merchant", "logo"),
]


def fill(apps, schema_editor):
    MediaFile = apps.get_model("media", "MediaFile")
    seen = set(MediaFile.objects.values_list("checksum", flat=True))
    for app, model, field in SOURCES:
        for obj in apps.get_model(app, model).objects.exclude(**{field: ""}).iterator():
            f = getattr(obj, field)
            try:
                with f.storage.open(f.name, "rb") as fh:
                    data = fh.read()
            except (FileNotFoundError, OSError):
                continue  # the row points at a file that's gone: nothing to copy
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            try:
                with Image.open(io.BytesIO(data)) as img:
                    width, height = img.size
            except OSError:
                continue  # not a readable image
            name = PurePath(f.name).name[:150]
            media = MediaFile(name=name, size=len(data), checksum=digest)
            media.file.save(name, ContentFile(data), save=False)
            media.width, media.height = width, height  # set after: assigning the file resets them
            media.save()


class Migration(migrations.Migration):
    dependencies = [
        ("media", "0001_initial"),
        ("catalog", "0003_fill_brands"),
        ("content", "0006_seed_store"),
        ("merchants", "0003_commission_and_payouts"),
    ]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
