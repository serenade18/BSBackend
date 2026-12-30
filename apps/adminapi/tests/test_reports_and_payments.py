import pytest

from apps.payments.models import Payment

pytestmark = pytest.mark.django_db


def test_report_by_period(admin_api, book):
    month = admin_api.get("/api/admin/reports/").json()
    assert (month["period"], month["revenue"], month["orders"]) == ("month", 437400, 2)
    assert {r["name"]: (r["orders"], r["units"], r["revenue"]) for r in month["byBrand"]} == {
        "Samsung": (1, 2, 240000), "TCL": (1, 1, 196800),
    }  # fmt: skip
    assert {r["name"]: r["revenue"] for r in month["byMerchant"]} == {"Samsung Official Store": 240000,
                                                                      "TCL Official Store": 196800}  # fmt: skip
    assert month["byCounty"] == [{"key": "Nairobi", "name": "Nairobi", "orders": 2, "revenue": 437400}]
    assert {r["key"]: (r["orders"], r["revenue"]) for r in month["byPaymentMethod"]} == {
        "card": (1, 240300), "mpesa": (1, 197100),
    }  # fmt: skip
    assert sum(r["revenue"] for r in month["byCategory"]) == 436800  # items only, no delivery fees

    everything = admin_api.get("/api/admin/reports/?period=all").json()
    assert (everything["revenue"], everything["orders"]) == (634500, 3)
    assert admin_api.get("/api/admin/reports/?period=today").json()["orders"] == 1
    assert admin_api.get("/api/admin/reports/?period=nonsense").json()["period"] == "month"


def test_catalog_summary(admin_api, shop):
    data = admin_api.get("/api/admin/catalog-summary/").json()
    brands = {b["name"]: b for b in data["brands"]}
    assert brands["Samsung"] == {"name": "Samsung", "merchants": [], "products": 3, "live": 2}
    assert sum(c["products"] for c in data["categories"]) == 4


def test_payments_list_and_totals(admin_api, book):
    a, b = book["A"], book["B"]
    Payment.objects.create(order=a, provider="sasapay", method="mpesa", amount=a.total, status="succeeded",
                           reference="R-1", receipt="SLK1", phone="254712345678")  # fmt: skip
    Payment.objects.create(order=b, provider="paystack", method="card", amount=1, status="failed", reference="R-2",
                           failure_reason="Declined")  # fmt: skip
    Payment.objects.create(order=b, provider="paystack", method="card", amount=b.total, status="succeeded",
                           reference="R-3")  # fmt: skip
    res = admin_api.get("/api/admin/payments/").json()
    assert res["count"] == 3
    assert res["totals"] == {
        "sasapay": {"amount": 197100, "count": 1},
        "paystack": {"amount": 240300, "count": 1},
        "collected": {"amount": 0, "count": 0},
        "refundsDue": {"amount": 120300, "count": 1},
    }  # fmt: skip  (C was paid, then cancelled)
    row = next(r for r in res["results"] if r["reference"] == "R-1")
    assert row | {"createdAt": None} == {
        "reference": "R-1", "orderNumber": a.number, "customer": "Jane Wanjiku", "provider": "sasapay",
        "method": "mpesa", "amount": 197100, "status": "succeeded", "phone": "2547****678", "receipt": "SLK1", "paidWith": "",
        "failureReason": "", "refundDue": False, "createdAt": None, "completedAt": None,
    }  # fmt: skip
    assert [
        r["reference"] for r in admin_api.get("/api/admin/payments/?provider=paystack&status=failed").json()["results"]
    ] == ["R-2"]
    assert [r["reference"] for r in admin_api.get("/api/admin/payments/", {"q": "slk1"}).json()["results"]] == ["R-1"]
