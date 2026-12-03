import logging

import redis
from django.conf import settings
from django.db import connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


def _db_ok() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return True
    except Exception:
        logger.exception("Health check: database unavailable")
        return False


def _redis_ok() -> bool | None:
    """None when no Redis is configured (in-memory cache)."""
    if not settings.REDIS_URL:
        return None
    try:
        return bool(redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2).ping())
    except Exception:
        logger.exception("Health check: redis unavailable")
        return False


class HealthView(APIView):
    authentication_classes = []
    permission_classes = []

    @extend_schema(
        responses=inline_serializer(
            "Health",
            {
                "status": serializers.CharField(),
                "db": serializers.BooleanField(),
                "redis": serializers.BooleanField(allow_null=True, help_text="null: no Redis configured"),
            },
        )
    )
    def get(self, request):
        db, cache = _db_ok(), _redis_ok()
        healthy = db and cache is not False  # no Redis configured is fine
        return Response(
            {"status": "ok" if healthy else "error", "db": db, "redis": cache}, status=200 if healthy else 503
        )
