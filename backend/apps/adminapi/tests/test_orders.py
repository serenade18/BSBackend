import pytest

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
        "phone": None, "receipt": None, "failureReason": None, "createdAt": None, "completedAt": None,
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
