"""/admin Staff & roles (administrators only, see roles.py) and accepting an invitation (public)."""

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.core.pagination import Standard

from . import staff
from . import services
from .admin_api import AdminAPIView
from .models import AdminSignIn, StaffInvite, User
from .staff_serializers import (
    AcceptInviteSerializer,
    AdminUserSerializer,
    InviteInfoSerializer,
    InviteInputSerializer,
    MemberInputSerializer,
    SignInSerializer,
    StaffInviteSerializer,
    StaffListSerializer,
    StaffMemberSerializer,
    role_rows,
)
from .throttles import StaffInviteThrottle
from .views import PublicAuthView, _signed_in

FIELD_ERRORS = OpenApiResponse(description="Field errors")


def _open_invites():
    from django.utils import timezone

    now = timezone.now()
    return StaffInvite.objects.filter(accepted_at=None, cancelled_at=None, expires_at__gt=now).select_related(
        "invited_by"
    )


def _member(public_id: str) -> User:
    return get_object_or_404(User, public_id=public_id, is_staff=True)


def _member_out(user: User) -> dict:
    return StaffMemberSerializer(staff.staff_members().get(pk=user.pk)).data


@extend_schema(tags=["admin staff"])
class AdminStaffView(AdminAPIView):
    @extend_schema(responses={200: StaffListSerializer})
    def get(self, request):
        """Staff accounts (active first), open invitations, and the roles with the sections each opens."""
        return Response(
            {
                "members": StaffMemberSerializer(staff.staff_members(), many=True).data,
                "invites": StaffInviteSerializer(_open_invites(), many=True).data,
                "roles": role_rows(),
            }
        )


@extend_schema(tags=["admin staff"])
class AdminStaffMemberView(AdminAPIView):
    @extend_schema(request=MemberInputSerializer, responses={200: StaffMemberSerializer, 400: FIELD_ERRORS})
    def patch(self, request, public_id):
        """Change the role, or remove (`active: false`) or restore access."""
        member = _member(public_id)
        data = MemberInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        member = staff.update_member(member, request.user, **data.validated_data)
        return Response(_member_out(member))


@extend_schema(tags=["admin staff"])
class AdminStaffInviteListView(AdminAPIView):
    @extend_schema(request=InviteInputSerializer, responses={201: StaffInviteSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = InviteInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        item = staff.invite(data.validated_data["email"], data.validated_data["role"], request.user)
        return Response(StaffInviteSerializer(item).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["admin staff"])
class AdminStaffInviteView(AdminAPIView):
    @extend_schema(responses={204: None})
    def delete(self, request, public_id):
        staff.cancel_invite(get_object_or_404(StaffInvite, public_id=public_id))
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["admin staff"])
class AdminStaffInviteResendView(AdminAPIView):
    @extend_schema(request=None, responses={200: StaffInviteSerializer, 400: FIELD_ERRORS})
    def post(self, request, public_id):
        """A new link (the old one stops working), valid for another 7 days."""
        item = staff.resend_invite(get_object_or_404(StaffInvite, public_id=public_id), request.user)
        return Response(StaffInviteSerializer(item).data)


@extend_schema(tags=["admin staff"])
class AdminSignInListView(AdminAPIView):
    @extend_schema(
        parameters=[OpenApiParameter("user", OpenApiTypes.STR), OpenApiParameter("page", OpenApiTypes.INT)],
        responses={200: SignInSerializer(many=True)},
    )
    def get(self, request):
        """Sign-ins to /admin, newest first; `?user=` for one person."""
        qs = AdminSignIn.objects.select_related("user")
        if request.query_params.get("user"):
            qs = qs.filter(user__public_id=request.query_params["user"])
        paginator = Standard()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(SignInSerializer(page, many=True).data)


@extend_schema(tags=["admin auth"])
class AdminInviteView(PublicAuthView):
    """The invitation link's page: check the link, then create the account."""

    throttle_classes = [StaffInviteThrottle]

    @extend_schema(
        parameters=[OpenApiParameter("token", OpenApiTypes.STR, required=True)],
        responses={200: InviteInfoSerializer, 400: FIELD_ERRORS},
    )
    def get(self, request):
        item = staff.open_invite(request.query_params.get("token", ""))
        return Response({"email": item.email, "role": item.role, "role_label": item.get_role_display()})

    @extend_schema(request=AcceptInviteSerializer, responses={201: AdminUserSerializer, 400: FIELD_ERRORS})
    def post(self, request):
        data = AcceptInviteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = staff.accept_invite(**data.validated_data)
        services.record_admin_sign_in(user, request)
        return _signed_in(request, user, remember=False, status_code=status.HTTP_201_CREATED, out=AdminUserSerializer)
