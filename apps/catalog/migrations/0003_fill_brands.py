"""Create a Brand for every brand name already used by a product or a store."""

from django.db import migrations
from django.utils.text import slugify


def fill(apps, schema_editor):
    Brand = apps.get_model("catalog", "Brand")
    Product = apps.get_model("catalog", "Product")
    Merchant = apps.get_model("merchants", "Merchant")
    names = set(Product.objects.values_list("brand", flat=True)) | set(Merchant.objects.values_list("brand", flat=True))
    taken = {n.lower() for n in Brand.objects.values_list("name", flat=True)}
    for name in sorted(n.strip() for n in names if n and n.strip()):
        if name.lower() in taken:
            continue
        taken.add(name.lower())
        base = slugify(name) or "brand"
        slug, n = base, 2
        while Brand.objects.filter(slug=slug).exists():
            slug, n = f"{base}-{n}", n + 1
        Brand.objects.create(name=name, slug=slug)


class Migration(migrations.Migration):
    dependencies = [("catalog", "0002_brand"), ("merchants", "0002_merchant_slug")]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
