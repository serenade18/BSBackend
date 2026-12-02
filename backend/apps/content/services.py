"""What the home page shows. Best sellers follow the catalogue's rules (apps.catalog.services)."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch, QuerySet

from apps.catalog import services as catalog

from .models import Brand, CategoryTile, CategoryTileImage, HeroSlide, NewsPost, PromoBanner

NEWS_ON_HOME = 3


def home() -> dict[str, QuerySet | list]:
    return {
        "hero_slides": HeroSlide.objects.filter(active=True),
        "promo_banners": PromoBanner.objects.all(),
        "category_tiles": CategoryTile.objects.select_related("category").prefetch_related(
            Prefetch("images", queryset=CategoryTileImage.objects.order_by("sort_order", "id"))
        ),
        "best_sellers": catalog.list_variants(best_seller=True),
        "brands": Brand.objects.all(),
        "news_posts": NewsPost.objects.all()[:NEWS_ON_HOME],
    }


# ---- Staff edits from /admin (hero slides and promo banners) -------------------------------------------

SEND_EVERY_ITEM = "Send every item once, in the new order."


def _replace_images(obj, images: dict) -> list:
    """Put new uploads on obj; returns the old files to delete once the save has committed."""
    old = []
    for name, upload in images.items():
        if upload is None:
            continue
        current = getattr(obj, name)
        if current:
            old.append((current.storage, current.name))
        setattr(obj, name, upload)  # re-encoded when saved
    return old


def _save(obj, images: dict, fields: dict):
    for key, value in fields.items():
        setattr(obj, key, value)
    old = _replace_images(obj, images)
    with transaction.atomic():
        obj.save()
        transaction.on_commit(lambda: [storage.delete(name) for storage, name in old if name])
    return obj


def _next_position(model) -> int:
    last = model.objects.order_by("-sort_order").values_list("sort_order", flat=True).first()
    return 0 if last is None else last + 1


def create_hero_slide(*, image, **fields) -> HeroSlide:
    """New slides go last."""
    return _save(HeroSlide(sort_order=_next_position(HeroSlide)), {"image": image}, fields)


def update_hero_slide(slide: HeroSlide, *, image=None, **fields) -> HeroSlide:
    """Any of title, href, image_alt, active; a new image replaces the old one."""
    return _save(slide, {"image": image}, fields)


def create_promo_banner(*, banner, product, **fields) -> PromoBanner:
    return _save(PromoBanner(sort_order=_next_position(PromoBanner)), {"banner": banner, "product": product}, fields)


def update_promo_banner(promo: PromoBanner, *, banner=None, product=None, **fields) -> PromoBanner:
    return _save(promo, {"banner": banner, "product": product}, fields)


def delete_item(obj) -> None:
    """Delete a slide or banner and, once that has committed, its image files."""
    files = [(f.storage, f.name) for f in (getattr(obj, n) for n in obj.image_fields) if f]
    with transaction.atomic():
        obj.delete()
        transaction.on_commit(lambda: [storage.delete(name) for storage, name in files])


@transaction.atomic
def reorder(model, ids: list[int]) -> list:
    """Set the display order. `ids` must list every slide (or banner) exactly once."""
    items = {obj.pk: obj for obj in model.objects.select_for_update()}
    if len(ids) != len(set(ids)) or set(ids) != set(items):
        raise ValidationError({"ids": [SEND_EVERY_ITEM]})
    for position, pk in enumerate(ids):
        obj = items[pk]
        if obj.sort_order != position:
            obj.sort_order = position
            obj.save(update_fields=["sort_order", "updated_at"])
    return [items[pk] for pk in ids]
