from rest_framework import serializers

from apps.core.kenya import COUNTIES

from .models import DeliveryRate
from .services import CHOOSE_COUNTY

CHOOSE_METHOD = "Choose delivery or pickup."
ENTER_FEE = "Enter a fee in Ksh (0 for free)."
ENTER_AMOUNT = "Enter an amount in Ksh, or 0 for never."
ENTER_ETA = "Enter a delivery time, like 1–2 business days."
MAX_QTY = 5


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message}


class DeliveryRatesSerializer(serializers.ModelSerializer):
    """GET /api/settings/delivery/ and /api/admin/settings/delivery/ (PUT: every field)."""

    nairobi_fee = serializers.IntegerField(min_value=0, max_value=1_000_000, error_messages={
        **_messages(ENTER_FEE), "min_value": ENTER_FEE, "max_value": ENTER_FEE})  # fmt: skip
    other_fee = serializers.IntegerField(min_value=0, max_value=1_000_000, error_messages={
        **_messages(ENTER_FEE), "min_value": ENTER_FEE, "max_value": ENTER_FEE})  # fmt: skip
    free_over = serializers.IntegerField(min_value=0, max_value=100_000_000, error_messages={
        **_messages(ENTER_AMOUNT), "min_value": ENTER_AMOUNT, "max_value": ENTER_AMOUNT})  # fmt: skip
    nairobi_eta = serializers.CharField(max_length=60, error_messages=_messages(ENTER_ETA))
    other_eta = serializers.CharField(max_length=60, error_messages=_messages(ENTER_ETA))
    pickup_eta = serializers.CharField(max_length=60, error_messages=_messages(ENTER_ETA))

    class Meta:
        model = DeliveryRate
        fields = ["nairobi_fee", "nairobi_eta", "other_fee", "other_eta", "pickup_eta", "free_over"]


class QuoteItemSerializer(serializers.Serializer):
    product_id = serializers.IntegerField(min_value=1)
    qty = serializers.IntegerField(min_value=1, max_value=MAX_QTY)


class QuoteRequestSerializer(serializers.Serializer):
    method = serializers.ChoiceField(
        choices=["delivery", "pickup"], error_messages={**_messages(CHOOSE_METHOD), "invalid_choice": CHOOSE_METHOD}
    )
    county = serializers.ChoiceField(
        choices=COUNTIES,
        required=False,
        allow_blank=True,
        default="",
        error_messages={**_messages(CHOOSE_COUNTY), "invalid_choice": CHOOSE_COUNTY},
    )
    items = QuoteItemSerializer(many=True, allow_empty=True)


class QuoteSerializer(serializers.Serializer):
    fee = serializers.IntegerField()
    eta = serializers.CharField()
