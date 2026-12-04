"""Paystack client: hosted card checkout. Bigstore never sees card numbers.
https://paystack.com/docs/api/transaction/"""

import hashlib
import hmac
import logging

import httpx

from apps.integrations import config

from .base import TIMEOUT, ProviderError, StartResult, StatusResult

logger = logging.getLogger(__name__)
BASE = "https://api.paystack.co"
CARD_FAILED = "The card payment didn't go through. Try again or use another card."
INIT_FAILED = "We couldn't open the card payment page. Try again in a moment."


def valid_signature(raw_body: bytes, signature: str | None) -> bool:
    """x-paystack-signature = HMAC-SHA512 of the raw body with the secret key (constant-time compare)."""
    if not signature or not config.get("PAYSTACK_SECRET_KEY"):
        return False
    expected = hmac.new(config.get("PAYSTACK_SECRET_KEY").encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)


class Paystack:
    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=TIMEOUT)
        self.headers = {"Authorization": f"Bearer {config.get('PAYSTACK_SECRET_KEY')}"}

    def initialize(self, payment, email: str, callback_url: str) -> StartResult:
        body = {
            "email": email,
            "amount": payment.amount * 100,  # smallest unit
            "currency": "KES",
            "reference": payment.reference,
            "callback_url": callback_url,
            "channels": ["card"],
            "metadata": {"orderNumber": payment.order.number},
        }
        try:
            res = self.client.post(f"{BASE}/transaction/initialize", json=body, headers=self.headers)
            data = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError("Paystack initialize failed") from exc
        info = data.get("data") or {}
        if res.status_code != 200 or not data.get("status") or not info.get("authorization_url"):
            logger.warning("Paystack initialize refused for %s: %s", payment.reference, data.get("message"))
            return StartResult(ok=False, message=INIT_FAILED, raw={"request": body, "response": data})
        return StartResult(
            ok=True,
            request_id=info.get("access_code", ""),
            redirect_url=info["authorization_url"],
            raw={"request": body, "response": data},
        )

    def verify(self, payment) -> StatusResult:
        try:
            res = self.client.get(f"{BASE}/transaction/verify/{payment.reference}", headers=self.headers)
            data = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError("Paystack verify failed") from exc
        info = data.get("data") or {}
        status = str(info.get("status", "")).lower()
        amount = info.get("amount")
        common = {
            "raw": data,
            "transaction_id": str(info.get("id", "")),
            "currency": str(info.get("currency", "")),
            "request_id": str(info.get("reference", "")),
            "amount": amount / 100 if isinstance(amount, int | float) else None,  # Ksh (services check it exactly)
        }
        if res.status_code != 200 or not data.get("status"):
            return StatusResult(state="pending", **common)
        if status == "success":
            return StatusResult(state="paid", **common)
        if status in ("failed", "reversed"):
            return StatusResult(state="failed", reason=CARD_FAILED, **common)
        return StatusResult(state="pending", **common)  # ongoing, pending, abandoned (until it expires)
