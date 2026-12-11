"""/admin: brands and categories (list, add, edit, delete, reorder). Staff only."""

from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView

from . import staff
from .models import Brand, Category, CategoryGroup, CategoryHeroImage, Product
from .staff_serializers import (
    AdminBrandSerializer,
    AdminCategorySerializer,
    BulkDeletedSerializer,
    BulkDeleteSerializer,
    CatalogBrandInputSerializer,
    CategoryInputSerializer,
    UploadField,
)

FIELD_ERRORS = OpenApiResponse(description="Field errors")


def _brand_row(request, brand: Brand) -> dict:
    row = next(r for r in staff.brand_rows() if r["brand"].pk == brand.pk)
    return AdminBrandSerializer(row, context={"request": request}).data


@extend_schema(tags=["admin catalogue"])
class AdminBrandListView(AdminAPIView):
    @extend_schema(responses={200: AdminBrandSerializer(many=True)})
    def get(self, request):
        """Every brand with its product counts and the stores that sell it, by name."""
        return Response(AdminBrandSerializer(staff.brand_rows(), many=True, context={"request": request}).data)

    @extend_schema(request=CatalogBrandInputSerializer, responses={201: AdminBrandSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = CatalogBrandInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        brand = staff.create_brand(name=v["name"], logo=v.get("logo"))
        return Response(_brand_row(request, brand), status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin catalogue"])
class AdminBrandDetailView(AdminAPIView):
    @extend_schema(request=CatalogBrandInputSerializer, responses={200: AdminBrandSerializer, 400: FIELD_ERRORS})
    def patch(self, request, slug):
        brand = get_object_or_404(Brand, slug=slug)
        data = CatalogBrandInputSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        brand = staff.update_brand(brand, **data.validated_data)
        return Response(_brand_row(request, brand))

    @extend_schema(responses={204: None})
    def delete(self, request, slug):
        staff.delete_brand(get_object_or_404(Brand, slug=slug))
        return Response(status=status.HTTP_204_NO_CONTENT)


def _categories():
    live = Q(products__status=Product.Status.ACTIVE, products__variants__listed=True)
    return (
        Category.objects.annotate(
            n_products=Count("products__variants", distinct=True),
            n_live=Count("products__variants", filter=live, distinct=True),
        )
        .prefetch_related(
            Prefetch("groups", queryset=CategoryGroup.objects.order_by("sort_order", "id")),
            Prefetch("hero_images", queryset=CategoryHeroImage.objects.order_by("sort_order", "id")),
        )
        .order_by("sort_order", "id")
    )  # Meta.ordering isn't applied to grouped (Count) queries


def _category_out(request, slug: str) -> dict:
    return AdminCategorySerializer(_categories().get(slug=slug), context={"request": request}).data


@extend_schema(tags=["admin catalogue"])
class AdminCategoryListView(AdminAPIView):
    @extend_schema(responses={200: AdminCategorySerializer(many=True)})
    def get(self, request):
        return Response(AdminCategorySerializer(_categories(), many=True, context={"request": request}).data)

    @extend_schema(request=CategoryInputSerializer, responses={201: AdminCategorySerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = CategoryInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        category = staff.create_category(**data.validated_data)
        return Response(_category_out(request, category.slug), status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin catalogue"])
class AdminCategoryDetailView(AdminAPIView):
    @extend_schema(responses={200: AdminCategorySerializer})
    def get(self, request, slug):
        get_object_or_404(Category, slug=slug)
        return Response(_category_out(request, slug))

    @extend_schema(request=CategoryInputSerializer, responses={200: AdminCategorySerializer, 400: FIELD_ERRORS})
    def patch(self, request, slug):
        category = get_object_or_404(Category, slug=slug)
        data = CategoryInputSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        staff.update_category(category, **data.validated_data)
        return Response(_category_out(request, slug))

    @extend_schema(responses={204: None})
    def delete(self, request, slug):
        staff.delete_category(get_object_or_404(Category, slug=slug))
        return Response(status=status.HTTP_204_NO_CONTENT)


class _SlugOrder(serializers.Serializer):
    ids = serializers.ListField(child=serializers.CharField(), allow_empty=True)


@extend_schema(tags=["admin catalogue"])
class AdminCategoryOrderView(AdminAPIView):
    @extend_schema(request=_SlugOrder, responses={200: AdminCategorySerializer(many=True), 400: FIELD_ERRORS})
    def put(self, request):
        """The display order: every category's id (slug), once."""
        data = _SlugOrder(data=request.data)
        data.is_valid(raise_exception=True)
        slugs = data.validated_data["ids"]
        pks = dict(Category.objects.filter(slug__in=slugs).values_list("slug", "pk"))
        staff.reorder(Category, [pks.get(s, s) for s in slugs])
        return Response(AdminCategorySerializer(_categories(), many=True, context={"request": request}).data)


@extend_schema(tags=["admin catalogue"])
class AdminCategoryBulkDeleteView(AdminAPIView):
    @extend_schema(request=BulkDeleteSerializer, responses={200: BulkDeletedSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        """Delete several categories. Ones that still have products stay and are listed in `failed`."""
        data = BulkDeleteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(staff.delete_categories(data.validated_data["ids"]))


class _HeroUpload(serializers.Serializer):
    image = UploadField("Upload the product cut-out.")


@extend_schema(tags=["admin catalogue"])
class AdminCategoryHeroImageView(AdminAPIView):
    """The product cut-outs in the category header on phones."""

    @extend_schema(request=_HeroUpload, responses={201: AdminCategorySerializer, 400: FIELD_ERRORS})
    def post(self, request, slug):
        category = get_object_or_404(Category, slug=slug)
        data = _HeroUpload(data=request.data)
        data.is_valid(raise_exception=True)
        staff.add_hero_image(category, data.validated_data["image"])
        return Response(_category_out(request, slug), status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin catalogue"])
class AdminCategoryHeroImageDetailView(AdminAPIView):
    @extend_schema(responses={200: AdminCategorySerializer})
    def delete(self, request, slug, pk):
        staff.delete_hero_image(get_object_or_404(CategoryHeroImage, pk=pk, category__slug=slug))
        return Response(_category_out(request, slug))
