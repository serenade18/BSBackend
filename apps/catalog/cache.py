"""Catalogue responses are cached in Redis for 5 minutes and dropped as soon as anything they
show changes (any save or delete bumps a version number that is part of every key). The store's own
cache of them is dropped at the same moment (apps/core/store_cache.py). When a timed deal starts or ends sooner than
that, they are cached only until then."""

from functools import wraps
from math import ceil

from django.core.cache import cache
from rest_framework.response import Response

from apps.core.store_cache import refresh_store

TTL = 5 * 60
VERSION_KEY = "catalog:version"


def _version() -> int:
    version = cache.get(VERSION_KEY)
    if version is None:
        cache.add(VERSION_KEY, 1, None)
        version = cache.get(VERSION_KEY, 1)
    return version


def clear() -> None:
    """Make every cached catalogue response stale, here and in the store's own cache."""
    try:
        cache.incr(VERSION_KEY)
    except ValueError:
        cache.set(VERSION_KEY, 2, None)
    refresh_store()


def _ttl() -> int:
    from apps.promotions.services import seconds_to_next_change

    change = seconds_to_next_change()
    return TTL if change is None else max(1, min(TTL, ceil(change)))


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
            cache.set(key, response.data, _ttl())
        return response

    return wrapper
