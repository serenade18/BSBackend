from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.alerts import services
from apps.alerts.models import ProductAlert
from apps.catalog.models import Product
from apps.promotions.models import Deal, DealItem

pytestmark = pytest.mark.django_db
URL = "/api/alerts/"
PHONE, EMAIL = "254712345678", "jane@example.com"


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    at(monkeypatch, 12)


def at(monkeypatch, hour):
    monkeypatch.setattr(services, "_hour", lambda: hour)


def ask(api, variant, kind="stock", contact="0712 345 678"):
    return api.post(URL, {"productId": variant.pk, "kind": kind, "contact": contact}, format="json")


@pytest.fixture
def send(django_capture_on_commit_callbacks):
    def run():
        with django_capture_on_commit_callbacks(execute=True):
            return services.send_due()

    return run


def test_a_restock_is_told_once(api, shop, outbox, send):
    tv = shop["tv"]
    tv.stock = 0
    tv.save()
    assert ask(api, tv).status_code == 201
    assert ask(api, tv, contact="Jane@Example.com").status_code == 201
    assert send() == 0
    tv.stock = 3
    tv.save()
    assert send() == 2
    [text] = outbox.sms_to(PHONE)
    assert "available now at KES 196,800" in text and text.endswith("/product/tcl-75c645") and len(text) <= 160
    [mail] = outbox.emails_to(EMAIL)
    assert mail["subject"] == 'TCL 75C645 75" 4K QLED is available now'
    assert "Ksh196,800" in mail["html"] and "only message" in mail["text"]
    assert send() == 0


def test_coming_soon_is_told_when_it_goes_on_sale(api, shop, outbox, send):
    fold = shop["fold8"]
    assert ask(api, fold).status_code == 201
    assert "detail" in ask(api, fold, kind="price").json()  # no price to drop from yet
    fold.price, fold.stock = 210000, 4
    fold.save()
    assert send() == 0  # still marked coming soon
    Product.objects.filter(pk=fold.product_id).update(status="active")
    assert send() == 1 and "KES 210,000" in outbox.sms_to(PHONE)[0]


def test_a_price_drop_by_edit_or_timed_deal(api, shop, outbox, send):
    tv, s25 = shop["tv"], shop["s25"]
    ask(api, tv, "price")
    ask(api, s25, "price", EMAIL)
    tv.price = 199000
    tv.save()
    assert send() == 0  # dearer isn't news
    tv.price = 189000
    tv.save()
    now = timezone.now()
    deal = Deal.objects.create(name="Weekend", starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=5))
    DealItem.objects.create(deal=deal, variant=s25, price=110000)
    assert send() == 2
    assert "is now KES 189,000, down from KES 196,800" in outbox.sms_to(PHONE)[0]
    [mail] = outbox.emails_to(EMAIL)
    assert mail["subject"] == "Price drop: Samsung Galaxy S25 Ultra 256GB is now Ksh110,000"
    assert "you save Ksh10,000" in mail["text"] and "This price ends on" in mail["text"]


def test_a_price_drop_waits_until_it_can_be_bought(api, shop, outbox, send):
    tv = shop["tv"]
    ask(api, tv, "price")
    tv.price, tv.stock = 150000, 0
    tv.save()
    assert send() == 0
    tv.stock = 1
    tv.save()
    assert send() == 1


def test_no_sms_at_night(api, shop, outbox, send, monkeypatch):
    fold = shop["fold8"]
    ask(api, fold)
    ask(api, fold, contact=EMAIL)
    fold.price, fold.stock = 210000, 4
    fold.save()
    Product.objects.filter(pk=fold.product_id).update(status="active")
    at(monkeypatch, 22)
    assert send() == 1 and not outbox.sms and outbox.emails_to(EMAIL)
    at(monkeypatch, 8)
    assert send() == 1 and outbox.sms_to(PHONE)


def test_long_names_still_fit_one_sms(api, shop, outbox, send):
    tv = shop["tv"]
    tv.name, tv.stock = "Television " * 14, 0
    tv.save()
    ask(api, tv)
    tv.stock = 1
    tv.save()
    send()
    assert len(outbox.sms_to(PHONE)[0]) <= 160 and "..." in outbox.sms_to(PHONE)[0]


def test_asking_again_keeps_one_alert_and_hides_whose_it_is(api, shop):
    tv = shop["tv"]
    first = ask(api, tv, "price").json()["token"]
    tv.price = 190000
    tv.save()
    assert first and ask(api, tv, "price", "+254712345678").json() == {"token": None}
    assert ProductAlert.objects.get().from_price == 190000


def test_problems_are_explained(api, shop, monkeypatch):
    assert "contact" in ask(api, shop["fold8"], contact="12345").json()
    assert "contact" in ask(api, shop["fold8"], contact="jane@").json()
    assert "in stock now" in str(ask(api, shop["tv"]).json()["detail"])
    assert api.post(URL, {"productId": 999999, "kind": "stock", "contact": EMAIL}, format="json").status_code == 400
    monkeypatch.setattr(services, "MAX_WAITING", 1)
    ask(api, shop["tv"], "price", EMAIL)
    assert "a lot of alerts" in str(ask(api, shop["fold8"], contact=EMAIL).json()["detail"])


def test_cancelling(api, shop, outbox, send):
    token = ask(api, shop["tv"], "price").json()["token"]
    assert api.delete(f"{URL}nope/").status_code == 404
    assert api.delete(f"{URL}{token}/").status_code == 204
    assert not ProductAlert.objects.exists()


def test_a_buyer_sees_only_their_own(signed_in, shop):
    api = APIClient()  # signed out
    assert api.get(URL).status_code in (401, 403)
    ask(api, shop["tv"], "price", "other@example.com")
    ask(signed_in, shop["tv"], "price")
    [mine] = signed_in.get(URL).json()
    assert (mine["contact"], mine["fromPrice"], mine["product"]["slug"]) == (PHONE, 196800, "tcl-75c645")
    assert ask(signed_in, shop["tv"], "price").json()["token"] == mine["token"]


def test_admin_sees_demand_without_contacts(admin_api, shop):
    api = APIClient()  # signed out
    ask(api, shop["fold8"])
    ask(api, shop["fold8"], contact=EMAIL)
    ask(api, shop["tv"], "price")
    rows = admin_api.get("/api/admin/alerts/").json()
    assert [(r["slug"], r["waitingStock"], r["waitingPrice"], r["told"]) for r in rows] == [
        ("galaxy-z-fold8", 2, 0, 0), ("tcl-75c645", 0, 1, 0)]  # fmt: skip
    assert "jane" not in str(rows) and "2547" not in str(rows)
    assert api.get("/api/admin/alerts/").status_code in (401, 403)
