import pytest

from apps.accounts.models import User

pytestmark = pytest.mark.django_db
BASE = "/django-admin/accounts/user/"
NO_ADDRESSES = {"addresses-TOTAL_FORMS": "0", "addresses-INITIAL_FORMS": "0"}  # the inline's management form


@pytest.fixture
def admin_client(client):
    client.force_login(User.objects.create_superuser(email="admin@bigstore.co.ke", phone="0700000001", password="x"))
    return client


def test_user_admin_pages_load(admin_client, user):
    assert admin_client.get(BASE).status_code == 200
    assert admin_client.get(BASE, {"q": "jane"}).status_code == 200
    assert admin_client.get(f"{BASE}{user.pk}/change/").status_code == 200
    assert admin_client.get("/django-admin/accounts/address/").status_code == 200


def test_add_user_with_a_formatted_phone(admin_client):
    res = admin_client.post(
        f"{BASE}add/",
        {
            "email": "Staff@Bigstore.co.ke",
            "phone": "+254 711 222 333",
            "first_name": "Amina",
            "last_name": "Otieno",
            "usable_password": "true",
            "password1": "Sunrise2026x",
            "password2": "Sunrise2026x",
            **NO_ADDRESSES,
        },
    )
    assert res.status_code == 302, res.context["adminform"].form.errors.as_json()
    created = User.objects.get(phone="254711222333")
    assert created.email == "staff@bigstore.co.ke"
    assert created.check_password("Sunrise2026x")


def test_add_user_rejects_a_bad_phone(admin_client):
    res = admin_client.post(
        f"{BASE}add/",
        {
            "email": "x@bigstore.co.ke",
            "phone": "020 123 4567",
            "first_name": "A",
            "last_name": "B",
            "usable_password": "false",
            **NO_ADDRESSES,
        },
    )
    assert res.status_code == 200
    assert b"Enter a Kenyan mobile number, like 0712 345 678." in res.content
