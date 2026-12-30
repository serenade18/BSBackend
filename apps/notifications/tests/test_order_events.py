import re

import pytest

from apps.notifications import services
from apps.notifications.models import NotificationLog
from apps.orders import services as orders
from apps.orders.models import Order, OrderEvent, OrderStatus

from .conftest import BUYER, SAMSUNG_PHONE, TCL_PHONE

pytestmark = pytest.mark.django_db
S = OrderStatus


def move(order, *statuses, capture, by=None, note=""):
    for to in statuses:
        with capture(execute=True):
            orders.transition(order, to, by=by, note=note)
    order.refresh_from_db()
    return order


def test_paid_order_buyer_gets_sms_and_receipt_each_store_gets_only_its_items(
    two_store_order, outbox, django_capture_on_commit_callbacks
):
    order = move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)

    [buyer_sms] = outbox.sms_to(BUYER)
    assert buyer_sms == (f"Bigstore: We've received KES 317,100 for order {order.number}. Paid with M-Pesa. "
                         "We'll text you when it's on its way.")  # fmt: skip
    [receipt] = outbox.emails_to("jane@example.com")
    assert receipt["subject"] == f"Receipt for your Bigstore order {order.number}"
    for body in (receipt["html"], receipt["text"]):
        assert "Samsung Galaxy S25 Ultra" in body and "TCL 75C645" in body
        assert "317,100" in body
        assert "Official Store" not in body and "merchant" not in body.lower()

    [samsung_sms] = outbox.sms_to(SAMSUNG_PHONE)
    assert samsung_sms == (f"Bigstore: New paid order {order.number}: 1 item, KES 120,000. "
                           "Deliver to Kilimani, Nairobi. Details are in your email.")  # fmt: skip
    [samsung_mail] = outbox.emails_to("samsung@example.com")
    [tcl_mail] = outbox.emails_to("tcl@example.com")
    assert len(outbox.sms_to(TCL_PHONE)) == 1
    for body in (samsung_mail["html"], samsung_mail["text"]):
        assert "Samsung Galaxy S25 Ultra" in body and "TCL" not in body and "196,800" not in body
        assert "Argwings Kodhek Rd, Apt 5B" in body
    for body in (tcl_mail["html"], tcl_mail["text"]):
        assert "TCL 75C645" in body and "Samsung" not in body and "120,000" not in body
    assert samsung_mail["subject"] == f"New paid order {order.number} for Samsung Official Store"

    logs = NotificationLog.objects.filter(order=order)
    assert logs.count() == 6 and set(logs.values_list("status", flat=True)) == {"sent"}


def test_mpesa_receipt_is_in_the_sms(two_store_order, outbox, django_capture_on_commit_callbacks):
    from apps.payments.models import Payment

    Payment.objects.create(order=two_store_order, provider="sasapay", method="mpesa", amount=two_store_order.total,
                           status="succeeded", reference="ref-1", receipt="SLK1234ABC")  # fmt: skip
    order = move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)
    assert outbox.sms_to(BUYER) == [f"Bigstore: We've received KES 317,100 for order {order.number}. "
                                    "M-Pesa receipt SLK1234ABC. We'll text you when it's on its way."]  # fmt: skip
    assert "M-Pesa receipt SLK1234ABC" in outbox.emails_to("jane@example.com")[0]["text"]


def test_store_without_contact_details_is_skipped(two_store_order, outbox, django_capture_on_commit_callbacks, shop):
    tcl = shop["tv"].product.merchant
    tcl.contact_phone, tcl.contact_email = "", ""
    tcl.save()
    move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)
    assert outbox.sms_to(TCL_PHONE) == [] and outbox.emails_to("tcl@example.com") == []
    assert len(outbox.sms_to(SAMSUNG_PHONE)) == 1


def test_confirmed_shipped_delivered_texts(two_store_order, outbox, django_capture_on_commit_callbacks):
    order = move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)
    outbox.sms.clear()
    move(order, S.CONFIRMED, S.SHIPPED, S.DELIVERED, capture=django_capture_on_commit_callbacks)
    n = order.number
    assert outbox.sms_to(BUYER) == [
        f"Bigstore: Order {n} is confirmed. We'll text you when it's on its way.",
        f"Bigstore: Order {n} is on its way. Arrives in 1-2 business days.",  # the en dash becomes a hyphen
        f"Bigstore: Order {n} has been delivered. Thank you for shopping with Bigstore.",
    ]
    assert outbox.sms_to(SAMSUNG_PHONE) == []  # merchants only hear about new orders


def test_pickup_texts_say_ready_and_collected(api, shop, outbox, django_capture_on_commit_callbacks):
    from apps.orders.tests.conftest import checkout

    res = api.post("/api/orders/", checkout((shop["tv"], 1, ""), method="pickup"), format="json")
    order = Order.objects.get(number=res.json()["number"])
    move(order, S.PLACED, S.CONFIRMED, S.SHIPPED, S.DELIVERED, capture=django_capture_on_commit_callbacks)
    texts = outbox.sms_to(BUYER)
    assert texts[2] == f"Bigstore: Order {order.number} is ready for pickup. Bring your order number and ID."
    assert texts[3] == f"Bigstore: Order {order.number} has been collected. Thank you for shopping with Bigstore."
    assert "Pickup" in outbox.emails_to("jane@example.com")[0]["text"]


def test_cancelled_before_payment_buyer_only(two_store_order, outbox, django_capture_on_commit_callbacks):
    order = move(
        two_store_order, S.CANCELLED, capture=django_capture_on_commit_callbacks, note="Cancelled by the buyer"
    )
    assert outbox.sms_to(BUYER) == [f"Bigstore: Order {order.number} has been cancelled."]
    [mail] = outbox.emails_to("jane@example.com")
    assert mail["subject"] == f"Your Bigstore order {order.number} has been cancelled"
    assert "You haven't been charged." in mail["text"]
    assert outbox.sms_to(SAMSUNG_PHONE) == [] and outbox.sms_to(TCL_PHONE) == []


def test_cancelled_after_payment_promises_refund_and_tells_the_stores(
    two_store_order, outbox, django_capture_on_commit_callbacks
):
    order = move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)
    outbox.sms.clear()
    outbox.emails.clear()
    move(order, S.CANCELLED, capture=django_capture_on_commit_callbacks)
    assert outbox.sms_to(BUYER) == [
        f"Bigstore: Order {order.number} has been cancelled. We'll refund your KES 317,100."
    ]
    assert "We'll refund the KES 317,100 you paid" in outbox.emails_to("jane@example.com")[0]["text"]
    assert outbox.sms_to(SAMSUNG_PHONE) == [
        f"Bigstore: Order {order.number} has been cancelled. Don't send the items; "
        "if they're already on the way, contact Bigstore."
    ]
    assert len(outbox.sms_to(TCL_PHONE)) == 1
    assert outbox.emails_to("samsung@example.com") == []  # cancellations to stores are SMS only


def test_payment_failed_text_has_a_link_that_opens_the_order(api, two_store_order, outbox,
                                                             django_capture_on_commit_callbacks):  # fmt: skip
    order = move(two_store_order, S.PAYMENT_FAILED, capture=django_capture_on_commit_callbacks)
    [text] = outbox.sms_to(BUYER)
    assert len(text) <= 160
    match = re.fullmatch(
        rf"Bigstore: Payment for order {order.number} didn't go through\. Pay again: "
        rf"https://bigstore\.co\.ke/checkout/confirmation\?order={order.number}&k=([0-9a-f]{{16}})",
        text,
    )
    assert match
    key = match.group(1)
    assert api.get(f"/api/orders/{order.number}/?k={key}").json()["status"] == "payment_failed"
    assert api.get(f"/api/orders/{order.number}/?k=0000000000000000").status_code == 404
    assert api.get(f"/api/orders/{order.number}/").status_code == 404

    # Paying again with the link works too, and a second failure sends a second text
    res = api.post(f"/api/orders/{order.number}/pay/?k={key}", {"method": "mpesa", "phone": "0712345678"},
                   format="json")  # fmt: skip
    assert res.status_code == 200
    order.refresh_from_db()
    assert order.status == S.AWAITING_PAYMENT
    move(order, S.PAYMENT_FAILED, capture=django_capture_on_commit_callbacks)
    assert len(outbox.sms_to(BUYER)) == 2


def test_the_same_event_is_never_sent_twice(two_store_order, outbox, django_capture_on_commit_callbacks):
    order = move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)
    event = OrderEvent.objects.get(order=order, to_status=S.PLACED)
    services.order_status_changed(order, S.AWAITING_PAYMENT, S.PLACED, event.pk)  # e.g. a duplicate hook
    assert len(outbox.sms_to(BUYER)) == 1 and len(outbox.emails_to("jane@example.com")) == 1


def test_logs_and_log_lines_mask_the_phone_and_email(two_store_order, outbox, caplog,
                                                     django_capture_on_commit_callbacks):  # fmt: skip
    caplog.set_level("INFO")
    move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)
    log = NotificationLog.objects.get(template="order_placed")
    assert log.to == "2547****678"
    assert NotificationLog.objects.get(template="order_receipt").to == "j***@example.com"
    assert BUYER not in caplog.text and "jane@example.com" not in caplog.text


def test_a_broken_notification_never_breaks_the_order(two_store_order, monkeypatch, django_capture_on_commit_callbacks):
    def boom(*args, **kwargs):
        raise RuntimeError("template exploded")

    monkeypatch.setattr(services, "_placed", boom)
    monkeypatch.setitem(services.HANDLERS, S.PLACED, boom)
    order = move(two_store_order, S.PLACED, capture=django_capture_on_commit_callbacks)
    assert order.status == S.PLACED


def test_every_buyer_and_store_text_fits_one_sms(two_store_order, outbox, django_capture_on_commit_callbacks):
    Order.objects.filter(pk=two_store_order.pk).update(town="Kilimani Estate Phase Two", county="Elgeyo-Marakwet")
    order = move(two_store_order, S.PLACED, S.CONFIRMED, S.SHIPPED, S.CANCELLED,
                 capture=django_capture_on_commit_callbacks)  # fmt: skip
    assert order.status == S.CANCELLED
    assert outbox.sms and all(len(text) <= 160 for _, text in outbox.sms), [t for _, t in outbox.sms if len(t) > 160]


def test_gsm_cleaning():
    assert services.gsm("1–2 business days · “quoted” 🎉") == '1-2 business days - "quoted"'
