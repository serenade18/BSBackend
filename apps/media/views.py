import mimetypes

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView
from apps.core.pagination import Standard

from . import services
from .models import MediaFile
from .serializers import MediaFileSerializer, UploadSerializer


class LibraryPage(Standard):
    page_size = 40


@extend_schema(tags=["admin media"])
class MediaListView(AdminAPIView):
    """The library, newest first, 40 a page. POST adds an image (the same image twice is kept once)."""

    @extend_schema(
        parameters=[OpenApiParameter("q", str, description="Part of the file name"), OpenApiParameter("page", int)],
        responses={200: MediaFileSerializer(many=True)},
    )
    def get(self, request):
        qs = MediaFile.objects.select_related("uploaded_by")
        if q := request.query_params.get("q", "").strip():
            qs = qs.filter(name__icontains=q)
        pager = LibraryPage()
        page = pager.paginate_queryset(qs, request, view=self)
        return pager.get_paginated_response(MediaFileSerializer(page, many=True, context={"request": request}).data)

    @extend_schema(
        request=UploadSerializer,
        responses={
            201: MediaFileSerializer,
            200: MediaFileSerializer,
            400: OpenApiResponse(description="Field errors"),
        },
    )
    def post(self, request):
        data = UploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        obj, created = services.add_file(data.validated_data["file"], request.user)
        body = MediaFileSerializer(obj, context={"request": request}).data
        return Response(body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@extend_schema(tags=["admin media"])
class MediaDetailView(AdminAPIView):
    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        services.delete_file(get_object_or_404(MediaFile, pk=pk))
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["admin media"])
class MediaFileView(AdminAPIView):
    """The image's bytes, so /admin can copy a library image into a product, banner or logo."""

    @extend_schema(responses={(200, "image/*"): OpenApiResponse(description="The image")})
    def get(self, request, pk):
        obj = get_object_or_404(MediaFile, pk=pk)
        content_type = mimetypes.guess_type(obj.file.name)[0] or "application/octet-stream"
        return FileResponse(obj.file.open("rb"), content_type=content_type, filename=obj.name)
