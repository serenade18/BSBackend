from django.db import migrations, models
from django.utils.text import slugify


def fill_slugs(apps, schema_editor):
    NewsPost = apps.get_model("content", "NewsPost")
    taken = set()
    for post in NewsPost.objects.order_by("id"):
        base = slugify(post.title)[:70].strip("-") or "post"
        slug, n = base, 2
        while slug in taken:
            slug, n = f"{base}-{n}", n + 1
        taken.add(slug)
        post.slug = slug
        post.save(update_fields=["slug"])


class Migration(migrations.Migration):
    dependencies = [("content", "0006_seed_store")]

    operations = [
        migrations.AddField(model_name="newspost", name="slug", field=models.CharField(max_length=80, default="")),
        migrations.RunPython(fill_slugs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="newspost", name="slug",
            field=models.SlugField(
                max_length=80, unique=True, blank=True, help_text="The web address: /news/{slug}. Blank: from the title"
            ),
        ),
        migrations.AddField(model_name="newspost", name="body", field=models.TextField(blank=True)),
        migrations.AddField(
            model_name="newspost", name="published",
            field=models.BooleanField(default=True, db_index=True, help_text="Drafts aren't shown on the store"),
        ),
    ]
