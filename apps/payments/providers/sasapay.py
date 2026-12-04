"""SasaPay client: M-Pesa payment prompts (C2B) and their status.

!! VERIFY BEFORE GOING LIVE !!
SasaPay's developer docs (developer.sasapay.app) couldn't be read when this was written. The endpoint
paths, field names and result codes below come from SasaPay's public C2B and status pages as indexed by
search, and from a third-party SDK. Check each against SasaPay's current docs or support, and adjust
them here (or in settings) before PAYMENTS_BACKEND=live:
  - token:   GET  {base}/v1/auth/token/?grant_type=client_credentials   (Basic client_id:client_secret)
  - request: POST {base}/v1/payments/request-payment/
  - status:  POST {base}/v2/waas/transactions/status/   {merchantCode, checkoutRequestId}
  - the M-Pesa network code (SASAPAY_MPESA_NETWORK_CODE, "63902" in SDK examples)
  - the status response fields that mean paid / failed, and the result codes
"""

import base64
import logging

import httpx
from django.core.cache import cache

from apps.core.phone import mask
from apps.integrations import config

from .base import TIMEOUT, ProviderError, StartResult, StatusResult

logger = logging.getLogger(__name__)

TOKEN_PATH = "/v1/auth/token/?grant_type=client_credentials"  # noqa: S105 (a URL path)
REQUEST_PATH = "/v1/payments/request-payment/"
STATUS_PATH = "/v2/waas/transactions/status/"
TOKEN_CACHE_KEY = "sasapay:token"  # noqa: S105 (a cache key)

GENERIC_FAILURE = "M-Pesa didn't complete the payment. Try again."
REASONS = [  # (result codes, words in the description) -> what the buyer sees
    ({"1032"}, ("cancel",), "You cancelled the M-Pesa prompt. Try again when you're ready."),
    ({"1037"}, ("timeout", "timed out", "time out", "expired", "unreachable"),
     "The M-Pesa prompt timed out. Try again and enter your PIN when it appears."),
    ({"1"}, ("insufficient", "balance"), "Your M-Pesa balance wasn't enough. Top up and try again."),
    ({"2001"}, ("pin", "initiator information"), "The M-Pesa PIN was wrong. Try again."),
]  # fmt: skip


def buyer_reason(code: object, description: object) -> str:
    code, text = str(code or "").strip(), str(description or "").lower()
    for codes, words, message in REASONS:
        if code in codes or any(w in text for w in words):
            return message
    return GENERIC_FAILURE


def _pick(data: dict, *names, default=None):
    """SasaPay's casing differs between endpoints and versions (CheckoutRequestID / checkoutRequestId…)."""
    lowered = {k.lower(): v for k, v in data.items()} if isinstance(data, dict) else {}
    for name in names:
        if name.lower() in lowered and lowered[name.lower()] not in (None, ""):
            return lowered[name.lower()]
    return default


class SasaPay:
    def __init__(self, client: httpx.Client | None = None):
        self.base = config.get("SASAPAY_BASE_URL").rstrip("/")
        self.client = client or httpx.Client(timeout=TIMEOUT)

    # ---- auth -------------------------------------------------------------------------------
    def token(self) -> str:
        """Client-credentials token, cached until a minute before it expires."""
        cached = cache.get(TOKEN_CACHE_KEY)
        if cached:
            return cached
        basic = base64.b64encode(
            f"{config.get('SASAPAY_CLIENT_ID')}:{config.get('SASAPAY_CLIENT_SECRET')}".encode()
        ).decode()
        try:
            res = self.client.get(f"{self.base}{TOKEN_PATH}", headers={"Authorization": f"Basic {basic}"})
            data = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError("SasaPay token request failed") from exc
        token = _pick(data, "access_token")
        if res.status_code != 200 or not token:
            raise ProviderError(f"SasaPay token refused ({res.status_code})")
        ttl = int(_pick(data, "expires_in", default=3600)) - 60
        cache.set(TOKEN_CACHE_KEY, token, max(ttl, 30))
        return token

    def _post(self, path: str, body: dict) -> tuple[int, dict]:
        try:
            res = self.client.post(f"{self.base}{path}", json=body, headers={"Authorization": f"Bearer {self.token()}"})
            return res.status_code, res.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError(f"SasaPay request to {path} failed") from exc

    # ---- payment prompt -----------------------------------------------------------------------
    def request_payment(self, payment, callback_url: str) -> StartResult:
        body = {
            "MerchantCode": config.get("SASAPAY_MERCHANT_CODE"),
            "NetworkCode": config.get("SASAPAY_MPESA_NETWORK_CODE"),
            "PhoneNumber": payment.phone,
            "TransactionDesc": f"Bigstore order {payment.order.number}",
            "AccountReference": payment.reference,
            "Currency": "KES",
            "Amount": payment.amount,
            "CallBackURL": callback_url,
        }
        logger.info("SasaPay payment request %s to %s", payment.reference, mask(payment.phone))
        code, data = self._post(REQUEST_PATH, body)
        ok = (code in (200, 201) and str(_pick(data, "status", default="")).lower() in ("true", "1")) or (
            code in (200, 201) and str(_pick(data, "ResponseCode", default="")) == "0"
        )
        request_id = _pick(data, "CheckoutRequestID", "checkoutRequestId", default="")
        if not ok or not request_id:
            message = _pick(data, "CustomerMessage", "detail", "message", default="") or GENERIC_FAILURE
            return StartResult(ok=False, message=str(message), raw={"request": body, "response": data})
        return StartResult(ok=True, request_id=str(request_id), raw={"request": body, "response": data})

    # ---- final status ----------------------------------------------------------------------------
    def check_status(self, payment) -> StatusResult:
        body = {"merchantCode": config.get("SASAPAY_MERCHANT_CODE"), "checkoutRequestId": payment.provider_request_id}
        code, data = self._post(STATUS_PATH, body)
        detail = data.get("data") if isinstance(data.get("data"), dict) else data
        result_code = str(_pick(detail, "ResultCode", "resultCode", default=""))
        description = _pick(detail, "ResultDesc", "ResultDescription", "resultDesc", default="") or _pick(
            data, "ResultDescription", "detail", default=""
        )
        paid_flag = _pick(detail, "Paid", "paid", "IsPaid")
        request_id = str(_pick(detail, "CheckoutRequestID", "checkoutRequestId", default=""))
        amount = _pick(detail, "TransAmount", "Amount", "AmountPaid", "amount")
        receipt = str(_pick(detail, "TransactionCode", "MpesaReceiptNumber", "ThirdPartyTransID", default=""))
        common = {"request_id": request_id, "raw": data, "transaction_id": receipt, "receipt": receipt}
        try:
            amount = round(float(amount)) if amount is not None else None
        except (TypeError, ValueError):
            amount = None

        if code != 200:
            return StatusResult(state="pending", **common)
        if result_code == "0" and paid_flag in (True, "true", "True", 1, "1", None):
            return StatusResult(state="paid", amount=amount, **common)
        if (
            result_code in ("", None)
            or "pending" in str(description).lower()
            or "processing" in str(description).lower()
        ):
            return StatusResult(state="pending", amount=amount, **common)
        state = "cancelled" if result_code == "1032" or "cancel" in str(description).lower() else "failed"
        return StatusResult(state=state, amount=amount, reason=buyer_reason(result_code, description), **common)
