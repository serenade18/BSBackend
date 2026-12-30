from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.orders.models import Order, OrderEvent, OrderStatus
from apps.orders.services import order_key
from apps.orders.tests.conftest import checkout
from apps.reviews import services
from apps.reviews.models import Review

pytestmark = pytest.mark.django_db
TV = "/api/products/tcl-75c645/"


@pytest.fixture
def buy(shop):
    """A delivered order for the given lines (the TV unless told otherwise), days ago."""

    def make(*lines, email="Jane@Example.com", name="Jane Wanjiku", status=OrderStatus.DELIVERED, days=5, client=None):
        body = checkout(*(lines or [(shop["tv"], 1, "")]))
        body["contact"].update(email=email, name=name)
        res = (client or APIClient()).post("/api/orders/", body, format="json")
        assert res.status_code == 201, res.json()
        order = Order.objects.get(number=res.json()["number"])
        Order.objects.filter(pk=order.pk).update(status=status)
        if status == OrderStatus.DELIVERED:
            OrderEvent.objects.create(order=order, to_status=status, at=timezone.now() - timedelta(days=days))
        order.refresh_from_db()
        return order

    return make


def rate(order, variant, rating=5, text="", client=None):
    url = f"/api/orders/{order.number}/reviews/?k={order_key(order)}"
    return (client or APIClient()).post(url, {"productId": variant.pk, "rating": rating, "text": text}, format="json")


def test_stars_alone_show_at_once_and_reach_the_cards(api, shop, buy):
    assert (api.get(TV).json()["rating"], api.get(TV).json()["reviewCount"]) == (None, 0)
    [mine] = rate(buy(), shop["tv"], 5).json()
    assert mine["review"] == {"rating": 5, "text": "", "status": "published"} and mine["shownAs"] == "Jane W."
    rate(buy(email="ali@example.com", name="Ali Noor"), shop["tv"], 4)
    rate(buy(email="mo@example.com", name="Mo Said"), shop["tv"], 4)
    tv = api.get(TV).json()
    assert (tv["rating"], tv["reviewCount"]) == (4.3, 3)  # the cached page was dropped
    card = next(p for p in api.get("/api/products/").json() if p["slug"] == "tcl-75c645")
    assert (card["rating"], card["reviewCount"]) == (4.3, 3)


def test_words_wait_for_staff(api, admin_api, shop, buy):
    api = APIClient()
    order = buy()
    assert rate(order, shop["tv"], 2, " Loud fan \n").json()[0]["review"]["status"] == "pending"
    assert api.get(TV + "reviews/").json()["results"] == [] and api.get(TV).json()["reviewCount"] == 0
    listed = admin_api.get("/api/admin/reviews/?status=pending").json()
    assert listed["counts"] == {"all": 1, "pending": 1, "published": 0, "hidden": 0}
    [row] = listed["results"]
    assert (row["text"], row["order"], row["productSlug"]) == ("Loud fan", order.number, "tcl-75c645")
    res = admin_api.patch(
        f"/api/admin/reviews/{row['id']}/",
        {"status": "published", "reply": "Sorry. Call us and we'll check it.", "rating": 5, "text": "Great"},
        format="json",
    )
    assert (res.json()["rating"], res.json()["text"]) == (2, "Loud fan")  # staff can't change a buyer's words
    page = api.get(TV + "reviews/").json()
    [shown] = page["results"]
    assert shown["reply"].startswith("Sorry") and shown["name"] == "Jane W."
    assert (page["rating"], page["total"], page["stars"]["2"], page["more"]) == (2.0, 1, 1, False)
    assert "jane@" not in str(page).lower() and order.number not in str(page)


def test_changing_a_review(shop, buy):
    order = buy()
    rate(order, shop["tv"], 5, "Good")
    review = Review.objects.get()
    review.status = "hidden"
    review.save()
    rate(order, shop["tv"], 4, "Good")
    review.refresh_from_db()
    assert (review.rating, review.status) == (4, "hidden")  # still hidden: its words are the same
    rate(order, shop["tv"], 4, "Very good")
    review.refresh_from_db()
    assert review.status == "pending"
    rate(buy(), shop["tv"], 3)  # bought again: the same buyer's review is replaced
    review = Review.objects.get()
    assert (review.rating, review.status, review.text) == (3, "published", "")
    shop["tv"].product.refresh_from_db()
    assert (shop["tv"].product.rating, shop["tv"].product.review_count) == (3.0, 1)
    review.delete()
    shop["tv"].product.refresh_from_db()
    assert (shop["tv"].product.rating, shop["tv"].product.review_count) == (None, 0)


def test_only_buyers_with_a_delivered_order(shop, buy):
    api = APIClient()
    order = buy(status=OrderStatus.SHIPPED)
    url = f"/api/orders/{order.number}/reviews/"
    assert api.get(f"{url}?k={order_key(order)}").json() == []
    assert "delivered" in str(rate(order, shop["tv"]).json()["detail"])
    done = buy()
    assert "isn't in your order" in str(rate(done, shop["s25"]).json()["detail"])
    url = f"/api/orders/{done.number}/reviews/"
    body = {"productId": shop["tv"].pk, "rating": 5}
    for guess in ("", "?k=0000000000000000", "?email=someone@example.com"):
        assert api.get(url + guess).status_code == 404
        assert api.post(url + guess, body, format="json").status_code == 404
    assert api.post(f"{url}?email=jane@example.com", body, format="json").status_code == 200


def test_problems_are_explained(shop, buy):
    order = buy()
    for bad in (0, 6, "x", None):
        assert rate(order, shop["tv"], bad).json()["rating"] == ["Choose from 1 to 5 stars."]
    assert rate(order, shop["tv"], 5, "a" * 1501).json()["text"] == ["Keep it under 1,500 characters."]
    assert not Review.objects.exists()


def test_a_signed_in_buyer_rates_each_product_once(signed_in, shop, buy):
    order = buy((shop["s25"], 1, "256GB · Titanium Black"), (shop["tv"], 1, ""), client=signed_in)
    url = f"/api/orders/{order.number}/reviews/"
    assert [m["review"] for m in signed_in.get(url).json()] == [None, None]
    signed_in.post(url, {"productId": shop["s25"].pk, "rating": 4, "text": ""}, format="json")
    assert Review.objects.get().bought == "256GB · Titanium Black"


def test_filter_sort_and_pages(shop, buy):
    api = APIClient()
    order = buy()
    for n in range(8):
        Review.objects.create(product=shop["tv"].product, order=order, email=f"b{n}@example.com", name=f"B{n}",
                              rating=1 + n % 5, status="published")  # fmt: skip
    first = api.get(TV + "reviews/").json()
    assert (len(first["results"]), first["more"], first["count"]) == (6, True, 8)
    assert len(api.get(TV + "reviews/?page=2").json()["results"]) == 2
    assert [r["rating"] for r in api.get(TV + "reviews/?sort=lowest").json()["results"]][:2] == [1, 1]
    five = api.get(TV + "reviews/?stars=5").json()
    assert (five["count"], five["total"]) == (1, 8)
    assert api.get("/api/products/nope/reviews/").status_code == 404


def test_one_email_a_few_days_after_delivery(shop, buy, outbox, monkeypatch, django_capture_on_commit_callbacks):
    def ask():
        with django_capture_on_commit_callbacks(execute=True):
            return services.ask_due()

    outbox.emails.clear()
    order = buy(days=5)
    buy(email="early@example.com", days=1)
    buy(email="old@example.com", days=30)
    buy(email="coming@example.com", status=OrderStatus.SHIPPED)
    rate(buy(email="rated@example.com"), shop["tv"], 4)
    monkeypatch.setattr(services, "_hour", lambda: 23)
    assert ask() == 0
    monkeypatch.setattr(services, "_hour", lambda: 10)
    assert ask() == 1 and ask() == 0
    asked = [e for e in outbox.emails if "How is your" in e["subject"]]
    [mail] = asked
    assert mail["to"].lower() == "jane@example.com" and 'TCL 75C645 75"' in mail["subject"]
    link = f"/checkout/confirmation?order={order.number}&k={order_key(order)}#rate"
    assert link in mail["text"] and "Jane W." in mail["text"] and "Rate Your Order" in mail["html"]


def test_admin_only(shop, buy):
    assert APIClient().get("/api/admin/reviews/").status_code in (401, 403)


@pytest.mark.parametrize(
    ("full", "shown"),
    [("Jane Wanjiku Kamau", "Jane K."), ("Ali", "Ali"), ("  ", "Bigstore customer"), ("jane o'dera", "jane O.")],
)
def test_names_are_shortened(full, shown):
    assert services.public_name(full) == shown
