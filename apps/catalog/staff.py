"""Catalogue management from /admin: brands, categories and products (add, edit, delete, reorder).

Every save clears the cached catalogue responses (catalog.signals). Messages are plain sentences staff can act on.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils.text import slugify

from apps.adminapi import services as admin_rules
from apps.merchants.models import Merchant
from apps.orders.models import OrderItem

from .models import (
    Brand,
    Category,
    CategoryGroup,
    CategoryHeroImage,
    Product,
    ProductColour,
    ProductImage,
    ProductVariant,
)

BRAND_TAKEN = "A brand with this name already exists."
CATEGORY_TAKEN = "A category with this web address already exists."
SKU_TAKEN = "Another product already uses this SKU."
SLUG_TAKEN = "Another product already uses this web address."
SEND_EVERY_ITEM = "Send every item once, in the new order."
GALLERY_GONE = "A gallery photo was removed meanwhile. Reload the page and try again."
RESERVED_CATEGORY_SLUGS = {"order", "bulk-delete"}  # /api/admin/categories/order/ and …/bulk-delete/ are endpoints
RESERVED_PRODUCT_SLUGS = {"bulk-delete", "export"}  # /api/admin/products/bulk-delete/ and …/export/
ALREADY_GONE = "It was already deleted."


def _files_to_delete(*field_files) -> list:
    return [(f.storage, f.name) for f in field_files if f]


def _delete_after_commit(files: list) -> None:
    transaction.on_commit(lambda: [storage.delete(name) for storage, name in files])


def _bulk_delete(items: dict, ids: list[str], delete) -> dict:
    """Delete each item it can; one that's refused stays and is reported with the reason. The caller holds the
    transaction, so the store's cache is refreshed once for the whole lot."""
    deleted, failed = [], []
    for slug in dict.fromkeys(ids):
        item = items.get(slug)
        if item is None:
            failed.append({"id": slug, "name": slug, "error": ALREADY_GONE})
            continue
        try:
            delete(item)  # atomic: a refusal undoes only this one
        except ValidationError as e:
            failed.append({"id": slug, "name": item.name, "error": " ".join(e.messages)})
        else:
            deleted.append(slug)
    return {"deleted": deleted, "failed": failed}


def unique_slug(model, text: str, *, exclude_pk=None, fallback: str = "item") -> str:
    base = slugify(text)[:70].strip("-") or fallback
    others = model.objects.exclude(pk=exclude_pk) if exclude_pk else model.objects.all()
    slug, n = base, 2
    while others.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


# ---- Brands ---------------------------------------------------------------------------------------------


def ensure_brand(name: str) -> Brand:
    """The Brand with this name (any case), created if it doesn't exist yet. Used when stores are saved and by
    seed_catalog, so the brand list always covers every store's brand."""
    name = name.strip()
    brand = Brand.objects.filter(name__iexact=name).first()
    if brand is None:
        brand = Brand.objects.create(name=name, slug=unique_slug(Brand, name, fallback="brand"))
    return brand


def _check_brand_name(name: str, exclude: Brand | None = None) -> None:
    others = Brand.objects.exclude(pk=exclude.pk) if exclude else Brand.objects.all()
    if others.filter(name__iexact=name).exists():
        raise ValidationError({"name": [BRAND_TAKEN]})


def brand_rows() -> list[dict]:
    """Each brand with how many products (sizes) it has, how many are live, and the stores that sell it
    (none unless Bigstore runs as a marketplace)."""
    live = Q(product__status=Product.Status.ACTIVE, listed=True)
    counts = {
        r["product__brand"].lower(): r
        for r in ProductVariant.objects.values("product__brand").annotate(n=Count("id"), live=Count("id", filter=live))
    }
    stores: dict[str, set] = {}
    if settings.MARKETPLACE:
        for brand, store in Product.objects.values_list("brand", "merchant__name").distinct():
            stores.setdefault(brand.lower(), set()).add(store or "Bigstore")  # no store: Bigstore sells it
        for brand, store in Merchant.objects.values_list("brand", "name"):
            stores.setdefault(brand.lower(), set()).add(store)
    rows = []
    for brand in Brand.objects.all():
        c = counts.get(brand.name.lower(), {})
        rows.append({
            "brand": brand, "products": c.get("n", 0), "live": c.get("live", 0),
            "merchants": sorted(stores.get(brand.name.lower(), set())),
        })  # fmt: skip
    return rows


@transaction.atomic
def create_brand(*, name: str, logo=None) -> Brand:
    name = name.strip()
    _check_brand_name(name)
    brand = Brand(name=name, slug=unique_slug(Brand, name, fallback="brand"))
    if logo is not None:
        brand.logo = logo
    try:
        with transaction.atomic():
            brand.save()
    except IntegrityError:
        raise ValidationError({"name": [BRAND_TAKEN]}) from None
    return brand


@transaction.atomic
def update_brand(brand: Brand, *, name: str | None = None, logo=None, remove_logo: bool = False) -> Brand:
    """Renaming renames the brand on its products and on stores of that brand. The id (slug) stays."""
    old_files = []
    if name is not None and name.strip() != brand.name:
        name = name.strip()
        _check_brand_name(name, exclude=brand)
        Product.objects.filter(brand__iexact=brand.name).update(brand=name)
        Merchant.objects.filter(brand__iexact=brand.name).update(brand=name)
        brand.name = name
    if logo is not None:
        old_files = _files_to_delete(brand.logo)
        brand.logo = logo
    elif remove_logo and brand.logo:
        old_files = _files_to_delete(brand.logo)
        brand.logo = None
    try:
        with transaction.atomic():
            brand.save()
    except IntegrityError:
        raise ValidationError({"name": [BRAND_TAKEN]}) from None
    _delete_after_commit(old_files)
    return brand


@transaction.atomic
def delete_brand(brand: Brand) -> None:
    """Only a brand nothing uses: move its products (and stores) to another brand first."""
    products = ProductVariant.objects.filter(product__brand__iexact=brand.name).count()
    if products:
        raise ValidationError({"detail": [
            f"{products} product{'s' if products != 1 else ''} use{'s' if products == 1 else ''} {brand.name}. "
            "Move them to another brand or delete them first."
        ]})  # fmt: skip
    stores = list(Merchant.objects.filter(brand__iexact=brand.name).values_list("name", flat=True))
    if stores and settings.MARKETPLACE:  # otherwise nobody could see, or change, the store in the way
        raise ValidationError({"detail": [f"{', '.join(stores)} sells {brand.name}. Change the store's brand first."]})
    files = _files_to_delete(brand.logo)
    brand.delete()
    _delete_after_commit(files)


# ---- Categories -----------------------------------------------------------------------------------------


def _clean_groups(groups: list[dict]) -> list[tuple[str, str]]:
    """[{key?, label}] -> [(key, label)]: keys from the labels when missing, unique, never "all"."""
    cleaned, seen = [], set()
    for g in groups:
        label = str(g.get("label", "")).strip()
        if not label:
            raise ValidationError({"groups": ["Give every quick filter a name, like Foldables."]})
        key = slugify(str(g.get("key") or label))[:40] or "group"
        if key == "all":
            raise ValidationError({"groups": ['"All" is added for you. Use another name.']})
        if key in seen:
            raise ValidationError({"groups": [f'Two quick filters are called "{label}". Give each its own name.']})
        seen.add(key)
        cleaned.append((key, label))
    return cleaned


def _set_groups(category: Category, groups: list[dict]) -> None:
    cleaned = _clean_groups(groups)
    keys = {k for k, _ in cleaned}
    for gone in category.groups.exclude(key__in=keys):
        used = ProductVariant.objects.filter(product__category=category, product__group_key=gone.key).count()
        if used:
            raise ValidationError({"groups": [
                f'{used} product{"s are" if used != 1 else " is"} in "{gone.label}". '
                "Move them to another quick filter before removing it."
            ]})  # fmt: skip
        gone.delete()
    for i, (key, label) in enumerate(cleaned):
        CategoryGroup.objects.update_or_create(category=category, key=key, defaults={"label": label, "sort_order": i})


def _next_position(qs) -> int:
    last = qs.order_by("-sort_order").values_list("sort_order", flat=True).first()
    return 0 if last is None else last + 1


@transaction.atomic
def create_category(*, name: str, banner, slug: str = "", groups: list[dict] | None = None, **fields) -> Category:
    """New categories go last. The web address (slug) comes from the name unless given, and never changes."""
    slug = slugify(slug.strip()) if slug else unique_slug(Category, name, fallback="category")
    if slug in RESERVED_CATEGORY_SLUGS or Category.objects.filter(slug=slug).exists():
        raise ValidationError({"slug": [CATEGORY_TAKEN]})
    category = Category(slug=slug, name=name, sort_order=_next_position(Category.objects.all()), **fields)
    category.banner = banner
    try:
        with transaction.atomic():
            category.save()
    except IntegrityError:
        raise ValidationError({"slug": [CATEGORY_TAKEN]}) from None
    _set_groups(category, groups or [])
    return category


@transaction.atomic
def update_category(category: Category, *, banner=None, groups: list[dict] | None = None, **fields) -> Category:
    """Any of name, title, description, banner_alt, all_label, option_label; a new banner; the quick filters
    (the whole list, in order). The slug stays (it's the category's web address)."""
    fields.pop("slug", None)
    for key, value in fields.items():
        setattr(category, key, value)
    old_files = []
    if banner is not None:
        old_files = _files_to_delete(category.banner)
        category.banner = banner
    category.save()
    if groups is not None:
        _set_groups(category, groups)
    _delete_after_commit(old_files)
    return category


@transaction.atomic
def delete_category(category: Category) -> None:
    """Only an empty category. Its home page tile goes with it."""
    products = ProductVariant.objects.filter(product__category=category).count()
    if products:
        raise ValidationError({"detail": [
            f"{category.name} has {products} product{'s' if products != 1 else ''}. "
            "Move them to another category or delete them first."
        ]})  # fmt: skip
    files = _files_to_delete(category.banner, *(h.image for h in category.hero_images.all()))
    tile = getattr(category, "home_tile", None)
    if tile is not None:
        files += _files_to_delete(*(i.image for i in tile.images.all()))
    category.delete()
    _delete_after_commit(files)


@transaction.atomic
def delete_categories(slugs: list[str]) -> dict:
    """Several at once, by delete_category's rules: {"deleted": [slug], "failed": [{id, name, error}]}."""
    rows = Category.objects.select_for_update().filter(slug__in=slugs).order_by("pk")
    return _bulk_delete({c.slug: c for c in rows}, slugs, delete_category)


@transaction.atomic
def reorder(model, ids: list) -> None:
    items = {obj.pk: obj for obj in model.objects.select_for_update()}
    if len(ids) != len(set(ids)) or set(ids) != set(items):
        raise ValidationError({"ids": [SEND_EVERY_ITEM]})
    for position, pk in enumerate(ids):
        if items[pk].sort_order != position:
            items[pk].sort_order = position
            items[pk].save(update_fields=["sort_order", "updated_at"])


def add_hero_image(category: Category, image) -> CategoryHeroImage:
    hero = CategoryHeroImage(category=category, sort_order=_next_position(category.hero_images.all()))
    hero.image = image
    hero.save()
    return hero


@transaction.atomic
def delete_hero_image(hero: CategoryHeroImage) -> None:
    files = _files_to_delete(hero.image)
    hero.delete()
    _delete_after_commit(files)


# ---- Products -------------------------------------------------------------------------------------------
#
# A Product is a family ("Samsung Galaxy S25 Ultra"); a ProductVariant is a size of it that is sold and listed
# ("… 256GB"). /admin lists and edits sizes; family fields (brand, category, store, specs, …) apply to every
# size of the product, like `status` already does.

FAMILY_FIELDS = ("product_name", "brand", "category", "merchant", "group", "best_seller", "warranty", "watermark",
                 "specs", "in_the_box", "colours")  # fmt: skip
SIZE_FIELDS = ("slug", "sku", "storage", "option", "spec", "price", "compare_at_price", "stock", "image_alt", "listed")


def _check_prices(status: str, price: int, compare: int | None) -> dict:
    errors = {}
    if status != Product.Status.COMING_SOON and not price > 0:
        errors["price"] = [admin_rules.PRICE]
    if compare is not None and compare <= price:
        errors["compare_at_price"] = [admin_rules.ORIGINAL_PRICE]
    return errors


def _check_group(category: Category, group: str) -> None:
    if group and not category.groups.filter(key=group).exists():
        raise ValidationError({"group": [f"Choose one of {category.name}'s quick filters, or none."]})


def _variant_name(product_name: str, storage: str, option: str) -> str:
    return f"{product_name} {storage or option}".strip()


def _check_size_ids(variant: ProductVariant) -> None:
    others = ProductVariant.objects.exclude(pk=variant.pk)
    if variant.slug in RESERVED_PRODUCT_SLUGS or others.filter(slug=variant.slug).exists():
        raise ValidationError({"slug": [SLUG_TAKEN]})
    if others.filter(sku__iexact=variant.sku).exists():
        raise ValidationError({"sku": [SKU_TAKEN]})


def _set_colours(product: Product, colours: list[dict]) -> None:
    product.colours.all().delete()
    ProductColour.objects.bulk_create(
        ProductColour(product=product, name=c["name"], hex=c["hex"].upper(), sort_order=i)
        for i, c in enumerate(colours)
    )


def _apply_family(product: Product, fields: dict) -> None:
    if "product_name" in fields:
        product.name = fields["product_name"]
    if "brand" in fields:
        product.brand = fields["brand"].name if fields["brand"] else ""
    if "category" in fields and fields["category"].pk != product.category_id:
        product.category = fields["category"]
        if "group" not in fields:
            product.group_key = ""  # the old category's quick filters don't apply
    if "merchant" in fields:
        product.merchant = fields["merchant"]
    if "group" in fields:
        _check_group(product.category, fields["group"])
        product.group_key = fields["group"]
    for key, attr in (("best_seller", "best_seller"), ("warranty", "warranty"), ("watermark", "watermark"),
                      ("specs", "specs"), ("in_the_box", "in_the_box")):  # fmt: skip
        if key in fields:
            setattr(product, attr, fields[key])


def _set_gallery(product: Product, rows: list[dict], files: list) -> None:
    """Make the gallery exactly `rows`, in order. A row with an id keeps that saved photo (with its new alt);
    a row without one takes the next of `files`. Photos left out are deleted, files too."""
    saved = {g.id: g for g in product.gallery.all()}
    new_files = iter(files)
    keep, old_files = set(), []
    for i, row in enumerate(rows):
        if row.get("id") is not None:
            photo = saved.get(row["id"])
            if photo is None:
                raise ValidationError({"gallery": [GALLERY_GONE]})
            photo.alt, photo.sort_order = row.get("alt", ""), i
            photo.save(update_fields=["alt", "sort_order", "updated_at"])
            keep.add(photo.id)
        else:
            upload = next(new_files, None)
            if upload is None:
                raise ValidationError({"gallery": ["A new gallery photo didn't arrive. Add it again."]})
            ProductImage.objects.create(product=product, image=upload, alt=row.get("alt", ""), sort_order=i)
    for photo_id, photo in saved.items():
        if photo_id not in keep:
            old_files += _files_to_delete(photo.image)
            photo.delete()
    _delete_after_commit(old_files)


def _save_variant(variant: ProductVariant) -> None:
    _check_size_ids(variant)
    try:
        with transaction.atomic():
            variant.save()
    except IntegrityError:
        raise ValidationError({"sku": [SKU_TAKEN]}) from None


@transaction.atomic
def create_product(*, image, status: str = Product.Status.ACTIVE, colours=None, gallery=None, gallery_files=(),
                   **fields) -> ProductVariant:  # fmt: skip
    """A new product with its first size. Returns the size (what /admin lists)."""
    family = {k: fields.pop(k) for k in FAMILY_FIELDS if k in fields}
    product = Product(status=status, sort_order=_next_position(Product.objects.all()))
    family.setdefault("group", "")
    _apply_family(product, family)
    variant = _new_size(product, image=image, **fields)
    errors = _check_prices(status, variant.price, variant.compare_at_price)
    if errors:
        raise ValidationError(errors)
    product.save()
    if colours is not None:
        _set_colours(product, colours)
    if gallery is not None:
        _set_gallery(product, gallery, list(gallery_files))
    variant.product = product
    _save_variant(variant)
    return variant


def _new_size(product: Product, *, image, slug: str = "", sku: str = "", name: str = "", storage: str = "",
              option: str = "", **fields) -> ProductVariant:  # fmt: skip
    name = name or _variant_name(product.name, storage, option)
    slug = slugify(slug) if slug else unique_slug(ProductVariant, name, fallback="product")
    variant = ProductVariant(
        product=product if product.pk else None, slug=slug, sku=(sku or slug.upper())[:60], name=name,
        storage=storage, option=option, sort_order=_next_position(product.variants.all()) if product.pk else 0,
        **fields,
    )  # fmt: skip
    if image is not None:
        variant.image = image
    return variant


def _copy_photo(source, target) -> None:
    """Copy the file itself: each photo is deleted with its own product. The caller saves the row."""
    source.open("rb")
    try:
        target.save(source.name.rsplit("/", 1)[-1], ContentFile(source.read()), save=False)
    finally:
        source.close()


@transaction.atomic
def duplicate_product(variant: ProductVariant) -> ProductVariant:
    """A new product copied from this size (its other sizes aren't copied), to turn into a similar one. It starts
    hidden, out of stock and not a best seller, so nothing shows in the store or sells until staff finish it."""
    old = variant.product
    related = list(old.related.all())
    product = Product.objects.create(
        name=f"{old.name[:153]} (copy)", brand=old.brand, category=old.category, merchant=old.merchant,
        group_key=old.group_key, specs=old.specs, in_the_box=old.in_the_box, warranty=old.warranty,
        watermark=old.watermark, status=Product.Status.HIDDEN, sort_order=_next_position(Product.objects.all()),
    )  # fmt: skip
    product.related.set(related)
    ProductColour.objects.bulk_create(
        ProductColour(product=product, name=c.name, hex=c.hex, sort_order=c.sort_order) for c in old.colours.all()
    )
    for photo in old.gallery.all():
        copy = ProductImage(product=product, alt=photo.alt, sort_order=photo.sort_order)
        _copy_photo(photo.image, copy.image)
        copy.save()
    # "Galaxy S25 (copy) 256GB": starts with the product's name, so the form can rename both together
    size = variant.name.removeprefix(old.name) if variant.name.startswith(old.name) else f" {variant.name}"
    name = f"{product.name}{size}"[:160].strip()
    slug = unique_slug(ProductVariant, name, fallback="product")
    sku, n = slug.upper()[:60], 2
    while ProductVariant.objects.filter(sku__iexact=sku).exists():
        sku, n = f"{slug.upper()[:55]}-{n}", n + 1
    new = ProductVariant(
        product=product, slug=slug, sku=sku, name=name, storage=variant.storage, option=variant.option,
        spec=variant.spec, price=variant.price, compare_at_price=variant.compare_at_price, stock=0,
        image_alt=variant.image_alt, listed=variant.listed,
    )  # fmt: skip
    if variant.image:
        _copy_photo(variant.image, new.image)
    _save_variant(new)
    return new


@transaction.atomic
def add_size(variant: ProductVariant, *, image=None, **fields) -> ProductVariant:
    """Another size of the same product (e.g. 512GB next to 256GB). Without an image it uses a copy of this
    size's photo."""
    product = variant.product
    new = _new_size(product, image=image, **fields)
    if image is None and variant.image:
        _copy_photo(variant.image, new.image)
        new.image_alt = new.image_alt or variant.image_alt
    errors = _check_prices(product.status, new.price, new.compare_at_price)
    if errors:
        raise ValidationError(errors)
    _save_variant(new)
    return new


@transaction.atomic
def update_details(variant: ProductVariant, *, image=None, colours=None, gallery=None, gallery_files=(),
                   **fields) -> ProductVariant:  # fmt: skip
    """Everything the basic edit (adminapi.services.update_product) doesn't cover: family fields for every size,
    and this size's web address, SKU, storage/option, photo and whether it's listed."""
    variant = ProductVariant.objects.select_for_update().select_related("product").get(pk=variant.pk)
    product = variant.product
    family = {k: fields.pop(k) for k in FAMILY_FIELDS if k in fields}
    if family:
        _apply_family(product, family)
        product.save()
    if colours is not None:
        _set_colours(product, colours)
    if gallery is not None:
        _set_gallery(product, gallery, list(gallery_files))
    if "slug" in fields:
        fields["slug"] = slugify(fields["slug"])
    for key, value in fields.items():
        setattr(variant, key, value)
    old_files = []
    if image is not None:
        old_files = _files_to_delete(variant.image)
        variant.image = image
    _save_variant(variant)
    _delete_after_commit(old_files)
    return variant


@transaction.atomic
def delete_size(variant: ProductVariant) -> None:
    """Delete a size; deleting the last size deletes the product. Refused once it has been ordered: orders keep
    pointing at what was bought, so hide it instead."""
    if OrderItem.objects.filter(variant=variant).exists():
        raise ValidationError({"detail": [
            "This product has been ordered, so it can't be deleted (orders keep a link to it). Hide it instead."
        ]})  # fmt: skip
    product = variant.product
    files = _files_to_delete(variant.image)
    variant.delete()
    if not product.variants.exists():
        files += _files_to_delete(*(g.image for g in product.gallery.all()))
        product.delete()
    _delete_after_commit(files)


@transaction.atomic
def delete_sizes(slugs: list[str]) -> dict:
    """Several at once, by delete_size's rules: {"deleted": [slug], "failed": [{id, name, error}]}. Locked in the
    same order as checkout locks them, so an order placed meanwhile waits or is seen."""
    rows = ProductVariant.objects.select_for_update().filter(slug__in=slugs).order_by("id")
    return _bulk_delete({v.slug: v for v in rows}, slugs, delete_size)
