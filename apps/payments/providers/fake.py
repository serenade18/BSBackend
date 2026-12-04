"""Fakes for tests and local development (PAYMENTS_BACKEND=fake). Nothing is charged.

The outcome of a fake payment is set with the dev endpoints:
  POST /api/dev/sasapay/{reference}/succeed|fail    (simulates the buyer answering the M-Pesa prompt)
  GET  /api/dev/paystack/{reference}/               (a page with Pay / Fail buttons, like Paystack's)
"""

from django.conf import settings
from django.core.cache import cache

from .base import StartResult, StatusResult
from .paystack import CARD_FAILED

MPESA_CANCELLED = "You cancelled the M-Pesa prompt. Try again when you're ready."

KEY = "fakepay:{}"
SENT: list[dict] = []  # requests the fakes received (for tests)


def set_outcome(reference: str, state: str, amount: int | None = None, reason: str = "") -> None:
    cache.set(KEY.format(reference), {"state": state, "amount": amount, "reason": reason}, 60 * 60 * 24)


def outcome(reference: str) -> dict | None:
    return cache.get(KEY.format(reference))


class FakeSasaPay:
    def request_payment(self, payment, callback_url: str) -> StartResult:
        SENT.append({"provider": "sasapay", "reference": payment.reference, "phone": payment.phone,
                     "amount": payment.amount, "callback_url": callback_url})  # fmt: skip
        if payment.phone.endswith("000000"):  # a number the fake refuses, for trying failures
            return StartResult(ok=False, message="The number isn't registered for M-Pesa.")
        return StartResult(ok=True, request_id=f"ws_CO_FAKE_{payment.reference}", raw={"fake": True})

    def check_status(self, payment) -> StatusResult:
        o = outcome(payment.reference)
        if o is None:
            return StatusResult(state="pending", request_id=payment.provider_request_id)
        return StatusResult(
            state=o["state"],
            amount=payment.amount if o["amount"] is None else o["amount"],
            receipt=f"FAKE{payment.id:06d}" if o["state"] == "paid" else "",
            transaction_id=f"FAKE{payment.id:06d}" if o["state"] == "paid" else "",
            request_id=payment.provider_request_id,
            reason=o["reason"] or ("" if o["state"] == "paid" else MPESA_CANCELLED),
            raw={"fake": True, **o},
        )


class FakePaystack:
    def initialize(self, payment, email: str, callback_url: str) -> StartResult:
        SENT.append({"provider": "paystack", "reference": payment.reference, "email": email,
                     "amount": payment.amount * 100, "callback_url": callback_url})  # fmt: skip
        page = f"{settings.API_BASE_URL.rstrip('/')}/api/dev/paystack/{payment.reference}/"
        return StartResult(
            ok=True, request_id=f"fake_access_{payment.reference}", redirect_url=page, raw={"fake": True}
        )

    def verify(self, payment) -> StatusResult:
        o = outcome(payment.reference)
        if o is None:
            return StatusResult(state="pending", request_id=payment.reference)
        return StatusResult(
            state=o["state"],
            amount=payment.amount if o["amount"] is None else o["amount"],
            transaction_id=f"{payment.id}" if o["state"] == "paid" else "",
            request_id=payment.reference,
            reason=o["reason"] or ("" if o["state"] == "paid" else CARD_FAILED),
            raw={"fake": True, **o},
        )
