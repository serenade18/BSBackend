"""Home page content: hero slides, promo banners, category tiles, brand logos and news posts.

Shapes follow the frontend's src/lib/types.ts (HeroSlide, PromoBanner, CategoryTile, Brand, NewsPost).
"""

from django.core.validators import RegexValidator
from django.db import models

from apps.catalog.models import Category
from apps.core.fields import UploadedImageField
from apps.core.images import reencode_if_new
from apps.core.models import TimeStamped

hex_colour = RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Use a colour like #101C35.")


class ImageModel(TimeStamped):
    """Re-encodes every newly assigned image field on save."""

    image_fields: tuple[str, ...] = ("image",)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        for name in self.image_fields:
            reencode_if_new(getattr(self, name))
        super().save(*args, **kwargs)


class HeroSlide(ImageModel):
    """A finished 16:9 banner at the top of the home page (its text is part of the artwork)."""

    title = models.CharField(max_length=80, help_text="Short name, used for the slide dots")
    href = models.CharField(max_length=300, help_text='Where the banner links to, e.g. "/product/galaxy-z-fold8"')
    image = UploadedImageField(upload_to="content/hero/", width_field="width", height_field="height")
    width = models.PositiveIntegerField(null=True, editable=False)
    height = models.PositiveIntegerField(null=True, editable=False)
    image_alt = models.CharField(max_length=300, help_text="Repeats the banner's text for screen readers")
    sort_order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.title


class PromoBanner(ImageModel):
    """A wide banner between home page sections and at the end of category pages.

    Tablet and desktop show the finished `banner` image; phones get a stacked version built from the copy
    and the `product` cut-out, since the image's small text would be unreadable at that width.
    """

    class Variant(models.TextChoices):
        ORANGE = "orange", "Orange"
        NAVY = "navy", "Navy"

    image_fields = ("banner", "product")

    variant = models.CharField(max_length=10, choices=Variant.choices, default=Variant.ORANGE)
    href = models.CharField(max_length=300)
    banner = UploadedImageField(upload_to="content/promos/", width_field="banner_width", height_field="banner_height")
    banner_width = models.PositiveIntegerField(null=True, editable=False)
    banner_height = models.PositiveIntegerField(null=True, editable=False)
    banner_alt = models.CharField(max_length=300, help_text="Repeats the banner's text")
    kicker = models.CharField(max_length=60, help_text='"4K QLED · Google TV"')
    big_text_1 = models.CharField(max_length=20, help_text='First big word, "BIG"')
    big_text_2 = models.CharField(max_length=20, help_text='Second big word, "SCREEN"')
    footnote = models.CharField(max_length=80)
    title = models.CharField(max_length=80)
    heading = models.CharField(max_length=80)
    body = models.CharField(max_length=200)
    cta_label = models.CharField(max_length=30, default="Shop")
    product = UploadedImageField(
        upload_to="content/promos/products/", width_field="product_width", height_field="product_height"
    )
    product_width = models.PositiveIntegerField(null=True, editable=False)
    product_height = models.PositiveIntegerField(null=True, editable=False)
    product_alt = models.CharField(max_length=200)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.big_text_1} {self.big_text_2}"


class CategoryTile(TimeStamped):
    """A category's tile on the home page. Name and link come from the category."""

    class Variant(models.TextChoices):
        NAVY = "navy", "Navy"
        GOLD = "gold", "Gold"
        ORANGE = "orange", "Orange"
        MIST = "mist", "Mist"
        GREEN = "green", "Green"

    class Size(models.TextChoices):
        SM = "sm", "Small"
        MD = "md", "Medium"
        LG = "lg", "Large"

    category = models.OneToOneField(Category, on_delete=models.CASCADE, related_name="home_tile")
    tagline = models.CharField(max_length=80, help_text='"iPad & Android"')
    watermark = models.CharField(max_length=20, help_text='Big faded word, "TABLETS"')
    variant = models.CharField(max_length=10, choices=Variant.choices, default=Variant.NAVY)
    size = models.CharField(max_length=2, choices=Size.choices, default=Size.LG)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"Tile: {self.category}"


class CategoryTileImage(ImageModel):
    """A product cut-out on a tile. `layout` tells the frontend where it sits (src/components/CategoryTiles.tsx)."""

    class Layout(models.TextChoices):
        PHONE_BACK = "phone-back", "Phone, behind (tilted left)"
        PHONE_FRONT = "phone-front", "Phone, in front (tilted right)"
        TABLET = "tablet", "Tablet"
        LAPTOP = "laptop", "Laptop"
        TV = "tv", "TV (bottom right)"
        SOUNDBAR = "soundbar", "Soundbar (bottom, desktop only)"
        BUDS = "buds", "Earbuds"
        WOOFER = "woofer", "Speaker (bottom right, desktop only)"

    tile = models.ForeignKey(CategoryTile, on_delete=models.CASCADE, related_name="images")
    image = UploadedImageField(upload_to="content/tiles/", width_field="width", height_field="height")
    width = models.PositiveIntegerField(null=True, editable=False)
    height = models.PositiveIntegerField(null=True, editable=False)
    layout = models.CharField(max_length=30, choices=Layout.choices)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]


class Brand(ImageModel):
    """A logo in the brand strip at the bottom of the home page."""

    image_fields = ("logo",)

    name = models.CharField(max_length=60, unique=True)
    logo = UploadedImageField(upload_to="content/brands/", width_field="logo_width", height_field="logo_height")
    logo_width = models.PositiveIntegerField(null=True, editable=False)
    logo_height = models.PositiveIntegerField(null=True, editable=False)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name


class NewsPost(ImageModel):
    """A "Recent News" card. The home page shows the three newest."""

    date = models.DateField()
    title = models.CharField(max_length=120)
    excerpt = models.CharField(max_length=200)
    background = models.CharField(max_length=7, validators=[hex_colour], help_text="Card colour, e.g. #EAF0F6")
    image = UploadedImageField(upload_to="content/news/", width_field="width", height_field="height")
    width = models.PositiveIntegerField(null=True, editable=False)
    height = models.PositiveIntegerField(null=True, editable=False)
    image_alt = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.title
