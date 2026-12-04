from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from apps.merchants.models import Merchant

from . import cache
from .models import Category, CategoryGroup, CategoryHeroImage, Product, ProductColour, ProductImage, ProductVariant

WATCHED = (Category, CategoryGroup, CategoryHeroImage, Product, ProductVariant, ProductColour, ProductImage, Merchant)


@receiver(post_save)
@receiver(post_delete)
def _catalogue_changed(sender, **kwargs):
    if sender in WATCHED:  # a paused store's products disappear too
        cache.clear()


@receiver(m2m_changed, sender=Product.related.through)
def _related_changed(sender, **kwargs):
    cache.clear()
