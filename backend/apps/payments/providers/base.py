from dataclasses import dataclass, field
from typing import Literal

import httpx

TIMEOUT = httpx.Timeout(20.0, connect=5.0)  # every provider call: connect 5 s, read 20 s

State = Literal["paid", "failed", "cancelled", "pending"]


@dataclass
class StartResult:
    ok: bool
    request_id: str = ""  # SasaPay CheckoutRequestID / Paystack access_code
    redirect_url: str = ""  # Paystack's hosted page
    message: str = ""  # shown to the buyer when ok is False
    raw: dict = field(default_factory=dict)


@dataclass
class StatusResult:
    """The provider's final word on a payment (from its status / verify API, never from a callback)."""

    state: State
    amount: float | None = None  # in Ksh (compared exactly with the order total)
    receipt: str = ""
    transaction_id: str = ""
    request_id: str = ""  # echoed back: must match the payment's
    currency: str = "KES"
    reason: str = ""  # buyer-facing, when failed or cancelled
    raw: dict = field(default_factory=dict)


class ProviderError(Exception):
    """The provider couldn't be reached or answered something we can't read."""
