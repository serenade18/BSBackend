import csv

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.catalog import staff
from apps.catalog.models import ProductVariant
from apps.catalog.staff_serializers import (
    AdminProductDetailSerializer,
    BulkDeletedSerializer,
    BulkDeleteSerializer,
    ProductCreateSerializer,
    ProductDetailsSerializer,
    SizeCreateSerializer,
    gallery_files,
)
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


ORDER_FILTERS = [
    OpenApiParameter("status", OpenApiTypes.STR, enum=list(services.ORDER_TABS)),
    Q,
    OpenApiParameter("from", OpenApiTypes.DATE, description="Placed on or after this day"),
    OpenApiParameter("to", OpenApiTypes.DATE, description="Placed on or before this day"),
    OpenApiParameter("paid", OpenApiTypes.STR, enum=list(services.PAID)),
]


def _filtered_orders(request):
    p = request.query_params
    return services.admin_orders(
        p.get("status", "all"), p.get("q", ""), p.get("from", ""), p.get("to", ""), p.get("paid", "")
    )


@extend_schema(tags=["admin orders"])
class AdminOrderListView(AdminAPIView):
    @extend_schema(
        parameters=[*ORDER_FILTERS, PAGE],
        responses={200: AdminOrderSerializer(many=True)},
    )
    def get(self, request):
        qs, counts = _filtered_orders(request)
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        response = paginator.get_paginated_response(
            AdminOrderSerializer(page, many=True, context={"request": request}).data
        )
        response.data["counts"] = counts
        return response


def _csv(name, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}-{timezone.localdate()}.csv"'
    response["Cache-Control"] = "no-store"  # staff only; orders carry buyers' contact details
    response.write("\ufeff")  # so Excel reads it as UTF-8
    csv.writer(response).writerows(rows)
    return response


@extend_schema(tags=["admin orders"])
class AdminOrderExportView(AdminAPIView):
    @extend_schema(parameters=ORDER_FILTERS, responses={(200, "text/csv"): OpenApiTypes.STR})
    def get(self, request):
        """Every order the list's filters match (all pages), as a CSV for Excel or Google Sheets."""
        qs, _ = _filtered_orders(request)
        return _csv("orders", services.export_rows(qs))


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
        v = data.validated_data
        services.set_status(order, v["status"], request.user, v["note"].strip(), v["paid_with"], v["receipt"])
        return Response(AdminOrderSerializer(self._order(number), context={"request": request}).data)


PRODUCT_FILTERS = [
    Q,
    OpenApiParameter("category", OpenApiTypes.STR),
    OpenApiParameter("stock", OpenApiTypes.STR, enum=["low", "out"]),
    OpenApiParameter("status", OpenApiTypes.STR, enum=["active", "hidden", "coming_soon"]),
    OpenApiParameter("best_seller", OpenApiTypes.BOOL, description="true: only best sellers"),
    OpenApiParameter("sort", OpenApiTypes.STR, enum=list(services.PRODUCT_SORTS), description="Default: store order"),
]


def _filtered_products(request):
    p = request.query_params
    return services.admin_products(
        p.get("q", ""), p.get("category", ""), p.get("stock", ""), p.get("status", ""),
        best_seller=p.get("best_seller", "").lower() in ("true", "1"), sort=p.get("sort", ""),
    )  # fmt: skip


@extend_schema(tags=["admin products"])
class AdminProductExportView(AdminAPIView):
    @extend_schema(parameters=PRODUCT_FILTERS, responses={(200, "text/csv"): OpenApiTypes.STR})
    def get(self, request):
        """Every product the list's filters match (all pages, same order), as a CSV for Excel or Google Sheets."""
        return _csv("products", services.product_rows(_filtered_products(request)))


@extend_schema(tags=["admin products"])
class AdminProductListView(AdminAPIView):
    @extend_schema(parameters=[*PRODUCT_FILTERS, PAGE], responses={200: AdminProductSerializer(many=True)})
    def get(self, request):
        qs = _filtered_products(request)
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(
            AdminProductSerializer(page, many=True, context={"request": request}).data
        )

    @extend_schema(request=ProductCreateSerializer, responses={201: AdminProductDetailSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        """A new product and its first size (multipart for the photo)."""
        data = ProductCreateSerializer(data=_form(request))
        data.is_valid(raise_exception=True)
        variant = staff.create_product(**data.validated_data, gallery_files=gallery_files(request))
        return Response(_detail(request, variant.slug), status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin products"])
class AdminProductBulkDeleteView(AdminAPIView):
    @extend_schema(request=BulkDeleteSerializer, responses={200: BulkDeletedSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        """Delete several sizes (a product goes with its last size). Ordered ones stay and are listed in `failed`."""
        data = BulkDeleteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(staff.delete_sizes(data.validated_data["ids"]))


def _form(request):
    """Multipart sends "" for a cleared original price; JSON sends null. Treat both as null."""
    data = request.data
    if hasattr(data, "getlist") and data.get("compareAtPrice", data.get("compare_at_price")) == "":
        data = data.copy()
        for key in ("compareAtPrice", "compare_at_price"):
            if key in data:
                data[key] = None
    return data


def _detail(request, slug):
    variant = ProductVariant.objects.select_related("product__category", "product__merchant").get(slug=slug)
    return AdminProductDetailSerializer(variant, context={"request": request}).data


@extend_schema(tags=["admin products"])
class AdminProductDetailView(AdminAPIView):
    def _variant(self, slug):
        variant = (
            ProductVariant.objects.select_related("product__category", "product__merchant").filter(slug=slug).first()
        )
        if variant is None:
            raise Http404
        return variant

    @extend_schema(responses={200: AdminProductDetailSerializer})
    def get(self, request, slug):
        return Response(_detail(request, self._variant(slug).slug))

    @extend_schema(request=ProductDetailsSerializer, responses={200: AdminProductDetailSerializer, 400: FIELD_ERRORS})
    def patch(self, request, slug):
        """Any field of the basic edit (name, spec, price, compareAtPrice, stock, status) or of the full form.
        Family fields (brand, category, store, specs, …) and status apply to every size of the product."""
        variant = self._variant(slug)
        form = _form(request)
        basic = ProductEditSerializer(data=form, partial=True)
        details = ProductDetailsSerializer(data=form, partial=True)
        basic_ok, details_ok = basic.is_valid(), details.is_valid()
        if not (basic_ok and details_ok):
            raise ValidationError({**details.errors, **basic.errors})
        with transaction.atomic():
            if basic.validated_data:
                services.update_product(variant, basic.to_edit())
            if details.validated_data:
                variant = staff.update_details(variant, **details.validated_data, gallery_files=gallery_files(request))
        variant.refresh_from_db()
        return Response(_detail(request, variant.slug))

    @extend_schema(responses={204: None})
    def delete(self, request, slug):
        """Delete this size (the last size deletes the product). Refused once it has been ordered."""
        staff.delete_size(self._variant(slug))
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["admin products"])
class AdminProductDuplicateView(AdminAPIView):
    @extend_schema(request=None, responses={201: AdminProductDetailSerializer, 400: FIELD_ERRORS})
    def post(self, request, slug):
        """A hidden copy of this size as a product of its own, to edit and publish."""
        new = staff.duplicate_product(get_object_or_404(ProductVariant, slug=slug))
        return Response(_detail(request, new.slug), status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin products"])
class AdminProductSizeView(AdminAPIView):
    @extend_schema(request=SizeCreateSerializer, responses={201: AdminProductDetailSerializer, 400: FIELD_ERRORS})
    def post(self, request, slug):
        """Another size of this product (e.g. 512GB next to 256GB)."""
        variant = get_object_or_404(ProductVariant, slug=slug)
        data = SizeCreateSerializer(data=_form(request))
        data.is_valid(raise_exception=True)
        new = staff.add_size(variant, **data.validated_data)
        return Response(_detail(request, new.slug), status=status.HTTP_201_CREATED)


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
        parameters=[OpenApiParameter("provider", OpenApiTypes.STR, enum=["sasapay", "paystack", "collected"]),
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
