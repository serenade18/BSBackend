from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.catalog.cache import cached
from apps.catalog.views import PublicView

from . import services
from .models import HeroSlide, PromoBanner
from .serializers import (
    HeroSlideAdminSerializer,
    HeroSlideInputSerializer,
    HomeSerializer,
    PromoBannerAdminSerializer,
    PromoBannerInputSerializer,
    ReorderSerializer,
)


@extend_schema(tags=["content"])
class HomeView(PublicView):
    """Everything the home page shows, in one call. Cached 5 minutes; cleared when content or the catalogue changes."""

    @extend_schema(responses={200: HomeSerializer})
    @cached
    def get(self, request):
        return Response(HomeSerializer(services.home(), context={"request": request}).data)


# ---- /admin: staff edit hero slides and promo banners ----------------------------------------------------

FIELD_ERRORS = OpenApiResponse(description="Field errors")


def _staff_views(model, out_serializer, in_serializer, create, update, tag):
    """List + create, edit + delete, and reorder views for one kind of home page item."""

    def out(request, obj):
        return out_serializer(obj, context={"request": request}).data

    @extend_schema(tags=[tag])
    class ListView(AdminAPIView):
        @extend_schema(responses={200: out_serializer(many=True)})
        def get(self, request):
            return Response(out_serializer(model.objects.all(), many=True, context={"request": request}).data)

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
            services.delete_item(get_object_or_404(model, pk=pk))
            return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(tags=[tag])
    class OrderView(AdminAPIView):
        @extend_schema(request=ReorderSerializer, responses={200: out_serializer(many=True), 400: FIELD_ERRORS})
        def put(self, request):
            data = ReorderSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            items = services.reorder(model, data.validated_data["ids"])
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
