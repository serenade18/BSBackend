"""What the home page shows. Best sellers follow the catalogue's rules (apps.catalog.services)."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, QuerySet
from django.utils.text import slugify

from apps.catalog import services as catalog

from .models import Brand, CategoryTile, CategoryTileImage, HeroSlide, NewsPost, PromoBanner

NEWS_ON_HOME = 3
DEALS_ON_HOME = 8


def home() -> dict[str, QuerySet | list]:
    return {
        "hero_slides": HeroSlide.objects.filter(active=True),
        "promo_banners": PromoBanner.objects.filter(active=True).prefetch_related("categories"),
        "category_tiles": CategoryTile.objects.select_related("category").prefetch_related(
            Prefetch("images", queryset=CategoryTileImage.objects.order_by("sort_order", "id"))
        ),
        "deals": catalog.list_variants(deals=True)[:DEALS_ON_HOME],
        "best_sellers": catalog.list_variants(best_seller=True),
        "brands": Brand.objects.all(),
        "news_posts": NewsPost.objects.filter(published=True)[:NEWS_ON_HOME],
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


def _set_categories(promo: PromoBanner, categories) -> None:
    """A category page ends with one banner: giving it to this banner takes it off any other."""
    if categories is None:
        return
    for other in PromoBanner.objects.exclude(pk=promo.pk).filter(categories__in=categories).distinct():
        other.categories.remove(*categories)
        other.save(update_fields=["updated_at"])  # clears the cache for the banner that lost them
    promo.categories.set(categories)


@transaction.atomic
def create_promo_banner(*, banner, product, categories=None, **fields) -> PromoBanner:
    promo = _save(PromoBanner(sort_order=_next_position(PromoBanner)), {"banner": banner, "product": product}, fields)
    _set_categories(promo, categories)
    return promo


@transaction.atomic
def update_promo_banner(promo: PromoBanner, *, banner=None, product=None, categories=None, **fields) -> PromoBanner:
    promo = _save(promo, {"banner": banner, "product": product}, fields)
    _set_categories(promo, categories)
    if categories is not None:
        promo.save(update_fields=["updated_at"])  # M2M changes don't send post_save: clear the cache
    return promo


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


# ---- Category tiles, brand strip, news posts ------------------------------------------------------------

TILE_TAKEN = "This category already has a tile. Edit that one instead."
BRAND_TAKEN = "The brand strip already has this brand."


def create_category_tile(*, category, **fields) -> CategoryTile:
    """One tile per category; new tiles go last (the home page puts the first three in the top row)."""
    if CategoryTile.objects.filter(category=category).exists():
        raise ValidationError({"category": [TILE_TAKEN]})
    try:
        return _save(CategoryTile(category=category, sort_order=_next_position(CategoryTile)), {}, fields)
    except IntegrityError:
        raise ValidationError({"category": [TILE_TAKEN]}) from None


def update_category_tile(tile: CategoryTile, **fields) -> CategoryTile:
    """Any of tagline, watermark, variant, size. The category stays the same."""
    return _save(tile, {}, fields)


def delete_category_tile(tile: CategoryTile) -> None:
    files = [(i.image.storage, i.image.name) for i in tile.images.all() if i.image]
    with transaction.atomic():
        tile.delete()
        transaction.on_commit(lambda: [storage.delete(name) for storage, name in files])


def add_tile_image(tile: CategoryTile, *, image, layout: str) -> CategoryTileImage:
    position = _next_position_in(tile.images.all())
    return _save(CategoryTileImage(tile=tile, sort_order=position), {"image": image}, {"layout": layout})


def update_tile_image(tile_image: CategoryTileImage, *, image=None, **fields) -> CategoryTileImage:
    return _save(tile_image, {"image": image}, fields)


def create_brand(*, name: str, logo) -> Brand:
    _check_brand_name(name)
    try:
        return _save(Brand(name=name, sort_order=_next_position(Brand)), {"logo": logo}, {})
    except IntegrityError:
        raise ValidationError({"name": [BRAND_TAKEN]}) from None


def update_brand(brand: Brand, *, logo=None, **fields) -> Brand:
    if "name" in fields:
        _check_brand_name(fields["name"], exclude=brand)
    try:
        return _save(brand, {"logo": logo}, fields)
    except IntegrityError:
        raise ValidationError({"name": [BRAND_TAKEN]}) from None


def _check_brand_name(name: str, exclude: Brand | None = None) -> None:
    others = Brand.objects.exclude(pk=exclude.pk) if exclude else Brand.objects.all()
    if others.filter(name__iexact=name).exists():
        raise ValidationError({"name": [BRAND_TAKEN]})


NEWS_SLUG_TAKEN = "Another news post already uses this web address."


def _news_slug(post: NewsPost, fields: dict) -> None:
    """A typed web address must be free; an empty one is made from the title when saved (NewsPost.save)."""
    if fields.get("slug"):
        fields["slug"] = slugify(fields["slug"])
        others = NewsPost.objects.exclude(pk=post.pk) if post.pk else NewsPost.objects.all()
        if others.filter(slug=fields["slug"]).exists():
            raise ValidationError({"slug": [NEWS_SLUG_TAKEN]})


def create_news_post(*, image, **fields) -> NewsPost:
    post = NewsPost()
    _news_slug(post, fields)
    return _save(post, {"image": image}, fields)


def update_news_post(post: NewsPost, *, image=None, **fields) -> NewsPost:
    _news_slug(post, fields)
    return _save(post, {"image": image}, fields)


def published_news() -> QuerySet[NewsPost]:
    return NewsPost.objects.filter(published=True)


def _next_position_in(qs) -> int:
    last = qs.order_by("-sort_order").values_list("sort_order", flat=True).first()
    return 0 if last is None else last + 1
