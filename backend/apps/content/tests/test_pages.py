import pytest
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import admin_api, admin_sign_in, staff  # noqa: F401
from apps.accounts.tests.factories import AdminFactory
from apps.content import pages
from apps.content.models import SitePage, SiteSettings

pytestmark = pytest.mark.django_db
ADMIN = "/api/admin/pages/"


@pytest.fixture(autouse=True)
def _seeded(db):
    """The data migration's rows (a reused test database may have lost them to a flush)."""
    from importlib import import_module

    from django.apps import apps

    SitePage.objects.all().delete()
    SiteSettings.objects.all().delete()
    import_module("apps.content.migrations.0004_seed_site_pages").seed(apps, None)


def test_seeded_drafts_and_details():
    assert list(SitePage.objects.values_list("slug", "published")) == [
        ("about", False), ("returns", False), ("terms", False), ("privacy", False)
    ]  # fmt: skip
    assert SiteSettings.load().phone == "0795 703 703"


def test_public_site_lists_only_published_footer_pages(api):
    SitePage.objects.filter(slug__in=["about", "terms"]).update(published=True)
    SitePage.objects.create(slug="careers", title="Careers", body="Jobs", published=True, footer="none")
    body = api.get("/api/site/").json()
    assert body["phone"] == "0795 703 703" and "warrantyText" in body
    assert body["pages"] == [
        {"slug": "about", "title": "About Bigstore", "footer": "links"},
        {"slug": "terms", "title": "Terms & Conditions", "footer": "legal"},
    ]
    assert api.get("/api/pages/about/").json()["title"] == "About Bigstore"
    assert api.get("/api/pages/returns/").status_code == 404  # a draft
    assert api.get("/api/pages/careers/").status_code == 200  # published, just not in the footer


def test_create_edit_reorder_delete(admin_api, api):  # noqa: F811
    body = {"slug": " Delivery-Info ", "title": "Delivery", "body": "## Where\r\nAll 47 counties.", "published": True}
    res = admin_api.post(ADMIN, body, format="json")
    assert res.status_code == 201, res.content
    page = res.json()
    assert (
        page["slug"] == "delivery-info" and page["body"] == "## Where\nAll 47 counties." and page["footer"] == "links"
    )
    assert page["sortOrder"] == 4

    assert admin_api.post(ADMIN, {**body, "slug": "about"}, format="json").json() == {"slug": [pages.SLUG_TAKEN]}
    assert admin_api.post(ADMIN, {**body, "slug": "cart"}, format="json").json() == {
        "slug": ["The store already uses /cart. Choose another web address."]
    }
    assert admin_api.post(ADMIN, {**body, "slug": "two words"}, format="json").json() == {"slug": [pages.BAD_SLUG]}
    assert admin_api.post(ADMIN, {"slug": "x", "title": "", "body": "  "}, format="json").json() == {
        "title": ["Enter the page title, like Returns & Refunds."], "body": ["Write the page text."]
    }  # fmt: skip

    assert api.get("/api/pages/delivery-info/").status_code == 200
    res = admin_api.patch(f"{ADMIN}{page['id']}/", {"published": False, "slug": "delivery"}, format="json")
    assert res.json()["slug"] == "delivery" and res.json()["published"] is False
    assert api.get("/api/pages/delivery/").status_code == 404  # the cache was cleared

    ids = [p["id"] for p in admin_api.get(ADMIN).json()]
    order = admin_api.put(f"{ADMIN}order/", {"ids": ids[::-1]}, format="json").json()
    assert [p["id"] for p in order] == ids[::-1]
    assert admin_api.delete(f"{ADMIN}{page['id']}/").status_code == 204
    assert not SitePage.objects.filter(pk=page["id"]).exists()


def test_edit_site_details(admin_api, api):  # noqa: F811
    api.get("/api/site/")  # cached
    res = admin_api.put("/api/admin/site/", {"email": " help@bigstore.co.ke ", "instagramUrl": "https://instagram.com/bigstore",
                                             "warrantyText": "Claims go to the store."}, format="json")  # fmt: skip
    assert res.status_code == 200, res.content
    assert res.json()["email"] == "help@bigstore.co.ke" and res.json()["phone"] == "0795 703 703"
    assert api.get("/api/site/").json()["warrantyText"] == "Claims go to the store."
    bad = admin_api.put("/api/admin/site/", {"email": "nope", "facebookUrl": "facebook"}, format="json").json()
    assert bad == {"email": ["Enter an email address, like help@bigstore.co.ke."],
                   "facebookUrl": ["Enter the full web address, starting with https://"]}  # fmt: skip


def test_only_administrators_edit_the_website():
    member = AdminFactory(staff_role="marketing")
    client = APIClient()
    admin_sign_in(client, member.email)
    assert client.get(ADMIN).status_code == 403
    assert client.put("/api/admin/site/", {}, format="json").status_code == 403
