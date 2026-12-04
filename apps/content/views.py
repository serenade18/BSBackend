from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.catalog.cache import cached
from apps.catalog.views import PublicView

from . import services
from .models import Brand, CategoryTile, CategoryTileImage, HeroSlide, NewsPost, PromoBanner
from .serializers import (
    BrandAdminSerializer,
    BrandInputSerializer,
    CategoryTileAdminSerializer,
    CategoryTileInputSerializer,
    HeroSlideAdminSerializer,
    HeroSlideInputSerializer,
    HomeSerializer,
    NewsPostAdminSerializer,
    NewsPostDetailSerializer,
    NewsPostInputSerializer,
    NewsPostSerializer,
    PromoBannerAdminSerializer,
    PromoBannerInputSerializer,
    ReorderSerializer,
    TileImageAdminSerializer,
    TileImageInputSerializer,
)


@extend_schema(tags=["content"])
class HomeView(PublicView):
    """Everything the home page shows, in one call. Cached 5 minutes; cleared when content or the catalogue changes."""

    @extend_schema(responses={200: HomeSerializer})
    @cached
    def get(self, request):
        return Response(HomeSerializer(services.home(), context={"request": request}).data)


@extend_schema(tags=["content"])
class NewsListView(PublicView):
    """Every published news post, newest first (the /news page)."""

    @extend_schema(responses={200: NewsPostSerializer(many=True)})
    def get(self, request):
        return Response(NewsPostSerializer(services.published_news(), many=True, context={"request": request}).data)


@extend_schema(tags=["content"])
class NewsDetailView(PublicView):
    """One published news post, with its text (/news/{slug})."""

    @extend_schema(responses={200: NewsPostDetailSerializer})
    def get(self, request, slug):
        post = get_object_or_404(services.published_news(), slug=slug)
        return Response(NewsPostDetailSerializer(post, context={"request": request}).data)


# ---- /admin: staff edit the home page content -------------------------------------------------------------

FIELD_ERRORS = OpenApiResponse(description="Field errors")


def _staff_views(model, out_serializer, in_serializer, create, update, tag, *, delete=None, queryset=None):
    """List + create, edit + delete, and reorder views for one kind of home page item."""
    delete = delete or services.delete_item
    queryset = queryset or model.objects.all

    def out(request, obj):
        return out_serializer(obj, context={"request": request}).data

    @extend_schema(tags=[tag])
    class ListView(AdminAPIView):
        @extend_schema(responses={200: out_serializer(many=True)})
        def get(self, request):
            return Response(out_serializer(queryset(), many=True, context={"request": request}).data)

        @extend_schema(request=in_serializer, responses={201: out_serializer, 400: FIELD_ERRORS})
        def post(self, request):
            data = in_serializer(data=request.data)
            data.is_valid(raise_exception=True)
            return Response(out(request, create(**data.validated_data)), status=status.HTTP_201_CREATED)

    @extend_schema(tags=[tag])
    class DetailView(AdminAPIView):
        @extend_schema(request=in_serializer, responses={200: out_serializer, 400: FIELD_ERRORS})
        def patch(self, request, pk):
            obj = get_object_or_404(model, pk=pk)
            data = in_serializer(data=request.data, partial=True)
            data.is_valid(raise_exception=True)
            return Response(out(request, update(obj, **data.validated_data)))

        @extend_schema(responses={204: None})
        def delete(self, request, pk):
            delete(get_object_or_404(model, pk=pk))
            return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(tags=[tag])
    class OrderView(AdminAPIView):
        @extend_schema(request=ReorderSerializer, responses={200: out_serializer(many=True), 400: FIELD_ERRORS})
        def put(self, request):
            data = ReorderSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            ids = data.validated_data["ids"]
            items = services.reorder(model, ids)
            items = list(queryset().filter(pk__in=ids))  # fresh, with related rows, in the new order
            items.sort(key=lambda obj: ids.index(obj.pk))
            return Response(out_serializer(items, many=True, context={"request": request}).data)

    for view, suffix in ((ListView, "List"), (DetailView, "Detail"), (OrderView, "Order")):
        view.__name__ = view.__qualname__ = f"Admin{model.__name__}{suffix}View"
    return ListView, DetailView, OrderView


AdminHeroSlideListView, AdminHeroSlideDetailView, AdminHeroSlideOrderView = _staff_views(
    HeroSlide, HeroSlideAdminSerializer, HeroSlideInputSerializer,
    services.create_hero_slide, services.update_hero_slide, "admin content",
)  # fmt: skip
AdminPromoBannerListView, AdminPromoBannerDetailView, AdminPromoBannerOrderView = _staff_views(
    PromoBanner, PromoBannerAdminSerializer, PromoBannerInputSerializer,
    services.create_promo_banner, services.update_promo_banner, "admin content",
)  # fmt: skip
AdminCategoryTileListView, AdminCategoryTileDetailView, AdminCategoryTileOrderView = _staff_views(
    CategoryTile, CategoryTileAdminSerializer, CategoryTileInputSerializer,
    services.create_category_tile, services.update_category_tile, "admin content",
    delete=services.delete_category_tile,
    queryset=lambda: CategoryTile.objects.select_related("category").prefetch_related(
        Prefetch("images", queryset=CategoryTileImage.objects.order_by("sort_order", "id"))
    ),
)  # fmt: skip
AdminBrandListView, AdminBrandDetailView, AdminBrandOrderView = _staff_views(
    Brand, BrandAdminSerializer, BrandInputSerializer, services.create_brand, services.update_brand, "admin content",
)  # fmt: skip
# News posts are ordered by date (newest first), so they have no order view
AdminNewsPostListView, AdminNewsPostDetailView, _ = _staff_views(
    NewsPost, NewsPostAdminSerializer, NewsPostInputSerializer,
    services.create_news_post, services.update_news_post, "admin content",
)  # fmt: skip


@extend_schema(tags=["admin content"])
class AdminTileImageListView(AdminAPIView):
    """Add a product cut-out to a tile."""

    @extend_schema(request=TileImageInputSerializer, responses={201: TileImageAdminSerializer, 400: FIELD_ERRORS})
    def post(self, request, tile_pk):
        tile = get_object_or_404(CategoryTile, pk=tile_pk)
        data = TileImageInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        image = services.add_tile_image(tile, **data.validated_data)
        return Response(TileImageAdminSerializer(image, context={"request": request}).data, status=201)


@extend_schema(tags=["admin content"])
class AdminTileImageDetailView(AdminAPIView):
    """Replace a cut-out's image or move it (layout), or remove it."""

    @extend_schema(request=TileImageInputSerializer, responses={200: TileImageAdminSerializer, 400: FIELD_ERRORS})
    def patch(self, request, tile_pk, pk):
        tile_image = get_object_or_404(CategoryTileImage, pk=pk, tile_id=tile_pk)
        data = TileImageInputSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        tile_image = services.update_tile_image(tile_image, **data.validated_data)
        return Response(TileImageAdminSerializer(tile_image, context={"request": request}).data)

    @extend_schema(responses={204: None})
    def delete(self, request, tile_pk, pk):
        services.delete_item(get_object_or_404(CategoryTileImage, pk=pk, tile_id=tile_pk))
        return Response(status=status.HTTP_204_NO_CONTENT)
