import pytest
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import admin_sign_in, sign_in
from apps.core.tests.images import upload
from apps.merchants.models import Merchant

from .factories import MerchantFactory

pytestmark = pytest.mark.django_db
LIST = "/api/admin/merchants/"


def test_signed_out_and_buyers_are_refused(api, user):
    assert api.get(LIST).status_code == 401
    assert api.post(LIST, {"name": "X", "brand": "X"}, format="json").status_code == 401
    sign_in(api, user.email)
    assert api.get(LIST).status_code == 401
    assert api.patch(f"{LIST}samsung-official-store/", {"status": "paused"}, format="json").status_code == 401


def test_list_shape_sorted_by_name(admin_api):
    MerchantFactory(brand="TCL", logo=upload("tcl.png", size=(300, 120)), contact_phone="254712000111")
    MerchantFactory(brand="Apple", status=Merchant.Status.PAUSED)

    res = admin_api.get(LIST)
    assert res.status_code == 200
    apple, tcl = res.json()
    assert apple == {
        "id": "apple-official-store",
        "name": "Apple Official Store",
        "brand": "Apple",
        "logo": None,
        "status": "paused",
        "contactEmail": "apple@example.com",
        "contactPhone": "",
        "payoutReference": "",
        "commissionRate": 0.0,
        "products": 0,
        "live": 0,
        "orders": 0,
        "units": 0,
        "revenue": 0,
    }
    assert tcl["id"] == "tcl-official-store"
    assert tcl["contactPhone"] == "254712000111"
    assert tcl["logo"]["src"].startswith("http://testserver/media/merchants/logos/tcl")
    assert (tcl["logo"]["width"], tcl["logo"]["height"], tcl["logo"]["alt"]) == (300, 120, "TCL Official Store")


def test_create_with_json(admin_api):
    res = admin_api.post(
        LIST,
        {
            "name": " Sony Official Store ",
            "brand": "Sony",
            "contactEmail": "Shop@Sony.com",
            "contactPhone": "0712 000 111",
        },
        format="json",
    )
    assert res.status_code == 201
    assert res.json()["id"] == "sony-official-store"
    assert res.json()["status"] == "approved"
    m = Merchant.objects.get()
    assert (m.name, m.contact_email, m.contact_phone) == ("Sony Official Store", "shop@sony.com", "254712000111")


def test_create_with_a_logo_upload(admin_api):
    res = admin_api.post(LIST, {"name": "TCL Official Store", "brand": "TCL", "logo": upload("tcl.webp", "WEBP")})
    assert res.status_code == 201, res.json()
    assert res.json()["logo"]["src"].endswith(".webp")
    assert res.json()["logo"]["width"] == 40


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({"brand": "Sony"}, {"name": ["Enter the store name, like Samsung Official Store."]}),
        ({"name": "Sony Official Store", "brand": " "}, {"brand": ["Enter the brand, like Samsung."]}),
        (
            {"name": "Sony Official Store", "brand": "Sony", "contactEmail": "sony"},
            {"contactEmail": ["Enter an email address, like name@example.com."]},
        ),
        (
            {"name": "Sony Official Store", "brand": "Sony", "contactPhone": "020 123 4567"},
            {"contactPhone": ["Enter a Kenyan mobile number, like 0712 345 678."]},
        ),
        (
            {"name": "Sony Official Store", "brand": "Sony", "status": "closed"},
            {"status": ["Choose approved or paused."]},
        ),
    ],
)
def test_create_messages(admin_api, body, errors):
    res = admin_api.post(LIST, body, format="json")
    assert res.status_code == 400
    assert res.json() == errors


def test_create_rejects_a_bad_logo(admin_api):
    res = admin_api.post(
        LIST, {"name": "Sony Official Store", "brand": "Sony", "logo": upload("sony.gif", "GIF", mode="RGB")}
    )
    assert res.status_code == 400
    assert res.json() == {"logo": ["Upload a PNG, JPG or WebP image."]}


def test_duplicate_name_any_case(admin_api):
    MerchantFactory(brand="Samsung")
    res = admin_api.post(LIST, {"name": "SAMSUNG official store", "brand": "Samsung"}, format="json")
    assert res.json() == {"name": ["A store with this name already exists."]}


def test_pause_and_approve(admin_api):
    MerchantFactory(brand="Sony")
    res = admin_api.patch(f"{LIST}sony-official-store/", {"status": "paused"}, format="json")
    assert res.status_code == 200
    assert res.json()["status"] == "paused"
    assert not Merchant.objects.approved().exists()


def test_rename_keeps_the_id(admin_api):
    MerchantFactory(brand="Redmi")
    res = admin_api.patch(
        f"{LIST}redmi-official-store/", {"name": "Xiaomi Official Store", "brand": "Xiaomi"}, format="json"
    )
    assert res.json()["id"] == "redmi-official-store"
    assert res.json()["name"] == "Xiaomi Official Store"


def test_rename_to_a_taken_name(admin_api):
    MerchantFactory(brand="Sony")
    MerchantFactory(brand="TCL")
    res = admin_api.patch(f"{LIST}tcl-official-store/", {"name": "sony official store"}, format="json")
    assert res.json() == {"name": ["A store with this name already exists."]}


def test_replace_and_remove_the_logo(admin_api):
    MerchantFactory(brand="TCL", logo=upload("old.png"))
    url = f"{LIST}tcl-official-store/"

    res = admin_api.patch(url, {"logo": upload("new.jpg", "JPEG", size=(90, 60))})
    assert res.json()["logo"]["src"].split("/")[-1].startswith("new")
    assert res.json()["logo"]["width"] == 90

    res = admin_api.patch(url, {"removeLogo": True}, format="json")
    assert res.json()["logo"] is None
    assert not Merchant.objects.get().logo


def test_get_one_and_unknown(admin_api):
    MerchantFactory(brand="Sony")
    assert admin_api.get(f"{LIST}sony-official-store/").json()["name"] == "Sony Official Store"
    assert admin_api.get(f"{LIST}nope/").status_code == 404
    assert admin_api.patch(f"{LIST}nope/", {"status": "paused"}, format="json").status_code == 404


def test_admin_writes_need_csrf(staff):
    client = APIClient(enforce_csrf_checks=True)
    admin_sign_in(client, staff.email)
    assert client.post(LIST, {"name": "Sony Official Store", "brand": "Sony"}, format="json").status_code == 403
