"""Base for every /api/admin/ view: the admin session (separate cookies from the store), staff only, and only
what the account's role opens (roles.py)."""

from rest_framework.views import APIView

from apps.core.permissions import IsStaff

from .authentication import AdminCookieJWTAuthentication
from .roles import HasStaffRole


class AdminOnly:
    """Mixin form, for subclassing an existing view (put it first)."""

    authentication_classes = [AdminCookieJWTAuthentication]
    permission_classes = [IsStaff, HasStaffRole]


class AdminAPIView(AdminOnly, APIView):
    pass
