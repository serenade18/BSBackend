import pytest

from apps.accounts.tests.conftest import sign_in

pytestmark = pytest.mark.django_db

ENDPOINTS = [
    ("get", "/api/admin/dashboard/"),
    ("get", "/api/admin/orders/"),
    ("get", "/api/admin/orders/BS-261201-1234/"),
    ("patch", "/api/admin/orders/BS-261201-1234/"),
    ("get", "/api/admin/products/"),
    ("get", "/api/admin/products/galaxy-s25-ultra-256/"),
    ("patch", "/api/admin/products/galaxy-s25-ultra-256/"),
    ("get", "/api/admin/customers/"),
    ("get", "/api/admin/reports/"),
    ("get", "/api/admin/catalog-summary/"),
    ("get", "/api/admin/payments/"),
]


@pytest.mark.parametrize(("method", "url"), ENDPOINTS)
def test_anonymous_and_buyers_are_refused(api, user, method, url):
    assert getattr(api, method)(url, {}, format="json").status_code == 401
    sign_in(api, user.email)  # a buyer session doesn't count for /api/admin/
    assert getattr(api, method)(url, {}, format="json").status_code == 401


@pytest.mark.parametrize(("method", "url"), ENDPOINTS)
def test_staff_without_is_staff_flag_are_refused(admin_api, staff, method, url):
    staff.is_staff = False
    staff.save()
    assert getattr(admin_api, method)(url, {}, format="json").status_code in (401, 403)
