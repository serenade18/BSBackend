"""Cookies, bearer tokens, CSRF, refresh, logout and /me."""

import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.tokens import issue_tokens

from .conftest import sign_in
from .factories import UserFactory

pytestmark = pytest.mark.django_db
ME = "/api/auth/me/"
REFRESH = "/api/auth/refresh/"


def test_me_needs_a_session(api):
    res = api.get(ME)
    assert res.status_code == 401
    assert res.json() == {"detail": "Authentication credentials were not provided."}


def test_me_with_the_access_cookie(signed_in, user):
    res = signed_in.get(ME)
    assert res.status_code == 200
    assert res.json()["id"] == user.public_id
    assert "csrftoken" in res.cookies or "csrftoken" in signed_in.cookies


def test_me_with_a_bearer_token(api, user):
    access = str(issue_tokens(user, remember=False).access_token)
    res = api.get(ME, HTTP_AUTHORIZATION=f"Bearer {access}")
    assert res.status_code == 200
    assert res.json()["email"] == user.email


def test_a_bad_or_expired_access_cookie_is_treated_as_signed_out(api, user):
    api.cookies["access"] = "not-a-token"
    assert api.get(ME).status_code == 401
    assert api.get("/api/health/").status_code in (200, 503)  # public endpoints still work


def test_api_never_exposes_the_integer_pk(api, user):
    token = RefreshToken.for_user(user)
    assert token["sub"] == user.public_id


def test_cookie_writes_need_the_csrf_header(user):
    client = APIClient(enforce_csrf_checks=True)
    sign_in(client, user.email)

    res = client.patch(ME, {"firstName": "Janet"}, format="json")
    assert res.status_code == 403
    assert res.json() == {"detail": "Your session check failed. Reload the page and try again."}

    token = client.cookies["csrftoken"].value
    res = client.patch(ME, {"firstName": "Janet"}, format="json", HTTP_X_CSRFTOKEN=token)
    assert res.status_code == 200
    assert res.json()["firstName"] == "Janet"


def test_bearer_writes_do_not_need_csrf(user):
    client = APIClient(enforce_csrf_checks=True)
    access = str(issue_tokens(user, remember=False).access_token)
    res = client.patch(ME, {"firstName": "Janet"}, format="json", HTTP_AUTHORIZATION=f"Bearer {access}")
    assert res.status_code == 200


def test_refresh_rotates_and_blacklists_the_old_token(signed_in):
    old = signed_in.cookies["refresh"].value

    res = signed_in.post(REFRESH)
    assert res.status_code == 204
    new = res.cookies["refresh"].value
    assert new != old
    assert res.cookies["access"].value

    signed_in.cookies["refresh"] = old  # replaying the old token fails
    res = signed_in.post(REFRESH)
    assert res.status_code == 401
    assert res.json() == {"detail": "Your session has ended. Sign in again."}
    assert res.cookies["refresh"]["max-age"] == 0  # cleared


def test_refresh_keeps_remember_me(api, user):
    sign_in(api, user.email, remember=True)
    res = api.post(REFRESH)
    assert res.cookies["refresh"]["max-age"] == 30 * 24 * 60 * 60

    other = APIClient()
    sign_in(other, user.email, remember=False)
    assert other.post(REFRESH).cookies["refresh"]["max-age"] == ""


def test_refresh_without_a_cookie(api):
    res = api.post(REFRESH)
    assert res.status_code == 401
    assert res.json() == {"detail": "Your session has ended. Sign in again."}


def test_refresh_needs_csrf(user):
    client = APIClient(enforce_csrf_checks=True)
    sign_in(client, user.email)
    assert client.post(REFRESH).status_code == 403
    token = client.cookies["csrftoken"].value
    assert client.post(REFRESH, HTTP_X_CSRFTOKEN=token).status_code == 204


def test_refresh_fails_for_a_deactivated_user(signed_in, user):
    user.is_active = False
    user.save()
    assert signed_in.post(REFRESH).status_code == 401


def test_logout_clears_cookies_and_revokes_the_refresh_token(signed_in):
    refresh = signed_in.cookies["refresh"].value

    res = signed_in.post("/api/auth/logout/")
    assert res.status_code == 204
    assert res.cookies["access"]["max-age"] == 0
    assert res.cookies["refresh"]["max-age"] == 0
    assert signed_in.get(ME).status_code == 401

    signed_in.cookies["refresh"] = refresh
    assert signed_in.post(REFRESH).status_code == 401


def test_logout_when_already_signed_out(api):
    assert api.post("/api/auth/logout/").status_code == 204


# ---- PATCH /me --------------------------------------------------------------------------


def test_update_profile(signed_in, user):
    res = signed_in.patch(
        ME,
        {"firstName": " Janet ", "lastName": "Otieno", "email": "Janet@Example.com", "phone": "+254 799 111 222"},
        format="json",
    )
    assert res.status_code == 200
    assert res.json() == {
        "id": user.public_id,
        "firstName": "Janet",
        "lastName": "Otieno",
        "email": "janet@example.com",
        "phone": "254799111222",
    }


def test_update_profile_with_its_own_email_and_phone(signed_in, user):
    res = signed_in.patch(ME, {"email": "JANE@example.com", "phone": "0712345678"}, format="json")
    assert res.status_code == 200


def test_another_account_uses_this_email(signed_in):
    UserFactory(email="taken@example.com", phone="254799000000")
    res = signed_in.patch(ME, {"email": "TAKEN@example.com"}, format="json")
    assert res.status_code == 400
    assert res.json() == {"email": ["Another account already uses this email."]}


def test_another_account_uses_this_number(signed_in):
    UserFactory(email="taken@example.com", phone="254799000000")
    res = signed_in.patch(ME, {"phone": "0799 000 000"}, format="json")
    assert res.status_code == 400
    assert res.json() == {"phone": ["Another account already uses this number."]}


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("firstName", "", "Enter your first name."),
        ("lastName", " ", "Enter your last name."),
        ("email", "jane", "Enter an email address, like name@example.com."),
        ("phone", "0812345678", "Enter a Kenyan mobile number, like 0712 345 678."),
    ],
)
def test_update_profile_messages(signed_in, field, value, message):
    res = signed_in.patch(ME, {field: value}, format="json")
    assert res.status_code == 400
    assert res.json() == {field: [message]}
