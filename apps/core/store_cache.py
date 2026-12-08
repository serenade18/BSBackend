"""Tell the store (the Next.js server) to drop its cached pages when staff change what it shows.

The store keeps API answers and rendered pages for 5 minutes. Whenever the catalogue cache is cleared (any save
or delete of a product, category, banner, page, site setting…: apps/catalog/cache.py), this posts to the
store's /revalidate (bigstore-ecommerce src/app/revalidate/route.ts) once the change is committed, so it shows
at once. One call per transaction however many rows it saved. Off unless STOREFRONT_INTERNAL_URL and
REVALIDATE_SECRET are both set (the same secret goes in the store's environment). A store that is down or slow
only costs a warning in the log: its pages then refresh on their own within 5 minutes.
"""

import logging
import threading
import time

import httpx
from django.conf import settings
from django.db import transaction

logger = logging.getLogger(__name__)

# A rolled-back transaction never runs its on_commit callback: after this long, a new change asks again
PENDING_FOR = 30.0
_state = threading.local()


def refresh_store() -> None:
    """Have the store drop its cache once the current transaction commits (at once outside a transaction)."""
    if not (settings.STOREFRONT_INTERNAL_URL and settings.REVALIDATE_SECRET):
        return
    pending = getattr(_state, "pending_since", None)
    if pending is not None and time.monotonic() - pending < PENDING_FOR:
        return  # this transaction already asked
    _state.pending_since = time.monotonic()
    transaction.on_commit(_send)


def _send() -> None:
    _state.pending_since = None
    url = f"{settings.STOREFRONT_INTERNAL_URL.rstrip('/')}/revalidate"
    try:
        response = httpx.post(
            url, headers={"X-Revalidate-Secret": settings.REVALIDATE_SECRET}, timeout=httpx.Timeout(5.0, connect=1.0)
        )
    except httpx.HTTPError as error:
        logger.warning("Couldn't refresh the store's cache at %s: %s", url, error)
        return
    if response.status_code != 200:
        logger.warning("The store didn't refresh its cache (%s answered %s)", url, response.status_code)
