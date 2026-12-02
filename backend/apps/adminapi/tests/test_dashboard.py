import pytest
from django.utils import timezone

pytestmark = pytest.mark.django_db
URL = "/api/admin/dashboard/"


def test_dashboard_numbers(admin_api, book):
    data = admin_api.get(URL).json()
    assert data["tiles"] == {"revenue30": 437400, "orders30": 2, "averageOrder": 218700, "customers": 3}
    assert data["statusCounts"] == {"awaiting_payment": 1, "payment_failed": 0, "placed": 1, "confirmed": 1,
                                    "shipped": 0, "delivered": 1, "cancelled": 1}  # fmt: skip
    assert data["toFulfil"] == 2

    days = data["revenueByDay"]
    assert len(days) == 14 and days[-1]["date"] == timezone.localdate().isoformat()
    assert days[-1] == {"date": days[-1]["date"], "revenue": 197100, "orders": 1}
    assert days[-4]["revenue"] == 240300
    assert sum(d["revenue"] for d in days) == 437400  # C is cancelled, E is older than 14 days

    s25, tv = data["topProducts"]
    assert (s25["name"], s25["units"], s25["revenue"]) == ("Samsung Galaxy S25 Ultra", 2, 240000)
    assert (tv["units"], tv["revenue"], tv["image"].startswith("http")) == (1, 196800, True)
    assert set(s25) == {"productId", "name", "image", "units", "revenue"}

    assert len(data["recent"]) == 5 and "events" in data["recent"][0]


def test_dashboard_periods(admin_api, book):
    periods = admin_api.get(URL).json()["periods"]
    assert {p: (periods[p]["revenue"], periods[p]["orders"]) for p in periods} == {
        "today": (197100, 1), "week": (437400, 2), "month": (437400, 2), "all": (634500, 3),
    }  # fmt: skip
    month = periods["month"]
    assert month["mpesaShare"] == 50 and month["averageOrder"] == 218700
    assert [c["revenue"] for c in month["topCategories"]][:1] == [max(c["revenue"] for c in month["topCategories"])]
    assert {b["name"]: b["units"] for b in month["topBrands"]} == {"Samsung": 2, "TCL": 1}
    assert month["topProducts"][0]["key"] == str(month["topProducts"][0]["productId"])


def test_dashboard_side_cards(admin_api, book):
    data = admin_api.get(URL).json()
    assert data["customerCounts"] == {"total": 3, "registered": 1, "guests": 2, "firstOrderThisWeek": 1}
    # The shop: S25 (stock 10, minus 2 for B; C's unit came back when it was cancelled), Tab (1 reserved by D -> 0),
    # TV (5 - A - E = 3), Fold8 (coming soon)
    assert data["productCounts"] == {"total": 4, "live": 3, "lowStock": 1, "outOfStock": 1, "comingSoon": 1}
    assert data["catalog"]["brands"] == sorted(data["catalog"]["brands"])


def test_empty_dashboard(admin_api):
    data = admin_api.get(URL).json()
    assert data["tiles"] == {"revenue30": 0, "orders30": 0, "averageOrder": None, "customers": 0}
    assert data["periods"]["today"]["mpesaShare"] is None
    assert data["recent"] == [] and data["topProducts"] == []
