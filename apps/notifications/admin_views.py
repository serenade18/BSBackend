"""/admin Messages: every SMS and email the shop has sent or tried to send (orders, password resets, invitations)."""

import re

from django.db.models import Count, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.core.pagination import Standard
from apps.core.phone import normalize_phone
from apps.merchants.models import Merchant

from . import services
from .models import NotificationLog

TEMPLATES = {
    "order_placed": "Payment received",
    "order_receipt": "Receipt",
    "merchant_order": "New order for the store",
    "order_confirmed": "Order confirmed",
    "order_shipped": "On its way / ready for pickup",
    "order_delivered": "Delivered / collected",
    "order_cancelled": "Order cancelled",
    "merchant_order_cancelled": "Order cancelled (store)",
    "payment_failed": "Payment failed",
    "alert_stock": "Available now",
    "alert_price": "Price drop",
    "product_alert": "Product alert",
    "review_request": "Request for a rating",
    "password_reset": "Password reset",
    "staff_invite": "Staff invitation",
}
AUDIENCES = ("buyer", "merchant", "staff")
_MERCHANT = re.compile(r"-merchant-(\d+)-")


def audience(log: NotificationLog) -> str:
    if "-merchant-" in log.key:
        return "merchant"
    if log.key.startswith("staff-invite-"):
        return "staff"
    return "buyer"


class MessageSerializer(serializers.ModelSerializer):
    template_label = serializers.SerializerMethodField()
    audience = serializers.SerializerMethodField()
    recipient = serializers.SerializerMethodField()
    order = serializers.CharField(source="order.number", default=None, read_only=True)
    resent = serializers.SerializerMethodField()
    can_resend = serializers.SerializerMethodField()

    class Meta:
        model = NotificationLog
        fields = ["id", "channel", "template", "template_label", "audience", "recipient", "to", "order", "status",
                  "attempts", "error", "created_at", "sent_at", "resent", "can_resend"]  # fmt: skip
        read_only_fields = fields

    def get_template_label(self, obj) -> str:
        return TEMPLATES.get(obj.template, obj.template.replace("_", " ").capitalize())

    def get_audience(self, obj) -> str:
        return audience(obj)

    def get_recipient(self, obj) -> str:
        """Who it went to: the store's name, the buyer's name on the order, or blank."""
        match = _MERCHANT.search(obj.key)
        if match:
            return self.context.get("merchants", {}).get(int(match.group(1)), "A store")
        return obj.order.name if obj.order_id else ""

    def get_resent(self, obj) -> bool:
        return obj.key != services.original_key(obj)

    def get_can_resend(self, obj) -> bool:
        return services.can_resend(obj)


def _filtered(params) -> tuple:
    qs = NotificationLog.objects.select_related("order")
    q = (params.get("q") or "").strip()
    if q:
        match = Q(order__number__iexact=q) | Q(order__name__icontains=q) | Q(order__email__iexact=q)
        phone = normalize_phone(q)
        if phone:
            match |= Q(order__phone=phone)
        merchants = list(Merchant.objects.filter(name__icontains=q).values_list("pk", flat=True))
        for pk in merchants:
            match |= Q(key__contains=f"-merchant-{pk}-")
        qs = qs.filter(match)
    channel = params.get("channel")
    if channel in NotificationLog.Channel.values:
        qs = qs.filter(channel=channel)
    who = params.get("audience")
    if who == "merchant":
        qs = qs.filter(key__contains="-merchant-")
    elif who == "staff":
        qs = qs.filter(key__startswith="staff-invite-")
    elif who == "buyer":
        qs = qs.exclude(key__contains="-merchant-").exclude(key__startswith="staff-invite-")
    counts = {row["status"]: row["n"] for row in qs.order_by().values("status").annotate(n=Count("id"))}
    counts = {"all": sum(counts.values()), **{s: counts.get(s, 0) for s in NotificationLog.Status.values}}
    wanted = params.get("status")
    if wanted in NotificationLog.Status.values:
        qs = qs.filter(status=wanted)
    return qs.order_by("-created_at", "-id"), counts


def _merchant_names() -> dict[int, str]:
    return dict(Merchant.objects.values_list("pk", "name"))


@extend_schema(tags=["admin messages"])
class AdminMessageListView(AdminAPIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("q", OpenApiTypes.STR, description="Order number, buyer name, email or phone, store"),
            OpenApiParameter("channel", OpenApiTypes.STR, enum=list(NotificationLog.Channel.values)),
            OpenApiParameter("status", OpenApiTypes.STR, enum=list(NotificationLog.Status.values)),
            OpenApiParameter("audience", OpenApiTypes.STR, enum=list(AUDIENCES)),
            OpenApiParameter("page", OpenApiTypes.INT),
        ],
        responses={200: MessageSerializer(many=True)},
    )
    def get(self, request):
        """Newest first, 15 a page, with `counts` per status for the current search, channel and audience.
        Phone numbers and emails are masked."""
        qs, counts = _filtered(request.query_params)
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        context = {"merchants": _merchant_names()}
        response = paginator.get_paginated_response(MessageSerializer(page, many=True, context=context).data)
        response.data["counts"] = counts
        return response


@extend_schema(tags=["admin messages"])
class AdminMessageResendView(AdminAPIView):
    @extend_schema(request=None, responses={201: MessageSerializer, 400: OpenApiResponse(description="detail")})
    def post(self, request, pk):
        """Send an order message again, written from the order as it is now. Answers the new message."""
        from django.shortcuts import get_object_or_404

        new = services.resend(get_object_or_404(NotificationLog, pk=pk))
        new = NotificationLog.objects.select_related("order").get(pk=new.pk)
        out = MessageSerializer(new, context={"merchants": _merchant_names()}).data
        return Response(out, status=status.HTTP_201_CREATED)
