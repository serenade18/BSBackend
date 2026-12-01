import pytest
from django.core.cache import cache
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()  # throttles and cached responses live here
    yield
    cache.clear()


@pytest.fixture
def api():
    return APIClient()
