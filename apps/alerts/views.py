from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.accounts.admin_api import AdminAPIView
from apps.catalog import services as catalog
from apps.catalog.serializers import ProductSerializer

from . import services
from .models import ProductAlert

FIELD_ERRORS = OpenApiResponse(description="Field errors")


class AlertThrottle(SimpleRateThrottle):
    """Anyone can ask, and each alert can cost an SMS: requests are limited per IP."""

    scope = "product_alert"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}

    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class NewAlertSerializer(serializers.Serializer):
    CONTACT = {k: services.BAD_CONTACT for k in ("required", "blank", "null", "invalid", "max_length")}
    product_id = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=ProductAlert.Kind.choices)
    contact = serializers.CharField(max_length=254, error_messages=CONTACT)


class MyAlertSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    contact = serializers.SerializerMethodField()

    class Meta:
        model = ProductAlert
        fields = ["token", "kind", "contact", "from_price", "created_at", "product"]

    def get_contact(self, obj) -> str:
        return obj.email or obj.phone

    def get_product(self, obj) -> dict:
        return ProductSerializer(self.context["variants"][obj.variant_id], context=self.context).data


@extend_schema(tags=["alerts"])
class AlertListView(APIView):
    throttle_classes = [AlertThrottle]

    def get_permissions(self):
        return [] if self.request.method == "POST" else [IsAuthenticated()]

    @extend_schema(responses={200: MyAlertSerializer(many=True)})
    def get(self, request):
        """The signed-in buyer's waiting alerts (products no longer shown are left out)."""
        mine = list(ProductAlert.objects.filter(user=request.user, notified_at__isnull=True))
        variants = {v.pk: v for v in catalog.visible_variants().filter(pk__in={a.variant_id for a in mine})}
        context = {"request": request, "variants": variants}
        return Response(
            MyAlertSerializer([a for a in mine if a.variant_id in variants], many=True, context=context).data
        )

    @extend_schema(
        request=NewAlertSerializer, responses={201: OpenApiResponse(description="{token}"), 400: FIELD_ERRORS}
    )
    def post(self, request):
        """Ask for one message. `token` cancels it; it's null when that number or email had already asked, since
        whoever is asking may not be the one who did."""
        data = NewAlertSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user if request.user.is_authenticated else None
        alert, created = services.add(**data.validated_data, user=user)
        mine = created or (user is not None and alert.user_id == user.pk)
        return Response({"token": alert.token if mine else None}, status=status.HTTP_201_CREATED)


@extend_schema(tags=["alerts"])
class AlertView(APIView):
    permission_classes = []

    @extend_schema(responses={204: None})
    def delete(self, request, token):
        get_object_or_404(ProductAlert, token=token, notified_at__isnull=True).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class DemandSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slug = serializers.CharField()
    name = serializers.CharField()
    status = serializers.CharField(source="product.status")
    stock = serializers.IntegerField()
    price = serializers.IntegerField()
    waiting_stock = serializers.IntegerField()
    waiting_price = serializers.IntegerField()
    told = serializers.IntegerField()
    last_asked = serializers.DateTimeField()


@extend_schema(tags=["admin alerts"])
class AdminDemandView(AdminAPIView):
    @extend_schema(responses={200: DemandSerializer(many=True)})
    def get(self, request):
        """How many shoppers wait for each product (the 200 most wanted). No phone numbers or emails."""
        return Response(DemandSerializer(services.demand()[:200], many=True).data)
