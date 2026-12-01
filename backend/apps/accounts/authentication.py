"""JWT in httpOnly cookies (or an Authorization: Bearer header), with CSRF on cookie-authenticated writes."""

from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import exceptions
from rest_framework.authentication import CSRFCheck
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

CSRF_FAILED = "Your session check failed. Reload the page and try again."


def enforce_csrf(request):
    """Double-submit check: the X-CSRFToken header must match the csrftoken cookie."""

    def get_response(_request):  # pragma: no cover - never called
        return None

    check = CSRFCheck(get_response)
    check.process_request(request)
    reason = check.process_view(request, None, (), {})
    if reason:
        raise exceptions.PermissionDenied(CSRF_FAILED)


class CookieJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        if self.get_header(request) is not None:
            return super().authenticate(request)  # Bearer token: not sent by browsers on their own, no CSRF needed

        raw = request.COOKIES.get(settings.AUTH_COOKIE_ACCESS)
        if not raw:
            return None
        try:
            token = self.get_validated_token(raw.encode())
            user = self.get_user(token)
        except (InvalidToken, TokenError, exceptions.AuthenticationFailed):
            # Expired or bad cookie: carry on as a guest. Endpoints that need a user answer 401,
            # and the frontend calls /api/auth/refresh/.
            return None
        if request.method not in ("GET", "HEAD", "OPTIONS", "TRACE"):
            enforce_csrf(request)
        return user, token


class CookieJWTScheme(OpenApiAuthenticationExtension):
    target_class = "apps.accounts.authentication.CookieJWTAuthentication"
    name = ["accessCookie", "bearerAuth"]

    def get_security_definition(self, auto_schema):
        return [
            {"type": "apiKey", "in": "cookie", "name": settings.AUTH_COOKIE_ACCESS},
            {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
        ]
