import pytest

from .factories import PASSWORD, UserFactory

URL = "/api/auth/login/"
BAD_LOGIN = "That email or phone number and password don't match. Check them and try again."
pytestmark = pytest.mark.django_db


def login(api, identifier, password=PASSWORD, ip="10.0.0.1", **extra):
    return api.post(URL, {"identifier": identifier, "password": password, **extra}, format="json", REMOTE_ADDR=ip)


@pytest.mark.parametrize(
    "identifier",
    [
        "jane@example.com",
        "  JANE@Example.com ",
        "254712345678",
        "0712345678",
        "0712 345 678",
        "0712-345-678",
        "(0712) 345 678",
        "712345678",
        "+254712345678",
        "+254 712 345 678",
    ],
)
def test_login_by_email_or_any_phone_format(api, user, identifier):
    res = login(api, identifier)

    assert res.status_code == 200
    assert res.json() == {
        "id": user.public_id,
        "firstName": "Jane",
        "lastName": "Wanjiku",
        "email": "jane@example.com",
        "phone": "254712345678",
    }
    assert "access" in res.cookies and "refresh" in res.cookies
    user.refresh_from_db()
    assert user.last_login is not None


@pytest.mark.parametrize(
    ("identifier", "password"),
    [
        ("jane@example.com", "Wrong-password1"),
        ("nobody@example.com", PASSWORD),
        ("0799 999 999", PASSWORD),
        ("", PASSWORD),
        ("jane@example.com", ""),
    ],
)
def test_any_failure_is_the_same_401(api, user, identifier, password):
    res = login(api, identifier, password)

    assert res.status_code == 401
    assert res.json() == {"detail": BAD_LOGIN}
    assert "access" not in res.cookies


def test_missing_fields_are_the_same_401(api, user):
    res = api.post(URL, {}, format="json")
    assert res.status_code == 401
    assert res.json() == {"detail": BAD_LOGIN}


def test_deactivated_account_cannot_sign_in(api, user):
    user.is_active = False
    user.save()
    assert login(api, user.email).status_code == 401


def test_remember_keeps_the_refresh_cookie_for_30_days(api, user):
    res = login(api, user.email, remember=True)
    assert res.cookies["refresh"]["max-age"] == 30 * 24 * 60 * 60


def test_without_remember_the_refresh_cookie_lasts_for_the_browser_session(api, user):
    res = login(api, user.email, remember=False)
    assert res.cookies["refresh"]["max-age"] == ""
    assert res.cookies["refresh"]["expires"] == ""
    assert res.cookies["access"]["max-age"] == 15 * 60


def test_throttled_after_5_attempts_per_ip(api, db):
    for n in range(5):
        assert login(api, f"someone{n}@example.com", ip="10.0.0.9").status_code == 401

    res = login(api, "someone-else@example.com", ip="10.0.0.9")
    assert res.status_code == 429
    assert res.json() == {"detail": "Too many attempts. Wait a minute and try again."}
    assert login(api, "someone-else@example.com", ip="10.0.0.10").status_code == 401  # other IPs unaffected


def test_throttled_after_5_attempts_per_identifier_from_any_ip(api, user):
    # The same account typed in different formats counts as one identifier
    formats = ["0712345678", "+254 712 345 678", "712345678", "254712345678", "0712 345 678"]
    for n, identifier in enumerate(formats):
        assert login(api, identifier, "Wrong-password1", ip=f"10.1.0.{n}").status_code == 401

    res = login(api, user.phone, ip="10.1.0.99")  # right password, new IP: still blocked
    assert res.status_code == 429
    assert login(api, "other@example.com", ip="10.1.0.98").status_code == 401


def test_other_users_are_not_affected_by_one_accounts_throttle(api, user):
    other = UserFactory(email="other@example.com")
    for n in range(5):
        login(api, user.email, "Wrong-password1", ip=f"10.2.0.{n}")
    assert login(api, other.email, ip="10.2.0.50").status_code == 200
