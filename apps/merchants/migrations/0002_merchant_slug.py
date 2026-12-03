from django.db import migrations, models
from django.utils.text import slugify


def fill_slugs(apps, schema_editor):
    Merchant = apps.get_model("merchants", "Merchant")
    taken = set()
    for merchant in Merchant.objects.order_by("id"):
        base = slugify(merchant.name)[:130] or "store"
        slug, n = base, 2
        while slug in taken:
            slug, n = f"{base}-{n}", n + 1
        taken.add(slug)
        merchant.slug = slug
        merchant.save(update_fields=["slug"])


class Migration(migrations.Migration):
    dependencies = [("merchants", "0001_initial")]

    operations = [
        migrations.AddField(model_name="merchant", name="slug", field=models.CharField(max_length=140, null=True)),
        migrations.RunPython(fill_slugs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="merchant",
            name="slug",
            field=models.SlugField(
                blank=True,
                help_text="The store's id in the API (made from the name when saved)",
                max_length=140,
                unique=True,
            ),
        ),
    ]
