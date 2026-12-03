"""python manage.py seed_content

Loads fixtures/content.json (the frontend's src/lib/data.ts home page content): hero slides, category
tiles, promo banners, brand logos and news posts. Run seed_catalog first (tiles belong to categories).
Safe to run again: it updates text in place and never replaces images that already exist.
Image paths are relative to fixtures/, so product cut-outs are shared with catalog-images/.
"""

import datetime
import json
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.catalog.models import Category
from apps.content.models import Brand, CategoryTile, CategoryTileImage, HeroSlide, NewsPost, PromoBanner

FIXTURES = Path(settings.BASE_DIR) / "fixtures"


class Command(BaseCommand):
    help = "Load the home page content (slides, tiles, promos, brands, news) from fixtures/content.json"

    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(FIXTURES / "content.json"))
        parser.add_argument("--images", default=str(FIXTURES), help="Folder the fixture's image paths start from")

    def handle(self, *args, **options):
        data = json.loads(Path(options["file"]).read_text())
        self.images = Path(options["images"])
        with transaction.atomic():
            for i, s in enumerate(data["heroSlides"]):
                self._hero(i, s)
            for i, t in enumerate(data["categoryTiles"]):
                self._tile(i, t)
            for i, p in enumerate(data["promoBanners"]):
                self._promo(i, p)
            for i, b in enumerate(data["brands"]):
                self._brand(i, b)
            for n in data["newsPosts"]:
                self._news(n)
        self.stdout.write(
            self.style.SUCCESS(
                f"Home page content loaded: {HeroSlide.objects.count()} hero slides, "
                f"{CategoryTile.objects.count()} category tiles, {PromoBanner.objects.count()} promo banners, "
                f"{Brand.objects.count()} brands, {NewsPost.objects.count()} news posts."
            )
        )

    def _attach(self, field_file, rel_path: str) -> None:
        """Upload the image only if the field is empty (never replace what staff uploaded)."""
        if field_file:
            return
        path = self.images / rel_path
        with path.open("rb") as f:
            field_file.save(path.name, File(f), save=False)

    def _hero(self, order, s) -> None:
        slide = HeroSlide.objects.filter(title=s["title"]).first() or HeroSlide(title=s["title"])
        slide.href, slide.image_alt, slide.sort_order = s["href"], s["imageAlt"], order
        self._attach(slide.image, s["image"])
        slide.save()

    def _tile(self, order, t) -> None:
        category = Category.objects.filter(slug=t["category"]).first()
        if category is None:
            raise CommandError(f"No category {t['category']!r}: run seed_catalog first.")
        tile = CategoryTile.objects.filter(category=category).first() or CategoryTile(category=category)
        tile.tagline, tile.watermark = t["tagline"], t["watermark"]
        tile.variant, tile.size, tile.sort_order = t["variant"], t["size"], order
        tile.full_clean()
        tile.save()
        if not tile.images.exists():
            for i, img in enumerate(t["images"]):
                image = CategoryTileImage(tile=tile, layout=img["layout"], sort_order=i)
                self._attach(image.image, img["image"])
                image.save()

    def _promo(self, order, p) -> None:
        big1, big2 = p["bigText"]
        promo = PromoBanner.objects.filter(big_text_1=big1, big_text_2=big2).first() or PromoBanner(
            big_text_1=big1, big_text_2=big2
        )
        for field, key in (
            ("variant", "variant"), ("href", "href"), ("banner_alt", "bannerAlt"), ("kicker", "kicker"),
            ("footnote", "footnote"), ("title", "title"), ("heading", "heading"), ("body", "body"),
            ("cta_label", "ctaLabel"), ("product_alt", "productAlt"),
        ):  # fmt: skip
            setattr(promo, field, p[key])
        promo.sort_order = order
        adding = promo._state.adding
        if adding:  # where it shows: only for a new banner, never over what staff chose in /admin
            promo.home_position = p.get("homePosition", PromoBanner.HomePosition.NONE)
        self._attach(promo.banner, p["banner"])
        self._attach(promo.product, p["product"])
        promo.save()
        if adding and p.get("categories"):
            promo.categories.set(Category.objects.filter(slug__in=p["categories"]))

    def _brand(self, order, b) -> None:
        brand = Brand.objects.filter(name=b["name"]).first() or Brand(name=b["name"])
        brand.sort_order = order
        self._attach(brand.logo, b["logo"])
        brand.save()

    def _news(self, n) -> None:
        post = NewsPost.objects.filter(title=n["title"]).first() or NewsPost(title=n["title"])
        post.date = datetime.date.fromisoformat(n["date"])
        post.excerpt, post.background = n["excerpt"], n["background"]
        post.image_alt = n.get("imageAlt", "")
        self._attach(post.image, n["image"])
        post.full_clean()
        post.save()
