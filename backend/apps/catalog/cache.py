"""Catalogue responses are cached in Redis for 5 minutes and dropped as soon as anything they
show changes (any save or delete bumps a version number that is part of every key)."""

from functools import wraps

from django.core.cache import cache
from rest_framework.response import Response

TTL = 5 * 60
VERSION_KEY = "catalog:version"


def _version() -> int:
    version = cache.get(VERSION_KEY)
    if version is None:
        cache.add(VERSION_KEY, 1, None)
        version = cache.get(VERSION_KEY, 1)
    return version


def clear() -> None:
    """Make every cached catalogue response stale."""
    try:
        cache.incr(VERSION_KEY)
    except ValueError:
        cache.set(VERSION_KEY, 2, None)


def cached(view_method):
    """Cache a GET handler's 200 responses by full URL (host included: image URLs are absolute)."""

    @wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        key = f"catalog:{_version()}:{request.build_absolute_uri()}"
        data = cache.get(key)
        if data is not None:
            return Response(data)
        response = view_method(self, request, *args, **kwargs)
        if response.status_code == 200:
            cache.set(key, response.data, TTL)
        return response

    return wrapper
