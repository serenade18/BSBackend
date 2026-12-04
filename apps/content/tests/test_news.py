import pytest

from apps.accounts.tests.conftest import admin_api, staff, user  # noqa: F401  (shared fixtures)
from apps.content.models import NewsPost
from apps.core.tests.images import upload

pytestmark = pytest.mark.django_db
ADMIN = "/api/admin/news-posts/"


def post_form(**overrides):
    form = {"date": "2026-11-24", "title": "QLED or LED: Which Smart TV?", "excerpt": "A quick guide.",
            "background": "#eaf0f6", "image": upload("tv.png", size=(40, 40)), "body": "## Why\n\nIt depends."}
    form.update(overrides)
    return form


def test_news_post_gets_a_page_and_drafts_stay_hidden(admin_api, api):  # noqa: F811
    p = admin_api.post(ADMIN, post_form(), format="multipart").json()
    assert (p["slug"], p["published"], p["body"]) == ("qled-or-led-which-smart-tv", True, "## Why\n\nIt depends.")
    assert api.get("/api/news/qled-or-led-which-smart-tv/").json()["body"] == "## Why\n\nIt depends."
    assert [n["slug"] for n in api.get("/api/news/").json()] == ["qled-or-led-which-smart-tv"]
    assert [n["slug"] for n in api.get("/api/home/").json()["newsPosts"]] == ["qled-or-led-which-smart-tv"]

    # Same title again: a free address is made; a taken one typed in is refused
    again = admin_api.post(ADMIN, post_form(image=upload("b.png", size=(40, 40))), format="multipart").json()
    assert again["slug"] == "qled-or-led-which-smart-tv-2"
    taken = admin_api.patch(f"{ADMIN}{again['id']}/", {"slug": "qled-or-led-which-smart-tv"}, format="json")
    assert taken.json() == {"slug": ["Another news post already uses this web address."]}

    admin_api.patch(f"{ADMIN}{p['id']}/", {"published": False}, format="json")
    assert api.get("/api/news/qled-or-led-which-smart-tv/").status_code == 404
    assert [n["slug"] for n in api.get("/api/news/").json()] == ["qled-or-led-which-smart-tv-2"]
    assert NewsPost.objects.count() == 2
