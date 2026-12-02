from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .serializers import CartInputSerializer, CartLineInputSerializer, CartLineSerializer


def _lines(request):
    data = CartInputSerializer(data=request.data, child=CartLineInputSerializer())
    data.is_valid(raise_exception=True)
    return data.validated_data


def _out(items):
    return Response(CartLineSerializer(items, many=True).data)


@extend_schema(tags=["cart"])
class CartView(APIView):
    """A signed-in buyer's cart (buyer sessions only; admins don't shop)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: CartLineSerializer(many=True)})
    def get(self, request):
        return _out(services.get_cart(request.user))

    @extend_schema(
        request=CartLineInputSerializer(many=True),
        responses={200: CartLineSerializer(many=True), 400: OpenApiResponse(description="Field errors")},
    )
    def put(self, request):
        return _out(services.replace_cart(request.user, _lines(request)))


@extend_schema(tags=["cart"])
class CartMergeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=CartLineInputSerializer(many=True),
        responses={200: CartLineSerializer(many=True), 400: OpenApiResponse(description="Field errors")},
    )
    def post(self, request):
        return _out(services.merge_cart(request.user, _lines(request)))
