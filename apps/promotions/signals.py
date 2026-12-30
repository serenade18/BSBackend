from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.catalog import cache

from .models import Deal, DealItem


@receiver([post_save, post_delete], sender=Deal)
@receiver([post_save, post_delete], sender=DealItem)
def _deal_changed(sender, **kwargs):
    cache.clear()  # deal prices are part of every product the store shows
