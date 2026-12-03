import pytest
from rest_framework.test import APIClient

from .factories import PASSWORD, AdminFactory, UserFactory


@pytest.fixture
def user(db):
    return UserFactory(email="jane@example.com", phone="254712345678")


def sign_in(client: APIClient, identifier: str, password: str = PASSWORD, remember: bool = False):
    res = client.post(
        "/api/auth/login/", {"identifier": identifier, "password": password, "remember": remember}, format="json"
    )
    assert res.status_code == 200, res.content
    return res


@pytest.fixture
def signed_in(api, user):
    sign_in(api, user.email)
    return api


@pytest.fixture
def staff(db):
    return AdminFactory(email="amina@bigstore.co.ke", phone="254711000222")


def admin_sign_in(client: APIClient, identifier: str, password: str = PASSWORD, remember: bool = False):
    body = {"identifier": identifier, "password": password, "remember": remember}
    res = client.post("/api/admin/auth/login/", body, format="json")
    assert res.status_code == 200, res.content
    return res


@pytest.fixture
def admin_api(api, staff):
    admin_sign_in(api, staff.email)
    return api
