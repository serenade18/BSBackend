from typing import Protocol

import httpx

TIMEOUT = httpx.Timeout(20.0, connect=5.0)


class SendError(Exception):
    """A send that didn't go through. `permanent` (bad credentials, bad sender ID, invalid number…):
    retrying won't help, so the task gives up at once."""

    def __init__(self, message: str, permanent: bool = False):
        super().__init__(message)
        self.permanent = permanent


class SmsSender(Protocol):
    def send(self, phone: str, text: str) -> str:
        """phone is 2547XXXXXXXX. Returns the provider's message id."""


class EmailSender(Protocol):
    def send(self, to: str, subject: str, html: str, text: str, idempotency_key: str) -> str:
        """Returns the provider's email id."""
