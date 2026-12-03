"""Admin accounts: separate sign-up (secret code), separate sessions, separate endpoints."""

import logging

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.tokens import issue_tokens

from .conftest import admin_sign_in, sign_in
from .factories import PASSWORD, AdminFactory

pytestmark = pytest.mark.django_db
SIGNUP = "/api/admin/auth/signup/"
CODE = "correct-horse-battery-staple"


@pytest.fixture(autouse=True)
def _signup_code(settings):
    settings.ADMIN_SIGNUP_CODE = CODE


def signup_body(**overrides):
    body = {
        "firstName": "Amina",
        "lastName": "Otieno",
        "email": "Amina@Bigstore.co.ke",
        "phone": "0711 000 222",
        "password": "Sunrise2026",
        "signupCode": CODE,
    }
    body.update(overrides)
    return body


# ---- Sign-up ------------------------------------------------------------------------------


def test_signup_creates_a_staff_account_and_signs_it_in_to_admin_only(api):
    res = api.post(SIGNUP, signup_body(), format="json")

    assert res.status_code == 201
    assert res.json()["email"] == "amina@bigstore.co.ke"
    user = User.objects.get(email="amina@bigstore.co.ke")
    assert user.is_staff and not user.is_superuser
    assert res.cookies["admin_access"]["path"] == "/api/admin/"
    assert res.cookies["admin_refresh"]["path"] == "/api/admin/auth/"
    assert res.cookies["admin_access"]["httponly"]
    assert "access" not in res.cookies and "refresh" not in res.cookies
    assert api.get("/api/admin/auth/me/").json()["id"] == user.public_id
    assert api.get("/api/auth/me/").status_code == 401  # not signed in to the store


def test_signup_is_off_without_a_code_configured(api, settings):
    settings.ADMIN_SIGNUP_CODE = ""
    res = api.post(SIGNUP, signup_body(signupCode=""), format="json")
    assert res.status_code in (400, 403)
    res = api.post(SIGNUP, signup_body(signupCode="anything"), format="json")
    assert res.status_code == 403
    assert res.json() == {"detail": "Admin sign-up is turned off."}
    assert not User.objects.exists()


def test_wrong_code(api):
    res = api.post(SIGNUP, signup_body(signupCode="guess"), format="json")
    assert res.status_code == 400
    assert res.json() == {"signupCode": ["That admin code isn't right. Ask a Bigstore admin for it."]}
    assert not User.objects.exists()


def test_missing_code(api):
    res = api.post(SIGNUP, signup_body(signupCode=""), format="json")
    assert res.json() == {"signupCode": ["Enter the admin code."]}


def test_the_code_is_checked_before_duplicates_so_emails_cannot_be_probed(api, user):
    res = api.post(SIGNUP, signup_body(email=user.email, signupCode="guess"), format="json")
    assert res.json() == {"signupCode": ["That admin code isn't right. Ask a Bigstore admin for it."]}


def test_an_email_used_by_a_buyer_cannot_become_an_admin(api, user):
    res = api.post(SIGNUP, signup_body(email=user.email), format="json")
    assert res.status_code == 400
    assert res.json() == {"email": ["An account with this email already exists."]}
    user.refresh_from_db()
    assert not user.is_staff


def test_duplicate_phone(api, staff):
    res = api.post(SIGNUP, signup_body(email="new@bigstore.co.ke", phone="+254 711 000 222"), format="json")
    assert res.json() == {"phone": ["This number is already linked to an account."]}


def test_signup_field_messages_match_the_store(api):
    res = api.post(SIGNUP, signup_body(firstName="", password="short1"), format="json")
    assert res.json() == {
        "firstName": ["Enter your first name."],
        "password": ["Use at least 8 characters with a letter and a number."],
    }


def test_signup_is_throttled(api):
    for _ in range(5):
        api.post(SIGNUP, signup_body(signupCode="guess"), format="json")
    res = api.post(SIGNUP, signup_body(), format="json")
    assert res.status_code == 429


# ---- Separate sign-in -----------------------------------------------------------------------


def test_admin_login(api, staff):
    res = admin_sign_in(api, "0711 000 222", remember=True)
    assert res.json()["id"] == staff.public_id
    assert res.cookies["admin_refresh"]["max-age"] == 30 * 24 * 60 * 60


def test_a_buyer_cannot_sign_in_to_admin(api, user):
    res = api.post("/api/admin/auth/login/", {"identifier": user.email, "password": PASSWORD}, format="json")
    assert res.status_code == 401
    assert res.json() == {"detail": "That email or phone number and password don't match. Check them and try again."}


def test_an_admin_cannot_sign_in_to_the_store(api, staff):
    res = api.post("/api/auth/login/", {"identifier": staff.email, "password": PASSWORD}, format="json")
    assert res.status_code == 401


def test_one_browser_can_hold_both_sessions(api, user, staff):
    sign_in(api, user.email)
    admin_sign_in(api, staff.email)
    assert api.get("/api/auth/me/").json()["id"] == user.public_id
    assert api.get("/api/admin/auth/me/").json()["id"] == staff.public_id


def test_a_buyer_session_does_not_open_admin_endpoints(signed_in):
    assert signed_in.get("/api/admin/auth/me/").status_code == 401
    assert signed_in.get("/api/admin/merchants/").status_code == 401


def test_tokens_only_work_for_their_own_kind_even_as_bearer(api, user, staff):
    buyer_token = str(issue_tokens(user, False).access_token)
    admin_token = str(issue_tokens(staff, False).access_token)

    res = api.get("/api/admin/auth/me/", HTTP_AUTHORIZATION=f"Bearer {buyer_token}")
    assert res.status_code == 401
    assert res.json() == {"detail": "This sign-in doesn't work here."}
    assert api.get("/api/auth/me/", HTTP_AUTHORIZATION=f"Bearer {admin_token}").status_code == 401
    assert api.get("/api/admin/auth/me/", HTTP_AUTHORIZATION=f"Bearer {admin_token}").status_code == 200


def test_a_copied_admin_token_in_the_store_cookie_is_ignored(api, staff):
    api.cookies["access"] = str(issue_tokens(staff, False).access_token)
    assert api.get("/api/auth/me/").status_code == 401


def test_admin_refresh_and_logout_leave_the_store_session_alone(api, user, staff):
    sign_in(api, user.email)
    admin_sign_in(api, staff.email)

    assert api.post("/api/admin/auth/refresh/").status_code == 204
    res = api.post("/api/admin/auth/logout/")
    assert res.status_code == 204
    assert res.cookies["admin_access"]["max-age"] == 0
    assert "access" not in res.cookies
    assert api.get("/api/admin/auth/me/").status_code == 401
    assert api.get("/api/auth/me/").status_code == 200


def test_a_demoted_admin_loses_access(admin_api, staff):
    staff.is_staff = False
    staff.save()
    assert admin_api.get("/api/admin/auth/me/").status_code == 401
    assert admin_api.post("/api/admin/auth/refresh/").status_code == 401


def test_admin_writes_need_csrf(staff):
    client = APIClient(enforce_csrf_checks=True)
    admin_sign_in(client, staff.email)
    assert client.patch("/api/admin/auth/me/", {"firstName": "Ami"}, format="json").status_code == 403
    token = client.cookies["csrftoken"].value
    res = client.patch("/api/admin/auth/me/", {"firstName": "Ami"}, format="json", HTTP_X_CSRFTOKEN=token)
    assert res.status_code == 200


def test_admin_password_change(admin_api, staff):
    res = admin_api.post(
        "/api/admin/auth/password/change/",
        {"currentPassword": PASSWORD, "newPassword": "Moonlight2027"},
        format="json",
    )
    assert res.status_code == 204
    assert "admin_access" in res.cookies and "access" not in res.cookies
    staff.refresh_from_db()
    assert staff.check_password("Moonlight2027")


def test_store_password_reset_ignores_admin_accounts(api, staff, caplog):
    with caplog.at_level(logging.INFO, logger="apps.accounts.services"):
        assert api.post("/api/auth/password-reset/", {"email": staff.email}, format="json").status_code == 204
    assert not [r for r in caplog.records if "reset-password?" in r.getMessage()]


def test_admin_factory_makes_staff():
    assert AdminFactory().is_staff
