from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.admin_api import AdminAPIView

from . import services
from .models import DeliveryRate, PayOnDelivery, PickupPoint
from .serializers import (
    DeliveryRatesSerializer,
    PayOnDeliverySerializer,
    PickupPointSerializer,
    PublicPointSerializer,
    QuoteRequestSerializer,
    QuoteSerializer,
)

FIELD_ERRORS = OpenApiResponse(description="Field errors")


class PublicView(APIView):
    authentication_classes = []
    permission_classes = []


@extend_schema(tags=["delivery"])
class DeliveryRatesView(PublicView):
    """The rates checkout shows (cached 5 minutes; saving them in /admin clears the cache)."""

    @extend_schema(responses={200: DeliveryRatesSerializer})
    def get(self, request):
        return Response(DeliveryRatesSerializer(services.rates()).data)


@extend_schema(tags=["delivery"])
class QuoteView(PublicView):
    @extend_schema(
        request=QuoteRequestSerializer,
        responses={200: QuoteSerializer, 400: OpenApiResponse(description="Field errors")},
    )
    def post(self, request):
        data = QuoteRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        q = services.quote_items(
            data.validated_data["method"], data.validated_data["county"], data.validated_data["items"]
        )
        return Response({"fee": q.fee, "eta": q.eta})


@extend_schema(tags=["admin settings"])
class AdminDeliveryRatesView(AdminAPIView):
    @extend_schema(responses={200: DeliveryRatesSerializer})
    def get(self, request):
        return Response(DeliveryRatesSerializer(services.rates()).data)

    @extend_schema(
        request=DeliveryRatesSerializer,
        responses={200: DeliveryRatesSerializer, 400: OpenApiResponse(description="Field errors")},
    )
    def put(self, request):

        data = DeliveryRatesSerializer(DeliveryRate.get_solo(), data=request.data)
        data.is_valid(raise_exception=True)
        data.save()  # clears the cached rates
        return Response(DeliveryRatesSerializer(services.rates()).data)


# ---- Pickup points and pay on delivery ------------------------------------------------------------------


@extend_schema(tags=["delivery"])
class PickupPointsView(PublicView):
    """The points buyers can choose, by county and town."""

    @extend_schema(responses={200: PublicPointSerializer(many=True)})
    def get(self, request):
        return Response(PublicPointSerializer(PickupPoint.objects.filter(active=True), many=True).data)


@extend_schema(tags=["delivery"])
class PayOnDeliveryView(PublicView):
    @extend_schema(responses={200: PayOnDeliverySerializer})
    def get(self, request):
        return Response(PayOnDeliverySerializer(PayOnDelivery.get_solo()).data)


@extend_schema(tags=["admin settings"])
class AdminPayOnDeliveryView(AdminAPIView):
    @extend_schema(responses={200: PayOnDeliverySerializer})
    def get(self, request):
        return Response(PayOnDeliverySerializer(PayOnDelivery.get_solo()).data)

    @extend_schema(request=PayOnDeliverySerializer, responses={200: PayOnDeliverySerializer, 400: FIELD_ERRORS})
    def put(self, request):
        data = PayOnDeliverySerializer(PayOnDelivery.get_solo(), data=request.data)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)


def _points():
    return PickupPoint.objects.annotate(
        orders=Count("orders_here", filter=~Q(orders_here__status="cancelled")),
        waiting=Count("orders_here", filter=Q(orders_here__status="shipped")),
    ).order_by(*PickupPoint._meta.ordering)  # counting drops the default order


@extend_schema(tags=["admin settings"])
class AdminPickupPointListView(AdminAPIView):
    @extend_schema(responses={200: PickupPointSerializer(many=True)})
    def get(self, request):
        return Response(PickupPointSerializer(_points(), many=True).data)

    @extend_schema(request=PickupPointSerializer, responses={201: PickupPointSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = PickupPointSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data, status=status.HTTP_201_CREATED)


class PointRowsSerializer(serializers.Serializer):
    points = serializers.ListField(child=serializers.DictField(), min_length=1, max_length=1000)


@extend_schema(tags=["admin settings"])
class AdminPickupPointImportView(AdminAPIView):
    """Many points at once, from a pasted list. A point that already exists (same operator, county, town and name) is
    updated. All or nothing: any bad row and nothing is saved."""

    @extend_schema(request=PointRowsSerializer, responses={200: PickupPointSerializer(many=True), 400: FIELD_ERRORS})
    def post(self, request):
        data = PointRowsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        problems, added, updated = [], 0, 0
        with transaction.atomic():
            for number, row in enumerate(data.validated_data["points"], start=1):
                key = {f"{k}__iexact": str(row.get(k) or "").strip() for k in ("operator", "county", "town", "name")}
                known = PickupPoint.objects.filter(**key).first()
                item = PickupPointSerializer(known, data=row, partial=known is not None)
                if not item.is_valid():
                    message = next(iter(item.errors.values()))[0]
                    problems.append({"row": number, "name": str(row.get("name") or ""), "error": str(message)})
                    continue
                item.save()
                added, updated = (added, updated + 1) if known else (added + 1, updated)
            if problems:
                transaction.set_rollback(True)
        if problems:
            return Response({"problems": problems}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"added": added, "updated": updated, "points": PickupPointSerializer(_points(), many=True).data}
        )


@extend_schema(tags=["admin settings"])
class AdminPickupPointDetailView(AdminAPIView):
    @extend_schema(request=PickupPointSerializer, responses={200: PickupPointSerializer, 400: FIELD_ERRORS})
    def patch(self, request, pk):
        data = PickupPointSerializer(get_object_or_404(_points(), pk=pk), data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        """Orders keep the name and address they were placed with."""
        get_object_or_404(PickupPoint, pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
