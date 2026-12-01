"""Model fields with Bigstore's rules built in, so every form (Django admin included) gets them."""

from django import forms
from django.core.exceptions import ValidationError
from django.db import models

from . import images
from .phone import normalize_phone

PHONE_MESSAGE = "Enter a Kenyan mobile number, like 0712 345 678."


def validate_phone(value: str) -> None:
    if value and normalize_phone(value) != value:
        raise ValidationError(PHONE_MESSAGE, code="invalid_phone")


class PhoneFormField(forms.CharField):
    """Accepts any format the frontend accepts ('0712 345 678', '+254 7…'); cleans to 2547XXXXXXXX."""

    def __init__(self, **kwargs):
        kwargs["max_length"] = 32  # room for spaces and dashes before normalising
        super().__init__(**kwargs)

    def to_python(self, value):
        value = super().to_python(value)
        return normalize_phone(value) or value if value else value


class PhoneNumberField(models.CharField):
    """Stored as 2547XXXXXXXX / 2541XXXXXXXX (12 characters)."""

    default_validators = [validate_phone]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 12)
        kwargs.setdefault("help_text", "2547XXXXXXXX")
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        value = super().to_python(value)
        return (normalize_phone(value) or value) if value else value

    def formfield(self, **kwargs):
        return super().formfield(**{"form_class": PhoneFormField, **kwargs})


class UploadedImageField(models.ImageField):
    """PNG, JPEG or WebP, at most 5 MB, with our messages. Re-encode in Model.save() with
    apps.core.images.reencode_if_new()."""

    default_validators = [images.validate_image]

    def formfield(self, **kwargs):
        field = super().formfield(**kwargs)
        field.error_messages["invalid_image"] = images.WRONG_TYPE
        field.help_text = field.help_text or "PNG, JPG or WebP, under 5 MB"
        return field
