from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from . import services
from .models import Review


@receiver(post_save, sender=Review)
@receiver(post_delete, sender=Review)
def _review_changed(sender, instance, **kwargs):
    services.recount(instance.product_id)
