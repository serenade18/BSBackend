"""Input shape and messages (copied from the frontend's src/lib/auth.ts and account.ts).

Business rules (duplicates, defaults, password checks against the account) live in services.py.
"""

import re

from rest_framework import serializers

from apps.core.kenya import COUNTIES
from apps.core.phone import normalize_phone

from .models import Address, User
from .validators import first_password_problem

ENTER_FIRST_NAME = "Enter your first name."
ENTER_LAST_NAME = "Enter your last name."
ENTER_EMAIL = "Enter an email address, like name@example.com."
ENTER_PHONE = "Enter a Kenyan mobile number, like 0712 345 678."
ACCEPT_TERMS = "Accept the terms to create your account."

_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")  # same as the frontend's isEmail()


def _messages(message: str) -> dict:
    """The same message whether the field is missing, empty, null or the wrong type."""
    return {"required": message, "blank": message, "null": message, "invalid": message}


def _max(field: str, limit: int) -> dict:
    return {"max_length": f"Keep the {field} under {limit} characters."}


class NameField(serializers.CharField):
    def __init__(self, message, **kwargs):
        super().__init__(max_length=80, error_messages={**_messages(message), **_max("name", 80)}, **kwargs)


class EmailField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=254, error_messages={**_messages(ENTER_EMAIL), "max_length": ENTER_EMAIL}, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data).strip().lower()
        if not _EMAIL.match(value):
            raise serializers.ValidationError(ENTER_EMAIL)
        return value


class PhoneField(serializers.CharField):
    """Accepts any format the frontend accepts; stores 2547XXXXXXXX."""

    def __init__(self, **kwargs):
        super().__init__(max_length=32, error_messages={**_messages(ENTER_PHONE), "max_length": ENTER_PHONE}, **kwargs)

    def to_internal_value(self, data):
        phone = normalize_phone(super().to_internal_value(data))
        if not phone:
            raise serializers.ValidationError(ENTER_PHONE)
        return phone


class PasswordField(serializers.CharField):
    """Checks Bigstore's password rules (8+ characters, a letter, a number, not a common password)."""

    def __init__(self, message="Enter a password.", check_rules=True, **kwargs):
        self.check_rules = check_rules
        super().__init__(
            write_only=True,
            trim_whitespace=False,
            max_length=128,
            error_messages={**_messages(message), "max_length": "Keep the password under 128 characters."},
            style={"input_type": "password"},
            **kwargs,
        )

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if self.check_rules:
            problem = first_password_problem(value)
            if problem:
                raise serializers.ValidationError(problem)
        return value


# ---- Users ------------------------------------------------------------------------------


class UserSerializer(serializers.ModelSerializer):
    """Frontend `User`: { id, firstName, lastName, email, phone }."""

    id = serializers.CharField(source="public_id", read_only=True)

    class Meta:
        model = User
        fields = ["id", "first_name", "last_name", "email", "phone"]
        read_only_fields = fields


class RegisterSerializer(serializers.Serializer):
    first_name = NameField(ENTER_FIRST_NAME)
    last_name = NameField(ENTER_LAST_NAME)
    email = EmailField()
    phone = PhoneField()
    password = PasswordField()
    accepted_terms = serializers.BooleanField(error_messages=_messages(ACCEPT_TERMS))
    marketing_opt_in = serializers.BooleanField(default=False)

    def validate_accepted_terms(self, value):
        if value is not True:
            raise serializers.ValidationError(ACCEPT_TERMS)
        return value


class AdminSignupSerializer(serializers.Serializer):
    first_name = NameField(ENTER_FIRST_NAME)
    last_name = NameField(ENTER_LAST_NAME)
    email = EmailField()
    phone = PhoneField()
    password = PasswordField()
    signup_code = serializers.CharField(
        max_length=200, trim_whitespace=True, error_messages=_messages("Enter the admin code.")
    )


class LoginSerializer(serializers.Serializer):
    """Never answers 400: any problem is the same 401 (see LoginView)."""

    identifier = serializers.CharField(max_length=254, required=False, allow_blank=True, default="")
    password = serializers.CharField(
        max_length=128, required=False, allow_blank=True, default="", trim_whitespace=False
    )
    remember = serializers.BooleanField(required=False, default=False)


class ProfileSerializer(serializers.Serializer):
    """PATCH /api/auth/me/: any of the four fields."""

    first_name = NameField(ENTER_FIRST_NAME, required=False)
    last_name = NameField(ENTER_LAST_NAME, required=False)
    email = EmailField(required=False)
    phone = PhoneField(required=False)


class PasswordChangeSerializer(serializers.Serializer):
    # Rules are checked in the service, after the current password (the frontend's order)
    current_password = PasswordField(message="Enter your current password.", check_rules=False)
    new_password = PasswordField(message="Use at least 8 characters with a letter and a number.", check_rules=False)


class PasswordResetSerializer(serializers.Serializer):
    email = EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    BAD_LINK = "This reset link has expired or has already been used. Ask for a new one."

    uid = serializers.CharField(max_length=32, error_messages=_messages(BAD_LINK))
    token = serializers.CharField(max_length=128, error_messages=_messages(BAD_LINK))
    new_password = PasswordField(message="Use at least 8 characters with a letter and a number.", check_rules=False)


# ---- Addresses ----------------------------------------------------------------------------

LABEL = "Give this address a name, like Home."
RECEIVER = "Enter the receiver's first and last name."
COUNTY = "Choose a county."
TOWN = "Enter the town or area."
STREET = "Enter the street, building and house or office number."


class AddressSerializer(serializers.ModelSerializer):
    """Frontend `Address` (without userId). Create/update also take makeDefault."""

    id = serializers.CharField(source="public_id", read_only=True)
    label = serializers.CharField(max_length=40, error_messages={**_messages(LABEL), **_max("name", 40)})
    name = serializers.CharField(max_length=120, error_messages={**_messages(RECEIVER), **_max("name", 120)})
    phone = PhoneField()
    county = serializers.ChoiceField(choices=COUNTIES, error_messages={**_messages(COUNTY), "invalid_choice": COUNTY})
    town = serializers.CharField(max_length=80, error_messages={**_messages(TOWN), **_max("town", 80)})
    address = serializers.CharField(max_length=200, error_messages={**_messages(STREET), **_max("address", 200)})
    notes = serializers.CharField(
        max_length=300, required=False, allow_blank=True, allow_null=True, default="", error_messages=_max("notes", 300)
    )
    is_default = serializers.BooleanField(read_only=True)
    make_default = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Address
        fields = ["id", "label", "name", "phone", "county", "town", "address", "notes", "is_default", "make_default"]

    def validate_name(self, value):
        if len(value.split()) < 2:
            raise serializers.ValidationError(RECEIVER)
        return value

    def validate_town(self, value):
        if len(value) < 2:
            raise serializers.ValidationError(TOWN)
        return value

    def validate_address(self, value):
        if len(value) < 4:
            raise serializers.ValidationError(STREET)
        return value

    def validate_notes(self, value):
        return (value or "").strip()

    def create(self, validated_data):  # pragma: no cover - views call the services
        raise NotImplementedError

    def update(self, instance, validated_data):  # pragma: no cover - views call the services
        raise NotImplementedError
