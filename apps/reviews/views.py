from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.accounts.admin_api import AdminAPIView
from apps.catalog import services as catalog
from apps.catalog.cache import cached
from apps.catalog.views import PublicView
from apps.core.pagination import Standard
from apps.orders import services as orders
from apps.orders.throttles import GuestOrderLookupThrottle

from . import services
from .models import Review

GUEST = [OpenApiParameter("email", OpenApiTypes.STR), OpenApiParameter("k", OpenApiTypes.STR)]
SORTS = {
    "newest": ["-created_at", "-id"],
    "highest": ["-rating", "-created_at", "-id"],
    "lowest": ["rating", "-created_at", "-id"],
}


class ReviewSerializer(serializers.ModelSerializer):
    """What shoppers see: no email, no order number."""

    class Meta:
        model = Review
        fields = ["id", "name", "bought", "rating", "text", "created_at", "reply"]


class ReviewPage(PageNumberPagination):
    page_size = 6


@extend_schema(tags=["reviews"])
class ProductReviewsView(PublicView):
    @extend_schema(
        parameters=[
            OpenApiParameter("stars", OpenApiTypes.INT, description="Only this many stars"),
            OpenApiParameter("sort", OpenApiTypes.STR, enum=list(SORTS)),
            OpenApiParameter("page", OpenApiTypes.INT),
        ],
        responses={200: ReviewSerializer(many=True)},
    )
    @cached
    def get(self, request, slug):
        """A product's published reviews (shared by its sizes), with how many gave each number of stars."""
        variant = catalog.get_visible_variant(slug)
        if variant is None:
            raise Http404
        product = variant.product
        found = services.published(product).order_by(*SORTS.get(request.query_params.get("sort"), SORTS["newest"]))
        wanted = request.query_params.get("stars")
        if wanted in ("1", "2", "3", "4", "5"):
            found = found.filter(rating=int(wanted))
        paginator = ReviewPage()
        page = paginator.paginate_queryset(found, request, view=self)
        return Response(
            {
                "rating": product.rating,
                "total": product.review_count,
                "stars": services.stars(product),
                "count": paginator.page.paginator.count,
                "more": paginator.page.has_next(),
                "results": ReviewSerializer(page, many=True).data,
            }
        )


class ReviewThrottle(SimpleRateThrottle):
    scope = "review"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}

    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class NewReviewSerializer(serializers.Serializer):
    STARS = "Choose from 1 to 5 stars."
    LONG = "Keep it under 1,500 characters."
    product_id = serializers.IntegerField(min_value=1)
    rating = serializers.IntegerField(
        min_value=1, max_value=5,
        error_messages=dict.fromkeys(("required", "null", "invalid", "min_value", "max_value"), STARS),
    )  # fmt: skip
    text = serializers.CharField(
        max_length=1500, required=False, allow_blank=True, default="", error_messages={"max_length": LONG}
    )


def _mine(order) -> list[dict]:
    return [
        {
            "product_id": item.variant_id,
            "name": item.name,
            "image": item.image_url,
            "shown_as": services.public_name(order.name),
            "review": {"rating": review.rating, "text": review.text, "status": review.status} if review else None,
        }
        for item, review in services.reviewable(order)
    ]


@extend_schema(tags=["reviews"])
class OrderReviewsView(APIView):
    """The buyer's own ratings for an order. Opened like the order itself: the owner, a guest's ?email=, or ?k= from
    a texted or emailed link."""

    permission_classes = []
    throttle_classes = [GuestOrderLookupThrottle, ReviewThrottle]

    def _order(self, request, number):
        params = request.query_params
        order = orders.find_for_viewer(number, request.user, params.get("email"), params.get("k"))
        if order is None:
            raise Http404
        return order

    @extend_schema(parameters=GUEST, responses={200: OpenApiResponse(description="Empty until it's delivered")})
    def get(self, request, number):
        return Response(_mine(self._order(request, number)))

    @extend_schema(
        parameters=GUEST, request=NewReviewSerializer, responses={200: OpenApiResponse(description="As GET")}
    )
    def post(self, request, number):
        order = self._order(request, number)
        data = NewReviewSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.save(order, **data.validated_data)
        return Response(_mine(order))


class AdminReviewSerializer(serializers.ModelSerializer):
    product = serializers.CharField(source="product.name", read_only=True)
    product_slug = serializers.SerializerMethodField()
    order = serializers.CharField(source="order.number", read_only=True)

    class Meta:
        model = Review
        fields = ["id", "product", "product_slug", "order", "name", "bought", "rating", "text", "status", "reply",
                  "replied_at", "created_at", "updated_at"]  # fmt: skip
        read_only_fields = ["id", "name", "bought", "rating", "text", "replied_at", "created_at", "updated_at"]

    def get_product_slug(self, obj) -> str | None:
        first = next(iter(obj.product.variants.all()), None)
        return first.slug if first else None

    def update(self, obj, data):
        """Staff publish, hide and answer. They can't change the stars or the words."""
        if "status" in data:
            obj.status = data["status"]
        if "reply" in data:
            services.reply(obj, data["reply"])
        obj.save()
        return obj


@extend_schema(tags=["admin reviews"])
class AdminReviewListView(AdminAPIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR, enum=["all", *Review.Status.values]),
            OpenApiParameter("q", OpenApiTypes.STR, description="Product, buyer's name, order number or words"),
            OpenApiParameter("page", OpenApiTypes.INT),
        ],
        responses={200: AdminReviewSerializer(many=True)},
    )
    def get(self, request):
        found = services.search(request.query_params.get("q", ""))
        counts = dict(found.order_by().values_list("status").annotate(n=Count("id")))
        counts = {"all": sum(counts.values()), **{s: counts.get(s, 0) for s in Review.Status.values}}
        status = request.query_params.get("status")
        if status in Review.Status.values:
            found = found.filter(status=status)
        paginator = Standard()
        page = paginator.paginate_queryset(found.order_by("-updated_at", "-id"), request, view=self)
        response = paginator.get_paginated_response(AdminReviewSerializer(page, many=True).data)
        response.data["counts"] = counts
        return response


@extend_schema(tags=["admin reviews"])
class AdminReviewView(AdminAPIView):
    @extend_schema(request=AdminReviewSerializer, responses={200: AdminReviewSerializer})
    def patch(self, request, pk):
        review = get_object_or_404(services.search(""), pk=pk)
        data = AdminReviewSerializer(review, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)
