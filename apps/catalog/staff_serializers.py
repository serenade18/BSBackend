"""/admin catalogue management: what staff send (JSON, or multipart when there's an image) and get back."""

import json

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.adminapi import services as admin_rules
from apps.adminapi.serializers import AdminProductSerializer
from apps.core import images
from apps.merchants.models import Merchant

from .models import Brand, Category, Product

COLOUR = "Use a colour like #2B2D31."


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message, "max_length": message}


def _text(message: str, max_length: int, **kwargs):
    return serializers.CharField(max_length=max_length, error_messages=_messages(message), **kwargs)


class UploadField(serializers.ImageField):
    """PNG, JPG or WebP under 5 MB (checked from the bytes)."""

    def __init__(self, missing: str, **kwargs):
        wrong = images.WRONG_TYPE
        msgs = {"required": missing, "null": missing, "invalid_image": wrong, "invalid": wrong, "empty": wrong}
        super().__init__(error_messages=msgs, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        try:
            images.validate_image(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return value


class JSONListField(serializers.ListField):
    """A list sent as JSON, or as a JSON string in a multipart form."""

    def get_value(self, dictionary):
        if hasattr(dictionary, "getlist") and self.field_name in dictionary:
            return dictionary.get(self.field_name)  # multipart: one field holding JSON
        return super().get_value(dictionary)

    def to_internal_value(self, data):
        if isinstance(data, str):
            try:
                data = json.loads(data or "[]")
            except ValueError:
                self.fail("not_a_list", input_type="text")
        return super().to_internal_value(data)


class _Row(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError(self.error_messages_row)
        return super().to_internal_value(data)


class SpecRow(_Row):
    error_messages_row = "Each spec needs a label and a value."
    label = _text("Each spec needs a label and a value.", 60)
    value = _text("Each spec needs a label and a value.", 300)


class ColourRow(_Row):
    error_messages_row = "Each colour needs a name and a colour like #2B2D31."
    name = _text("Each colour needs a name.", 60)
    hex = serializers.RegexField(r"^#[0-9A-Fa-f]{6}$", error_messages=_messages(COLOUR))


class GroupRow(_Row):
    error_messages_row = "Give every quick filter a name, like Foldables."
    key = serializers.CharField(max_length=40, required=False, allow_blank=True)
    label = _text("Give every quick filter a name, like Foldables.", 60)


# ---- Brands ---------------------------------------------------------------------------------------------


class AdminBrandSerializer(serializers.Serializer):
    """A brand row: `id` is the slug (stays when renamed)."""

    id = serializers.CharField(source="brand.slug")
    name = serializers.CharField(source="brand.name")
    logo = serializers.SerializerMethodField()
    products = serializers.IntegerField()
    live = serializers.IntegerField()
    merchants = serializers.ListField(child=serializers.CharField())

    def get_logo(self, row) -> dict | None:
        b = row["brand"]
        return images.image_asset(b.logo, b.name, self.context.get("request"), b.logo_width, b.logo_height)


class CatalogBrandInputSerializer(serializers.Serializer):
    name = _text("Enter the brand name, like Samsung.", 60)
    logo = UploadField("Upload the brand's logo.", required=False)
    remove_logo = serializers.BooleanField(required=False)

    def validate_name(self, value):
        return value.strip()


# ---- Categories -----------------------------------------------------------------------------------------


class AdminCategorySerializer(serializers.ModelSerializer):
    """Everything the category form edits, plus product counts."""

    id = serializers.CharField(source="slug")
    banner = serializers.SerializerMethodField()
    groups = serializers.SerializerMethodField()
    hero_images = serializers.SerializerMethodField()
    products = serializers.SerializerMethodField()
    live = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["id", "slug", "name", "title", "description", "banner", "banner_alt", "all_label", "option_label",
                  "groups", "hero_images", "sort_order", "products", "live"]  # fmt: skip

    def get_banner(self, obj) -> dict | None:
        return images.image_asset(
            obj.banner, obj.banner_alt, self.context.get("request"), obj.banner_width, obj.banner_height
        )

    def get_groups(self, obj) -> list[dict]:
        return [{"key": g.key, "label": g.label} for g in obj.groups.all()]

    def get_hero_images(self, obj) -> list[dict]:
        request = self.context.get("request")
        return [
            {**images.image_asset(h.image, "", request, h.width, h.height), "id": h.id} for h in obj.hero_images.all()
        ]

    def get_products(self, obj) -> int:
        return getattr(obj, "n_products", 0)

    def get_live(self, obj) -> int:
        return getattr(obj, "n_live", 0)


class CategoryInputSerializer(serializers.Serializer):
    """Create (name, title, description, banner, bannerAlt, allLabel required) or update (any). `groups` is the
    whole list of quick filters in order ([{key?, label}]; JSON text in a multipart form)."""

    slug = serializers.SlugField(
        max_length=80, required=False, allow_blank=True,
        error_messages=_messages("Use lowercase letters, numbers and dashes, like smart-watches."),
    )  # fmt: skip
    name = _text("Enter the category name, like Smartphones.", 80)
    title = _text("Enter the page heading, like Smartphones & Mobile Phones.", 120)
    description = _text("Enter a sentence or two about the category.", 2000)
    banner = UploadField("Upload the category banner.")
    banner_alt = _text("Type the text that's on the banner, for screen readers.", 300)
    all_label = _text('Enter the first quick filter, like "All phones".', 60)
    option_label = serializers.CharField(max_length=40, required=False, allow_blank=True)
    groups = JSONListField(child=GroupRow(), required=False, allow_empty=True)

    def validate(self, attrs):
        return {k: v.strip() if isinstance(v, str) else v for k, v in attrs.items()}


# ---- Products -------------------------------------------------------------------------------------------


class AdminProductDetailSerializer(AdminProductSerializer):
    """The product row plus everything the full edit form shows."""

    product_name = serializers.CharField(source="product.name")
    brand_id = serializers.SerializerMethodField()
    merchant_id = serializers.SerializerMethodField()
    group = serializers.CharField(source="product.group_key")
    best_seller = serializers.BooleanField(source="product.best_seller")
    warranty = serializers.CharField(source="product.warranty")
    watermark = serializers.CharField(source="product.watermark")
    specs = serializers.JSONField(source="product.specs")
    in_the_box = serializers.JSONField(source="product.in_the_box")
    colours = serializers.SerializerMethodField()
    sizes = serializers.SerializerMethodField()
    gallery = serializers.SerializerMethodField()

    class Meta(AdminProductSerializer.Meta):
        fields = [*AdminProductSerializer.Meta.fields, "product_name", "brand_id", "merchant_id", "group",
                  "best_seller", "warranty", "watermark", "specs", "in_the_box", "colours", "sku", "storage",
                  "option", "listed", "sizes", "gallery"]  # fmt: skip
        read_only_fields = fields

    def get_merchant_id(self, obj) -> str | None:
        return obj.product.merchant.slug if obj.product.merchant_id else None

    def get_gallery(self, obj) -> list[dict]:
        request = self.context.get("request")
        return [
            {"id": g.id, "alt": g.alt, "image": images.image_asset(g.image, g.alt, request, g.width, g.height)}
            for g in obj.product.gallery.all()
        ]

    def get_brand_id(self, obj) -> str | None:
        brand = Brand.objects.filter(name__iexact=obj.product.brand).first()
        return brand.slug if brand else None

    def get_colours(self, obj) -> list[dict]:
        return [{"name": c.name, "hex": c.hex} for c in obj.product.colours.all()]

    def get_sizes(self, obj) -> list[dict]:
        """Every size of this product (this one included), for switching between them."""
        return [
            {"slug": v.slug, "label": v.storage or v.option or "Standard", "price": v.price, "stock": v.stock,
             "listed": v.listed}
            for v in obj.product.variants.order_by("sort_order", "id")
        ]  # fmt: skip


def _spec_field():
    return _text(admin_rules.SPEC, 160)


def _price_field():
    msgs = {**_messages(admin_rules.PRICE), "min_value": admin_rules.PRICE, "max_value": admin_rules.PRICE}
    return serializers.IntegerField(min_value=0, max_value=100_000_000, error_messages=msgs)


def _compare_field():
    m = admin_rules.ORIGINAL_PRICE
    return serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=100_000_000,
        error_messages={"invalid": m, "min_value": m, "max_value": m},
    )  # fmt: skip


def _stock_field():
    msgs = {**_messages(admin_rules.STOCK), "min_value": admin_rules.STOCK, "max_value": admin_rules.STOCK}
    return serializers.IntegerField(min_value=0, max_value=1_000_000, error_messages=msgs)


MAX_GALLERY = 12


class GalleryRow(serializers.Serializer):
    """One gallery photo in the order sent: {id, alt} keeps a saved one, {alt} (no id) takes the next new file."""

    id = serializers.IntegerField(required=False)
    alt = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


def gallery_files(request) -> list:
    """The new gallery photos of a multipart form, each checked like any upload (PNG, JPG or WebP under 5 MB)."""
    files = request.FILES.getlist("gallery_files") or request.FILES.getlist("galleryFiles")
    field = UploadField("Upload a photo.")
    out = []
    for f in files:
        try:
            out.append(field.run_validation(f))
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"gallery": [f"{f.name}: {' '.join(map(str, exc.detail))}"]}) from exc
    return out


def _by_slug(model, message, **kwargs):
    return serializers.SlugRelatedField(
        slug_field="slug", queryset=model.objects.all(),
        error_messages={**_messages(message), "does_not_exist": message}, **kwargs,
    )  # fmt: skip


class ProductDetailsSerializer(serializers.Serializer):
    """The fields the full form adds to the basic edit (adminapi ProductEditSerializer). Family fields apply to every
    size of the product. Lists are JSON (JSON text in a multipart form)."""

    product_name = _text('Enter the product name without the size, like "Samsung Galaxy S25 Ultra".', 160)
    brand = _by_slug(Brand, "Choose a brand, or leave it empty.", required=False, allow_null=True)
    category = _by_slug(Category, "Choose a category.")
    merchant = _by_slug(Merchant, "Choose a store, or leave it empty.", required=False, allow_null=True)
    group = serializers.CharField(max_length=40, required=False, allow_blank=True)
    best_seller = serializers.BooleanField(required=False)
    warranty = _text("Enter the warranty, like 1-year manufacturer warranty.", 120)
    watermark = serializers.CharField(max_length=40, required=False, allow_blank=True)
    specs = JSONListField(child=SpecRow(), required=False, allow_empty=True)
    in_the_box = JSONListField(child=_text("Each item in the box needs a name.", 120), required=False, allow_empty=True)
    colours = JSONListField(child=ColourRow(), required=False, allow_empty=True)
    slug = serializers.SlugField(
        max_length=120, error_messages=_messages("Use lowercase letters, numbers and dashes, like galaxy-s25-256.")
    )
    sku = _text("Enter the SKU, like SM-S938B-256.", 60)
    storage = serializers.CharField(max_length=20, required=False, allow_blank=True)
    option = serializers.CharField(max_length=20, required=False, allow_blank=True)
    image = UploadField("Upload a product photo.")
    image_alt = _text("Describe the photo, like Samsung Galaxy S25 Ultra in Titanium Black.", 200)
    listed = serializers.BooleanField(required=False)
    gallery = JSONListField(child=GalleryRow(), required=False, allow_empty=True, max_length=MAX_GALLERY)

    def validate(self, attrs):
        return {k: v.strip() if isinstance(v, str) else v for k, v in attrs.items()}


class ProductCreateSerializer(ProductDetailsSerializer):
    """A new product and its first size. Required: productName, brand, category, merchant, spec, price, stock,
    image, imageAlt. The web address and SKU come from the name when left out."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for optional in ("slug", "sku", "warranty"):
            self.fields[optional].required = False
        self.fields["slug"].allow_blank = self.fields["sku"].allow_blank = True

    spec = _spec_field()
    price = _price_field()
    compare_at_price = _compare_field()
    stock = _stock_field()
    listed = serializers.BooleanField(default=True)  # a multipart form leaves an unticked box out entirely
    status = serializers.ChoiceField(
        choices=Product.Status.values, required=False,
        error_messages={"invalid_choice": "Choose active, hidden or coming soon."},
    )  # fmt: skip


class SizeCreateSerializer(serializers.Serializer):
    """Another size of a product: storage or option, spec, price, stock; photo optional (copies this size's)."""

    slug = serializers.SlugField(max_length=120, required=False, allow_blank=True)
    sku = serializers.CharField(max_length=60, required=False, allow_blank=True)
    storage = serializers.CharField(max_length=20, required=False, allow_blank=True)
    option = serializers.CharField(max_length=20, required=False, allow_blank=True)
    spec = _spec_field()
    price = _price_field()
    compare_at_price = _compare_field()
    stock = _stock_field()
    image = UploadField("Upload a product photo.", required=False)
    image_alt = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate(self, attrs):
        attrs = {k: v.strip() if isinstance(v, str) else v for k, v in attrs.items()}
        if not attrs.get("storage") and not attrs.get("option"):
            raise serializers.ValidationError({"storage": ["Enter the size that makes it different, like 512GB."]})
        return attrs


# ---- Bulk delete ----------------------------------------------------------------------------------------


class BulkDeleteSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(), allow_empty=False, max_length=100)


class _NotDeletedSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    error = serializers.CharField()


class BulkDeletedSerializer(serializers.Serializer):
    deleted = serializers.ListField(child=serializers.CharField())
    failed = _NotDeletedSerializer(many=True)
