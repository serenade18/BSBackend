import logging
import re

import pytest
from rest_framework.test import APIClient

from .conftest import sign_in
from .factories import PASSWORD

pytestmark = pytest.mark.django_db
CHANGE = "/api/auth/password/change/"
RESET = "/api/auth/password-reset/"
CONFIRM = "/api/auth/password-reset/confirm/"


# ---- Change -------------------------------------------------------------------------------


def test_wrong_current_password(signed_in):
    res = signed_in.post(CHANGE, {"currentPassword": "Nope12345", "newPassword": "Moonlight2027"}, format="json")
    assert res.status_code == 400
    assert res.json() == {"currentPassword": ["That isn't your current password."]}


def test_new_password_same_as_current(signed_in):
    res = signed_in.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": PASSWORD}, format="json")
    assert res.status_code == 400
    assert res.json() == {"newPassword": ["Choose a password you haven't used here."]}


@pytest.mark.parametrize(
    ("new", "message"),
    [
        ("short1", "Use at least 8 characters with a letter and a number."),
        ("password1", "That password is too easy to guess. Choose a less common one."),
    ],
)
def test_new_password_rules(signed_in, new, message):
    res = signed_in.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": new}, format="json")
    assert res.status_code == 400
    assert res.json() == {"newPassword": [message]}


def test_change_password_needs_a_session(api):
    assert (
        api.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": "Moonlight2027"}, format="json").status_code
        == 401
    )


def test_change_password_signs_out_other_sessions_but_keeps_this_one(user):
    this, other = APIClient(), APIClient()
    sign_in(this, user.email, remember=True)
    sign_in(other, user.email)
    other.post("/api/auth/refresh/")  # the other session has rotated its token once

    res = this.post(CHANGE, {"currentPassword": PASSWORD, "newPassword": "Moonlight2027"}, format="json")

    assert res.status_code == 204
    assert res.cookies["refresh"]["max-age"] == 30 * 24 * 60 * 60  # still "remembered"
    assert this.get("/api/auth/me/").status_code == 200
    assert this.post("/api/auth/refresh/").status_code == 204
    assert other.post("/api/auth/refresh/").status_code == 401
    user.refresh_from_db()
    assert user.check_password("Moonlight2027")


# ---- Reset --------------------------------------------------------------------------------


def _link_from_log(caplog) -> tuple[str, str]:
    found = [r.getMessage() for r in caplog.records if "reset-password?" in r.getMessage()]
    assert len(found) == 1
    uid, token = re.search(r"uid=([^&]+)&token=(\S+)", found[0]).groups()
    return uid, token


def test_reset_is_204_whether_or_not_the_account_exists(api, user, caplog):
    with caplog.at_level(logging.INFO, logger="apps.accounts.services"):
        assert api.post(RESET, {"email": "nobody@example.com"}, format="json").status_code == 204
        assert not [r for r in caplog.records if "reset-password?" in r.getMessage()]
        assert api.post(RESET, {"email": "JANE@example.com"}, format="json").status_code == 204
    uid, _ = _link_from_log(caplog)
    assert uid == user.public_id
    assert any(
        f"http://localhost:3000/reset-password?uid={user.public_id}&token=" in r.getMessage() for r in caplog.records
    )


def test_reset_needs_an_email_address(api):
    res = api.post(RESET, {"email": "jane"}, format="json")
    assert res.status_code == 400
    assert res.json() == {"email": ["Enter an email address, like name@example.com."]}


def test_reset_confirm_sets_the_password_once(api, user, caplog):
    sessions = APIClient()
    sign_in(sessions, user.email)
    with caplog.at_level(logging.INFO, logger="apps.accounts.services"):
        api.post(RESET, {"email": user.email}, format="json")
    uid, token = _link_from_log(caplog)

    res = api.post(CONFIRM, {"uid": uid, "token": token, "newPassword": "Moonlight2027"}, format="json")
    assert res.status_code == 204
    user.refresh_from_db()
    assert user.check_password("Moonlight2027")
    assert sessions.post("/api/auth/refresh/").status_code == 401  # old sessions signed out

    again = api.post(CONFIRM, {"uid": uid, "token": token, "newPassword": "Starlight2028"}, format="json")
    assert again.status_code == 400
    assert again.json() == {"token": ["This reset link has expired or has already been used. Ask for a new one."]}


@pytest.mark.parametrize(("uid", "token"), [("u_unknown", "abc-123"), (None, "bad-token")])
def test_reset_confirm_with_a_bad_link(api, user, uid, token):
    res = api.post(
        CONFIRM, {"uid": uid or user.public_id, "token": token, "newPassword": "Moonlight2027"}, format="json"
    )
    assert res.status_code == 400
    assert res.json() == {"token": ["This reset link has expired or has already been used. Ask for a new one."]}


def test_reset_confirm_checks_the_new_password(api, user, caplog):
    with caplog.at_level(logging.INFO, logger="apps.accounts.services"):
        api.post(RESET, {"email": user.email}, format="json")
    uid, token = _link_from_log(caplog)
    res = api.post(CONFIRM, {"uid": uid, "token": token, "newPassword": "weak"}, format="json")
    assert res.status_code == 400
    assert res.json() == {"newPassword": ["Use at least 8 characters with a letter and a number."]}


def test_reset_is_throttled(api, user):
    for _ in range(5):
        api.post(RESET, {"email": user.email}, format="json")
    res = api.post(RESET, {"email": user.email}, format="json")
    assert res.status_code == 429
    assert res.json() == {"detail": "Too many attempts. Wait a while and try again."}
