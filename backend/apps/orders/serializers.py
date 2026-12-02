"""Checkout input (messages from the frontend's validateCheckout) and the Order JSON (frontend `Order`)."""

from rest_framework import serializers

from apps.accounts.serializers import EmailField, PhoneField
from apps.core.kenya import COUNTIES
from apps.core.phone import normalize_phone

from .models import Order, OrderStatus

FULL_NAME = "Enter your first and last name."
COUNTY = "Choose your county."
TOWN = "Enter your town or area."
STREET = "Enter the street, building and house or office number."
MPESA_PHONE = "Enter the M-Pesa number to send the payment prompt to."
CHOOSE_DELIVERY = "Choose delivery or pickup."
CHOOSE_PAYMENT = "Choose M-Pesa or card."
MAX_QTY = 5


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message}


class OrderItemInputSerializer(serializers.Serializer):
    product_id = serializers.IntegerField(min_value=1)
    qty = serializers.IntegerField(min_value=1, max_value=MAX_QTY)
    variant = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=120, default="")
    # Anything else the browser sends (price, name…) is ignored: the server prices the order


class ContactInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, error_messages={**_messages(FULL_NAME), "max_length": FULL_NAME})
    email = EmailField()
    phone = PhoneField()

    def validate_name(self, value):
        if len(value.split()) < 2:
            raise serializers.ValidationError(FULL_NAME)
        return value


class DeliveryInputSerializer(serializers.Serializer):
    method = serializers.ChoiceField(
        choices=Order.DeliveryMethod.values,
        error_messages={**_messages(CHOOSE_DELIVERY), "invalid_choice": CHOOSE_DELIVERY},
    )
    county = serializers.ChoiceField(
        choices=COUNTIES, required=False, allow_blank=True, default="",
        error_messages={**_messages(COUNTY), "invalid_choice": COUNTY},
    )  # fmt: skip
    town = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    address = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, allow_null=True, default="")

    def validate(self, attrs):
        attrs["notes"] = (attrs.get("notes") or "").strip()
        if attrs["method"] == "delivery":
            errors = {}
            if not attrs["county"]:
                errors["county"] = [COUNTY]
            if len(attrs["town"].strip()) < 2:
                errors["town"] = [TOWN]
            if len(attrs["address"].strip()) < 4:
                errors["address"] = [STREET]
            if errors:
                raise serializers.ValidationError(errors)
        return attrs


class PaymentInputSerializer(serializers.Serializer):
    method = serializers.ChoiceField(
        choices=Order.PaymentMethod.values,
        error_messages={**_messages(CHOOSE_PAYMENT), "invalid_choice": CHOOSE_PAYMENT},
    )
    phone = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=32, default="")

    def validate(self, attrs):
        if attrs["method"] == "mpesa":
            phone = normalize_phone(attrs.get("phone") or "")
            if not phone:
                raise serializers.ValidationError({"phone": [MPESA_PHONE]})
            attrs["phone"] = phone
        else:
            attrs["phone"] = ""
        return attrs


class OrderCreateSerializer(serializers.Serializer):
    items = OrderItemInputSerializer(many=True, allow_empty=True)
    contact = ContactInputSerializer()
    delivery = DeliveryInputSerializer()
    payment = PaymentInputSerializer()
    save_address = serializers.BooleanField(required=False, default=False)


# ---- Output -------------------------------------------------------------------------------------

PROVIDERS = {"mpesa": "sasapay", "card": "paystack"}


def payment_status(order: Order) -> str:
    """Until the payments app records attempts, derived from the order."""
    if order.paid_at:
        return "succeeded"
    if order.status == OrderStatus.PAYMENT_FAILED:
        return "failed"
    if order.status == OrderStatus.CANCELLED:
        return "cancelled"
    return "pending"


class OrderSerializer(serializers.ModelSerializer):
    """The frontend `Order` (without its demo-only fields)."""

    items = serializers.SerializerMethodField()
    contact = serializers.SerializerMethodField()
    delivery = serializers.SerializerMethodField()
    payment = serializers.SerializerMethodField()
    timeline = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["number", "placed_at", "status", "items", "subtotal", "savings", "delivery_fee", "total",
                  "contact", "delivery", "payment", "timeline"]  # fmt: skip

    def get_items(self, obj) -> list[dict]:
        return [
            {
                "product_id": i.variant_id,
                "name": i.name,
                "variant": i.variant_label,
                "qty": i.qty,
                "price": i.price,
                "merchant": i.merchant.name,
                "image": i.image_url,
            }
            for i in obj.items.all()
        ]

    def get_contact(self, obj) -> dict:
        return {"name": obj.name, "phone": obj.phone, "email": obj.email}

    def get_delivery(self, obj) -> dict:
        if obj.is_pickup:
            return {"method": "pickup", "eta": obj.delivery_eta}
        return {"method": "delivery", "county": obj.county, "town": obj.town, "address": obj.address,
                "notes": obj.notes, "eta": obj.delivery_eta}  # fmt: skip

    def get_payment(self, obj) -> dict:
        """The latest payment attempt (the payments app), or what the order says before there is one."""
        attempt = obj.payments.order_by("-id").first() if hasattr(obj, "payments") else None
        if attempt is None:
            return {
                "method": obj.payment_method,
                "provider": PROVIDERS[obj.payment_method],
                "status": payment_status(obj),
                "phone": obj.payment_phone or None,
                "receipt": None,
                "redirect_url": None,
            }
        return {
            "method": attempt.method,
            "provider": attempt.provider,
            "status": attempt.status,
            "phone": attempt.phone or None,
            "receipt": attempt.receipt or None,
            "redirect_url": attempt.redirect_url or None if attempt.status == "pending" else None,
            "failure_reason": attempt.failure_reason or None,
        }

    def get_timeline(self, obj) -> list[dict]:
        return [
            {"status": e.to_status, "at": serializers.DateTimeField().to_representation(e.at)} for e in obj.events.all()
        ]
