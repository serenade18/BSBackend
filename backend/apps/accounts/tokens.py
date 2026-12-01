"""Issue JWTs and put them in httpOnly cookies.

Every token carries a "kind" claim: "buyer" (the store) or "admin" (the /admin back office).
Each kind has its own cookies, and a token of one kind is never accepted where the other is expected.
"""

from typing import Literal

from django.conf import settings
from django.middleware.csrf import rotate_token
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

Kind = Literal["buyer", "admin"]
BUYER: Kind = "buyer"
ADMIN: Kind = "admin"


def kind_of(user) -> Kind:
    return ADMIN if user.is_staff else BUYER


def issue_tokens(user, remember: bool) -> RefreshToken:
    refresh = RefreshToken.for_user(user)
    refresh["kind"] = kind_of(user)
    refresh["remember"] = bool(remember)  # both claims survive rotation, so refreshed cookies match
    return refresh


def cookie_names(kind: Kind) -> dict:
    return settings.AUTH_COOKIES[kind]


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
    names = cookie_names(refresh["kind"])
    response.set_cookie(
        names["access"],
        str(refresh.access_token),  # the access token copies the "kind" claim
        max_age=int(jwt_settings.ACCESS_TOKEN_LIFETIME.total_seconds()),
        **_cookie_options(names["access_path"]),
    )
    response.set_cookie(
        names["refresh"],
        str(refresh),
        max_age=settings.AUTH_REMEMBER_DAYS * 24 * 60 * 60 if refresh.get("remember") else None,
        **_cookie_options(names["refresh_path"]),
    )
    if request is not None:
        rotate_token(request)  # fresh csrftoken cookie for the new session


def clear_auth_cookies(response, kind: Kind) -> None:
    names = cookie_names(kind)
    for name, path in ((names["access"], names["access_path"]), (names["refresh"], names["refresh_path"])):
        response.delete_cookie(name, path=path, domain=settings.COOKIE_DOMAIN, samesite="Lax")


def revoke_all_sessions(user) -> None:
    """Blacklist every refresh token the user holds (after a password change or reset)."""
    for token in OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True):
        BlacklistedToken.objects.get_or_create(token=token)
