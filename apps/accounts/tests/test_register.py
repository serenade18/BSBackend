import pytest

from apps.accounts.models import User

URL = "/api/auth/register/"
pytestmark = pytest.mark.django_db


def payload(**overrides):
    data = {
        "firstName": "Jane",
        "lastName": "Wanjiku",
        "email": "Jane@Example.com",
        "phone": "0712 345 678",
        "password": "Sunrise2026",
        "acceptedTerms": True,
        "marketingOptIn": True,
    }
    data.update(overrides)
    return data


def test_register_creates_the_account_and_signs_in(api):
    res = api.post(URL, payload(), format="json")

    assert res.status_code == 201
    body = res.json()
    assert set(body) == {"id", "firstName", "lastName", "email", "phone"}
    assert body["id"].startswith("u_")
    assert body["email"] == "jane@example.com"
    assert body["phone"] == "254712345678"
    user = User.objects.get(public_id=body["id"])
    assert user.marketing_opt_in is True
    assert user.check_password("Sunrise2026")

    for name in ("access", "refresh"):
        cookie = res.cookies[name]
        assert cookie["httponly"] and cookie["secure"]
        assert cookie["samesite"] == "Lax"
    assert res.cookies["refresh"]["path"] == "/api/auth/"
    assert api.get("/api/auth/me/").json()["id"] == body["id"]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("firstName", "  ", "Enter your first name."),
        ("lastName", "", "Enter your last name."),
        ("email", "jane@example", "Enter an email address, like name@example.com."),
        ("email", "not an email", "Enter an email address, like name@example.com."),
        ("phone", "0212 345 678", "Enter a Kenyan mobile number, like 0712 345 678."),
        ("phone", "12345", "Enter a Kenyan mobile number, like 0712 345 678."),
        ("password", "short1", "Use at least 8 characters with a letter and a number."),
        ("password", "allletters", "Use at least 8 characters with a letter and a number."),
        ("password", "12345678", "Use at least 8 characters with a letter and a number."),
        ("password", "password1", "That password is too easy to guess. Choose a less common one."),
        ("acceptedTerms", False, "Accept the terms to create your account."),
    ],
)
def test_register_field_messages(api, field, value, message):
    res = api.post(URL, payload(**{field: value}), format="json")

    assert res.status_code == 400
    assert res.json() == {field: [message]}
    assert not User.objects.exists()


def test_missing_fields_get_the_same_messages(api):
    res = api.post(URL, {}, format="json")

    assert res.status_code == 400
    assert res.json() == {
        "firstName": ["Enter your first name."],
        "lastName": ["Enter your last name."],
        "email": ["Enter an email address, like name@example.com."],
        "phone": ["Enter a Kenyan mobile number, like 0712 345 678."],
        "password": ["Enter a password."],
        "acceptedTerms": ["Accept the terms to create your account."],
    }


def test_duplicate_email_any_case(api):
    api.post(URL, payload(), format="json")
    res = api.post(URL, payload(email="JANE@example.COM", phone="0799 000 111"), format="json")

    assert res.status_code == 400
    assert res.json() == {"email": ["An account with this email already exists. Sign in instead."]}


def test_duplicate_phone_in_another_format(api):
    api.post(URL, payload(), format="json")
    res = api.post(URL, payload(email="other@example.com", phone="+254712345678"), format="json")

    assert res.status_code == 400
    assert res.json() == {"phone": ["This number is already linked to an account. Sign in instead."]}


def test_marketing_opt_in_defaults_to_false(api):
    data = payload()
    del data["marketingOptIn"]
    api.post(URL, data, format="json")
    assert User.objects.get().marketing_opt_in is False
