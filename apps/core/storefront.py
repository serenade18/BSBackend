"""Serve the storefront (the Next.js server from frontend/dist) on Django's own address.

Every path that isn't /api/ or /media/ is passed to the Node server at STOREFRONT_URL, so one address serves
the whole site: http://127.0.0.1:8000/ is the store, http://127.0.0.1:8000/api/ the API. `python manage.py
runsite` starts both. Leave STOREFRONT_URL empty where something in front already routes the paths (the
staging App Platform ingress), and those paths 404 as before.
"""

from http.cookies import SimpleCookie

import httpx
from django.conf import settings
from django.http import HttpResponse, StreamingHttpResponse
from django.views.decorators.csrf import csrf_exempt

# Headers that describe one connection, not the request (RFC 9110 7.6.1), plus ones Django sets itself
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
              "transfer-encoding", "upgrade", "host", "content-length"}  # fmt: skip

STORE_DOWN = """<!doctype html><meta charset="utf-8"><title>Store not running</title>
<body style="font-family: system-ui, sans-serif; max-width: 40rem; margin: 4rem auto; line-height: 1.5">
<h1>The store isn't running</h1>
<p>Django passes this address to the store's Node server at <code>{url}</code>, which didn't answer.</p>
<p>Start the store and the API together with <code>python manage.py runsite</code>, or the store on its own
with <code>frontend/run.sh</code>. No build yet? In bigstore-ecommerce run
<code>NEXT_PUBLIC_API_URL= npm run build:backend</code>.</p>
<p>The API itself is at <a href="/api/docs/">/api/docs/</a>.</p>"""

_client: httpx.Client | None = None


def _http() -> httpx.Client:
    global _client
    if _client is None:
        # The store's first render of a page can call the API several times: give it time
        _client = httpx.Client(timeout=httpx.Timeout(60.0, connect=2.0), follow_redirects=False)
    return _client


def _request_headers(request) -> dict[str, str]:
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP}
    # httpx would otherwise ask for gzip itself, and the raw body would reach clients that can't read it
    headers.setdefault("Accept-Encoding", request.headers.get("Accept-Encoding", "identity"))
    host = request.get_host()
    headers["Host"] = host  # the store builds links from it
    headers["X-Forwarded-Host"] = host
    headers["X-Forwarded-Proto"] = request.scheme
    client_ip = request.META.get("REMOTE_ADDR", "")
    forwarded = request.headers.get("X-Forwarded-For")
    headers["X-Forwarded-For"] = f"{forwarded}, {client_ip}" if forwarded else client_ip
    return headers


@csrf_exempt  # the store checks its own forms; the API, which changes data, keeps Django's CSRF check
def storefront(request, path: str = ""):
    base = settings.STOREFRONT_URL.rstrip("/")
    url = f"{base}{request.get_full_path()}"
    client = _http()
    headers, body_in = _request_headers(request), request.body
    # A page read gets one retry: a kept-alive connection the store has just closed fails without reaching it
    tries = 2 if request.method in ("GET", "HEAD") else 1
    for attempt in range(tries):
        try:
            upstream = client.send(client.build_request(request.method, url, headers=headers, content=body_in),
                                   stream=True)  # fmt: skip
            break
        except httpx.ConnectError:
            return HttpResponse(STORE_DOWN.format(url=base), status=502)
        except httpx.TransportError:
            if attempt == tries - 1:
                return HttpResponse(STORE_DOWN.format(url=base), status=502)

    def body():
        try:
            yield from upstream.iter_raw()  # as sent: still compressed if it was
        finally:
            upstream.close()

    response = StreamingHttpResponse(body(), status=upstream.status_code)
    for name, value in upstream.headers.multi_items():
        lower = name.lower()
        if lower == "set-cookie":
            response.cookies.load(SimpleCookie(value))
        elif lower not in HOP_BY_HOP:
            response[name] = value
    if "content-length" in upstream.headers:  # the raw body is passed on unchanged, so its length holds
        response["Content-Length"] = upstream.headers["content-length"]
    return response
