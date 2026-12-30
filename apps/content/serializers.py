"""The frontend's home page shapes (src/lib/types.ts: HeroSlide, PromoBanner, CategoryTile, Brand, NewsPost)."""

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.catalog.models import Category
from apps.catalog.serializers import ProductSerializer
from apps.catalog.staff_serializers import JSONListField
from apps.core import images
from apps.core.images import image_asset

from .models import Brand, CategoryTile, CategoryTileImage, HeroSlide, NewsPost, PromoBanner, hex_colour


class _ImageMixin:
    def asset(self, field_file, alt, width, height):
        return image_asset(field_file, alt, self.context.get("request"), width, height)


class HeroSlideSerializer(_ImageMixin, serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = HeroSlide
        fields = ["id", "title", "href", "image"]

    def get_image(self, obj) -> dict:
        return self.asset(obj.image, obj.image_alt, obj.width, obj.height)


class PromoBannerSerializer(_ImageMixin, serializers.ModelSerializer):
    banner = serializers.SerializerMethodField()
    big_text = serializers.SerializerMethodField()
    product = serializers.SerializerMethodField()

    class Meta:
        model = PromoBanner
        fields = [
            "id", "variant", "href", "banner", "kicker", "big_text", "footnote", "title", "heading", "body",
            "cta_label", "product", "home_position", "categories",
        ]  # fmt: skip

    categories = serializers.SlugRelatedField(slug_field="slug", many=True, read_only=True)

    def get_banner(self, obj) -> dict:
        return self.asset(obj.banner, obj.banner_alt, obj.banner_width, obj.banner_height)

    def get_big_text(self, obj) -> list[str]:
        return [obj.big_text_1, obj.big_text_2]

    def get_product(self, obj) -> dict:
        return self.asset(obj.product, obj.product_alt, obj.product_width, obj.product_height)


class CategoryTileSerializer(_ImageMixin, serializers.ModelSerializer):
    slug = serializers.CharField(source="category.slug")
    name = serializers.CharField(source="category.name")
    images = serializers.SerializerMethodField()

    class Meta:
        model = CategoryTile
        fields = ["id", "slug", "name", "tagline", "watermark", "variant", "size", "images"]

    def get_images(self, obj) -> list[dict]:
        return [{**self.asset(i.image, "", i.width, i.height), "layout": i.layout} for i in obj.images.all()]


class BrandSerializer(_ImageMixin, serializers.ModelSerializer):
    logo = serializers.SerializerMethodField()

    class Meta:
        model = Brand
        fields = ["id", "name", "logo"]

    def get_logo(self, obj) -> dict:
        return self.asset(obj.logo, obj.name, obj.logo_width, obj.logo_height)


class NewsPostSerializer(_ImageMixin, serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = NewsPost
        fields = ["id", "slug", "date", "title", "excerpt", "background", "image"]

    def get_image(self, obj) -> dict:
        return self.asset(obj.image, obj.image_alt, obj.width, obj.height)


class NewsPostDetailSerializer(NewsPostSerializer):
    """A news post's own page: the card's fields plus the text."""

    class Meta(NewsPostSerializer.Meta):
        fields = [*NewsPostSerializer.Meta.fields, "body"]


class NewsPostAdminSerializer(NewsPostSerializer):
    class Meta(NewsPostSerializer.Meta):
        fields = [*NewsPostSerializer.Meta.fields, "body", "published", "image_alt"]


class HomeSerializer(serializers.Serializer):
    hero_slides = HeroSlideSerializer(many=True)
    promo_banners = PromoBannerSerializer(many=True)
    category_tiles = CategoryTileSerializer(many=True)
    deals = ProductSerializer(many=True)
    best_sellers = ProductSerializer(many=True)
    brands = BrandSerializer(many=True)
    news_posts = NewsPostSerializer(many=True)


# ---- /admin: staff edits --------------------------------------------------------------------------------

ENTER_TITLE = "Enter a short name for the slide, like Galaxy Z Fold8."
ENTER_LINK = "Enter where the banner links to, like /product/galaxy-z-fold8."
BAD_LINK = "Use a page on Bigstore, like /product/galaxy-z-fold8, a full https:// address, or # for no link."
ENTER_IMAGE_ALT = "Type the text that's on the banner, for screen readers."
UPLOAD_BANNER = "Upload the banner image."
# The home page slider shows banners at 16:9 (cropping anything else) up to about 1370px wide, 2x on sharp screens
HERO_MIN_SIZE = (1920, 1080)
HERO_RATIO_SLACK = 0.02  # 2%: 1920 x 1080, 3200 x 1800 and 2732 x 1536 all pass
# Promo banners show at their own shape up to 1350px wide; phones show the cut-out up to 230px high
PROMO_MIN_WIDTH = 1350
PROMO_RATIO = (2.0, 2.6)  # width / height: 2700 x 1136 to 2700 x 1190 today
CUTOUT_MIN_SIDE = 500
UPLOAD_CUTOUT = "Upload the product cut-out for phones."
ENTER_PRODUCT_ALT = "Describe the product in the cut-out, like TCL C645 QLED TV."
CHOOSE_VARIANT = "Choose orange or navy."
CHOOSE_HOME_POSITION = "Choose where it shows on the home page."
CHOOSE_PAGES = "Choose categories from the list."
PROMO_TEXT = {
    "kicker": "Enter the small line above the big words, like 4K QLED · Google TV.",
    "big_text_1": "Enter the first big word, like BIG.",
    "big_text_2": "Enter the second big word, like SCREEN.",
    "footnote": "Enter the line under the big words, like 1-year warranty.",
    "title": 'Enter the product name, like TCL 55C645 55".',
    "heading": "Enter the heading, like Ksh62,700.",
    "body": "Enter a sentence about the offer.",
    "cta_label": "Enter the button text, like Shop.",
}


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message, "max_length": message}


def _text(message: str, max_length: int, **kwargs):
    return serializers.CharField(max_length=max_length, error_messages=_messages(message), **kwargs)


class _UploadField(serializers.ImageField):
    """PNG, JPG or WebP under 5 MB (checked from the bytes), with our messages."""

    def __init__(self, missing: str, **kwargs):
        wrong = images.WRONG_TYPE
        super().__init__(
            error_messages={"required": missing, "null": missing, "invalid_image": wrong, "invalid": wrong,
                            "empty": wrong},
            **kwargs,
        )  # fmt: skip

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        try:
            images.validate_image(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return value


def _check_link(value: str) -> str:
    value = value.strip()
    allowed = value == "#" or (value.startswith("/") and not value.startswith("//")) or value.startswith("https://")
    if allowed and not any(c.isspace() for c in value):
        return value
    raise serializers.ValidationError(BAD_LINK)


class HeroSlideAdminSerializer(HeroSlideSerializer):
    class Meta(HeroSlideSerializer.Meta):
        fields = [*HeroSlideSerializer.Meta.fields, "active", "sort_order"]


class HeroSlideInputSerializer(serializers.Serializer):
    """Create (title, href, image, imageAlt required) or update (any field). Multipart for the image."""

    title = _text(ENTER_TITLE, 80)
    href = _text(ENTER_LINK, 300)
    image = _UploadField(UPLOAD_BANNER)
    image_alt = _text(ENTER_IMAGE_ALT, 300)
    active = serializers.BooleanField(default=True)  # multipart forms leave unticked boxes out

    def validate_title(self, value):
        return value.strip()

    def validate_href(self, value):
        return _check_link(value)

    def validate_image(self, value):
        width, height = images.pixel_size(value)
        min_w, min_h = HERO_MIN_SIZE
        wide = abs(width / height - 16 / 9) <= 16 / 9 * HERO_RATIO_SLACK
        if not wide or width < min_w or height < min_h:
            raise serializers.ValidationError(
                f"Use a 16:9 banner at least {min_w} × {min_h} pixels. This one is {width} × {height}."  # noqa: RUF001
            )
        return value


class PromoBannerAdminSerializer(PromoBannerSerializer):
    class Meta(PromoBannerSerializer.Meta):
        fields = [*PromoBannerSerializer.Meta.fields, "active", "sort_order"]


class PromoBannerInputSerializer(serializers.Serializer):
    """Create (everything required) or update (any field). Multipart for the two images."""

    variant = serializers.ChoiceField(
        choices=PromoBanner.Variant.values,
        error_messages={**_messages(CHOOSE_VARIANT), "invalid_choice": CHOOSE_VARIANT},
    )
    href = _text(ENTER_LINK, 300)
    banner = _UploadField(UPLOAD_BANNER)
    banner_alt = _text(ENTER_IMAGE_ALT, 300)
    kicker = _text(PROMO_TEXT["kicker"], 60)
    big_text_1 = _text(PROMO_TEXT["big_text_1"], 20)
    big_text_2 = _text(PROMO_TEXT["big_text_2"], 20)
    footnote = _text(PROMO_TEXT["footnote"], 80)
    title = _text(PROMO_TEXT["title"], 80)
    heading = _text(PROMO_TEXT["heading"], 80)
    body = _text(PROMO_TEXT["body"], 200)
    cta_label = _text(PROMO_TEXT["cta_label"], 30)
    product = _UploadField(UPLOAD_CUTOUT)
    product_alt = _text(ENTER_PRODUCT_ALT, 200)
    active = serializers.BooleanField(required=False, default=True)
    home_position = serializers.ChoiceField(
        choices=PromoBanner.HomePosition.values,
        required=False,
        error_messages={**_messages(CHOOSE_HOME_POSITION), "invalid_choice": CHOOSE_HOME_POSITION},
    )
    categories = JSONListField(
        child=serializers.CharField(), required=False, allow_empty=True, error_messages={"not_a_list": CHOOSE_PAGES}
    )

    def validate_categories(self, value):
        found = list(Category.objects.filter(slug__in=value))
        if len(found) != len(set(value)):
            raise serializers.ValidationError(CHOOSE_PAGES)
        return found

    def validate_href(self, value):
        return _check_link(value)

    def validate_banner(self, value):
        width, height = images.pixel_size(value)
        low, high = PROMO_RATIO
        if width < PROMO_MIN_WIDTH or not low <= width / height <= high:
            raise serializers.ValidationError(
                f"Use a wide banner at least {PROMO_MIN_WIDTH} pixels across, 2 to 2.6 times as wide as it is high,"
                f" like 2700 × 1150. This one is {width} × {height}."  # noqa: RUF001
            )
        return value

    def validate_product(self, value):
        width, height = images.pixel_size(value)
        if max(width, height) < CUTOUT_MIN_SIDE:
            raise serializers.ValidationError(
                f"Use a cut-out at least {CUTOUT_MIN_SIDE} pixels on its longest side. This one is {width} × {height}."  # noqa: RUF001
            )
        return value

    def validate(self, attrs):
        return {k: v.strip() if isinstance(v, str) and k != "href" else v for k, v in attrs.items()}


class ReorderSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.IntegerField(), allow_empty=True,
        error_messages={"required": "Send the ids in the new order.", "not_a_list": "Send the ids in the new order."},
    )  # fmt: skip


# ---- /admin: category tiles, brand strip, news posts ----------------------------------------------------

CHOOSE_CATEGORY = "Choose a category."
CHOOSE_TILE_VARIANT = "Choose navy, gold, orange, mist or green."
CHOOSE_SIZE = "Choose small, medium or large."
CHOOSE_LAYOUT = "Choose where the cut-out sits on the tile."
UPLOAD_CUTOUT_IMAGE = "Upload the product cut-out."
UPLOAD_LOGO = "Upload the brand's logo."
UPLOAD_NEWS_IMAGE = "Upload the picture for the card."


def _choice(choices, message):
    return serializers.ChoiceField(choices=choices, error_messages={**_messages(message), "invalid_choice": message})


class CategoryTileAdminSerializer(CategoryTileSerializer):
    images = serializers.SerializerMethodField()

    class Meta(CategoryTileSerializer.Meta):
        fields = [*CategoryTileSerializer.Meta.fields, "sort_order"]

    def get_images(self, obj) -> list[dict]:
        return [
            {**self.asset(i.image, "", i.width, i.height), "id": i.id, "layout": i.layout} for i in obj.images.all()
        ]


class CategoryTileInputSerializer(serializers.Serializer):
    """Create (category, tagline, watermark required) or update (any field but the category)."""

    category = serializers.SlugRelatedField(
        slug_field="slug",
        queryset=Category.objects.all(),
        error_messages={**_messages(CHOOSE_CATEGORY), "does_not_exist": CHOOSE_CATEGORY},
    )
    tagline = _text("Enter a short line above the name, like iPad & Android.", 80)
    watermark = _text("Enter the big faded word, like TABLETS.", 20)
    variant = _choice(CategoryTile.Variant.values, CHOOSE_TILE_VARIANT)
    size = _choice(CategoryTile.Size.values, CHOOSE_SIZE)

    def validate(self, attrs):
        if self.partial:
            attrs.pop("category", None)  # a tile stays with its category
        return {k: v.strip() if isinstance(v, str) else v for k, v in attrs.items()}


class TileImageInputSerializer(serializers.Serializer):
    image = _UploadField(UPLOAD_CUTOUT_IMAGE)
    layout = _choice(CategoryTileImage.Layout.values, CHOOSE_LAYOUT)


class TileImageAdminSerializer(_ImageMixin, serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = CategoryTileImage
        fields = ["id", "layout", "image"]

    def get_image(self, obj) -> dict:
        return self.asset(obj.image, "", obj.width, obj.height)


class BrandAdminSerializer(BrandSerializer):
    class Meta(BrandSerializer.Meta):
        fields = [*BrandSerializer.Meta.fields, "sort_order"]


class BrandInputSerializer(serializers.Serializer):
    name = _text("Enter the brand name, like Samsung.", 60)
    logo = _UploadField(UPLOAD_LOGO)

    def validate_name(self, value):
        return value.strip()


class NewsPostInputSerializer(serializers.Serializer):
    date = serializers.DateField(
        error_messages={**_messages("Enter the date, like 2026-11-24."), "invalid": "Enter the date, like 2026-11-24."}
    )
    title = _text("Enter the title, like QLED or LED: Which Smart TV?", 120)
    excerpt = _text("Enter a sentence about the post.", 200)
    slug = serializers.SlugField(
        max_length=80, required=False, allow_blank=True,
        error_messages=_messages("Use lowercase letters, numbers and dashes, like qled-or-led."),
    )  # fmt: skip
    body = serializers.CharField(required=False, allow_blank=True, max_length=50000, trim_whitespace=False)
    published = serializers.BooleanField(default=True)  # a multipart form leaves out an unticked box
    background = _text("Use a colour like #101C35.", 7)
    image = _UploadField(UPLOAD_NEWS_IMAGE)
    image_alt = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate_background(self, value):
        try:
            hex_colour(value.strip())
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return value.strip().upper()

    def validate(self, attrs):
        return {k: v.strip() if isinstance(v, str) else v for k, v in attrs.items()}
