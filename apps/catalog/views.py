from django.db.models import Prefetch
from django.http import Http404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .cache import cached
from .models import Category, CategoryGroup, CategoryHeroImage
from .serializers import CategorySerializer, ProductDetailSerializer, ProductSerializer


class PublicView(APIView):
    """Catalogue reads: anyone, no session needed."""

    authentication_classes = []
    permission_classes = []


def _categories():
    return Category.objects.prefetch_related(
        Prefetch("groups", queryset=CategoryGroup.objects.order_by("sort_order", "id")),
        Prefetch("hero_images", queryset=CategoryHeroImage.objects.order_by("sort_order", "id")),
    )


@extend_schema(tags=["catalog"])
class CategoryListView(PublicView):
    @extend_schema(responses={200: CategorySerializer(many=True)})
    @cached
    def get(self, request):
        return Response(CategorySerializer(_categories(), many=True, context={"request": request}).data)


@extend_schema(tags=["catalog"])
class CategoryDetailView(PublicView):
    @extend_schema(responses={200: CategorySerializer})
    @cached
    def get(self, request, slug):
        category = _categories().filter(slug=slug).first()
        if category is None:
            raise Http404
        return Response(CategorySerializer(category, context={"request": request}).data)


@extend_schema(tags=["catalog"])
class ProductListView(PublicView):
    @extend_schema(
        parameters=[
            OpenApiParameter("category", OpenApiTypes.STR, description="Category slug"),
            OpenApiParameter("best_seller", OpenApiTypes.BOOL, description="true: one card per best-selling product"),
            OpenApiParameter("deals", OpenApiTypes.BOOL, description="true: in a timed deal, ending soonest first"),
            OpenApiParameter("slugs", OpenApiTypes.STR, description="Comma-separated slugs, returned in that order"),
        ],
        responses={200: ProductSerializer(many=True)},
    )
    @cached
    def get(self, request):
        params = request.query_params
        slugs = params.get("slugs")
        variants = services.list_variants(
            category=params.get("category") or None,
            best_seller=params.get("best_seller", "").lower() in ("true", "1"),
            deals=params.get("deals", "").lower() in ("true", "1"),
            slugs=[s.strip() for s in slugs.split(",")] if slugs is not None else None,
        )
        return Response(ProductSerializer(variants, many=True, context={"request": request}).data)


@extend_schema(tags=["catalog"])
class ProductDetailView(PublicView):
    @extend_schema(responses={200: ProductDetailSerializer})
    @cached
    def get(self, request, slug):
        variant = services.get_visible_variant(slug)
        if variant is None:
            raise Http404
        return Response(ProductDetailSerializer(variant, context={"request": request}).data)
