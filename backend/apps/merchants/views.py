from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView

from . import services
from .models import Merchant
from .serializers import MerchantInputSerializer, MerchantSerializer

FIELD_ERRORS = OpenApiResponse(description="Field errors")


def _out(request, merchant):
    return MerchantSerializer(merchant, context={"request": request}).data


@extend_schema(tags=["admin merchants"])
class AdminMerchantListView(AdminAPIView):
    @extend_schema(responses={200: MerchantSerializer(many=True)})
    def get(self, request):
        """Each store with its numbers: {products, live, orders, units, revenue} (paid, non-cancelled orders)."""
        from apps.adminapi.services import merchant_stats

        merchants = Merchant.objects.order_by("name")
        stats = merchant_stats()
        empty = {"products": 0, "live": 0, "orders": 0, "units": 0, "revenue": 0}
        rows = MerchantSerializer(merchants, many=True, context={"request": request}).data
        return Response([{**row, **stats.get(m.pk, empty)} for row, m in zip(rows, merchants, strict=True)])

    @extend_schema(request=MerchantInputSerializer, responses={201: MerchantSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = MerchantInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        fields.pop("remove_logo", None)
        merchant = services.create_merchant(**fields)
        return Response(_out(request, merchant), status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin merchants"])
class AdminMerchantDetailView(AdminAPIView):
    @extend_schema(responses={200: MerchantSerializer})
    def get(self, request, slug):
        return Response(_out(request, get_object_or_404(Merchant, slug=slug)))

    @extend_schema(request=MerchantInputSerializer, responses={200: MerchantSerializer, 400: FIELD_ERRORS})
    def patch(self, request, slug):
        merchant = get_object_or_404(Merchant, slug=slug)
        data = MerchantInputSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        merchant = services.update_merchant(merchant, **data.validated_data)
        return Response(_out(request, merchant))
