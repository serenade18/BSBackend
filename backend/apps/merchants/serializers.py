from rest_framework import serializers

from apps.accounts.serializers import EmailField, PhoneField
from apps.core import images

from .models import Merchant, Payout

ENTER_NAME = "Enter the store name, like Samsung Official Store."
ENTER_BRAND = "Enter the brand, like Samsung."
CHOOSE_STATUS = "Choose approved or paused."
COMMISSION = "Enter a percentage from 0 to 100, like 8 or 7.5."
COMMISSION_ADMIN_ONLY = "Only administrators can change the commission."


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message}


class MerchantSerializer(serializers.ModelSerializer):
    """What /admin shows for a store. `id` is the slug (the API never exposes database ids)."""

    id = serializers.CharField(source="slug", read_only=True)
    commission_rate = serializers.FloatField(read_only=True)
    logo = serializers.SerializerMethodField()
    contact_phone = serializers.CharField(read_only=True)

    class Meta:
        model = Merchant
        fields = ["id", "name", "brand", "logo", "status", "contact_email", "contact_phone", "payout_reference",
                  "commission_rate"]  # fmt: skip
        read_only_fields = fields

    def get_logo(self, obj) -> dict | None:
        return images.image_asset(obj.logo, obj.name, self.context.get("request"), obj.logo_width, obj.logo_height)


class MerchantInputSerializer(serializers.Serializer):
    """Create (all of name and brand required) or update (any field). JSON, or multipart with a logo file."""

    name = serializers.CharField(max_length=120, error_messages={**_messages(ENTER_NAME), "max_length": ENTER_NAME})
    brand = serializers.CharField(max_length=60, error_messages={**_messages(ENTER_BRAND), "max_length": ENTER_BRAND})
    status = serializers.ChoiceField(
        choices=Merchant.Status.values,
        required=False,
        error_messages={**_messages(CHOOSE_STATUS), "invalid_choice": CHOOSE_STATUS},
    )
    contact_email = EmailField(required=False, allow_blank=True)
    contact_phone = PhoneField(required=False, allow_blank=True)
    payout_reference = serializers.CharField(max_length=120, required=False, allow_blank=True)
    commission_rate = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=0,
        max_value=100,
        required=False,
        error_messages={k: COMMISSION for k in ("invalid", "min_value", "max_value", "max_digits",
                                                 "max_decimal_places", "max_whole_digits", "required", "null")},
    )  # fmt: skip
    logo = serializers.ImageField(
        required=False,
        allow_null=True,
        error_messages={"invalid_image": images.WRONG_TYPE, "invalid": images.WRONG_TYPE, "empty": images.WRONG_TYPE},
    )
    remove_logo = serializers.BooleanField(required=False, default=False)

    def validate_logo(self, value):
        if value is not None:
            try:
                images.validate_image(value)
            except Exception as exc:  # Django ValidationError -> DRF field error
                raise serializers.ValidationError(getattr(exc, "messages", [images.WRONG_TYPE])) from exc
        return value


# ---- Payouts --------------------------------------------------------------------------------------


class PayoutSerializer(serializers.ModelSerializer):
    merchant = serializers.CharField(source="merchant.slug", read_only=True)
    merchant_name = serializers.CharField(source="merchant.name", read_only=True)
    recorded_by = serializers.SerializerMethodField()

    class Meta:
        model = Payout
        fields = ["id", "merchant", "merchant_name", "amount", "method", "reference", "paid_on", "note",
                  "recorded_by", "created_at"]  # fmt: skip
        read_only_fields = fields

    def get_recorded_by(self, obj) -> str:
        return obj.recorded_by.get_full_name() if obj.recorded_by else ""


class PayoutInputSerializer(serializers.Serializer):
    merchant = serializers.SlugField(error_messages=_messages("Choose the store."))
    amount = serializers.IntegerField(error_messages={**_messages("Enter the amount paid, in shillings."),
                                                      "min_value": "Enter the amount paid, in shillings."},
                                      min_value=1)  # fmt: skip
    method = serializers.ChoiceField(choices=Payout.Method.choices, error_messages={
        **_messages("Choose how it was paid."), "invalid_choice": "Choose how it was paid."})  # fmt: skip
    reference = serializers.CharField(max_length=120, error_messages=_messages(
        "Enter the transaction reference, like the SasaPay or bank reference."))  # fmt: skip
    paid_on = serializers.DateField(error_messages=_messages("Enter the date it was paid."))
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")

    def validate_paid_on(self, value):
        from django.utils import timezone

        from .payouts import FUTURE_DATE

        if value > timezone.localdate():
            raise serializers.ValidationError(FUTURE_DATE)
        return value


class StoreBalanceSerializer(serializers.Serializer):
    id = serializers.CharField(source="merchant.slug")
    name = serializers.CharField(source="merchant.name")
    status = serializers.CharField(source="merchant.status")
    payout_reference = serializers.CharField(source="merchant.payout_reference")
    commission_rate = serializers.FloatField(source="merchant.commission_rate")
    sales = serializers.IntegerField()
    commission = serializers.IntegerField()
    net = serializers.IntegerField()
    paid = serializers.IntegerField()
    balance = serializers.IntegerField()
    last_payout = serializers.DateField(allow_null=True)


class StatementLineSerializer(serializers.Serializer):
    order = serializers.CharField()
    delivered_at = serializers.DateTimeField()
    items = serializers.ListField(child=serializers.CharField())
    sales = serializers.IntegerField()
    commission = serializers.IntegerField()
    net = serializers.IntegerField()


class StatementSerializer(serializers.Serializer):
    merchant = serializers.CharField(source="merchant.slug")
    merchant_name = serializers.CharField(source="merchant.name")
    month = serializers.CharField()
    opening = serializers.IntegerField()
    lines = StatementLineSerializer(many=True)
    payouts = PayoutSerializer(many=True)
    totals = serializers.DictField(child=serializers.IntegerField())
    closing = serializers.IntegerField()
