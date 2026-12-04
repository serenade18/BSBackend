from unittest import mock

import pytest


@pytest.fixture(autouse=True)
def _redis_configured(settings):
    settings.REDIS_URL = "redis://redis.test:6379/0"


@pytest.mark.django_db
def test_health_without_redis_configured(api, settings):
    settings.REDIS_URL = ""
    res = api.get("/api/health/")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "db": True, "redis": None}


@pytest.mark.django_db
def test_health_reports_db_and_redis(api):
    with mock.patch("apps.core.views.redis.Redis.from_url") as from_url:
        from_url.return_value.ping.return_value = True
        res = api.get("/api/health/")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "db": True, "redis": True}


@pytest.mark.django_db
def test_health_is_503_when_redis_is_down(api):
    with mock.patch("apps.core.views.redis.Redis.from_url", side_effect=ConnectionError("down")):
        res = api.get("/api/health/")
    assert res.status_code == 503
    assert res.json() == {"status": "error", "db": True, "redis": False}


@pytest.mark.django_db
def test_api_docs_and_schema_are_served(api):
    assert api.get("/api/docs/").status_code == 200
    assert api.get("/api/schema/").status_code == 200
