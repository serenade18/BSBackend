"""python manage.py seed_catalog

Loads fixtures/catalog.json (generated from the frontend's src/lib/catalog.ts): the official stores,
5 categories and all 44 products with their images. Safe to run again: it updates what is there and
never replaces images or logos that already exist. Variant ids match the frontend's product ids, so
carts saved in browsers keep pointing at the right products.
"""

import json
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.core.management.color import no_style
from django.db import connection, transaction

from apps.catalog.models import Category, CategoryGroup, CategoryHeroImage, Product, ProductColour, ProductVariant
from apps.catalog.staff import ensure_brand
from apps.merchants.models import Merchant

FIXTURES = Path(settings.BASE_DIR) / "fixtures"


class Command(BaseCommand):
    help = "Load the catalogue (stores, categories, products, images) from fixtures/catalog.json"

    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(FIXTURES / "catalog.json"))
        parser.add_argument("--images", default=str(FIXTURES / "catalog-images"))

    def handle(self, *args, **options):
        data = json.loads(Path(options["file"]).read_text())
        self.images = Path(options["images"])
        with transaction.atomic():
            merchants = {m["name"]: self._merchant(m) for m in data["merchants"]}
            categories = {c["slug"]: self._category(i, c) for i, c in enumerate(data["categories"])}
            products = [self._product(p, categories, merchants) for p in data["products"]]
            for product, spec in zip(products, data["products"], strict=True):
                product.related.clear()
                for slug in spec["related"]:  # one at a time: the hand-picked order is kept
                    product.related.add(ProductVariant.objects.get(slug=slug))
            for brand in sorted({m.brand for m in merchants.values()} | {p["brand"] for p in data["products"]}):
                ensure_brand(brand)
            self._reset_sequences()
        self.stdout.write(
            self.style.SUCCESS(
                f"Catalogue loaded: {len(merchants)} stores, {len(categories)} categories, "
                f"{len(products)} products, {ProductVariant.objects.count()} variants."
            )
        )

    def _attach(self, field_file, rel_path: str | None) -> None:
        """Upload the image only if the field is empty (never replace what staff uploaded)."""
        if not rel_path or field_file:
            return
        path = self.images / rel_path
        with path.open("rb") as f:
            field_file.save(path.name, File(f), save=False)

    def _merchant(self, m) -> Merchant:
        merchant = Merchant.objects.filter(name=m["name"]).first() or Merchant(name=m["name"])
        merchant.brand = m["brand"]
        self._attach(merchant.logo, m["logo"])
        merchant.save()
        return merchant

    def _category(self, order, c) -> Category:
        category = Category.objects.filter(slug=c["slug"]).first() or Category(slug=c["slug"])
        for field, key in (
            ("name", "name"), ("title", "title"), ("description", "description"),
            ("banner_alt", "bannerAlt"), ("all_label", "allLabel"), ("option_label", "optionLabel"),
        ):  # fmt: skip
            setattr(category, field, c[key])
        category.sort_order = order
        self._attach(category.banner, c["banner"])
        category.save()
        for i, g in enumerate(c["groups"]):
            CategoryGroup.objects.update_or_create(
                category=category, key=g["key"], defaults={"label": g["label"], "sort_order": i}
            )
        if not category.hero_images.exists():
            for i, rel in enumerate(c["heroImages"]):
                hero = CategoryHeroImage(category=category, sort_order=i)
                self._attach(hero.image, rel)
                hero.save()
        return category

    def _product(self, p, categories, merchants) -> Product:
        first = ProductVariant.objects.filter(slug=p["variants"][0]["slug"]).select_related("product").first()
        product = first.product if first else Product()
        product.name, product.brand = p["name"], p["brand"]
        product.category, product.merchant = categories[p["category"]], merchants[p["merchant"]]
        product.group_key, product.specs, product.in_the_box = p["group"], p["specs"], p["inTheBox"]
        product.watermark, product.status = p["watermark"], p["status"]
        product.best_seller, product.sort_order = p["bestSeller"], p["sortOrder"]
        product.full_clean()
        product.save()

        product.colours.all().delete()
        ProductColour.objects.bulk_create(
            ProductColour(product=product, name=c["name"], hex=c["hex"], sort_order=i)
            for i, c in enumerate(p["colours"])
        )

        for v in p["variants"]:
            variant = ProductVariant.objects.filter(slug=v["slug"]).first() or ProductVariant(
                id=v["id"], slug=v["slug"]
            )
            variant.product = product
            for field, key in (
                ("sku", "sku"), ("name", "name"), ("storage", "storage"), ("option", "option"), ("spec", "spec"),
                ("price", "price"), ("compare_at_price", "compareAtPrice"), ("image_alt", "imageAlt"),
                ("sort_order", "sortOrder"),
            ):  # fmt: skip
                setattr(variant, field, v[key])
            if variant._state.adding:
                variant.stock = v["stock"]  # placeholders: never overwrite stock staff have set
            self._attach(variant.image, v["image"])
            variant.save()
        return product

    def _reset_sequences(self):
        """Variant ids were set by hand (to match the frontend); move the id counters past them."""
        sql = connection.ops.sequence_reset_sql(no_style(), [ProductVariant, Product, Category, Merchant])
        with connection.cursor() as cursor:
            for statement in sql:
                cursor.execute(statement)
