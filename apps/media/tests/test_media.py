import pytest
from django.core.files.storage import default_storage
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import admin_api, admin_sign_in, staff  # noqa: F401  (shared fixtures)
from apps.accounts.tests.factories import AdminFactory
from apps.core.tests.images import upload
from apps.media.models import MediaFile

pytestmark = pytest.mark.django_db
URL = "/api/admin/media/"


def test_upload_lists_newest_first_and_keeps_one_copy(admin_api):  # noqa: F811
    res = admin_api.post(URL, {"file": upload("fold.png", size=(320, 180))}, format="multipart")
    assert res.status_code == 201, res.content
    first = res.json()
    assert (first["name"], first["width"], first["height"]) == ("fold.png", 320, 180)
    assert first["uploadedBy"]  # the staff member's name
    assert first["src"].startswith("http") and first["size"] > 0

    again = admin_api.post(URL, {"file": upload("copy.png", size=(320, 180))}, format="multipart")
    assert (again.status_code, again.json()["id"]) == (200, first["id"])  # same pixels: kept once

    admin_api.post(URL, {"file": upload("tv.jpg", fmt="JPEG", size=(200, 100))}, format="multipart")
    body = admin_api.get(URL).json()
    assert body["count"] == 2
    assert [m["name"] for m in body["results"]] == ["tv.jpg", "fold.png"]
    assert [m["name"] for m in admin_api.get(URL, {"q": "FOLD"}).json()["results"]] == ["fold.png"]


def test_upload_messages(admin_api):  # noqa: F811
    assert admin_api.post(URL, {}, format="multipart").json() == {"file": ["Choose an image to upload."]}
    res = admin_api.post(URL, {"file": upload("a.gif", fmt="GIF")}, format="multipart")
    assert res.json() == {"file": ["Upload a PNG, JPG or WebP image."]}


def test_file_bytes_and_delete(admin_api, django_capture_on_commit_callbacks):  # noqa: F811
    item = admin_api.post(URL, {"file": upload("logo.png")}, format="multipart").json()
    res = admin_api.get(f"{URL}{item['id']}/file/")
    assert res.status_code == 200 and res["Content-Type"] == "image/png"
    assert b"".join(res.streaming_content).startswith(b"\x89PNG")

    name = MediaFile.objects.get().file.name
    with django_capture_on_commit_callbacks(execute=True):
        assert admin_api.delete(f"{URL}{item['id']}/").status_code == 204
    assert not MediaFile.objects.exists()
    assert not default_storage.exists(name)
    assert admin_api.delete(f"{URL}{item['id']}/").status_code == 404


@pytest.mark.parametrize(("role", "ok"), [("catalogue", True), ("marketing", True), ("orders", False)])
def test_roles(role, ok):
    member = AdminFactory(staff_role=role)
    client = APIClient()
    admin_sign_in(client, member.email)
    assert (client.get(URL).status_code == 200) is ok
    assert APIClient().get(URL).status_code == 401
