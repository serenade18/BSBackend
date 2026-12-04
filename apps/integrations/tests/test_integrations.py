import pytest
from rest_framework.test import APIClient

from apps.accounts.tests.conftest import admin_api, admin_sign_in, staff  # noqa: F401  (shared fixtures)
from apps.accounts.tests.factories import AdminFactory
from apps.integrations import config
from apps.integrations.models import ConfigValue

pytestmark = pytest.mark.django_db
URL = "/api/admin/integrations/"


def changes(**values):
    return {"changes": [{"key": k, "value": v} for k, v in values.items()]}


def field(body, key):
    return next(f for g in body["groups"] for f in g["fields"] if f["key"] == key)


def test_lists_every_service_with_where_each_value_comes_from(admin_api, settings):  # noqa: F811
    settings.PAYSTACK_SECRET_KEY = "sk_test_fromenv1234"
    settings.SASAPAY_CLIENT_ID = ""
    body = admin_api.get(URL).json()
    assert [g["id"] for g in body["groups"]] == ["payments", "sasapay", "paystack", "resend", "onfon", "google"]
    paystack = field(body, "PAYSTACK_SECRET_KEY")
    assert (paystack["value"], paystack["masked"], paystack["source"]) == ("", "••••1234", "env")  # never the secret
    assert field(body, "SASAPAY_CLIENT_ID")["source"] == "none"


def test_saved_values_win_secrets_are_encrypted_and_clearing_falls_back(admin_api, settings):  # noqa: F811
    settings.PAYSTACK_SECRET_KEY = "sk_test_fromenv1234"
    res = admin_api.patch(
        URL, changes(PAYSTACK_SECRET_KEY="sk_live_saved9876", GOOGLE_ANALYTICS_ID="G-ABC123"), format="json"
    )
    assert res.status_code == 200, res.content
    assert field(res.json(), "PAYSTACK_SECRET_KEY")["source"] == "admin"
    assert field(res.json(), "GOOGLE_ANALYTICS_ID")["value"] == "G-ABC123"
    assert config.get("PAYSTACK_SECRET_KEY") == "sk_live_saved9876"
    stored = ConfigValue.objects.get(key="PAYSTACK_SECRET_KEY").value
    assert "sk_live" not in stored  # encrypted at rest
    assert APIClient().get("/api/site/").json()["googleAnalyticsId"] == "G-ABC123"

    admin_api.patch(URL, changes(PAYSTACK_SECRET_KEY=None), format="json")
    assert config.get("PAYSTACK_SECRET_KEY") == "sk_test_fromenv1234"


def test_a_secret_saved_under_another_key_falls_back(admin_api, settings):  # noqa: F811
    settings.PAYSTACK_SECRET_KEY = "sk_test_fromenv1234"
    admin_api.patch(URL, changes(PAYSTACK_SECRET_KEY="sk_live_saved9876"), format="json")
    settings.CONFIG_ENCRYPTION_KEY = "rotated"
    assert config.get("PAYSTACK_SECRET_KEY") == "sk_test_fromenv1234"
    assert field(admin_api.get(URL).json(), "PAYSTACK_SECRET_KEY")["unreadable"] is True


def test_messages(admin_api):  # noqa: F811
    res = admin_api.patch(
        URL,
        changes(PAYMENTS_BACKEND="maybe", SASAPAY_BASE_URL="http://x", PAYSTACK_SECRET_KEY="pk_live_1",
                GOOGLE_ANALYTICS_ID="UA-1", NOPE="x"),
        format="json",
    )  # fmt: skip
    assert res.status_code == 400
    assert {p["key"]: p["message"] for p in res.json()["problems"]} == {
        "PAYMENTS_BACKEND": "Choose one of the options.",
        "SASAPAY_BASE_URL": "Use a full https:// address.",
        "PAYSTACK_SECRET_KEY": "Use the secret key from Paystack, starting sk_live_ or sk_test_.",
        "GOOGLE_ANALYTICS_ID": "Use the measurement ID from Google Analytics, like G-ABC123XYZ.",
        "NOPE": "There's no setting with that name.",
    }
    assert not ConfigValue.objects.exists()


def test_the_payment_mode_saved_in_admin_is_used(admin_api, settings):  # noqa: F811
    from apps.payments.providers import get_paystack

    settings.PAYMENTS_BACKEND = "fake"
    admin_api.patch(URL, changes(PAYMENTS_BACKEND="live"), format="json")
    assert type(get_paystack()).__name__ == "Paystack"


@pytest.mark.parametrize("role", ["orders", "catalogue", "marketing"])
def test_only_administrators(role):
    client = APIClient()
    admin_sign_in(client, AdminFactory(staff_role=role).email)
    assert client.get(URL).status_code == 403
