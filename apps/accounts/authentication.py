"""JWT in httpOnly cookies (or an Authorization: Bearer header), with CSRF on cookie-authenticated writes.

CookieJWTAuthentication is for the store (buyer accounts; the default for every view).
AdminCookieJWTAuthentication is for /api/admin/ views (staff accounts). A token only works for its own kind.
"""

from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import exceptions
from rest_framework.authentication import CSRFCheck
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from .tokens import ADMIN, BUYER, Kind

CSRF_FAILED = "Your session check failed. Reload the page and try again."
WRONG_KIND = "This sign-in doesn't work here."


def enforce_csrf(request):
    """Double-submit check: the X-CSRFToken header must match the csrftoken cookie."""

    def get_response(_request):  # pragma: no cover - never called
        return None

    check = CSRFCheck(get_response)
    check.process_request(request)
    reason = check.process_view(request, None, (), {})
    if reason:
        raise exceptions.PermissionDenied(CSRF_FAILED)


def token_fits(kind: Kind, token, user) -> bool:
    """The token was issued for this kind of session, and the account is still that kind."""
    return token.get("kind") == kind and bool(user.is_staff) == (kind == ADMIN)


class CookieJWTAuthentication(JWTAuthentication):
    kind: Kind = BUYER

    def authenticate(self, request):
        if self.get_header(request) is not None:
            # Bearer token: browsers don't send it on their own, so no CSRF check
            result = super().authenticate(request)
            if result and not token_fits(self.kind, result[1], result[0]):
                raise exceptions.AuthenticationFailed(WRONG_KIND)
            return result

        raw = request.COOKIES.get(settings.AUTH_COOKIES[self.kind]["access"])
        if not raw:
            return None
        try:
            token = self.get_validated_token(raw.encode())
            user = self.get_user(token)
        except (InvalidToken, TokenError, exceptions.AuthenticationFailed):
            # Expired or bad cookie: carry on signed out. Endpoints that need a user answer 401,
            # and the frontend calls the refresh endpoint.
            return None
        if not token_fits(self.kind, token, user):
            return None
        if request.method not in ("GET", "HEAD", "OPTIONS", "TRACE"):
            enforce_csrf(request)
        return user, token


class AdminCookieJWTAuthentication(CookieJWTAuthentication):
    kind: Kind = ADMIN


class _Scheme(OpenApiAuthenticationExtension):
    kind: Kind = BUYER

    def get_security_definition(self, auto_schema):
        return [
            {"type": "apiKey", "in": "cookie", "name": settings.AUTH_COOKIES[self.kind]["access"]},
            {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
        ]


class CookieJWTScheme(_Scheme):
    target_class = "apps.accounts.authentication.CookieJWTAuthentication"
    name = ["accessCookie", "bearerAuth"]


class AdminCookieJWTScheme(_Scheme):
    target_class = "apps.accounts.authentication.AdminCookieJWTAuthentication"
    name = ["adminAccessCookie", "adminBearerAuth"]
    kind = ADMIN
