"""Information pages (/about, /returns…) and the site's contact details: public reads and /admin editing.

Administrators only (roles.py: /api/admin/pages/ and /api/admin/site/ aren't given to other roles).
"""

import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.catalog.cache import cached
from apps.catalog.views import PublicView

from . import services
from .models import RESERVED_PAGE_SLUGS, SitePage, SiteSettings
from .serializers import ReorderSerializer

FIELD_ERRORS = OpenApiResponse(description="Field errors")
BAD_SLUG = "Use lowercase letters, numbers and dashes, like returns or delivery-info."
SLUG_TAKEN = "Another page already uses this web address."
SUMMARY_LONG = "Keep the summary under 200 characters."
CHOOSE_FOOTER = "Choose where the footer links to it."
SLUG_RESERVED = "The store already uses /{slug}. Choose another web address."
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _messages(message: str) -> dict:
    return {"required": message, "blank": message, "null": message, "invalid": message, "max_length": message}


# ---- Rules -----------------------------------------------------------------------------------------------


def _check_slug(slug: str, exclude: SitePage | None = None) -> None:
    if slug in RESERVED_PAGE_SLUGS:
        raise ValidationError({"slug": [SLUG_RESERVED.format(slug=slug)]})
    others = SitePage.objects.exclude(pk=exclude.pk) if exclude else SitePage.objects.all()
    if others.filter(slug=slug).exists():
        raise ValidationError({"slug": [SLUG_TAKEN]})


@transaction.atomic
def create_page(**fields) -> SitePage:
    _check_slug(fields["slug"])
    last = SitePage.objects.order_by("-sort_order").values_list("sort_order", flat=True).first()
    return SitePage.objects.create(sort_order=0 if last is None else last + 1, **fields)


@transaction.atomic
def update_page(page: SitePage, **fields) -> SitePage:
    if "slug" in fields and fields["slug"] != page.slug:
        _check_slug(fields["slug"], exclude=page)
    for key, value in fields.items():
        setattr(page, key, value)
    page.save()
    return page


# ---- Serializers -----------------------------------------------------------------------------------------


class FooterLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = SitePage
        fields = ["slug", "title", "footer"]


class SiteSerializer(serializers.ModelSerializer):
    """GET /api/site/: contact details, social links, the product Warranty tab text and the footer's page links."""

    pages = serializers.SerializerMethodField()
    google_analytics_id = serializers.SerializerMethodField()

    class Meta:
        model = SiteSettings
        fields = ["tagline", "phone", "email", "whatsapp", "address", "opening_hours", "instagram_url", "facebook_url",
                  "x_url", "tiktok_url", "warranty_text", "pages", "google_analytics_id"]  # fmt: skip

    def get_google_analytics_id(self, obj) -> str:
        from apps.integrations import config

        return config.get("GOOGLE_ANALYTICS_ID")

    def get_pages(self, obj) -> list[dict]:
        pages = SitePage.objects.filter(published=True).exclude(footer=SitePage.Footer.NONE)
        return FooterLinkSerializer(pages, many=True).data


class SiteSettingsInputSerializer(serializers.ModelSerializer):
    class Meta:
        model = SiteSettings
        fields = ["tagline", "phone", "email", "whatsapp", "address", "opening_hours", "instagram_url", "facebook_url",
                  "x_url", "tiktok_url", "warranty_text"]  # fmt: skip
        extra_kwargs = {
            "email": {"error_messages": {"invalid": "Enter an email address, like help@bigstore.co.ke."}},
            **{f: {"error_messages": {"invalid": "Enter the full web address, starting with https://"}}
               for f in ("instagram_url", "facebook_url", "x_url", "tiktok_url")},
        }  # fmt: skip

    def validate(self, attrs):
        return {k: v.strip() if isinstance(v, str) else v for k, v in attrs.items()}


class PageSerializer(serializers.ModelSerializer):
    """GET /api/pages/{slug}/ (published pages only)."""

    class Meta:
        model = SitePage
        fields = ["slug", "title", "summary", "body", "updated_at"]


class PageAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = SitePage
        fields = ["id", "slug", "title", "summary", "body", "footer", "published", "sort_order", "updated_at"]


class PageInputSerializer(serializers.Serializer):
    slug = serializers.CharField(max_length=60, error_messages=_messages(BAD_SLUG))
    title = serializers.CharField(
        max_length=80, error_messages=_messages("Enter the page title, like Returns & Refunds.")
    )
    summary = serializers.CharField(
        max_length=200, required=False, allow_blank=True, error_messages={"max_length": SUMMARY_LONG}
    )
    body = serializers.CharField(trim_whitespace=False, error_messages=_messages("Write the page text."))
    footer = serializers.ChoiceField(
        choices=SitePage.Footer.choices, required=False, error_messages={"invalid_choice": CHOOSE_FOOTER}
    )
    published = serializers.BooleanField(required=False)

    def validate_slug(self, value):
        value = value.strip().lower()
        if not _SLUG.match(value):
            raise serializers.ValidationError(BAD_SLUG)
        return value

    def validate_body(self, value):
        value = value.replace("\r\n", "\n").strip()
        if not value:
            raise serializers.ValidationError("Write the page text.")
        return value


# ---- Views -------------------------------------------------------------------------------------------------


@extend_schema(tags=["site"])
class SiteView(PublicView):
    @extend_schema(responses={200: SiteSerializer})
    @cached
    def get(self, request):
        return Response(SiteSerializer(SiteSettings.load()).data)


@extend_schema(tags=["site"])
class PageView(PublicView):
    @extend_schema(responses={200: PageSerializer, 404: None})
    @cached
    def get(self, request, slug):
        return Response(PageSerializer(get_object_or_404(SitePage, slug=slug, published=True)).data)


@extend_schema(tags=["admin website"])
class AdminSiteView(AdminAPIView):
    @extend_schema(responses={200: SiteSettingsInputSerializer})
    def get(self, request):
        return Response(SiteSettingsInputSerializer(SiteSettings.load()).data)

    @extend_schema(request=SiteSettingsInputSerializer, responses={200: SiteSettingsInputSerializer, 400: FIELD_ERRORS})
    def put(self, request):
        """Any of the fields; the ones left out keep their value."""
        data = SiteSettingsInputSerializer(SiteSettings.load(), data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        return Response(SiteSettingsInputSerializer(data.save()).data)


@extend_schema(tags=["admin website"])
class AdminPageListView(AdminAPIView):
    @extend_schema(responses={200: PageAdminSerializer(many=True)})
    def get(self, request):
        return Response(PageAdminSerializer(SitePage.objects.all(), many=True).data)

    @extend_schema(request=PageInputSerializer, responses={201: PageAdminSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = PageInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(PageAdminSerializer(create_page(**data.validated_data)).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin website"])
class AdminPageDetailView(AdminAPIView):
    @extend_schema(request=PageInputSerializer, responses={200: PageAdminSerializer, 400: FIELD_ERRORS})
    def patch(self, request, pk):
        page = get_object_or_404(SitePage, pk=pk)
        data = PageInputSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        return Response(PageAdminSerializer(update_page(page, **data.validated_data)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        get_object_or_404(SitePage, pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["admin website"])
class AdminPageOrderView(AdminAPIView):
    @extend_schema(request=ReorderSerializer, responses={200: PageAdminSerializer(many=True), 400: FIELD_ERRORS})
    def put(self, request):
        """The footer order: every page's id, once."""
        data = ReorderSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(PageAdminSerializer(services.reorder(SitePage, data.validated_data["ids"]), many=True).data)
