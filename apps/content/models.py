"""Home page content: hero slides, promo banners, category tiles, brand logos and news posts.

Shapes follow the frontend's src/lib/types.ts (HeroSlide, PromoBanner, CategoryTile, Brand, NewsPost).
"""

from django.core.validators import RegexValidator
from django.db import models
from django.utils.text import slugify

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

    `home_position` says where it shows on the home page (several in one place stack in `sort_order`), and
    `categories` lists the category pages that end with it (a category ends with at most one banner).

    Tablet and desktop show the finished `banner` image; phones get a stacked version built from the copy
    and the `product` cut-out, since the image's small text would be unreadable at that width.
    """

    class Variant(models.TextChoices):
        ORANGE = "orange", "Orange"
        NAVY = "navy", "Navy"

    class HomePosition(models.TextChoices):
        AFTER_CATEGORIES = "after_categories", "Below the categories"
        AFTER_BEST_SELLERS = "after_best_sellers", "Below best sellers"
        AFTER_NEWS = "after_news", "Below the news"
        NONE = "none", "Not on the home page"

    image_fields = ("banner", "product")

    active = models.BooleanField(default=True, db_index=True, help_text="Hidden everywhere when off")
    home_position = models.CharField(max_length=20, choices=HomePosition.choices, default=HomePosition.NONE)
    categories = models.ManyToManyField(
        Category, blank=True, related_name="promo_banners", help_text="Category pages that end with this banner"
    )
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
    """A news post: its card on the home page (the three newest published) and its own page at /news/{slug}.

    `body` is plain text, written like an information page's (see SitePage): blank lines separate paragraphs,
    "## " starts a heading, "- " a list item and **double stars** make bold text.
    """

    date = models.DateField()
    title = models.CharField(max_length=120)
    slug = models.SlugField(
        max_length=80, unique=True, blank=True, help_text="The web address: /news/{slug}. Blank: from the title"
    )
    excerpt = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    published = models.BooleanField(default=True, db_index=True, help_text="Drafts aren't shown on the store")
    background = models.CharField(max_length=7, validators=[hex_colour], help_text="Card colour, e.g. #EAF0F6")
    image = UploadedImageField(upload_to="content/news/", width_field="width", height_field="height")
    width = models.PositiveIntegerField(null=True, editable=False)
    height = models.PositiveIntegerField(null=True, editable=False)
    image_alt = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:  # made from the title, kept free of other posts' addresses
            base = slugify(self.title)[:70].strip("-") or "post"
            others = NewsPost.objects.exclude(pk=self.pk)
            slug, n = base, 2
            while others.filter(slug=slug).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)


# ---- Information pages and site details ----------------------------------------------------------------

# Store routes a page's web address (/{slug}) must not hide
RESERVED_PAGE_SLUGS = {
    "account", "admin", "api", "cart", "category", "checkout", "forgot-password", "login", "product", "register",
    "reset-password", "search", "shop", "track-order", "deals", "images", "media", "static",
    "_next", "news",
}  # fmt: skip


class SitePage(TimeStamped):
    """An information page at /{slug}: About, Returns, Terms & Conditions, Privacy Policy…

    `body` is plain text: blank lines separate paragraphs, "## " starts a heading, "- " a list item and
    **double stars** make bold text. The storefront renders it without HTML, so nothing typed here can run.
    """

    class Footer(models.TextChoices):
        LINKS = "links", "Quick Links column"
        LEGAL = "legal", "Bottom bar (legal)"
        NONE = "none", "Not in the footer"

    image_fields: tuple[str, ...] = ()  # no images (content.services.delete_item)

    slug = models.SlugField(max_length=60, unique=True, help_text="The web address: /about")
    title = models.CharField(max_length=80)
    summary = models.CharField(max_length=200, blank=True, help_text="For search engines and link previews")
    body = models.TextField()
    footer = models.CharField(max_length=5, choices=Footer.choices, default=Footer.LINKS)
    published = models.BooleanField(default=False, db_index=True, help_text="Drafts aren't shown on the store")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.title


class SiteSettings(TimeStamped):
    """The shop's contact details and shared text (one row). Shown in the footer and on product pages."""

    tagline = models.CharField(max_length=160, blank=True, help_text="Under the logo in the footer")
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    whatsapp = models.CharField(max_length=30, blank=True)
    address = models.CharField(max_length=200, blank=True)
    opening_hours = models.CharField(max_length=200, blank=True, help_text='e.g. "Mon–Sat 8am–8pm"')
    instagram_url = models.URLField(blank=True)
    facebook_url = models.URLField(blank=True)
    x_url = models.URLField(blank=True)
    tiktok_url = models.URLField(blank=True)
    warranty_text = models.TextField(blank=True, help_text="The Warranty tab on every product page, after the warranty")

    class Meta:
        verbose_name_plural = "site settings"

    def __str__(self):
        return "Site settings"

    @classmethod
    def load(cls) -> "SiteSettings":
        return cls.objects.get_or_create(pk=1)[0]
