import pytest

from apps.accounts.models import Address

from .factories import AddressFactory, UserFactory

pytestmark = pytest.mark.django_db
LIST = "/api/addresses/"


def body(**overrides):
    data = {
        "label": "Home",
        "name": "Jane Wanjiku",
        "phone": "0712 345 678",
        "county": "Nairobi",
        "town": "Kilimani",
        "address": "Argwings Kodhek Rd, Apt 5B",
        "notes": "",
        "makeDefault": False,
    }
    data.update(overrides)
    return data


def test_addresses_need_a_session(api):
    assert api.get(LIST).status_code == 401
    assert api.post(LIST, body(), format="json").status_code == 401


def test_create_returns_the_frontend_shape(signed_in):
    res = signed_in.post(LIST, body(), format="json")

    assert res.status_code == 201
    data = res.json()
    assert data.pop("id").startswith("a_")
    assert data == {
        "label": "Home",
        "name": "Jane Wanjiku",
        "phone": "254712345678",
        "county": "Nairobi",
        "town": "Kilimani",
        "address": "Argwings Kodhek Rd, Apt 5B",
        "notes": "",
        "isDefault": True,
    }


def test_first_address_is_the_default_and_later_ones_are_not(signed_in):
    first = signed_in.post(LIST, body(label="Home"), format="json").json()
    second = signed_in.post(LIST, body(label="Office"), format="json").json()
    assert first["isDefault"] is True
    assert second["isDefault"] is False


def test_make_default_clears_the_others(signed_in, user):
    signed_in.post(LIST, body(label="Home"), format="json")
    office = signed_in.post(LIST, body(label="Office", makeDefault=True), format="json").json()

    assert office["isDefault"] is True
    assert list(user.addresses.filter(is_default=True).values_list("label", flat=True)) == ["Office"]


def test_list_shows_the_default_first_then_oldest_first(signed_in, user):
    signed_in.post(LIST, body(label="Home"), format="json")
    signed_in.post(LIST, body(label="Office"), format="json")
    signed_in.post(LIST, body(label="Mum's", makeDefault=True), format="json")

    labels = [a["label"] for a in signed_in.get(LIST).json()]
    assert labels == ["Mum's", "Home", "Office"]


def test_set_default_endpoint(signed_in, user):
    home = signed_in.post(LIST, body(label="Home"), format="json").json()
    office = signed_in.post(LIST, body(label="Office"), format="json").json()

    res = signed_in.post(f"{LIST}{office['id']}/default/")
    assert res.status_code == 200
    assert res.json()["isDefault"] is True
    assert Address.objects.get(public_id=home["id"]).is_default is False


def test_deleting_the_default_promotes_the_next(signed_in, user):
    home = signed_in.post(LIST, body(label="Home"), format="json").json()
    signed_in.post(LIST, body(label="Office"), format="json")
    signed_in.post(LIST, body(label="Gym"), format="json")

    assert signed_in.delete(f"{LIST}{home['id']}/").status_code == 204
    remaining = signed_in.get(LIST).json()
    assert [(a["label"], a["isDefault"]) for a in remaining] == [("Office", True), ("Gym", False)]


def test_deleting_a_non_default_keeps_the_default(signed_in):
    signed_in.post(LIST, body(label="Home"), format="json")
    office = signed_in.post(LIST, body(label="Office"), format="json").json()
    signed_in.delete(f"{LIST}{office['id']}/")
    assert [(a["label"], a["isDefault"]) for a in signed_in.get(LIST).json()] == [("Home", True)]


def test_update_address(signed_in):
    office = signed_in.post(LIST, body(label="Office"), format="json").json()
    res = signed_in.patch(f"{LIST}{office['id']}/", {"town": "Westlands", "notes": "  Gate B  "}, format="json")
    assert res.status_code == 200
    assert res.json()["town"] == "Westlands"
    assert res.json()["notes"] == "Gate B"
    assert res.json()["isDefault"] is True  # still the only one


def test_update_cannot_un_default(signed_in):
    home = signed_in.post(LIST, body(), format="json").json()
    res = signed_in.patch(f"{LIST}{home['id']}/", {"makeDefault": False, "label": "House"}, format="json")
    assert res.json()["isDefault"] is True


def test_update_with_make_default(signed_in, user):
    signed_in.post(LIST, body(label="Home"), format="json")
    office = signed_in.post(LIST, body(label="Office"), format="json").json()
    res = signed_in.patch(f"{LIST}{office['id']}/", {"makeDefault": True}, format="json")
    assert res.json()["isDefault"] is True
    assert user.addresses.filter(is_default=True).count() == 1


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("label", " ", "Give this address a name, like Home."),
        ("name", "Jane", "Enter the receiver's first and last name."),
        ("name", "", "Enter the receiver's first and last name."),
        ("phone", "0712", "Enter a Kenyan mobile number, like 0712 345 678."),
        ("county", "", "Choose a county."),
        ("county", "Atlantis", "Choose a county."),
        ("town", "K", "Enter the town or area."),
        ("address", "Rd", "Enter the street, building and house or office number."),
    ],
)
def test_address_messages(signed_in, field, value, message):
    res = signed_in.post(LIST, body(**{field: value}), format="json")
    assert res.status_code == 400
    assert res.json() == {field: [message]}


def test_every_county_is_accepted(signed_in):
    for county in ("Murang'a", "Tharaka-Nithi", "Homa Bay", "Elgeyo-Marakwet"):
        assert signed_in.post(LIST, body(county=county), format="json").status_code == 201


def test_buyers_cannot_see_or_change_another_buyers_addresses(signed_in):
    theirs = AddressFactory(user=UserFactory(), is_default=True)
    url = f"{LIST}{theirs.public_id}/"

    assert signed_in.get(LIST).json() == []
    assert signed_in.patch(url, {"label": "Mine now"}, format="json").status_code == 404
    assert signed_in.delete(url).status_code == 404
    assert signed_in.post(f"{url}default/").status_code == 404
    theirs.refresh_from_db()
    assert theirs.label == "Home"


def test_one_default_per_user_is_enforced_by_the_database(user):
    from django.db import IntegrityError, transaction

    AddressFactory(user=user, is_default=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        AddressFactory(user=user, is_default=True)
