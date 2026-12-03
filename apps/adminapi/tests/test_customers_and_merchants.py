import pytest

from apps.accounts.tests.factories import UserFactory

pytestmark = pytest.mark.django_db
URL = "/api/admin/customers/"


def test_customers_grouped_by_email(admin_api, book):
    UserFactory(email="new@example.com", phone="254733000444", first_name="New", last_name="Person")
    res = admin_api.get(URL).json()
    assert res["count"] == 4 and res["registered"] == 2
    rows = {c["email"]: c for c in res["results"]}
    assert set(rows) == {"jane@example.com", "bob@example.com", "old@example.com", "new@example.com"}
    jane = rows["jane@example.com"]
    assert (jane["registered"], jane["orders"], jane["spend"]) == (True, 2, 197100)  # C is cancelled: no spend
    bob = rows["bob@example.com"]
    assert (bob["registered"], bob["orders"], bob["spend"], bob["name"], bob["phone"]) == (
        False, 1, 240300, "Bob Otieno", "254722000111"
    )  # fmt: skip
    assert rows["new@example.com"] | {"key": None} == {"key": None, "name": "New Person", "email": "new@example.com",
                                                       "phone": "254733000444", "registered": True, "orders": 0,
                                                       "spend": 0, "lastOrder": None}  # fmt: skip
    assert [c["email"] for c in res["results"]][:3] == ["bob@example.com", "jane@example.com", "old@example.com"]
    assert "dee@example.com" not in rows  # never paid


def test_customer_search(admin_api, book):
    assert [c["email"] for c in admin_api.get(URL, {"q": "otieno"}).json()["results"]] == ["bob@example.com"]
    assert [c["email"] for c in admin_api.get(URL, {"q": "0722 000 111"}).json()["results"]] == ["bob@example.com"]


def test_merchants_list_has_sales_numbers(admin_api, book):
    rows = {m["brand"]: m for m in admin_api.get("/api/admin/merchants/").json()}
    samsung, tcl = rows["Samsung"], rows["TCL"]
    assert {k: samsung[k] for k in ("products", "live", "orders", "units", "revenue")} == {
        "products": 3, "live": 2, "orders": 1, "units": 2, "revenue": 240000,  # B only (C was cancelled)
    }  # fmt: skip
    assert {k: tcl[k] for k in ("products", "live", "orders", "units", "revenue")} == {
        "products": 1, "live": 1, "orders": 2, "units": 2, "revenue": 393600,  # A and E
    }  # fmt: skip
