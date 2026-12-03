from rest_framework import serializers

from .models import CartItem

LINES = "Send the cart as a list of lines."


class CartLineSerializer(serializers.ModelSerializer):
    """The frontend's CartLine: {key, productId, variant, qty}."""

    key = serializers.CharField(read_only=True)
    product_id = serializers.IntegerField(source="variant_id", read_only=True)
    variant = serializers.CharField(source="variant_label", read_only=True)

    class Meta:
        model = CartItem
        fields = ["key", "product_id", "variant", "qty"]


class CartLineInputSerializer(serializers.Serializer):
    """One line sent by the browser. `key` is accepted and ignored (it is derived). Quantities above 5
    are capped rather than refused, like the frontend's cart."""

    key = serializers.CharField(required=False, allow_blank=True)
    product_id = serializers.IntegerField(min_value=1)
    variant = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=120, default="")
    qty = serializers.IntegerField(min_value=1, max_value=1000)


class CartInputSerializer(serializers.ListSerializer):
    child = CartLineInputSerializer()
    max_length = 100
    default_error_messages = {"not_a_list": LINES, "max_length": "A cart can have at most 100 lines."}
