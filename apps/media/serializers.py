from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.core import images
from apps.core.images import image_asset

from .models import MediaFile

CHOOSE_IMAGE = "Choose an image to upload."


class MediaFileSerializer(serializers.ModelSerializer):
    src = serializers.SerializerMethodField()
    uploaded_by = serializers.SerializerMethodField()

    class Meta:
        model = MediaFile
        fields = ["id", "src", "name", "width", "height", "size", "created_at", "uploaded_by"]

    def get_src(self, obj) -> str:
        return image_asset(obj.file, obj.name, self.context.get("request"), obj.width, obj.height)["src"]

    def get_uploaded_by(self, obj) -> str:
        user = obj.uploaded_by
        return (user.get_full_name() or user.email) if user else ""


class UploadSerializer(serializers.Serializer):
    file = serializers.ImageField(
        error_messages={
            "required": CHOOSE_IMAGE, "null": CHOOSE_IMAGE, "empty": images.WRONG_TYPE,
            "invalid": images.WRONG_TYPE, "invalid_image": images.WRONG_TYPE,
        }
    )  # fmt: skip

    def validate_file(self, value):
        try:
            images.validate_image(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return value
