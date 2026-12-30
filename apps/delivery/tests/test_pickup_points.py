import pytest

from apps.delivery.models import PayOnDelivery, PickupPoint

pytestmark = pytest.mark.django_db
ADMIN = "/api/admin/pickup-points/"
ROW = {"name": "Posta Kisumu", "operator": "Posta Kenya", "county": "Kisumu", "town": "Kisumu", "address": "Oginga Odinga St",
       "fee": 250, "eta": "Ready in 2–4 business days"}  # fmt: skip


def test_staff_add_edit_and_delete_a_point(admin_api, api):
    made = admin_api.post(ADMIN, ROW, format="json")
    assert made.status_code == 201, made.json()
    assert (made.json()["payOnCollection"], made.json()["active"], made.json()["orders"]) == (True, True, 0)
    public = api.get("/api/pickup-points/").json()
    assert [(p["name"], p["fee"], p["payOnCollection"]) for p in public] == [("Posta Kisumu", 250, True)]
    pk = made.json()["id"]
    assert admin_api.patch(f"{ADMIN}{pk}/", {"active": False}, format="json").json()["active"] is False
    assert api.get("/api/pickup-points/").json() == []
    assert admin_api.delete(f"{ADMIN}{pk}/").status_code == 204


def test_a_point_needs_its_place_and_isnt_entered_twice(admin_api):
    bad = admin_api.post(ADMIN, {**ROW, "name": "", "county": "Texas", "fee": -1}, format="json")
    assert set(bad.json()) == {"name", "county", "fee"}
    admin_api.post(ADMIN, ROW, format="json")
    assert "name" in admin_api.post(ADMIN, {**ROW, "name": "posta kisumu"}, format="json").json()


def test_import_adds_and_updates_or_saves_nothing(admin_api):
    admin_api.post(ADMIN, ROW, format="json")
    rows = [{**ROW, "fee": 300}, {**ROW, "name": "Posta Kondele"}]
    done = admin_api.post(f"{ADMIN}import/", {"points": rows}, format="json").json()
    assert (done["added"], done["updated"], len(done["points"])) == (1, 1, 2)
    assert PickupPoint.objects.get(name="Posta Kisumu").fee == 300
    admin_api.post(ADMIN, {**ROW, "county": "Baringo", "town": "Kabarnet"}, format="json")
    assert [p["county"] for p in admin_api.get(ADMIN).json()] == ["Baringo", "Kisumu", "Kisumu"]

    rows = [{**ROW, "name": "Posta Maseno"}, {**ROW, "name": "Posta X", "county": "Nowhere"}]
    bad = admin_api.post(f"{ADMIN}import/", {"points": rows}, format="json")
    assert bad.status_code == 400
    assert [(p["row"], p["name"]) for p in bad.json()["problems"]] == [(2, "Posta X")]
    assert not PickupPoint.objects.filter(name="Posta Maseno").exists()


def test_buyers_cant_manage_points_or_rules(api):
    assert api.get(ADMIN).status_code in (401, 403)
    assert api.put("/api/admin/settings/pay-on-delivery/", {}, format="json").status_code in (401, 403)


def test_pay_on_delivery_is_off_until_switched_on(admin_api, api):
    url = "/api/admin/settings/pay-on-delivery/"
    assert api.get("/api/settings/pay-on-delivery/").json() == {"enabled": False, "homeDelivery": False, "maxTotal": 0}
    assert (
        "maxTotal" in admin_api.put(url, {"enabled": True, "homeDelivery": True, "maxTotal": -5}, format="json").json()
    )
    admin_api.put(url, {"enabled": True, "homeDelivery": False, "maxTotal": 50000}, format="json")
    assert PayOnDelivery.get_solo().max_total == 50000
