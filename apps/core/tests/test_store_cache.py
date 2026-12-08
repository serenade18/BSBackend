import httpx
import pytest

from apps.catalog import cache as catalog_cache
from apps.core import store_cache


@pytest.fixture
def posts(settings, monkeypatch):
    """The store's /revalidate, faked: records each call."""
    settings.STOREFRONT_INTERNAL_URL = "http://store.test:3000/"
    settings.REVALIDATE_SECRET = "s3cret"
    store_cache._state.pending_since = None
    seen = []

    def post(url, headers, timeout):
        seen.append((url, headers))
        return httpx.Response(200)

    monkeypatch.setattr(store_cache.httpx, "post", post)
    return seen


@pytest.mark.django_db
def test_posts_to_the_store_with_the_secret_after_commit(posts, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        store_cache.refresh_store()
        assert posts == []  # not before the change is committed
    assert posts == [("http://store.test:3000/revalidate", {"X-Revalidate-Secret": "s3cret"})]


@pytest.mark.django_db
def test_one_call_per_transaction(posts, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(5):
            store_cache.refresh_store()
    assert len(posts) == 1
    with django_capture_on_commit_callbacks(execute=True):
        store_cache.refresh_store()  # the next change asks again
    assert len(posts) == 2


@pytest.mark.django_db
def test_off_without_a_secret(posts, settings, django_capture_on_commit_callbacks):
    settings.REVALIDATE_SECRET = ""
    with django_capture_on_commit_callbacks(execute=True):
        store_cache.refresh_store()
    assert posts == []


@pytest.mark.django_db
def test_a_store_that_is_down_is_only_logged(posts, monkeypatch, caplog, django_capture_on_commit_callbacks):
    def refused(*args, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(store_cache.httpx, "post", refused)
    with django_capture_on_commit_callbacks(execute=True):
        store_cache.refresh_store()
    assert "Couldn't refresh the store's cache" in caplog.text


@pytest.mark.django_db
def test_clearing_the_catalogue_cache_refreshes_the_store(posts, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        catalog_cache.clear()
    assert len(posts) == 1
