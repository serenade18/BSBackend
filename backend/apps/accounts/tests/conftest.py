import pytest
from rest_framework.test import APIClient

from .factories import PASSWORD, UserFactory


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
