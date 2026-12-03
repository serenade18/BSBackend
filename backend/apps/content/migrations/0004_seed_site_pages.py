"""The footer's existing details, and the four pages the footer links to as drafts to be written by Bigstore."""

from django.db import migrations

PAGES = [
    ("about", "About Bigstore", "links",
     "## Who we are\nWrite a few sentences about Bigstore and why it was started.\n\n"
     "## Official stores only\nExplain that every product is sold by an approved official brand store.\n\n"
     "## Contact us\nSay how to reach the team."),
    ("returns", "Returns & Refunds", "links",
     "## Returns window\nHow many days buyers have to return an item, and which items can't be returned.\n\n"
     "## How to return an item\n- Step one\n- Step two\n\n"
     "## Refunds\nHow and when refunds are paid (M-Pesa or card)."),
    ("terms", "Terms & Conditions", "legal", "## Terms\nPaste Bigstore's terms and conditions here."),
    ("privacy", "Privacy Policy", "legal", "## Privacy\nPaste Bigstore's privacy policy here."),
]  # fmt: skip


def seed(apps, schema_editor):
    SitePage = apps.get_model("content", "SitePage")
    SiteSettings = apps.get_model("content", "SiteSettings")
    SiteSettings.objects.get_or_create(
        pk=1, defaults={"tagline": "Everything under one roof, from approved merchants across Kenya.", "phone": "0795 703 703"}
    )
    for position, (slug, title, footer, body) in enumerate(PAGES):
        SitePage.objects.get_or_create(
            slug=slug, defaults={"title": title, "footer": footer, "body": body, "published": False, "sort_order": position}
        )


class Migration(migrations.Migration):
    dependencies = [("content", "0003_site_pages")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
