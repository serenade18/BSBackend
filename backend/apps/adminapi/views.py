from django.http import Http404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.catalog.models import ProductVariant
from apps.core.pagination import Standard

from . import services
from .serializers import (
    AdminOrderSerializer,
    AdminPaymentSerializer,
    AdminProductSerializer,
    CustomerSerializer,
    OrderStatusSerializer,
    ProductEditSerializer,
)

FIELD_ERRORS = OpenApiResponse(description="Field errors")
Q = OpenApiParameter("q", OpenApiTypes.STR)
PAGE = OpenApiParameter("page", OpenApiTypes.INT)


@extend_schema(tags=["admin"])
class DashboardView(AdminAPIView):
    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        data = services.dashboard()
        data["recent"] = AdminOrderSerializer(data["recent"], many=True, context={"request": request}).data
        return Response(data)


@extend_schema(tags=["admin orders"])
class AdminOrderListView(AdminAPIView):
    @extend_schema(
        parameters=[OpenApiParameter("status", OpenApiTypes.STR, enum=list(services.ORDER_TABS)), Q, PAGE],
        responses={200: AdminOrderSerializer(many=True)},
    )
    def get(self, request):
        qs, counts = services.admin_orders(request.query_params.get("status", "all"), request.query_params.get("q", ""))
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        response = paginator.get_paginated_response(
            AdminOrderSerializer(page, many=True, context={"request": request}).data
        )
        response.data["counts"] = counts
        return response


@extend_schema(tags=["admin orders"])
class AdminOrderDetailView(AdminAPIView):
    def _order(self, number):
        order = services.get_order(number)
        if order is None:
            raise Http404
        return order

    @extend_schema(responses={200: AdminOrderSerializer})
    def get(self, request, number):
        return Response(AdminOrderSerializer(self._order(number), context={"request": request}).data)

    @extend_schema(request=OrderStatusSerializer, responses={200: AdminOrderSerializer, 400: FIELD_ERRORS})
    def patch(self, request, number):
        order = self._order(number)
        data = OrderStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.set_status(order, data.validated_data["status"], request.user, data.validated_data["note"].strip())
        return Response(AdminOrderSerializer(self._order(number), context={"request": request}).data)


@extend_schema(tags=["admin products"])
class AdminProductListView(AdminAPIView):
    @extend_schema(
        parameters=[Q, PAGE, OpenApiParameter("category", OpenApiTypes.STR),
                    OpenApiParameter("stock", OpenApiTypes.STR, enum=["low", "out"]),
                    OpenApiParameter("status", OpenApiTypes.STR, enum=["active", "hidden", "coming_soon"])],
        responses={200: AdminProductSerializer(many=True)},
    )  # fmt: skip
    def get(self, request):
        p = request.query_params
        qs = services.admin_products(p.get("q", ""), p.get("category", ""), p.get("stock", ""), p.get("status", ""))
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(
            AdminProductSerializer(page, many=True, context={"request": request}).data
        )


@extend_schema(tags=["admin products"])
class AdminProductDetailView(AdminAPIView):
    def _variant(self, slug):
        variant = (
            ProductVariant.objects.select_related("product__category", "product__merchant").filter(slug=slug).first()
        )
        if variant is None:
            raise Http404
        return variant

    @extend_schema(responses={200: AdminProductSerializer})
    def get(self, request, slug):
        return Response(AdminProductSerializer(self._variant(slug), context={"request": request}).data)

    @extend_schema(request=ProductEditSerializer, responses={200: AdminProductSerializer, 400: FIELD_ERRORS})
    def patch(self, request, slug):
        variant = self._variant(slug)
        data = ProductEditSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        services.update_product(variant, data.to_edit())
        return Response(AdminProductSerializer(self._variant(slug), context={"request": request}).data)


@extend_schema(tags=["admin"])
class AdminCustomerListView(AdminAPIView):
    @extend_schema(parameters=[Q, PAGE], responses={200: CustomerSerializer(many=True)})
    def get(self, request):
        rows = services.customers(request.query_params.get("q", ""))
        paginator = Standard()
        page = paginator.paginate_queryset(rows, request, view=self)
        response = paginator.get_paginated_response(CustomerSerializer(page, many=True).data)
        response.data["registered"] = sum(1 for c in rows if c.registered)
        return response


PERIOD = OpenApiParameter("period", OpenApiTypes.STR, enum=list(services.PERIODS))


@extend_schema(tags=["admin"])
class AdminReportView(AdminAPIView):
    """Paid, non-cancelled orders in the period, split by category, brand and store (their own items' value)
    and by county and payment method (whole orders)."""

    @extend_schema(parameters=[PERIOD], responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(services.report(request.query_params.get("period", "month")))


@extend_schema(tags=["admin"])
class AdminCatalogSummaryView(AdminAPIView):
    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(services.catalog_summary())


@extend_schema(tags=["admin"])
class AdminPaymentListView(AdminAPIView):
    @extend_schema(
        parameters=[OpenApiParameter("provider", OpenApiTypes.STR, enum=["sasapay", "paystack"]),
                    OpenApiParameter("status", OpenApiTypes.STR, enum=["pending", "succeeded", "failed", "cancelled"]),
                    Q, PAGE],
        responses={200: AdminPaymentSerializer(many=True)},
    )  # fmt: skip
    def get(self, request):
        p = request.query_params
        qs, totals = services.admin_payments(p.get("provider", ""), p.get("status", ""), p.get("q", ""))
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        response = paginator.get_paginated_response(AdminPaymentSerializer(page, many=True).data)
        response.data["totals"] = totals
        return response
