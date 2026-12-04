from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.accounts.models import StaffRole
from apps.core.pagination import Standard

from . import services
from . import payouts
from .models import Merchant, Payout
from .serializers import (
    COMMISSION_ADMIN_ONLY,
    MerchantInputSerializer,
    MerchantSerializer,
    PayoutInputSerializer,
    PayoutSerializer,
    StatementSerializer,
    StoreBalanceSerializer,
)

FIELD_ERRORS = OpenApiResponse(description="Field errors")


def _out(request, merchant):
    return MerchantSerializer(merchant, context={"request": request}).data


def _valid(request, partial=False) -> dict:
    data = MerchantInputSerializer(data=request.data, partial=partial)
    data.is_valid(raise_exception=True)
    fields = dict(data.validated_data)
    if "commission_rate" in fields and request.user.staff_role != StaffRole.ADMIN:
        raise ValidationError({"commission_rate": [COMMISSION_ADMIN_ONLY]})
    return fields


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
        fields = _valid(request)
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
        merchant = services.update_merchant(merchant, **_valid(request, partial=True))
        return Response(_out(request, merchant))

    @extend_schema(responses={204: None, 400: FIELD_ERRORS})
    def delete(self, request, slug):
        """Only a store with no products, orders or payouts; otherwise pause it."""
        services.delete_merchant(get_object_or_404(Merchant, slug=slug))
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---- Payouts (administrators only: roles.py) ---------------------------------------------------------


@extend_schema(tags=["admin payouts"])
class AdminPayoutView(AdminAPIView):
    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        """`stores`: each store's delivered sales, commission, earnings, payouts and balance owed; `totals`."""
        rows = payouts.balances()
        keys = ("sales", "commission", "net", "paid", "balance")
        return Response({
            "stores": StoreBalanceSerializer(rows, many=True).data,
            "totals": {k: sum(r[k] for r in rows) for k in keys},
        })  # fmt: skip

    @extend_schema(request=PayoutInputSerializer, responses={201: PayoutSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        """Record money paid to a store. It can't be more than the store's balance."""
        data = PayoutInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        merchant = Merchant.objects.filter(slug=fields.pop("merchant")).first()
        if merchant is None:
            raise ValidationError({"merchant": ["Choose the store."]})
        payout = payouts.record_payout(merchant, by=request.user, **fields)
        return Response(PayoutSerializer(payout).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin payouts"])
class AdminPayoutHistoryView(AdminAPIView):
    @extend_schema(
        parameters=[OpenApiParameter("merchant", OpenApiTypes.STR), OpenApiParameter("page", OpenApiTypes.INT)],
        responses={200: PayoutSerializer(many=True)},
    )
    def get(self, request):
        qs = Payout.objects.select_related("merchant", "recorded_by")
        if request.query_params.get("merchant"):
            qs = qs.filter(merchant__slug=request.query_params["merchant"])
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(PayoutSerializer(page, many=True).data)


@extend_schema(tags=["admin payouts"])
class AdminPayoutDetailView(AdminAPIView):
    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        """Remove a payout recorded by mistake (the store's balance goes back up)."""
        get_object_or_404(Payout, pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["admin payouts"])
class AdminStatementView(AdminAPIView):
    @extend_schema(
        parameters=[OpenApiParameter("month", OpenApiTypes.STR, required=True, description="YYYY-MM")],
        responses={200: StatementSerializer},
    )
    def get(self, request, slug):
        """One store's month: delivered orders (its items only), payouts, opening and closing balances."""
        merchant = get_object_or_404(Merchant, slug=slug)
        month = payouts.parse_month(request.query_params.get("month", ""))
        return Response(StatementSerializer(payouts.statement(merchant, month)).data)
