"""The catalogue: categories, products (a family, e.g. "Samsung Galaxy S25 Ultra") and the variants
that are actually sold and put in carts (e.g. its 256GB and 512GB versions)."""

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

from apps.core.fields import UploadedImageField
from apps.core.images import reencode_if_new
from apps.core.models import TimeStamped
from apps.merchants.models import Merchant

DEFAULT_WARRANTY = "1-year manufacturer warranty"


class Brand(TimeStamped):
    """A brand sold on Bigstore ("Samsung"). Products and stores keep the brand's name as text (the API's
    product JSON has `brand: "Samsung"`); renaming a brand here renames it on its products and stores too."""

    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=80, unique=True, help_text="The brand's id in /admin; stays when renamed")
    logo = UploadedImageField(
        upload_to="catalog/brands/", width_field="logo_width", height_field="logo_height", blank=True, null=True
    )
    logo_width = models.PositiveIntegerField(null=True, editable=False)
    logo_height = models.PositiveIntegerField(null=True, editable=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        reencode_if_new(self.logo)
        super().save(*args, **kwargs)


class Category(TimeStamped):
    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=80, help_text='"Smartphones"')
    title = models.CharField(max_length=120, help_text='Page heading, "Smartphones & Mobile Phones"')
    description = models.TextField()
    banner = UploadedImageField(upload_to="catalog/banners/", width_field="banner_width", height_field="banner_height")
    banner_width = models.PositiveIntegerField(null=True, editable=False)
    banner_height = models.PositiveIntegerField(null=True, editable=False)
    banner_alt = models.CharField(max_length=300, help_text="Repeats the banner's text (it is baked into the image)")
    all_label = models.CharField(max_length=60, help_text='First filter chip, "All phones"')
    option_label = models.CharField(max_length=40, blank=True, help_text='"Storage", "Screen size", or blank for none')
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        reencode_if_new(self.banner)
        super().save(*args, **kwargs)


class CategoryGroup(TimeStamped):
    """A quick-filter chip on the category page, e.g. "Foldables" (key "fold")."""

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="groups")
    key = models.SlugField(max_length=40)
    label = models.CharField(max_length=60)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [models.UniqueConstraint(fields=["category", "key"], name="unique_group_key_per_category")]

    def __str__(self):
        return f"{self.category}: {self.label}"


class CategoryHeroImage(TimeStamped):
    """Product cut-outs shown in the category header on phones."""

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="hero_images")
    image = UploadedImageField(upload_to="catalog/heroes/", width_field="width", height_field="height")
    width = models.PositiveIntegerField(null=True, editable=False)
    height = models.PositiveIntegerField(null=True, editable=False)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def save(self, *args, **kwargs):
        reencode_if_new(self.image)
        super().save(*args, **kwargs)


class Product(TimeStamped):
    """A product family. What is sold is a ProductVariant."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        HIDDEN = "hidden", "Hidden"
        COMING_SOON = "coming_soon", "Coming soon"

    name = models.CharField(max_length=160, help_text='"Samsung Galaxy S25 Ultra"')
    brand = models.CharField(max_length=60, blank=True, help_text="Blank: no brand")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    merchant = models.ForeignKey(
        Merchant, on_delete=models.PROTECT, related_name="products", null=True, blank=True,
        help_text="The store that sells it. Blank: sold by Bigstore itself",
    )  # fmt: skip
    group_key = models.SlugField(max_length=40, blank=True, help_text="One of the category's group keys")
    specs = models.JSONField(default=list, blank=True, help_text='[{"label": "Display", "value": "6.9\\" AMOLED"}, …]')
    in_the_box = models.JSONField(default=list, blank=True)
    warranty = models.CharField(max_length=120, default=DEFAULT_WARRANTY)
    watermark = models.CharField(max_length=40, blank=True, help_text="Blank: the brand in capitals")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    best_seller = models.BooleanField(default=False, db_index=True)
    related = models.ManyToManyField(
        "ProductVariant", blank=True, related_name="+", help_text='Hand-picked "You May Also Like"'
    )
    sort_order = models.PositiveIntegerField(default=0)
    # Kept by apps/reviews (published reviews only)
    rating = models.FloatField(null=True, editable=False, help_text="Average stars, to one decimal")
    review_count = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if not isinstance(self.specs, list) or not all(
            isinstance(s, dict) and set(s) == {"label", "value"} for s in self.specs
        ):
            raise ValidationError({"specs": 'Use a list of {"label": …, "value": …} rows.'})
        if not isinstance(self.in_the_box, list) or not all(isinstance(s, str) for s in self.in_the_box):
            raise ValidationError({"in_the_box": "Use a list of item names."})
        if self.group_key and self.category_id and not self.category.groups.filter(key=self.group_key).exists():
            raise ValidationError({"group_key": "Use one of the category's group keys."})


class ProductVariant(TimeStamped):
    """What is sold and put in a cart. One product card per listed variant."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    slug = models.SlugField(max_length=120, unique=True)
    sku = models.CharField(max_length=60, unique=True)
    name = models.CharField(max_length=160, help_text='"Samsung Galaxy S25 Ultra 256GB"')
    storage = models.CharField(max_length=20, blank=True, help_text='"256GB", or blank')
    option = models.CharField(
        max_length=20, blank=True, help_text="The category option when it isn't storage, e.g. 55\""
    )
    spec = models.CharField(max_length=160, help_text='Card line, "256GB · 12GB RAM"')
    price = models.PositiveIntegerField(help_text="Kenyan shillings. 0 while coming soon")
    compare_at_price = models.PositiveIntegerField(null=True, blank=True, help_text="Original price when on sale")
    stock = models.PositiveIntegerField(default=0, validators=[MinValueValidator(0)])
    image = UploadedImageField(upload_to="catalog/products/", width_field="image_width", height_field="image_height")
    image_width = models.PositiveIntegerField(null=True, editable=False)
    image_height = models.PositiveIntegerField(null=True, editable=False)
    image_alt = models.CharField(max_length=200)
    listed = models.BooleanField(default=True, help_text="Shown in listings and as a storage option")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(compare_at_price__isnull=True) | Q(compare_at_price__gt=models.F("price")),
                name="compare_at_price_above_price",
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.compare_at_price is not None and self.compare_at_price <= self.price:
            raise ValidationError({"compare_at_price": "The original price must be more than the price."})

    def save(self, *args, **kwargs):
        reencode_if_new(self.image)
        super().save(*args, **kwargs)


class ProductImage(TimeStamped):
    """A gallery photo of a product, shown after the size's own photo on the product page (every size)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="gallery")
    image = UploadedImageField(upload_to="catalog/gallery/", width_field="width", height_field="height")
    width = models.PositiveIntegerField(null=True, editable=False)
    height = models.PositiveIntegerField(null=True, editable=False)
    alt = models.CharField(max_length=200, blank=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.product}: photo {self.sort_order + 1}"

    def save(self, *args, **kwargs):
        reencode_if_new(self.image)
        super().save(*args, **kwargs)


class ProductColour(TimeStamped):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="colours")
    name = models.CharField(max_length=60)
    hex = models.CharField(
        max_length=7, validators=[RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Use a colour like #2B2D31.")]
    )
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.product}: {self.name}"
