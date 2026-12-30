from django.http import Http404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.admin_api import AdminAPIView
from apps.core.pagination import Standard

from . import services
from .models import VatSettings
from .serializers import OrderCreateSerializer, OrderSerializer, PublicVatSerializer, VatSettingsSerializer
from .throttles import GuestOrderLookupThrottle, PlaceOrderThrottle

FIELD_ERRORS = OpenApiResponse(description="Field errors")


def _out(request, order, code=status.HTTP_200_OK):
    return Response(OrderSerializer(order, context={"request": request}).data, status=code)


@extend_schema(tags=["orders"])
class OrderListView(APIView):
    """POST: anyone (guest checkout, or signed in as a buyer). GET: the signed-in buyer's orders."""

    def get_permissions(self):
        return [IsAuthenticated()] if self.request.method == "GET" else []

    def get_throttles(self):
        return [PlaceOrderThrottle()] if self.request.method == "POST" else []

    @extend_schema(
        parameters=[OpenApiParameter("status", OpenApiTypes.STR, enum=["open", "done"])],
        responses={200: OrderSerializer(many=True)},
    )
    def get(self, request):
        orders = services.buyer_orders(request.user, request.query_params.get("status"))
        paginator = Standard()
        page = paginator.paginate_queryset(orders, request, view=self)
        return paginator.get_paginated_response(OrderSerializer(page, many=True, context={"request": request}).data)

    @extend_schema(request=OrderCreateSerializer, responses={201: OrderSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = OrderCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        order = services.create_order(
            services.NewOrder(
                items=v["items"],
                name=v["contact"]["name"],
                email=v["contact"]["email"],
                phone=v["contact"]["phone"],
                delivery_method=v["delivery"]["method"],
                county=v["delivery"]["county"],
                town=v["delivery"]["town"].strip(),
                address=v["delivery"]["address"].strip(),
                notes=v["delivery"]["notes"],
                pickup_point=v["delivery"]["pickup_point"],
                payment_method=v["payment"]["method"],
                payment_phone=v["payment"]["phone"],
                save_address=v["save_address"],
                coupon=v["coupon"] or "",
                expected_total=v["expected_total"],
            ),
            user=request.user,
            request=request,
        )
        return _out(request, order, status.HTTP_201_CREATED)


@extend_schema(tags=["orders"])
class OrderDetailView(APIView):
    """The owner, a guest passing ?email= with the order's contact email, or ?k= from a texted or emailed link.
    Anyone else: 404.
    The checkout page polls this every 3 seconds while the order is awaiting payment."""

    permission_classes = []
    throttle_classes = [GuestOrderLookupThrottle]

    @extend_schema(
        parameters=[OpenApiParameter("email", OpenApiTypes.STR), OpenApiParameter("k", OpenApiTypes.STR)],
        responses={200: OrderSerializer},
    )
    def get(self, request, number):
        order = services.find_for_viewer(
            number, request.user, request.query_params.get("email"), request.query_params.get("k")
        )
        if order is None:
            raise Http404
        if order.status == "awaiting_payment" and order.payment_method == "card":
            # The buyer has probably just come back from Paystack's page: verify now
            from apps.payments.services import refresh_card_payment

            refresh_card_payment(order)
            order = services.find_for_viewer(
                number, request.user, request.query_params.get("email"), request.query_params.get("k")
            )
        return _out(request, order)


@extend_schema(tags=["orders"])
class OrderCancelView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=None, responses={200: OrderSerializer, 400: OpenApiResponse(description=services.CANT_CANCEL)}
    )
    def post(self, request, number):
        order = services.find_for_viewer(number, request.user)
        if order is None:
            raise Http404
        try:
            order = services.cancel_by_buyer(order, request.user)
        except services.TransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return _out(request, services.find_for_viewer(number, request.user))


@extend_schema(tags=["orders"])
class VatView(APIView):
    """Whether prices include VAT, and the rate, for checkout."""

    authentication_classes = []
    permission_classes = []

    @extend_schema(responses={200: PublicVatSerializer})
    def get(self, request):
        return Response(PublicVatSerializer(VatSettings.get_solo()).data)


@extend_schema(tags=["admin settings"])
class AdminVatView(AdminAPIView):
    @extend_schema(responses={200: VatSettingsSerializer})
    def get(self, request):
        return Response(VatSettingsSerializer(VatSettings.get_solo()).data)

    @extend_schema(request=VatSettingsSerializer, responses={200: VatSettingsSerializer, 400: FIELD_ERRORS})
    def put(self, request):
        """Applies to orders placed from now on; earlier orders keep what they had."""
        data = VatSettingsSerializer(VatSettings.get_solo(), data=request.data)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)
