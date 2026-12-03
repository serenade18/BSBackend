import pytest

from apps.accounts.tests.conftest import admin_api, staff  # noqa: F401
from apps.accounts.tests.factories import UserFactory
from apps.merchants.models import Merchant
from apps.notifications import services
from apps.notifications.models import NotificationLog
from apps.orders.models import OrderStatus

from .conftest import BUYER, SAMSUNG_PHONE
from .test_order_events import move

pytestmark = pytest.mark.django_db
URL = "/api/admin/notifications/"


@pytest.fixture
def placed(two_store_order, outbox, django_capture_on_commit_callbacks):
    return move(two_store_order, OrderStatus.PLACED, capture=django_capture_on_commit_callbacks)


def test_list_is_masked_newest_first_with_counts_and_filters(admin_api, placed):  # noqa: F811
    res = admin_api.get(URL)
    assert res.status_code == 200
    body = res.json()
    assert body["counts"] == {"all": 6, "queued": 0, "sent": 6, "failed": 0}
    rows = body["results"]
    assert {r["template"] for r in rows} == {"order_placed", "order_receipt", "merchant_order"}
    assert all("****" in r["to"] or "***@" in r["to"] for r in rows)
    assert not any(BUYER in r["to"] or "jane@example.com" in r["to"] for r in rows)
    receipt = next(r for r in rows if r["template"] == "order_receipt")
    assert receipt["audience"] == "buyer" and receipt["recipient"] == "Jane Wanjiku"
    assert receipt["order"] == placed.number and receipt["templateLabel"] == "Receipt" and receipt["canResend"]

    stores = admin_api.get(URL, {"audience": "merchant"}).json()["results"]
    assert len(stores) == 4 and {r["recipient"] for r in stores} == set(Merchant.objects.values_list("name", flat=True))
    samsung = Merchant.objects.get(contact_phone=SAMSUNG_PHONE)
    assert len(admin_api.get(URL, {"q": samsung.name}).json()["results"]) == 2
    assert len(admin_api.get(URL, {"q": placed.number, "channel": "sms"}).json()["results"]) == 3
    assert admin_api.get(URL, {"q": "0712 345 678"}).json()["counts"]["all"] == 6
    assert admin_api.get(URL, {"status": "failed"}).json()["results"] == []


def test_resend_sends_the_same_message_again_as_a_new_row(admin_api, placed, outbox):  # noqa: F811
    original = NotificationLog.objects.get(template="order_placed")
    before = len(outbox.sms_to(BUYER))
    res = admin_api.post(f"{URL}{original.pk}/resend/")
    assert res.status_code == 201, res.content
    new = res.json()
    assert new["id"] != original.pk and new["resent"] is True and new["status"] == "sent"
    assert len(outbox.sms_to(BUYER)) == before + 1
    assert outbox.sms_to(BUYER)[-1] == outbox.sms_to(BUYER)[0]
    assert len(outbox.sms) == 4 and len(outbox.emails) == 3  # 3 texts + this one; no other message went again
    again = admin_api.post(f"{URL}{new['id']}/resend/").json()
    assert NotificationLog.objects.get(pk=again["id"]).key.endswith("-again-2")


def test_resend_uses_the_stores_number_now_and_refuses_without_one(admin_api, placed, outbox):  # noqa: F811
    log = NotificationLog.objects.filter(template="merchant_order", channel="sms").first()
    merchant = Merchant.objects.get(pk=int(log.key.split("-merchant-")[1].split("-")[0]))
    merchant.contact_phone = "254799000111"
    merchant.save()
    assert admin_api.post(f"{URL}{log.pk}/resend/").status_code == 201
    assert outbox.sms[-1][0] == "254799000111"

    merchant.contact_phone = ""
    merchant.save()
    res = admin_api.post(f"{URL}{log.pk}/resend/")
    assert res.status_code == 400 and res.json()["detail"] == [services.NO_CONTACT]


def test_password_reset_emails_cant_be_resent(admin_api, outbox, django_capture_on_commit_callbacks):  # noqa: F811
    buyer = UserFactory(email="jane@example.com")
    with django_capture_on_commit_callbacks(execute=True):
        services.password_reset(buyer, "https://bigstore.co.ke/reset-password?uid=x&token=y")
    log = NotificationLog.objects.get(template="password_reset")
    row = admin_api.get(URL, {"audience": "buyer"}).json()["results"][0]
    assert row["canResend"] is False and row["recipient"] == ""
    res = admin_api.post(f"{URL}{log.pk}/resend/")
    assert res.status_code == 400 and res.json()["detail"] == [services.NOT_RESENDABLE]
