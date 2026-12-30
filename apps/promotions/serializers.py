import re

from rest_framework import serializers

from apps.catalog.models import Product, ProductVariant
from apps.core.images import image_asset
from apps.orders.serializers import OrderItemInputSerializer

from .models import Coupon, Deal
from .services import coupon_rows, normalise

CODE = "Use 3 to 24 letters and digits, like KARIBU10."
CODE_TAKEN = "Another coupon already uses this code."
PERCENT = "Enter a percent from 1 to 90."
AMOUNT = "Enter the amount to take off, in Ksh."
KSH = "Enter an amount in Ksh, or leave it empty."
COUNT = "Enter a whole number, or leave it empty."
WHEN = "Choose the date and time."
ENDS_AFTER = "The end must be after the start."
DEAL_NAME = "Name the deal, like Weekend deals."
DEAL_ITEMS = "Add at least one product."
DEAL_PRICE = "The deal price of {name} must be below its price, Ksh{price:,}."
DEAL_TWICE = "{name} is in the deal twice."
DEAL_SOON = "{name} isn't on sale yet, so it can't be in a deal."


def _messages(message: str) -> dict:
    keys = ("required", "blank", "null", "invalid", "min_value", "max_value", "max_length", "max_string_length")
    return dict.fromkeys(keys, message)


# ---- The store ------------------------------------------------------------------------------------------


class CouponCheckSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=60)
    items = OrderItemInputSerializer(many=True, allow_empty=False)


class AppliedCouponSerializer(serializers.Serializer):
    code = serializers.CharField(source="coupon.code")
    kind = serializers.CharField(source="coupon.kind")
    discount = serializers.IntegerField()


# ---- /admin -----------------------------------------------------------------------------------------------


class CouponSerializer(serializers.ModelSerializer):
    code = serializers.CharField(max_length=40, error_messages=_messages(CODE))
    kind = serializers.ChoiceField(choices=Coupon.Kind.choices, default=Coupon.Kind.PERCENT)
    value = serializers.IntegerField(min_value=0, max_value=10_000_000, default=0, error_messages=_messages(AMOUNT))
    max_discount = serializers.IntegerField(min_value=0, max_value=10_000_000, default=0, error_messages=_messages(KSH))
    min_spend = serializers.IntegerField(min_value=0, max_value=100_000_000, default=0, error_messages=_messages(KSH))
    usage_limit = serializers.IntegerField(min_value=0, max_value=1_000_000, default=0, error_messages=_messages(COUNT))
    per_customer = serializers.IntegerField(min_value=0, max_value=1000, default=1, error_messages=_messages(COUNT))
    starts_at = serializers.DateTimeField(allow_null=True, default=None, error_messages={"invalid": WHEN})
    ends_at = serializers.DateTimeField(allow_null=True, default=None, error_messages={"invalid": WHEN})
    state = serializers.CharField(read_only=True)
    uses = serializers.IntegerField(read_only=True, default=0)
    given = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Coupon
        fields = ["id", "code", "kind", "value", "max_discount", "min_spend", "starts_at", "ends_at", "usage_limit",
                  "per_customer", "with_deals", "active", "state", "uses", "given"]  # fmt: skip

    def validate_code(self, value):
        value = normalise(value)
        if not re.fullmatch(r"[A-Z0-9]{3,24}", value):
            raise serializers.ValidationError(CODE)
        others = Coupon.objects.exclude(pk=self.instance.pk) if self.instance else Coupon.objects.all()
        if others.filter(code=value).exists():
            raise serializers.ValidationError(CODE_TAKEN)
        return value

    def validate(self, attrs):
        final = lambda key: attrs[key] if key in attrs else getattr(self.instance, key, None)  # noqa: E731
        kind, value = final("kind"), final("value") or 0
        if kind == Coupon.Kind.PERCENT and not 1 <= value <= 90:
            raise serializers.ValidationError({"value": [PERCENT]})
        if kind == Coupon.Kind.FIXED and value < 1:
            raise serializers.ValidationError({"value": [AMOUNT]})
        if kind == Coupon.Kind.FREE_DELIVERY:
            attrs["value"] = 0
        if kind != Coupon.Kind.PERCENT:
            attrs["max_discount"] = 0
        if final("starts_at") and final("ends_at") and final("ends_at") <= final("starts_at"):
            raise serializers.ValidationError({"ends_at": [ENDS_AFTER]})
        return attrs

    def save(self, **kwargs):
        self.instance = coupon_rows().get(pk=super().save(**kwargs).pk)  # with its uses
        return self.instance


class DealItemInputSerializer(serializers.Serializer):
    variant = serializers.PrimaryKeyRelatedField(
        queryset=ProductVariant.objects.select_related("product"), error_messages=_messages(DEAL_ITEMS)
    )
    price = serializers.IntegerField(min_value=1, error_messages=_messages("Enter the deal price in Ksh."))


class DealInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60, error_messages=_messages(DEAL_NAME))
    starts_at = serializers.DateTimeField(error_messages=_messages(WHEN))
    ends_at = serializers.DateTimeField(error_messages=_messages(WHEN))
    active = serializers.BooleanField(required=False)
    items = DealItemInputSerializer(many=True, allow_empty=False, error_messages={"empty": DEAL_ITEMS})

    def validate_items(self, items):
        seen = set()
        for item in items:
            v = item["variant"]
            if v.pk in seen:
                raise serializers.ValidationError(DEAL_TWICE.format(name=v.name))
            seen.add(v.pk)
            if v.product.status == Product.Status.COMING_SOON:
                raise serializers.ValidationError(DEAL_SOON.format(name=v.name))
            if item["price"] >= v.price:
                raise serializers.ValidationError(DEAL_PRICE.format(name=v.name, price=v.price))
        return items

    def validate(self, attrs):
        start = attrs.get("starts_at") or getattr(self.instance, "starts_at", None)
        end = attrs.get("ends_at") or getattr(self.instance, "ends_at", None)
        if start and end and end <= start:
            raise serializers.ValidationError({"ends_at": [ENDS_AFTER]})
        return attrs


class DealSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()

    class Meta:
        model = Deal
        fields = ["id", "name", "starts_at", "ends_at", "active", "state", "items"]

    def get_items(self, obj) -> list[dict]:
        request = self.context.get("request")
        return [
            {"variant": i.variant_id, "slug": i.variant.slug, "name": i.variant.name, "regular_price": i.variant.price,
             "price": i.price, "stock": i.variant.stock,
             "image": image_asset(i.variant.image, i.variant.image_alt, request, i.variant.image_width,
                                  i.variant.image_height)}
            for i in obj.items.all()
        ]  # fmt: skip
