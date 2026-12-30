from rest_framework import serializers

from apps.core.kenya import COUNTIES

from .models import DeliveryRate, PayOnDelivery, PickupPoint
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


# ---- Pickup points ------------------------------------------------------------------------------------

POINT_NAME = "Enter the name, like Posta Kisumu."
POINT_TOWN = "Enter the town."
POINT_TWICE = "This operator already has a pickup point with this name in this town."


class PublicPointSerializer(serializers.ModelSerializer):
    """What checkout shows."""

    class Meta:
        model = PickupPoint
        fields = ["id", "name", "operator", "county", "town", "address", "phone", "hours", "fee", "eta",
                  "pay_on_collection"]  # fmt: skip


class PickupPointSerializer(serializers.ModelSerializer):
    name = serializers.CharField(max_length=80, error_messages=_messages(POINT_NAME))
    operator = serializers.CharField(max_length=40, default="Bigstore", error_messages=_messages("Enter who runs it."))
    county = serializers.ChoiceField(
        choices=COUNTIES, error_messages={**_messages(CHOOSE_COUNTY), "invalid_choice": CHOOSE_COUNTY}
    )
    town = serializers.CharField(max_length=80, error_messages=_messages(POINT_TOWN))
    fee = serializers.IntegerField(min_value=0, max_value=1_000_000, default=0, error_messages={
        **_messages(ENTER_FEE), "min_value": ENTER_FEE, "max_value": ENTER_FEE})  # fmt: skip
    eta = serializers.CharField(max_length=60, error_messages=_messages(ENTER_ETA))
    orders = serializers.IntegerField(read_only=True, default=0)  # not cancelled
    waiting = serializers.IntegerField(read_only=True, default=0)  # there now, ready for the buyer

    class Meta:
        model = PickupPoint
        fields = ["id", "name", "operator", "code", "county", "town", "address", "phone", "hours", "fee", "eta",
                  "pay_on_collection", "active", "orders", "waiting"]  # fmt: skip
        validators = []  # the same rule, with a clearer message, is in validate()

    def validate(self, attrs):
        final = {k: attrs.get(k, getattr(self.instance, k, None)) for k in ("operator", "county", "town", "name")}
        others = PickupPoint.objects.exclude(pk=self.instance.pk) if self.instance else PickupPoint.objects.all()
        if others.filter(**{f"{k}__iexact": v for k, v in final.items()}).exists():
            raise serializers.ValidationError({"name": [POINT_TWICE]})
        return attrs


class PayOnDeliverySerializer(serializers.ModelSerializer):
    enabled = serializers.BooleanField()
    home_delivery = serializers.BooleanField()
    max_total = serializers.IntegerField(min_value=0, max_value=100_000_000, error_messages={
        **_messages(ENTER_AMOUNT), "min_value": ENTER_AMOUNT, "max_value": ENTER_AMOUNT})  # fmt: skip

    class Meta:
        model = PayOnDelivery
        fields = ["enabled", "home_delivery", "max_total"]
