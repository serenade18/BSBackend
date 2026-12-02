"""Cart rules. Lines are (product variant, variant label, qty 1-5); same as the frontend's CartProvider."""

from collections.abc import Iterable

from django.db import transaction

from apps.catalog import services as catalog

from .models import MAX_QTY, CartItem


def clamp(qty: int) -> int:
    return max(1, min(MAX_QTY, int(qty)))


def _for_sale(variant_ids: Iterable[int]) -> set[int]:
    """Variants a buyer can put in a cart: visible (listed, active, approved store) and not coming soon."""
    return {v.id for v in catalog.visible_variants().filter(id__in=set(variant_ids)) if not catalog.is_coming_soon(v)}


def _combine(lines: Iterable[dict]) -> dict[tuple[int, str], int]:
    """{(product_id, variant): qty} with duplicates added together and capped; unsellable lines dropped."""
    lines = [{**line, "variant": (line.get("variant") or "").strip()} for line in lines]
    sellable = _for_sale(line["product_id"] for line in lines)
    combined: dict[tuple[int, str], int] = {}
    for line in lines:
        if line["product_id"] not in sellable:
            continue
        key = (line["product_id"], line["variant"])
        combined[key] = clamp(combined.get(key, 0) + line["qty"])
    return combined


def get_cart(user) -> list[CartItem]:
    """The buyer's lines, leaving out products that are no longer for sale (they stay saved, in case
    the product comes back)."""
    items = list(CartItem.objects.filter(user=user).select_related("variant"))
    sellable = _for_sale(i.variant_id for i in items)
    return [i for i in items if i.variant_id in sellable]


@transaction.atomic
def replace_cart(user, lines: Iterable[dict]) -> list[CartItem]:
    """PUT: the cart becomes exactly these lines (quantities capped at 5, unsellable lines dropped)."""
    combined = _combine(lines)
    CartItem.objects.filter(user=user).delete()
    CartItem.objects.bulk_create(
        CartItem(user=user, variant_id=pid, variant_label=label, qty=qty) for (pid, label), qty in combined.items()
    )
    return get_cart(user)


@transaction.atomic
def merge_cart(user, lines: Iterable[dict]) -> list[CartItem]:
    """After sign-in: add the browser's guest lines to the saved cart (quantities added, capped at 5;
    unknown, hidden and coming-soon products dropped)."""
    combined = _combine(lines)
    existing = {(i.variant_id, i.variant_label): i for i in CartItem.objects.select_for_update().filter(user=user)}
    for (pid, label), qty in combined.items():
        item = existing.get((pid, label))
        if item:
            item.qty = clamp(item.qty + qty)
            item.save(update_fields=["qty", "updated_at"])
        else:
            CartItem.objects.create(user=user, variant_id=pid, variant_label=label, qty=qty)
    return get_cart(user)
