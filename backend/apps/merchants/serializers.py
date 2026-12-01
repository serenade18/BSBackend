from rest_framework import serializers

from apps.accounts.serializers import EmailField, PhoneField
from apps.core import images

from .models import Merchant

ENTER_NAME = "Enter the store name, like Samsung Official Store."
ENTER_BRAND = "Enter the brand, like Samsung."
CHOOSE_STATUS = "Choose approved or paused."


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message}


class MerchantSerializer(serializers.ModelSerializer):
    """What /admin shows for a store. `id` is the slug (the API never exposes database ids)."""

    id = serializers.CharField(source="slug", read_only=True)
    logo = serializers.SerializerMethodField()
    contact_phone = serializers.CharField(read_only=True)

    class Meta:
        model = Merchant
        fields = ["id", "name", "brand", "logo", "status", "contact_email", "contact_phone", "payout_reference"]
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
