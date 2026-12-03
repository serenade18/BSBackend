from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.admin_api import AdminAPIView

from . import services
from .models import DeliveryRate
from .serializers import DeliveryRatesSerializer, QuoteRequestSerializer, QuoteSerializer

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
