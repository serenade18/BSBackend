from rest_framework import serializers

from apps.catalog.models import Product, ProductVariant
from apps.core import images
from apps.core.phone import mask
from apps.merchants.models import seller_name
from apps.orders.serializers import OrderSerializer

from . import services


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message}


# ---- Orders ---------------------------------------------------------------------------------------


class AdminOrderSerializer(OrderSerializer):
    """The Order JSON plus what staff need: refund flag, cancel reason, every status change, every
    payment attempt and every SMS/email sent about the order."""

    refund_due = serializers.BooleanField(read_only=True)
    cancelled_reason = serializers.CharField(read_only=True)
    events = serializers.SerializerMethodField()
    payments = serializers.SerializerMethodField()
    notifications = serializers.SerializerMethodField()

    class Meta(OrderSerializer.Meta):
        fields = [*OrderSerializer.Meta.fields, "refund_due", "cancelled_reason", "events", "payments", "notifications"]

    def get_events(self, obj) -> list[dict]:
        at = serializers.DateTimeField()
        return [
            {"from_status": e.from_status or None, "to_status": e.to_status,
             "by": (e.by.get_full_name() or e.by.email) if e.by else None, "note": e.note,
             "at": at.to_representation(e.at)}
            for e in obj.events.all()
        ]  # fmt: skip

    def get_payments(self, obj) -> list[dict]:
        at = serializers.DateTimeField()
        return [
            {"reference": p.reference, "provider": p.provider, "method": p.method, "amount": p.amount,
             "status": p.status, "phone": mask(p.phone) or None, "receipt": p.receipt or None,
             "paid_with": p.paid_with or None,
             "failure_reason": p.failure_reason or None, "created_at": at.to_representation(p.created_at),
             "completed_at": at.to_representation(p.completed_at) if p.completed_at else None}
            for p in sorted(obj.payments.all(), key=lambda p: p.id)
        ]  # fmt: skip

    def get_notifications(self, obj) -> list[dict]:
        at = serializers.DateTimeField()
        return [
            {"channel": n.channel, "template": n.template, "to": n.to, "status": n.status, "error": n.error or None,
             "sent_at": at.to_representation(n.sent_at) if n.sent_at else None}
            for n in sorted(obj.notifications.all(), key=lambda n: n.id)
        ]  # fmt: skip


class OrderStatusSerializer(serializers.Serializer):
    CHOOSE = "Choose confirmed, shipped, delivered or cancelled."
    status = serializers.CharField(error_messages=_messages(CHOOSE))
    note = serializers.CharField(required=False, allow_blank=True, max_length=300, default="")
    # Delivering a pay-on-delivery order: how the buyer paid
    paid_with = serializers.CharField(required=False, allow_blank=True, max_length=10, default="")
    receipt = serializers.CharField(required=False, allow_blank=True, max_length=60, default="")


# ---- Products -------------------------------------------------------------------------------------


class AdminProductSerializer(serializers.ModelSerializer):
    """One row per variant (what is sold). `status` is the product's (shared by all its sizes)."""

    brand = serializers.CharField(source="product.brand")
    category = serializers.CharField(source="product.category.slug")
    category_name = serializers.CharField(source="product.category.name")
    merchant = serializers.SerializerMethodField()
    status = serializers.CharField(source="product.status")
    product_id = serializers.IntegerField()  # rows of one product share its status and best_seller
    best_seller = serializers.BooleanField(source="product.best_seller")
    units_sold = serializers.SerializerMethodField()
    image = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = ["id", "slug", "name", "brand", "category", "category_name", "merchant", "spec", "price",
                  "compare_at_price", "stock", "status", "product_id", "best_seller", "units_sold",
                  "image"]  # fmt: skip
        read_only_fields = fields

    def get_merchant(self, obj) -> str:
        return seller_name(obj.product.merchant)

    def get_units_sold(self, obj) -> int:
        return getattr(obj, "units_sold", 0)  # annotated by services.admin_products

    def get_image(self, obj) -> dict | None:
        return images.image_asset(
            obj.image, obj.image_alt, self.context.get("request"), obj.image_width, obj.image_height
        )


class ProductEditSerializer(serializers.Serializer):
    """PATCH: any of these. Messages as the /admin product form."""

    WHOLE = "Enter a whole number in Ksh."
    name = serializers.CharField(
        max_length=160, error_messages={**_messages(services.NAME), "max_length": "Keep the name under 160 characters."}
    )
    spec = serializers.CharField(
        max_length=160,
        error_messages={**_messages(services.SPEC), "max_length": "Keep the spec line under 160 characters."},
    )
    price = serializers.IntegerField(
        min_value=0,
        max_value=100_000_000,
        error_messages={**_messages(services.PRICE), "min_value": services.PRICE, "max_value": services.PRICE},
    )
    compare_at_price = serializers.IntegerField(
        allow_null=True,
        min_value=0,
        max_value=100_000_000,
        error_messages={
            "invalid": services.ORIGINAL_PRICE,
            "min_value": services.ORIGINAL_PRICE,
            "max_value": services.ORIGINAL_PRICE,
        },
    )
    stock = serializers.IntegerField(
        min_value=0,
        max_value=1_000_000,
        error_messages={**_messages(services.STOCK), "min_value": services.STOCK, "max_value": services.STOCK},
    )
    status = serializers.ChoiceField(
        choices=Product.Status.values,
        error_messages={
            **_messages("Choose active, hidden or coming soon."),
            "invalid_choice": "Choose active, hidden or coming soon.",
        },
    )

    def to_edit(self) -> services.ProductEdit:
        v = self.validated_data
        return services.ProductEdit(
            name=v.get("name"), spec=v.get("spec"), price=v.get("price"), stock=v.get("stock"), status=v.get("status"),
            compare_at_price=v.get("compare_at_price"), compare_at_price_set="compare_at_price" in v,
        )  # fmt: skip


# ---- Dashboard and customers ------------------------------------------------------------------------


class CustomerSerializer(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()
    email = serializers.EmailField()
    phone = serializers.CharField()
    registered = serializers.BooleanField()
    orders = serializers.IntegerField()
    spend = serializers.IntegerField()
    last_order = serializers.DateTimeField(allow_null=True)


class AdminPaymentSerializer(serializers.Serializer):
    reference = serializers.CharField()
    order_number = serializers.CharField(source="order.number")
    customer = serializers.CharField(source="order.name")
    provider = serializers.CharField()
    method = serializers.CharField()
    amount = serializers.IntegerField()
    status = serializers.CharField()
    phone = serializers.SerializerMethodField()
    receipt = serializers.CharField()
    paid_with = serializers.CharField()  # pay on delivery only
    failure_reason = serializers.CharField()
    refund_due = serializers.BooleanField(source="order.refund_due")
    created_at = serializers.DateTimeField()
    completed_at = serializers.DateTimeField(allow_null=True)

    def get_phone(self, obj) -> str | None:
        return mask(obj.phone) or None
