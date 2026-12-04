from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.catalog import cache

from .models import Brand, CategoryTile, CategoryTileImage, HeroSlide, NewsPost, PromoBanner, SitePage, SiteSettings

WATCHED = (HeroSlide, PromoBanner, CategoryTile, CategoryTileImage, Brand, NewsPost, SitePage, SiteSettings)


@receiver(post_save)
@receiver(post_delete)
def _content_changed(sender, **kwargs):
    # /api/home/ shares the catalogue's cache (it also shows best sellers), so one version bump clears both.
    if sender in WATCHED:
        cache.clear()
