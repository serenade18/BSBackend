import httpx
import pytest
from django.test import RequestFactory

from apps.core import storefront


@pytest.fixture
def store(settings, monkeypatch):
    """The store's server, faked: records what it was sent and answers like Next.js."""
    settings.STOREFRONT_URL = "http://store.test:3001"
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/down":
            raise httpx.ConnectError("refused")
        return httpx.Response(
            200,
            headers=[
                ("Content-Type", "text/html"),
                ("Set-Cookie", "a=1; Path=/"),
                ("Set-Cookie", "b=2; Path=/"),
                ("Connection", "keep-alive"),
            ],
            stream=httpx.ByteStream(b"<h1>Bigstore</h1>"),  # streamed like a real answer
        )

    monkeypatch.setattr(storefront, "_client", httpx.Client(transport=httpx.MockTransport(answer)))
    return seen


def get(path, **headers):
    return storefront.storefront(RequestFactory().get(path, **headers))


def test_passes_the_page_through_with_its_cookies(store):
    response = get("/category/phones?page=2", HTTP_ACCEPT_ENCODING="gzip")
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"<h1>Bigstore</h1>"
    assert {"a", "b"} <= set(response.cookies)
    assert "Connection" not in response

    sent = store[0]
    assert str(sent.url) == "http://store.test:3001/category/phones?page=2"
    assert sent.headers["host"] == "testserver"
    assert sent.headers["x-forwarded-proto"] == "http"
    assert sent.headers["accept-encoding"] == "gzip"


def test_asks_for_no_compression_the_browser_didnt(store):
    get("/")
    assert store[0].headers["accept-encoding"] == "identity"


def test_store_not_running_explains_how_to_start_it(store):
    response = get("/down")
    assert response.status_code == 502
    assert b"runsite" in response.content


@pytest.mark.django_db
def test_only_routed_when_configured(client):
    # tests run without STOREFRONT_URL: / is not the store, and /api/ is untouched
    assert client.get("/").status_code == 404
    assert client.get("/api/health/").status_code == 200
