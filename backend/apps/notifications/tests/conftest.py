import pytest

from apps.accounts.tests.conftest import signed_in, user  # noqa: F401  (shared fixtures)
from apps.catalog.models import ProductVariant
from apps.orders.models import Order
from apps.orders.tests.conftest import checkout, shop  # noqa: F401


class Outbox:
    """Stands in for both senders and records what would have been sent."""

    def __init__(self):
        self.sms: list[tuple[str, str]] = []
        self.emails: list[dict] = []

    def sms_sender(self):
        outbox = self

        class Sender:
            def send(self, phone, text):
                outbox.sms.append((phone, text))
                return f"sms-{len(outbox.sms)}"

        return Sender()

    def email_sender(self):
        outbox = self

        class Sender:
            def send(self, to, subject, html, text, idempotency_key):
                outbox.emails.append({"to": to, "subject": subject, "html": html, "text": text,
                                      "key": idempotency_key})  # fmt: skip
                return f"email-{len(outbox.emails)}"

        return Sender()

    def sms_to(self, phone):
        return [text for to, text in self.sms if to == phone]

    def emails_to(self, address):
        return [e for e in self.emails if e["to"] == address]


@pytest.fixture(autouse=True)
def _notification_settings(settings):
    settings.FRONTEND_URL = "https://bigstore.co.ke"
    settings.SUPPORT_EMAIL = "support@bigstore.co.ke"


@pytest.fixture
def outbox(monkeypatch):
    box = Outbox()
    monkeypatch.setattr("apps.notifications.tasks.get_sms_sender", box.sms_sender)
    monkeypatch.setattr("apps.notifications.tasks.get_email_sender", box.email_sender)
    return box


SAMSUNG_PHONE, TCL_PHONE, BUYER = "254700111222", "254700333444", "254712345678"


@pytest.fixture
def two_store_order(api, shop):  # noqa: F811
    """A delivery order from two stores: the S25 (Samsung, 1 x 120,000) and the TV (TCL, 1 x 196,800)."""
    samsung, tcl = shop["s25"].product.merchant, shop["tv"].product.merchant
    samsung.contact_phone, tcl.contact_phone = SAMSUNG_PHONE, TCL_PHONE
    samsung.save()
    tcl.save()
    res = api.post("/api/orders/", checkout((shop["s25"], 1, "256GB · Titanium Black"), (shop["tv"], 1, "")),
                   format="json")  # fmt: skip
    assert res.status_code == 201, res.json()
    return Order.objects.get(number=res.json()["number"])


def stock(variant) -> int:
    return ProductVariant.objects.get(pk=variant.pk).stock
