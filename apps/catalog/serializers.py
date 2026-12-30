"""The frontend's Category, Product and ProductDetail shapes (src/lib/types.ts)."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.core.images import image_asset

from . import services
from .models import Category, ProductVariant


def _image(request, field_file, alt, width, height):
    return image_asset(field_file, alt, request, width, height)


class CategorySerializer(serializers.ModelSerializer):
    banner = serializers.SerializerMethodField()
    hero_images = serializers.SerializerMethodField()
    groups = serializers.SerializerMethodField()
    option_label = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["slug", "name", "title", "description", "banner", "hero_images", "groups", "option_label"]

    def get_banner(self, obj) -> dict:
        return _image(self.context.get("request"), obj.banner, obj.banner_alt, obj.banner_width, obj.banner_height)

    def get_hero_images(self, obj) -> list[dict]:
        request = self.context.get("request")
        return [_image(request, h.image, "", h.width, h.height) for h in obj.hero_images.all()]

    def get_groups(self, obj) -> list[dict]:
        return [{"id": "all", "label": obj.all_label}] + [{"id": g.key, "label": g.label} for g in obj.groups.all()]

    def get_option_label(self, obj) -> str | None:
        return obj.option_label or None


class DealSerializer(serializers.Serializer):
    name = serializers.CharField()
    ends_at = serializers.DateTimeField()
    regular_price = serializers.IntegerField()
    regular_compare_at_price = serializers.IntegerField(allow_null=True)


class ProductSerializer(serializers.ModelSerializer):
    """A product card. `id` is the variant's id: it is what the cart stores."""

    brand = serializers.CharField(source="product.brand")
    price = serializers.SerializerMethodField()
    compare_at_price = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()
    category = serializers.CharField(source="product.category.slug")
    storage = serializers.SerializerMethodField()
    option = serializers.SerializerMethodField()
    group = serializers.SerializerMethodField()
    merchant = serializers.SerializerMethodField()
    coming_soon = serializers.SerializerMethodField()
    in_stock = serializers.SerializerMethodField()
    deal = serializers.SerializerMethodField()
    rating = serializers.FloatField(source="product.rating", allow_null=True)
    review_count = serializers.IntegerField(source="product.review_count")

    class Meta:
        model = ProductVariant
        fields = [
            "id", "slug", "name", "brand", "price", "compare_at_price", "image", "category", "spec",
            "storage", "option", "group", "merchant", "coming_soon", "in_stock", "deal",
            "rating", "review_count",
        ]  # fmt: skip

    def get_price(self, obj) -> int:
        return services.shown_price(obj)[0]

    def get_compare_at_price(self, obj) -> int | None:
        return services.shown_price(obj)[1]

    def get_image(self, obj) -> dict:
        return _image(self.context.get("request"), obj.image, obj.image_alt, obj.image_width, obj.image_height)

    def get_storage(self, obj) -> str | None:
        return obj.storage or None

    def get_option(self, obj) -> str | None:
        return obj.option or None

    def get_group(self, obj) -> str | None:
        return obj.product.group_key or None

    def get_merchant(self, obj) -> str:
        return services.seller(obj)

    def get_coming_soon(self, obj) -> bool:
        return services.is_coming_soon(obj)

    def get_in_stock(self, obj) -> bool:
        return services.in_stock(obj)

    @extend_schema_field(DealSerializer(allow_null=True))
    def get_deal(self, obj):
        deal = services.shown_deal(obj)
        return DealSerializer(deal).data if deal else None


class StorageOptionSerializer(serializers.Serializer):
    label = serializers.CharField()
    price = serializers.IntegerField()
    compare_at_price = serializers.IntegerField(allow_null=True)
    slug = serializers.CharField()
    deal = DealSerializer(allow_null=True)


class SpecRowSerializer(serializers.Serializer):
    label = serializers.CharField()
    value = serializers.CharField()


class ColourSerializer(serializers.Serializer):
    name = serializers.CharField()
    hex = serializers.CharField()


class ProductDetailSerializer(ProductSerializer):
    storage_options = serializers.SerializerMethodField()
    colours = serializers.SerializerMethodField()
    specs = serializers.SerializerMethodField()
    in_the_box = serializers.SerializerMethodField()
    warranty = serializers.CharField(source="product.warranty")
    watermark = serializers.SerializerMethodField()
    related = serializers.SerializerMethodField()
    gallery = serializers.SerializerMethodField()

    class Meta(ProductSerializer.Meta):
        fields = [
            *ProductSerializer.Meta.fields,
            "storage_options", "colours", "specs", "in_the_box", "warranty", "watermark", "related", "gallery",
        ]  # fmt: skip

    @extend_schema_field(StorageOptionSerializer(many=True))
    def get_storage_options(self, obj):
        return StorageOptionSerializer(services.storage_options(obj), many=True).data

    @extend_schema_field(ColourSerializer(many=True))
    def get_colours(self, obj):
        return [{"name": c.name, "hex": c.hex} for c in obj.product.colours.all()]

    @extend_schema_field(SpecRowSerializer(many=True))
    def get_specs(self, obj):
        return services.full_specs(obj)

    def get_in_the_box(self, obj) -> list[str]:
        return services.in_the_box(obj)

    def get_watermark(self, obj) -> str:
        return services.watermark(obj)

    def get_gallery(self, obj) -> list[dict]:
        """More photos of the product, after this size's own photo"""
        request = self.context.get("request")
        return [_image(request, g.image, g.alt or obj.image_alt, g.width, g.height) for g in obj.product.gallery.all()]

    @extend_schema_field(ProductSerializer(many=True))
    def get_related(self, obj):
        return ProductSerializer(services.related(obj), many=True, context=self.context).data
