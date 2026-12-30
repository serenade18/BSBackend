import pytest
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts import staff as staff_rules
from apps.accounts.models import AdminSignIn, StaffInvite, User
from apps.accounts.roles import NOT_FOR_ROLE

from .conftest import admin_api, admin_sign_in, staff  # noqa: F401
from .factories import AdminFactory, UserFactory

pytestmark = pytest.mark.django_db
STAFF = "/api/admin/staff/"
INVITE = "/api/admin/auth/invite/"


def client_for(role: str, **kw) -> tuple[APIClient, User]:
    member = AdminFactory(staff_role=role, **kw)
    client = APIClient()
    admin_sign_in(client, member.email)
    return client, member


@pytest.fixture
def sent(monkeypatch):
    """The invitation links that would have been emailed: [(email, token)]. Sent as soon as the API asks."""
    links = []
    monkeypatch.setattr(staff_rules, "_send", lambda invite, token, by: links.append((invite.email, token)))
    monkeypatch.setattr(staff_rules.transaction, "on_commit", lambda fn, **kw: fn())
    return links


@pytest.mark.parametrize(
    ("role", "allowed", "refused"),
    [
        ("orders", [("get", "/api/admin/orders/"), ("get", "/api/admin/products/"), ("get", "/api/admin/notifications/")],
         [("post", "/api/admin/brands/"), ("get", STAFF), ("get", "/api/admin/hero-slides/"),
          ("get", "/api/admin/reports/"), ("get", "/api/admin/merchants/payouts/")]),
        ("catalogue", [("get", "/api/admin/products/"), ("post", "/api/admin/brands/"), ("get", "/api/admin/merchants/")],
         [("get", "/api/admin/orders/"), ("get", "/api/admin/merchants/payouts/"), ("get", "/api/admin/settings/delivery/")]),
        ("marketing", [("get", "/api/admin/hero-slides/"), ("get", "/api/admin/categories/")],
         [("post", "/api/admin/categories/"), ("get", "/api/admin/customers/"), ("get", STAFF)]),
    ],
)  # fmt: skip
def test_each_role_opens_only_its_areas(role, allowed, refused):
    client, _ = client_for(role)
    assert client.get("/api/admin/dashboard/").status_code == 200
    for method, url in allowed:
        res = getattr(client, method)(url, {}, format="json")
        assert res.status_code not in (401, 403), (method, url, res.status_code)
    for method, url in refused:
        res = getattr(client, method)(url, {}, format="json")
        assert res.status_code == 403, (method, url)
        assert res.json()["detail"] == NOT_FOR_ROLE


def test_me_says_the_role_and_sections():
    client, _ = client_for("marketing")
    me = client.get("/api/admin/auth/me/").json()
    assert me["role"] == "marketing" and me["roleLabel"] == "Marketing"
    assert me["sections"] == ["dashboard", "promotions", "marketing", "news", "media"]


def test_merchants_section_only_in_a_marketplace(settings):
    client, _ = client_for("catalogue")
    assert client.get("/api/admin/auth/me/").json()["sections"] == ["dashboard", "products", "media"]
    settings.MARKETPLACE = True
    assert "merchants" in client.get("/api/admin/auth/me/").json()["sections"]


def test_signup_code_makes_an_administrator(settings):
    settings.ADMIN_SIGNUP_CODE = "let-me-in"
    body = {"firstName": "Amina", "lastName": "Otieno", "email": "amina@bigstore.co.ke", "phone": "0711 000 222",
            "password": "Sunrise2026", "signupCode": "let-me-in"}  # fmt: skip
    res = APIClient().post("/api/admin/auth/signup/", body, format="json")
    assert res.status_code == 201 and res.json()["role"] == "admin"
    assert AdminSignIn.objects.filter(user__email="amina@bigstore.co.ke").count() == 1


def test_invite_accept_and_sign_in_history(admin_api, staff, sent):  # noqa: F811
    res = admin_api.post(f"{STAFF}invites/", {"email": "Kevin@Bigstore.co.ke", "role": "orders"}, format="json")
    assert res.status_code == 201, res.content
    assert res.json()["email"] == "kevin@bigstore.co.ke" and res.json()["invitedBy"] == staff.get_full_name()
    [(_, token)] = sent
    listing = admin_api.get(STAFF).json()
    assert [i["email"] for i in listing["invites"]] == ["kevin@bigstore.co.ke"]
    assert {r["id"] for r in listing["roles"]} == {"admin", "orders", "catalogue", "marketing"}

    guest = APIClient()
    info = guest.get(INVITE, {"token": token}).json()
    assert info == {"email": "kevin@bigstore.co.ke", "role": "orders", "roleLabel": "Orders"}
    body = {"token": token, "firstName": "Kevin", "lastName": "Mwangi", "phone": "0722 111 333",
            "password": "Harbour2026"}  # fmt: skip
    res = guest.post(INVITE, body, format="json")
    assert res.status_code == 201, res.content
    assert res.json()["role"] == "orders"
    assert guest.get("/api/admin/orders/").status_code == 200  # signed in
    kevin = User.objects.get(email="kevin@bigstore.co.ke")
    assert kevin.is_staff and kevin.staff_role == "orders"

    assert guest.post(INVITE, {**body, "phone": "0722 111 444"}, format="json").status_code == 400  # used once
    assert admin_api.get(STAFF).json()["invites"] == []
    history = admin_api.get(f"{STAFF}sign-ins/", {"user": kevin.public_id}).json()
    assert history["count"] == 1 and history["results"][0]["name"] == "Kevin Mwangi"
    member = next(m for m in admin_api.get(STAFF).json()["members"] if m["email"] == "kevin@bigstore.co.ke")
    assert member["role"] == "orders" and member["active"] and member["lastSignIn"]


def test_invite_refusals_resend_and_cancel(admin_api, sent):  # noqa: F811
    UserFactory(email="buyer@example.com")
    res = admin_api.post(f"{STAFF}invites/", {"email": "buyer@example.com", "role": "orders"}, format="json")
    assert res.status_code == 400 and res.json()["email"] == [staff_rules.EMAIL_HAS_ACCOUNT]
    assert admin_api.post(f"{STAFF}invites/", {"email": "a@b.co", "role": "owner"}, format="json").json() == {
        "role": ["Choose a role."]
    }

    invite = admin_api.post(f"{STAFF}invites/", {"email": "lucy@bigstore.co.ke", "role": "marketing"}, format="json")
    old_token = sent[-1][1]
    assert admin_api.post(f"{STAFF}invites/{invite.json()['id']}/resend/").status_code == 200
    new_token = sent[-1][1]
    guest = APIClient()
    assert guest.get(INVITE, {"token": old_token}).json() == {"token": [staff_rules.BAD_INVITE]}
    assert guest.get(INVITE, {"token": new_token}).status_code == 200

    # Inviting the same email again replaces the open invitation
    admin_api.post(f"{STAFF}invites/", {"email": "lucy@bigstore.co.ke", "role": "orders"}, format="json")
    assert guest.get(INVITE, {"token": new_token}).status_code == 400
    [open_one] = admin_api.get(STAFF).json()["invites"]
    assert open_one["role"] == "orders"
    assert admin_api.delete(f"{STAFF}invites/{open_one['id']}/").status_code == 204
    assert guest.get(INVITE, {"token": sent[-1][1]}).status_code == 400
    assert StaffInvite.objects.filter(cancelled_at__isnull=True).count() == 0


def test_role_changes_and_removing_access(admin_api, staff):  # noqa: F811
    me = f"{STAFF}{staff.public_id}/"
    assert admin_api.patch(me, {"role": "orders"}, format="json").json() == {"role": [staff_rules.OWN_ROLE]}
    assert admin_api.patch(me, {"active": False}, format="json").json() == {"active": [staff_rules.OWN_ACCESS]}

    client, kevin = client_for("orders")
    url = f"{STAFF}{kevin.public_id}/"
    res = admin_api.patch(url, {"role": "catalogue"}, format="json")
    assert res.status_code == 200 and res.json()["role"] == "catalogue"
    assert client.get("/api/admin/orders/").status_code == 403  # the new role applies at once
    assert client.get("/api/admin/brands/").status_code == 200

    assert admin_api.patch(url, {"active": False}, format="json").json()["active"] is False
    assert client.get("/api/admin/brands/").status_code == 401  # signed out at once
    assert client.post("/api/admin/auth/refresh/").status_code == 401
    assert APIClient().post("/api/admin/auth/login/", {"identifier": kevin.email, "password": "Sunrise2026"},
                            format="json").status_code == 401  # fmt: skip
    assert admin_api.patch(url, {"active": True}, format="json").json()["active"] is True


def test_there_is_always_an_active_administrator(staff):  # noqa: F811
    other = AdminFactory(staff_role="admin")
    client = APIClient()
    admin_sign_in(client, other.email)
    url = f"{STAFF}{staff.public_id}/"
    assert client.patch(url, {"role": "orders"}, format="json").status_code == 200
    staff.refresh_from_db()
    assert staff.staff_role == "orders"
    # `other` is now the only administrator: nobody can demote or remove them
    third = AdminFactory(staff_role="admin")
    third_client = APIClient()
    admin_sign_in(third_client, third.email)
    assert third_client.patch(f"{STAFF}{other.public_id}/", {"role": "orders"}, format="json").status_code == 200
    # `third` is now the only administrator: nobody can demote or remove them
    with pytest.raises(ValidationError) as err:
        staff_rules.update_member(third, other, role="orders")
    assert err.value.message_dict == {"role": [staff_rules.LAST_ADMIN]}
    with pytest.raises(ValidationError) as err:
        staff_rules.update_member(third, other, active=False)
    assert err.value.message_dict == {"active": [staff_rules.LAST_ADMIN]}


def test_buyers_and_strangers_cant_open_staff_pages():
    buyer = UserFactory()
    client = APIClient()
    client.force_authenticate(buyer)
    assert client.get(STAFF).status_code in (401, 403)
    assert APIClient().get(STAFF).status_code == 401
    assert APIClient().get(INVITE, {"token": "nope"}).status_code == 400
