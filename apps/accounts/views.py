import contextlib

from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from . import services
from .admin_api import AdminOnly
from .authentication import enforce_csrf, token_fits
from .models import Address, User
from .serializers import (
    AddressSerializer,
    AdminSignupSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetSerializer,
    ProfileSerializer,
    RegisterSerializer,
    UserSerializer,
)
from .staff_serializers import AdminUserSerializer
from .throttles import (
    AdminSignupThrottle,
    LoginIdentifierThrottle,
    LoginIPThrottle,
    PasswordResetThrottle,
    RegisterThrottle,
)
from .tokens import ADMIN, BUYER, Kind, clear_auth_cookies, cookie_names, issue_tokens, set_auth_cookies

SESSION_ENDED = "Your session has ended. Sign in again."


def _detail(text: str):
    return OpenApiResponse(description=text)


def _signed_in(request, user, remember: bool, status_code=status.HTTP_200_OK, out=UserSerializer) -> Response:
    response = Response(out(user).data, status=status_code)
    set_auth_cookies(response, issue_tokens(user, remember), request)
    return response


def _remembered(request, kind: Kind) -> bool:
    """Whether this browser's current session was "keep me signed in"."""
    raw = request.COOKIES.get(cookie_names(kind)["refresh"])
    if not raw:
        return False
    try:
        return bool(RefreshToken(raw).get("remember"))
    except TokenError:
        return False


class PublicAuthView(APIView):
    """Sign-in endpoints: no cookie authentication (and so no CSRF check) before the user has a session."""

    authentication_classes = []
    permission_classes = []


@extend_schema(tags=["auth"])
class RegisterView(PublicAuthView):
    throttle_classes = [RegisterThrottle]

    @extend_schema(request=RegisterSerializer, responses={201: UserSerializer, 400: _detail("Field errors")})
    def post(self, request):
        data = RegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = {k: v for k, v in data.validated_data.items() if k != "accepted_terms"}
        user = services.register(services.Registration(**fields))
        return _signed_in(request, user, remember=False, status_code=status.HTTP_201_CREATED)


@extend_schema(tags=["auth"])
class LoginView(PublicAuthView):
    kind: Kind = BUYER
    out = UserSerializer
    throttle_classes = [LoginIPThrottle, LoginIdentifierThrottle]

    @extend_schema(request=LoginSerializer, responses={200: UserSerializer, 401: _detail(services.BAD_LOGIN)})
    def post(self, request):
        data = LoginSerializer(data=request.data)
        if not data.is_valid():
            return Response({"detail": services.BAD_LOGIN}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            user = services.authenticate(
                data.validated_data["identifier"], data.validated_data["password"], kind=self.kind
            )
        except services.LoginFailed:
            return Response({"detail": services.BAD_LOGIN}, status=status.HTTP_401_UNAUTHORIZED)
        if self.kind == ADMIN:
            services.record_admin_sign_in(user, request)
        return _signed_in(request, user, remember=data.validated_data["remember"], out=self.out)


@extend_schema(tags=["auth"])
class RefreshView(PublicAuthView):
    """Rotates the refresh cookie (the old one is blacklisted) and issues a new access cookie."""

    kind: Kind = BUYER

    @extend_schema(request=None, responses={204: None, 401: _detail(SESSION_ENDED)})
    def post(self, request):
        raw = request.COOKIES.get(cookie_names(self.kind)["refresh"])
        if not raw:
            return self._ended()
        enforce_csrf(request)
        if not self._fits(raw):
            return self._ended()
        serializer = TokenRefreshSerializer(data={"refresh": raw})
        try:
            serializer.is_valid(raise_exception=True)
        except Exception:  # invalid, expired, blacklisted, or the user was deactivated
            return self._ended()
        refresh = RefreshToken(serializer.validated_data["refresh"])
        response = Response(status=status.HTTP_204_NO_CONTENT)
        set_auth_cookies(response, refresh)
        return response

    def _fits(self, raw: str) -> bool:
        """The token is this kind's, and the account is still that kind (e.g. not demoted from staff)."""
        try:
            token = RefreshToken(raw, verify=True)
        except TokenError:
            return False
        user = User.objects.filter(public_id=token.get("sub")).first()
        return user is not None and token_fits(self.kind, token, user)

    def _ended(self):
        response = Response({"detail": SESSION_ENDED}, status=status.HTTP_401_UNAUTHORIZED)
        clear_auth_cookies(response, self.kind)
        return response


@extend_schema(tags=["auth"])
class LogoutView(PublicAuthView):
    kind: Kind = BUYER

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        raw = request.COOKIES.get(cookie_names(self.kind)["refresh"])
        if raw:
            enforce_csrf(request)
            with contextlib.suppress(TokenError):  # already invalid: nothing to revoke
                RefreshToken(raw).blacklist()
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_auth_cookies(response, self.kind)
        return response


@extend_schema(tags=["auth"])
@method_decorator(ensure_csrf_cookie, name="dispatch")  # the frontend calls this on load: it gets its csrftoken here
class MeView(APIView):
    permission_classes = [IsAuthenticated]
    out = UserSerializer

    @extend_schema(responses={200: UserSerializer})
    def get(self, request):
        return Response(self.out(request.user).data)

    @extend_schema(request=ProfileSerializer, responses={200: UserSerializer, 400: _detail("Field errors")})
    def patch(self, request):
        data = ProfileSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = services.update_profile(request.user, **data.validated_data)
        return Response(self.out(user).data)


@extend_schema(tags=["auth"])
class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=PasswordChangeSerializer, responses={204: None, 400: _detail("Field errors")})
    def post(self, request):
        data = PasswordChangeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        remember = _remembered(request, ADMIN if request.user.is_staff else BUYER)
        services.change_password(
            request.user, data.validated_data["current_password"], data.validated_data["new_password"]
        )
        # Every session was signed out; keep this one signed in
        response = Response(status=status.HTTP_204_NO_CONTENT)
        set_auth_cookies(response, issue_tokens(request.user, remember), request)
        return response


@extend_schema(tags=["auth"])
class PasswordResetView(PublicAuthView):
    throttle_classes = [PasswordResetThrottle]

    @extend_schema(request=PasswordResetSerializer, responses={204: None})
    def post(self, request):
        data = PasswordResetSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.request_password_reset(data.validated_data["email"])
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["auth"])
class PasswordResetConfirmView(PublicAuthView):
    throttle_classes = [PasswordResetThrottle]

    @extend_schema(request=PasswordResetConfirmSerializer, responses={204: None, 400: _detail("Field errors")})
    def post(self, request):
        data = PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.confirm_password_reset(**data.validated_data)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_auth_cookies(response, BUYER)  # sign in again with the new password
        return response


# ---- Admin accounts (the /admin back office) -------------------------------------------------
# Separate from buyer accounts: own sign-up (gated by ADMIN_SIGNUP_CODE), own cookies, own endpoints.


@extend_schema(tags=["admin auth"])
class AdminSignupView(PublicAuthView):
    throttle_classes = [AdminSignupThrottle]

    @extend_schema(
        request=AdminSignupSerializer,
        responses={201: AdminUserSerializer, 400: _detail("Field errors"), 403: _detail(services.ADMIN_SIGNUP_OFF)},
    )
    def post(self, request):
        data = AdminSignupSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        code = fields.pop("signup_code")
        try:
            user = services.register_admin(services.Registration(**fields), code)
        except services.AdminSignupClosed:
            return Response({"detail": services.ADMIN_SIGNUP_OFF}, status=status.HTTP_403_FORBIDDEN)
        services.record_admin_sign_in(user, request)
        return _signed_in(request, user, remember=False, status_code=status.HTTP_201_CREATED, out=AdminUserSerializer)


@extend_schema(tags=["admin auth"])
class AdminLoginView(LoginView):
    kind = ADMIN
    out = AdminUserSerializer

    @extend_schema(request=LoginSerializer, responses={200: AdminUserSerializer, 401: _detail(services.BAD_LOGIN)})
    def post(self, request):
        return super().post(request)


@extend_schema(tags=["admin auth"])
class AdminRefreshView(RefreshView):
    kind = ADMIN


@extend_schema(tags=["admin auth"])
class AdminLogoutView(LogoutView):
    kind = ADMIN


@extend_schema(tags=["admin auth"])
class AdminMeView(AdminOnly, MeView):
    """The signed-in staff member, with their role and the /admin sections it opens."""

    out = AdminUserSerializer

    @extend_schema(responses={200: AdminUserSerializer})
    def get(self, request):
        return super().get(request)

    @extend_schema(request=ProfileSerializer, responses={200: AdminUserSerializer, 400: _detail("Field errors")})
    def patch(self, request):
        return super().patch(request)


@extend_schema(tags=["admin auth"])
class AdminPasswordChangeView(AdminOnly, PasswordChangeView):
    pass


# ---- Addresses ----------------------------------------------------------------------------


def _own_address(request, public_id) -> Address:
    """Another buyer's address is a 404, never a 403: its existence isn't revealed."""
    return get_object_or_404(Address, public_id=public_id, user=request.user)


@extend_schema(tags=["addresses"])
class AddressListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: AddressSerializer(many=True)})
    def get(self, request):
        return Response(AddressSerializer(request.user.addresses.all(), many=True).data)

    @extend_schema(request=AddressSerializer, responses={201: AddressSerializer, 400: _detail("Field errors")})
    def post(self, request):
        data = AddressSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        address = services.create_address(request.user, make_default=fields.pop("make_default", False), **fields)
        return Response(AddressSerializer(address).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["addresses"])
class AddressDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=AddressSerializer, responses={200: AddressSerializer, 400: _detail("Field errors")})
    def patch(self, request, public_id):
        address = _own_address(request, public_id)
        data = AddressSerializer(address, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        address = services.update_address(address, make_default=fields.pop("make_default", False), **fields)
        return Response(AddressSerializer(address).data)

    @extend_schema(responses={204: None})
    def delete(self, request, public_id):
        services.delete_address(_own_address(request, public_id))
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["addresses"])
class AddressDefaultView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={200: AddressSerializer})
    def post(self, request, public_id):
        address = services.set_default_address(_own_address(request, public_id))
        return Response(AddressSerializer(address).data)
