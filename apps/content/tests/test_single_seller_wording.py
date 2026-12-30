"""Content migration 0008: seeded wording changes, anything staff wrote or uploaded stays."""

from importlib import import_module

import pytest
from django.apps import apps
from django.conf import settings
from django.core.files.base import ContentFile

from apps.content.models import HeroSlide, PromoBanner, SitePage, SiteSettings
from apps.core.tests.images import upload

pytestmark = pytest.mark.django_db
migration = import_module("apps.content.migrations.0008_single_seller_wording")
IPHONE = next(p for p in migration.PICTURES if p[1] == "HeroSlide")
SEEDED_TAGLINE = migration.TEXTS[0][3]


def slide(image, alt=IPHONE[4]):
    return HeroSlide.objects.create(href="/product/iphone-17-pro-max", image=image, image_alt=alt)


def test_seeded_text_changes_and_edited_text_stays():
    site = SiteSettings.objects.get_or_create(pk=1)[0]
    site.tagline = SEEDED_TAGLINE
    site.save()
    about, _ = SitePage.objects.get_or_create(slug="about", defaults={"title": "About"})
    about.body = f"## Who we are\nOur own words.\n\n{migration.OLD_ABOUT}\n\n## Contact us\nCall."
    about.save()
    migration.reword(apps, None)
    site.refresh_from_db()
    about.refresh_from_db()
    assert site.tagline == "Everything under one roof, delivered across Kenya."
    assert about.body == f"## Who we are\nOur own words.\n\n{migration.NEW_ABOUT}\n\n## Contact us\nCall."

    site.tagline = "From approved merchants, we said."
    site.save()
    migration.reword(apps, None)
    site.refresh_from_db()
    assert site.tagline == "From approved merchants, we said."


def test_only_the_seeded_banner_picture_is_replaced():
    seeded = slide(ContentFile((settings.BASE_DIR / "fixtures" / IPHONE[6]).read_bytes(), name="iphone.jpg"))
    replaced = slide(upload("ours.png", size=(3200, 1800)))
    before = replaced.image.name, seeded.image.name
    migration.reword(apps, None)
    seeded.refresh_from_db()
    replaced.refresh_from_db()
    assert seeded.image_alt == IPHONE[5] and seeded.image.name != before[1]
    assert (replaced.image.name, replaced.image_alt) == (before[0], IPHONE[4])
    assert (seeded.image.width, seeded.image.height) == (3200, 1800)


def test_the_seed_files_no_longer_name_other_sellers():
    text = (settings.BASE_DIR / "fixtures" / "content.json").read_text()
    assert "Official Store" not in text and "merchant" not in text
    assert not PromoBanner.objects.filter(footnote__contains="Official Store").exists()
