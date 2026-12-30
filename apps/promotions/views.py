from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.accounts.admin_api import AdminAPIView
from apps.catalog import services as catalog

from . import services
from .models import Deal
from .serializers import (
    AppliedCouponSerializer,
    CouponCheckSerializer,
    CouponSerializer,
    DealInputSerializer,
    DealSerializer,
)

FIELD_ERRORS = OpenApiResponse(description="Field errors")


class CouponCheckThrottle(SimpleRateThrottle):
    """Codes are short: guesses are limited per IP."""

    scope = "coupon_check"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


@extend_schema(tags=["promotions"])
class CouponCheckView(APIView):
    """What a code takes off this cart, before ordering. Checked again when the order is placed."""

    permission_classes = []
    throttle_classes = [CouponCheckThrottle]

    @extend_schema(request=CouponCheckSerializer, responses={200: AppliedCouponSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = CouponCheckSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        items = data.validated_data["items"]
        found = {v.id: v for v in catalog.visible_variants().filter(id__in=[i["product_id"] for i in items])}
        lines = [
            services.Line(catalog.shown_price(v)[0] * i["qty"], services.live_deal(v) is not None)
            for i in items
            if (v := found.get(i["product_id"])) and not catalog.is_coming_soon(v)
        ]
        applied = services.apply(data.validated_data["code"], lines, user=request.user)
        return Response(AppliedCouponSerializer(applied).data)


@extend_schema(tags=["admin promotions"])
class AdminCouponListView(AdminAPIView):
    @extend_schema(responses={200: CouponSerializer(many=True)})
    def get(self, request):
        return Response(CouponSerializer(services.coupon_rows(), many=True).data)

    @extend_schema(request=CouponSerializer, responses={201: CouponSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = CouponSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin promotions"])
class AdminCouponDetailView(AdminAPIView):
    @extend_schema(request=CouponSerializer, responses={200: CouponSerializer, 400: FIELD_ERRORS})
    def patch(self, request, pk):
        data = CouponSerializer(get_object_or_404(services.coupon_rows(), pk=pk), data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        """Orders keep the code and discount they were placed with."""
        get_object_or_404(services.coupon_rows(), pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def _deals():
    return Deal.objects.prefetch_related("items__variant")


@extend_schema(tags=["admin promotions"])
class AdminDealListView(AdminAPIView):
    @extend_schema(responses={200: DealSerializer(many=True)})
    def get(self, request):
        return Response(DealSerializer(_deals(), many=True, context={"request": request}).data)

    @extend_schema(request=DealInputSerializer, responses={201: DealSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = DealInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        deal = services.save_deal(Deal(), **data.validated_data)
        out = DealSerializer(_deals().get(pk=deal.pk), context={"request": request}).data
        return Response(out, status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin promotions"])
class AdminDealDetailView(AdminAPIView):
    @extend_schema(request=DealInputSerializer, responses={200: DealSerializer, 400: FIELD_ERRORS})
    def patch(self, request, pk):
        deal = get_object_or_404(Deal, pk=pk)
        data = DealInputSerializer(deal, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        services.save_deal(deal, **data.validated_data)
        return Response(DealSerializer(_deals().get(pk=pk), context={"request": request}).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        get_object_or_404(Deal, pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
