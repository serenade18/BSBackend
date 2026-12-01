"""Issue JWTs and put them in httpOnly cookies."""

from django.conf import settings
from django.middleware.csrf import rotate_token
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken


def issue_tokens(user, remember: bool) -> RefreshToken:
    refresh = RefreshToken.for_user(user)
    refresh["remember"] = bool(remember)  # kept through rotation, so refreshed cookies last as long
    return refresh


def _cookie_options(path: str) -> dict:
    return {
        "httponly": True,
        "secure": settings.AUTH_COOKIE_SECURE,
        "samesite": "Lax",
        "domain": settings.COOKIE_DOMAIN,
        "path": path,
    }


def set_auth_cookies(response, refresh: RefreshToken, request=None) -> None:
    """access: 15 min. refresh: 30 days with "remember", else until the browser closes."""
    response.set_cookie(
        settings.AUTH_COOKIE_ACCESS,
        str(refresh.access_token),
        max_age=int(jwt_settings.ACCESS_TOKEN_LIFETIME.total_seconds()),
        **_cookie_options("/"),
    )
    response.set_cookie(
        settings.AUTH_COOKIE_REFRESH,
        str(refresh),
        max_age=settings.AUTH_REMEMBER_DAYS * 24 * 60 * 60 if refresh.get("remember") else None,
        **_cookie_options(settings.AUTH_COOKIE_REFRESH_PATH),
    )
    if request is not None:
        rotate_token(request)  # fresh csrftoken cookie for the new session


def clear_auth_cookies(response) -> None:
    for name, path in (
        (settings.AUTH_COOKIE_ACCESS, "/"),
        (settings.AUTH_COOKIE_REFRESH, settings.AUTH_COOKIE_REFRESH_PATH),
    ):
        response.delete_cookie(name, path=path, domain=settings.COOKIE_DOMAIN, samesite="Lax")


def revoke_all_sessions(user) -> None:
    """Blacklist every refresh token the user holds (after a password change or reset)."""
    for token in OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True):
        BlacklistedToken.objects.get_or_create(token=token)
