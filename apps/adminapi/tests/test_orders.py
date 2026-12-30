import csv
import io
from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.notifications.models import NotificationLog
from apps.orders.models import Order, OrderEvent, OrderStatus

from .conftest import make_order

pytestmark = pytest.mark.django_db
LIST = "/api/admin/orders/"
S = OrderStatus


def test_list_tabs_counts_and_page_shape(admin_api, book):
    res = admin_api.get(LIST).json()
    assert set(res) == {"count", "next", "previous", "results", "counts"}
    assert res["count"] == 5
    assert res["counts"] == {"all": 5, "open": 2, "awaiting_payment": 1, "payment_failed": 0, "placed": 1,
                             "confirmed": 1, "shipped": 0, "delivered": 1, "cancelled": 1}  # fmt: skip
    numbers = [o["number"] for o in res["results"]]
    assert numbers[-1] == book["E"].number  # newest first

    open_ = admin_api.get(f"{LIST}?status=open").json()
    assert {o["number"] for o in open_["results"]} == {book["A"].number, book["E"].number}
    assert [o["status"] for o in admin_api.get(f"{LIST}?status=awaiting_payment").json()["results"]] == [
        "awaiting_payment"
    ]


@pytest.mark.parametrize(
    ("q", "expected"),
    [("bob otieno", "B"), ("BOB@example", "B"), ("dee@", "D"), ("0722000111", "B"), ("+254 722 000 111", "B")],
)
def test_search(admin_api, book, q, expected):
    res = admin_api.get(LIST, {"q": q}).json()
    assert [o["number"] for o in res["results"]] == [book[expected].number]
    assert res["counts"]["all"] == 1  # the tab counts follow the search


def test_search_by_number(admin_api, book):
    number = book["C"].number
    assert [o["number"] for o in admin_api.get(LIST, {"q": number}).json()["results"]] == [number]


def test_pagination(admin_api, shop):
    shop["tv"].stock = 100
    shop["tv"].save()
    for _ in range(17):
        make_order(shop, ("tv", 1), email="many@example.com")
    page2 = admin_api.get(f"{LIST}?page=2").json()
    assert page2["count"] == Order.objects.count()
    assert len(page2["results"]) == Order.objects.count() - 15


def test_detail_has_events_payments_and_notifications(admin_api, book):
    from apps.payments.models import Payment

    order = book["B"]
    Payment.objects.create(order=order, provider="paystack", method="card", amount=order.total, status="succeeded",
                           reference="BS-ref-1")  # fmt: skip
    NotificationLog.objects.create(channel="sms", to="2547****111", template="order_shipped", order=order,
                                   key="k-1", status="sent")  # fmt: skip
    data = admin_api.get(f"{LIST}{order.number}/").json()
    assert [(e["fromStatus"], e["toStatus"]) for e in data["events"]] == [
        (None, "awaiting_payment"), ("awaiting_payment", "placed"), ("placed", "confirmed"),
        ("confirmed", "shipped"), ("shipped", "delivered"),
    ]  # fmt: skip
    assert data["payments"][0] | {"createdAt": None} == {
        "reference": "BS-ref-1", "provider": "paystack", "method": "card", "amount": 240300, "status": "succeeded",
        "phone": None, "receipt": None, "paidWith": None, "failureReason": None, "createdAt": None, "completedAt": None,
    }  # fmt: skip
    assert data["notifications"] == [{"channel": "sms", "template": "order_shipped", "to": "2547****111",
                                      "status": "sent", "error": None, "sentAt": None}]  # fmt: skip
    assert (data["refundDue"], data["cancelledReason"]) == (False, "")
    assert data["total"] == 240300 and data["contact"]["email"] == "bob@example.com"
    assert admin_api.get(f"{LIST}BS-000000-0000/").status_code == 404


def test_staff_move_an_order_along_and_the_buyer_is_texted(admin_api, staff, book, django_capture_on_commit_callbacks):
    order = book["A"]
    with django_capture_on_commit_callbacks(execute=True):
        res = admin_api.patch(f"{LIST}{order.number}/", {"status": "confirmed", "note": "Phoned the buyer"},
                              format="json")  # fmt: skip
    assert res.status_code == 200
    assert res.json()["status"] == "confirmed"
    event = OrderEvent.objects.filter(order=order).last()
    assert (event.to_status, event.by, event.note) == ("confirmed", staff, "Phoned the buyer")
    assert NotificationLog.objects.filter(order=order, template="order_confirmed").exists()
    assert res.json()["events"][-1]["by"] == staff.get_full_name()


@pytest.mark.parametrize(
    ("key", "to", "message"),
    [
        ("B", "confirmed", "An order that is delivered can't go back to confirmed."),
        ("B", "cancelled", "An order that is delivered can't be changed."),
        ("E", "placed", "Orders become placed or payment failed from the payment provider's answer, not by hand."),
        ("D", "confirmed", "An order that is awaiting payment can't be marked confirmed."),
        ("A", "shipped", "An order that is placed can't be marked shipped."),
        (
            "A",
            "payment_failed",
            "Orders become placed or payment failed from the payment provider's answer, not by hand.",
        ),
        ("A", "lost", "Orders become placed or payment failed from the payment provider's answer, not by hand."),
    ],
)
def test_forbidden_changes(admin_api, book, key, to, message):
    order = book[key]
    res = admin_api.patch(f"{LIST}{order.number}/", {"status": to}, format="json")
    assert res.status_code == 400
    assert res.json() == {"status": [message]}
    assert Order.objects.get(pk=order.pk).status == order.status


def test_shipped_cant_go_back(admin_api, book):
    order = book["E"]
    admin_api.patch(f"{LIST}{order.number}/", {"status": "shipped"}, format="json")
    res = admin_api.patch(f"{LIST}{order.number}/", {"status": "confirmed"}, format="json")
    assert res.json() == {"status": ["An order that is shipped can't go back to confirmed."]}


def test_cancelling_a_paid_order_marks_the_refund(admin_api, book):
    res = admin_api.patch(f"{LIST}{book['A'].number}/", {"status": "cancelled"}, format="json").json()
    assert (res["status"], res["refundDue"], res["cancelledReason"]) == ("cancelled", True, "Cancelled by Bigstore")


def _csv(res):
    assert res.status_code == 200, res.content
    assert res["Content-Type"].startswith("text/csv")
    return list(csv.DictReader(io.StringIO(res.content.decode("utf-8-sig"))))


def test_date_and_paid_filters(admin_api, book):
    today = timezone.localdate()
    day = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    found = lambda **p: {o["number"] for o in admin_api.get(LIST, p).json()["results"]}  # noqa: E731
    num = {k: o.number for k, o in book.items()}
    assert found(**{"from": day(3)}) == {num["A"], num["B"], num["D"]}
    assert found(**{"from": day(10), "to": day(3)}) == {num["B"], num["C"]}  # both days included
    assert found(paid="no") == {num["D"]}
    assert found(paid="yes") == {num["A"], num["B"], num["C"], num["E"]}
    counts = admin_api.get(LIST, {"from": day(3), "paid": "yes"}).json()["counts"]
    assert (counts["all"], counts["placed"], counts["delivered"], counts["confirmed"]) == (2, 1, 1, 0)
    res = admin_api.get(LIST, {"from": "yesterday"})
    assert (res.status_code, res.json()) == (400, {"from": ["Use a date like 2026-12-31."]})


def test_the_day_filter_uses_nairobi_days(admin_api, book):
    # 22:30 UTC on 1 March is 01:30 on 2 March in Nairobi
    Order.objects.filter(pk=book["A"].pk).update(placed_at=datetime(2026, 3, 1, 22, 30, tzinfo=UTC))
    assert admin_api.get(LIST, {"from": "2026-03-02", "to": "2026-03-02"}).json()["count"] == 1
    assert admin_api.get(LIST, {"from": "2026-03-01", "to": "2026-03-01"}).json()["count"] == 0


def test_export_follows_the_filters(admin_api, book):
    rows = _csv(admin_api.get(f"{LIST}export/"))
    assert len(rows) == 5
    assert [r["Order"] for r in _csv(admin_api.get(f"{LIST}export/", {"status": "delivered"}))] == [book["B"].number]
    row = next(r for r in rows if r["Order"] == book["B"].number)
    assert (row["Customer"], row["Phone"], row["Units"], row["Total (Ksh)"], row["Payment method"], row["Status"]) == (
        "Bob Otieno", "0722 000 111", "2", "240300", "Card", "Delivered"
    )  # fmt: skip
    assert row["Items"].startswith("2 x ") and row["Paid"]
    cancelled = next(r for r in rows if r["Order"] == book["C"].number)
    assert (cancelled["Status"], cancelled["Refund due"]) == ("Cancelled", "Yes")


def test_export_has_every_page_and_no_formulas(admin_api, book):
    order = book["A"]
    Order.objects.filter(pk=order.pk).update(name='=HYPERLINK("http://evil.example","x")', address="+1 Moi Avenue")
    Order.objects.bulk_create(
        Order(number=f"BS-X-{i}", name="Many", email="m@example.com", phone="254712345678", delivery_method="pickup",
              delivery_eta="-", subtotal=1, total=1, payment_method="card") for i in range(20)
    )  # fmt: skip
    rows = _csv(admin_api.get(f"{LIST}export/"))
    assert len(rows) == 25
    row = next(r for r in rows if r["Order"] == order.number)
    assert row["Customer"].startswith("'=HYPERLINK") and row["Address"] == "'+1 Moi Avenue"


def test_export_is_for_order_staff(admin_api, staff, book):
    assert APIClient().get(f"{LIST}export/").status_code in (401, 403)
    staff.staff_role = "catalogue"
    staff.save()
    assert admin_api.get(f"{LIST}export/").status_code == 403
