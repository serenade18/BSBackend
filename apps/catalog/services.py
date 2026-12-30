"""Catalogue rules: what buyers can see, and how a product page is put together.

Same behaviour as the frontend's mock src/lib/catalog.ts (getProduct, getRelated, …).
"""

from django.db.models import Case, IntegerField, Q, QuerySet, Value, When

from apps.merchants.models import Merchant, seller_name
from apps.promotions import services as promotions

from .models import Product, ProductVariant

VISIBLE_STATUSES = (Product.Status.ACTIVE, Product.Status.COMING_SOON)
WARRANTY_ROW = {"label": "Warranty", "value": "1-year manufacturer"}


def visible_variants() -> QuerySet[ProductVariant]:
    """Listed variants of active or coming-soon products from approved stores, in display order."""
    return promotions.with_live_deals(
        ProductVariant.objects.filter(
            listed=True,
            product__status__in=VISIBLE_STATUSES,
        )
        .filter(Q(product__merchant__isnull=True) | Q(product__merchant__status=Merchant.Status.APPROVED))
        .select_related("product", "product__category", "product__merchant")
        .order_by("sort_order", "id")
    )


def list_variants(
    *, category: str | None = None, best_seller: bool = False, deals: bool = False, slugs: list[str] | None = None
):
    """GET /api/products/ filters.

    - category: the category's slug.
    - best_seller: one card per best-selling product (its first listed variant), so a phone sold in two
      storage sizes appears once.
    - deals: sizes in a running timed deal, the ones ending soonest first.
    - slugs: exactly these, in the order given (unknown or hidden ones are left out).
    """
    qs = visible_variants()
    if category:
        qs = qs.filter(product__category__slug=category)
    if deals:
        running = [v for v in qs if promotions.live_deal(v) and not is_coming_soon(v)]
        return sorted(running, key=lambda v: promotions.live_deal(v).deal.ends_at)
    if best_seller:
        qs = qs.filter(product__best_seller=True)
        seen, firsts = set(), []
        for variant in qs:
            if variant.product_id not in seen:
                seen.add(variant.product_id)
                firsts.append(variant)
        return firsts
    if slugs is not None:
        wanted = [s for s in dict.fromkeys(slugs) if s][:50]
        position = Case(*[When(slug=s, then=Value(i)) for i, s in enumerate(wanted)], output_field=IntegerField())
        return list(qs.filter(slug__in=wanted).order_by(position)) if wanted else []
    return list(qs)


def get_visible_variant(slug: str) -> ProductVariant | None:
    """Hidden, unlisted, unknown or from a paused store: None (the API answers 404)."""
    return visible_variants().filter(slug=slug).first()


def is_coming_soon(variant: ProductVariant) -> bool:
    return variant.product.status == Product.Status.COMING_SOON


def shown_price(variant: ProductVariant) -> tuple[int, int | None]:
    """(price, compareAtPrice), what a buyer pays now. Coming-soon products show 0 and no original price; in a
    timed deal the size's own price (or its original price, when it has one) is the crossed-out one."""
    if is_coming_soon(variant):
        return 0, None
    deal = promotions.live_deal(variant)
    if deal:
        return deal.price, variant.compare_at_price or variant.price
    return variant.price, variant.compare_at_price


def shown_deal(variant: ProductVariant) -> dict | None:
    """The running deal, with the prices to go back to when it ends (pages can outlive it by a few minutes)."""
    item = None if is_coming_soon(variant) else promotions.live_deal(variant)
    if item is None:
        return None
    return {"name": item.deal.name, "ends_at": item.deal.ends_at, "regular_price": variant.price,
            "regular_compare_at_price": variant.compare_at_price}  # fmt: skip


def in_stock(variant: ProductVariant) -> bool:
    return not is_coming_soon(variant) and variant.stock > 0


def siblings(variant: ProductVariant) -> list[ProductVariant]:
    """The product's listed variants (its storage options), cheapest first."""
    listed = variant.product.variants.filter(listed=True).select_related("product")
    return list(promotions.with_live_deals(listed).order_by("price", "sort_order", "id"))


def storage_options(variant: ProductVariant) -> list[dict]:
    options = []
    for v in siblings(variant) or [variant]:
        price, compare_at = shown_price(v)
        options.append(
            {
                "label": v.storage or "Standard",
                "price": price,
                "compare_at_price": compare_at,
                "slug": v.slug,
                "deal": shown_deal(v),
            }
        )
    return options


def full_specs(variant: ProductVariant) -> list[dict]:
    """The product's spec rows with a Storage row after Memory, ending with the warranty.
    Products without full specs get rows made from the card line ("Key spec", "Feature", …)."""
    product = variant.product
    if product.specs:
        rows = []
        for row in product.specs:
            rows.append({"label": row["label"], "value": row["value"]})
            if row["label"] == "Memory" and variant.storage:
                rows.append({"label": "Storage", "value": variant.storage})
    else:
        parts = [p for p in variant.spec.split(" · ") if p]
        rows = [{"label": "Key spec" if i == 0 else "Feature", "value": value} for i, value in enumerate(parts)]
        if variant.storage:
            rows.append({"label": "Storage", "value": variant.storage})
    return [*rows, dict(WARRANTY_ROW)]


def in_the_box(variant: ProductVariant) -> list[str]:
    return list(variant.product.in_the_box) or [variant.name, "Manufacturer documentation"]


def seller(variant: ProductVariant) -> str:
    return seller_name(variant.product.merchant)


def watermark(variant: ProductVariant) -> str:
    return variant.product.watermark or variant.product.brand.upper()


def related(variant: ProductVariant, count: int = 4) -> list[ProductVariant]:
    """Hand-picked "You May Also Like" if the product has any, else other products in the same
    category (not other sizes of this one, not coming soon)."""
    product = variant.product
    picked_ids = list(product.related.values_list("id", flat=True))
    visible = visible_variants()
    if picked_ids:
        by_id = {v.id: v for v in visible.filter(id__in=picked_ids)}
        order = list(
            product.related.through.objects.filter(product=product)
            .order_by("id")
            .values_list("productvariant_id", flat=True)
        )
        return [by_id[i] for i in order if i in by_id][:count]
    return list(
        visible.filter(product__category=product.category, product__status=Product.Status.ACTIVE).exclude(
            product=product
        )[:count]
    )
