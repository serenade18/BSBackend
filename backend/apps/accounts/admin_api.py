"""Base for every /api/admin/ view: the admin session (separate cookies from the store) and staff only."""

from rest_framework.views import APIView

from apps.core.permissions import IsStaff

from .authentication import AdminCookieJWTAuthentication


class AdminOnly:
    """Mixin form, for subclassing an existing view (put it first)."""

    authentication_classes = [AdminCookieJWTAuthentication]
    permission_classes = [IsStaff]


class AdminAPIView(AdminOnly, APIView):
    pass
