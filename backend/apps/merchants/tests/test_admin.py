import pytest

from apps.accounts.models import User
from apps.core.tests.images import upload
from apps.merchants.models import Merchant

from .factories import MerchantFactory

pytestmark = pytest.mark.django_db
BASE = "/django-admin/merchants/merchant/"


@pytest.fixture
def admin_client(client):
    admin = User.objects.create_superuser(email="admin@bigstore.co.ke", phone="0700000001", password="Admin-pass-2026")
    client.force_login(admin)
    return client


def test_list_search_and_filters_load(admin_client):
    MerchantFactory(brand="Samsung", logo=upload("samsung.png"))
    MerchantFactory(brand="Sony", status=Merchant.Status.PAUSED)
    assert admin_client.get(BASE).status_code == 200
    res = admin_client.get(BASE, {"q": "sony"})
    assert res.status_code == 200
    assert b"Sony Official Store" in res.content
    assert b"Samsung Official Store" not in res.content
    assert admin_client.get(BASE, {"status__exact": "paused"}).status_code == 200


def test_add_merchant_with_a_logo(admin_client):
    res = admin_client.post(
        f"{BASE}add/",
        {
            "name": "TCL Official Store",
            "brand": "TCL",
            "status": "approved",
            "contact_email": "Shop@TCL.com",
            "contact_phone": "+254 712 000 111",
            "payout_reference": "",
            "logo": upload("tcl.png", size=(200, 80)),
        },
    )
    assert res.status_code == 302, res.context["adminform"].form.errors.as_json()
    m = Merchant.objects.get(name="TCL Official Store")
    assert (m.contact_email, m.contact_phone) == ("shop@tcl.com", "254712000111")
    assert (m.logo_width, m.logo_height) == (200, 80)


def test_add_rejects_a_bad_logo(admin_client):
    res = admin_client.post(
        f"{BASE}add/",
        {
            "name": "Sony Official Store",
            "brand": "Sony",
            "status": "approved",
            "logo": upload("sony.gif", "GIF", mode="RGB"),
        },
    )
    assert res.status_code == 200
    assert b"Upload a PNG, JPG or WebP image." in res.content
    assert not Merchant.objects.exists()


def test_pause_and_approve_actions(admin_client):
    samsung, sony = MerchantFactory(brand="Samsung"), MerchantFactory(brand="Sony")
    admin_client.post(BASE, {"action": "pause", "_selected_action": [samsung.pk, sony.pk]})
    assert set(Merchant.objects.values_list("status", flat=True)) == {"paused"}
    admin_client.post(BASE, {"action": "approve", "_selected_action": [sony.pk]})
    assert list(Merchant.objects.approved()) == [sony]


def test_buyers_cannot_open_the_admin(client):
    buyer = User.objects.create_user(email="buyer@example.com", phone="0700000002", password="Buyer-pass-2026")
    client.force_login(buyer)
    assert client.get(BASE).status_code == 302  # sent to the admin login
